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


def list_port_details() -> list[dict[str, str]]:  # ports with USB ids and names, so the user can tell the board from the probe
    try:  # pyserial may be missing
        from serial.tools import list_ports as lp  # port listing
    except ImportError:  # not installed
        return []  # nothing
    out = []  # rows
    for p in lp.comports():  # each port
        usb = f"{p.vid:04X}:{p.pid:04X}" if p.vid is not None else ""  # USB id when it is a USB device
        out.append({"port": p.device, "description": p.description or "", "usb": usb, "serial": p.serial_number or ""})  # one row
    return out  # rows


def hexdump(data: bytes, start: int = 0) -> str:  # classic 16-bytes-per-row hex view
    rows = []  # lines
    for off in range(0, len(data), 16):  # each row
        chunk = data[off:off + 16]  # 16 bytes
        hexes = " ".join(f"{b:02X}" for b in chunk)  # hex part
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)  # printable part
        rows.append(f"{start + off:08X}  {hexes:<47}  {text}")  # one row
    return "\n".join(rows)  # all rows


LINE_ENDINGS = {"LF": "\n", "CR LF": "\r\n", "CR": "\r", "None": ""}  # choices for Send


def parse_values(line: str) -> dict[str, float]:  # numbers to plot from one line
    return {name: float(value) for name, value in _NAMED.findall(line)}  # name -> value


class SerialMonitor:  # one open port
    """Opens with pyserial (also accepts pyserial URLs such as loop:// for tests)."""  # class purpose

    def __init__(self, port: str, baud: int = 115200, log_path: Path | None = None, port_obj=None) -> None:  # open the port
        if port_obj is None:  # a real port or a pyserial URL
            import serial  # pyserial
            port_obj = serial.serial_for_url(port, baudrate=baud, timeout=0.1)  # open (URL or device)
        self.port = port_obj  # anything with read(n), write(b) and close()
        self.raw: list[tuple[float, str, bytes]] = []  # (time, "rx"/"tx", bytes) for the hex view
        self.rx_bytes = 0  # received byte count
        self.tx_bytes = 0  # sent byte count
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
            self.rx_bytes += len(chunk)  # count
            self.raw.append((time.time(), "rx", bytes(chunk)))  # keep for the hex view
            del self.raw[:-4000]  # bounded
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
        data = text.encode()  # bytes
        self.port.write(data)  # send
        self.tx_bytes += len(data)  # count
        self.raw.append((time.time(), "tx", data))  # keep for the hex view

    def send_line(self, text: str, ending: str = "LF") -> None:  # Send box: text plus the chosen line ending
        self.write(text + LINE_ENDINGS.get(ending, "\n"))  # send

    def hex_view(self, direction: str = "rx", last: int = 512) -> str:  # last bytes in one direction as a hex dump
        data = b"".join(b for _t, d, b in self.raw if d == direction)[-last:]  # newest bytes
        return hexdump(data)  # formatted

    def close(self) -> None:  # stop and close
        self._stop.set()  # stop reader
        self._thread.join(timeout=1)  # wait
        self.port.close()  # close port
        if self.log:  # logging on
            self.log.close()  # close file
