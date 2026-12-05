"""Control panel layout: enclosure, mounting plate, DIN rails, ducts and devices in 2D and 3D, plus a rough heat estimate."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # panel data is saved as JSON
import subprocess  # FreeCAD runs in the background to make STEP files
import xml.etree.ElementTree as ET  # cabinet page inside the .qet file
from dataclasses import asdict, dataclass, field, fields  # plain records
from pathlib import Path  # file paths
from typing import Any  # generic JSON values

from .wiring import Wiring, _natural  # wiring model and natural sort

PANEL_FILE = "wiring/panel.json"  # where the panel layout lives inside the project folder

HEAT_LIMITS = (  # stated limits for the heat estimate
    "Rough steady-state estimate: total heat loss divided by (k x effective surface), k = 5.5 W/m2K for painted sheet steel, "  # method
    "effective surface from a simplified wall-mounted formula. No air flow, solar gain, fans or hot spots. "  # what it ignores
    "Not an IEC TR 60890 or IEC 61439 temperature-rise verification."  # what it is not
)  # end of limits text

FIT_LIMITS = "Fit check uses box sizes only (no wire bend radius, door devices or clearance rules from the device makers)."  # stated limits for the layout

# kind -> (width, height, depth in mm, heat loss W, where it is mounted): typical sizes, edited per device when known
SIZES = {  # default physical data per wiring kind
    "breaker": (17.6, 90, 70, 2.0, "plate"),  # one DIN module breaker
    "breaker_3p": (45, 97, 80, 6.0, "plate"),  # motor protection breaker
    "contactor_coil": (45, 75, 85, 3.0, "plate"),  # contactor (its contacts share the body)
    "power_supply": (40, 90, 115, 10.0, "plate"),  # small 24 V DIN supply
    "plc_input": (100, 100, 75, 8.0, "plate"),  # compact PLC (all points of one tag share one body)
    "plc_output": (100, 100, 75, 8.0, "plate"),  # compact PLC
    "plc_analog_in": (100, 100, 75, 8.0, "plate"),  # compact PLC
    "terminal": (5.2, 45, 40, 0.2, "plate"),  # one feed-through terminal
    "generic": (45, 90, 70, 1.0, "plate"),  # anything else on the plate
    "pushbutton_no": (30, 30, 50, 0.0, "door"),  # 22 mm push button on the door
    "pushbutton_nc": (30, 30, 50, 0.0, "door"),  # 22 mm push button on the door
    "estop": (40, 40, 60, 0.0, "door"),  # 22 mm mushroom head on the door
    "lamp": (30, 30, 50, 0.5, "door"),  # 22 mm pilot light on the door
}  # end of sizes; other kinds (motors, sensors, solenoids, contacts) are in the field or part of another body

ORDER = ("breaker_3p", "breaker", "power_supply", "plc_input", "plc_output", "plc_analog_in", "contactor_coil", "generic", "terminal")  # left-to-right, top-to-bottom placement order


@dataclass  # plain record
class Enclosure:  # the cabinet
    width_mm: float = 600.0  # outside width
    height_mm: float = 600.0  # outside height
    depth_mm: float = 250.0  # outside depth
    plate_margin_mm: float = 25.0  # gap from the cabinet side to the mounting plate
    duct_mm: float = 40.0  # wire duct width (horizontal and vertical)
    rail_gap_mm: float = 20.0  # clearance between a device row and the next duct
    ambient_c: float = 30.0  # air temperature around the cabinet
    max_internal_c: float = 50.0  # highest allowed inside air temperature (from the device data sheets)
    wall_mounted: bool = True  # wall mounted (back not cooling) or free standing


@dataclass  # plain record
class Placed:  # one physical item on the plate or door
    tag: str  # wiring tag such as -K1 (or strip name -X1 for terminals)
    kind: str  # wiring kind
    x: float  # left edge on the plate in mm (from the plate's left)
    y: float  # top edge on the plate in mm (from the plate's top)
    w: float  # width in mm
    h: float  # height in mm
    d: float  # depth in mm
    power_w: float = 0.0  # heat loss
    mount: str = "plate"  # plate or door
    step_file: str = ""  # STEP model, if any
    count: int = 1  # how many units (terminals in one strip)


@dataclass  # plain record
class Rail:  # one DIN rail or wire duct
    kind: str  # "rail" or "duct"
    x: float  # left edge on the plate
    y: float  # top edge on the plate
    w: float  # width
    h: float  # height


@dataclass  # plain record
class PanelFinding:  # one layout or heat result
    severity: str  # Error, Warning or Info
    text: str  # plain words


@dataclass  # plain record
class HeatResult:  # rough cabinet temperature estimate
    power_w: float  # total heat loss inside
    surface_m2: float  # effective cooling surface
    rise_k: float  # temperature rise above ambient
    internal_c: float  # estimated inside air temperature
    ok: bool  # under the user's limit
    limits: str = HEAT_LIMITS  # stated limits


class Panel:  # one control panel layout
    """Physical items placed on rails between wire ducts, a door with operator devices, and the enclosure."""  # class purpose

    def __init__(self, enclosure: Enclosure | None = None) -> None:  # empty panel
        self.enclosure = enclosure or Enclosure()  # cabinet
        self.items: list[Placed] = []  # placed items
        self.rails: list[Rail] = []  # rails and ducts

    # ---- geometry -------------------------------------------------------
    @property  # computed
    def plate(self) -> tuple[float, float]:  # mounting plate width and height
        e = self.enclosure  # short name
        return e.width_mm - 2 * e.plate_margin_mm, e.height_mm - 2 * e.plate_margin_mm  # plate size

    @staticmethod  # no panel needed
    def physical_items(wiring: Wiring) -> list[Placed]:  # one physical body per tag (terminals: one per strip)
        bodies: dict[str, Placed] = {}  # tag -> body
        for d in wiring.devices.values():  # each wiring device
            if d.kind not in SIZES:  # field device or a contact of another body
                continue  # not on the panel
            w, h, dep, heat, mount = SIZES[d.kind]  # defaults for the kind
            key = (d.strip or d.tag.split(".")[0]) if d.kind == "terminal" else d.tag  # terminals group per strip
            if key in bodies:  # body already listed
                if d.kind == "terminal":  # one more terminal in the strip
                    bodies[key].count += 1  # count it
                    bodies[key].w += d.width_mm or w  # strip gets wider
                    bodies[key].power_w += d.power_w or heat  # and warmer
                continue  # nothing else
            bodies[key] = Placed(key, d.kind, 0, 0, d.width_mm or w, d.height_mm or h, d.depth_mm or dep, d.power_w or heat, mount, d.step_file)  # new body
        rank = {k: i for i, k in enumerate(ORDER)}  # placement order
        return sorted(bodies.values(), key=lambda p: (rank.get(p.kind, 99), _natural(p.tag)))  # sorted for placement

    def auto_layout(self, wiring: Wiring) -> list[PanelFinding]:  # place every body on rails, rows top to bottom
        e = self.enclosure  # short name
        pw, ph = self.plate  # plate size
        self.items, self.rails = [], []  # start again
        out: list[PanelFinding] = []  # findings
        bodies = self.physical_items(wiring)  # what must fit
        plate_bodies = [b for b in bodies if b.mount == "plate"]  # on the plate
        door = [b for b in bodies if b.mount == "door"]  # on the door
        usable_w = pw - 2 * e.duct_mm  # between the two vertical ducts
        self.rails.append(Rail("duct", 0, 0, e.duct_mm, ph))  # left vertical duct
        self.rails.append(Rail("duct", pw - e.duct_mm, 0, e.duct_mm, ph))  # right vertical duct
        self.rails.append(Rail("duct", e.duct_mm, 0, usable_w, e.duct_mm))  # top duct
        y = e.duct_mm + e.rail_gap_mm  # first row top
        row: list[Placed] = []  # bodies in the current row
        x = e.duct_mm + 5  # first x in the row

        def close_row() -> None:  # finish one row: rail under it, duct below
            nonlocal y, row, x  # update outer values
            if not row:  # nothing in it
                return  # skip
            tallest = max(b.h for b in row)  # row height
            for b in row:  # centre each body on the rail
                b.y = y + (tallest - b.h) / 2  # vertical centring
            self.rails.append(Rail("rail", e.duct_mm, y + tallest / 2 - 17.5, usable_w, 35))  # 35 mm DIN rail through the middle
            y += tallest + e.rail_gap_mm  # below the row
            self.rails.append(Rail("duct", e.duct_mm, y, usable_w, e.duct_mm))  # horizontal duct
            y += e.duct_mm + e.rail_gap_mm  # next row top
            row, x = [], e.duct_mm + 5  # empty row

        last_kind = None  # start terminals on their own row
        for b in plate_bodies:  # each body in order
            if (b.kind == "terminal" and last_kind != "terminal" and row) or x + b.w > e.duct_mm + usable_w - 5:  # new row needed
                close_row()  # finish this row
            b.x = x  # place it
            row.append(b)  # in this row
            self.items.append(b)  # keep it
            x += b.w + 2  # 2 mm gap
            last_kind = b.kind  # remember
        close_row()  # last row
        if y - e.rail_gap_mm > ph:  # ran off the bottom
            out.append(PanelFinding("Error", f"Devices need about {y - e.rail_gap_mm:.0f} mm of plate height but the plate is {ph:.0f} mm. Choose a taller cabinet."))  # does not fit
        for b in self.items:  # depth check
            if b.d > e.depth_mm - 30:  # 30 mm for plate and door clearance
                out.append(PanelFinding("Error", f"{b.tag} is {b.d:.0f} mm deep; the cabinet allows about {e.depth_mm - 30:.0f} mm"))  # too deep
        dx = 60.0  # door devices in a grid from the top left
        for i, b in enumerate(door):  # each door device
            b.x, b.y = 60 + (i % 5) * dx, 60 + (i // 5) * dx  # grid position
            if b.x + b.w > pw or b.y + b.h > ph:  # off the door
                out.append(PanelFinding("Error", f"{b.tag} does not fit on the door"))  # too many
            self.items.append(b)  # keep it
        used = sum(b.w * b.h for b in self.items if b.mount == "plate") / max(1.0, pw * ph)  # plate fill
        out.append(PanelFinding("Info", f"{len(plate_bodies)} items on the plate ({used * 100:.0f} % of plate area), {len(door)} on the door. {FIT_LIMITS}"))  # summary
        if used > 0.6:  # very full
            out.append(PanelFinding("Warning", "Plate is more than 60 % full; leave spare space (often 20 % or more) for changes"))  # spare space advice
        return out  # findings

    # ---- heat -----------------------------------------------------------
    def heat(self) -> HeatResult:  # rough inside temperature
        e = self.enclosure  # short name
        w, h, d = e.width_mm / 1000, e.height_mm / 1000, e.depth_mm / 1000  # metres
        if e.wall_mounted:  # back against a wall does not cool
            area = 1.4 * w * (h + d) + 1.8 * d * h  # simplified effective surface, wall mounted
        else:  # free standing
            area = 1.8 * h * (w + d) + 1.4 * w * d  # simplified effective surface, free standing
        power = sum(b.power_w for b in self.items)  # total heat loss
        rise = power / (5.5 * area) if area else 0.0  # temperature rise
        inside = e.ambient_c + rise  # inside air
        return HeatResult(power, area, rise, inside, inside <= e.max_internal_c)  # result

    # ---- 3D -------------------------------------------------------------
    def boxes_3d(self) -> list[tuple[str, float, float, float, float, float, float, str]]:  # (name, x, y, z, w, h, d, colour) in mm
        e = self.enclosure  # short name
        out = [("Plate", e.plate_margin_mm, e.plate_margin_mm, 0, self.plate[0], self.plate[1], 3, "#C8CDD3")]  # mounting plate (z = 0 at the back)
        for r in self.rails:  # rails and ducts
            depth = 7.5 if r.kind == "rail" else 60  # rail or duct depth
            out.append((r.kind.title(), e.plate_margin_mm + r.x, e.plate_margin_mm + r.y, 3, r.w, r.h, depth, "#9AA3AD" if r.kind == "rail" else "#5B6470"))  # box
        for b in self.items:  # devices
            if b.mount == "plate":  # on the plate
                out.append((b.tag, e.plate_margin_mm + b.x, e.plate_margin_mm + b.y, 10.5, b.w, b.h, b.d, _colour(b.kind)))  # on the rail
            else:  # on the door, sticking inwards from the front
                out.append((b.tag, e.plate_margin_mm + b.x, e.plate_margin_mm + b.y, e.depth_mm - b.d, b.w, b.h, b.d, _colour(b.kind)))  # behind the door
        return out  # every box

    def to_obj(self) -> str:  # simple Wavefront OBJ of every box (y up, millimetres)
        lines = ["# Axiom Studio panel layout (boxes only, sizes in mm)"]  # header
        n = 0  # vertex counter
        for name, x, y, z, w, h, d, _c in self.boxes_3d():  # each box
            top = self.enclosure.height_mm - y  # flip so y is up
            lines.append(f"o {name}")  # object name
            for dx in (0, w):  # 8 corners
                for dy in (0, -h):  # down from the top edge
                    for dz in (0, d):  # out from the back
                        lines.append(f"v {x + dx:g} {top + dy:g} {z + dz:g}")  # vertex
            for f in ((1, 2, 4, 3), (5, 7, 8, 6), (1, 5, 6, 2), (3, 4, 8, 7), (1, 3, 7, 5), (2, 6, 8, 4)):  # 6 faces
                lines.append("f " + " ".join(str(n + i) for i in f))  # face
            n += 8  # next box
        return "\n".join(lines) + "\n"  # OBJ text

    def freecad_script(self, out_step: Path, base_dir: Path) -> str:  # FreeCADCmd script that builds the panel and writes STEP
        lines = ["import FreeCAD, Part, Import  # FreeCAD modules", "doc = FreeCAD.newDocument('Panel')  # new document", "shapes = []  # every solid"]  # header
        for name, x, y, z, w, h, d, _c in self.boxes_3d():  # each box
            step = next((b.step_file for b in self.items if b.tag == name and b.step_file), "")  # device STEP if any
            top = self.enclosure.height_mm - y - h  # FreeCAD z up: bottom edge
            if step and (base_dir / step).exists():  # real device model
                lines.append(f"s = Part.read({str((base_dir / step).as_posix())!r}); s.translate(FreeCAD.Vector({x:g}, {z:g}, {top:g})); shapes.append(s)  # {name} from STEP")  # import it
            else:  # plain box
                lines.append(f"shapes.append(Part.makeBox({w:g}, {d:g}, {h:g}, FreeCAD.Vector({x:g}, {z:g}, {top:g})))  # {name}")  # box
        lines.append(f"Part.makeCompound(shapes).exportStep({str(Path(out_step).as_posix())!r})  # write STEP")  # export
        return "\n".join(lines) + "\n"  # script text

    def export_step(self, freecad_cmd: str, out_step: Path, base_dir: Path, timeout: int = 300) -> subprocess.CompletedProcess:  # run FreeCAD in the background
        script = Path(out_step).with_suffix(".py")  # script next to the STEP
        script.write_text(self.freecad_script(out_step, base_dir), encoding="utf-8")  # write it
        return subprocess.run([freecad_cmd, str(script)], capture_output=True, text=True, timeout=timeout)  # run FreeCADCmd (no window)

    def to_svg(self) -> str:  # 2D front view of the plate for documents
        pw, ph = self.plate  # plate size
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-10 -10 {pw + 20:g} {ph + 20:g}" width="{pw + 20:g}mm" height="{ph + 20:g}mm">', f'<rect x="0" y="0" width="{pw:g}" height="{ph:g}" fill="#eef0f2" stroke="#333"/>']  # plate
        for r in self.rails:  # rails and ducts
            parts.append(f'<rect x="{r.x:g}" y="{r.y:g}" width="{r.w:g}" height="{r.h:g}" fill="{"#c9ced4" if r.kind == "rail" else "#9aa3ad"}" stroke="#555" stroke-width="0.5"/>')  # rail or duct
        for b in self.items:  # devices
            if b.mount == "plate":  # plate only
                parts.append(f'<rect x="{b.x:g}" y="{b.y:g}" width="{b.w:g}" height="{b.h:g}" fill="{_colour(b.kind)}" stroke="#222" stroke-width="0.6"/><text x="{b.x + 2:g}" y="{b.y + 10:g}" font-size="8">{b.tag}</text>')  # device
        parts.append("</svg>")  # end
        return "\n".join(parts) + "\n"  # SVG text

    # ---- QElectroTech cabinet page -------------------------------------
    def write_qet_page(self, root: ET.Element, order: int, defs: dict[str, ET.Element]) -> None:  # add the "Cabinet layout" page (1 drawing unit = 1 mm, like QElectroTech's own example)
        from .qelectrotech import _diagram, _info, _stable  # helpers (late import avoids a cycle)
        page = _diagram(root, "Cabinet layout", order)  # new page
        m = 45.0  # offset of the plate on the sheet
        shapes = ET.SubElement(page, "shapes")  # rectangles
        pw, ph = self.plate  # plate size
        for i, (x, y, w, h) in enumerate([(0, 0, pw, ph)] + [(r.x, r.y, r.w, r.h) for r in self.rails]):  # plate, rails, ducts
            ET.SubElement(shapes, "shape", {"type": "Rectangle", "x1": f"{m + x:g}", "y1": f"{m + y:g}", "x2": f"{m + x + w:g}", "y2": f"{m + y + h:g}", "z": "0", "layer": "50", "closed": "0", "is_movable": "1", "rx": "0", "ry": "0", "uuid": _stable("shape", str(order), str(i))})  # one rectangle
        for b in self.items:  # each plate item
            if b.mount != "plate":  # door devices are not on the plate drawing
                continue  # skip
            name = f"cabinet_layout/{b.tag.lstrip('-').lower()}-{_stable('thumb', b.tag)[1:9]}.elmt"  # thumbnail definition name
            d = ET.Element("definition", {"type": "element", "version": "0.100", "width": f"{max(1, round(b.w))}", "height": f"{max(1, round(b.h))}", "hotspot_x": "0", "hotspot_y": "0", "link_type": "thumbnail"})  # thumbnail definition
            ET.SubElement(d, "uuid", {"uuid": _stable("thumbdef", b.tag)})  # its UUID
            ET.SubElement(ET.SubElement(d, "names"), "name", {"lang": "en"}).text = f"{b.tag} footprint"  # its name
            desc = ET.SubElement(d, "description")  # drawing
            ET.SubElement(desc, "rect", {"x": "0", "y": "0", "width": f"{b.w:g}", "height": f"{b.h:g}", "rx": "0", "ry": "0", "antialias": "false", "style": "line-style:normal;line-weight:normal;filling:white;color:black"})  # outline
            defs[name] = d  # embed it
            e = ET.SubElement(page.find("elements"), "element", {"type": f"embed://import/{name}", "uuid": _stable("thumbel", b.tag), "x": f"{m + b.x:g}", "y": f"{m + b.y:g}", "z": "10", "orientation": "0", "prefix": "", "freezeLabel": "false", "is_movable": "1"})  # placed thumbnail
            ET.SubElement(e, "terminals")  # none
            infos = ET.SubElement(e, "elementInformations")  # informations
            for key, value in (("label", b.tag), ("panel_of", ("strip:" + b.tag.lstrip("-")) if b.kind == "terminal" else b.tag), ("width_mm", float(b.w)), ("height_mm", float(b.h)), ("depth_mm", float(b.d)), ("step_file", b.step_file)):  # same keys as QElectroTech's 3D example
                _info(infos, key, value)  # write it
            ET.SubElement(e, "dynamic_texts")  # none
            ET.SubElement(e, "texts_groups")  # none

    def read_qet_positions(self, qet_proj) -> int:  # take item positions from a cabinet page edited in QElectroTech
        moved = 0  # items updated
        for page in qet_proj.diagrams:  # each page
            for el in page.elements:  # each element
                owner = el.info.get("panel_of", "")  # which tag it shows
                tag = ("-" + owner[6:]) if owner.startswith("strip:") else owner  # strip names back to tags
                item = next((b for b in self.items if b.tag == tag), None)  # matching item
                if item is not None:  # found
                    item.x, item.y = el.x - 45.0, el.y - 45.0  # back to plate coordinates
                    moved += 1  # count it
        return moved  # how many moved

    # ---- save and load --------------------------------------------------
    def to_dict(self) -> dict[str, Any]:  # JSON-ready data
        return {"schema": 1, "enclosure": asdict(self.enclosure), "items": [asdict(b) for b in self.items], "rails": [asdict(r) for r in self.rails]}  # everything

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict[str, Any]) -> "Panel":  # rebuild from JSON
        p = cls(_rec(Enclosure, data.get("enclosure", {})))  # enclosure
        p.items = [_rec(Placed, b) for b in data.get("items", [])]  # items
        p.rails = [_rec(Rail, r) for r in data.get("rails", [])]  # rails
        return p  # finished

    def save(self, path: Path) -> Path:  # write to disk
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")  # write JSON
        return path  # where it went

    @classmethod  # alternative constructor
    def load(cls, path: Path) -> "Panel":  # read from disk
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))  # parse JSON


def _rec(cls: type, data: dict[str, Any]) -> Any:  # build a record ignoring unknown keys
    names = {f.name for f in fields(cls)}  # accepted fields
    return cls(**{k: v for k, v in data.items() if k in names})  # known keys only


def _colour(kind: str) -> str:  # display colour per kind (our own palette)
    return {"breaker": "#E8EEF5", "breaker_3p": "#D8E2EE", "contactor_coil": "#C9D6E6", "power_supply": "#B9C7A8", "terminal": "#9FC5E8", "pushbutton_no": "#4ADE80", "pushbutton_nc": "#F87171", "estop": "#EF4444", "lamp": "#FBBF24"}.get(kind, "#A8B3C7" if kind.startswith("plc") else "#D0D4DA")  # colour


def load_project_panel(project) -> Panel:  # open the project's panel, or an empty one
    path = project.path(PANEL_FILE)  # standard place
    return Panel.load(path) if path.exists() else Panel()  # load or new


def save_project_panel(project, panel: Panel) -> Path:  # save and remember the file
    project.model.files["panel"] = PANEL_FILE  # the model knows where it is
    return panel.save(project.path(PANEL_FILE))  # write it
