"""Editable schematic: symbols, wires, junctions, net labels, power ports and no-connect flags, saved as a KiCad .kicad_sch file.

Connectivity, annotation, the electrical rules check (ERC), the BOM and the SPICE netlist are computed here, so the
editor works without KiCad installed. Files are written in the KiCad 7 format, which KiCad 7, 8 and 9 all open.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # snapshots for undo
import re  # reference parsing
import uuid as uuidlib  # KiCad item ids
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # file paths

from .. import sexpr  # KiCad S-expression reader and writer
from . import geom  # point helpers
from .library import Library, LibPin, LibSymbol, symbol_from_node  # parts to place

S = sexpr.Sym  # short name for bare words
SCH_FILE_VERSION = 20230121  # KiCad 7 schematic format (KiCad 8 and 9 open it and upgrade on save)
GRID = 1.27  # default schematic grid in mm (50 mil), as KiCad and most schematic tools use


def new_uuid() -> str:  # fresh KiCad id
    return str(uuidlib.uuid4())  # random UUID


# ---------------------------------------------------------------- items
@dataclass  # plain record
class SchField:  # one text field of a placed symbol (Reference, Value, Footprint, ...)
    name: str  # field name
    value: str  # field text
    x: float = 0.0  # absolute position
    y: float = 0.0  # absolute position
    angle: float = 0.0  # text angle
    hidden: bool = False  # hidden on the sheet


@dataclass  # plain record
class SchSymbol:  # one placed symbol
    lib_id: str  # library id such as Device:R
    x: float  # position (mm)
    y: float  # position (mm)
    rot: float = 0.0  # rotation in degrees, counter-clockwise on screen
    mirror: str = ""  # "", "x" (flip top to bottom) or "y" (flip left to right)
    unit: int = 1  # unit (gate) number
    fields: list[SchField] = field(default_factory=list)  # text fields
    uuid: str = field(default_factory=new_uuid)  # KiCad id
    in_bom: bool = True  # include in the bill of materials
    on_board: bool = True  # include on the PCB
    dnp: bool = False  # do not populate
    pin_uuids: dict[str, str] = field(default_factory=dict)  # pin number -> KiCad pin id

    def get(self, name: str, default: str = "") -> str:  # field value by name
        for f in self.fields:  # each field
            if f.name == name:  # match
                return f.value  # its value
        return default  # missing

    def set(self, name: str, value: str) -> None:  # set (or add) a field
        for f in self.fields:  # each field
            if f.name == name:  # match
                f.value = value  # change it
                return  # done
        self.fields.append(SchField(name, value, self.x, self.y, 0.0, True))  # new hidden field

    @property  # computed
    def ref(self) -> str:  # reference designator such as R1
        return self.get("Reference")  # field value

    @property  # computed
    def value(self) -> str:  # value such as 10k
        return self.get("Value")  # field value

    @property  # computed
    def footprint(self) -> str:  # footprint id such as Resistor_SMD:R_0805_2012Metric
        return self.get("Footprint")  # field value


@dataclass  # plain record
class Wire:  # one straight wire (or bus) segment
    a: tuple[float, float]  # start point
    b: tuple[float, float]  # end point
    bus: bool = False  # bus instead of wire
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class Junction:  # dot joining crossing wires
    at: tuple[float, float]  # position
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class NetLabel:  # net label, global label or hierarchical label
    text: str  # net name
    at: tuple[float, float]  # connection point
    kind: str = "label"  # label, global_label or hierarchical_label
    rot: float = 0.0  # text angle
    shape: str = "input"  # global label shape (input, output, bidirectional, passive)
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class NoConnect:  # "not connected" cross on a pin
    at: tuple[float, float]  # position
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class SchText:  # free text note
    text: str  # the note
    at: tuple[float, float]  # position
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class PinRef:  # one pin in a net
    ref: str  # owner reference
    number: str  # pin number
    name: str  # pin name
    etype: str  # electrical type
    at: tuple[float, float]  # world position
    symbol_uuid: str  # owner id


@dataclass  # plain record
class Net:  # one electrical net
    name: str  # net name
    pins: list[PinRef] = field(default_factory=list)  # pins on it
    points: set = field(default_factory=set)  # every connection point key on it (for highlighting)
    named: bool = False  # name came from a label or power port (not automatic)
    kicad_name: str = ""  # the name KiCad gives this net (local labels get a "/" sheet prefix)


@dataclass  # plain record
class Violation:  # one ERC result
    severity: str  # error or warning
    rule: str  # short rule name
    message: str  # plain explanation
    at: tuple[float, float] | None = None  # where to look (mm)
    refs: tuple[str, ...] = ()  # parts involved


# ---------------------------------------------------------------- document
class Schematic:  # one schematic sheet
    """Holds every item of one sheet and turns it into nets, checks and files."""  # class purpose

    def __init__(self, library: Library | None = None) -> None:  # empty sheet
        from .library import default_library  # shared library
        self.library = library or default_library()  # where symbols come from
        self.uuid = new_uuid()  # sheet id
        self.paper = "A4"  # sheet size
        self.title = ""  # title block title
        self.project_name = "axiom"  # KiCad project name used in symbol instances
        self.lib_symbols: dict[str, list] = {}  # embedded library symbols by lib id (KiCad keeps a copy in every schematic)
        self.symbols: list[SchSymbol] = []  # placed symbols
        self.wires: list[Wire] = []  # wires and buses
        self.junctions: list[Junction] = []  # junction dots
        self.labels: list[NetLabel] = []  # labels
        self.no_connects: list[NoConnect] = []  # no-connect flags
        self.texts: list[SchText] = []  # notes
        self.other: list[list] = []  # items Axiom does not edit yet (sheets, images, shapes), kept as they were
        self._lib_cache: dict[str, LibSymbol] = {}  # parsed embedded symbols

    # ---- library symbols -----------------------------------------------------
    def lib_symbol(self, lib_id: str) -> LibSymbol | None:  # the symbol drawing used by this sheet
        if lib_id in self._lib_cache:  # parsed already
            return self._lib_cache[lib_id]  # reuse
        node = self.lib_symbols.get(lib_id)  # embedded copy
        if node is not None:  # the sheet has its own copy (KiCad behaviour: the sheet is self-contained)
            lib, _, name = lib_id.partition(":")  # split the id
            tmp = copy.deepcopy(node)  # do not change the stored node
            tmp[1] = name  # library-local name for parsing
            sym = symbol_from_node(tmp, lib)  # parse it
        else:  # not embedded yet: take it from the library
            sym = self.library.symbol(lib_id)  # library lookup
            if sym is None:  # unknown symbol
                return None  # caller shows a placeholder
            self.lib_symbols[lib_id] = copy.deepcopy(sym.raw)  # embed it
        self._lib_cache[lib_id] = sym  # cache
        return sym  # parsed symbol

    # ---- geometry --------------------------------------------------------------
    @staticmethod  # no instance needed
    def to_world(sym: SchSymbol, lx: float, ly: float) -> tuple[float, float]:  # library point (y up) -> sheet point (y down)
        x, y = lx, -ly  # flip y: libraries draw y up, sheets y down
        x, y = geom.rotate(x, y, sym.rot)  # rotate as placed
        if sym.mirror == "x":  # flipped top to bottom
            y = -y  # mirror about the x axis
        elif sym.mirror == "y":  # flipped left to right
            x = -x  # mirror about the y axis
        return (round(sym.x + x, 4), round(sym.y + y, 4))  # translate to the symbol position

    def pins_of(self, sym: SchSymbol) -> list[tuple[LibPin, tuple[float, float]]]:  # every pin of a placed symbol with its world position
        lib = self.lib_symbol(sym.lib_id)  # its drawing
        if lib is None:  # unknown symbol
            return []  # no pins
        return [(p, self.to_world(sym, p.x, p.y)) for p in lib.unit_pins(sym.unit)]  # pins of the placed unit

    def bbox(self, sym: SchSymbol) -> tuple[float, float, float, float]:  # world bounding box of a symbol body and pins
        lib = self.lib_symbol(sym.lib_id)  # its drawing
        pts = [(sym.x, sym.y)]  # at least its anchor
        if lib:  # known symbol
            for g in lib.unit_graphics(sym.unit):  # body drawing
                if g.kind == "circle":  # circles: use the square around them
                    (cx, cy), (rx, _ry) = g.pts  # centre and rim
                    r = abs(rx - cx)  # radius
                    pts += [self.to_world(sym, cx - r, cy - r), self.to_world(sym, cx + r, cy + r)]  # corners
                elif g.kind != "text":  # lines, boxes, arcs
                    pts += [self.to_world(sym, x, y) for x, y in g.pts]  # every point
            pts += [w for _p, w in self.pins_of(sym)]  # pin ends
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]  # coordinates
        return (min(xs), min(ys), max(xs), max(ys))  # box

    # ---- editing helpers ---------------------------------------------------------
    def place(self, lib_id: str, x: float, y: float, rot: float = 0.0, mirror: str = "", unit: int = 1, value: str | None = None, footprint: str | None = None) -> SchSymbol:  # add a symbol from the library
        lib = self.lib_symbol(lib_id)  # its drawing (embeds it)
        if lib is None:  # unknown id
            raise KeyError(f"Symbol {lib_id} is not in the library")  # clear error
        sym = SchSymbol(lib_id, x, y, rot, mirror, unit)  # new symbol
        offsets = {"Reference": (2.54, -1.27), "Value": (2.54, 1.27)}  # fields beside the body, like KiCad's autoplace
        for name in ("Reference", "Value", "Footprint", "Datasheet"):  # standard fields first
            val = lib.props.get(name, "")  # library default
            if name == "Reference":  # new references end with ?
                val = val + ("" if lib.power else "?")  # e.g. R? (power ports keep #PWR and get a number on annotate)
                if lib.power:  # power ports
                    val = "#PWR?" if lib.prefix.startswith("#PWR") else lib.prefix + "?"  # numbered later
            if name == "Value" and value is not None:  # caller chose a value
                val = value  # use it
            if name == "Footprint" and footprint is not None:  # caller chose a footprint
                val = footprint  # use it
            bx, by = self.bbox(sym)[2], sym.y  # right edge of the body
            dx, dy = offsets.get(name, (0.0, 0.0))  # offset
            hidden = name in ("Footprint", "Datasheet") or (lib.power and name == "Reference")  # hidden fields
            pos = (bx + 1.27, by + dy) if name in offsets else (sym.x, sym.y)  # text position
            if lib.power and name == "Value":  # power ports show their name above or below the symbol
                top = self.bbox(sym)  # body box
                pos = (sym.x, top[1] - 1.27) if lib.pins and lib.pins[0].angle == 90 else (sym.x, top[3] + 1.27)  # outside the arrow or ground
            sym.fields.append(SchField(name, val, pos[0], pos[1], 0.0, hidden))  # add the field
        for key in ("Sim.Device", "Sim.Type", "Sim.Params", "Sim.Pins"):  # simulation fields from the library
            if key in lib.props:  # present
                sym.fields.append(SchField(key, lib.props[key], sym.x, sym.y, 0.0, True))  # copy it
        sym.pin_uuids = {p.number: new_uuid() for p in lib.pins}  # pin ids
        self.symbols.append(sym)  # add it
        return sym  # new symbol

    def add_wire(self, pts: list[tuple[float, float]]) -> list[Wire]:  # add a wire through several points
        out = []  # new wires
        for a, b in zip(pts, pts[1:]):  # each leg
            if not geom.same(a, b):  # skip zero-length legs
                out.append(Wire(a, b))  # new wire
        self.wires += out  # add them
        self.add_needed_junctions()  # dots where a wire end meets the middle of another
        self.split_wires()  # store T joins the way KiCad does
        return out  # new wires

    def split_wires(self) -> None:  # break wires where another wire ends or a dot sits on their middle (KiCad stores T joins this way)
        changed = True  # loop until nothing splits
        while changed:  # repeat
            changed = False  # assume done
            points = [w.a for w in self.wires if not w.bus] + [w.b for w in self.wires if not w.bus] + [j.at for j in self.junctions]  # split points
            for w in list(self.wires):  # each wire
                if w.bus:  # buses are left alone
                    continue  # next
                for p in points:  # each candidate point
                    if geom.on_segment(p, w.a, w.b) and not geom.same(p, w.a) and not geom.same(p, w.b):  # on the middle
                        self.wires.remove(w)  # replace the wire
                        self.wires += [Wire(w.a, p), Wire(p, w.b)]  # by two halves
                        changed = True  # look again
                        break  # next wire list
                if changed:  # list changed
                    break  # restart the scan

    def add_needed_junctions(self) -> None:  # KiCad draws a dot where three or more wire ends or a T meet
        points: dict[tuple, int] = {}  # point -> number of wire ends there
        for w in self.wires:  # each wire
            for p in (w.a, w.b):  # both ends
                k = _key(p)  # rounded point
                points[k] = points.get(k, 0) + 1  # count
        ends = dict(points)  # wire ends only (dots go on wire ends, never on a bare pin)
        for sym in self.symbols:  # pins also count as connections
            for _pin, at in self.pins_of(sym):  # each pin
                if _key(at) in points:  # only where a wire ends
                    points[_key(at)] += 1  # count
        have = {_key(j.at) for j in self.junctions}  # existing dots
        for k, count in points.items():  # each wire end point
            p = (k[0] / 1000, k[1] / 1000)  # back to mm
            on_middle = any(geom.on_segment(p, w.a, w.b) and not geom.same(p, w.a) and not geom.same(p, w.b) for w in self.wires)  # ends on the middle of a wire
            if (count >= 3 or (on_middle and count >= 1)) and k not in have:  # needs a dot
                self.junctions.append(Junction(p))  # add one
                have.add(k)  # remember it

    def remove(self, items: list) -> None:  # delete items of any kind
        ids = {id(i) for i in items}  # identities
        for name in ("symbols", "wires", "junctions", "labels", "no_connects", "texts"):  # each list
            setattr(self, name, [i for i in getattr(self, name) if id(i) not in ids])  # keep the rest

    def move(self, items: list, dx: float, dy: float) -> None:  # move items (wires attached to moved pins are not dragged; use drag instead)
        for i in items:  # each item
            if isinstance(i, SchSymbol):  # a symbol and its fields
                i.x, i.y = round(i.x + dx, 4), round(i.y + dy, 4)  # move it
                for f in i.fields:  # fields move with it
                    f.x, f.y = round(f.x + dx, 4), round(f.y + dy, 4)  # move field
            elif isinstance(i, Wire):  # a wire
                i.a, i.b = (i.a[0] + dx, i.a[1] + dy), (i.b[0] + dx, i.b[1] + dy)  # move both ends
            elif hasattr(i, "at"):  # junction, label, flag, text
                i.at = (round(i.at[0] + dx, 4), round(i.at[1] + dy, 4))  # move it

    def rotate(self, sym: SchSymbol, ccw: bool = True) -> None:  # turn a symbol by 90 degrees about its anchor
        sym.rot = (sym.rot + (90 if ccw else -90)) % 360  # new angle
        for f in sym.fields:  # fields turn with it
            dx, dy = geom.rotate(f.x - sym.x, f.y - sym.y, 90 if ccw else -90)  # new offset
            f.x, f.y = round(sym.x + dx, 4), round(sym.y + dy, 4)  # place it
            f.angle = 90.0 if f.angle == 0 else 0.0  # keep text readable (KiCad only uses 0 and 90)

    def mirror(self, sym: SchSymbol, axis: str) -> None:  # flip a symbol ("x": top to bottom, "y": left to right)
        if sym.mirror == axis:  # flipped already: flip back
            sym.mirror = ""  # normal
        elif sym.mirror == "":  # normal
            sym.mirror = axis  # flipped
        else:  # flipped the other way: both flips equal a 180 degree turn
            sym.mirror = ""  # no flip
            sym.rot = (sym.rot + 180) % 360  # half turn
        for f in sym.fields:  # fields flip with it
            if axis == "x":  # top to bottom
                f.y = round(2 * sym.y - f.y, 4)  # mirror y
            else:  # left to right
                f.x = round(2 * sym.x - f.x, 4)  # mirror x

    def item_at(self, p: tuple[float, float], tol: float = 0.8):  # the item under the pointer (for selection)
        for lab in reversed(self.labels):  # labels on top
            if abs(lab.at[0] - p[0]) < tol * 3 and abs(lab.at[1] - p[1]) < tol * 1.5:  # near the label text start
                return lab  # found
        for nc in self.no_connects:  # flags
            if geom.same(nc.at, p, tol):  # close
                return nc  # found
        for j in self.junctions:  # dots
            if geom.same(j.at, p, tol / 2):  # close
                return j  # found
        for w in reversed(self.wires):  # wires
            if geom.dist_point_segment(p, w.a, w.b) < tol / 2:  # close to the line
                return w  # found
        for sym in reversed(self.symbols):  # symbols last (largest)
            x0, y0, x1, y1 = self.bbox(sym)  # its box
            if x0 - tol / 2 <= p[0] <= x1 + tol / 2 and y0 - tol / 2 <= p[1] <= y1 + tol / 2:  # inside
                return sym  # found
        return None  # empty space

    # ---- snapshots (undo) --------------------------------------------------------
    def snapshot(self) -> dict:  # copy of every editable list
        return copy.deepcopy({k: getattr(self, k) for k in ("symbols", "wires", "junctions", "labels", "no_connects", "texts", "lib_symbols", "other")})  # deep copy

    def restore(self, snap: dict) -> None:  # go back to a snapshot
        for k, v in copy.deepcopy(snap).items():  # each list
            setattr(self, k, v)  # put it back
        self._lib_cache.clear()  # embedded symbols may have changed

    # ---- connectivity ----------------------------------------------------------
    def nets(self) -> list[Net]:  # every net on the sheet
        parent: dict = {}  # union-find parent of each point key

        def find(k):  # root of a point
            parent.setdefault(k, k)  # new point
            while parent[k] != k:  # walk up
                parent[k] = parent[parent[k]]  # path halving
                k = parent[k]  # next
            return k  # root

        def union(a, b) -> None:  # join two points
            ra, rb = find(a), find(b)  # roots
            if ra != rb:  # different groups
                parent[ra] = rb  # join them

        pins: list[tuple[PinRef, tuple]] = []  # every pin with its point key
        power_names: dict = {}  # point key -> power net name
        for sym in self.symbols:  # each symbol
            lib = self.lib_symbol(sym.lib_id)  # its drawing
            for pin, at in self.pins_of(sym):  # each pin
                k = _key(at)  # point key
                find(k)  # register it
                if lib and lib.power and pin.etype == "power_in":  # power port (hidden power input pin): its value names a global net
                    power_names[k] = sym.value  # remember the name (PWR_FLAG has a power output pin, so it names nothing, as in KiCad)
                elif pin.hidden and pin.etype == "power_in":  # hidden power pin: KiCad joins it to the global net of its name
                    power_names[k] = pin.name  # implicit power net
                    pins.append((PinRef(sym.ref, pin.number, pin.name, pin.etype, at, sym.uuid), k))  # still a pin of the part
                else:  # normal pin
                    pins.append((PinRef(sym.ref, pin.number, pin.name, pin.etype, at, sym.uuid), k))  # remember the pin
        ends = []  # every point that can join a wire
        for w in self.wires:  # each wire
            if w.bus:  # buses carry no single net
                continue  # skip
            union(_key(w.a), _key(w.b))  # both ends are one net
        t_points = [w.a for w in self.wires if not w.bus] + [w.b for w in self.wires if not w.bus] + [j.at for j in self.junctions]  # wire ends and junction dots (pins on the middle of a wire do not connect, as in KiCad)
        for w in self.wires:  # T connections: a wire end or junction on the middle of a wire joins it
            if w.bus:  # skip buses
                continue  # next
            for p in t_points:  # every wire end and dot
                if geom.on_segment(p, w.a, w.b):  # lies on the wire
                    union(_key(p), _key(w.a))  # same net
        for lab in self.labels:  # labels connect where they touch
            k = _key(lab.at)  # their point
            find(k)  # register it
            for w in self.wires:  # attach to a wire under the label point
                if not w.bus and geom.on_segment(lab.at, w.a, w.b):  # on this wire
                    union(k, _key(w.a))  # same net
            ends.append(k)  # remember
        by_name: dict[str, list] = {}  # labels and power ports with the same name join (one sheet: local = global)
        for lab in self.labels:  # labels
            by_name.setdefault(lab.text, []).append(_key(lab.at))  # group by text
        for k, name in power_names.items():  # power ports
            by_name.setdefault(name, []).append(k)  # group by net name
        for keys in by_name.values():  # each name
            for k in keys[1:]:  # join all to the first
                union(keys[0], k)  # same net
        groups: dict = {}  # root -> Net
        for k in list(parent):  # every point
            r = find(k)  # its root
            groups.setdefault(r, Net("")).points.add(k)  # collect points
        for pin, k in pins:  # place pins in their nets
            groups[find(k)].pins.append(pin)  # add the pin
        names_at: dict = {}  # root -> (priority, name)
        for k, name in power_names.items():  # power names win
            names_at[find(k)] = min(names_at.get(find(k), (9, "")), (0, name))  # priority 0
        for lab in self.labels:  # then global, then local labels
            pr = 1 if lab.kind == "global_label" else 2  # priority
            r = find(_key(lab.at))  # its net
            names_at[r] = min(names_at.get(r, (9, "")), (pr, lab.text))  # keep the best name
        out = []  # finished nets
        for r, net in groups.items():  # each group
            if not net.pins and r not in names_at:  # bare wires with nothing on them
                continue  # not a net
            if r in names_at:  # named by a label or power port
                net.name, net.named = names_at[r][1], True  # use it
                net.kicad_name = ("/" if names_at[r][0] == 2 else "") + net.name  # KiCad prefixes local labels with the sheet path
            elif net.pins:  # automatic name, KiCad style
                first = sorted(net.pins, key=lambda p: (_ref_sort(p.ref), _pin_sort(p.number)))[0]  # lowest reference and pin
                named_pin = first.name not in ("~", "")  # pin has a name
                if len(net.pins) > 1:  # a real net
                    net.name = f"Net-({first.ref}-{first.name})" if named_pin else f"Net-({first.ref}-Pad{first.number})"  # KiCad 7 naming
                else:  # a lone pin
                    net.name = f"unconnected-({first.ref}-{first.name}-Pad{first.number})" if named_pin else f"unconnected-({first.ref}-Pad{first.number})"  # KiCad 7 naming
            net.kicad_name = net.kicad_name or net.name  # automatic names are the same in KiCad
            out.append(net)  # keep it
        return sorted(out, key=lambda n: n.name)  # by name

    def net_at(self, p: tuple[float, float]) -> Net | None:  # the net touching a point
        k = _key(p)  # point key
        for net in self.nets():  # each net
            if k in net.points:  # touches it
                return net  # found
        return None  # nothing there

    # ---- annotation ------------------------------------------------------------
    def annotate(self, reset: bool = False, order: str = "across") -> list[tuple[str, str]]:  # give every part a number; returns (old, new) pairs
        changes = []  # what changed
        used: dict[str, set[int]] = {}  # prefix -> numbers in use
        todo = []  # symbols needing a number
        for sym in self.symbols:  # each symbol
            m = re.match(r"^(#?[A-Za-z_]+)(\d+|\?)$", sym.ref)  # prefix and number
            if not m:  # odd reference
                continue  # leave it
            if reset or m.group(2) == "?":  # needs a number
                todo.append((sym, m.group(1)))  # queue it
            else:  # keep its number
                used.setdefault(m.group(1), set()).add(int(m.group(2)))  # mark used
        key = (lambda s: (round(s[0].x, 1), round(s[0].y, 1))) if order == "across" else (lambda s: (round(s[0].y, 1), round(s[0].x, 1)))  # sort order (KiCad default: by x, then y)
        if reset:  # start from 1
            used = {}  # forget numbers
        for sym, prefix in sorted(todo, key=key):  # in sheet order
            n = 1  # first candidate
            while n in used.setdefault(prefix, set()):  # skip numbers in use
                n += 1  # next
            used[prefix].add(n)  # take it
            old = sym.ref  # before
            sym.set("Reference", f"{prefix}{n}")  # new reference
            changes.append((old, sym.ref))  # record it
        return changes  # what changed

    # ---- electrical rules check ----------------------------------------------------
    def erc(self) -> list[Violation]:  # Axiom's own rules check (KiCad-style rules; run KiCad's ERC too for the full set)
        out: list[Violation] = []  # results
        refs: dict[str, list[SchSymbol]] = {}  # reference -> symbols
        for sym in self.symbols:  # each symbol
            lib = self.lib_symbol(sym.lib_id)  # its drawing
            if lib is None:  # missing in library and file
                out.append(Violation("error", "missing_symbol", f"{sym.ref}: symbol {sym.lib_id} not found in the library", (sym.x, sym.y), (sym.ref,)))  # report
                continue  # next
            if sym.ref.endswith("?"):  # not annotated
                out.append(Violation("error", "unannotated", f"{sym.ref} ({sym.value}) is not annotated", (sym.x, sym.y), (sym.ref,)))  # report
            elif not lib.power:  # real part
                refs.setdefault(sym.ref, []).append(sym)  # group by reference
                if not sym.footprint and sym.on_board:  # PCB needs a footprint
                    out.append(Violation("warning", "no_footprint", f"{sym.ref} has no footprint, so it cannot go on the board", (sym.x, sym.y), (sym.ref,)))  # report
        for ref, syms in refs.items():  # duplicates
            if len({s.unit for s in syms}) < len(syms):  # same reference and unit twice
                out.append(Violation("error", "duplicate_reference", f"Reference {ref} is used {len(syms)} times", (syms[1].x, syms[1].y), (ref,)))  # report
        nc_points = {_key(n.at) for n in self.no_connects}  # flagged points
        nets = self.nets()  # connectivity
        for net in nets:  # each net
            kinds = [p.etype for p in net.pins]  # pin types
            if len(net.pins) == 1 and not net.named:  # a lone pin
                pin = net.pins[0]  # the pin
                if _key(pin.at) not in nc_points and pin.etype != "no_connect":  # not flagged
                    out.append(Violation("error", "pin_not_connected", f"Pin {pin.number} ({pin.name}) of {pin.ref} is not connected", pin.at, (pin.ref,)))  # report
            elif len(net.pins) == 1 and net.named and not _power_net(net) and _has_label_only(self, net):  # a label used once with one pin
                pass  # allowed: a single pin with a label is a deliberate net name
            drivers = [p for p in net.pins if p.etype in ("output", "power_out")]  # pins that drive
            if len([p for p in drivers if p.etype == "output"]) > 1 or (any(p.etype == "output" for p in drivers) and any(p.etype == "power_out" for p in drivers)):  # two drivers
                out.append(Violation("error", "output_conflict", f"Net {net.name}: outputs {', '.join(f'{p.ref}.{p.number}' for p in drivers)} drive each other", drivers[0].at, tuple(p.ref for p in drivers)))  # report
            if "power_in" in kinds and not any(k == "power_out" for k in kinds) and not self._flagged(net):  # power pins with no source
                pin = next(p for p in net.pins if p.etype == "power_in")  # first one
                out.append(Violation("error", "power_pin_not_driven", f"Net {net.name}: power input {pin.ref}.{pin.number} ({pin.name}) is not driven by any power output. Add the supply part or a PWR_FLAG.", pin.at, (pin.ref,)))  # report
            for p in net.pins:  # no-connect flag on a connected pin
                if _key(p.at) in nc_points and len(net.pins) > 1:  # flagged but connected
                    out.append(Violation("warning", "nc_connected", f"{p.ref}.{p.number} has a no-connect flag but is connected to {net.name}", p.at, (p.ref,)))  # report
        texts: dict[str, int] = {}  # label text counts
        for lab in self.labels:  # labels
            texts[lab.text] = texts.get(lab.text, 0) + 1  # count
        for lab in self.labels:  # labels connected to nothing
            net = next((n for n in nets if _key(lab.at) in n.points), None)  # its net
            if net is None or (not net.pins and texts[lab.text] == 1):  # nothing attached and the name is used once
                out.append(Violation("warning", "label_dangling", f"Label {lab.text} is not connected to anything", lab.at))  # report
        ends: dict = {}  # wire end -> count of things there
        for w in self.wires:  # wire ends
            for p in (w.a, w.b):  # both ends
                ends[_key(p)] = ends.get(_key(p), 0) + 1  # count
        pin_points = {_key(at) for s in self.symbols for _p, at in self.pins_of(s)} | {_key(lab.at) for lab in self.labels} | nc_points  # other connection points
        for w in self.wires:  # dangling ends
            for p in (w.a, w.b):  # both ends
                k = _key(p)  # its key
                touches = ends[k] > 1 or k in pin_points or any(o is not w and geom.on_segment(p, o.a, o.b) for o in self.wires)  # meets something
                if not touches:  # loose end
                    out.append(Violation("warning", "wire_dangling", f"Wire end at ({p[0]:.2f}, {p[1]:.2f}) mm is not connected", p))  # report
        return out  # every violation

    def _flagged(self, net: Net) -> bool:  # net has a PWR_FLAG on it
        for sym in self.symbols:  # each symbol
            if sym.lib_id.endswith(":PWR_FLAG"):  # a flag
                for _pin, at in self.pins_of(sym):  # its pin
                    if _key(at) in net.points:  # on this net
                        return True  # flagged
        return False  # no flag

    # ---- outputs ---------------------------------------------------------------
    def parts(self) -> list[SchSymbol]:  # real parts (no power ports or flags), one per reference
        seen, out = set(), []  # references done, results
        for sym in sorted(self.symbols, key=lambda s: _ref_sort(s.ref)):  # in reference order
            lib = self.lib_symbol(sym.lib_id)  # its drawing
            if (lib and lib.power) or sym.ref.startswith("#") or sym.ref in seen:  # skip power, flags and extra units
                continue  # next
            seen.add(sym.ref)  # done
            out.append(sym)  # keep it
        return out  # parts

    def bom(self) -> list[dict]:  # grouped bill of materials (value + footprint)
        rows: dict[tuple, dict] = {}  # grouped rows
        for sym in self.parts():  # each part
            if not sym.in_bom or sym.dnp:  # excluded
                continue  # next
            key = (sym.value, sym.footprint, sym.lib_id)  # group key
            row = rows.setdefault(key, {"value": sym.value, "footprint": sym.footprint, "symbol": sym.lib_id, "refs": [], "qty": 0})  # row
            row["refs"].append(sym.ref)  # add reference
            row["qty"] += 1  # count
        return sorted(rows.values(), key=lambda r: _ref_sort(r["refs"][0]))  # by first reference

    def netlist(self, kicad_names: bool = True) -> dict[str, list[tuple[str, str]]]:  # net name -> [(reference, pin number)] for the board
        out = {}  # result
        for net in self.nets():  # each net
            members = sorted({(p.ref, p.number) for p in net.pins if not p.ref.endswith("?") and not p.ref.startswith("#")}, key=lambda t: (_ref_sort(t[0]), t[1]))  # pins (power ports and flags, named "#...", are not parts)
            if members:  # skip empty nets
                out[net.kicad_name if kicad_names else net.name] = members  # keep it (KiCad names by default, so boards match KiCad's own update)
        return out  # nets

    def spice(self, title: str = "Axiom schematic", analyses: str = ".op") -> tuple[str, list[str]]:  # ngspice netlist and the parts it had to leave out
        names: dict[tuple[str, str], str] = {}  # (ref, pin) -> spice node
        for net in self.nets():  # each net
            node = "0" if net.name.upper() in ("GND", "0", "GNDA", "GNDD", "VSS") else re.sub(r"[^A-Za-z0-9_]", "_", net.name)  # ground is node 0
            for p in net.pins:  # each pin
                names[(p.ref, p.number)] = node  # its node
        lines, skipped = [title], []  # netlist text and left-out parts
        for sym in self.parts():  # each part
            lib = self.lib_symbol(sym.lib_id)  # its drawing
            pins = sorted({p.number for p in (lib.unit_pins(sym.unit) if lib else [])}, key=_pin_sort)  # pin numbers in order
            device = sym.get("Sim.Device") or sym.ref.rstrip("0123456789")[:1].upper()  # element letter
            nodes = [names.get((sym.ref, n), f"nc_{sym.ref}_{n}") for n in pins]  # node per pin
            if sym.get("Sim.Pins"):  # explicit pin order, e.g. "1=+ 2=-"
                order = [pair.split("=")[0] for pair in sym.get("Sim.Pins").split()]  # pin numbers in SPICE order
                nodes = [names.get((sym.ref, n), f"nc_{sym.ref}_{n}") for n in order]  # reordered
            value = sym.get("Sim.Params") or sym.value  # value or parameters
            if device in ("R", "C", "L") and len(nodes) == 2:  # passives
                lines.append(f"{sym.ref} {nodes[0]} {nodes[1]} {_spice_value(value)}")  # element
            elif device == "V" and len(nodes) == 2:  # voltage source: pin 1 is +
                lines.append(f"{sym.ref} {nodes[0]} {nodes[1]} {value if any(c.isalpha() for c in value) else 'DC ' + value}")  # source
            elif device == "D" and len(nodes) == 2:  # diode: KiCad pin 1 is the cathode
                lines.append(f"{sym.ref} {nodes[1]} {nodes[0]} D_{sym.ref}")  # anode first in SPICE
                lines.append(f".model D_{sym.ref} D(Is=1e-14 N=1.8{' Rs=2' if 'LED' in sym.lib_id else ''})")  # generic model (not the real part)
            else:  # no model
                skipped.append(sym.ref)  # report it
        lines.append(analyses)  # analysis line
        lines.append(".end")  # end of netlist
        return "\n".join(lines) + "\n", skipped  # text and skipped parts

    # ---- KiCad files -------------------------------------------------------------
    @classmethod  # alternative constructor
    def load(cls, path: Path, library: Library | None = None) -> "Schematic":  # read a .kicad_sch file
        doc = cls(library)  # empty sheet
        tree = sexpr.parse(Path(path).read_text(encoding="utf-8"))  # parse
        if sexpr.head(tree) != "kicad_sch":  # wrong file
            raise ValueError(f"{Path(path).name} is not a KiCad schematic")  # clear error
        doc.project_name = Path(path).stem  # default project name
        for child in tree[1:]:  # every top-level item
            h = sexpr.head(child)  # its keyword
            if h == "uuid":  # sheet id
                doc.uuid = str(child[1])  # keep it
            elif h == "paper":  # sheet size
                doc.paper = str(child[1])  # keep it
            elif h == "lib_symbols":  # embedded symbols
                doc.lib_symbols = {str(s[1]): s for s in sexpr.find_all(child, "symbol")}  # by id
            elif h == "symbol":  # placed symbol
                doc.symbols.append(_read_symbol(child, doc))  # parse it
            elif h in ("wire", "bus"):  # wire or bus
                pts = [(float(p[1]), float(p[2])) for p in sexpr.find_all(sexpr.find(child, "pts"), "xy")]  # its points
                for a, b in zip(pts, pts[1:]):  # each leg
                    doc.wires.append(Wire(a, b, h == "bus", str(sexpr.value(child, "uuid", new_uuid()))))  # keep it
            elif h == "junction":  # dot
                at = sexpr.find(child, "at")  # position
                doc.junctions.append(Junction((float(at[1]), float(at[2])), str(sexpr.value(child, "uuid", new_uuid()))))  # keep it
            elif h == "no_connect":  # flag
                at = sexpr.find(child, "at")  # position
                doc.no_connects.append(NoConnect((float(at[1]), float(at[2])), str(sexpr.value(child, "uuid", new_uuid()))))  # keep it
            elif h in ("label", "global_label", "hierarchical_label"):  # labels
                at = sexpr.find(child, "at")  # position
                doc.labels.append(NetLabel(str(child[1]), (float(at[1]), float(at[2])), h, float(at[3]) if len(at) > 3 else 0.0, str(sexpr.value(child, "shape", "input")), str(sexpr.value(child, "uuid", new_uuid()))))  # keep it
            elif h == "text":  # note
                at = sexpr.find(child, "at")  # position
                doc.texts.append(SchText(str(child[1]), (float(at[1]), float(at[2])), str(sexpr.value(child, "uuid", new_uuid()))))  # keep it
            elif h == "title_block":  # title block
                doc.title = str(sexpr.value(child, "title", ""))  # keep the title
            elif h in ("version", "generator", "generator_version", "sheet_instances", "symbol_instances"):  # written fresh on save
                continue  # skip
            else:  # sheets, images, shapes, buses entries ...
                doc.other.append(child)  # keep untouched
        return doc  # loaded sheet

    def to_tree(self) -> list:  # whole sheet as an S-expression in KiCad 7 format
        tree = [S("kicad_sch"), [S("version"), SCH_FILE_VERSION], [S("generator"), S("eeschema")], [S("uuid"), self.uuid], [S("paper"), self.paper]]  # header ("eeschema" so KiCad treats it as its own)
        if self.title:  # title block
            tree.append([S("title_block"), [S("title"), self.title]])  # title
        used = {s.lib_id for s in self.symbols}  # symbols in use
        for lid in sorted(used):  # make sure each is embedded
            self.lib_symbol(lid)  # embeds from the library if needed
        tree.append([S("lib_symbols"), *[self.lib_symbols[lid] for lid in sorted(used) if lid in self.lib_symbols]])  # embedded symbols
        for j in self.junctions:  # dots
            tree.append([S("junction"), [S("at"), j.at[0], j.at[1]], [S("diameter"), 0], [S("color"), 0, 0, 0, 0], [S("uuid"), j.uuid]])  # node
        for n in self.no_connects:  # flags
            tree.append([S("no_connect"), [S("at"), n.at[0], n.at[1]], [S("uuid"), n.uuid]])  # node
        for w in self.wires:  # wires and buses
            tree.append([S("bus" if w.bus else "wire"), [S("pts"), [S("xy"), w.a[0], w.a[1]], [S("xy"), w.b[0], w.b[1]]], [S("stroke"), [S("width"), 0], [S("type"), S("default")]], [S("uuid"), w.uuid]])  # node
        for t in self.texts:  # notes
            tree.append([S("text"), t.text, [S("at"), t.at[0], t.at[1], 0], [S("effects"), [S("font"), [S("size"), 1.27, 1.27]], [S("justify"), S("left"), S("bottom")]], [S("uuid"), t.uuid]])  # node
        for lab in self.labels:  # labels
            node = [S(lab.kind), lab.text]  # head
            if lab.kind != "label":  # global and hierarchical labels have a shape
                node.append([S("shape"), S(lab.shape)])  # shape
            node += [[S("at"), lab.at[0], lab.at[1], lab.rot], [S("fields_autoplaced")], [S("effects"), [S("font"), [S("size"), 1.27, 1.27]], [S("justify"), S("left" if lab.rot in (0, 90) else "right"), S("bottom")]], [S("uuid"), lab.uuid]]  # position and text
            if lab.kind == "global_label":  # KiCad 7 writes the sheet-reference field
                node.append([S("property"), "Intersheetrefs", "${INTERSHEET_REFS}", [S("at"), lab.at[0], lab.at[1], 0], [S("effects"), [S("font"), [S("size"), 1.27, 1.27]], S("hide")]])  # field
            tree.append(node)  # add it
        for sym in self.symbols:  # placed symbols
            tree.append(_write_symbol(sym, self))  # node
        tree += self.other  # items kept as they were
        tree.append([S("sheet_instances"), [S("path"), "/", [S("page"), "1"]]])  # root sheet
        return tree  # whole file

    def save(self, path: Path) -> Path:  # write a .kicad_sch file
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        self.project_name = path.stem  # KiCad matches instances by project name
        self.split_wires()  # KiCad only joins wires at their ends when reading files
        path.write_text(sexpr.dump(self.to_tree()) + "\n", encoding="utf-8")  # write it
        return path  # written file


# ---------------------------------------------------------------- file helpers
def _key(p: tuple[float, float]) -> tuple[int, int]:  # point key with micron resolution
    return (int(round(p[0] * 1000)), int(round(p[1] * 1000)))  # integers


def _ref_sort(ref: str):  # R2 before R10
    m = re.match(r"^(#?[A-Za-z_]+)(\d+)", ref)  # prefix and number
    return (m.group(1), int(m.group(2))) if m else (ref, 0)  # sortable


def _pin_sort(n: str):  # pin 2 before pin 10
    return (0, int(n), "") if n.isdigit() else (1, 0, n)  # numbers first


def _power_net(net: Net) -> bool:  # net named by a power port
    return net.named and any(p.etype == "power_in" for p in net.pins)  # rough test


def _has_label_only(doc: Schematic, net: Net) -> bool:  # net carries a label
    return any(_key(lab.at) in net.points for lab in doc.labels)  # label on it


def _spice_value(v: str) -> str:  # "4k7" -> "4.7k", "100nF" -> "100n", "10 Ω" -> "10"
    v = v.replace("Ω", "").replace("ohm", "").replace("F", "").replace("H", "").strip()  # drop units
    m = re.match(r"^(\d+)([pnumkKMR])(\d+)$", v)  # European style 4k7
    if m:  # found
        mult = "" if m.group(2) == "R" else m.group(2)  # R means decimal point only
        return f"{m.group(1)}.{m.group(3)}{mult}"  # SPICE style
    return v.replace("M", "Meg") if re.match(r"^[\d.]+M$", v) else v  # M means mega in schematics, milli in SPICE


def _read_symbol(node: list, doc: Schematic) -> SchSymbol:  # (symbol (lib_id ...) ...) -> SchSymbol
    at = sexpr.find(node, "at") or [None, 0, 0, 0]  # position
    mirror = str(sexpr.value(node, "mirror", ""))  # flip
    sym = SchSymbol(str(sexpr.value(node, "lib_id", "")), float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0, mirror, int(sexpr.value(node, "unit", 1)), [], str(sexpr.value(node, "uuid", new_uuid())))  # record
    sym.in_bom = str(sexpr.value(node, "in_bom", "yes")) == "yes"  # BOM flag
    sym.on_board = str(sexpr.value(node, "on_board", "yes")) == "yes"  # board flag
    sym.dnp = str(sexpr.value(node, "dnp", "no")) == "yes"  # do not populate
    for p in sexpr.find_all(node, "property"):  # fields
        pat = sexpr.find(p, "at") or [None, sym.x, sym.y, 0]  # field position
        eff = sexpr.find(p, "effects") or []  # text effects
        hidden = S("hide") in eff or str(sexpr.value(eff, "hide", "no")) == "yes" or S("hide") in p  # hidden flag (KiCad 7, 8 and 9 spellings)
        sym.fields.append(SchField(str(p[1]), str(p[2]), float(pat[1]), float(pat[2]), float(pat[3]) if len(pat) > 3 else 0.0, hidden))  # field record
    for p in sexpr.find_all(node, "pin"):  # pin ids
        sym.pin_uuids[str(p[1])] = str(sexpr.value(p, "uuid", new_uuid()))  # keep them
    inst = sexpr.find(node, "instances")  # KiCad 7+ stores the reference per project path
    if inst:  # present
        for proj in sexpr.find_all(inst, "project"):  # each project
            for path in sexpr.find_all(proj, "path"):  # each sheet path
                ref = sexpr.value(path, "reference")  # reference there
                if ref:  # found
                    sym.set("Reference", str(ref))  # it overrides the field (KiCad behaviour)
                    doc.project_name = str(proj[1]) or doc.project_name  # remember the project name
    return sym  # finished


def _write_symbol(sym: SchSymbol, doc: Schematic) -> list:  # SchSymbol -> (symbol ...) node
    node = [S("symbol"), [S("lib_id"), sym.lib_id], [S("at"), sym.x, sym.y, sym.rot]]  # head
    if sym.mirror:  # flipped
        node.append([S("mirror"), S(sym.mirror)])  # flip
    node += [[S("unit"), sym.unit], [S("in_bom"), S("yes" if sym.in_bom else "no")], [S("on_board"), S("yes" if sym.on_board else "no")], [S("dnp"), S("yes" if sym.dnp else "no")], [S("uuid"), sym.uuid]]  # flags
    for f in sym.fields:  # fields
        eff = [S("effects"), [S("font"), [S("size"), 1.27, 1.27]]]  # text effects
        if f.name in ("Reference", "Value") and not f.hidden:  # visible main fields are left-aligned like KiCad's autoplace
            eff.append([S("justify"), S("left")])  # alignment
        if f.hidden:  # hidden field
            eff.append(S("hide"))  # KiCad 7 flag
        node.append([S("property"), f.name, f.value, [S("at"), f.x, f.y, f.angle], eff])  # field node
    lib = doc.lib_symbol(sym.lib_id)  # its drawing
    for p in (lib.unit_pins(sym.unit) if lib else []):  # pin ids for this unit
        node.append([S("pin"), p.number, [S("uuid"), sym.pin_uuids.setdefault(p.number, new_uuid())]])  # pin node
    node.append([S("instances"), [S("project"), doc.project_name, [S("path"), f"/{doc.uuid}", [S("reference"), sym.ref], [S("unit"), sym.unit]]]])  # KiCad 7 instance data
    return node  # finished
