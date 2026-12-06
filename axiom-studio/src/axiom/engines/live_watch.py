"""Live watch: read variables and peripheral registers while the firmware keeps running, like the familiar IDE's live expressions."""  # module purpose

from __future__ import annotations  # allow modern type hints

import csv  # export
import struct  # decode values
import time  # timestamps
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # export path
from typing import Protocol  # memory reader interface

from .elf_symbols import Symbol  # variables from the ELF

ENGINE = "OpenOCD background memory access (Cortex-M AHB-AP)"  # label shown on the panel
LIMITS = ("Values are sampled by the probe while the CPU runs, so a 32-bit value is read in one access but a value that spans "  # honest limits, part 1
          "several words can be torn between reads. Sample rate depends on the probe (typically 20-200 reads/s); fast signals are aliased. "  # part 2
          "Local variables are not readable while running, only globals and statics.")  # part 3

TYPES: dict[str, tuple[str, int]] = {  # type name -> (struct code, size)
    "uint8": ("B", 1), "int8": ("b", 1), "uint16": ("H", 2), "int16": ("h", 2),  # small integers
    "uint32": ("I", 4), "int32": ("i", 4), "float": ("f", 4), "double": ("d", 8),  # words
    "uint64": ("Q", 8), "int64": ("q", 8),  # long integers
}  # end types


def guess_type(size: int) -> str:  # sensible default from the symbol size (DWARF types not read yet)
    return {1: "uint8", 2: "int16", 4: "int32", 8: "int64"}.get(size, "uint32")  # default


class MemoryReader(Protocol):  # anything that can read target memory (OpenOCD Tcl, GDB, fake board)
    def read_memory(self, address: int, length: int) -> bytes: ...  # raw bytes


@dataclass  # plain record
class WatchItem:  # one watched variable
    name: str  # what the user sees
    address: int  # where it lives
    type: str = "int32"  # how to decode it
    history: list[tuple[float, float]] = field(default_factory=list)  # (time, value) for the plot
    error: str = ""  # last read error, shown instead of a value

    @property  # read-only helper
    def size(self) -> int:  # bytes to read
        return TYPES[self.type][1]  # from the table

    def decode(self, raw: bytes) -> float:  # bytes -> number (Cortex-M is little-endian)
        return struct.unpack("<" + TYPES[self.type][0], raw[: self.size])[0]  # one value

    @property  # read-only helper
    def value(self) -> float | None:  # newest value
        return self.history[-1][1] if self.history else None  # or nothing yet


class LiveWatch:  # the list of watched items and one sampling step
    def __init__(self, reader: MemoryReader | None = None, keep: int = 5000) -> None:  # empty list
        self.reader = reader  # where memory comes from
        self.items: list[WatchItem] = []  # watched variables
        self.keep = keep  # points kept per item
        self.samples = 0  # completed sampling rounds

    def add_symbol(self, sym: Symbol, type_name: str | None = None) -> WatchItem:  # watch a variable from the ELF
        item = WatchItem(sym.name, sym.address, type_name or guess_type(sym.size))  # new item
        self.items.append(item)  # keep it
        return item  # for the caller

    def add_address(self, name: str, address: int, type_name: str = "uint32") -> WatchItem:  # watch a raw address (register)
        if type_name not in TYPES:  # unknown type
            raise ValueError(f"Unknown type {type_name}; use one of {', '.join(TYPES)}")  # refuse
        item = WatchItem(name, address, type_name)  # new item
        self.items.append(item)  # keep it
        return item  # for the caller

    def remove(self, name: str) -> None:  # stop watching
        self.items = [i for i in self.items if i.name != name]  # drop it

    def sample(self, now: float | None = None) -> dict[str, float]:  # read every item once
        if self.reader is None:  # not connected
            raise RuntimeError("Live watch needs a running debug connection (real board through OpenOCD, or the fake board)")  # clear message
        now = time.monotonic() if now is None else now  # timestamp
        out = {}  # name -> value
        for item in self.items:  # each item
            try:  # one bad address must not stop the others
                v = item.decode(self.reader.read_memory(item.address, item.size))  # read and decode
            except Exception as exc:  # read failed
                item.error = str(exc)  # show it
                continue  # next item
            item.error = ""  # clear old error
            item.history.append((now, v))  # keep for the plot
            del item.history[:-self.keep]  # bound memory
            out[item.name] = v  # result
        self.samples += 1  # count rounds
        return out  # values

    def write(self, name: str, value: float, writer) -> None:  # change a variable on the target (user's own click only)
        item = next(i for i in self.items if i.name == name)  # the item
        raw = struct.pack("<" + TYPES[item.type][0], int(value) if item.type != "float" and item.type != "double" else float(value))  # encode
        writer.write_memory(item.address, raw)  # send it

    def export_csv(self, path: Path) -> Path:  # every history as rows: time, name, value
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        with open(path, "w", newline="", encoding="utf-8") as f:  # write
            w = csv.writer(f)  # rows
            w.writerow(["time_s", "name", "value"])  # header
            for item in self.items:  # each item
                for t, v in item.history:  # each point
                    w.writerow([f"{t:.4f}", item.name, v])  # row
        return path  # where it went
