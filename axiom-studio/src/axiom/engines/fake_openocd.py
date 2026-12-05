"""A pretend OpenOCD for tests and demos with no probe: same command line, same log lines, and a Tcl port serving a fake STM32's memory.

Run as: python -m axiom.engines.fake_openocd <openocd arguments>. The scenario comes from AXIOM_FAKE_PROBE:
ok (default), none, driver, no_power, no_target, protected, verify_fail.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import os  # scenario variable
import socket  # Tcl server
import struct  # memory values
import sys  # arguments and exit code
import threading  # server thread
import time  # fake firmware clock

SCENARIO_LOGS = {  # scenario -> (exit code, log text) for one-shot runs; text copied from real OpenOCD 0.12 messages
    "none": (1, "Open On-Chip Debugger 0.12.0\nInfo : clock speed 4000 kHz\nError: open failed\n"),  # no probe
    "driver": (1, "Open On-Chip Debugger 0.12.0\nError: libusb_open() failed with LIBUSB_ERROR_ACCESS\nError: open failed\n"),  # driver missing
    "no_power": (1, "Open On-Chip Debugger 0.12.0\nInfo : STLINK V2J39M27 (API v2) VID:PID 0483:374B\nInfo : Target voltage: 0.003120\nError: target voltage may be too low for reliable debugging\nError: init mode failed (unable to connect to the target)\n"),  # unpowered
    "no_target": (1, "Open On-Chip Debugger 0.12.0\nInfo : STLINK V2J39M27 (API v2) VID:PID 0483:374B\nInfo : Target voltage: 3.264000\nError: init mode failed (unable to connect to the target)\n"),  # wiring
    "protected": (1, "Open On-Chip Debugger 0.12.0\nInfo : Target voltage: 3.264000\nInfo : stm32f4x.cpu: Cortex-M4 r0p1 processor detected\nError: stm32x device protected\nError: failed erasing sectors 0 to 1\n"),  # RDP
    "verify_fail": (1, "Open On-Chip Debugger 0.12.0\nInfo : Target voltage: 3.264000\n** Programming Started **\n** Programming Finished **\n** Verify Started **\nError: checksum mismatch - attempting binary compare\nError: Verify Failed\n"),  # verify
}  # end scenarios

OK_LOG = ("Open On-Chip Debugger 0.12.0 (fake, Axiom Studio test double)\nInfo : STLINK V2J39M27 (API v2) VID:PID 0483:374B\n"  # banner
          "Info : Target voltage: 3.264000\nInfo : [stm32f4x.cpu] Cortex-M4 r0p1 processor detected\nInfo : [stm32f4x.cpu] target has 6 breakpoints, 4 watchpoints\n")  # connect lines


class FakeTarget:  # memory of a pretend STM32F411 running the starter firmware
    def __init__(self) -> None:  # power on
        self.mem: dict[int, int] = {}  # byte address -> value
        self.t0 = time.monotonic()  # boot time
        self.halted = False  # run state
        self.symbols = {"loop_count": 0x20000000, "speed_left": 0x20000004}  # where the starter firmware's globals live in this fake

    def _tick(self) -> None:  # the "firmware" runs: counters move with time
        if self.halted:  # frozen while halted
            return  # nothing
        ms = int((time.monotonic() - self.t0) * 1000)  # elapsed time
        self._put32(self.symbols["loop_count"], ms * 10)  # loop counter
        self._put32(self.symbols["speed_left"], min(1000, ms // 5))  # ramp
        self._put32(0x40020010, 1 << 6 if (ms // 500) % 2 else 0)  # GPIOA IDR: PA6 toggles every 0.5 s
        self._put32(0x40020014, 1 << 7)  # GPIOA ODR: PA7 driven high
        self._put32(0x40000424, ms % 65536)  # TIM3 CNT counting

    def _put32(self, addr: int, value: int) -> None:  # store a little-endian word
        for i, b in enumerate(struct.pack("<I", value & 0xFFFFFFFF)):  # bytes
            self.mem[addr + i] = b  # store

    def read(self, addr: int, width: int, count: int) -> list[int]:  # read_memory semantics
        self._tick()  # update
        size = width // 8  # bytes per item
        out = []  # values
        for k in range(count):  # each item
            a = addr + k * size  # its address
            out.append(int.from_bytes(bytes(self.mem.get(a + i, 0) for i in range(size)), "little"))  # value
        return out  # values

    def write(self, addr: int, width: int, values: list[int]) -> None:  # write_memory semantics
        size = width // 8  # bytes per item
        for k, v in enumerate(values):  # each item
            for i, b in enumerate(int(v).to_bytes(size, "little")):  # bytes
                self.mem[addr + k * size + i] = b  # store


class FakeTclServer:  # serves OpenOCD's Tcl protocol for one FakeTarget
    def __init__(self, target: FakeTarget | None = None, port: int = 0) -> None:  # bind
        self.target = target or FakeTarget()  # memory
        self.sock = socket.socket()  # listener
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # quick restart
        self.sock.bind(("127.0.0.1", port))  # localhost only
        self.sock.listen(4)  # a few clients
        self.port = self.sock.getsockname()[1]  # chosen port
        self._stop = False  # stop flag
        threading.Thread(target=self._serve, daemon=True).start()  # accept loop

    def _serve(self) -> None:  # accept clients
        while not self._stop:  # until closed
            try:  # accept may fail on close
                conn, _ = self.sock.accept()  # new client
            except OSError:  # closed
                return  # done
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()  # handle it

    def _client(self, conn: socket.socket) -> None:  # answer commands until the client leaves
        buf = b""  # input
        with conn:  # close at the end
            while True:  # each command
                chunk = conn.recv(4096)  # read
                if not chunk:  # gone
                    return  # done
                buf += chunk  # collect
                while b"\x1a" in buf:  # complete commands
                    cmd, buf = buf.split(b"\x1a", 1)  # one command
                    conn.sendall(self.answer(cmd.decode()).encode() + b"\x1a")  # reply

    def answer(self, cmd: str) -> str:  # one Tcl command
        parts = cmd.replace("{", " ").replace("}", " ").split()  # words (Tcl lists flattened)
        if not parts:  # empty
            return ""  # nothing
        if parts[0] == "read_memory":  # read
            return " ".join(f"0x{v:x}" for v in self.target.read(int(parts[1], 0), int(parts[2]), int(parts[3])))  # values
        if parts[0] == "write_memory":  # write
            self.target.write(int(parts[1], 0), int(parts[2]), [int(v, 0) for v in parts[3:]])  # store
            return ""  # success is silent
        if parts[0] == "halt":  # halt
            self.target.halted = True  # freeze
            return ""  # ok
        if parts[0] == "resume":  # resume
            self.target.halted = False  # run
            return ""  # ok
        if parts[0] == "targets":  # list targets
            return "    TargetName         Type       Endian TapName            State\n 0* stm32f4x.cpu       cortex_m   little stm32f4x.cpu       " + ("halted" if self.target.halted else "running")  # table
        return f"invalid command name \"{parts[0]}\""  # like Tcl

    def close(self) -> None:  # stop serving
        self._stop = True  # flag
        self.sock.close()  # unblock accept


FAKE_EXE = "<axiom-fake-openocd>"  # program name that OpenOcd runs in-process (also works in the installed app, which has no python.exe)


def run_inprocess(argv: list[str]) -> tuple[int, str]:  # same as main() but returns (exit code, log) instead of printing
    import io  # string buffer
    buf = io.StringIO()  # captured log
    old, sys.stderr = sys.stderr, buf  # redirect OpenOCD-style stderr
    try:  # always restore
        code = main(argv)  # run
    finally:  # restore
        sys.stderr = old  # back
    return code, buf.getvalue()  # result


def main(argv: list[str]) -> int:  # behave like the openocd program for one-shot commands
    scenario = os.environ.get("AXIOM_FAKE_PROBE", "ok")  # which story to tell
    if scenario in SCENARIO_LOGS:  # a failure story
        code, log = SCENARIO_LOGS[scenario]  # its text
        sys.stderr.write(log)  # OpenOCD logs on stderr
        return code  # failure
    cmds = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-c"]  # every -c command
    sys.stderr.write(OK_LOG)  # connected
    for c in cmds:  # act on the interesting ones
        if c.startswith("program "):  # flash
            sys.stderr.write("** Programming Started **\nInfo : device id = 0x10006431\nInfo : flash size = 512 KiB\n** Programming Finished **\n** Verify Started **\n** Verified OK **\n** Resetting Target **\nshutdown command invoked\n")  # success
        elif c == "targets":  # list
            sys.stderr.write(" 0* stm32f4x.cpu       cortex_m   little stm32f4x.cpu       running\n")  # table
        elif c == "shutdown":  # exit
            sys.stderr.write("shutdown command invoked\n")  # bye
    return 0  # success


if __name__ == "__main__":  # run as a program
    sys.exit(main(sys.argv[1:]))  # exit code like OpenOCD
