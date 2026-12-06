"""Documents and manufacturing: combined BOM, revisions, build steps, drawings (SVG/DXF/PDF), exploded views, pick-and-place."""  # module purpose

from __future__ import annotations  # allow modern type hints

import csv  # CSV export
import hashlib  # stale-output detection
import io  # CSV into a string
import json  # revision snapshots
import math  # projections
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # file paths

from ..core.model import SystemModel  # shared model
from .kicad import PcbInfo  # board data

LIMITS_BOM = "Quantities come from the project model and the board file. Prices, stock and alternates are not looked up (offline)."  # honest limits
LIMITS_DRAWING = ("Part and exploded sheets are drawn from bounding boxes in the project model (overall sizes only). The CAD part sheet uses hidden-line "  # part 1
                  "projection of the real solid, with sections, details, GD&T annotations and sheet formats from the CAD Drawing tab. Check every drawing before it goes to a supplier.")  # part 2
SOURCES = ("PCB", "Mechanical", "Electrical", "Bought-in")  # BOM line sources (filter values)


# ---- combined BOM ------------------------------------------------------------------------
@dataclass  # plain record
class BomLine:  # one BOM row (identical parts grouped)
    item: int  # line number (also the balloon number on assembly drawings)
    designators: list[str]  # R1, R2, ...
    qty: int  # quantity
    value: str  # value or description
    footprint: str  # footprint or size
    mpn: str = ""  # manufacturer part number
    manufacturer: str = ""  # manufacturer
    source: str = "PCB"  # PCB, Mechanical, Electrical, Bought-in
    changed: str = ""  # "", "new", "changed" compared with the last revision

    def key(self) -> str:  # identity used to compare revisions
        return f"{self.source}|{self.value}|{self.footprint}|{self.mpn}"  # same part, same key


def _source_of(designator: str, props: dict) -> str:  # decide the BOM source of a part
    if props.get("source") in SOURCES:  # set explicitly
        return props["source"]  # use it
    if props.get("cad") or props.get("size_mm"):  # has a mechanical body only
        return "Mechanical"  # mechanical part
    if designator[:1] in ("M",) or designator[:2] in ("BT", "SW", "XT"):  # motors, batteries, switches, cables
        return "Bought-in"  # bought complete
    if designator[:1] in ("X", "Q", "K", "F", "S") and props.get("panel"):  # panel items (IEC 81346 letters)
        return "Electrical"  # panel part
    return "PCB"  # everything else is on the board


def build_bom(model: SystemModel, pcb: PcbInfo | None = None) -> list[BomLine]:  # group parts into BOM lines
    groups: dict[str, BomLine] = {}  # key -> line
    seen: set[str] = set()  # designators already counted
    for part in sorted(model.parts.values(), key=lambda p: _natural(p.designator)):  # model parts in natural order
        if part.props.get("dnp"):  # do not populate
            continue  # not in the BOM
        line = BomLine(0, [part.designator], 1, part.value, part.footprint.split(":")[-1],  # new line
                       part.props.get("mpn", ""), part.props.get("manufacturer", ""), _source_of(part.designator, part.props))  # more fields
        k = line.key()  # identity
        if k in groups:  # same as an earlier part
            groups[k].designators.append(part.designator)  # add designator
            groups[k].qty += 1  # count it
        else:  # first of its kind
            groups[k] = line  # new line
        seen.add(part.designator)  # counted
    for fp in (pcb.footprints if pcb else []):  # board parts not in the model yet
        if fp.reference in seen or fp.reference.startswith("#") or not fp.reference:  # already counted or power flag
            continue  # skip
        line = BomLine(0, [fp.reference], 1, fp.value, fp.lib_id.split(":")[-1], source="PCB")  # board-only part
        k = line.key()  # identity
        if k in groups:  # same kind
            groups[k].designators.append(fp.reference)  # add
            groups[k].qty += 1  # count
        else:  # new kind
            groups[k] = line  # add
        seen.add(fp.reference)  # counted
    lines = sorted(groups.values(), key=lambda l: (SOURCES.index(l.source), _natural(l.designators[0])))  # by source then designator
    for i, line in enumerate(lines, start=1):  # number them
        line.item = i  # item number
    return lines  # finished BOM


def _natural(text: str) -> tuple:  # R2 before R10
    head = text.rstrip("0123456789")  # letters
    tail = text[len(head):]  # digits
    return (head, int(tail) if tail else 0)  # sortable


def mark_changes(lines: list[BomLine], previous: list[dict]) -> list[BomLine]:  # compare with the last revision
    old = {f"{d['source']}|{d['value']}|{d['footprint']}|{d.get('mpn', '')}": d for d in previous}  # by key
    for line in lines:  # each line
        before = old.get(line.key())  # same part last time
        if before is None:  # not there before
            line.changed = "new"  # mark new
        elif before["qty"] != line.qty or sorted(before["designators"]) != sorted(line.designators):  # count or places changed
            line.changed = "changed"  # mark changed
    return lines  # same list


def bom_csv(lines: list[BomLine], source: str = "") -> str:  # CSV text, optionally one source only
    buf = io.StringIO()  # text buffer
    w = csv.writer(buf, lineterminator="\n")  # CSV writer
    w.writerow(["Item", "Qty", "Designators", "Value", "Footprint", "MPN", "Manufacturer", "Source", "Changed"])  # header
    for l in lines:  # each line
        if source and l.source != source:  # filtered out
            continue  # skip
        w.writerow([l.item, l.qty, " ".join(l.designators), l.value, l.footprint, l.mpn, l.manufacturer, l.source, l.changed])  # row
    return buf.getvalue()  # text


def save_revision(folder: Path, name: str, lines: list[BomLine]) -> Path:  # snapshot a BOM for later comparison
    folder.mkdir(parents=True, exist_ok=True)  # make the folder
    path = folder / f"bom_{name}.json"  # file
    path.write_text(json.dumps([asdict(l) for l in lines], indent=1), encoding="utf-8")  # write it
    return path  # file


def latest_revision(folder: Path) -> tuple[str, list[dict]]:  # newest snapshot (name, rows) or ("", [])
    files = sorted(folder.glob("bom_*.json"), key=lambda p: p.stat().st_mtime) if folder.exists() else []  # oldest first
    if not files:  # none yet
        return "", []  # nothing to compare
    return files[-1].stem.removeprefix("bom_"), json.loads(files[-1].read_text(encoding="utf-8"))  # newest


# ---- pick and place ----------------------------------------------------------------------
def pick_and_place_csv(pcb: PcbInfo) -> str:  # placement file for the assembly house
    buf = io.StringIO()  # text buffer
    w = csv.writer(buf, lineterminator="\n")  # writer
    w.writerow(["Designator", "Value", "Package", "Mid X (mm)", "Mid Y (mm)", "Rotation", "Side"])  # header
    ox, oy = (pcb.outline_mm[0], pcb.outline_mm[3]) if pcb.outline_mm else (0.0, 0.0)  # origin at the board's lower-left corner
    for fp in sorted(pcb.footprints, key=lambda f: _natural(f.reference)):  # each footprint
        if fp.reference.startswith("#"):  # not a real part
            continue  # skip
        w.writerow([fp.reference, fp.value, fp.lib_id.split(":")[-1], f"{fp.at[0] - ox:.3f}", f"{oy - fp.at[1]:.3f}",  # position, y flipped to up
                    f"{fp.at[2]:.1f}", "Top" if fp.layer.startswith("F") else "Bottom"])  # rotation and side
    return buf.getvalue()  # text


# ---- build instructions ------------------------------------------------------------------
@dataclass  # plain record
class BuildStep:  # one step of the build instructions
    number: int  # step number
    title: str  # short title
    detail: str  # what to do
    parts: list[str] = field(default_factory=list)  # designators used
    check: str = ""  # how to check it worked


def build_steps(model: SystemModel, lines: list[BomLine], pcb: PcbInfo | None = None) -> list[BuildStep]:  # generate the build order
    steps: list[BuildStep] = []  # result
    def add(title: str, detail: str, parts: list[str] | None = None, check: str = "") -> None:  # append a step
        steps.append(BuildStep(len(steps) + 1, title, detail, parts or [], check))  # numbered step
    pcb_lines = [l for l in lines if l.source == "PCB"]  # board parts
    if pcb_lines:  # there is a board
        add("Order the bare board", "Send the fabrication pack (Gerber X2 and drill files) to the board maker. "  # detail, part 1
            f"{pcb.copper_layers if pcb else 2} copper layers, {pcb.thickness_mm if pcb else 1.6} mm thick.", [], "Board matches the outline drawing")  # part 2
        bottom = {fp.reference for fp in (pcb.footprints if pcb else []) if fp.layer.startswith("B")}  # bottom-side parts
        top_parts = [d for l in pcb_lines for d in l.designators if d not in bottom]  # top-side parts
        if bottom:  # two-sided assembly
            add("Assemble the bottom side", "Paste, place and reflow the bottom-side parts first.", sorted(bottom, key=_natural), "No bridges under a lens")  # bottom first
        add("Assemble the top side", "Paste, place and reflow (or hand-solder) the top-side parts using the pick-and-place file.", top_parts, "Visual check: polarity marks on ICs, diodes and capacitors")  # top
        add("Power-up test", "Before fitting the MCU firmware, power the board from a current-limited supply and measure every rail.", [],  # detail
            "Rails within tolerance, supply current as expected")  # check
    fw = model.files.get("firmware_elf") or model.files.get("firmware")  # firmware file if known
    if any(l.value.upper().startswith(("STM32", "PIC", "LPC", "MIMXRT", "ATSAM")) for l in pcb_lines):  # a programmable MCU
        add("Flash the firmware", f"Open Firmware and MCU, connect the debug probe and press Flash{' (' + fw + ')' if fw else ''}.", [], "Board answers on the debug link")  # flash
    mech = [d for l in lines if l.source == "Mechanical" for d in l.designators]  # mechanical parts
    if mech or model.robot_links:  # there is a mechanical assembly
        order = list(model.robot_links) or mech  # robot bodies in model order, else parts
        add("Mechanical assembly", "Fit the parts in this order (see the exploded view): " + ", ".join(order) + ".", mech, "Nothing rubs; wheels and joints turn freely")  # mechanics
    bought = [d for l in lines if l.source in ("Bought-in", "Electrical") for d in l.designators]  # bought-in items
    if bought:  # motors, batteries, panel parts
        add("Fit bought-in items and wiring", "Mount and connect the bought-in items. Follow the wiring list for every wire.", bought, "Every wire end matches the wiring list")  # wiring
    add("Final test", "Run the project's test plan. The test report lists the engine and limits of every simulated result; real measurements replace them.", [],  # detail
        "All tests pass on the real machine")  # check
    return steps  # finished


def build_steps_markdown(project_name: str, steps: list[BuildStep]) -> str:  # build instructions as text
    out = [f"# {project_name}: build instructions", "", "Generated by Axiom Studio from the project model. Check each step against your own safety rules; this is not a certified procedure.", ""]  # header
    for s in steps:  # each step
        out.append(f"## Step {s.number}. {s.title}")  # heading
        out.append(s.detail)  # what to do
        if s.parts:  # parts used
            out.append("Parts: " + ", ".join(s.parts))  # list them
        if s.check:  # check
            out.append(f"Check: {s.check}")  # how to know it worked
        out.append("")  # blank line
    return "\n".join(out)  # text


# ---- drawings (shared primitives for SVG, DXF and PDF) -----------------------------------
@dataclass  # plain record
class Sheet:  # one drawing sheet in millimetres, origin at the lower-left corner
    title: str  # drawing title
    number: str  # drawing number
    width: float = 420.0  # A3 landscape width
    height: float = 297.0  # A3 landscape height
    scale: str = "1:1"  # stated scale
    revision: str = "A"  # revision letter
    entities: list[tuple] = field(default_factory=list)  # ("line", x1, y1, x2, y2), ("text", x, y, text, size), ("circle", x, y, r)

    def line(self, x1: float, y1: float, x2: float, y2: float) -> None:  # add a line
        self.entities.append(("line", x1, y1, x2, y2))  # store it

    def rect(self, x: float, y: float, w: float, h: float) -> None:  # add a rectangle as four lines
        for a in ((x, y, x + w, y), (x + w, y, x + w, y + h), (x + w, y + h, x, y + h), (x, y + h, x, y)):  # sides
            self.line(*a)  # each side

    def text(self, x: float, y: float, text: str, size: float = 3.5) -> None:  # add text (ISO 3098 sizes 2.5/3.5/5/7)
        self.entities.append(("text", x, y, text, size))  # store it

    def circle(self, x: float, y: float, r: float) -> None:  # add a circle
        self.entities.append(("circle", x, y, r))  # store it


def frame_and_title_block(sheet: Sheet, project: str, limits: str = LIMITS_DRAWING) -> None:  # ISO 5457 border and ISO 7200 title block
    sheet.rect(10, 10, sheet.width - 20, sheet.height - 20)  # 10 mm border (20 mm filing margin simplified)
    x0, y0 = sheet.width - 190, 10  # title block, 180 mm wide, bottom right
    sheet.rect(x0, y0, 180, 36)  # block outline
    for y in (y0 + 9, y0 + 18, y0 + 27):  # row lines
        sheet.line(x0, y, x0 + 180, y)  # row
    sheet.line(x0 + 110, y0, x0 + 110, y0 + 27)  # column line
    sheet.text(x0 + 2, y0 + 29, f"Project: {project}", 3.5)  # owner/project field
    sheet.text(x0 + 2, y0 + 20, f"Title: {sheet.title}", 3.5)  # title field
    sheet.text(x0 + 2, y0 + 11, f"Drawing no: {sheet.number}", 3.5)  # identifier field
    sheet.text(x0 + 112, y0 + 20, f"Scale {sheet.scale}", 3.5)  # scale
    sheet.text(x0 + 112, y0 + 11, f"Rev {sheet.revision}   A3", 3.5)  # revision and size
    sheet.text(x0 + 2, y0 + 2, "Dimensions in mm. ISO 128 / first-angle projection. Not certified.", 2.5)  # notes
    words, rows, cur = ("Limits: " + limits).split(), [], ""  # wrap the limits text
    for w in words:  # each word
        if len(cur) + len(w) > 120:  # line full (about 120 characters fit left of the title block)
            rows.append(cur)  # keep the line
            cur = ""  # start a new one
        cur = (cur + " " + w).strip()  # add the word
    rows.append(cur)  # last line
    for i, row in enumerate(rows):  # each line, top down
        sheet.text(15, 14 + 4 * (len(rows) - 1 - i), row, 2.5)  # honest limits on the sheet


def dimension(sheet: Sheet, x1: float, y1: float, x2: float, y2: float, offset: float, label: str) -> None:  # linear dimension with extension lines
    if abs(y1 - y2) < 1e-9:  # horizontal
        y = y1 + offset  # dimension line height
        sheet.line(x1, y1, x1, y + math.copysign(2, offset))  # extension line 1
        sheet.line(x2, y2, x2, y + math.copysign(2, offset))  # extension line 2
        sheet.line(x1, y, x2, y)  # dimension line
        for xa, d in ((x1, 1), (x2, -1)):  # arrow heads as short lines
            sheet.line(xa, y, xa + 3 * d, y + 1)  # upper stroke
            sheet.line(xa, y, xa + 3 * d, y - 1)  # lower stroke
        sheet.text((x1 + x2) / 2 - len(label) * 0.9, y + 1, label, 3.5)  # value above the line
    else:  # vertical
        x = x1 + offset  # dimension line position
        sheet.line(x1, y1, x + math.copysign(2, offset), y1)  # extension line 1
        sheet.line(x2, y2, x + math.copysign(2, offset), y2)  # extension line 2
        sheet.line(x, y1, x, y2)  # dimension line
        for ya, d in ((y1, 1), (y2, -1)):  # arrow heads
            sheet.line(x, ya, x + 1, ya + 3 * d)  # right stroke
            sheet.line(x, ya, x - 1, ya + 3 * d)  # left stroke
        sheet.text(x + 1.5, (y1 + y2) / 2, label, 3.5)  # value beside the line


def part_drawing(project: str, name: str, size_mm: tuple[float, float, float], number: str = "") -> Sheet:  # three-view manufacturing drawing of a block part
    sx, sy, sz = size_mm  # overall size
    sheet = Sheet(f"{name}", number or f"MFG-{name.upper()}")  # new sheet
    span = max(sx + sy, sy + sz, sx + sz)  # space needed by the views
    k = min(1.0, 220.0 / max(span, 1e-6))  # shrink big parts to fit
    nice = next((s for s in (1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01) if s <= k), 0.01)  # standard scale
    sheet.scale = f"1:{round(1 / nice):d}" if nice < 1 else "1:1"  # stated scale
    a, b, c = sx * nice, sy * nice, sz * nice  # scaled sizes
    fx, fy = 60, 150  # front view corner (x by z)
    sheet.rect(fx, fy, a, c)  # front view
    sheet.text(fx, fy + c + 4, "Front", 3.5)  # label
    sheet.rect(fx, fy - 20 - b, a, b)  # top view below the front view (first-angle)
    sheet.text(fx, fy - 20 - b - 6, "Top", 3.5)  # label
    sx0 = fx + a + 30  # side view right of the front view, clear of the height dimension
    sheet.rect(sx0, fy, b, c)  # left-side view, drawn on the right as first-angle projection places it (it used to fall off the sheet)
    sheet.text(sx0, fy + c + 4, "Left side", 3.5)  # label
    dimension(sheet, fx, fy, fx + a, fy, -8, f"{sx:g}")  # width
    dimension(sheet, fx + a, fy, fx + a, fy + c, 8, f"{sz:g}")  # height
    dimension(sheet, fx, fy - 20 - b, fx, fy - 20, -8, f"{sy:g}")  # depth
    frame_and_title_block(sheet, project)  # border and title block
    return sheet  # finished


# ---- exploded view -----------------------------------------------------------------------
@dataclass  # plain record
class AssemblyItem:  # one body in the assembly
    name: str  # body name
    size: tuple[float, float, float]  # box size in mm
    pos: tuple[float, float, float]  # centre position in mm
    item: int = 0  # BOM item / balloon number


def assembly_from_model(model: SystemModel, pcb: PcbInfo | None = None) -> list[AssemblyItem]:  # bodies from the robot model, CAD parts and the board
    items: list[AssemblyItem] = []  # result
    offsets: dict[str, tuple[float, float, float]] = {}  # link name -> position in mm
    roots = [n for n in model.robot_links if n not in {j.child for j in model.robot_joints.values()}]  # links with no parent
    for r in roots:  # each root
        offsets[r] = (0.0, 0.0, 0.0)  # at the origin
    changed = True  # walk joints until every child is placed (joint rotations ignored: boxes only)
    while changed:  # repeat
        changed = False  # assume done
        for j in model.robot_joints.values():  # each joint
            if j.parent in offsets and j.child not in offsets:  # parent placed, child not yet
                p = offsets[j.parent]  # parent position
                offsets[j.child] = (p[0] + j.xyz[0] * 1000, p[1] + j.xyz[1] * 1000, p[2] + j.xyz[2] * 1000)  # metres to mm
                changed = True  # keep going
    for name, link in model.robot_links.items():  # each body
        if link.box:  # box body
            size = tuple(v * 1000 for v in link.box)  # metres to mm
        elif link.cylinder:  # cylinder body, drawn as its bounding box (axis along y for wheels)
            r, l = link.cylinder  # radius and length
            size = (2 * r * 1000, l * 1000, 2 * r * 1000)  # bounding box
        else:  # no geometry
            continue  # skip
        items.append(AssemblyItem(name, size, offsets.get(name, (0.0, 0.0, 0.0))))  # add it
    for part in model.parts.values():  # mechanical parts with a size
        if part.props.get("size_mm"):  # has a body
            items.append(AssemblyItem(part.designator, tuple(part.props["size_mm"]), tuple(part.props.get("pos_mm", (0, 0, 0)))))  # add it
    if pcb and pcb.outline_mm:  # the board as a plate
        x0, y0, x1, y1 = pcb.outline_mm  # outline
        items.append(AssemblyItem("PCB", (x1 - x0, y1 - y0, pcb.thickness_mm), (0.0, 0.0, 25.0)))  # placed above the chassis (placeholder height)
    for i, it in enumerate(items, start=1):  # number balloons
        it.item = i  # balloon number
    return items  # bodies


def explode(items: list[AssemblyItem], factor: float) -> list[AssemblyItem]:  # move bodies away from the centre (0 = assembled)
    if not items:  # nothing
        return []  # nothing
    cx = sum(i.pos[0] for i in items) / len(items)  # centre x
    cy = sum(i.pos[1] for i in items) / len(items)  # centre y
    cz = sum(i.pos[2] for i in items) / len(items)  # centre z
    out = []  # result
    for i in items:  # each body
        d = (i.pos[0] - cx, i.pos[1] - cy, i.pos[2] - cz)  # direction from the centre
        if all(abs(v) < 1e-6 for v in d):  # at the centre
            d = (0.0, 0.0, 1.0)  # push it up
            scale = max(i.size) * 0.5  # by half its size per unit factor
        else:  # elsewhere
            scale = 1.0  # along its own offset
        out.append(AssemblyItem(i.name, i.size, (i.pos[0] + d[0] * factor * scale, i.pos[1] + d[1] * factor * scale,  # moved x, y
                                                 i.pos[2] + d[2] * factor * scale), i.item))  # moved z
    return out  # moved copies


def _iso(p: tuple[float, float, float]) -> tuple[float, float]:  # isometric projection to 2D
    x, y, z = p  # point
    return ((x - y) * math.cos(math.radians(30)), (x + y) * math.sin(math.radians(30)) + z)  # standard isometric


def exploded_sheet(project: str, items: list[AssemblyItem], lines: list[BomLine] | None = None, factor: float = 1.0) -> Sheet:  # assembly drawing with balloons
    sheet = Sheet("Exploded assembly", "ASM-001", scale="NTS")  # new sheet, not to scale (isometric fit)
    moved = explode(items, factor)  # exploded copies
    boxes = []  # projected edges per body
    for it in moved:  # each body
        hx, hy, hz = (s / 2 for s in it.size)  # half sizes
        cx, cy, cz = it.pos  # centre
        corners = [(cx + sx * hx, cy + sy * hy, cz + sz * hz) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]  # 8 corners
        boxes.append((it, [_iso(c) for c in corners]))  # projected
    allpts = [p for _, pts in boxes for p in pts] or [(0, 0)]  # every projected point
    minx, maxx = min(p[0] for p in allpts), max(p[0] for p in allpts)  # extent x
    miny, maxy = min(p[1] for p in allpts), max(p[1] for p in allpts)  # extent y
    k = min(260 / max(maxx - minx, 1e-6), 200 / max(maxy - miny, 1e-6))  # fit into the drawing area
    def tr(p: tuple[float, float]) -> tuple[float, float]:  # model to sheet
        return (30 + (p[0] - minx) * k, 60 + (p[1] - miny) * k)  # scaled and moved
    edges = [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)]  # box edges by corner index
    for it, pts in boxes:  # each body
        sp = [tr(p) for p in pts]  # sheet points
        for a, b in edges:  # each edge
            sheet.line(sp[a][0], sp[a][1], sp[b][0], sp[b][1])  # draw it
        top = max(sp, key=lambda p: p[1])  # highest corner
        bx, by = top[0] + 8, top[1] + 8  # balloon place
        sheet.line(top[0], top[1], bx - 3, by - 3)  # leader line
        sheet.circle(bx, by, 4)  # balloon
        sheet.text(bx - 1.5, by - 1.5, str(it.item), 3.5)  # balloon number
    sheet.text(300, 270, "Parts list", 5)  # parts list heading
    for row, it in enumerate(items):  # parts list rows
        sheet.text(300, 262 - row * 6, f"{it.item:>3}  {it.name}  ({it.size[0]:.0f} x {it.size[1]:.0f} x {it.size[2]:.0f} mm)", 3)  # row
    sheet.text(30, 275, f"Explode factor {factor:.1f}. Bodies drawn as bounding boxes.", 3.5)  # note
    frame_and_title_block(sheet, project)  # border and title
    return sheet  # finished


# ---- writers -----------------------------------------------------------------------------
def sheet_svg(sheet: Sheet) -> str:  # SVG text (y flipped so the drawing origin is lower-left)
    h = sheet.height  # for flipping
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{sheet.width}mm" height="{h}mm" viewBox="0 0 {sheet.width} {h}">',  # root
           '<rect width="100%" height="100%" fill="white"/>', '<g stroke="black" stroke-width="0.35" fill="none">']  # background and style
    for e in sheet.entities:  # each entity
        if e[0] == "line":  # line
            out.append(f'<line x1="{e[1]:.2f}" y1="{h - e[2]:.2f}" x2="{e[3]:.2f}" y2="{h - e[4]:.2f}"/>')  # flipped y
        elif e[0] == "circle":  # circle
            out.append(f'<circle cx="{e[1]:.2f}" cy="{h - e[2]:.2f}" r="{e[3]:.2f}"/>')  # flipped y
        elif e[0] == "text":  # text
            t = str(e[3]).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # escape
            out.append(f'<text x="{e[1]:.2f}" y="{h - e[2]:.2f}" font-size="{e[4]}" font-family="sans-serif" stroke="none" fill="black">{t}</text>')  # text
    out += ["</g>", "</svg>", ""]  # close
    return "\n".join(out)  # text


def sheet_dxf(sheet: Sheet) -> str:  # DXF R12 ASCII (opens in LibreCAD, QCAD, FreeCAD and most CAD tools)
    out = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]  # header, millimetres
    for e in sheet.entities:  # each entity
        if e[0] == "line":  # line
            out += ["0", "LINE", "8", "0", "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "11", f"{e[3]:.4f}", "21", f"{e[4]:.4f}"]  # LINE
        elif e[0] == "circle":  # circle
            out += ["0", "CIRCLE", "8", "0", "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "40", f"{e[3]:.4f}"]  # CIRCLE
        elif e[0] == "text":  # text
            out += ["0", "TEXT", "8", "TEXT", "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "40", f"{e[4]}", "1", str(e[3]).replace("\n", " ")]  # TEXT
    out += ["0", "ENDSEC", "0", "EOF", ""]  # end
    return "\n".join(out)  # text


def sheet_pdf(sheets: list[Sheet], path: Path) -> Path:  # PDF through Qt's PDF writer (one page per sheet)
    from PySide6.QtCore import QMarginsF, QPointF, QRectF  # Qt types, imported only when used
    from PySide6.QtGui import QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen  # Qt drawing
    writer = QPdfWriter(str(path))  # PDF file
    writer.setResolution(300)  # dots per inch
    from PySide6.QtCore import QSizeF  # custom page size
    size_of = lambda sh: QPageSize(QSizeF(min(sh.width, sh.height), max(sh.width, sh.height)), QPageSize.Millimeter)  # portrait size, turned to landscape below; page exactly the size of the sheet (ISO A3, ANSI A to D)
    writer.setPageSize(size_of(sheets[0]) if sheets else QPageSize(QPageSize.A3))  # first page
    writer.setPageOrientation(QPageLayout.Landscape)  # landscape
    writer.setPageMargins(QMarginsF(0, 0, 0, 0))  # full sheet
    painter = QPainter(writer)  # start drawing
    for n, sheet in enumerate(sheets):  # each sheet
        if n:  # second sheet onwards
            writer.setPageSize(size_of(sheet))  # this sheet's size
            writer.newPage()  # new page
        k = writer.width() / sheet.width  # device units per mm
        h = sheet.height  # for flipping
        painter.setPen(QPen(QPen().color(), max(1.0, 0.35 * k)))  # 0.35 mm lines
        for e in sheet.entities:  # each entity
            if e[0] == "line":  # line
                painter.drawLine(QPointF(e[1] * k, (h - e[2]) * k), QPointF(e[3] * k, (h - e[4]) * k))  # flipped y
            elif e[0] == "circle":  # circle
                painter.drawEllipse(QPointF(e[1] * k, (h - e[2]) * k), e[3] * k, e[3] * k)  # flipped y
            elif e[0] == "text":  # text
                f = QFont("Sans Serif")  # font
                f.setPixelSize(max(1, int(e[4] * k)))  # height in device units
                painter.setFont(f)  # use it
                painter.drawText(QPointF(e[1] * k, (h - e[2]) * k), str(e[3]))  # baseline at the point
    painter.end()  # finish the file
    return Path(path)  # file


def exploded_step(path: Path, project: str, items: list[AssemblyItem], factor: float = 0.0) -> Path:  # assembly (optionally exploded) as STEP boxes
    from .step_writer import box, write_step  # STEP writer
    solids = [box(it.name, it.size, (it.pos[0] - it.size[0] / 2, it.pos[1] - it.size[1] / 2, it.pos[2] - it.size[2] / 2)) for it in explode(items, factor)]  # boxes at their places
    return write_step(path, f"{project} assembly", solids)  # write it


# ---- linked outputs (amber when out of date) ---------------------------------------------
def fingerprint(model: SystemModel, files: list[Path]) -> str:  # hash of everything an output depends on
    h = hashlib.sha256()  # hasher
    h.update(json.dumps([asdict(p) for p in model.parts.values()], sort_keys=True, default=str).encode())  # parts
    h.update(json.dumps({k: asdict(v) for k, v in model.robot_links.items()}, sort_keys=True, default=str).encode())  # bodies
    h.update(json.dumps({k: asdict(v) for k, v in model.robot_joints.items()}, sort_keys=True, default=str).encode())  # joints
    for f in files:  # engine files
        if f.exists():  # present
            h.update(f.read_bytes())  # contents
    return h.hexdigest()[:16]  # short id


class OutputLedger:  # remembers what each output was built from
    def __init__(self, path: Path) -> None:  # ledger file in the project
        self.path = Path(path)  # file
        self.entries: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}  # load

    def record(self, output: str, fp: str, files: list[str]) -> None:  # an output was just generated
        self.entries[output] = {"fingerprint": fp, "files": files}  # remember
        self.path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        self.path.write_text(json.dumps(self.entries, indent=1), encoding="utf-8")  # save

    def stale(self, output: str, fp: str) -> bool:  # out of date (or never made)
        e = self.entries.get(output)  # entry
        return e is None or e["fingerprint"] != fp  # changed since
