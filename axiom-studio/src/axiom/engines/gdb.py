"""GDB debugger session over GDB/MI: breakpoints, stepping, call stack, variables, registers, memory."""  # module purpose

from __future__ import annotations  # allow modern type hints

import queue  # thread-safe hand-off of output records
import subprocess  # run gdb
import threading  # background reader
import time  # timeouts
from dataclasses import dataclass  # simple record
from typing import Any, Callable  # types

from .discovery import find_engine  # locate arm-none-eabi-gdb
from .gdbmi import MiRecord, parse_line  # MI parser


class GdbError(RuntimeError):  # GDB answered ^error
    pass  # message comes from GDB


@dataclass  # plain record
class StopEvent:  # why the target stopped
    reason: str  # breakpoint-hit, end-stepping-range, signal-received, exited, ...
    func: str  # function name
    file: str  # source file
    line: int  # source line
    address: str  # program counter
    raw: dict[str, Any]  # full MI payload


class GdbSession:  # one running gdb process in MI mode
    """Thread-safe: a reader thread collects output; command() waits for the matching result."""  # class purpose

    def __init__(self, elf: str | None = None, exe: str | None = None, on_output: Callable[[str], None] | None = None) -> None:  # start gdb
        self.exe = exe or find_engine("gdb")  # arm-none-eabi-gdb or gdb-multiarch
        if not self.exe:  # not installed
            raise RuntimeError("GDB for Arm was not found. Install the Arm GNU Toolchain or set its path in Settings.")  # clear message
        args = [self.exe, "--interpreter=mi3", "-q", "-nx"]  # MI mode, quiet, no init files
        if elf:  # program to debug
            args.append(elf)  # load its symbols
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)  # start gdb
        self.on_output = on_output or (lambda text: None)  # console callback
        self._token = 0  # last command token
        self._lock = threading.Lock()  # one writer at a time
        self._results: dict[int, MiRecord] = {}  # result records by token
        self._result_ready = threading.Condition()  # wakes waiting commands
        self.stops: "queue.Queue[StopEvent]" = queue.Queue()  # *stopped events
        self.running = False  # true while the target runs
        self._reader = threading.Thread(target=self._read_loop, daemon=True)  # background reader
        self._reader.start()  # start reading
        self.command("-gdb-set mi-async on", timeout=10)  # commands work while the target runs
        self.command("-gdb-set confirm off", timeout=10)  # no yes/no prompts
        self.command("-gdb-set pagination off", timeout=10)  # no paging prompts

    # ---- plumbing --------------------------------------------------------------
    def _read_loop(self) -> None:  # runs in the background thread
        for line in self.proc.stdout:  # each output line
            rec = parse_line(line)  # parse it
            if rec is None:  # prompt
                continue  # ignore
            if rec.kind == "result" and rec.token is not None:  # answer to a command
                with self._result_ready:  # lock
                    self._results[rec.token] = rec  # store it
                    self._result_ready.notify_all()  # wake waiters
            elif rec.kind == "exec" and rec.cls == "running":  # target started
                self.running = True  # remember
            elif rec.kind == "exec" and rec.cls == "stopped":  # target stopped
                self.running = False  # remember
                frame = rec.payload.get("frame", {})  # where it stopped
                self.stops.put(StopEvent(rec.payload.get("reason", ""), frame.get("func", "?"), frame.get("file", ""), int(frame.get("line", 0) or 0), frame.get("addr", ""), rec.payload))  # queue it
            elif rec.kind in ("console", "target", "log"):  # text output
                self.on_output(rec.text)  # pass to the console

    def command(self, cmd: str, timeout: float = 30.0) -> dict[str, Any]:  # send one MI command and wait for ^done/^running/^error
        with self._lock:  # one writer at a time
            self._token += 1  # new token
            token = self._token  # this command's token
            self.proc.stdin.write(f"{token}{cmd}\n")  # send it
            self.proc.stdin.flush()  # push it out
        deadline = time.monotonic() + timeout  # give up after this
        with self._result_ready:  # lock
            while token not in self._results:  # not answered yet
                left = deadline - time.monotonic()  # time left
                if left <= 0 or self.proc.poll() is not None:  # timed out or gdb died
                    raise TimeoutError(f"GDB did not answer: {cmd}")  # clear error
                self._result_ready.wait(left)  # wait for the reader
            rec = self._results.pop(token)  # the answer
        if rec.cls == "error":  # GDB refused
            raise GdbError(rec.payload.get("msg", "GDB error"))  # pass the message on
        return rec.payload  # result values

    def wait_stopped(self, timeout: float = 30.0) -> StopEvent:  # block until the target stops
        return self.stops.get(timeout=timeout)  # next stop event (queue.Empty on timeout)

    # ---- connection and program -----------------------------------------------
    def connect(self, host_port: str = "localhost:3333") -> None:  # attach to OpenOCD, Renode or QEMU gdb server
        self.command(f"-target-select extended-remote {host_port}", timeout=30)  # connect
        try:  # attaching reports one *stopped event for the halted target
            self.last_attach_stop = self.wait_stopped(3)  # take it out of the queue
        except queue.Empty:  # some servers do not report it
            self.last_attach_stop = None  # nothing to drop

    def load(self) -> None:  # write the program into flash/RAM through the gdb server
        self.command("-target-download", timeout=120)  # download

    # ---- run control (F5 step into, F6 step over, F7 step return, F8 resume) ----
    def resume(self) -> None:  # F8
        self.command("-exec-continue")  # continue

    def step_into(self) -> None:  # F5
        self.command("-exec-step")  # step into

    def step_over(self) -> None:  # F6
        self.command("-exec-next")  # step over

    def step_return(self) -> None:  # F7
        self.command("-exec-finish")  # run to caller

    def pause(self) -> None:  # suspend a running target
        self.command("-exec-interrupt")  # interrupt

    def reset_halt(self) -> None:  # reset the chip and halt (OpenOCD / Renode monitor command)
        self.command('-interpreter-exec console "monitor reset halt"')  # monitor command

    # ---- breakpoints ----------------------------------------------------------
    def break_insert(self, location: str, condition: str = "") -> dict[str, Any]:  # set a breakpoint at file:line or function
        cond = f"-c \"{condition}\" " if condition else ""  # optional condition
        return self.command(f"-break-insert -h {cond}{location}").get("bkpt", {})  # hardware breakpoint (flash code)

    def break_delete(self, number: str) -> None:  # remove a breakpoint
        self.command(f"-break-delete {number}")  # delete

    def breakpoints(self) -> list[dict[str, Any]]:  # list breakpoints
        table = self.command("-break-list").get("BreakpointTable", {})  # table
        return table.get("body", [])  # rows

    # ---- inspection ------------------------------------------------------------
    def stack(self) -> list[dict[str, Any]]:  # call stack, innermost first
        return self.command("-stack-list-frames").get("stack", [])  # frames

    def locals(self) -> list[dict[str, Any]]:  # local variables of the current frame with values
        return self.command("-stack-list-variables --simple-values").get("variables", [])  # name, type, value

    def evaluate(self, expression: str) -> str:  # value of any C expression (live variables)
        return self.command(f'-data-evaluate-expression "{expression}"').get("value", "")  # value text

    def register_names(self) -> list[str]:  # names of the core registers
        return self.command("-data-list-register-names").get("register-names", [])  # names list

    def registers(self) -> dict[str, str]:  # register values, hex
        names = self.register_names()  # names by number
        values = self.command("-data-list-register-values x").get("register-values", [])  # values
        return {names[int(v["number"])]: v["value"] for v in values if int(v["number"]) < len(names) and names[int(v["number"])]}  # name -> value

    def read_memory(self, address: str, length: int) -> bytes:  # read raw memory (peripheral registers too)
        mem = self.command(f"-data-read-memory-bytes {address} {length}").get("memory", [])  # blocks
        return bytes.fromhex("".join(block.get("contents", "") for block in mem))  # joined bytes

    def close(self) -> None:  # end the session
        try:  # gdb may already be gone
            self.proc.stdin.write("-gdb-exit\n")  # polite exit (answers ^exit, so no waiting for ^done)
            self.proc.stdin.flush()  # push it out
            self.proc.wait(timeout=5)  # give it a moment
        except Exception:  # any failure
            pass  # fall through to kill
        if self.proc.poll() is None:  # still running
            self.proc.kill()  # force it
            self.proc.wait(timeout=5)  # reap it
