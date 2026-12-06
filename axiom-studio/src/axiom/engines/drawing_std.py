"""Drawing standards data and sheet furniture: ISO 286-1 fits (IT grades and fundamental deviations for the common letters up to 500 mm), dimension tolerance text, ISO A0 to A4 and ANSI sheet sizes in portrait or landscape, zone letters and numbers, the fuller title block and the revision table. Pure Python, no OpenCASCADE."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # fit codes

from .manufacturing import Sheet  # drawing sheet
from .drawing_iso286 import (BOUNDS, HOLE_LETTERS, IT, SHAFT_FD, SHAFT_LETTERS, LIMITS_ISO286, deviations, fit_limits, parse_fit_code, tolerance_width)  # noqa: F401

LIMITS_STD = (LIMITS_ISO286 + " Frame and zone layout follow ISO 5457 / ASME Y14.1 in simplified form; the title block is Axiom's own layout following the ISO 7200 / ASME Y14.1 field lists, not a certified template.")  # honest note

# ---- sheet sizes (mm, landscape width x height) ----------------------------------------
SIZES = {"A0": (1189.0, 841.0), "A1": (841.0, 594.0), "A2": (594.0, 420.0), "A3": (420.0, 297.0), "A4": (297.0, 210.0),
         "ANSI A": (279.4, 215.9), "ANSI B": (431.8, 279.4), "ANSI C": (558.8, 431.8), "ANSI D": (863.6, 558.8)}  # ISO 216 and ASME Y14.1


def sheet_size(fmt: str, orientation: str = "landscape") -> tuple[float, float]:  # (width, height) in mm
    if fmt not in SIZES:  # unknown
        raise ValueError(f"Sheet format must be one of {', '.join(SIZES)}")  # clear error
    if orientation not in ("landscape", "portrait"):  # bad
        raise ValueError("Orientation must be landscape or portrait")  # clear error
    w, h = SIZES[fmt]  # landscape size
    return (w, h) if orientation == "landscape" else (h, w)  # turned for portrait


def margin_of(fmt: str) -> float:  # border distance from the sheet edge
    if fmt.startswith("ANSI"):  # 0.5 in
        return 12.7
    return 20.0 if fmt in ("A0", "A1") else 10.0  # ISO 5457


# ---- ISO 286-1 (tables and rules live in drawing_iso286) ---------------------------------------


def _fmt(v: float, nd: int) -> str:  # signed number with fixed decimals
    return f"{v:+.{nd}f}" if abs(v) > 1e-12 else "0"  # zero without sign


def tolerance_text(nominal: float, tol: dict | None, prefix: str = "", decimals: int = 2) -> tuple[str, str, str]:  # (main text, upper text, lower text) for a dimension; upper/lower are empty when the tolerance is not stacked
    plain = f"{prefix}{nominal:.{decimals}f}".rstrip("0").rstrip(".")  # plain value is not padded
    base = f"{prefix}{nominal:.{decimals}f}"  # padded value for tolerances
    if not tol:  # none
        return plain, "", ""  # plain
    mode = tol.get("mode", "")  # kind of tolerance
    if mode == "plusminus":  # +a / -b
        up, lo = float(tol["plus"]), float(tol["minus"])  # deviations
        if abs(up + lo) < 1e-12 and up > 0:  # symmetric
            return f"{base} ±{up:g}", "", ""
        return base, _fmt(up, decimals + 1), _fmt(lo, decimals + 1)  # stacked
    if mode == "limits":  # upper and lower limit sizes
        up, lo = nominal + float(tol["plus"]), nominal + float(tol["minus"])  # limit sizes
        return f"{prefix}{up:.{decimals + 1}f} / {lo:.{decimals + 1}f}", "", ""  # both limits
    if mode == "fit":  # ISO fit code, optionally with the deviations from the table
        fit = tol["fit"]  # such as H7/g6 or H7
        codes = [t.strip() for t in fit.split("/")]  # one or two codes
        text = f"{plain} {fit}"  # symbol form
        if tol.get("show_deviations", False):  # add the table deviations
            u, l = deviations(nominal, codes[0])  # first code
            text += f" ({_fmt(u, 3)}/{_fmt(l, 3)})"
        return text, "", ""
    raise ValueError(f"Unknown tolerance mode '{mode}' (plusminus, limits or fit)")  # clear error


def tolerance_values(nominal: float, tol: dict) -> tuple[float, float]:  # (upper limit, lower limit) sizes of a toleranced dimension (for the first fit code, a hole or shaft)
    mode = tol.get("mode", "")  # mode
    if mode in ("plusminus", "limits"):
        return nominal + float(tol["plus"]), nominal + float(tol["minus"])
    if mode == "fit":
        u, l = deviations(nominal, tol["fit"].split("/")[0])
        return nominal + u, nominal + l
    raise ValueError(f"Unknown tolerance mode '{mode}'")  # clear error


# ---- zones ---------------------------------------------------------------------------------
def zone_counts(width: float, height: float) -> tuple[int, int]:  # number of zones across and down (about 50 mm each, always even)
    return max(2, 2 * round(width / 100.0)), max(2, 2 * round(height / 100.0))  # even counts, ISO 5457 style


def zone_letters(n: int) -> list[str]:  # A, B, C, ... (I and O are skipped)
    letters = [c for c in "ABCDEFGHJKLMNPQRSTUVWXYZ"]  # letters
    return letters[:n]  # first n


def draw_zones(sheet: Sheet, m: float) -> dict:  # zone ring outside the border at margin m: ticks and labels (numbers across, right to left; letters down from the top)
    nx, ny = zone_counts(sheet.width - 2 * m, sheet.height - 2 * m)  # counts
    ring = min(6.0, m - 1.0)  # ring width
    old = sheet.layer
    sheet.layer = "FRAME"
    sheet.rect(m - ring, m - ring, sheet.width - 2 * (m - ring), sheet.height - 2 * (m - ring))  # outer line of the ring
    zw, zh = (sheet.width - 2 * m) / nx, (sheet.height - 2 * m) / ny  # zone sizes
    for i in range(1, nx):  # ticks across top and bottom
        x = m + i * zw
        sheet.line(x, m - ring, x, m); sheet.line(x, sheet.height - m, x, sheet.height - m + ring)
    for j in range(1, ny):  # ticks down both sides
        y = m + j * zh
        sheet.line(m - ring, y, m, y); sheet.line(sheet.width - m, y, sheet.width - m + ring, y)
    sheet.layer = "TEXT"
    letters = zone_letters(ny)  # letters
    for i in range(nx):  # numbers: 1 at the right
        label = str(nx - i)
        cx = m + (i + 0.5) * zw
        for y in (m - ring + 1.8, sheet.height - m + 1.8):
            sheet.text(cx - 0.9 * len(label), y, label, 2.5)
    for j in range(ny):  # letters: A at the top
        label = letters[j]
        cy = sheet.height - m - (j + 0.5) * zh
        for x in (m - ring + 2.0, sheet.width - m + 2.0):
            sheet.text(x, cy - 1.0, label, 2.5)
    sheet.layer = old
    return {"nx": nx, "ny": ny, "zone_w": zw, "zone_h": zh, "margin": m}  # layout


def zone_of(x: float, y: float, sheet: Sheet, m: float) -> str:  # zone label such as "C4" for a sheet point
    nx, ny = zone_counts(sheet.width - 2 * m, sheet.height - 2 * m)  # counts
    zw, zh = (sheet.width - 2 * m) / nx, (sheet.height - 2 * m) / ny  # sizes
    col = min(nx - 1, max(0, int((x - m) // zw)))  # column from the left
    row = min(ny - 1, max(0, int((sheet.height - m - y) // zh)))  # row from the top
    return f"{zone_letters(ny)[row]}{nx - col}"  # label


# ---- title block and revision table -------------------------------------------------------
def projection_symbol(sheet: Sheet, cx: float, cy: float, projection: str, s: float = 4.0) -> None:  # the two-view symbol of a truncated cone, centred at (cx, cy): first angle puts the end view (two circles) to the right of the side view, third angle to the left (ISO 5456-2). Total width 4.3 s
    old = sheet.layer
    sheet.layer = "SYMBOLS"
    r1, r2, ln, gap = s * 0.45, s * 0.9, s * 1.8, s * 0.7  # small radius, large radius, length of the cone, gap between the two views
    left = cx - 2.15 * s  # left end of the whole symbol
    cone_x = left if projection == "first" else left + 2 * r2 + gap  # left end of the side view
    ex = cone_x + ln + gap + r2 if projection == "first" else left + r2  # centre of the end view
    sheet.line(cone_x, cy + r1, cone_x + ln, cy + r2); sheet.line(cone_x, cy - r1, cone_x + ln, cy - r2)  # trapezoid side view
    sheet.line(cone_x, cy - r1, cone_x, cy + r1); sheet.line(cone_x + ln, cy - r2, cone_x + ln, cy + r2)
    sheet.circle(ex, cy, r2); sheet.circle(ex, cy, r1)  # end view
    sheet.layer = old


TITLE_FIELDS = ("company", "title", "number", "rev", "sheet", "scale", "size", "material", "finish", "mass", "tolerances", "drawn", "drawn_date", "checked", "checked_date", "approved", "approved_date",
                "doc_type", "status", "tech_ref", "date", "language", "cage", "next_assy", "mfg_appr", "qa", "tol_x", "tol_xx", "tol_ang")  # keys of the info dict that the title blocks print


def _fit(text, width: float, size: float) -> str:  # text cut to the cell width (glyph width taken as 0.62 x height)
    t = str(text)
    n = max(1, int((width - 2.5) / (0.62 * size)))
    return t if len(t) <= n else t[: max(1, n - 1)] + "~"


def _grid(sheet: Sheet, x0: float, y_top: float, width: float, rows: list, info: dict) -> float:  # draw rows (top to bottom) of cells (fraction, label, key or None); returns the bottom y. Cell values come from info
    old = sheet.layer
    y = y_top
    for rh, cells in rows:
        yb = y - rh
        sheet.layer = "FRAME"
        sheet.line(x0, yb, x0 + width, yb)
        total = sum(c[0] for c in cells)
        x = x0
        for k, (frac, label, key, *opt) in enumerate(cells):
            cw = width * frac / total
            if k:
                sheet.layer = "FRAME"; sheet.line(x, yb, x, y)
            size = opt[0] if opt else 3.0
            sheet.layer = "TEXT"
            sheet.text(x + 1, y - 2.8, _fit(label, cw, 1.8), 1.8)
            if key is not None:
                sheet.text(x + 1.5, yb + 1.6, _fit(info.get(key, ""), cw, size), size)
            x += cw
        y = yb
    sheet.layer = "FRAME"
    sheet.rect(x0, y, width, y_top - y)
    sheet.layer = old
    return y


def _mass_text(info: dict) -> str:
    return str(info.get("mass", info.get("weight", "")))


def title_block_iso7200(sheet: Sheet, x1: float, y0: float, width: float, info: dict, projection: str) -> float:  # ISO 7200 field set: legal owner, title, document type and status, technical reference, identification number, revision, date of issue, language, sheet n/m, creator, checker, approver with dates, material, mass, surface, general tolerances, scale and the projection symbol; lower-right corner at (x1, y0)
    info = dict(info, mass=_mass_text(info))
    rows = [(8.0, [(0.5, "LEGAL OWNER", "company"), (0.25, "DOCUMENT TYPE", "doc_type"), (0.25, "DOCUMENT STATUS", "status")]),
            (9.0, [(0.6, "TITLE", "title", 3.5), (0.4, "TECHNICAL REFERENCE", "tech_ref")]),
            (8.0, [(0.4, "IDENTIFICATION NO. (DRAWING NO.)", "number", 3.5), (0.12, "REV", "rev"), (0.2, "DATE OF ISSUE", "date"), (0.14, "LANGUAGE", "language"), (0.14, "SHEET", "sheet")]),
            (8.0, [(0.2, "DRAWN", "drawn"), (0.1, "DATE", "drawn_date"), (0.2, "CHECKED", "checked"), (0.1, "DATE", "checked_date"), (0.2, "APPROVED", "approved"), (0.2, "DATE", "approved_date")]),
            (8.0, [(0.4, "MATERIAL", "material"), (0.25, "FINISH / SURFACE", "finish"), (0.2, "MASS (kg)", "mass"), (0.15, "SIZE", "size")]),
            (8.0, [(0.5, "GENERAL TOLERANCES (DIMENSIONS IN mm)", "tolerances"), (0.2, "SCALE", "scale"), (0.3, f"PROJECTION ({projection} angle)", None)])]
    x0 = x1 - width
    top = y0 + sum(r[0] for r in rows)
    bottom = _grid(sheet, x0, top, width, rows, info)
    # projection symbol in the last cell
    xs = x1 - width * 0.3
    projection_symbol(sheet, xs + width * 0.3 * 0.78, y0 + 3.0, projection, 3.0)
    sheet.layer = "FRAME"
    return top


def title_block_ansi(sheet: Sheet, x1: float, y0: float, width: float, info: dict, projection: str) -> float:  # ASME Y14.1 style block: tolerance and approval strips, material and finish, company, title, size, CAGE code, drawing number, revision, scale, weight, sheet n of m and the projection symbol
    info = dict(info, mass=_mass_text(info))
    rows = [(8.0, [(0.34, "UNLESS OTHERWISE SPECIFIED: DIMENSIONS IN mm", "tolerances"), (0.22, "X.X TOL (+/-)", "tol_x"), (0.22, "X.XX TOL (+/-)", "tol_xx"), (0.22, "ANGLES (+/-)", "tol_ang")]),
            (8.0, [(0.16, "DRAWN", "drawn"), (0.1, "DATE", "drawn_date"), (0.16, "CHECKED", "checked"), (0.1, "DATE", "checked_date"), (0.16, "ENGR APPR", "approved"), (0.1, "DATE", "approved_date"), (0.12, "MFG APPR", "mfg_appr"), (0.1, "Q.A.", "qa")]),
            (8.0, [(0.4, "MATERIAL", "material"), (0.3, "FINISH", "finish"), (0.3, "NEXT ASSY / USED ON", "next_assy")]),
            (8.0, [(1.0, "COMPANY", "company", 3.5)]),
            (9.0, [(1.0, "TITLE", "title", 3.5)]),
            (8.0, [(0.12, "SIZE", "size"), (0.2, "CAGE CODE", "cage"), (0.5, "DWG NO.", "number", 3.5), (0.18, "REV", "rev")]),
            (8.0, [(0.18, "SCALE", "scale"), (0.22, "WEIGHT (kg)", "mass"), (0.32, f"PROJECTION ({projection} angle)", None), (0.28, "SHEET", "sheet")])]
    x0 = x1 - width
    top = y0 + sum(r[0] for r in rows)
    _grid(sheet, x0, top, width, rows, info)
    cell_x = x0 + width * (0.18 + 0.22)  # left edge of the projection cell
    projection_symbol(sheet, cell_x + width * 0.32 * 0.78, y0 + 3.0, projection, 3.0)
    sheet.layer = "FRAME"
    return top


def title_block(sheet: Sheet, x1: float, y0: float, width: float, info: dict, fmt: str, projection: str) -> float:  # title block with its lower-right corner at (x1, y0): ASME Y14.1 style on ANSI sheets, ISO 7200 style on ISO sheets; returns its top
    old = sheet.layer
    sheet.layer = "FRAME"
    top = (title_block_ansi if fmt.startswith("ANSI") else title_block_iso7200)(sheet, x1, y0, width, info, projection)
    sheet.layer = old
    return top


def revision_table(sheet: Sheet, x1: float, y1: float, revisions: list[dict], width: float = 120.0, row_h: float = 5.0) -> float:  # table with its upper-right corner at (x1, y1) growing downward; header on top; returns its height
    old = sheet.layer
    sheet.layer = "FRAME"
    cols = [12.0, width - 12.0 - 24.0 - 22.0, 24.0, 22.0]  # rev, description, date, approved
    n = len(revisions) + 1  # header and rows
    x0, y0 = x1 - width, y1 - n * row_h  # lower-left
    sheet.rect(x0, y0, width, n * row_h)
    for k in range(1, n):
        sheet.line(x0, y0 + k * row_h, x1, y0 + k * row_h)
    cx = x0
    for w in cols[:-1]:
        cx += w
        sheet.line(cx, y0, cx, y1)
    sheet.layer = "TEXT"
    def put(i: int, cells: list) -> None:  # row i from the top
        cx = x0
        for w, t in zip(cols, cells):
            sheet.text(cx + 1.2, y1 - (i + 1) * row_h + 1.5, str(t)[: max(1, int(w / 1.5))], 2.5)
            cx += w
    put(0, ["REV", "DESCRIPTION", "DATE", "APPROVED"])
    for i, r in enumerate(revisions, start=1):
        put(i, [r.get("rev", ""), r.get("description", ""), r.get("date", ""), r.get("approved", "")])
    sheet.layer = old
    return n * row_h


def draw_frame(sheet: Sheet, fmt: str, info: dict, projection: str, limits: str, revisions: list[dict] | None = None, zones: bool = True) -> tuple[float, float, float, float]:  # border, zones, title block, limits note and revision table; returns the free rectangle (x0, y0, x1, y1) for views
    m = margin_of(fmt)  # border distance
    sheet.layer = "FRAME"
    sheet.rect(m, m, sheet.width - 2 * m, sheet.height - 2 * m)  # border
    if zones:
        draw_zones(sheet, m)
    bw = min(180.0, max(120.0, (sheet.width - 2 * m) * 0.45))  # title block width
    top = title_block(sheet, sheet.width - m, m, bw, info, fmt, projection)
    chars = max(20, int((sheet.width - 2 * m - bw - 8) / 1.4))  # limits text that fits left of the block
    rows, cur = [], ""
    for w in ("Limits: " + limits).split():
        if len(cur) + len(w) > chars:
            rows.append(cur); cur = ""
        cur = (cur + " " + w).strip()
    rows.append(cur)
    sheet.layer = "TEXT"
    for i, row in enumerate(rows):
        sheet.text(m + 3, m + 3 + 3.2 * (len(rows) - 1 - i), row, 2.0)
    top_y = sheet.height - m - 2  # upper free edge
    if revisions:
        h = revision_table(sheet, sheet.width - m - 2, top_y, revisions)
        top_y -= h + 3
    sheet.layer = "OUTLINE"
    bottom = max(top + 3, m + 3 + 3.2 * len(rows) + 3)  # lowest y free for views
    return (m + 3, bottom, sheet.width - m - 3, top_y)  # views area
