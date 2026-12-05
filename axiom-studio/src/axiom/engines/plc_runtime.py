"""PLC simulator runtime, target list and the MatIEC compiler adapter.

The simulator runs the compiled project on a simulated clock: read inputs, run due tasks, write
outputs, like a real PLC scan. Limits: timing is simulated (not real time); no retentive memory
across app restarts; scan timing on a real PLC will differ.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import math  # greatest common divisor for task timing
import os  # environment and paths
import re  # error parsing
import shutil  # find programs on PATH
import subprocess  # run MatIEC
import time  # measure scan duration
from dataclasses import dataclass  # records
from pathlib import Path  # file paths
from typing import Any  # generic values

from . import iec_st  # Structured Text engine
from .plc_project import ADDRESS_RE, CompileResult, PlcProject  # PLC project

# ======================================================================
# Targets: what each PLC family can do from Axiom Studio
# ======================================================================


@dataclass(frozen=True)  # one target family
class Target:  # a place a PLC program can run
    id: str  # short id
    title: str  # name shown to the user
    live_tags: bool  # can read and write tags while running
    download: bool  # can Axiom put the program on it
    driver: str  # open-source driver used
    note: str  # plain limits


TARGETS: tuple[Target, ...] = (  # every target, in menu order
    Target("sim", "Axiom PLC simulator", True, True, "Axiom ST runtime (own code); MatIEC checks", "Simulated clock; scan timing is not real-time."),  # simulator
    Target("openplc", "OpenPLC runtime (PC, Raspberry Pi)", True, True, "OpenPLC v3 web interface for download; Modbus TCP for live tags", "Download logs in, uploads the .st file, compiles on the runtime and starts it. Plain HTTP login: trusted network only."),  # OpenPLC
    Target("stm32", "STM32F4 board as a PLC", True, True, "MatIEC C output + Arm GCC + Axiom scan loop; flash over ST-LINK (OpenOCD)", "STM32F4 only: digital I/O on GPIO, analog words in RAM (debugger), 16 MHz internal clock. PIC and NXP boards are not built yet."),  # MCU as PLC
    Target("s7", "Siemens S7-300/400/1200/1500", True, False, "Snap7 (python-snap7)", "Live tags only. Program download needs TIA Portal; Axiom exports PLCopen XML. S7-1200/1500 need PUT/GET enabled and non-optimised DBs."),  # Siemens
    Target("logix", "Allen-Bradley ControlLogix / CompactLogix / Micro800", True, False, "libplctag or pycomm3", "Live tags only. Program download needs the vendor's software."),  # Rockwell
    Target("melsec", "Mitsubishi iQ-R / Q / L / iQ-F (MC protocol 3E)", True, False, "Axiom MC protocol client (pymcprotocol compatible)", "Live tags only. Program download needs the vendor's software. Enable the MC protocol port on the PLC."),  # Mitsubishi
    Target("omron", "Omron CJ / CP / NJ / NX (FINS)", True, False, "Axiom FINS/TCP client", "Live tags only (memory areas). Program download needs the vendor's software."),  # Omron
)  # end targets


def target(target_id: str) -> Target:  # look up a target
    for t in TARGETS:  # each target
        if t.id == target_id:  # match
            return t  # found
    raise KeyError(target_id)  # unknown


# ======================================================================
# Process image addresses
# ======================================================================


def address_key(addr: str) -> tuple[str, str, int, int]:  # %QX1.3 -> ("Q", "X", 1, 3)
    m = ADDRESS_RE.match(addr.upper())  # parse
    if not m:  # bad address
        raise ValueError(addr)  # report
    area, size, major, minor = m.groups()  # parts
    return area, size or "X", int(major), int(minor or 0)  # normalised parts


def is_bit(addr: str) -> bool:  # True for %IX / %QX / %MX
    return address_key(addr)[1] == "X"  # bit size


def bit_index(addr: str) -> int:  # %IX1.2 -> 10 (OpenPLC / Modbus numbering)
    _, _, major, minor = address_key(addr)  # parts
    return major * 8 + minor  # flat bit number


# ======================================================================
# Runtime
# ======================================================================


class PlcRuntime:  # the simulated PLC
    """Compile, then step(): inputs -> tasks -> outputs, with forcing and watch values."""  # class purpose

    def __init__(self, project: PlcProject) -> None:  # prepare, but do not start
        self.project = project  # program source
        self.state = "stopped"  # stopped, running, fault
        self.fault = ""  # fault text
        self.result: CompileResult | None = None  # last compile
        self.interp: iec_st.Interpreter | None = None  # running program
        self.instances: dict[str, iec_st.UserFb] = {}  # program instances by upper-case name
        self.image: dict[str, Any] = {}  # process image by address
        self.forced: dict[str, Any] = {}  # forced variables by path
        self.bindings: list[tuple[str, str, str]] = []  # (path, address, type)
        self.now_ms = 0  # simulated clock
        self.scans = 0  # scans run
        self.last_scan_us = 0.0  # wall time of the last scan in microseconds
        self.max_scan_us = 0.0  # longest scan
        self.base_ms = 1  # tick size
        self._next_due: dict[str, int] = {}  # task name -> next due time
        self.listeners: list = []  # callables(runtime) after each scan

    # ---- life cycle -------------------------------------------------------
    def compile(self) -> CompileResult:  # compile the project
        self.result = self.project.compile()  # check and translate
        return self.result  # give it back

    def start(self) -> CompileResult:  # compile and go to RUN
        result = self.compile()  # fresh compile
        if not result.ok:  # errors
            self.state = "stopped"  # stay stopped
            return result  # caller shows problems
        self.interp = iec_st.Interpreter(result.unit)  # new program state (cold start)
        for addr in [a for a in self.image if a.startswith("%M")]:  # memory is not retentive yet
            del self.image[addr]  # forget old memory words
        self.interp.image = self.image  # share the process image
        self.instances = {}  # program instances
        for task in self.project.tasks:  # each task
            for prog in task.programs:  # each program
                if prog.upper() not in self.instances:  # one instance per program
                    self.instances[prog.upper()] = self.interp.instantiate(prog)  # create it
        self.bindings = [(path, addr, typ) for path, (addr, typ) in result.addresses.items()]  # addressed variables
        intervals = [max(1, t.interval_ms) for t in self.project.tasks] or [10]  # task cycles
        self.base_ms = intervals[0]  # start value
        for iv in intervals[1:]:  # each other cycle
            self.base_ms = math.gcd(self.base_ms, iv)  # common tick
        self._next_due = {t.name: self.now_ms for t in self.project.tasks}  # all tasks run on the first tick
        for path, addr, _ in self.bindings:  # seed %M from initial values (HMI set points start sensible)
            if addr.startswith("%M"):  # memory
                self.image[addr] = self.read_initial(path)  # initial value
        self.state = "running"  # RUN
        self.fault = ""  # clear fault
        return result  # success

    def read_initial(self, path: str) -> Any:  # value of a variable right after a cold start
        holder, member = self._resolve(path)  # find it
        return self.interp.globals[member] if holder is None else holder.get(member)  # value

    def stop(self) -> None:  # go to STOP (outputs are cleared like a real PLC)
        self.state = "stopped"  # STOP
        for path, addr, typ in self.bindings:  # every bound output
            if addr.startswith("%Q"):  # physical outputs
                self.image[addr] = False if is_bit(addr) else 0  # switch it off
        self._notify()  # tell views

    # ---- process image ----------------------------------------------------
    def set_input(self, addr: str, value: Any) -> None:  # field device sets an input (%I) or memory (%M)
        self.image[addr.upper()] = value  # store

    def get_output(self, addr: str) -> Any:  # read an output from the image
        a = addr.upper()  # normalise
        return self.image.get(a, False if is_bit(a) else 0)  # value or default

    # ---- variables --------------------------------------------------------
    def _resolve(self, path: str) -> tuple[Any, str]:  # "Motor" or "Main.Count" -> (holder, member)
        if self.interp is None:  # not started
            raise iec_st.StError("The PLC is not running")  # report
        parts = path.upper().split(".")  # path parts
        if len(parts) == 1:  # global
            if parts[0] not in self.interp.globals:  # unknown
                raise iec_st.StError(f"Unknown tag {path}")  # report
            return None, parts[0]  # global store
        holder: Any = self.instances.get(parts[0])  # program instance
        if holder is None:  # unknown program
            raise iec_st.StError(f"Unknown program {parts[0]}")  # report
        for p in parts[1:-1]:  # nested FB members
            holder = holder.get(p)  # go deeper
        return holder, parts[-1]  # holder and member

    def read(self, path: str) -> Any:  # read a variable by path
        holder, member = self._resolve(path)  # find it
        if holder is None:  # global
            return self.interp.globals[member]  # value
        return holder.get(member)  # member value

    def write(self, path: str, value: Any) -> None:  # write a variable by path (online "modify")
        holder, member = self._resolve(path)  # find it
        if holder is None:  # global
            self.interp.write_var(member, value, None)  # coerce and store
        else:  # program or FB member
            holder.set(member, value)  # store
        for p, addr, _ in self.bindings:  # keep the image in step
            if p.upper() == path.upper():  # same variable
                self.image[addr] = self.read(path)  # mirror it

    def force(self, path: str, value: Any) -> None:  # force a value every scan
        self.forced[path.upper()] = value  # remember
        if self.state == "running":  # apply now too
            self.write(path, value)  # store

    def unforce(self, path: str | None = None) -> None:  # remove one force or all
        if path is None:  # all
            self.forced.clear()  # clear
        else:  # one
            self.forced.pop(path.upper(), None)  # drop it

    def watch(self) -> dict[str, Any]:  # all values for the watch table
        if self.interp is None:  # not started
            return {}  # nothing
        out: dict[str, Any] = {}  # result
        for name, decl in self.interp.gdecls.items():  # globals
            v = self.interp.globals[name]  # value
            out[decl.display] = v.snapshot() if hasattr(v, "snapshot") else v  # display value
        for inst in self.instances.values():  # programs
            for k, v in inst.snapshot().items():  # members
                out[f"{inst.type_name}.{k}"] = v  # path
        return out  # values

    # ---- scanning ---------------------------------------------------------
    def _apply_forces(self) -> None:  # write forced values
        for path, value in self.forced.items():  # each force
            try:  # ignore forces on removed tags
                holder, member = self._resolve(path)  # find it
                if holder is None:  # global
                    self.interp.write_var(member, value, None)  # store
                else:  # member
                    holder.set(member, value)  # store
            except iec_st.StError:  # tag gone
                pass  # skip

    def _read_inputs(self) -> None:  # image -> variables for %I and %M
        for path, addr, typ in self.bindings:  # each bound variable
            if addr.startswith("%I") or addr.startswith("%M"):  # inputs and memory
                default = False if is_bit(addr) else 0  # empty value
                holder, member = self._resolve(path)  # find it
                value = self.image.get(addr, default)  # image value
                if holder is None:  # global
                    self.interp.globals[member] = iec_st.coerce(typ, value)  # store
                else:  # program local
                    holder.set(member, value)  # store

    def _write_outputs(self) -> None:  # variables -> image for %Q and %M
        for path, addr, _ in self.bindings:  # each bound variable
            if addr.startswith("%Q") or addr.startswith("%M"):  # outputs and memory
                self.image[addr] = self.read(path)  # store

    def scan(self) -> bool:  # one tick of base_ms; returns False on fault or stop
        if self.state != "running":  # not running
            return False  # nothing done
        t0 = time.perf_counter()  # wall clock start
        try:  # faults stop the PLC
            self.interp.now_ms = self.now_ms  # program clock
            self.interp.loops = 0  # reset watchdog counter
            self._read_inputs()  # inputs
            self._apply_forces()  # forces win over inputs
            for task in sorted(self.project.tasks, key=lambda t: t.priority):  # by priority
                if self.now_ms >= self._next_due.get(task.name, 0):  # task due
                    for prog in task.programs:  # its programs
                        self.instances[prog.upper()].call(self.interp)  # run it
                    self._next_due[task.name] = self.now_ms + max(1, task.interval_ms)  # next time
            self._apply_forces()  # forces win over the program too
            self._write_outputs()  # outputs
        except iec_st.StError as err:  # run-time error
            self.state = "fault"  # FAULT
            self.fault = str(err)  # remember why
            self._notify()  # tell views
            return False  # stopped
        self.scans += 1  # count
        self.last_scan_us = (time.perf_counter() - t0) * 1e6  # duration
        self.max_scan_us = max(self.max_scan_us, self.last_scan_us)  # longest
        self.now_ms += self.base_ms  # advance the simulated clock
        self._notify()  # tell views
        return True  # ok

    def run_for(self, ms: int) -> int:  # run several scans; returns scans done
        done = 0  # counter
        end = self.now_ms + ms  # stop time
        while self.now_ms < end and self.scan():  # until time is up or a fault
            done += 1  # count
        return done  # scans

    def _notify(self) -> None:  # call listeners
        for fn in list(self.listeners):  # each listener
            fn(self)  # tell it


# ======================================================================
# Real-time mode: scans paced to the wall clock, with jitter and overrun statistics
# ======================================================================


@dataclass  # timing statistics of a real-time run
class ScanStats:  # what the real-time pacer measured
    ticks: int = 0  # scans run
    late_ticks: int = 0  # scans that started more than one tick late
    overruns: int = 0  # scans that took longer than the tick itself
    skipped: int = 0  # ticks dropped because the PC fell too far behind
    max_late_ms: float = 0.0  # worst start lateness (ms)
    mean_late_ms: float = 0.0  # average start lateness (ms)
    max_scan_ms: float = 0.0  # longest scan (ms)
    wall_s: float = 0.0  # wall-clock seconds covered

    def summary(self) -> str:  # one plain line for the status bar
        return (f"{self.ticks} scans in {self.wall_s:.1f} s wall time; start jitter mean {self.mean_late_ms:.2f} ms, "  # first part
                f"max {self.max_late_ms:.2f} ms; overruns {self.overruns}; skipped {self.skipped}. "  # second part
                "Windows and Python are not a real-time OS: timing is best effort, not deterministic.")  # stated limit


class RealTimePacer:  # runs a tick function so that simulated time follows the wall clock
    """Call pump() often (from a Qt timer or a thread); it runs every tick that is due by now.

    speed 1.0 is real time, 0.5 half speed, 2.0 twice as fast. When the PC falls more than
    max_catch_up ticks behind, the missed ticks are dropped (counted as skipped) instead of
    running a burst, like a PLC's cycle-time overrun handling.
    """  # class purpose

    def __init__(self, tick, tick_ms: int, speed: float = 1.0, max_catch_up: int = 50, clock=time.perf_counter) -> None:  # set up
        self.tick = tick  # callable() -> bool (False stops)
        self.tick_ms = max(1, int(tick_ms))  # simulated ms per tick
        self.speed = speed  # wall-clock speed factor
        self.max_catch_up = max_catch_up  # burst limit
        self.clock = clock  # time source (seconds), replaceable in tests
        self.stats = ScanStats()  # measurements
        self._t0: float | None = None  # wall time of tick 0
        self._next = 0  # index of the next tick due
        self._late_sum = 0.0  # running sum for the mean
        self.running = True  # False after the tick asked to stop

    def due_time(self, k: int) -> float:  # wall time when tick k should start
        return self._t0 + k * self.tick_ms / 1000.0 / self.speed  # seconds

    def pump(self) -> int:  # run every tick due by now; returns ticks run
        now = self.clock()  # wall time
        if self._t0 is None:  # first call starts the clock
            self._t0 = now  # tick 0 is now
        done = 0  # ticks run in this call
        while self.running and self.due_time(self._next) <= now:  # a tick is due
            behind = int((now - self.due_time(self._next)) * 1000 * self.speed / self.tick_ms)  # whole ticks behind
            if behind > self.max_catch_up:  # too far behind: drop ticks
                self.stats.skipped += behind  # count them
                self._next += behind  # jump ahead
                continue  # re-check
            late_ms = (self.clock() - self.due_time(self._next)) * 1000.0  # start lateness
            t_start = self.clock()  # scan start
            ok = self.tick()  # one scan (and scene step)
            scan_ms = (self.clock() - t_start) * 1000.0  # scan duration
            st = self.stats  # short name
            st.ticks += 1  # count
            self._late_sum += late_ms  # for the mean
            st.mean_late_ms = self._late_sum / st.ticks  # mean
            st.max_late_ms = max(st.max_late_ms, late_ms)  # worst
            st.max_scan_ms = max(st.max_scan_ms, scan_ms)  # longest
            if late_ms > self.tick_ms / self.speed:  # started more than a tick late
                st.late_ticks += 1  # count
            if scan_ms > self.tick_ms / self.speed:  # scan longer than its slot
                st.overruns += 1  # count
            self._next += 1  # next tick
            done += 1  # count
            if not ok:  # PLC stopped or faulted
                self.running = False  # stop pacing
            now = self.clock()  # time moved on during the scan
        self.stats.wall_s = now - self._t0  # covered time
        return done  # ticks run


class RealTimeRunner:  # runs a pacer on its own thread (PLC workspace without the factory view, OpenPLC-like soft PLC)
    """Thread that pumps a RealTimePacer about every millisecond; stop() joins it. Use lock around reads from the UI."""  # class purpose

    def __init__(self, tick, tick_ms: int, speed: float = 1.0) -> None:  # set up
        import threading  # threads
        self.lock = threading.Lock()  # guards the runtime between the thread and readers
        self.pacer = RealTimePacer(self._locked(tick), tick_ms, speed)  # pacing
        self._stop = threading.Event()  # stop flag
        self._thread = threading.Thread(target=self._loop, name="axiom-plc-realtime", daemon=True)  # worker

    def _locked(self, tick):  # wrap the tick in the lock
        def run() -> bool:  # one locked tick
            with self.lock:  # exclusive
                return tick()  # scan
        return run  # wrapper

    def _loop(self) -> None:  # worker body
        while not self._stop.is_set() and self.pacer.running:  # until stopped
            self.pacer.pump()  # run due ticks
            time.sleep(0.0005)  # yield; Windows sleeps at least about 1 ms (timer resolution)

    def start(self) -> "RealTimeRunner":  # begin
        self._thread.start()  # run
        return self  # chain

    def stop(self) -> ScanStats:  # end and return the statistics
        self._stop.set()  # ask to stop
        self._thread.join(timeout=2.0)  # wait
        return self.pacer.stats  # measurements


# ======================================================================
# MatIEC compiler (IEC 61131-3 -> C), used for OpenPLC and board targets
# ======================================================================


def find_iec2c() -> Path | None:  # locate MatIEC's iec2c
    env = os.environ.get("AXIOM_MATIEC")  # explicit folder (installer sets this)
    if env and (Path(env) / ("iec2c.exe" if os.name == "nt" else "iec2c")).exists():  # found there
        return Path(env) / ("iec2c.exe" if os.name == "nt" else "iec2c")  # path
    found = shutil.which("iec2c")  # on PATH
    return Path(found) if found else None  # path or None


@dataclass  # MatIEC outcome
class MatiecResult:  # what compile_with_matiec returns
    ok: bool  # compiled
    out_dir: Path  # where C files went
    files: list[str]  # generated files
    errors: list[str]  # error lines
    command: list[str]  # command that ran


def compile_with_matiec(project: PlcProject, out_dir: Path, iec2c: Path | None = None) -> MatiecResult:  # run iec2c on the project
    exe = iec2c or find_iec2c()  # compiler
    if exe is None:  # not installed
        raise FileNotFoundError("MatIEC (iec2c) is not installed; set AXIOM_MATIEC or add it to PATH")  # report
    out_dir = Path(out_dir)  # accept strings
    out_dir.mkdir(parents=True, exist_ok=True)  # make it
    src = out_dir / "program.st"  # source file
    src.write_text(project.iec_text(), encoding="utf-8")  # write the IEC text
    lib = Path(exe).parent / "lib"  # MatIEC standard library folder
    cmd = [str(exe), "-I", str(lib), "-T", str(out_dir), str(src)]  # command line
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)  # run it
    text = proc.stdout + proc.stderr  # all output
    errors = [ln for ln in text.splitlines() if re.search(r"error|syntax", ln, re.I)]  # error lines
    files = sorted(p.name for p in out_dir.iterdir() if p.suffix in (".c", ".h"))  # generated C
    return MatiecResult(proc.returncode == 0 and not errors, out_dir, files, errors, cmd)  # result
