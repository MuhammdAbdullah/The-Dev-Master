"""Run a PLC program on an STM32 board: MatIEC turns the IEC program into C, Axiom adds a scan loop and GPIO glue, Arm GCC builds it.

The board then works like a small PLC: every tick it reads the %IX inputs from GPIO pins, runs the
program (the same C code OpenPLC runs) and writes the %QX outputs to GPIO pins. Flashing uses the
Firmware workspace (OpenOCD over ST-LINK); the virtual board (QEMU) runs it without hardware.

Limits: STM32F4 family only (F401/F405/F407/F411 register map); digital I/O only, analog words
(%IW/%QW) and memory (%MW) live in RAM and are read and written through the debugger, not ADC/PWM
yet; the clock is the 16 MHz internal oscillator at reset (no PLL set-up), so the scan tick is as
accurate as that oscillator (about 1 %); no Modbus on the board yet; not a safety PLC.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import os  # environment
import re  # address parsing
import shutil  # copy headers, find programs
import subprocess  # run gcc
from dataclasses import dataclass, field  # records
from pathlib import Path  # file paths

from . import firmware  # start-up code, linker script and CPU flags
from .plc_runtime import compile_with_matiec, find_iec2c  # MatIEC

CORE_HZ = 16_000_000  # HSI clock after reset on STM32F4
F4_PREFIXES = ("STM32F401", "STM32F405", "STM32F407", "STM32F411")  # supported parts
DEFAULT_INPUT_PINS = [f"PA{i}" for i in range(8)] + [f"PB{i}" for i in range(8)]  # %IX0.0.. %IX1.7 on PA0-PA7, PB0-PB7 (placeholder board wiring)
DEFAULT_OUTPUT_PINS = [f"PC{i}" for i in range(8)] + [f"PD{i}" for i in range(8)]  # %QX0.0.. %QX1.7 on PC0-PC7, PD0-PD7 (placeholder board wiring)
LIMITS = ("STM32F4 only; digital I/O on GPIO, analog words and %MW in RAM (debugger only); 16 MHz internal clock; "  # first part
          "no on-board Modbus yet; not a safety PLC.")  # second part

_ADDR = re.compile(r"__([IQM])X(\d+)_(\d+)$")  # located bit variable name, e.g. __IX0_3


def matiec_c_lib() -> Path | None:  # folder with MatIEC's C headers (iec_std_lib.h)
    env = os.environ.get("AXIOM_MATIEC_C")  # explicit folder (installer sets this)
    if env and (Path(env) / "iec_std_lib.h").exists():  # found there
        return Path(env)  # folder
    exe = find_iec2c()  # the compiler
    if exe is None:  # not installed
        return None  # nothing
    for cand in (exe.parent / "lib" / "C", exe.parent.parent / "utils" / "matiec_src" / "lib" / "C", exe.parent.parent / "lib" / "C"):  # MatIEC build tree, OpenPLC install tree (its core/lib copy is C++ only)
        if (cand / "iec_std_lib.h").exists():  # found
            return cand  # folder
    return None  # not found


@dataclass  # what the board build produced
class BoardPlcResult:  # outcome of build_board_plc
    ok: bool  # built
    folder: Path  # project folder
    elf: Path | None = None  # program file
    log: str = ""  # compiler output
    pins: dict[str, str] = field(default_factory=dict)  # PLC address -> GPIO pin
    unmapped: list[str] = field(default_factory=list)  # bit addresses with no pin (kept in RAM)


_GET_EXT_OLD = "((name.flags & __IEC_FORCE_FLAG) ? name.fvalue __VA_ARGS__ : (*(name.value)) __VA_ARGS__)"  # MatIEC's rvalue-only form
_GET_EXT_NEW = "(*((name.flags & __IEC_FORCE_FLAG) ? &(name.fvalue __VA_ARGS__) : &((*(name.value)) __VA_ARGS__)))"  # same value, but also an lvalue in C


def patch_accessor(path: Path) -> bool:  # make __GET_EXTERNAL usable on the left of "=" in C
    """MatIEC (OpenPLC fork) writes IL S/R on globals as __GET_EXTERNAL(x,) = v; that only compiles as C++
    (OpenPLC builds with g++). This rewrites the macro in Axiom's local copy so plain C accepts it."""  # why
    text = path.read_text(encoding="utf-8")  # header
    marker = "#define __GET_EXTERNAL(name, ...)\\\n\t"  # macro start
    if marker + _GET_EXT_OLD not in text:  # different MatIEC version: leave it alone
        return False  # untouched
    path.write_text(text.replace(marker + _GET_EXT_OLD, marker + _GET_EXT_NEW), encoding="utf-8")  # patched
    return True  # changed


def default_pin_map(addresses: list[str]) -> dict[str, str]:  # %IX/%QX -> pin, in address order
    pins: dict[str, str] = {}  # result
    for name in addresses:  # each located variable name (e.g. __IX0_3)
        m = _ADDR.match(name)  # bit address?
        if not m or m.group(1) == "M":  # words and memory bits stay in RAM
            continue  # skip
        area, major, minor = m.group(1), int(m.group(2)), int(m.group(3))  # parts
        idx = major * 8 + minor  # flat bit number
        table = DEFAULT_INPUT_PINS if area == "I" else DEFAULT_OUTPUT_PINS  # pin list
        if idx < len(table):  # a pin is free for it
            pins[f"%{area}X{major}.{minor}"] = table[idx]  # assign
    return pins  # map


def _pin(pin: str) -> tuple[str, int]:  # "PC5" -> ("C", 5)
    m = re.fullmatch(r"P([A-K])(\d{1,2})", pin.upper())  # parse
    if not m or int(m.group(2)) > 15:  # bad name
        raise ValueError(f"Not an STM32 pin name: {pin}")  # report
    return m.group(1), int(m.group(2))  # port and number


def main_c(located: list[str], pins: dict[str, str], tick_ms: int) -> str:  # the scan loop with GPIO glue
    ports = sorted({_pin(p)[0] for p in pins.values()})  # GPIO ports in use
    out = [  # file text, line by line
        "/* plc_main.c: STM32F4 board as a PLC, generated by Axiom Studio (do not edit; regenerate instead) */",  # header
        "#include \"iec_std_lib.h\"                          /* MatIEC types and standard library */",  # types
        "#include <stdint.h>                                  /* fixed-size integers */",  # ints
        "TIME __CURRENT_TIME;                                 /* PLC clock used by timers (TON, TOF, TP) */",  # clock
        "BOOL __DEBUG;                                        /* MatIEC debug flag (unused) */",  # flag
        "extern unsigned long long common_ticktime__;         /* scan tick in ns, from Config0.c */",  # tick
        "void config_init__(void);                            /* MatIEC: cold start */",  # init
        "void config_run__(unsigned long tick);               /* MatIEC: one scan */",  # run
        "#define __LOCATED_VAR(type, name, ...) type __##name; /* storage for each %I/%Q/%M variable */",  # storage
        "#include \"LOCATED_VARIABLES.h\"                     /* list from MatIEC */",  # list
        "#undef __LOCATED_VAR                                 /* reuse the macro */",  # undef
        "#define __LOCATED_VAR(type, name, ...) type* name = &__##name; /* pointers the program uses */",  # pointers
        "#include \"LOCATED_VARIABLES.h\"                     /* list again */",  # list
        "#undef __LOCATED_VAR                                 /* done */",  # undef
        "#define REG(a) (*(volatile uint32_t *)(a))           /* memory-mapped register */",  # register macro
        "#define RCC_AHB1ENR REG(0x40023830u)                 /* GPIO clock enables */",  # RCC
        "#define GPIO_BASE(p) (0x40020000u + 0x400u * (p))    /* GPIOA..GPIOK base addresses */",  # GPIO base
        "#define GPIO_MODER(p) REG(GPIO_BASE(p) + 0x00u)      /* pin modes */",  # MODER
        "#define GPIO_PUPDR(p) REG(GPIO_BASE(p) + 0x0Cu)      /* pull-ups and pull-downs */",  # PUPDR
        "#define GPIO_IDR(p) REG(GPIO_BASE(p) + 0x10u)        /* input levels */",  # IDR
        "#define GPIO_BSRR(p) REG(GPIO_BASE(p) + 0x18u)       /* set and reset outputs */",  # BSRR
        "#define SYST_CSR REG(0xE000E010u)                    /* SysTick control and status */",  # SysTick CSR
        "#define SYST_RVR REG(0xE000E014u)                    /* SysTick reload value */",  # SysTick RVR
        "#define SYST_CVR REG(0xE000E018u)                    /* SysTick current value */",  # SysTick CVR
        f"#define CORE_HZ {CORE_HZ}u                          /* internal oscillator after reset */",  # clock
        f"#define TICK_MS {tick_ms}u                          /* PLC base tick (task interval) */",  # tick
        "volatile uint32_t plc_scans = 0;                     /* scans done (watch it in the debugger) */",  # counter
        "volatile uint32_t plc_overruns = 0;                  /* scans longer than one tick */",  # overruns
        "static void gpio_init(void)                          /* clocks and pin modes */",  # function
        "{",  # open
    ]  # end header
    for port in ports:  # enable each port clock
        out.append(f"    RCC_AHB1ENR |= 1u << {ord(port) - ord('A')};       /* GPIO{port} clock on */")  # clock line
    for addr, pin in pins.items():  # pin modes
        port, num = _pin(pin)  # parse
        p = ord(port) - ord("A")  # port index
        if addr.startswith("%Q"):  # output
            out.append(f"    GPIO_MODER({p}) = (GPIO_MODER({p}) & ~(3u << {num * 2})) | (1u << {num * 2}); /* {pin} output for {addr} */")  # output mode
        else:  # input with pull-down (open input reads FALSE)
            out.append(f"    GPIO_MODER({p}) &= ~(3u << {num * 2});      /* {pin} input for {addr} */")  # input mode
            out.append(f"    GPIO_PUPDR({p}) = (GPIO_PUPDR({p}) & ~(3u << {num * 2})) | (2u << {num * 2}); /* {pin} pull-down */")  # pull-down
    out += ["}", "static void read_inputs(void)                       /* GPIO -> %IX */", "{"]  # next function
    for addr, pin in pins.items():  # inputs
        if addr.startswith("%I"):  # input
            port, num = _pin(pin)  # parse
            var = "__IX" + addr[3:].replace(".", "_")  # variable name
            out.append(f"    *{var} = (GPIO_IDR({ord(port) - ord('A')}) >> {num}) & 1u; /* {addr} from {pin} */")  # read
    out += ["}", "static void write_outputs(void)                     /* %QX -> GPIO */", "{"]  # next function
    for addr, pin in pins.items():  # outputs
        if addr.startswith("%Q"):  # output
            port, num = _pin(pin)  # parse
            var = "__QX" + addr[3:].replace(".", "_")  # variable name
            out.append(f"    GPIO_BSRR({ord(port) - ord('A')}) = *{var} ? (1u << {num}) : (1u << ({num} + 16)); /* {addr} to {pin} */")  # write
    out += [  # main loop
        "}",  # close
        "static void update_time(void)                       /* advance the PLC clock by one tick */",  # function
        "{",  # open
        "    __CURRENT_TIME.tv_nsec += (long)(common_ticktime__ % 1000000000ull); /* nanoseconds */",  # ns
        "    __CURRENT_TIME.tv_sec += (long)(common_ticktime__ / 1000000000ull);  /* seconds */",  # s
        "    if (__CURRENT_TIME.tv_nsec >= 1000000000L) {     /* carry */",  # carry
        "        __CURRENT_TIME.tv_nsec -= 1000000000L;        /* wrap */",  # wrap
        "        __CURRENT_TIME.tv_sec += 1;                   /* carry one second */",  # carry
        "    }",  # close
        "}",  # close
        "int main(void)                                       /* board entry */",  # main
        "{",  # open
        "    unsigned long tick = 0;                          /* scan number */",  # tick
        "    gpio_init();                                     /* pins */",  # init pins
        "    config_init__();                                 /* PLC cold start */",  # init PLC
        "    SYST_RVR = CORE_HZ / 1000u * TICK_MS - 1u;       /* one tick per reload */",  # reload
        "    SYST_CVR = 0;                                    /* restart the counter */",  # clear
        "    SYST_CSR = 5u;                                   /* enable, core clock, no interrupt */",  # enable
        "    for (;;) {                                       /* scan cycle */",  # loop
        "        read_inputs();                               /* input image */",  # inputs
        "        config_run__(tick++);                        /* program */",  # run
        "        write_outputs();                             /* output image */",  # outputs
        "        update_time();                               /* PLC clock */",  # time
        "        plc_scans++;                                 /* count */",  # count
        "        if (SYST_CSR & (1u << 16)) plc_overruns++;   /* tick already passed: overrun */",  # overrun
        "        while (!(SYST_CSR & (1u << 16))) {}          /* wait for the next tick */",  # wait
        "    }",  # close loop
        "}",  # close main
        "",  # end
    ]  # end
    return "\n".join(out)  # text


def build_board_plc(project, folder: Path, mcu: str = "STM32F411CEU6", pins: dict[str, str] | None = None, gcc: str | None = None, build: bool = True) -> BoardPlcResult:  # MatIEC + glue + gcc
    if not mcu.upper().startswith(F4_PREFIXES):  # unsupported family
        raise ValueError(f"{mcu}: only STM32F401/F405/F407/F411 boards can run PLC programs so far")  # report
    folder = Path(folder)  # accept strings
    folder.mkdir(parents=True, exist_ok=True)  # make it
    res = BoardPlcResult(False, folder)  # result so far
    mat = compile_with_matiec(project, folder / "gen")  # IEC -> C
    if not mat.ok:  # MatIEC errors
        res.log = "\n".join(mat.errors) or "MatIEC failed"  # show them
        return res  # stop
    clib = matiec_c_lib()  # MatIEC C headers
    if clib is None:  # not found
        res.log = "MatIEC's C library headers (iec_std_lib.h) were not found; set AXIOM_MATIEC_C"  # report
        return res  # stop
    inc = folder / "lib"  # local copy of the headers
    inc.mkdir(exist_ok=True)  # make it
    for h in clib.glob("*.h"):  # each header
        shutil.copy2(h, inc / h.name)  # copy
    patch_accessor(inc / "accessor.h")  # let C code assign through externals (IL S/R)
    located = re.findall(r"__LOCATED_VAR\(\w+,(\w+),", (folder / "gen" / "LOCATED_VARIABLES.h").read_text())  # located names
    res.pins = dict(pins) if pins is not None else default_pin_map(located)  # pin map
    bits = [m for m in (_ADDR.match(n) for n in located) if m and m.group(1) != "M"]  # %IX and %QX variables
    res.unmapped = [f"%{m.group(1)}X{m.group(2)}.{m.group(3)}" for m in bits if f"%{m.group(1)}X{m.group(2)}.{m.group(3)}" not in res.pins]  # bits with no pin (kept in RAM)
    tick_ms = max(1, min((t.interval_ms for t in project.tasks), default=10))  # base tick from the fastest task
    (folder / "plc_main.c").write_text(main_c(located, res.pins, tick_ms), encoding="utf-8")  # scan loop
    (folder / "startup.c").write_text(firmware.STARTUP, encoding="utf-8")  # start-up code
    flags, flash, ram = firmware.mcu_info(mcu)  # CPU flags and memory
    (folder / "linker.ld").write_text(firmware.LINKER.format(flash=flash, ram=ram), encoding="utf-8")  # memory map
    if not build:  # sources only
        res.ok = True  # written
        return res  # done
    exe = gcc or shutil.which("arm-none-eabi-gcc")  # compiler
    if not exe:  # not installed
        res.log = "Arm GCC (arm-none-eabi-gcc) was not found; it ships with the Axiom Studio installer"  # report
        return res  # stop
    (folder / "build").mkdir(exist_ok=True)  # output folder
    cmd = [exe, *flags.split(), "-Os", "-g", "-w", "-ffunction-sections", "-fdata-sections", "-nostartfiles", "--specs=nano.specs", "--specs=nosys.specs",  # flags
           "-include", "time.h", "-I", "lib", "-I", "gen", "-T", "linker.ld", "-Wl,--gc-sections", "-o", "build/plc.elf", "startup.c", "plc_main.c", "gen/Config0.c", "gen/Res0.c", "-lm"]  # sources
    proc = subprocess.run(cmd, cwd=folder, capture_output=True, text=True, timeout=600)  # build
    res.log = proc.stdout + proc.stderr  # output
    res.ok = proc.returncode == 0  # built?
    res.elf = folder / "build" / "plc.elf" if res.ok else None  # program
    return res  # finished
