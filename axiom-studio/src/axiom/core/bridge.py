"""Device Bridge: switch any part between its virtual model and real hardware, one at a time, without rewiring the project."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # simple record

from .events import Event  # notifications


@dataclass  # plain record
class BridgeEntry:  # one bridgeable item
    id: str  # unique id, for example "mcu:U1"
    label: str  # text shown to the user
    virtual: str  # what runs when virtual, for example "QEMU virtual STM32"
    real: str  # what is used when real, for example "ST-LINK over USB"
    mode: str = "virtual"  # "virtual" or "real"


class DeviceBridge:  # the list of bridgeable items and their modes
    """Workspaces read the mode before running; switching to real never starts hardware by itself."""  # class purpose

    def __init__(self) -> None:  # empty bridge
        self.entries: dict[str, BridgeEntry] = {}  # items by id
        self.changed = Event()  # emitted with (entry) after a switch

    def register(self, entry: BridgeEntry) -> BridgeEntry:  # add or keep an item
        return self.entries.setdefault(entry.id, entry)  # existing entry wins, so the user's choice survives

    def set_mode(self, entry_id: str, mode: str) -> None:  # switch one item
        if mode not in ("virtual", "real"):  # only two modes
            raise ValueError(mode)  # refuse
        entry = self.entries[entry_id]  # the item
        entry.mode = mode  # switch it
        self.changed.emit(entry)  # tell workspaces

    def mode(self, entry_id: str) -> str:  # current mode, virtual if unknown
        entry = self.entries.get(entry_id)  # the item
        return entry.mode if entry else "virtual"  # mode

    def summary(self) -> str:  # text for the top bar
        real = [e.label for e in self.entries.values() if e.mode == "real"]  # real items
        return "Device Bridge: all virtual" if not real else "Device Bridge: real " + ", ".join(real)  # one line
