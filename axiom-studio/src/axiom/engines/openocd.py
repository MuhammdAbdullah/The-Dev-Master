"""OpenOCD adapter: flash and verify over ST-LINK / CMSIS-DAP / J-Link, and run the GDB server for debugging."""  # module purpose

from __future__ import annotations  # allow modern type hints

import socket  # Tcl RPC port
import subprocess  # run openocd
import time  # waiting for the server
from dataclasses import dataclass  # simple record
from pathlib import Path  # file paths

from .discovery import find_engine  # locate openocd

PROBES = {  # probe name -> OpenOCD interface script
    "ST-LINK": "interface/stlink.cfg",  # ST-LINK V2/V3 (on Nucleo and Discovery boards)
    "CMSIS-DAP": "interface/cmsis-dap.cfg",  # DAPLink and other CMSIS-DAP probes
    "J-Link": "interface/jlink.cfg",  # SEGGER J-Link (OpenOCD's open driver)
}  # end probes

TARGETS = {  # MCU family prefix -> OpenOCD target script
    "STM32F0": "target/stm32f0x.cfg", "STM32F1": "target/stm32f1x.cfg", "STM32F2": "target/stm32f2x.cfg",  # older families
    "STM32F3": "target/stm32f3x.cfg", "STM32F4": "target/stm32f4x.cfg", "STM32F7": "target/stm32f7x.cfg",  # F series
    "STM32G0": "target/stm32g0x.cfg", "STM32G4": "target/stm32g4x.cfg", "STM32H7": "target/stm32h7x.cfg",  # G and H series
    "STM32L0": "target/stm32l0.cfg", "STM32L4": "target/stm32l4x.cfg", "STM32U5": "target/stm32u5x.cfg",  # low power
    "STM32WB": "target/stm32wbx.cfg", "LPC55": "target/lpc55xx.cfg", "MIMXRT": "target/imxrt.cfg",  # wireless and NXP
}  # end targets


def target_for(mcu: str) -> str:  # pick the OpenOCD target script for a part number such as STM32F411CEU6
    for prefix, script in TARGETS.items():  # each family
        if mcu.upper().startswith(prefix):  # match
            return script  # found
    raise ValueError(f"No OpenOCD target known for {mcu}")  # unknown family


@dataclass  # plain record
class OpenOcdConfig:  # how to reach the board
    mcu: str  # part number, for example STM32F411CEU6
    probe: str = "ST-LINK"  # probe type
    speed_khz: int = 4000  # SWD clock
    gdb_port: int = 3333  # GDB server port
    tcl_port: int = 6666  # Tcl RPC port
    telnet_port: int = 4444  # telnet port

    def base_args(self, exe: str = "openocd") -> list[str]:  # common command line
        return [exe,  # program
                "-f", PROBES[self.probe],  # probe script
                "-f", target_for(self.mcu),  # target script
                "-c", f"adapter speed {self.speed_khz}",  # SWD clock speed
                "-c", f"gdb_port {self.gdb_port}",  # GDB port
                "-c", f"tcl_port {self.tcl_port}",  # Tcl port
                "-c", f"telnet_port {self.telnet_port}"]  # telnet port

    def flash_args(self, elf: Path, exe: str = "openocd") -> list[str]:  # program, verify, reset, exit
        path = str(Path(elf)).replace("\\", "/")  # OpenOCD wants forward slashes
        return self.base_args(exe) + ["-c", f'program "{path}" verify reset exit']  # one-shot flash


class OpenOcd:  # runs openocd for flashing or as a GDB server
    """Flashing needs the user's own click; the assistant can never call flash()."""  # class purpose

    def __init__(self, config: OpenOcdConfig, exe: str | None = None) -> None:  # locate the program
        self.config = config  # board settings
        self.exe = exe or find_engine("openocd")  # path to openocd
        self.server: subprocess.Popen | None = None  # running GDB server

    def _need(self) -> str:  # make sure openocd exists
        if not self.exe:  # not installed
            raise RuntimeError("OpenOCD was not found. It ships with the Axiom Studio installer, or set its path in Settings.")  # clear message
        return self.exe  # path

    def flash(self, elf: Path, timeout: int = 120) -> str:  # write firmware to the real board and verify it
        proc = subprocess.run(self.config.flash_args(elf, self._need()), capture_output=True, text=True, timeout=timeout)  # run it
        log = proc.stdout + proc.stderr  # OpenOCD logs to stderr
        if proc.returncode != 0 or "Verified OK" not in log:  # failed
            raise RuntimeError(f"Flash failed:\n{log.strip()[-2000:]}")  # last part of the log
        return log  # full log for the Console

    def start_server(self, wait_s: float = 10.0) -> None:  # start the GDB server for live debugging
        self.server = subprocess.Popen(self.config.base_args(self._need()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)  # start it
        deadline = time.monotonic() + wait_s  # give it time
        while time.monotonic() < deadline:  # wait for the GDB port
            if self.server.poll() is not None:  # exited early (no probe, wrong target)
                raise RuntimeError(f"OpenOCD stopped: {self.server.stdout.read()[-2000:]}")  # show why
            try:  # try to connect
                with socket.create_connection(("127.0.0.1", self.config.gdb_port), timeout=0.5):  # port open
                    return  # ready
            except OSError:  # not yet
                time.sleep(0.2)  # wait a little
        raise TimeoutError("OpenOCD GDB server did not start")  # gave up

    def stop_server(self) -> None:  # stop the GDB server
        if self.server and self.server.poll() is None:  # running
            self.server.terminate()  # ask it to stop
            self.server.wait(timeout=5)  # reap it
        self.server = None  # forget it


class TclClient:  # talks to OpenOCD's Tcl RPC port (commands end with 0x1a)
    """Used for reset, halt and reading peripheral registers while the GDB session runs."""  # class purpose

    TERM = b"\x1a"  # message terminator

    def __init__(self, host: str = "127.0.0.1", port: int = 6666, timeout: float = 5.0) -> None:  # connect
        self.sock = socket.create_connection((host, port), timeout=timeout)  # TCP connection

    def call(self, command: str) -> str:  # send one command and return its text answer
        self.sock.sendall(command.encode() + self.TERM)  # send
        data = b""  # answer bytes
        while not data.endswith(self.TERM):  # until terminator
            chunk = self.sock.recv(4096)  # read
            if not chunk:  # connection closed
                break  # stop
            data += chunk  # collect
        return data.rstrip(self.TERM).decode(errors="replace")  # answer text

    def read_word(self, address: int) -> int:  # read one 32-bit word (for example a GPIO IDR register)
        text = self.call(f"read_memory 0x{address:08x} 32 1")  # OpenOCD 0.12 command
        return int(text.split()[0], 0)  # first value

    def close(self) -> None:  # close the connection
        self.sock.close()  # done
