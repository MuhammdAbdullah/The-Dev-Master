"""Virtual boards: run real firmware without hardware. QEMU now (core-level), Renode next (full peripherals of a custom board)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import shutil  # which()
from .discovery import find_engine  # bundled engines first
import socket  # wait for the GDB port
import sys  # platform check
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


def free_port() -> int:  # ask the OS for a free localhost port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:  # temporary socket
        s.bind(("127.0.0.1", 0))  # any free port
        return s.getsockname()[1]  # its number


class QemuBoard:  # one running QEMU with a GDB server
    """Starts halted; GDB connects to localhost:<port>, then loads, breaks and runs like a real board."""  # class purpose

    def __init__(self, elf: Path, mcu: str, gdb_port: int | None = None, exe: str | None = None) -> None:  # settings
        self.elf = Path(elf)  # firmware
        self.machine = next((m for p, m in QEMU_MACHINES.items() if mcu.upper().startswith(p)), None)  # chosen machine
        if not self.machine:  # no close machine
            raise ValueError(f"No QEMU machine for {mcu}; use Renode")  # clear error
        self.gdb_port = gdb_port or free_port()  # GDB server port (a free one unless given; Windows reserves some port ranges)
        self.exe = exe or find_engine("qemu")  # emulator path (bundled copy, PATH, then the usual install folder)
        self.proc: subprocess.Popen | None = None  # running emulator
        self.log_path = self.elf.parent / "qemu.log"  # QEMU messages go here (a file never blocks, unlike a pipe on Windows)

    def command(self) -> list[str]:  # QEMU command line
        display = ["-display", "none"] if sys.platform == "win32" else ["-nographic"]  # Windows: no console redirection at all (-nographic ties QEMU to stdio)
        return [self.exe or "qemu-system-arm", "-machine", self.machine, *display, "-monitor", "none", "-serial", "null", "-kernel", str(self.elf), "-S", "-gdb", f"tcp:127.0.0.1:{self.gdb_port}"]  # halted, GDB server on IPv4 localhost only

    def start(self, wait_s: float = 45.0) -> None:  # start and wait for the GDB port
        if not self.exe:  # not installed
            raise RuntimeError("QEMU was not found. It ships with the Axiom Studio installer.")  # clear message
        self._log = open(self.log_path, "w", encoding="utf-8", errors="replace")  # message file
        self.proc = subprocess.Popen(self.command(), stdin=subprocess.DEVNULL, stdout=self._log, stderr=subprocess.STDOUT)  # start it with no console input
        deadline = time.monotonic() + wait_s  # give it time
        while time.monotonic() < deadline:  # wait for the port
            if self.proc.poll() is not None:  # exited
                raise RuntimeError(f"QEMU stopped: {self.log_tail()}")  # show why
            try:  # try the port
                with socket.create_connection(("127.0.0.1", self.gdb_port), timeout=0.5):  # open
                    return  # ready
            except OSError:  # not yet
                time.sleep(0.2)  # wait
        self.stop()  # do not leave it running
        raise TimeoutError(f"QEMU GDB server did not start on port {self.gdb_port}. Command: {' '.join(self.command())}. QEMU said: {self.log_tail()}")  # gave up, with details

    def log_tail(self) -> str:  # last QEMU messages
        try:  # file may be missing
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-1000:] or "(nothing)"  # last part
        except OSError:  # unreadable
            return "(no log)"  # say so

    def stop(self) -> None:  # stop the emulator
        if self.proc and self.proc.poll() is None:  # running
            self.proc.kill()  # stop it
            self.proc.wait(timeout=5)  # reap it
        self.proc = None  # forget it
        if getattr(self, "_log", None):  # message file open
            self._log.close()  # close it
            self._log = None  # forget it
