"""Wiring diagram model: devices, terminals, wires and cables, with lists, checks and links to PCB and PLC."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # wiring data is saved as JSON next to the model
import re  # parse footprint names and PLC addresses
from dataclasses import asdict, dataclass, field, fields  # plain record classes
from pathlib import Path  # file paths
from typing import Any  # generic JSON values

from ..core.model import Link, Part, Signal, new_id  # shared System Model records
from ..core.undo import Command  # undoable changes

WIRING_FILE = "wiring/wiring.json"  # where the wiring data lives inside the project folder

LIMITS = (  # stated limits shown next to every check result
    "Rule-based drawing checks only (connections, numbering, tags, PLC addresses, rough wire size). "  # what it does
    "Not a cable sizing, voltage drop, short-circuit or protective-device study, and not a compliance "  # what it does not do
    "or safety certification of any kind. A qualified person must check the real installation."  # who must check
)  # end of limits text

KINDS = {  # device kinds: default terminal names, and the 3-letter IEC 81346-2 style letter for new tags
    "breaker": (("1", "2"), "F"),  # miniature circuit breaker, single pole
    "breaker_3p": (("1", "2", "3", "4", "5", "6"), "Q"),  # motor protection or 3-pole breaker
    "contactor_coil": (("A1", "A2"), "K"),  # contactor or relay coil
    "contact_no": (("13", "14"), "K"),  # normally open auxiliary contact
    "contact_nc": (("21", "22"), "K"),  # normally closed auxiliary contact
    "main_contacts": (("1", "2", "3", "4", "5", "6"), "K"),  # 3-pole main contacts
    "pushbutton_no": (("13", "14"), "S"),  # normally open push button
    "pushbutton_nc": (("11", "12"), "S"),  # normally closed push button
    "estop": (("11", "12"), "S"),  # emergency stop (NC contact); safety function is not evaluated
    "limit_switch": (("13", "14"), "B"),  # position switch
    "sensor_pnp": (("1", "3", "4"), "B"),  # 3-wire PNP sensor: 1=+24V, 3=0V, 4=signal
    "pressure_sensor": (("1", "2", "3"), "B"),  # analog pressure transmitter: supply, 0V, signal
    "lamp": (("X1", "X2"), "P"),  # pilot light
    "solenoid": (("1", "2"), "M"),  # valve solenoid coil
    "motor_3p": (("U1", "V1", "W1", "PE"), "M"),  # three-phase motor
    "motor_dc": (("+", "-"), "M"),  # DC motor
    "power_supply": (("L", "N", "PE", "+", "-"), "T"),  # 230 V AC to 24 V DC supply
    "terminal": (("1", "2"), "X"),  # one terminal of a terminal strip (both sides are the same potential)
    "plc_input": (("I",), "A"),  # one PLC digital input point
    "plc_output": (("Q",), "A"),  # one PLC digital output point
    "plc_analog_in": (("AI",), "A"),  # one PLC analog input point
    "connector": (("1", "2"), "X"),  # plug or PCB connector (pins from the PCB)
    "generic": (("1", "2"), "A"),  # anything else
}  # end of kinds

BRIDGED_KINDS = {"terminal"}  # kinds whose terminals are all one potential (a feed-through terminal)

RATING_MIN_SECTION = ((6, 0.75), (10, 1.0), (16, 1.5), (20, 2.5), (25, 4.0), (32, 6.0), (40, 10.0), (63, 16.0))  # rough guide: breaker A -> minimum copper mm2 (indicative only)


@dataclass  # plain record
class Device:  # one symbol on a wiring page (one part can have several devices, e.g. coil + contacts)
    id: str  # unique id
    tag: str  # IEC 81346 style tag such as -K1, -S2, -X1
    kind: str = "generic"  # one of KINDS
    terminals: list[str] = field(default_factory=list)  # terminal names such as A1, A2
    description: str = ""  # function text such as "Pump motor contactor"
    page: int = 1  # sheet number
    x: float = 0.0  # position on the sheet in drawing units (QElectroTech pixels)
    y: float = 0.0  # vertical position on the sheet
    part_no: str = ""  # manufacturer part number for the BOM
    width_mm: float = 0.0  # real size for the panel layout (0 = default for the kind)
    height_mm: float = 0.0  # real height on the mounting plate
    depth_mm: float = 0.0  # real depth from the plate
    power_w: float = 0.0  # heat loss in watts, used by the cabinet heat estimate
    rating_a: float = 0.0  # current rating (breakers), used by the rough wire size check
    plc_address: str = ""  # PLC address such as %I0.0 or I0.0 (plc_* kinds)
    pcb_ref: str = ""  # PCB reference such as J2 when this device is a board connector
    strip: str = ""  # terminal strip name such as -X1 (terminal kind)
    qet_uuid: str = ""  # UUID of the element in the QElectroTech file (for re-sync)
    step_file: str = ""  # STEP model for the 3D panel view, if any


@dataclass  # plain record
class Wire:  # one conductor between two device terminals
    id: str  # unique id
    a_dev: str  # device id at end A
    a_term: str  # terminal name at end A
    b_dev: str  # device id at end B
    b_term: str  # terminal name at end B
    number: str = ""  # wire number printed on the ferrule
    signal: str = ""  # System Model signal name (net, tag and PLC symbol at once)
    section_mm2: float = 0.75  # copper cross-section
    colour: str = ""  # IEC 60757 colour code such as BU, BK, GNYE
    cable: str = ""  # cable tag (-W1) when the wire is a cable core
    qet_uuid: str = ""  # not used by QElectroTech (conductors have no UUID); kept for future use


@dataclass  # plain record
class Cable:  # one multi-core cable leaving the panel
    tag: str  # cable tag such as -W1
    type: str = ""  # cable type such as "H05VV-F 4G1.5"
    cores: int = 0  # number of cores
    length_m: float = 0.0  # length in metres


@dataclass  # plain record
class Finding:  # one check result
    severity: str  # "Error", "Warning" or "Info"
    text: str  # what is wrong, in plain words
    ref: str = ""  # device tag or wire number it refers to


def _rec(cls: type, data: dict[str, Any]) -> Any:  # build a record from a dict, ignoring unknown keys
    names = {f.name for f in fields(cls)}  # accepted field names
    return cls(**{k: v for k, v in data.items() if k in names})  # keep known keys only


class Wiring:  # one project's wiring diagrams
    """Pages of devices and wires. Saved as wiring/wiring.json and kept in step with the System Model."""  # class purpose

    def __init__(self, title: str = "Wiring") -> None:  # empty wiring
        self.title = title  # project title in QElectroTech
        self.pages: list[str] = ["Power", "Control"]  # page titles, page 1 first
        self.devices: dict[str, Device] = {}  # devices by id
        self.wires: dict[str, Wire] = {}  # wires by id
        self.cables: dict[str, Cable] = {}  # cables by tag

    # ---- editing ------------------------------------------------------
    def add_device(self, tag: str, kind: str = "generic", **kw: Any) -> Device:  # add one device symbol
        if kind not in KINDS:  # unknown kind
            raise ValueError(f"Unknown device kind {kind}")  # refuse to guess
        terms = list(kw.pop("terminals", None) or KINDS[kind][0])  # default terminals for the kind
        dev = Device(kw.pop("id", None) or new_id("dev"), tag, kind, terms, **kw)  # build the record
        self.devices[dev.id] = dev  # store it
        return dev  # give it back

    def connect(self, a: Device, a_term: str, b: Device, b_term: str, **kw: Any) -> Wire:  # add a wire
        for dev, term in ((a, a_term), (b, b_term)):  # check both ends
            if term not in dev.terminals:  # terminal does not exist
                raise ValueError(f"{dev.tag} has no terminal {term}")  # refuse
        wire = Wire(kw.pop("id", None) or new_id("wire"), a.id, a_term, b.id, b_term, **kw)  # build the wire
        self.wires[wire.id] = wire  # store it
        return wire  # give it back

    def by_tag(self, tag: str) -> list[Device]:  # all devices with one tag (coil and contacts share a tag)
        return [d for d in self.devices.values() if d.tag == tag]  # matching devices

    def next_tag(self, kind: str) -> str:  # next free tag such as -K3
        letter = KINDS.get(kind, KINDS["generic"])[1]  # class letter
        used = {int(m.group(1)) for d in self.devices.values() if (m := re.fullmatch(rf"-{letter}(\d+)", d.tag))}  # used numbers
        n = 1  # start at 1
        while n in used:  # find the first gap
            n += 1  # try the next number
        return f"-{letter}{n}"  # new tag

    def number_wires(self, start: int = 1) -> int:  # give every unnumbered wire a number, one number per potential
        pots = self.potentials()  # terminal -> potential index
        by_pot: dict[int, str] = {}  # potential -> wire number already used there
        for w in self.wires.values():  # existing numbers win
            if w.number:  # numbered already
                by_pot.setdefault(pots[(w.a_dev, w.a_term)], w.number)  # remember it
        used = {w.number for w in self.wires.values() if w.number}  # numbers in use
        n = start  # next number
        changed = 0  # how many wires got a number
        for w in sorted(self.wires.values(), key=lambda w: (self.devices[w.a_dev].page, w.id)):  # stable order by page
            if w.number:  # already numbered
                continue  # leave it
            pot = pots[(w.a_dev, w.a_term)]  # its potential
            if pot not in by_pot:  # new potential
                while str(n) in used:  # skip numbers in use
                    n += 1  # next
                by_pot[pot] = str(n)  # assign
                used.add(str(n))  # mark used
            w.number = by_pot[pot]  # same number along one potential
            changed += 1  # count it
        return changed  # number of wires changed

    # ---- connectivity ---------------------------------------------------
    def potentials(self) -> dict[tuple[str, str], int]:  # (device id, terminal) -> potential index
        parent: dict[tuple[str, str], tuple[str, str]] = {}  # union-find parents

        def find(k: tuple[str, str]) -> tuple[str, str]:  # root of a terminal
            parent.setdefault(k, k)  # new terminals are their own root
            while parent[k] != k:  # walk up
                parent[k] = parent[parent[k]]  # path halving
                k = parent[k]  # move up
            return k  # root

        def union(a: tuple[str, str], b: tuple[str, str]) -> None:  # join two terminals
            parent[find(a)] = find(b)  # link roots

        for d in self.devices.values():  # every terminal exists
            for t in d.terminals:  # each terminal
                find((d.id, t))  # register it
            if d.kind in BRIDGED_KINDS and len(d.terminals) > 1:  # feed-through terminal
                for t in d.terminals[1:]:  # join all sides
                    union((d.id, d.terminals[0]), (d.id, t))  # same potential
        for w in self.wires.values():  # each wire joins its ends
            union((w.a_dev, w.a_term), (w.b_dev, w.b_term))  # same potential
        roots: dict[tuple[str, str], int] = {}  # root -> index
        return {k: roots.setdefault(find(k), len(roots)) for k in list(parent)}  # number the potentials

    def wires_at(self, dev_id: str, term: str) -> list[Wire]:  # wires landing on one terminal
        return [w for w in self.wires.values() if (w.a_dev, w.a_term) == (dev_id, term) or (w.b_dev, w.b_term) == (dev_id, term)]  # matching wires

    # ---- reports --------------------------------------------------------
    def wire_list(self) -> list[dict[str, Any]]:  # one row per wire, for the wire list and printing ferrules
        rows = []  # result rows
        for w in sorted(self.wires.values(), key=lambda w: (_natural(w.number), w.id)):  # sorted by number
            a, b = self.devices[w.a_dev], self.devices[w.b_dev]  # end devices
            rows.append({"number": w.number, "from": f"{a.tag}:{w.a_term}", "to": f"{b.tag}:{w.b_term}", "signal": w.signal, "section_mm2": w.section_mm2, "colour": w.colour, "cable": w.cable})  # one row
        return rows  # all rows

    def terminal_list(self) -> list[dict[str, Any]]:  # one row per strip terminal: inside and outside connections
        rows = []  # result rows
        terms = [d for d in self.devices.values() if d.kind == "terminal"]  # strip terminals
        for d in sorted(terms, key=lambda d: (d.strip or d.tag, _natural(d.tag))):  # strip, then terminal number
            inside = [self._far_end(w, d.id) for w in self.wires_at(d.id, d.terminals[0])]  # panel side
            outside = [self._far_end(w, d.id) for w in self.wires_at(d.id, d.terminals[-1])]  # field side
            rows.append({"strip": d.strip or d.tag, "terminal": d.tag, "inside": ", ".join(inside), "outside": ", ".join(outside), "signal": self.signal_at(d.id, d.terminals[0])})  # one row
        return rows  # all rows

    def cable_list(self) -> list[dict[str, Any]]:  # one row per cable with its cores
        rows = []  # result rows
        for c in sorted(self.cables.values(), key=lambda c: _natural(c.tag)):  # by tag
            cores = [w for w in self.wires.values() if w.cable == c.tag]  # wires in this cable
            ends = sorted({self.devices[w.b_dev].tag for w in cores} | {self.devices[w.a_dev].tag for w in cores})  # devices it joins
            rows.append({"cable": c.tag, "type": c.type, "cores": c.cores, "used": len(cores), "length_m": c.length_m, "joins": ", ".join(ends)})  # one row
        return rows  # all rows

    def bom(self) -> list[dict[str, Any]]:  # one row per tag (devices sharing a tag are one part)
        seen: dict[str, dict[str, Any]] = {}  # tag -> row
        for d in self.devices.values():  # each device
            if d.kind.startswith("plc_") or d.kind == "connector" and d.pcb_ref:  # PLC points and PCB connectors are listed by their own workspaces
                continue  # skip them here
            row = seen.setdefault(d.tag, {"tag": d.tag, "kind": d.kind, "description": d.description, "part_no": d.part_no, "qty": 1})  # first device of a tag
            row["part_no"] = row["part_no"] or d.part_no  # any device can carry the part number
        return sorted(seen.values(), key=lambda r: _natural(r["tag"]))  # sorted by tag

    def plc_io_list(self) -> list[dict[str, Any]]:  # PLC I/O list handed to the PLC workspace (tags already exist)
        rows = []  # result rows
        for d in self.devices.values():  # each device
            if d.kind.startswith("plc_"):  # a PLC point
                rows.append({"address": d.plc_address, "symbol": self.signal_at(d.id, d.terminals[0]) or d.tag, "direction": "output" if d.kind == "plc_output" else "input", "type": "REAL" if d.kind == "plc_analog_in" else "BOOL", "device": d.tag, "comment": d.description})  # one row
        return sorted(rows, key=lambda r: _natural(r["address"]))  # sorted by address

    def signal_at(self, dev_id: str, term: str) -> str:  # signal name carried on a terminal (from any wire on its potential)
        pots = self.potentials()  # connectivity
        pot = pots.get((dev_id, term))  # this terminal's potential
        for w in self.wires.values():  # look for a named wire
            if w.signal and pots.get((w.a_dev, w.a_term)) == pot:  # same potential
                return w.signal  # found
        return ""  # unnamed

    def _far_end(self, w: Wire, here: str) -> str:  # "tag:terminal" at the other end of a wire
        if w.a_dev == here:  # we are end A
            return f"{self.devices[w.b_dev].tag}:{w.b_term}"  # end B
        return f"{self.devices[w.a_dev].tag}:{w.a_term}"  # end A

    # ---- checks ---------------------------------------------------------
    def check(self) -> list[Finding]:  # drawing rule checks; see LIMITS
        out: list[Finding] = []  # findings
        tags_by_kind: dict[str, set[str]] = {}  # tag -> kinds, for duplicate tag detection
        for d in self.devices.values():  # each device
            tags_by_kind.setdefault(d.tag, set()).add(d.kind)  # collect kinds per tag
            if not re.fullmatch(r"[-=+][A-Z]{1,3}\d+(\.\d+)?", d.tag):  # tag style check (prefix sign, letters, number)
                out.append(Finding("Warning", f"Tag {d.tag} does not look like an IEC 81346 tag such as -K1", d.tag))  # style warning
            for t in d.terminals:  # each terminal
                n = len(self.wires_at(d.id, t))  # wires on it
                if n == 0 and d.kind not in ("terminal",) and not d.kind.startswith("plc_"):  # unconnected (spare terminals and PLC points may be spare)
                    out.append(Finding("Warning", f"{d.tag}:{t} is not connected", d.tag))  # open terminal
                if n > 2:  # more than two wires under one screw
                    out.append(Finding("Warning", f"{d.tag}:{t} has {n} wires; most screw terminals take at most 2", d.tag))  # overloaded terminal
            if d.kind.startswith("plc_") and not d.plc_address:  # PLC point without address
                out.append(Finding("Error", f"PLC point {d.tag} has no address", d.tag))  # missing address
        coil_tags = {t for t, kinds in tags_by_kind.items() if "contactor_coil" in kinds}  # tags that own a coil
        for t, kinds in tags_by_kind.items():  # each tag
            if kinds & {"contact_no", "contact_nc", "main_contacts"} and t not in coil_tags:  # contact without its coil
                out.append(Finding("Error", f"{t} has contacts but no coil on any page", t))  # orphan contact
            if len([d for d in self.devices.values() if d.tag == t and d.kind == "contactor_coil"]) > 1:  # two coils share a tag
                out.append(Finding("Error", f"Tag {t} is used by two coils", t))  # duplicate coil
            if len(kinds) == 1 and next(iter(kinds)) not in ("contact_no", "contact_nc", "terminal", "connector") and len(self.by_tag(t)) > 1:  # same tag on two unrelated devices
                out.append(Finding("Error", f"Tag {t} is used by {len(self.by_tag(t))} devices of the same kind", t))  # duplicate tag
        addrs: dict[str, str] = {}  # PLC address -> tag
        for d in self.devices.values():  # each PLC point
            if d.plc_address:  # has an address
                if d.plc_address in addrs and addrs[d.plc_address] != d.tag:  # used twice
                    out.append(Finding("Error", f"PLC address {d.plc_address} is used by {addrs[d.plc_address]} and {d.tag}", d.tag))  # duplicate address
                addrs.setdefault(d.plc_address, d.tag)  # remember it
        pots = self.potentials()  # connectivity
        names_by_pot: dict[int, set[str]] = {}  # potential -> signal names on it
        for w in self.wires.values():  # each wire
            if not w.number:  # unnumbered
                out.append(Finding("Info", f"Wire {self.devices[w.a_dev].tag}:{w.a_term} to {self.devices[w.b_dev].tag}:{w.b_term} has no number", ""))  # missing number
            if w.signal:  # named
                names_by_pot.setdefault(pots[(w.a_dev, w.a_term)], set()).add(w.signal)  # collect
            for dev_id in (w.a_dev, w.b_dev):  # rough section check next to breakers
                dev = self.devices[dev_id]  # the device
                need = _min_section(dev.rating_a) if dev.kind.startswith("breaker") else 0.0  # indicative minimum
                if need and w.section_mm2 < need:  # wire too thin for the breaker
                    out.append(Finding("Warning", f"Wire {w.number or '?'} is {w.section_mm2} mm2 after {dev.tag} rated {dev.rating_a:g} A; rough guide suggests at least {need} mm2 (indicative only, depends on installation method and standard)", w.number))  # rough warning
        for pot, names in names_by_pot.items():  # each potential
            if len(names) > 1:  # two names on one potential
                out.append(Finding("Error", f"Signals {', '.join(sorted(names))} are connected together", ", ".join(sorted(names))))  # short between signals
        for c in self.cables.values():  # each cable
            used = len([w for w in self.wires.values() if w.cable == c.tag])  # cores used
            if c.cores and used > c.cores:  # too many cores
                out.append(Finding("Error", f"Cable {c.tag} has {c.cores} cores but {used} wires use it", c.tag))  # overfull cable
        return out  # all findings

    # ---- save and load --------------------------------------------------
    def to_dict(self) -> dict[str, Any]:  # JSON-ready data
        return {"schema": 1, "title": self.title, "pages": list(self.pages), "devices": [asdict(d) for d in self.devices.values()], "wires": [asdict(w) for w in self.wires.values()], "cables": [asdict(c) for c in self.cables.values()]}  # everything

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict[str, Any]) -> "Wiring":  # rebuild from JSON data
        w = cls(data.get("title", "Wiring"))  # empty wiring
        w.pages = list(data.get("pages", w.pages))  # page titles
        w.devices = {d["id"]: _rec(Device, d) for d in data.get("devices", [])}  # devices
        w.wires = {x["id"]: _rec(Wire, x) for x in data.get("wires", [])}  # wires
        w.cables = {c["tag"]: _rec(Cable, c) for c in data.get("cables", [])}  # cables
        return w  # finished

    def save(self, path: Path) -> Path:  # write to disk
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")  # write JSON
        return path  # where it went

    @classmethod  # alternative constructor
    def load(cls, path: Path) -> "Wiring":  # read from disk
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))  # parse JSON


def _natural(text: str) -> tuple:  # sort key so that 2 comes before 10 and -K2 before -K10
    return tuple(int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text or ""))  # split digits out


def _min_section(rating_a: float) -> float:  # indicative minimum copper section for a breaker rating
    for amps, mm2 in RATING_MIN_SECTION:  # ascending table
        if rating_a <= amps:  # first row that covers the rating
            return mm2  # minimum section
    return 25.0  # above the table: flag anything thinner than 25 mm2


def load_project_wiring(project) -> Wiring:  # open the project's wiring, or an empty one
    path = project.path(WIRING_FILE)  # standard location
    return Wiring.load(path) if path.exists() else Wiring(project.model.name)  # load or start empty


def save_project_wiring(project, wiring: Wiring) -> Path:  # save the project's wiring and remember the file
    project.model.files["wiring"] = WIRING_FILE  # the model knows where the wiring is
    return wiring.save(project.path(WIRING_FILE))  # write it


# ---- links to the System Model, PCB and PLC ---------------------------------

def connector_pins(part: Part) -> list[str]:  # pin names of a PCB connector part
    pins = part.props.get("pins")  # KiCad import may store pin names
    if pins:  # known pins
        return [str(p) for p in pins]  # as strings
    m = re.search(r"(\d+)x(\d+)", part.footprint or "")  # rows x pins in names such as PinHeader_1x04
    if m:  # found a size
        return [str(i) for i in range(1, int(m.group(1)) * int(m.group(2)) + 1)]  # 1..n
    m = re.search(r"_(\d+)(?:pin|P|-)", part.footprint or "", re.I)  # other footprints such as _3P
    return [str(i) for i in range(1, int(m.group(1)) + 1)] if m else ["1", "2"]  # fallback 2 pins


def import_pcb_connectors(project, wiring: Wiring) -> list[str]:  # every PCB connector becomes a wiring device (shared part)
    added = []  # tags added
    for part in project.model.parts.values():  # each part
        if not re.match(r"^(J|P|X|CN)\d+$", part.designator):  # connectors only
            continue  # skip other parts
        if any(d.pcb_ref == part.designator for d in wiring.devices.values()):  # already linked
            continue  # nothing to do
        dev = wiring.add_device(f"-X{part.designator}", "connector", terminals=connector_pins(part), description=f"PCB connector {part.designator} {part.value}".strip(), pcb_ref=part.designator, page=len(wiring.pages))  # device on the last page
        added.append(dev.tag)  # note it
        pins = {pa.pin: pa.signal_id for pa in project.model.pins if pa.part_id == part.id}  # signals on this connector's pins, if mapped
        for pin, sid in pins.items():  # mapped pins
            if pin in dev.terminals and sid in project.model.signals:  # pin exists here
                dev.description += f"; {pin}={project.model.signals[sid].name}"  # note the signal
    return added  # tags added


def sync_to_model(project, wiring: Wiring, workspace: str = "wiring") -> dict[str, list[str]]:  # push wiring into the System Model as one undo step
    """Adds a Part per tag, a Signal per wire signal name, and Links for PCB connectors and PLC points."""  # what it does
    m = project.model  # short name
    report: dict[str, list[str]] = {"parts": [], "signals": [], "links": []}  # what was added
    project.undo.begin_macro("Sync wiring to project")  # one undo step
    try:  # always close the macro
        for row in wiring.bom():  # one part per tag
            if m.part_by_designator(row["tag"]) is None:  # not in the model yet
                project.cmd_add_part(Part(new_id("part"), row["tag"], row["part_no"] or row["description"], props={"wiring": {"kind": row["kind"], "description": row["description"]}}), workspace)  # add it
                report["parts"].append(row["tag"])  # note it
        for name in sorted({w.signal for w in wiring.wires.values() if w.signal}):  # each signal name
            if m.signal_by_name(name) is None:  # new signal
                kind = "analog" if any(d.kind == "plc_analog_in" and wiring.signal_at(d.id, d.terminals[0]) == name for d in wiring.devices.values()) else "digital"  # analog if it lands on an analog input
                sig = Signal(new_id("sig"), name, kind, "From wiring diagram")  # new signal
                project.undo.push(Command(f"Add signal {name}", lambda s=sig: m.add_signal(s), lambda s=sig: m.remove_signal(s.id), workspace))  # undoable add
                report["signals"].append(name)  # note it
        existing = {(l.source, l.target) for l in m.links.values()}  # links already there
        wanted = []  # links to add
        for d in wiring.devices.values():  # each device
            if d.pcb_ref:  # PCB connector
                wanted.append(Link(new_id("link"), f"pcb:{d.pcb_ref}", f"wiring:{d.tag}", "shared", "connector"))  # PCB <-> wiring
            if d.plc_address:  # PLC point
                wanted.append(Link(new_id("link"), f"wiring:{d.tag}", f"plc:{d.plc_address}", "shared", "PLC I/O"))  # wiring <-> PLC
        for link in wanted:  # add the new ones
            if (link.source, link.target) not in existing:  # not there yet
                project.undo.push(Command(f"Link {link.source} to {link.target}", lambda l=link: m.add_link(l), lambda l=link: _remove_link(m, l.id), workspace))  # undoable add
                report["links"].append(f"{link.source} -> {link.target}")  # note it
    finally:  # always
        project.undo.end_macro()  # close the undo step
    return report  # what changed


def _remove_link(m, link_id: str) -> None:  # undo helper for links (the model has no remove_link yet)
    m.links.pop(link_id, None)  # drop it
    m.changed.emit("link", link_id)  # refresh views


def rename_signal_everywhere(wiring: Wiring, old: str, new: str) -> int:  # follow a System Model rename
    n = 0  # wires changed
    for w in wiring.wires.values():  # each wire
        if w.signal == old:  # carries the old name
            w.signal = new  # rename
            n += 1  # count
    return n  # how many


def plc_tag_csv(wiring: Wiring) -> str:  # PLC I/O list as CSV for the PLC workspace (OpenPLC style symbol table)
    lines = ["Address,Symbol,Direction,Type,Device,Comment"]  # header
    for r in wiring.plc_io_list():  # each point
        lines.append(",".join(str(r[k]).replace(",", ";") for k in ("address", "symbol", "direction", "type", "device", "comment")))  # one line
    return "\n".join(lines) + "\n"  # CSV text
