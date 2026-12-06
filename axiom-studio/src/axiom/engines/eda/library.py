"""Symbol and footprint libraries: KiCad's own libraries when installed, plus a small built-in set so the editor works on a bare PC."""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # deep copies of library nodes
import os  # environment variables
import re  # quick name scans of large library files
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # file paths

from .. import sexpr  # KiCad S-expression reader and writer

S = sexpr.Sym  # short name for bare words


# ---------------------------------------------------------------- records
@dataclass  # plain record
class LibPin:  # one pin of a library symbol (library coordinates: mm, y up)
    number: str  # pad number such as 1 or A3
    name: str  # pin name such as VDD, "~" when unnamed
    etype: str  # KiCad electrical type: input, output, bidirectional, passive, power_in, power_out, ...
    x: float  # connection point x
    y: float  # connection point y (y up)
    angle: float  # direction from the connection point towards the body (0 = right, 90 = up)
    length: float  # pin length
    unit: int = 0  # 0 = shared by all units
    hidden: bool = False  # hidden pin (power symbols)


@dataclass  # plain record
class LibGraphic:  # one drawing primitive of a symbol body
    kind: str  # rectangle, polyline, circle, arc, text
    pts: list[tuple[float, float]]  # points (rectangle: two corners; circle: centre then a rim point; arc: start, mid, end)
    fill: bool = False  # filled body
    text: str = ""  # text for text items
    unit: int = 0  # 0 = shared by all units


@dataclass  # plain record
class LibSymbol:  # one library symbol ready to place
    lib_id: str  # "Library:Name"
    pins: list[LibPin]  # every pin of every unit
    graphics: list[LibGraphic]  # body drawing
    props: dict[str, str]  # Reference, Value, Footprint, Datasheet, ki_description, ...
    power: bool = False  # power symbol (its value is a global net name)
    units: int = 1  # number of units (gates)
    raw: list = field(default_factory=list)  # S-expression to embed in a schematic's lib_symbols
    show_pin_names: bool = True  # (pin_names hide) turns pin names off, as on generic connectors
    show_pin_numbers: bool = True  # (pin_numbers hide) turns pin numbers off, as on passives

    @property  # computed
    def prefix(self) -> str:  # reference prefix such as R, U, #PWR
        return self.props.get("Reference", "U")  # default U

    @property  # computed
    def description(self) -> str:  # one-line description
        return self.props.get("ki_description", self.props.get("Description", ""))  # KiCad 7 or 8 key

    def unit_pins(self, unit: int) -> list[LibPin]:  # pins of one unit (plus shared pins)
        return [p for p in self.pins if p.unit in (0, unit)]  # filtered

    def unit_graphics(self, unit: int) -> list[LibGraphic]:  # drawing of one unit (plus shared drawing)
        return [g for g in self.graphics if g.unit in (0, unit)]  # filtered


@dataclass  # plain record
class LibPad:  # one pad of a footprint (footprint coordinates: mm, y down)
    number: str  # pad number, matches the symbol pin number
    kind: str  # smd, thru_hole, np_thru_hole, connect
    shape: str  # rect, roundrect, circle, oval
    x: float  # centre x
    y: float  # centre y
    w: float  # width
    h: float  # height
    angle: float = 0.0  # pad rotation inside the footprint
    drill: float = 0.0  # drill diameter (0 for SMD)
    layers: tuple[str, ...] = ("F.Cu", "F.Paste", "F.Mask")  # layers the pad is on


@dataclass  # plain record
class LibFootprint:  # one library footprint ready to place
    lib_id: str  # "Library:Name"
    pads: list[LibPad]  # copper pads
    lines: list[tuple[str, tuple[float, float], tuple[float, float]]]  # (layer, start, end) drawing lines on silk, fab, courtyard
    raw: list  # S-expression of the footprint for writing into a board
    body: tuple[float, float, float, float] = (0, 0, 0, 0)  # courtyard or pad extents x0, y0, x1, y1
    height_mm: float = 1.0  # body height guess for the 3D view


# ---------------------------------------------------------------- parsing KiCad library nodes
def _xy(node: list) -> tuple[float, float]:  # (start x y) or (xy x y) -> (x, y)
    return (float(node[1]), float(node[2]))  # two numbers


def _unit_of(name: str) -> int:  # "R_1_1" -> 1, "R_0_1" -> 0
    m = re.search(r"_(\d+)_(\d+)$", name)  # trailing unit and style numbers
    return int(m.group(1)) if m else 0  # unit number


def _graphics_and_pins(node: list, unit: int, pins: list[LibPin], gfx: list[LibGraphic]) -> None:  # read one (sub)symbol body
    for child in node:  # each child
        h = sexpr.head(child)  # its keyword
        if h == "pin":  # a pin
            at = sexpr.find(child, "at")  # position and direction
            name_node, num_node = sexpr.find(child, "name"), sexpr.find(child, "number")  # name and number
            pins.append(LibPin(str(num_node[1]) if num_node else "", str(name_node[1]) if name_node else "~", str(child[1]), float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 else 0.0, float(sexpr.value(child, "length", 2.54)), unit, S("hide") in child or bool(sexpr.find(child, "hide"))))  # pin record
        elif h == "rectangle":  # a box
            gfx.append(LibGraphic("rectangle", [_xy(sexpr.find(child, "start")), _xy(sexpr.find(child, "end"))], _filled(child), unit=unit))  # box record
        elif h == "polyline":  # lines
            pts = [_xy(p) for p in sexpr.find_all(sexpr.find(child, "pts") or [], "xy")]  # points
            gfx.append(LibGraphic("polyline", pts, _filled(child), unit=unit))  # line record
        elif h == "circle":  # a circle
            c = _xy(sexpr.find(child, "center"))  # centre
            r = float(sexpr.value(child, "radius", 1.0))  # radius
            gfx.append(LibGraphic("circle", [c, (c[0] + r, c[1])], _filled(child), unit=unit))  # circle record
        elif h == "arc":  # an arc through three points
            gfx.append(LibGraphic("arc", [_xy(sexpr.find(child, k)) for k in ("start", "mid", "end")], False, unit=unit))  # arc record
        elif h == "text":  # body text
            at = sexpr.find(child, "at")  # position
            gfx.append(LibGraphic("text", [(float(at[1]), float(at[2]))], False, str(child[1]), unit))  # text record


def _filled(node: list) -> bool:  # (fill (type outline|background|none))
    fill = sexpr.find(node, "fill")  # fill node
    kind = sexpr.value(fill, "type", "none") if fill else "none"  # fill kind
    return str(kind) in ("outline", "background")  # filled when not none


def symbol_from_node(node: list, lib_name: str, parent: LibSymbol | None = None) -> LibSymbol:  # build a LibSymbol from a library (symbol ...) node
    name = str(node[1])  # symbol name
    props = {str(p[1]): str(p[2]) for p in sexpr.find_all(node, "property") if len(p) > 2}  # properties
    pins: list[LibPin] = []  # pins
    gfx: list[LibGraphic] = []  # graphics
    _graphics_and_pins(node, 0, pins, gfx)  # pins drawn directly in the symbol (rare)
    units = 1  # gate count
    for sub in sexpr.find_all(node, "symbol"):  # unit sub-symbols such as R_0_1, R_1_1
        unit = _unit_of(str(sub[1]))  # unit number
        units = max(units, unit)  # count units
        _graphics_and_pins(sub, unit, pins, gfx)  # read it
    raw = copy.deepcopy(node)  # node to embed in schematics
    raw[1] = f"{lib_name}:{name}"  # embedded symbols carry the full library id
    if parent is not None:  # derived symbol (extends): take the parent's body and pins, keep own fields
        merged = dict(parent.props)  # parent fields
        merged.update(props)  # own fields win
        props = merged  # use the merged fields
        pins, gfx, units = list(parent.pins), list(parent.graphics), parent.units  # parent drawing
        raw = copy.deepcopy(parent.raw)  # parent's node
        raw[1] = f"{lib_name}:{name}"  # renamed
        for i, child in enumerate(raw):  # rename unit sub-symbols and copy fields
            if sexpr.head(child) == "symbol":  # a unit sub-symbol
                child[1] = re.sub(r"^.*(_\d+_\d+)$", lambda m: name + m.group(1), str(child[1]))  # NAME_u_s
            elif sexpr.head(child) == "property" and str(child[1]) in props:  # a field
                child[2] = props[str(child[1])]  # own value
    power = bool(sexpr.find(node, "power")) or (parent.power if parent else False)  # power flag
    names_node = sexpr.find(node, "pin_names") or (sexpr.find(parent.raw, "pin_names") if parent else None)  # pin name settings (own or inherited)
    numbers_node = sexpr.find(node, "pin_numbers") or (sexpr.find(parent.raw, "pin_numbers") if parent else None)  # pin number settings
    show_names = not _hidden_flag(names_node)  # KiCad 7 writes (pin_names hide), KiCad 9 (pin_names (hide yes))
    show_numbers = not _hidden_flag(numbers_node)  # same for numbers
    return LibSymbol(f"{lib_name}:{name}", pins, gfx, props, power, units, raw, show_names, show_numbers)  # finished symbol


def _hidden_flag(node: list | None) -> bool:  # true when a (pin_names ...) or (pin_numbers ...) node says hide
    if not node:  # not given
        return False  # shown
    if S("hide") in node[1:]:  # KiCad 7 bare flag
        return True  # hidden
    hide = sexpr.find(node, "hide")  # KiCad 8+ (hide yes)
    return bool(hide) and (len(hide) < 2 or str(hide[1]) != "no")  # hidden unless it says no


def parse_symbol_lib(text: str, lib_name: str) -> dict[str, LibSymbol]:  # every symbol of one .kicad_sym file
    tree = sexpr.parse(text)  # parse the file
    nodes = {str(n[1]): n for n in sexpr.find_all(tree, "symbol")}  # symbols by name
    out: dict[str, LibSymbol] = {}  # finished symbols

    def build(name: str) -> LibSymbol:  # build one, resolving extends first
        if name in out:  # already built
            return out[name]  # reuse
        node = nodes[name]  # its node
        parent_name = sexpr.value(node, "extends")  # base symbol, if derived
        parent = build(str(parent_name)) if parent_name and str(parent_name) in nodes else None  # build the base first
        out[name] = symbol_from_node(node, lib_name, parent)  # build this one
        return out[name]  # done

    for name in nodes:  # every symbol
        build(name)  # build it
    return out  # all symbols


def footprint_from_node(node: list, lib_id: str) -> LibFootprint:  # build a LibFootprint from a (footprint ...) node
    pads: list[LibPad] = []  # pads
    for pad in sexpr.find_all(node, "pad"):  # each pad
        at = sexpr.find(pad, "at")  # position
        size = sexpr.find(pad, "size")  # size
        drill = sexpr.find(pad, "drill")  # drill
        dia = 0.0  # drill size
        if drill:  # has a drill
            nums = [c for c in drill[1:] if isinstance(c, (int, float))]  # numbers (oval drills have two)
            dia = float(nums[0]) if nums else 0.0  # first one
        layers = tuple(str(x) for x in (sexpr.find(pad, "layers") or [None])[1:])  # pad layers
        pads.append(LibPad(str(pad[1]), str(pad[2]), str(pad[3]), float(at[1]), float(at[2]), float(size[1]), float(size[2]), float(at[3]) if len(at) > 3 else 0.0, dia, layers))  # pad record
    lines = []  # drawing lines
    xs, ys = [], []  # extents
    for kind in ("fp_line", "fp_rect"):  # line-like drawings
        for ln in sexpr.find_all(node, kind):  # each drawing
            layer = str(sexpr.value(ln, "layer", ""))  # its layer
            a, b = _xy(sexpr.find(ln, "start")), _xy(sexpr.find(ln, "end"))  # end points
            if kind == "fp_rect":  # rectangle: four lines
                c, d = (b[0], a[1]), (a[0], b[1])  # other corners
                lines += [(layer, a, c), (layer, c, b), (layer, b, d), (layer, d, a)]  # four sides
            else:  # plain line
                lines.append((layer, a, b))  # one line
            if "CrtYd" in layer:  # courtyard gives the body size
                xs += [a[0], b[0]]  # x extents
                ys += [a[1], b[1]]  # y extents
    for ln in sexpr.find_all(node, "fp_poly"):  # polygons drawn on courtyard
        if "CrtYd" in str(sexpr.value(ln, "layer", "")):  # courtyard polygon
            for p in sexpr.find_all(sexpr.find(ln, "pts") or [], "xy"):  # its points
                xs.append(float(p[1]))  # x
                ys.append(float(p[2]))  # y
    if not xs:  # no courtyard: use the pads
        for p in pads:  # each pad
            xs += [p.x - p.w / 2, p.x + p.w / 2]  # x extents
            ys += [p.y - p.h / 2, p.y + p.h / 2]  # y extents
    body = (min(xs), min(ys), max(xs), max(ys)) if xs else (-1, -1, 1, 1)  # extents
    tht = any(p.kind == "thru_hole" for p in pads)  # through-hole part
    height = 2.5 if "PinHeader" in lib_id or "PinSocket" in lib_id else 8.0 if tht else 1.2  # header plastic is about 2.5 mm; other through-hole parts are taller
    return LibFootprint(lib_id, pads, lines, copy.deepcopy(node), body, height)  # finished footprint


# ---------------------------------------------------------------- built-in library (drawn by Axiom, KiCad syntax)
def _prop(key: str, val: str, x: float = 0, y: float = 0, angle: float = 0, hide: bool = False) -> list:  # one (property ...) node
    effects = [S("effects"), [S("font"), [S("size"), 1.27, 1.27]]]  # default text size
    if hide:  # hidden field
        effects.append(S("hide"))  # KiCad 7 hide flag
    return [S("property"), key, val, [S("at"), x, y, angle], effects]  # node


def _pin(etype: str, num: str, name: str, x: float, y: float, angle: float, length: float = 2.54, hide: bool = False) -> list:  # one (pin ...) node
    node = [S("pin"), S(etype), S("line"), [S("at"), x, y, angle], [S("length"), length]]  # position and length
    if hide:  # hidden pin
        node.append(S("hide"))  # KiCad 7 hide flag
    node += [[S("name"), name, [S("effects"), [S("font"), [S("size"), 1.27, 1.27]]]], [S("number"), num, [S("effects"), [S("font"), [S("size"), 1.27, 1.27]]]]]  # name and number
    return node  # finished pin


def _rect(x0: float, y0: float, x1: float, y1: float, fill: str = "none") -> list:  # one (rectangle ...) node
    return [S("rectangle"), [S("start"), x0, y0], [S("end"), x1, y1], [S("stroke"), [S("width"), 0.254], [S("type"), S("default")]], [S("fill"), [S("type"), S(fill)]]]  # node


def _poly(pts: list[tuple[float, float]], fill: str = "none", width: float = 0.254) -> list:  # one (polyline ...) node
    return [S("polyline"), [S("pts"), *[[S("xy"), x, y] for x, y in pts]], [S("stroke"), [S("width"), width], [S("type"), S("default")]], [S("fill"), [S("type"), S(fill)]]]  # node


def _circle(cx: float, cy: float, r: float, fill: str = "none") -> list:  # one (circle ...) node
    return [S("circle"), [S("center"), cx, cy], [S("radius"), r], [S("stroke"), [S("width"), 0.254], [S("type"), S("default")]], [S("fill"), [S("type"), S(fill)]]]  # node


def _symbol(name: str, ref: str, value: str, body: list, pins: list, desc: str, keywords: str = "", fp: str = "", power: bool = False, hide_pin_numbers: bool = False, extra: list | None = None, hide_pin_names: bool = False) -> list:  # one library (symbol ...) node
    node = [S("symbol"), name]  # head
    if power:  # power symbol
        node.append([S("power")])  # flag
    if hide_pin_numbers:  # passives hide pin numbers
        node.append([S("pin_numbers"), S("hide")])  # flag
    node += [[S("pin_names"), [S("offset"), 0.508], *([S("hide")] if hide_pin_names else [])], [S("in_bom"), S("no" if power else "yes")], [S("on_board"), S("no" if power else "yes")]]  # flags
    node += [_prop("Reference", ref, 2.54, 2.54, 0, power), _prop("Value", value, 2.54, -2.54), _prop("Footprint", fp, 0, 0, 0, True), _prop("Datasheet", "~", 0, 0, 0, True), _prop("ki_keywords", keywords, 0, 0, 0, True), _prop("ki_description", desc, 0, 0, 0, True)]  # fields
    node += extra or []  # extra fields such as Sim.Device
    node.append([S("symbol"), f"{name}_0_1", *body])  # body drawing
    node.append([S("symbol"), f"{name}_1_1", *pins])  # pins
    return node  # finished symbol


def _builtin_symbols() -> list[list]:  # every built-in symbol, drawn by Axiom in KiCad syntax
    out = []  # symbols
    two = [_pin("passive", "1", "~", 0, 3.81, 270, 1.27), _pin("passive", "2", "~", 0, -3.81, 90, 1.27)]  # vertical two-pin part, pins 7.62 mm apart like KiCad
    out.append(_symbol("R", "R", "R", [_rect(-1.016, -2.54, 1.016, 2.54)], two, "Resistor", "R res resistor", "Resistor_SMD:R_0805_2012Metric", hide_pin_numbers=True))  # resistor
    out.append(_symbol("C", "C", "C", [_poly([(-2.032, 0.762), (2.032, 0.762)], width=0.508), _poly([(-2.032, -0.762), (2.032, -0.762)], width=0.508), _poly([(0, 2.54), (0, 0.762)]), _poly([(0, -2.54), (0, -0.762)])], [_pin("passive", "1", "~", 0, 3.81, 270, 1.27), _pin("passive", "2", "~", 0, -3.81, 90, 1.27)], "Unpolarized capacitor", "cap capacitor", "Capacitor_SMD:C_0805_2012Metric", hide_pin_numbers=True))  # capacitor
    out.append(_symbol("C_Polarized", "C", "C_Polarized", [_rect(-2.286, 0.508, 2.286, 1.016), _rect(-2.286, -1.016, 2.286, -0.508, "outline"), _poly([(-1.778, 2.286), (-0.762, 2.286)]), _poly([(-1.27, 2.794), (-1.27, 1.778)])], [_pin("passive", "1", "~", 0, 3.81, 270, 2.794), _pin("passive", "2", "~", 0, -3.81, 90, 2.794)], "Polarized capacitor", "cap capacitor electrolytic", "Capacitor_SMD:CP_Elec_6.3x5.4", hide_pin_numbers=True))  # electrolytic
    coil = [[S("arc"), [S("start"), 0, -2.54 + i * 1.27], [S("mid"), 0.635, -1.905 + i * 1.27], [S("end"), 0, -1.27 + i * 1.27], [S("stroke"), [S("width"), 0], [S("type"), S("default")]], [S("fill"), [S("type"), S("none")]]] for i in range(4)]  # four bumps
    out.append(_symbol("L", "L", "L", coil, [_pin("passive", "1", "1", 0, 3.81, 270, 1.27), _pin("passive", "2", "2", 0, -3.81, 90, 1.27)], "Inductor", "inductor choke coil", "Inductor_SMD:L_0805_2012Metric", hide_pin_numbers=True))  # inductor
    diode = [_poly([(-1.27, 1.27), (-1.27, -1.27)], width=0.254), _poly([(1.27, 1.27), (1.27, -1.27), (-1.27, 0), (1.27, 1.27)]), _poly([(1.27, 0), (-1.27, 0)])]  # bar and triangle, cathode left
    out.append(_symbol("D", "D", "D", diode, [_pin("passive", "1", "K", -3.81, 0, 0, 2.54), _pin("passive", "2", "A", 3.81, 0, 180, 2.54)], "Diode", "diode", "Diode_SMD:D_SOD-123", hide_pin_numbers=True))  # diode
    led = diode + [_poly([(-3.048, -0.762), (-4.572, -2.286)]), _poly([(-1.778, -0.762), (-3.302, -2.286)])]  # diode plus light arrows
    out.append(_symbol("LED", "D", "LED", led, [_pin("passive", "1", "K", -3.81, 0, 0, 2.54), _pin("passive", "2", "A", 3.81, 0, 180, 2.54)], "Light emitting diode", "LED diode", "LED_SMD:LED_0805_2012Metric", hide_pin_numbers=True))  # LED
    npn = [_circle(1.27, 0, 2.8448), _poly([(0.635, 1.905), (0.635, -1.905)], width=0.508), _poly([(0.635, 0.635), (2.54, 2.54)]), _poly([(0.635, -0.635), (2.54, -2.54)]), _poly([(1.778, -1.778), (2.286, -2.286), (1.27, -2.286), (1.778, -1.778)], "outline")]  # circle, base bar, collector and emitter legs
    out.append(_symbol("Q_NPN_BCE", "Q", "Q_NPN_BCE", npn, [_pin("input", "1", "B", -5.08, 0, 0, 5.715), _pin("passive", "2", "C", 2.54, 5.08, 270, 2.54), _pin("passive", "3", "E", 2.54, -5.08, 90, 2.54)], "NPN transistor, base/collector/emitter", "transistor NPN BJT", "Package_TO_SOT_SMD:SOT-23"))  # NPN
    nmos = [_circle(1.27, 0, 2.8448), _poly([(0.254, 1.905), (0.254, -1.905)]), _poly([(0.762, 2.286), (0.762, 1.27)], width=0.254), _poly([(0.762, 0.508), (0.762, -0.508)], width=0.254), _poly([(0.762, -1.27), (0.762, -2.286)], width=0.254), _poly([(0.762, 1.778), (2.54, 1.778), (2.54, 2.54)]), _poly([(0.762, -1.778), (2.54, -1.778), (2.54, -2.54)]), _poly([(0.762, 0), (2.54, 0), (2.54, -1.778)])]  # gate, channel and legs
    out.append(_symbol("Q_NMOS_GDS", "Q", "Q_NMOS_GDS", nmos, [_pin("input", "1", "G", -5.08, 0, 0, 5.334), _pin("passive", "2", "D", 2.54, 5.08, 270, 2.54), _pin("passive", "3", "S", 2.54, -5.08, 90, 2.54)], "N-channel MOSFET, gate/drain/source", "transistor NMOS MOSFET", "Package_TO_SOT_SMD:SOT-23"))  # NMOS
    opamp = [_poly([(-5.08, 5.08), (5.08, 0), (-5.08, -5.08), (-5.08, 5.08)], "background")]  # triangle
    out.append(_symbol("OpAmp", "U", "OpAmp", opamp, [_pin("input", "3", "+", -7.62, 2.54, 0, 2.54), _pin("input", "2", "-", -7.62, -2.54, 0, 2.54), _pin("output", "1", "~", 7.62, 0, 180, 2.54), _pin("power_in", "8", "V+", -2.54, 7.62, 270, 3.81), _pin("power_in", "4", "V-", -2.54, -7.62, 90, 3.81)], "Operational amplifier", "opamp amplifier", "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"))  # op amp
    for n in (2, 3, 4, 6, 8):  # single-row connectors
        pins = [_pin("passive", str(i + 1), f"Pin_{i + 1}", -5.08, 2.54 * (n // 2) - 2.54 * i, 0, 3.81) for i in range(n)]  # pins down the left side
        top = 2.54 * (n // 2) + 1.27  # body top
        out.append(_symbol(f"Conn_01x{n:02d}", "J", f"Conn_01x{n:02d}", [_rect(-1.27, top, 1.27, top - 2.54 * n, "background")], pins, f"Generic connector, single row, 01x{n:02d}", "connector header", f"Connector_PinHeader_2.54mm:PinHeader_1x{n:02d}_P2.54mm_Vertical", hide_pin_names=True))  # connector (pin names hidden, as in KiCad)
    out.append(_symbol("V_DC", "V", "5", [_circle(0, 0, 2.54), _poly([(0, 1.905), (0, 0.635)]), _poly([(-0.635, 1.27), (0.635, 1.27)]), _poly([(-0.635, -1.27), (0.635, -1.27)])], [_pin("passive", "1", "+", 0, 5.08, 270, 2.54), _pin("passive", "2", "-", 0, -5.08, 90, 2.54)], "DC voltage source (simulation only)", "simulation source", "", hide_pin_numbers=True, extra=[_prop("Sim.Device", "V", 0, 0, 0, True)]))  # sim source
    out.append(_symbol("I_DC", "I", "1m", [_circle(0, 0, 2.54), _poly([(0, -1.524), (0, 1.524)]), _poly([(-0.635, 0.889), (0, 1.524), (0.635, 0.889)])], [_pin("passive", "1", "+", 0, 5.08, 270, 2.54), _pin("passive", "2", "-", 0, -5.08, 90, 2.54)], "DC current source (simulation only); the arrow shows the current leaving pin 1 into the circuit", "simulation source current", "", hide_pin_numbers=True, extra=[_prop("Sim.Device", "I", 0, 0, 0, True), _prop("Sim.Pins", "2=+ 1=-", 0, 0, 0, True)]))  # sim current source
    return out  # built-in symbols


def _builtin_power() -> list[list]:  # power symbols (their value names a global net)
    out = []  # symbols
    gnd = [_poly([(0, 0), (0, -1.27), (1.27, -1.27), (0, -2.54), (-1.27, -1.27), (0, -1.27)])]  # ground triangle
    out.append(_symbol("GND", "#PWR", "GND", gnd, [_pin("power_in", "1", "GND", 0, 0, 270, 0, True)], "Power symbol: ground", "global power", power=True))  # ground
    for name in ("+3V3", "+5V", "+12V", "VCC", "VBAT"):  # supply rails
        arrow = [_poly([(-0.762, 1.27), (0, 2.54)]), _poly([(0, 0), (0, 2.54)]), _poly([(0, 2.54), (0.762, 1.27)])]  # up arrow
        out.append(_symbol(name, "#PWR", name, arrow, [_pin("power_in", "1", name, 0, 0, 90, 0, True)], f"Power symbol: {name} rail", "global power", power=True))  # rail
    flag = [_poly([(0, 0), (0, 1.27), (-1.016, 1.905), (0, 2.54), (1.016, 1.905), (0, 1.27)])]  # diamond flag
    out.append(_symbol("PWR_FLAG", "#FLG", "PWR_FLAG", flag, [_pin("power_out", "1", "pwr", 0, 0, 90, 0)], "Marks a net as driven by a supply (for the electrical rules check)", "flag power", power=True))  # power flag
    return out  # power symbols


# ---------------------------------------------------------------- footprints (generated by Axiom when KiCad's library is missing)
def _pad(num: str, kind: str, shape: str, x: float, y: float, w: float, h: float, drill: float = 0.0) -> list:  # one (pad ...) node
    layers = ["*.Cu", "*.Mask"] if kind == "thru_hole" else ["F.Cu", "F.Paste", "F.Mask"]  # layers by pad kind
    node = [S("pad"), num, S(kind), S(shape), [S("at"), x, y], [S("size"), w, h]]  # head
    if drill:  # drilled pad
        node.append([S("drill"), drill])  # drill size
    node.append([S("layers"), *layers])  # layers
    if shape == "roundrect":  # rounded pad
        node.append([S("roundrect_rratio"), 0.25])  # corner ratio
    return node  # finished pad


def _fp(name: str, pads: list[list], cx: float, cy: float, tht: bool = False) -> list:  # one (footprint ...) node with courtyard and fab outline
    def line(layer: str, a, b, width: float) -> list:  # one fp_line
        return [S("fp_line"), [S("start"), *a], [S("end"), *b], [S("stroke"), [S("width"), width], [S("type"), S("solid")]], [S("layer"), layer]]  # node
    node = [S("footprint"), name, [S("layer"), "F.Cu"], [S("attr"), S("through_hole" if tht else "smd")]]  # head
    node += [[S("fp_text"), S("reference"), "REF**", [S("at"), 0, -cy - 1.2], [S("layer"), "F.SilkS"], [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]], [S("fp_text"), S("value"), name, [S("at"), 0, cy + 1.2], [S("layer"), "F.Fab"], [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]]]  # texts
    corners = [(-cx, -cy), (cx, -cy), (cx, cy), (-cx, cy)]  # courtyard rectangle
    for i in range(4):  # four sides
        node.append(line("F.CrtYd", corners[i], corners[(i + 1) % 4], 0.05))  # courtyard
    node += pads  # pads
    return node  # finished footprint


def _builtin_footprints() -> dict[str, list]:  # common footprints, generated to IPC-7351-like sizes (nominal, check before ordering)
    fps: dict[str, list] = {}  # by lib id
    chip = {"0402_1005": (0.5, 0.6, 0.55, 0.5), "0603_1608": (0.8, 0.95, 0.8, 0.75), "0805_2012": (1.0, 1.45, 1.0, 0.95), "1206_3216": (1.6, 1.8, 1.15, 1.4)}  # half pitch, pad h, pad w, body half height
    for size, (hp, ph, pw, bh) in chip.items():  # each chip size
        for lib, pre in (("Resistor_SMD", "R"), ("Capacitor_SMD", "C"), ("Inductor_SMD", "L"), ("LED_SMD", "LED")):  # each part family
            name = f"{pre}_{size}Metric"  # KiCad-style name
            fps[f"{lib}:{name}"] = _fp(name, [_pad("1", "smd", "roundrect", -hp, 0, pw, ph), _pad("2", "smd", "roundrect", hp, 0, pw, ph)], hp + pw / 2 + 0.25, max(ph / 2, bh) + 0.25)  # two pads
    fps["Diode_SMD:D_SOD-123"] = _fp("D_SOD-123", [_pad("1", "smd", "roundrect", -1.65, 0, 0.9, 1.2), _pad("2", "smd", "roundrect", 1.65, 0, 0.9, 1.2)], 2.35, 1.15)  # SOD-123
    fps["Package_TO_SOT_SMD:SOT-23"] = _fp("SOT-23", [_pad("1", "smd", "roundrect", -0.95, 1.1, 0.6, 0.9), _pad("2", "smd", "roundrect", 0.95, 1.1, 0.6, 0.9), _pad("3", "smd", "roundrect", 0, -1.1, 0.6, 0.9)], 1.7, 1.85)  # SOT-23
    soic = [_pad(str(i + 1), "smd", "roundrect", -2.475, -1.905 + 1.27 * i, 1.95, 0.6) for i in range(4)] + [_pad(str(8 - i), "smd", "roundrect", 2.475, -1.905 + 1.27 * i, 1.95, 0.6) for i in range(4)]  # 8 pads
    fps["Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"] = _fp("SOIC-8_3.9x4.9mm_P1.27mm", soic, 3.7, 2.7)  # SOIC-8
    fps["Capacitor_SMD:CP_Elec_6.3x5.4"] = _fp("CP_Elec_6.3x5.4", [_pad("1", "smd", "roundrect", -2.7, 0, 3.3, 1.6), _pad("2", "smd", "roundrect", 2.7, 0, 3.3, 1.6)], 4.6, 3.6)  # electrolytic
    for n in range(1, 11):  # pin headers 1xN, 2.54 mm
        name = f"PinHeader_1x{n:02d}_P2.54mm_Vertical"  # KiCad-style name
        pads = [_pad(str(i + 1), "thru_hole", "rect" if i == 0 else "oval", 0, 2.54 * i, 1.7, 1.7, 1.0) for i in range(n)]  # pads down from pin 1
        node = _fp(name, pads, 1.8, 2.54 * n / 2 + 0.55, True)  # header
        for child in node:  # move the courtyard so it surrounds the pads (pin 1 at the origin like KiCad)
            if sexpr.head(child) == "fp_line":  # courtyard line
                for key in ("start", "end"):  # both ends
                    pt = sexpr.find(child, key)  # point node
                    pt[2] = round(pt[2] + 2.54 * (n - 1) / 2, 4)  # shift down
        fps[f"Connector_PinHeader_2.54mm:{name}"] = node  # store it
    fps["MountingHole:MountingHole_3.2mm_M3"] = _fp("MountingHole_3.2mm_M3", [[S("pad"), "", S("np_thru_hole"), S("circle"), [S("at"), 0, 0], [S("size"), 3.2, 3.2], [S("drill"), 3.2], [S("layers"), "*.Cu", "*.Mask"]]], 3.45, 3.45, True)  # M3 hole
    return fps  # generated footprints


BUILTIN_LIB = "Axiom"  # library name of the built-in symbols
BUILTIN_POWER_LIB = "power"  # same name as KiCad's power library, so power nets match KiCad projects


# ---------------------------------------------------------------- library manager
def kicad_share_dirs() -> list[Path]:  # where KiCad's own libraries are installed
    dirs: list[Path] = []  # candidates
    for var in ("KICAD9_SYMBOL_DIR", "KICAD8_SYMBOL_DIR", "KICAD7_SYMBOL_DIR", "KICAD_SYMBOL_DIR"):  # KiCad's environment variables
        if os.environ.get(var):  # set
            dirs.append(Path(os.environ[var]).parent)  # its share folder
    for ver in ("9.0", "8.0", "7.0"):  # Windows installs
        dirs.append(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "KiCad" / ver / "share" / "kicad")  # default install path
    dirs += [Path("/usr/share/kicad"), Path("/usr/local/share/kicad"), Path("/Applications/KiCad/KiCad.app/Contents/SharedSupport")]  # Linux and macOS
    return [d for d in dirs if (d / "symbols").is_dir() or (d / "footprints").is_dir()]  # only real ones


class Library:  # every symbol and footprint the editor can place
    """Built-in parts are always there; KiCad's libraries are added when KiCad (or its libraries) is installed."""  # class purpose

    def __init__(self, extra_dirs: list[Path] | None = None, use_kicad: bool = True) -> None:  # find libraries
        self.symbols: dict[str, LibSymbol] = {}  # loaded symbols by lib id
        self.sym_files: dict[str, Path] = {}  # KiCad symbol library files by library name
        self.fp_dirs: dict[str, Path] = {}  # KiCad .pretty folders by library name
        self._name_index: dict[str, list[str]] | None = None  # library -> symbol names (built on first search)
        for lib, nodes in ((BUILTIN_LIB, _builtin_symbols()), (BUILTIN_POWER_LIB, _builtin_power())):  # built-in sets
            for node in nodes:  # each symbol
                sym = symbol_from_node(node, lib)  # parse it
                self.symbols[sym.lib_id] = sym  # keep it
        self.builtin_fps = _builtin_footprints()  # generated footprints
        self.footprints: dict[str, LibFootprint] = {}  # loaded footprints by lib id
        roots = list(extra_dirs or []) + (kicad_share_dirs() if use_kicad else [])  # where to look
        for root in roots:  # each share folder
            for f in sorted((Path(root) / "symbols").glob("*.kicad_sym")):  # each symbol library
                self.sym_files.setdefault(f.stem, f)  # first one wins
            for d in sorted((Path(root) / "footprints").glob("*.pretty")):  # each footprint library
                self.fp_dirs.setdefault(d.stem, d)  # first one wins

    @property  # computed
    def kicad_available(self) -> bool:  # KiCad's libraries were found
        return bool(self.sym_files)  # any library file

    def libraries(self) -> list[str]:  # library names for the Components panel
        return [BUILTIN_LIB, BUILTIN_POWER_LIB] + [n for n in self.sym_files if n != BUILTIN_POWER_LIB]  # built-in first

    def _load_file(self, lib: str) -> None:  # parse one KiCad symbol library file
        path = self.sym_files.get(lib)  # its file
        if path is None:  # unknown
            return  # nothing to load
        for sym in parse_symbol_lib(path.read_text(encoding="utf-8"), lib).values():  # every symbol
            self.symbols.setdefault(sym.lib_id, sym)  # built-ins keep priority for "power"
        self.sym_files.pop(lib)  # loaded, do not parse again

    def symbol(self, lib_id: str) -> LibSymbol | None:  # one symbol by "Lib:Name"
        if lib_id not in self.symbols:  # not loaded yet
            self._load_file(lib_id.split(":", 1)[0])  # load its library
        return self.symbols.get(lib_id)  # may be None

    def names(self, lib: str) -> list[str]:  # every symbol name in one library
        if lib in self.sym_files:  # KiCad file not parsed: scan names quickly
            return self._index().get(lib, [])  # names from the index
        return sorted(sid.split(":", 1)[1] for sid in self.symbols if sid.startswith(lib + ":"))  # loaded names

    def _index(self) -> dict[str, list[str]]:  # library -> symbol names, scanned with a regex (fast)
        if self._name_index is None:  # first use
            self._name_index = {}  # start empty
            for lib, path in self.sym_files.items():  # each unparsed file
                text = path.read_text(encoding="utf-8", errors="replace")  # file text
                self._name_index[lib] = re.findall(r'^\s*\(symbol "([^"]+?)"(?!_\d+_\d+")', text, re.M)  # top-level symbol names only
                self._name_index[lib] = [n for n in self._name_index[lib] if not re.search(r"_\d+_\d+$", n)]  # drop unit sub-symbols
        return self._name_index  # the index

    def search(self, text: str, limit: int = 200) -> list[str]:  # lib ids whose name, library or description match every word
        words = text.lower().split()  # words to match
        hits: list[str] = []  # results
        for sid, sym in self.symbols.items():  # loaded symbols (built-ins and opened libraries)
            hay = f"{sid} {sym.description} {sym.props.get('ki_keywords', '')}".lower()  # searchable text
            if all(w in hay for w in words):  # every word found
                hits.append(sid)  # keep it
        for lib, names in self._index().items():  # unparsed KiCad libraries: names only
            if lib not in self.sym_files:  # already parsed above
                continue  # skip
            for name in names:  # each name
                sid = f"{lib}:{name}"  # lib id
                if sid not in self.symbols and all(w in sid.lower() for w in words):  # match on the name
                    hits.append(sid)  # keep it
            if len(hits) >= limit:  # enough
                break  # stop scanning
        return hits[:limit]  # first matches

    def footprint(self, lib_id: str) -> LibFootprint | None:  # one footprint by "Lib:Name"
        if lib_id in self.footprints:  # cached
            return self.footprints[lib_id]  # reuse
        lib, _, name = lib_id.partition(":")  # split the id
        node = None  # footprint node
        path = self.fp_dirs.get(lib, Path("-")) / f"{name}.kicad_mod"  # KiCad file
        if path.is_file():  # KiCad has it
            node = sexpr.parse(path.read_text(encoding="utf-8"))  # parse it
        elif lib_id in self.builtin_fps:  # generated one
            node = copy.deepcopy(self.builtin_fps[lib_id])  # copy it
        if node is None:  # not found
            return None  # caller explains
        node[0] = S("footprint")  # KiCad 5 files say "module"
        node[1] = lib_id  # boards store the full id
        fp = footprint_from_node(node, lib_id)  # parse pads and outline
        self.footprints[lib_id] = fp  # cache it
        return fp  # found

    def footprint_names(self, lib: str) -> list[str]:  # every footprint in one library
        if lib in self.fp_dirs:  # KiCad folder
            return sorted(p.stem for p in self.fp_dirs[lib].glob("*.kicad_mod"))  # file names
        return sorted(k.split(":", 1)[1] for k in self.builtin_fps if k.startswith(lib + ":"))  # generated ones

    def footprint_libraries(self) -> list[str]:  # library names for the footprint picker
        libs = {k.split(":", 1)[0] for k in self.builtin_fps}  # generated libraries
        return sorted(libs | set(self.fp_dirs))  # plus KiCad's


_DEFAULT: Library | None = None  # shared library (scanning folders takes a moment)


def default_library() -> Library:  # the library every editor shares
    global _DEFAULT  # module-level cache
    if _DEFAULT is None:  # first use
        _DEFAULT = Library()  # scan once
    return _DEFAULT  # shared
