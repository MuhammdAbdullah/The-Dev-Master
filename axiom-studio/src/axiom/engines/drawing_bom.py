"""Bill of materials for a CAD assembly: every component, fasteners included, grouped by designation with quantities, as rows, CSV and a table drawn on a sheet. Fastener designations come from engines/fasteners.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass, field  # records

from . import fasteners as fst  # fastener designations
from .manufacturing import Sheet  # drawing sheet

LIMITS_BOM = "Quantities are counted from the assembly's components; grouping is by designation text. Fasteners show the ISO designation of the library part (no thread, grade or finish). Not a purchasing document."  # honest note


@dataclass  # plain record
class BomRow:  # one BOM line
    item: int  # item number
    designation: str  # grouping key and description
    quantity: int  # how many components
    kind: str  # "fastener" or "part"
    names: list[str] = field(default_factory=list)  # component names grouped here


def designation_of(source: str) -> tuple[str, str]:  # (designation, kind) for an assembly component source
    if source.startswith("fastener:"):  # library fastener
        try:  # parse the key
            _tag, kind, size, length = source.split(":")  # parts
            return fst.designation(kind, size, float(length)), "fastener"  # standard name
        except ValueError:  # malformed key
            return source, "fastener"  # show it as is
    if source == "part":  # the feature part
        return "Feature part (CAD)", "part"
    if source == "chassis":  # the RB-1 chassis
        return "Chassis (RB-1)", "part"
    stem = source.replace("\\", "/").split("/")[-1]  # file name
    for ext in (".step", ".stp"):  # strip the extension
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    return stem, "part"  # file part


def assembly_bom(components: list) -> list[BomRow]:  # group components (objects with .name and .source) by designation: parts first in order of appearance, then fasteners sorted by designation
    groups: dict[str, BomRow] = {}  # designation -> row
    for c in components:  # each component
        text, kind = designation_of(c.source)  # what it is
        row = groups.setdefault(text, BomRow(0, text, 0, kind))  # row for it
        row.quantity += 1  # one more
        row.names.append(c.name)  # remember which
    parts = [r for r in groups.values() if r.kind == "part"]  # in first-seen order
    fasteners = sorted((r for r in groups.values() if r.kind == "fastener"), key=lambda r: r.designation)  # sorted
    rows = parts + fasteners  # final order
    for i, r in enumerate(rows, start=1):  # number the items
        r.item = i
    return rows  # rows


def bom_csv(rows: list[BomRow]) -> str:  # CSV text
    out = ["Item,Designation,Quantity,Type,Components"]  # header
    for r in rows:  # each line
        out.append(f'{r.item},"{r.designation}",{r.quantity},{r.kind},"{" ".join(r.names)}"')  # one row
    return "\n".join(out) + "\n"  # text


def draw_bom_table(sheet: Sheet, x: float, y: float, rows: list[BomRow], width: float = 150.0, row_h: float = 6.0) -> float:  # table with its lower-left corner at (x, y), growing upward (ISO style, header on top); returns its height
    cols = [12.0, width - 12.0 - 16.0 - 22.0, 16.0, 22.0]  # item, designation, quantity, type
    n = len(rows) + 1  # header plus rows
    height = n * row_h  # total
    sheet.rect(x, y, width, height)  # outline
    for i in range(1, n):  # row lines
        sheet.line(x, y + i * row_h, x + width, y + i * row_h)
    cx = x  # column lines
    for w in cols[:-1]:
        cx += w
        sheet.line(cx, y, cx, y + height)
    def put(r_index: int, cells: list[str]) -> None:  # one row of text, r_index counted from the top
        cx = x
        for w, text in zip(cols, cells):
            sheet.text(cx + 1.5, y + height - (r_index + 1) * row_h + 1.8, text, 3.0)
            cx += w
    put(0, ["Item", "Designation", "Qty", "Type"])  # header
    for i, r in enumerate(rows, start=1):  # data rows
        put(i, [str(r.item), r.designation, str(r.quantity), r.kind])
    return height  # table height


def bom_sheet(project: str, name: str, rows: list[BomRow], fmt: str = "A3") -> Sheet:  # a sheet holding the BOM table
    from .drawing_views import frame, new_sheet  # sheet formats (imported here: drawing_views needs OCP)
    sheet = new_sheet(f"BOM {name}", f"BOM-{name.upper()}", fmt)  # sheet
    bottom = frame(sheet, project, fmt, LIMITS_BOM)  # border and title block
    draw_bom_table(sheet, 25.0, bottom + 4, rows, width=min(190.0, sheet.width - 60))  # table above the block area
    return sheet  # finished
