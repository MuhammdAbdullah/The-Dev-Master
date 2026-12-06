"""Bill of materials for a CAD assembly: every component, fasteners included, grouped by designation with quantities, as rows, CSV and a table drawn on a sheet. Fastener designations come from engines/fasteners.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass, field  # records

from . import fasteners as fst  # fastener designations
from .manufacturing import Sheet  # drawing sheet

LIMITS_BOM = "Quantities are counted from the assembly's components; grouping is by designation text; the parts of a sub-assembly are listed under it, indented, with quantities multiplied by its copies (a sub-assembly nested inside itself is not expanded). Fasteners show the ISO designation of the library part (no thread, grade or finish). Not a purchasing document."  # honest note


@dataclass  # plain record
class BomRow:  # one BOM line
    item: int  # item number
    designation: str  # grouping key and description
    quantity: int  # how many components
    kind: str  # "fastener" or "part"
    names: list[str] = field(default_factory=list)  # component names grouped here
    level: int = 0  # 0 = top level, 1 = inside a sub-assembly, ... (shown indented)


def designation_of(source: str) -> tuple[str, str]:  # (designation, kind) for an assembly component source
    if source.startswith("fastener:"):  # library fastener
        try:  # parse the key
            _tag, kind, size, length = source.split(":")  # parts
            return fst.designation(kind, size, float(length)), "fastener"  # standard name
        except ValueError:  # malformed key
            return source, "fastener"  # show it as is
    if source.startswith("assembly:"):  # a sub-assembly file
        stem = source[len("assembly:"):].replace("\\", "/").split("/")[-1]  # file name
        for ext in (".asm.json", ".json"):  # strip the extension
            if stem.lower().endswith(ext):
                stem = stem[: -len(ext)]
                break
        return stem + " (sub-assembly)", "assembly"  # named after the file
    if source == "part":  # the feature part
        return "Feature part (CAD)", "part"
    if source == "chassis":  # the RB-1 chassis
        return "Chassis (RB-1)", "part"
    stem = source.replace("\\", "/").split("/")[-1]  # file name
    for ext in (".step", ".stp"):  # strip the extension
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    return stem, "part"  # file part


def assembly_bom(components: list, load_sub=None, _level: int = 0, _stack: tuple = (), _mult: int = 1) -> list[BomRow]:  # group components (objects with .name and .source) by designation: parts first in order of appearance, then sub-assemblies, then fasteners sorted by designation. With load_sub (a function from the sub-assembly file name to its Assembly, or None) every sub-assembly is followed by its own parts, indented, with quantities multiplied by the number of copies of the sub-assembly
    groups: dict[str, BomRow] = {}  # designation -> row
    subs: dict[str, str] = {}  # designation -> sub-assembly file
    for c in components:  # each component
        text, kind = designation_of(c.source)  # what it is
        row = groups.setdefault(text, BomRow(0, text, 0, kind, level=_level))  # row for it
        row.quantity += 1  # one more
        row.names.append(c.name)  # remember which
        if kind == "assembly":  # remember the file
            subs[text] = c.source[len("assembly:"):].replace("\\", "/")  # relative path
    parts = [r for r in groups.values() if r.kind == "part"]  # in first-seen order
    assemblies = [r for r in groups.values() if r.kind == "assembly"]  # sub-assemblies
    fasteners = sorted((r for r in groups.values() if r.kind == "fastener"), key=lambda r: r.designation)  # sorted
    rows: list[BomRow] = []  # final order, flattened
    for r in parts:  # parts
        r.quantity *= _mult  # copies of the sub-assembly that holds them
        rows.append(r)  # keep
    for r in assemblies:  # each sub-assembly followed by what it holds
        rel = subs[r.designation]  # file
        r.quantity *= _mult  # nested copies
        rows.append(r)  # the assembly line
        if load_sub is None:  # not expanded
            continue  # done
        if rel in _stack:  # cycle: do not recurse
            r.designation += " [cycle, not expanded]"  # say so
            continue  # next
        inner = load_sub(rel)  # its content
        if inner is None:  # missing file
            r.designation += " [file missing, parts not listed]"  # say so
            continue  # next
        rows += assembly_bom(inner.components, load_sub, _level + 1, _stack + (rel,), r.quantity)  # its parts, quantities multiplied
    for r in fasteners:  # fasteners
        r.quantity *= _mult  # copies
        rows.append(r)  # keep
    if _level == 0:  # number once, after the whole tree is built
        for i, r in enumerate(rows, start=1):  # number the items
            r.item = i
    return rows  # rows


def bom_csv(rows: list[BomRow]) -> str:  # CSV text
    out = ["Item,Designation,Quantity,Type,Components"]  # header
    for r in rows:  # each line
        out.append(f'{r.item},"{"  " * r.level}{r.designation}",{r.quantity},{r.kind},"{" ".join(r.names)}"')  # one row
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
        put(i, [str(r.item), "  " * r.level + r.designation, str(r.quantity), r.kind])
    return height  # table height


def bom_sheet(project: str, name: str, rows: list[BomRow], fmt: str = "A3") -> Sheet:  # a sheet holding the BOM table
    from .drawing_views import frame, new_sheet  # sheet formats (imported here: drawing_views needs OCP)
    sheet = new_sheet(f"BOM {name}", f"BOM-{name.upper()}", fmt)  # sheet
    bottom = frame(sheet, project, fmt, LIMITS_BOM)  # border and title block
    draw_bom_table(sheet, 25.0, bottom + 4, rows, width=min(190.0, sheet.width - 60))  # table above the block area
    return sheet  # finished
