"""GD&T feature control frames drawn as sheet annotations (symbol, tolerance value, datum letters). They are drawing annotations only: nothing checks the geometry against them, and the symbols are Axiom's own line drawings of the ASME Y14.5 / ISO 1101 characteristic shapes."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # arcs

from .manufacturing import Sheet  # drawing sheet

LIMITS_GDT = "GD&T frames are annotations only: they are not checked against the model and carry no inspection or compliance meaning."  # honest note

FORM = ("straightness", "flatness", "circularity", "cylindricity")  # no datums allowed
PROFILE = ("profile_line", "profile_surface")  # datums optional
ORIENTATION = ("angularity", "perpendicularity", "parallelism")  # datum required
LOCATION = ("position", "concentricity", "symmetry")  # datum required (position may be used without one for patterns, but Axiom asks for it)
RUNOUT = ("circular_runout", "total_runout")  # datum required
SYMBOLS = FORM + PROFILE + ORIENTATION + LOCATION + RUNOUT  # everything we can draw
DIAMETER_OK = ("straightness", "position", "concentricity", "perpendicularity", "parallelism", "angularity", "cylindricity")  # may carry a diameter zone
MODIFIERS = {"": "", "MMC": "(M)", "LMC": "(L)", "RFS": ""}  # material condition text
LABELS = {s: s.replace("_", " ") for s in SYMBOLS}  # readable names


def _arc(sheet: Sheet, cx: float, cy: float, r: float, a0: float, a1: float, n: int = 12) -> None:  # arc as short lines
    pts = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)), cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]  # points
    for p, q in zip(pts, pts[1:]):  # each piece
        sheet.line(*p, *q)  # draw


def draw_symbol(sheet: Sheet, name: str, x: float, y: float, h: float) -> None:  # one characteristic symbol inside the square (x, y) to (x + h, y + h)
    if name not in SYMBOLS:  # unknown
        raise ValueError(f"Unknown GD&T symbol '{name}'. Choose from: {', '.join(SYMBOLS)}")  # clear error
    cx, cy, u = x + h / 2, y + h / 2, h / 10  # centre and unit
    if name == "straightness":  # one straight line
        sheet.line(cx - 3.5 * u, cy, cx + 3.5 * u, cy)
    elif name == "flatness":  # parallelogram
        sheet.line(cx - 3.5 * u, cy - 2 * u, cx + 2 * u, cy - 2 * u); sheet.line(cx + 2 * u, cy - 2 * u, cx + 3.5 * u, cy + 2 * u)
        sheet.line(cx + 3.5 * u, cy + 2 * u, cx - 2 * u, cy + 2 * u); sheet.line(cx - 2 * u, cy + 2 * u, cx - 3.5 * u, cy - 2 * u)
    elif name == "circularity":  # circle
        sheet.circle(cx, cy, 3 * u)
    elif name == "cylindricity":  # circle with two slanted lines
        sheet.circle(cx, cy, 2.5 * u)
        for dx in (-3.5, 1.5):  # the two slashes
            sheet.line(cx + (dx - 1) * u, cy - 3 * u, cx + (dx + 2) * u, cy + 3 * u)
    elif name == "profile_line":  # upper half circle arc
        _arc(sheet, cx, cy - 1.5 * u, 3.5 * u, 0, 180)
    elif name == "profile_surface":  # arc closed with a line
        _arc(sheet, cx, cy - 1.5 * u, 3.5 * u, 0, 180); sheet.line(cx - 3.5 * u, cy - 1.5 * u, cx + 3.5 * u, cy - 1.5 * u)
    elif name == "angularity":  # angle: base line and slanted line
        sheet.line(cx - 3.5 * u, cy - 3 * u, cx + 3.5 * u, cy - 3 * u); sheet.line(cx - 3.5 * u, cy - 3 * u, cx + 2 * u, cy + 3 * u)
    elif name == "perpendicularity":  # inverted T
        sheet.line(cx - 3.5 * u, cy - 3 * u, cx + 3.5 * u, cy - 3 * u); sheet.line(cx, cy - 3 * u, cx, cy + 3.5 * u)
    elif name == "parallelism":  # two slanted parallel lines
        sheet.line(cx - 3 * u, cy - 3 * u, cx + 0.5 * u, cy + 3 * u); sheet.line(cx - 0.5 * u, cy - 3 * u, cx + 3 * u, cy + 3 * u)
    elif name == "position":  # circle with cross hairs
        sheet.circle(cx, cy, 2.8 * u); sheet.line(cx - 4 * u, cy, cx + 4 * u, cy); sheet.line(cx, cy - 4 * u, cx, cy + 4 * u)
    elif name == "concentricity":  # two circles
        sheet.circle(cx, cy, 1.6 * u); sheet.circle(cx, cy, 3.4 * u)
    elif name == "symmetry":  # three horizontal lines, middle one longer
        sheet.line(cx - 3 * u, cy + 2.5 * u, cx + 3 * u, cy + 2.5 * u); sheet.line(cx - 4 * u, cy, cx + 4 * u, cy); sheet.line(cx - 3 * u, cy - 2.5 * u, cx + 3 * u, cy - 2.5 * u)
    elif name in RUNOUT:  # slanted arrow, doubled for total runout
        for k in range(2 if name == "total_runout" else 1):  # one or two arrows
            ox = k * 3.0 * u  # shift of the second arrow
            sheet.line(cx - 3 * u + ox, cy - 3 * u, cx + 1 * u + ox, cy + 3 * u)  # shaft
            sheet.line(cx + 1 * u + ox, cy + 3 * u, cx - 0.2 * u + ox, cy + 2.0 * u); sheet.line(cx + 1 * u + ox, cy + 3 * u, cx + 1.3 * u + ox, cy + 1.7 * u)  # head


def frame_width(tolerance: str, datums: list[str], h: float = 7.0) -> float:  # width of the whole frame in sheet mm
    cells = [h, max(h, 2.2 * len(tolerance) + 3)] + [h] * len(datums)  # symbol, tolerance, datum cells
    return sum(cells)  # total


def feature_control_frame(sheet: Sheet, x: float, y: float, symbol: str, tolerance: float, datums: list[str] | None = None, diameter: bool = False, modifier: str = "", h: float = 7.0) -> float:  # draw one frame with its lower-left corner at (x, y); returns its width
    datums = [d.strip().upper() for d in (datums or []) if d.strip()]  # clean letters
    if symbol not in SYMBOLS:  # unknown
        raise ValueError(f"Unknown GD&T symbol '{symbol}'. Choose from: {', '.join(SYMBOLS)}")  # clear error
    if tolerance <= 0:  # nonsense
        raise ValueError("A GD&T tolerance value must be greater than zero")  # clear error
    if modifier not in MODIFIERS:  # unknown
        raise ValueError("Material condition must be '', MMC, LMC or RFS")  # clear error
    if diameter and symbol not in DIAMETER_OK:  # no diameter zone for this characteristic
        raise ValueError(f"A diameter zone does not apply to {LABELS[symbol]}")  # clear error
    if symbol in FORM and datums:  # form tolerances have no datum
        raise ValueError(f"{LABELS[symbol].capitalize()} is a form tolerance and takes no datum")  # clear error
    if symbol in ORIENTATION + LOCATION + RUNOUT and not datums:  # needs one
        raise ValueError(f"{LABELS[symbol].capitalize()} needs at least one datum letter")  # clear error
    if len(datums) > 3 or any(len(d) != 1 or not d.isalpha() for d in datums):  # bad letters
        raise ValueError("Datums are up to three single letters, for example A, B, C")  # clear error
    text = ("Ø" if diameter else "") + f"{tolerance:g}" + MODIFIERS[modifier]  # tolerance field text
    widths = [h, max(h, 2.2 * len(text) + 3)] + [h] * len(datums)  # cell widths
    sheet.rect(x, y, sum(widths), h)  # outer box
    cx = x  # running position
    for w in widths[:-1]:  # dividers between cells
        cx += w  # next divider
        sheet.line(cx, y, cx, y + h)  # divider
    draw_symbol(sheet, symbol, x, y, h)  # characteristic
    sheet.text(x + widths[0] + 1.5, y + h / 2 - 1.2, text, 3.0)  # tolerance value
    cx = x + widths[0] + widths[1]  # first datum cell
    for d in datums:  # each datum letter
        sheet.text(cx + h / 2 - 1.0, y + h / 2 - 1.2, d, 3.0)  # letter
        cx += h  # next cell
    return sum(widths)  # width


def datum_feature(sheet: Sheet, x: float, y: float, letter: str, h: float = 7.0) -> None:  # datum feature symbol: boxed letter on a leader to a filled-in triangle base at (x, y)
    letter = letter.strip().upper()  # clean
    if len(letter) != 1 or not letter.isalpha():  # bad
        raise ValueError("A datum is a single letter")  # clear error
    t = 3.0  # triangle size
    sheet.line(x - t, y, x + t, y); sheet.line(x - t, y, x, y + t * 1.5); sheet.line(x + t, y, x, y + t * 1.5)  # triangle on the feature
    sheet.line(x, y + t * 1.5, x, y + t * 1.5 + 3)  # leader
    sheet.rect(x - h / 2, y + t * 1.5 + 3, h, h)  # box
    sheet.text(x - 1.0, y + t * 1.5 + 3 + h / 2 - 1.2, letter, 3.0)  # letter


def leader(sheet: Sheet, frame_x: float, frame_y: float, to_x: float, to_y: float, h: float = 7.0) -> None:  # leader line from the frame's left side to a feature, with a small arrow head
    sx, sy = frame_x, frame_y + h / 2  # start at the frame's left edge, mid height
    sheet.line(sx, sy, to_x, to_y)  # leader
    ang = math.atan2(to_y - sy, to_x - sx)  # direction
    for da in (0.3, -0.3):  # two barbs
        sheet.line(to_x, to_y, to_x - 3 * math.cos(ang + da), to_y - 3 * math.sin(ang + da))  # barb


def place_frames(sheet: Sheet, frames: list[dict], x: float, y: float, gap: float = 3.0) -> None:  # stack frames upward from (x, y); each dict has the arguments of feature_control_frame and optional 'to' = (x, y) for a leader
    h = 7.0  # frame height
    for i, f in enumerate(frames):  # each frame
        args = {k: v for k, v in f.items() if k not in ("to",)}  # frame arguments
        fy = y + i * (h + gap)  # stack
        feature_control_frame(sheet, x, fy, **args)  # draw
        if f.get("to"):  # leader to a feature
            leader(sheet, x, fy, *f["to"])  # draw it
    if frames:  # say what these are
        sheet.text(x, y + len(frames) * (h + gap), "GD&T (annotation only)", 2.5)  # tag
