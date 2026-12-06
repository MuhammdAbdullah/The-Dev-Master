"""Drawing standards data and sheet furniture: ISO 286-1 fits (IT grades and fundamental deviations for the common letters up to 500 mm), dimension tolerance text, ISO A0 to A4 and ANSI sheet sizes in portrait or landscape, zone letters and numbers, the fuller title block and the revision table. Pure Python, no OpenCASCADE."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # fit codes

from .manufacturing import Sheet  # drawing sheet

LIMITS_STD = ("ISO 286-1 values are taken from the standard's tables for sizes over 0 up to 500 mm, grades IT5 to IT11 and the letters D E F G H JS (holes) and d e f g h js k m n p (shafts). "  # part 1
              "Other letters and sizes are refused, not guessed. Frame and zone layout follow ISO 5457 / ASME Y14.1 in simplified form; the title block is Axiom's own layout, not a certified template.")  # part 2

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


# ---- ISO 286-1 ---------------------------------------------------------------------------
BOUNDS = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)  # size ranges: over the previous bound, up to and including this one (mm)
IT = {  # tolerance grade -> widths in micrometres per range
    5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27), 6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63), 8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
    9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155), 10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400)}  # ISO 286-1 table 1
SHAFT_FD = {  # shaft letter -> fundamental deviation in micrometres per range (es for d to h, ei for k to p)
    "d": (-20, -30, -40, -50, -65, -80, -100, -120, -145, -170, -190, -210, -230), "e": (-14, -20, -25, -32, -40, -50, -60, -72, -85, -100, -110, -125, -135),
    "f": (-6, -10, -13, -16, -20, -25, -30, -36, -43, -50, -56, -62, -68), "g": (-2, -4, -5, -6, -7, -9, -10, -12, -14, -15, -17, -18, -20),
    "h": (0,) * 13, "k": (0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5), "m": (2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23),
    "n": (4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40), "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68)}  # ISO 286-1 table 2
HOLE_LETTERS = ("D", "E", "F", "G", "H", "JS")  # supported hole letters
SHAFT_LETTERS = ("d", "e", "f", "g", "h", "js", "k", "m", "n", "p")  # supported shaft letters


def _range_index(size: float) -> int:  # which size range holds this nominal size
    if not 0 < size <= 500:  # outside the table
        raise ValueError(f"ISO 286 fits are tabulated for sizes over 0 up to 500 mm; {size:g} mm is outside")  # clear error
    return next(i for i, b in enumerate(BOUNDS) if size <= b)  # first bound that holds it


def parse_fit_code(code: str) -> tuple[str, int]:  # "H7" -> ("H", 7), "js6" -> ("js", 6)
    m = re.fullmatch(r"([A-Za-z]{1,2})(\d{1,2})", code.strip())  # letters then grade
    if not m:  # bad
        raise ValueError(f"'{code}' is not a fit code such as H7 or g6")  # clear error
    return m.group(1), int(m.group(2))  # letter and grade


def deviations(size: float, code: str) -> tuple[float, float]:  # (upper, lower) deviation in mm for a hole (capital letter) or shaft (lower case)
    letter, grade = parse_fit_code(code)  # parse
    if grade not in IT:  # not tabulated
        raise ValueError(f"Grade IT{grade} is not in the table (IT5 to IT11 are)")  # clear error
    i = _range_index(size)  # range
    width = IT[grade][i]  # tolerance width, um
    if letter.isupper():  # hole
        if letter not in HOLE_LETTERS:  # unsupported
            raise ValueError(f"Hole letter {letter} is not supported (use {', '.join(HOLE_LETTERS)})")  # clear error
        if letter == "H":
            lo, up = 0.0, float(width)  # EI = 0
        elif letter == "JS":
            lo, up = -width / 2, width / 2  # symmetric
        else:  # D to G: EI is the mirrored shaft value
            lo = -float(SHAFT_FD[letter.lower()][i]); up = lo + width
    else:  # shaft
        if letter not in SHAFT_LETTERS:  # unsupported
            raise ValueError(f"Shaft letter {letter} is not supported (use {', '.join(SHAFT_LETTERS)})")  # clear error
        if letter == "js":
            lo, up = -width / 2, width / 2  # symmetric
        elif letter in "defgh":  # es is the fundamental deviation
            up = float(SHAFT_FD[letter][i]); lo = up - width
        else:  # k to p: ei is the fundamental deviation (k is zero outside IT4 to IT7, and only IT5 to IT7 are tabulated here)
            lo = float(SHAFT_FD[letter][i]) if not (letter == "k" and grade > 7) else 0.0; up = lo + width
    return up / 1000.0, lo / 1000.0  # mm


def fit_limits(size: float, fit: str) -> dict:  # "H7/g6" -> hole and shaft deviations, limits and the clearance range
    hole_code, shaft_code = [t.strip() for t in fit.split("/")]  # the two codes
    hu, hl = deviations(size, hole_code)  # hole
    su, sl = deviations(size, shaft_code)  # shaft
    clr_min, clr_max = hl - su, hu - sl  # smallest and largest clearance (negative is interference)
    kind = "clearance" if clr_min >= 0 else ("interference" if clr_max <= 0 else "transition")  # fit family
    return {"hole": (hu, hl), "shaft": (su, sl), "min_clearance": clr_min, "max_clearance": clr_max, "kind": kind,
            "hole_limits": (size + hl, size + hu), "shaft_limits": (size + sl, size + su)}  # numbers in mm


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
def projection_symbol(sheet: Sheet, cx: float, cy: float, projection: str, s: float = 4.0) -> None:  # the two-view symbol of a truncated cone (first or third angle)
    sheet.layer = "SYMBOLS"
    r1, r2, ln = s * 0.45, s * 0.9, s * 1.8  # small radius, large radius, length of the cone
    x0 = cx - ln - s * 0.6  # left end of the symbol
    # side view: trapezoid
    sheet.line(x0, cy + r1, x0 + ln, cy + r2); sheet.line(x0, cy - r1, x0 + ln, cy - r2)
    sheet.line(x0, cy - r1, x0, cy + r1); sheet.line(x0 + ln, cy - r2, x0 + ln, cy + r2)
    # end view: two circles; in first angle it sits on the right, in third angle on the left
    ex = cx + s * 1.6 if projection == "first" else x0 - s * 2.4
    if projection == "first":  # the side view stays left, end view right
        pass
    sheet.circle(ex, cy, r2); sheet.circle(ex, cy, r1)
    sheet.layer = "FRAME"


def title_block(sheet: Sheet, x1: float, y0: float, width: float, info: dict, fmt: str, projection: str) -> float:  # draw the title block with its lower-right corner at (x1, y0); returns its top
    old = sheet.layer
    sheet.layer = "FRAME"
    x0 = x1 - width  # left edge
    rows = 7  # rows of 8 mm
    rh = 8.0
    top = y0 + rows * rh  # top
    sheet.rect(x0, y0, width, rows * rh)  # outline
    for k in range(1, rows):  # row lines
        sheet.line(x0, y0 + k * rh, x1, y0 + k * rh)
    def label(x: float, y: float, text: str) -> None:  # small field label
        sheet.layer = "TEXT"; sheet.text(x + 1, y + rh - 3.0, text, 2.0); sheet.layer = "FRAME"
    def value(x: float, y: float, text: str, size: float = 3.0) -> None:  # field value
        sheet.layer = "TEXT"; sheet.text(x + 1.5, y + 1.8, str(text), size); sheet.layer = "FRAME"
    def split(y: float, fractions: list[float]) -> list[float]:  # vertical dividers in a row, returns the cell edges
        xs = [x0]
        for f in fractions:
            xs.append(xs[-1] + f * width)
        xs[-1] = x1
        for x in xs[1:-1]:
            sheet.line(x, y, x, y + rh)
        return xs
    r = lambda k: y0 + k * rh  # row bottom
    # row 0: drawn / checked / approved with dates
    xs = split(r(0), [0.19, 0.14, 0.19, 0.14, 0.19, 0.15])
    for i, (lab, key) in enumerate((("DRAWN", "drawn"), ("DATE", "drawn_date"), ("CHECKED", "checked"), ("DATE", "checked_date"), ("APPROVED", "approved"), ("DATE", "approved_date"))):
        label(xs[i], r(0), lab); value(xs[i], r(0), info.get(key, ""))
    # row 1: material, finish, weight
    xs = split(r(1), [0.4, 0.35, 0.25])
    for i, (lab, key) in enumerate((("MATERIAL", "material"), ("FINISH", "finish"), ("MASS (kg)", "weight"))):
        label(xs[i], r(1), lab); value(xs[i], r(1), info.get(key, ""))
    # row 2: general tolerances and projection symbol
    xs = split(r(2), [0.75, 0.25])
    label(xs[0], r(2), "UNLESS OTHERWISE SPECIFIED: DIMENSIONS IN mm, TOLERANCES")
    value(xs[0], r(2), info.get("tolerances", "ISO 2768-m"))
    label(xs[1], r(2), f"PROJECTION ({projection} angle)")
    projection_symbol(sheet, xs[1] + (xs[2] - xs[1]) * 0.55, r(2) + rh * 0.38, projection, 3.0)
    # row 3: scale, size, sheet, revision
    xs = split(r(3), [0.28, 0.24, 0.26, 0.22])
    for i, (lab, key) in enumerate((("SCALE", "scale"), ("SIZE", "size"), ("SHEET", "sheet"), ("REV", "rev"))):
        label(xs[i], r(3), lab); value(xs[i], r(3), info.get(key, ""))
    # rows 4 to 6: drawing number, title, owner
    label(x0, r(4), "DRAWING NO"); value(x0, r(4), info.get("number", ""), 3.5)
    label(x0, r(5), "TITLE"); value(x0, r(5), info.get("title", ""), 3.5)
    label(x0, r(6), "COMPANY / PROJECT"); value(x0, r(6), info.get("company", ""), 3.5)
    sheet.layer = old
    return top  # upper edge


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
