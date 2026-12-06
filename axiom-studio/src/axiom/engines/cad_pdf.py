"""Axiom's own small vector PDF writer for drawing sheets: lines with layer widths and dash patterns, circles and arcs as Bezier curves, filled arrowheads and Helvetica text (WinAnsi, so Ø, ± and ° work). No Qt needed, so drawings export from the engine and from tests the same way."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles
import zlib  # page compression
from pathlib import Path  # files

MM = 72.0 / 25.4  # PDF points per millimetre


def _esc(text: str) -> bytes:  # PDF string literal in WinAnsi (cp1252), with ( ) \ escaped
    raw = text.encode("cp1252", errors="replace")  # WinAnsi bytes (Ø, ±, ° are in it)
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")  # escape


def _arc_curves(x: float, y: float, r: float, a0: float, a1: float) -> list[str]:  # an arc as Bezier pieces of at most 90 degrees (PDF operators, in points)
    out = []  # operators
    sweep = a1 - a0  # total angle
    if sweep <= 0:  # wrap counter-clockwise
        sweep += 360.0  # positive sweep
    n = max(1, math.ceil(sweep / 90.0))  # pieces
    step = math.radians(sweep / n)  # angle per piece
    k = 4.0 / 3.0 * math.tan(step / 4.0)  # handle factor for this piece
    t = math.radians(a0)  # start angle
    px, py = x + r * math.cos(t), y + r * math.sin(t)  # start point
    out.append(f"{px * MM:.3f} {py * MM:.3f} m")  # move there
    for _ in range(n):  # each piece
        t1 = t + step  # piece end angle
        c1 = (px - k * r * math.sin(t), py + k * r * math.cos(t))  # first handle
        ex, ey = x + r * math.cos(t1), y + r * math.sin(t1)  # end point
        c2 = (ex + k * r * math.sin(t1), ey - k * r * math.cos(t1))  # second handle
        out.append(f"{c1[0] * MM:.3f} {c1[1] * MM:.3f} {c2[0] * MM:.3f} {c2[1] * MM:.3f} {ex * MM:.3f} {ey * MM:.3f} c")  # curve
        t, px, py = t1, ex, ey  # continue from here
    return out  # operators


def _page_stream(sheet, layers: dict) -> bytes:  # content stream for one sheet
    ops: list = ["1 J 1 j"]  # round caps and joins (text entries are bytes)
    last_style = None  # avoid repeating style operators
    for it in sheet.items:  # each primitive
        kind, layer = it[0], it[1]  # type and layer
        lw, dash, _ = layers.get(layer, layers["THIN"])  # style
        style = (lw, tuple(dash))  # current style key
        if kind != "text" and style != last_style:  # style change
            ops.append(f"{lw * MM:.3f} w [{' '.join(f'{d * MM:.2f}' for d in dash)}] 0 d")  # width and dash
            last_style = style  # remember
        if kind == "line":  # straight line
            ops.append(f"{it[2] * MM:.3f} {it[3] * MM:.3f} m {it[4] * MM:.3f} {it[5] * MM:.3f} l S")  # stroke
        elif kind == "circle":  # full circle
            ops += _arc_curves(it[2], it[3], it[4], 0.0, 360.0) + ["S"]  # four curves, stroked
        elif kind == "arc":  # arc
            ops += _arc_curves(it[2], it[3], it[4], it[5], it[6]) + ["S"]  # curves, stroked
        elif kind == "fill":  # filled polygon
            pts = it[2]  # corners
            ops.append(" ".join([f"{pts[0][0] * MM:.3f} {pts[0][1] * MM:.3f} m"] + [f"{x * MM:.3f} {y * MM:.3f} l" for x, y in pts[1:]]) + " h f")  # fill
        elif kind == "text":  # Helvetica text
            x, y, text, size, align, angle = it[2:8]  # parts
            width = 0.6 * size * len(text)  # same estimate the layout uses (Helvetica averages a little narrower)
            shift = {"left": 0.0, "centre": -width / 2, "right": -width}[align]  # alignment shift along the baseline
            ca, sa = math.cos(math.radians(angle)), math.sin(math.radians(angle))  # rotation
            tx, ty = x + shift * ca, y + shift * sa  # aligned start point
            ops.append(f"BT /F1 {size * MM:.3f} Tf {ca:.5f} {sa:.5f} {-sa:.5f} {ca:.5f} {tx * MM:.3f} {ty * MM:.3f} Tm (".encode("latin-1") + _esc(text) + b") Tj ET")  # type: ignore[arg-type]  # text as WinAnsi bytes
    out = bytearray()  # stream bytes
    for op in ops:  # assemble
        out += op if isinstance(op, bytes) else op.encode("latin-1")  # operators are ASCII, text is WinAnsi
        out += b"\n"  # one operator group per line
    return bytes(out)  # stream


def write_pdf(sheets: list, layers: dict, path: Path) -> Path:  # one page per sheet, page size from the sheet
    objs: list[bytes] = []  # PDF objects in order (object n is objs[n-1])
    def add(body: bytes) -> int:  # store an object, return its number
        objs.append(body)  # keep
        return len(objs)  # number
    catalog = add(b"")  # placeholder, filled after the pages
    pages = add(b"")  # placeholder
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")  # standard font, no embedding needed
    kids = []  # page objects
    for sheet in sheets:  # each sheet
        data = zlib.compress(_page_stream(sheet, layers))  # compressed content
        content = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream")  # content stream
        page = add(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.3f %.3f] /Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (pages, sheet.width * MM, sheet.height * MM, font, content))  # page
        kids.append(page)  # keep
    objs[pages - 1] = b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % k for k in kids) + b"] /Count %d >>" % len(kids)  # page tree
    objs[catalog - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % pages  # catalogue
    info = add(b"<< /Producer (Axiom Studio drawing export) /Title (Axiom drawing) >>")  # document info
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")  # header with a binary marker
    offsets = []  # byte offset of each object
    for n, body in enumerate(objs, start=1):  # write objects
        offsets.append(len(out))  # where it starts
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"  # object
    xref = len(out)  # cross-reference table position
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)  # table header and the free entry
    for off in offsets:  # each object
        out += b"%010d 00000 n \n" % off  # entry
    out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, catalog, info, xref)  # trailer
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    Path(path).write_bytes(bytes(out))  # write
    return Path(path)  # file
