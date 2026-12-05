"""Live pin states while debugging: read STM32 GPIO registers through GDB and map them to schematic signals."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # pin names
from dataclasses import dataclass  # simple record
from typing import Callable  # memory reader type

from ..core.model import SystemModel  # pin map

GPIO_BASE = {  # STM32 family prefix -> (GPIOA base address, port stride)
    "STM32F4": (0x40020000, 0x400),  # F4 (AHB1)
    "STM32F7": (0x40020000, 0x400),  # F7 (AHB1)
    "STM32F1": (0x40010800, 0x400),  # F1 (APB2), different register layout
    "STM32G4": (0x48000000, 0x400),  # G4 (AHB2)
    "STM32L4": (0x48000000, 0x400),  # L4 (AHB2)
}  # end table

_PIN = re.compile(r"^P([A-K])(\d{1,2})$")  # PA6 -> A, 6


@dataclass  # plain record
class PinState:  # one live pin
    signal: str  # signal name
    pin: str  # pin name
    level: int  # 0 or 1 (input data register)
    output: int  # 0 or 1 (output data register)


def read_pin_states(model: SystemModel, mcu: str, read_word: Callable[[int], int], mcu_designator: str = "U1") -> list[PinState]:  # current levels of every assigned pin
    family = next((f for f in GPIO_BASE if mcu.upper().startswith(f)), None)  # MCU family
    if family is None or family == "STM32F1":  # F1 uses CRL/CRH layout with IDR at 0x08; handled separately later
        raise ValueError(f"Live pins not supported yet for {mcu}")  # honest refusal
    base, stride = GPIO_BASE[family]  # addresses
    part = model.part_by_designator(mcu_designator)  # MCU
    if part is None:  # no MCU
        return []  # nothing
    cache: dict[str, tuple[int, int]] = {}  # port -> (IDR, ODR)
    states = []  # result
    for pin in model.pins_for_part(part.id):  # each assigned pin
        m = _PIN.match(pin.pin)  # split it
        sig = model.signals.get(pin.signal_id)  # its signal
        if not m or not sig:  # not a GPIO
            continue  # skip
        port = m.group(1)  # port letter
        if port not in cache:  # read each port once
            addr = base + stride * (ord(port) - ord("A"))  # port base
            cache[port] = (read_word(addr + 0x10), read_word(addr + 0x14))  # IDR and ODR
        idr, odr = cache[port]  # registers
        bit = int(m.group(2))  # pin number
        states.append(PinState(sig.name, pin.pin, (idr >> bit) & 1, (odr >> bit) & 1))  # one state
    return states  # all states


def gdb_word_reader(gdb) -> Callable[[int], int]:  # adapter: GdbSession -> read_word(address)
    def read(address: int) -> int:  # read one 32-bit little-endian word
        return int.from_bytes(gdb.read_memory(f"0x{address:08x}", 4), "little")  # bytes to int
    return read  # function
