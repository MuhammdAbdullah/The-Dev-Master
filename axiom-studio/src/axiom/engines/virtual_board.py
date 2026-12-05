"""Virtual boards: run real firmware without hardware. QEMU now (core-level), Renode next (full peripherals of a custom board)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import shutil  # which()
import socket  # wait for the GDB port
import subprocess  # run the emulator
import time  # waiting
from pathlib import Path  # file paths

QEMU_MACHINES = {  # MCU prefix -> QEMU machine with the closest chip
    "STM32F405": "netduinoplus2",  # same chip
    "STM32F407": "netduinoplus2",  # same core and memory map
    "STM32F411": "netduinoplus2",  # same core; F411 peripherals differ, so only core-level code is faithful
    "STM32F103": "stm32vldiscovery",  # Cortex-M3 (F100), close enough for core-level code
}  # end table

FIDELITY_NOTE = "QEMU models the Cortex-M core, memory and a few STM32 peripherals. Timers, PWM, ADC, I2C sensors and motors are not modelled; use Renode with the board description for those."  # honest limits


class QemuBoard:  # one running QEMU with a GDB server
    """Starts halted; GDB connects to localhost:<port>, then loads, breaks and runs like a real board."""  # class purpose

    def __init__(self, elf: Path, mcu: str, gdb_port: int = 3334, exe: str | None = None) -> None:  # settings
        self.elf = Path(elf)  # firmware
        self.machine = next((m for p, m in QEMU_MACHINES.items() if mcu.upper().startswith(p)), None)  # chosen machine
        if not self.machine:  # no close machine
            raise ValueError(f"No QEMU machine for {mcu}; use Renode")  # clear error
        self.gdb_port = gdb_port  # GDB server port
        self.exe = exe or shutil.which("qemu-system-arm")  # emulator path
        self.proc: subprocess.Popen | None = None  # running emulator

    def command(self) -> list[str]:  # QEMU command line
        return [self.exe or "qemu-system-arm", "-machine", self.machine, "-nographic", "-monitor", "none", "-serial", "null", "-kernel", str(self.elf), "-S", "-gdb", f"tcp:127.0.0.1:{self.gdb_port}"]  # halted, GDB server on IPv4 localhost only

    def start(self, wait_s: float = 45.0) -> None:  # start and wait for the GDB port
        if not self.exe:  # not installed
            raise RuntimeError("QEMU was not found. It ships with the Axiom Studio installer.")  # clear message
        self.proc = subprocess.Popen(self.command(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)  # start it
        deadline = time.monotonic() + wait_s  # give it time
        while time.monotonic() < deadline:  # wait for the port
            if self.proc.poll() is not None:  # exited
                raise RuntimeError(f"QEMU stopped: {self.proc.stderr.read()[-1000:]}")  # show why
            try:  # try the port
                with socket.create_connection(("127.0.0.1", self.gdb_port), timeout=0.3):  # open
                    return  # ready
            except OSError:  # not yet
                time.sleep(0.1)  # wait
        raise TimeoutError("QEMU GDB server did not start")  # gave up

    def stop(self) -> None:  # stop the emulator
        if self.proc and self.proc.poll() is None:  # running
            self.proc.kill()  # stop it
            self.proc.wait(timeout=5)  # reap it
        self.proc = None  # forget it
