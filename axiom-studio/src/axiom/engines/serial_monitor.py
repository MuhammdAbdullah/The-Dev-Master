"""Serial and USB CDC monitor: read lines from a board, log them to a file, and pull numbers out for plotting."""  # module purpose

from __future__ import annotations  # allow modern type hints

import queue  # hand lines to the UI thread
import re  # find numbers in lines
import threading  # background reader
import time  # timestamps
from pathlib import Path  # log file

_NAMED = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*[=:]\s*(-?\d+(?:\.\d+)?)")  # "speed=12.5" or "rpm: 300"


def list_ports() -> list[str]:  # COM ports (Windows) or /dev/tty* (Linux)
    try:  # pyserial may be missing
        from serial.tools import list_ports as lp  # port listing
        return [p.device for p in lp.comports()]  # device names
    except ImportError:  # not installed
        return []  # nothing


def parse_values(line: str) -> dict[str, float]:  # numbers to plot from one line
    return {name: float(value) for name, value in _NAMED.findall(line)}  # name -> value


class SerialMonitor:  # one open port
    """Opens with pyserial (also accepts pyserial URLs such as loop:// for tests)."""  # class purpose

    def __init__(self, port: str, baud: int = 115200, log_path: Path | None = None) -> None:  # open the port
        import serial  # pyserial
        self.port = serial.serial_for_url(port, baudrate=baud, timeout=0.1)  # open (URL or device)
        self.lines: "queue.Queue[tuple[float, str]]" = queue.Queue()  # (time, line) for the UI
        self.series: dict[str, list[tuple[float, float]]] = {}  # plotted values by name
        self.log = open(log_path, "a", encoding="utf-8") if log_path else None  # optional log file
        self._stop = threading.Event()  # stop flag
        self._thread = threading.Thread(target=self._read, daemon=True)  # reader
        self._thread.start()  # start reading

    def _read(self) -> None:  # background reader
        buf = b""  # partial line
        while not self._stop.is_set():  # until closed
            chunk = self.port.read(256)  # read what is there
            if not chunk:  # nothing
                continue  # try again
            buf += chunk  # collect
            while b"\n" in buf:  # complete lines
                raw, buf = buf.split(b"\n", 1)  # one line
                line = raw.decode(errors="replace").rstrip("\r")  # text
                now = time.time()  # timestamp
                self.lines.put((now, line))  # to the UI
                for name, value in parse_values(line).items():  # numbers in it
                    self.series.setdefault(name, []).append((now, value))  # keep for plotting
                    del self.series[name][:-2000]  # keep the last 2000 points
                if self.log:  # logging on
                    self.log.write(f"{time.strftime('%H:%M:%S', time.localtime(now))} {line}\n")  # write line
                    self.log.flush()  # keep the file current

    def write(self, text: str) -> None:  # send text to the board
        self.port.write(text.encode())  # send

    def close(self) -> None:  # stop and close
        self._stop.set()  # stop reader
        self._thread.join(timeout=1)  # wait
        self.port.close()  # close port
        if self.log:  # logging on
            self.log.close()  # close file
