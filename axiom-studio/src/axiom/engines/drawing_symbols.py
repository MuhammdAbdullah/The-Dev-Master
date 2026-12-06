"""Annotation drawing primitives on a Sheet: dimension lines (linear, diameter, radius, angular, ordinate, chain and baseline), tolerance stacking, weld symbols (ISO 2553 / AWS A2.4 style reference line), surface finish symbols (ISO 1302), centre marks and chain lines, break lines, notes and hole callouts. Every symbol is Axiom's own line drawing; sizes are sheet millimetres."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from .manufacturing import Sheet  # drawing sheet

LIMITS_SYMBOLS = "Weld and surface finish symbols are drawn from the entered values; nothing checks them against the model or a weld procedure. Hole callouts count circular holes with axes along x, y or z only."  # honest note
TEXT_H = 3.0  # standard text height on dimensions, mm


def text_width(text: str, size: float = TEXT_H) -> float:  # approximate width of a text in mm (sans serif)
    return 0.62 * size * len(text)  # average glyph width


def arrow(sheet: Sheet, x: float, y: float, dx: float, dy: float, size: float = 3.0) -> None:  # closed arrow head with its tip at (x, y) pointing along (dx, dy)
    n = math.hypot(dx, dy) or 1.0  # normalise
    dx, dy = dx / n, dy / n
    bx, by = x - dx * size, y - dy * size  # base centre
    w = size / 6.0  # half width (about 1:3)
    a, b = (bx - dy * w, by + dx * w), (bx + dy * w, by - dx * w)  # base corners
    sheet.line(x, y, *a); sheet.line(x, y, *b); sheet.line(*a, *b)  # triangle
    sheet.line(x, y, x - dx * size * 0.9, y - dy * size * 0.9)  # centre stroke so it prints as a solid head


# ---- dimension lines ----------------------------------------------------------------------
def _clamp_to_box(pt: tuple, box: tuple) -> tuple:  # nearest point of a box to a point
    return (min(max(pt[0], box[0]), box[2]), min(max(pt[1], box[1]), box[3]))


def _place_box(sheet: Sheet, box: tuple, ctx: dict | None) -> tuple[float, float]:  # offset that keeps a label box clear of the texts already on the sheet (none when the sheet has no placer); draws the leader when the label had to leave its dimension line
    placer = getattr(sheet, "placer", None)
    if placer is None:
        return 0.0, 0.0
    placer.sync(sheet)
    ctx = ctx or {}
    dx, dy = placer.find(box, ctx.get("slide"), ctx.get("push"), first=ctx.get("first"))
    att = ctx.get("attach")
    if att is not None and (dx or dy):
        moved = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
        tgt = _clamp_to_box(att, moved)
        if math.hypot(tgt[0] - att[0], tgt[1] - att[1]) > 0.8:  # a leader only when the text left the line by a visible distance
            old = sheet.layer
            sheet.layer = "DIM"
            sheet.line(*att, *tgt)
            sheet.layer = old
    return dx, dy


def _put_value(sheet: Sheet, cx: float, y: float, main: str, up: str = "", lo: str = "", size: float = TEXT_H, boxed: bool = False, ctx: dict | None = None) -> None:  # value text centred at cx with its baseline at y, tolerance stacked at the right; ctx (slide, push, first, attach) lets the label move clear of other texts
    sheet.layer = "TEXT"
    w = text_width(main, size)
    stack = max(text_width(up, size * 0.7), text_width(lo, size * 0.7)) if (up or lo) else 0.0  # width of the stacked tolerance
    x = cx - (w + stack) / 2  # left of the whole group
    pad = size * 0.6 if boxed else 0.0
    box = (x - pad, y - (0.5 * size if lo else 0.15 * size), x + w + (stack + 0.5 if stack else 0.0) + pad, y + (1.2 * size if up else 1.0 * size))
    dx, dy = _place_box(sheet, box, ctx)
    x, y = x + dx, y + dy
    sheet.text(x, y, main, size)
    if up or lo:
        sheet.text(x + w + 0.5, y + size * 0.5, up, size * 0.7)  # upper deviation
        sheet.text(x + w + 0.5, y - size * 0.35, lo, size * 0.7)  # lower deviation
    if boxed:  # reference dimension in brackets
        sheet.text(x - size * 0.6, y, "(", size); sheet.text(x + w + stack + 0.3, y, ")", size)
    sheet.layer = "DIM"


def place_text(sheet: Sheet, x: float, y: float, text: str, size: float = TEXT_H, ctx: dict | None = None) -> tuple[float, float]:  # a plain text that avoids the others; returns where it was drawn
    lines = text.split("\n")
    w = max(text_width(t, size) for t in lines)
    box = (x, y - size * 1.5 * (len(lines) - 1) - 0.15 * size, x + w, y + size)
    dx, dy = _place_box(sheet, box, ctx)
    old = sheet.layer
    sheet.layer = "TEXT"
    for k, t in enumerate(lines):
        sheet.text(x + dx, y + dy - k * size * 1.5, t, size)
    sheet.layer = old
    return x + dx, y + dy


def dim_linear(sheet: Sheet, p1: tuple, p2: tuple, offset: float, orient: str, text: tuple | str, size: float = TEXT_H) -> dict:  # linear dimension between two sheet points; orient 'h' (measures x), 'v' (measures y) or 'a' (aligned with the points); offset is the distance of the dimension line from the points (positive: up or right, or to the left of the direction p1 -> p2 for 'a'). Returns the geometry used
    main, up, lo = (text, "", "") if isinstance(text, str) else text  # text parts
    sheet.layer = "DIM"
    gap, over = 1.0, 2.0  # extension line gap from the feature and overshoot past the dimension line
    if orient == "h":  # horizontal
        y = (max(p1[1], p2[1]) + offset) if offset >= 0 else (min(p1[1], p2[1]) + offset)  # dimension line height
        s = 1 if offset >= 0 else -1
        if getattr(sheet, "placer", None) is not None:  # keep parallel dimension lines apart
            y = sheet.placer.stack("h", min(p1[0], p2[0]), max(p1[0], p2[0]), y, s)
        for p in (p1, p2):  # extension lines
            sheet.line(p[0], p[1] + s * gap if abs(y - p[1]) > gap else p[1], p[0], y + s * over)
        a, b = sorted((p1[0], p2[0]))
        u, n = (1.0, 0.0), (0.0, 1.0)  # along the line, normal
        start, end = (a, y), (b, y)
        tp = (lambda t: (t, y))
    elif orient == "v":  # vertical
        x = (max(p1[0], p2[0]) + offset) if offset >= 0 else (min(p1[0], p2[0]) + offset)
        s = 1 if offset >= 0 else -1
        if getattr(sheet, "placer", None) is not None:
            x = sheet.placer.stack("v", min(p1[1], p2[1]), max(p1[1], p2[1]), x, s)
        for p in (p1, p2):
            sheet.line(p[0] + s * gap if abs(x - p[0]) > gap else p[0], p[1], x + s * over, p[1])
        a, b = sorted((p1[1], p2[1]))
        start, end = (x, a), (x, b)
        u = (0.0, 1.0)
    else:  # aligned
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        n_ = math.hypot(dx, dy) or 1.0
        u = (dx / n_, dy / n_)
        nrm = (-u[1], u[0])  # left normal
        q1 = (p1[0] + nrm[0] * offset, p1[1] + nrm[1] * offset)
        q2 = (p2[0] + nrm[0] * offset, p2[1] + nrm[1] * offset)
        sg = 1 if offset >= 0 else -1
        for p, q in ((p1, q1), (p2, q2)):
            sheet.line(p[0] + nrm[0] * sg * gap, p[1] + nrm[1] * sg * gap, q[0] + nrm[0] * sg * over, q[1] + nrm[1] * sg * over)
        start, end = q1, q2
    length = math.hypot(end[0] - start[0], end[1] - start[1])  # drawn length of the dimension line
    need = 2 * 3.0 + text_width(main, size)  # arrows inside plus the text
    ux, uy = ((end[0] - start[0]) / length, (end[1] - start[1]) / length) if length > 1e-9 else (1.0, 0.0)
    if length >= need:  # everything fits between the extension lines
        sheet.line(*start, *end)
        arrow(sheet, *start, -ux, -uy); arrow(sheet, *end, ux, uy)  # tips on the extension lines
        mid = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        outside = False
    else:  # arrows outside pointing inward, text beside
        sheet.line(start[0] - ux * 6, start[1] - uy * 6, end[0] + ux * 6, end[1] + uy * 6)
        arrow(sheet, *start, ux, uy); arrow(sheet, *end, -ux, -uy)
        mid = (end[0] + ux * (6 + text_width(main, size) / 2 + 1), end[1] + uy * (6 + text_width(main, size) / 2 + 1))
        outside = True
    tw = text_width(main, size) + (text_width(up or lo, size * 0.7) + 0.5 if (up or lo) else 0.0)
    if orient == "v":  # text beside the vertical line (kept horizontal, readable from the bottom)
        tx = mid[0] - 1.2 - text_width(main, size) / 2 if offset >= 0 else mid[0] - 1.2 - text_width(main, size) / 2
        ctx = {"slide": (0.0, 1.0), "push": (1.0 if offset >= 0 else -1.0, 0.0), "first": (2.4 if offset >= 0 else tw + 2.4), "attach": mid}
        _put_value(sheet, tx, mid[1] - size / 2, main, up, lo, size, ctx=ctx)
    else:
        sgn = 1.0 if (orient != "h" or offset >= 0) else -1.0
        ctx = {"slide": (1.0, 0.0), "push": (0.0, sgn), "first": (2.4 if sgn > 0 else size + 2.4), "attach": mid}
        _put_value(sheet, mid[0], mid[1] + 1.0, main, up, lo, size, ctx=ctx)
    return {"start": start, "end": end, "length": length, "arrows_outside": outside, "text_at": mid}  # geometry


def dim_diameter(sheet: Sheet, centre: tuple, r: float, angle_deg: float, text: tuple | str, size: float = TEXT_H, prefix: str = "") -> dict:  # diameter dimension of a circle seen as a circle: leader line through the centre at angle_deg, arrows touching the circle, text outside at the far end. r is the sheet radius
    main, up, lo = (text, "", "") if isinstance(text, str) else text
    sheet.layer = "DIM"
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), math.sin(a)
    p_far = (centre[0] + ux * r, centre[1] + uy * r)  # touch points on the circle
    p_near = (centre[0] - ux * r, centre[1] - uy * r)
    ext = 6.0 + text_width(main, size)  # leader runs on beyond the circle to carry the text
    sheet.line(p_near[0], p_near[1], p_far[0] + ux * ext, p_far[1] + uy * ext)
    arrow(sheet, *p_near, -ux, -uy)  # tip on the circle, pointing out of it
    arrow(sheet, *p_far, ux, uy)
    tx = p_far[0] + ux * (3.0 + text_width(main, size) / 2)
    ty = p_far[1] + uy * (3.0 + text_width(main, size) / 2)
    _put_value(sheet, tx, ty + 0.8, main, up, lo, size, ctx={"slide": (ux, uy), "push": (-uy, ux), "attach": p_far})
    return {"tips": (p_near, p_far), "text_at": (tx, ty)}


def dim_radius(sheet: Sheet, centre: tuple, r: float, angle_deg: float, text: tuple | str, size: float = TEXT_H) -> dict:  # radius dimension: leader from the centre mark to the arc with one arrow at the arc
    main, up, lo = (text, "", "") if isinstance(text, str) else text
    sheet.layer = "DIM"
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), math.sin(a)
    tip = (centre[0] + ux * r, centre[1] + uy * r)
    ext = 5.0 + text_width(main, size)
    sheet.line(centre[0], centre[1], tip[0] + ux * ext, tip[1] + uy * ext)
    arrow(sheet, *tip, ux, uy)
    tx, ty = tip[0] + ux * (2.5 + text_width(main, size) / 2), tip[1] + uy * (2.5 + text_width(main, size) / 2)
    _put_value(sheet, tx, ty + 0.8, main, up, lo, size, ctx={"slide": (ux, uy), "push": (-uy, ux), "attach": tip})
    return {"tip": tip, "text_at": (tx, ty)}


def dim_angular(sheet: Sheet, vertex: tuple, a: tuple, b: tuple, radius: float, text: str, size: float = TEXT_H) -> dict:  # angle at `vertex` between the rays toward a and b (sheet points); arc of the given radius with arrows at both ends; returns the angle in degrees
    sheet.layer = "DIM"
    a0 = math.degrees(math.atan2(a[1] - vertex[1], a[0] - vertex[0]))
    a1 = math.degrees(math.atan2(b[1] - vertex[1], b[0] - vertex[0]))
    sweep = (a1 - a0) % 360  # counter-clockwise from ray a to ray b
    if sweep > 180:  # take the smaller angle
        a0, a1, sweep = a1, a0, 360 - sweep
    sheet.arc(vertex[0], vertex[1], radius, a0, a0 + sweep)
    for ang, d in ((a0, 1), (a0 + sweep, -1)):  # arrows tangent to the arc, pointing outward along it
        tip = (vertex[0] + radius * math.cos(math.radians(ang)), vertex[1] + radius * math.sin(math.radians(ang)))
        tdir = (-math.sin(math.radians(ang)) * -d, math.cos(math.radians(ang)) * -d)  # tangent pointing away from the arc's middle
        arrow(sheet, *tip, tdir[0], tdir[1])
    for ang, end in ((a0, a), (a0 + sweep, b)):  # extension lines out to the arc when the ray points are short of it
        d_end = math.hypot(end[0] - vertex[0], end[1] - vertex[1])
        if d_end < radius + 2:
            sheet.line(*end, vertex[0] + (radius + 2) * math.cos(math.radians(ang)), vertex[1] + (radius + 2) * math.sin(math.radians(ang)))
    mid = math.radians(a0 + sweep / 2)
    _put_value(sheet, vertex[0] + (radius + 2 + text_width(text, size) / 2) * math.cos(mid), vertex[1] + (radius + 2) * math.sin(mid) - size / 2, text, "", "", size,
               ctx={"slide": (-math.sin(mid), math.cos(mid)), "push": (math.cos(mid), math.sin(mid)), "attach": (vertex[0] + radius * math.cos(mid), vertex[1] + radius * math.sin(mid))})
    return {"angle": sweep}


def dim_ordinate(sheet: Sheet, origin: tuple, items: list[tuple], horizontal: bool, line_at: float, size: float = TEXT_H) -> None:  # ordinate dimensions from a zero point; items are (sheet point, value text). horizontal measures x: leaders run vertically to y = line_at; otherwise to x = line_at
    sheet.layer = "DIM"
    for p, t in [(origin, "0")] + list(items):
        if horizontal:
            sheet.line(p[0], p[1] + 1.0, p[0], line_at)  # leader from the feature
            _put_value(sheet, p[0] + 0.3 + text_width(t, size) / 2, line_at + 0.8, t, "", "", size, ctx={"slide": (1.0, 0.0), "push": (0.0, 1.0), "attach": (p[0], line_at)})
        else:
            sheet.line(p[0] + 1.0, p[1], line_at, p[1])
            _put_value(sheet, line_at + 1.0 + text_width(t, size) / 2, p[1] + 0.8, t, "", "", size, ctx={"slide": (0.0, 1.0), "push": (1.0, 0.0), "attach": (line_at, p[1])})


# ---- centre marks and lines -----------------------------------------------------------------
def chain_line(p: tuple, q: tuple, long: float = 10.0, gap: float = 1.5, dot: float = 1.0) -> list[tuple]:  # long-dash / dot pattern between two points, as segments
    length = math.hypot(q[0] - p[0], q[1] - p[1])
    if length < 1e-9:
        return []
    ux, uy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
    out, pos, pat, i = [], 0.0, (long, gap, dot, gap), 0
    while pos < length - 1e-9:
        step = min(pat[i % 4], length - pos)
        if i % 2 == 0:  # dash or dot
            out.append((p[0] + ux * pos, p[1] + uy * pos, p[0] + ux * (pos + step), p[1] + uy * (pos + step)))
        pos += step
        i += 1
    return out


def centre_line(sheet: Sheet, p: tuple, q: tuple) -> None:  # centre line (chain line) between two points
    old = sheet.layer
    sheet.layer = "CENTRE"
    for seg in chain_line(p, q):
        sheet.line(*seg)
    sheet.layer = old


def centre_mark(sheet: Sheet, cx: float, cy: float, r: float, extend: float = 3.0, style: str = "lines") -> None:  # centre mark of a circle: 'cross' is a small cross, 'lines' extends chain centre lines past the circle by `extend`
    old = sheet.layer
    sheet.layer = "CENTRE"
    if style == "cross":
        k = min(r * 0.5, 2.0)
        sheet.line(cx - k, cy, cx + k, cy); sheet.line(cx, cy - k, cx, cy + k)
    else:
        e = r + extend
        for seg in chain_line((cx - e, cy), (cx + e, cy), long=max(2.0, min(6.0, e)), gap=1.0, dot=0.8):
            sheet.line(*seg)
        for seg in chain_line((cx, cy - e), (cx, cy + e), long=max(2.0, min(6.0, e)), gap=1.0, dot=0.8):
            sheet.line(*seg)
    sheet.layer = old


# ---- break lines ------------------------------------------------------------------------------
def break_line(sheet: Sheet, p: tuple, q: tuple, amplitude: float = 1.5) -> None:  # thin zigzag break line between p and q (a short zigzag in the middle)
    sheet.layer = "DIM"
    length = math.hypot(q[0] - p[0], q[1] - p[1])
    if length < 1e-9:
        return
    ux, uy = (q[0] - p[0]) / length, (q[1] - p[1]) / length
    nx, ny = -uy, ux
    zig = min(length * 0.3, 6.0)  # length of the zigzag
    a, b = length / 2 - zig / 2, length / 2 + zig / 2
    pts = [(p[0], p[1]), (p[0] + ux * a, p[1] + uy * a)]
    for k, f in enumerate((0.25, 0.5, 0.75)):  # three bends
        t = a + (b - a) * f
        s = amplitude * (1 if k % 2 == 0 else -1) * (1.6 if k == 1 else 1.0)
        pts.append((p[0] + ux * t + nx * s, p[1] + uy * t + ny * s))
    pts += [(p[0] + ux * b, p[1] + uy * b), (q[0], q[1])]
    for s0, s1 in zip(pts, pts[1:]):
        sheet.line(*s0, *s1)
    sheet.layer = "OUTLINE"


# ---- notes ------------------------------------------------------------------------------------
def note(sheet: Sheet, x: float, y: float, text: str, size: float = 3.5, leader_to: tuple | None = None) -> None:  # note with its first line's baseline at (x, y), more lines below; optional leader to a point
    if getattr(sheet, "placer", None) is not None:  # keep clear of other texts
        x, y = place_text(sheet, x, y, text, size, {"slide": (1.0, 0.0), "push": (0.0, 1.0), "first": 2.4})
    else:
        sheet.layer = "TEXT"
        for i, line in enumerate(text.split("\n")):
            sheet.text(x, y - i * size * 1.5, line, size)
    if leader_to is not None:
        sheet.layer = "DIM"
        sx, sy = x - 1.0, y + size * 0.4
        sheet.line(sx, sy, *leader_to)
        arrow(sheet, *leader_to, leader_to[0] - sx, leader_to[1] - sy)
    sheet.layer = "OUTLINE"


# ---- surface finish (ISO 1302) ---------------------------------------------------------------
FINISH_KINDS = ("any", "removal", "no_removal")  # basic, material removal required, removal prohibited


def surface_finish(sheet: Sheet, x: float, y: float, ra: str = "", kind: str = "any", h: float = 3.5, lay: str = "", leader_to: tuple | None = None) -> dict:  # surface texture symbol with its tip at (x, y): V with a horizontal bar; Ra text on the bar; kind 'removal' closes the V into a triangle, 'no_removal' puts a circle in it
    if kind not in FINISH_KINDS:
        raise ValueError(f"Surface finish kind must be one of {', '.join(FINISH_KINDS)}")
    sheet.layer = "SYMBOLS"
    c = math.cos(math.radians(60))  # legs at 60 degrees
    s = math.sin(math.radians(60))
    short, long_ = 1.4 * h, 2.8 * h  # leg lengths
    left = (x - short * c, y + short * s)
    top = (x + long_ * c, y + long_ * s)
    sheet.line(x, y, *left)
    sheet.line(x, y, *top)
    bar_len = max(2.5 * h, text_width(ra + "Ra ", h) + 1.0) if ra else 2.0 * h
    sheet.line(top[0], top[1], top[0] + bar_len, top[1])  # bar
    if kind == "removal":  # closed triangle
        mid_y = y + short * s
        sheet.line(*left, x + (mid_y - y) / s * c, mid_y)
    elif kind == "no_removal":
        sheet.circle(x + 0.0, y + (short * s) * 0.75 + 0.3, h * 0.45)
    if ra:
        sheet.layer = "TEXT"
        sheet.text(top[0] + 1.0, top[1] + 0.8, f"Ra {ra}", h * 0.8)
    if lay:  # lay direction letter (=, perpendicular, X, M, C, R) beside the symbol
        sheet.layer = "TEXT"
        sheet.text(top[0] + 1.0, y - 0.5, lay, h * 0.8)
    if leader_to is not None:
        sheet.layer = "DIM"
        sheet.line(x, y, *leader_to)
    sheet.layer = "OUTLINE"
    return {"tip": (x, y), "bar_end": (top[0] + bar_len, top[1])}


# ---- weld symbols ------------------------------------------------------------------------------
WELD_TYPES = ("fillet", "square", "v", "bevel", "u", "j", "plug", "spot", "seam", "backing")  # drawable basic weld symbols


def _weld_shape(sheet: Sheet, kind: str, x: float, y: float, h: float, up: bool) -> None:  # one basic symbol centred at x on the reference line y, on the side given by `up`
    d = 1 if up else -1  # direction away from the line
    if kind == "fillet":  # right triangle, vertical leg on the left
        sheet.line(x - h / 2, y, x - h / 2, y + d * h); sheet.line(x - h / 2, y + d * h, x + h / 2, y); sheet.line(x + h / 2, y, x - h / 2, y)
    elif kind == "square":  # two parallel bars
        sheet.line(x - h * 0.2, y, x - h * 0.2, y + d * h); sheet.line(x + h * 0.2, y, x + h * 0.2, y + d * h)
    elif kind == "v":  # V
        sheet.line(x - h / 2, y + d * h, x, y); sheet.line(x, y, x + h / 2, y + d * h)
    elif kind == "bevel":  # half V with a vertical leg
        sheet.line(x - h / 3, y, x - h / 3, y + d * h); sheet.line(x - h / 3, y, x + h / 2, y + d * h)
    elif kind == "u":  # U (half circles approximated by an arc)
        sheet.arc(x, y + d * h, h / 2, 180, 360) if not up else sheet.arc(x, y + h * 0.5, h / 2, 180, 360)
        sheet.line(x - h / 2, y + d * h, x - h / 2, y + d * h * 0.5); sheet.line(x + h / 2, y + d * h, x + h / 2, y + d * h * 0.5)
    elif kind == "j":  # J
        sheet.line(x - h / 3, y, x - h / 3, y + d * h); sheet.arc(x + h / 6, y + d * h, h / 2, 180, 270) if up else sheet.arc(x + h / 6, y + d * h, h / 2, 90, 180)
    elif kind == "plug":  # rectangle (plug or slot)
        sheet.rect(x - h / 2, y if up else y - h, h, h)
    elif kind == "spot":  # circle
        sheet.circle(x, y + d * h * 0.5, h * 0.5)
    elif kind == "seam":  # circle with two bars
        sheet.circle(x, y + d * h * 0.5, h * 0.5); sheet.line(x - h * 0.8, y + d * h * 0.35, x + h * 0.8, y + d * h * 0.35); sheet.line(x - h * 0.8, y + d * h * 0.65, x + h * 0.8, y + d * h * 0.65)
    elif kind == "backing":  # half circle
        sheet.arc(x, y, h / 2, 0, 180) if up else sheet.arc(x, y, h / 2, 180, 360)


def weld_symbol(sheet: Sheet, x: float, y: float, to: tuple, spec: dict, h: float = 4.0) -> dict:  # weld symbol: reference line starting at (x, y) running right, arrow from its left end to the joint `to`. spec: type, side ('arrow' below the line, 'other' above, 'both'), size, length, pitch, all_around, field, tail
    kind = spec.get("type", "fillet")
    if kind not in WELD_TYPES:
        raise ValueError(f"Weld type must be one of {', '.join(WELD_TYPES)}")
    side = spec.get("side", "arrow")
    if side not in ("arrow", "other", "both"):
        raise ValueError("Weld side must be arrow, other or both")
    sheet.layer = "SYMBOLS"
    ref_len = 34.0 + (text_width(str(spec.get("tail", "")), 2.5) + 6 if spec.get("tail") else 0.0)  # reference line length
    sheet.line(x, y, x + ref_len, y)  # reference line
    sheet.line(x, y, *to)  # arrow line
    arrow(sheet, *to, to[0] - x, to[1] - y, 3.0)
    sx = x + 12.0  # symbol position along the line
    sides = {"arrow": [False], "other": [True], "both": [False, True]}[side]  # arrow side is below
    for up in sides:
        _weld_shape(sheet, kind, sx, y, h, up)
        sheet.layer = "TEXT"
        if spec.get("size") is not None:  # size to the left of the symbol
            sheet.text(sx - h * 1.6 - text_width(f"{spec['size']:g}", 2.5), y + (1.0 if up else -3.5), f"{spec['size']:g}", 2.5)
        if spec.get("length") is not None:  # length (and pitch) to the right
            t = f"{spec['length']:g}" + (f"-{spec['pitch']:g}" if spec.get("pitch") is not None else "")
            sheet.text(sx + h * 1.0, y + (1.0 if up else -3.5), t, 2.5)
        sheet.layer = "SYMBOLS"
    if spec.get("all_around"):  # circle on the elbow
        sheet.circle(x, y, 1.6)
    if spec.get("field"):  # field weld flag at the elbow
        sheet.line(x, y, x, y + 5.0); sheet.line(x, y + 5.0, x + 3.5, y + 4.0); sheet.line(x + 3.5, y + 4.0, x, y + 3.0)
    if spec.get("tail"):  # tail fork and text
        tx = x + ref_len
        sheet.line(tx, y, tx + 3.0, y + 2.5); sheet.line(tx, y, tx + 3.0, y - 2.5)
        sheet.layer = "TEXT"; sheet.text(tx - text_width(str(spec["tail"]), 2.5) - 2.0, y + 1.0, str(spec["tail"]), 2.5)
    sheet.layer = "OUTLINE"
    return {"symbol_x": sx, "ref_end": (x + ref_len, y)}


# ---- hole callouts -----------------------------------------------------------------------------
def hole_callout_text(count: int, diameter: float, through: bool = True, depth: float | None = None) -> str:  # "4x Ø3.4 THRU" or "2x Ø5 DEEP 8"
    prefix = f"{count}x " if count > 1 else ""
    tail = " THRU" if through or depth is None else f" DEEP {depth:g}"
    return f"{prefix}Ø{diameter:g}{tail}"


def hole_callout_lines(g: dict) -> list[str]:  # callout lines of a hole group (dict as made by drawing_refs.hole_groups): "4x Ø3.4 THRU" or "M3x0.5 THRU", then "CBORE Ø8 x 3 DEEP" or "CSK Ø8 x 90"
    count = g.get("count", 1)
    prefix = f"{count}x " if count > 1 else ""
    tail = " THRU" if g.get("through") or g.get("depth") is None else f" DEEP {g['depth']:g}"
    first = f"{prefix}{g['thread']}{tail}" if g.get("thread") else f"{prefix}Ø{g['diameter']:g}{tail}"
    style = g.get("style", "plain")
    if style == "cbore":
        return [first, f"CBORE Ø{g['cbore_d']:g} x {g['cbore_depth']:g} DEEP"]
    if style == "csk":
        return [first, f"CSK Ø{g['csk_d']:g} x {round(g['csk_angle']):g}"]
    return [first]


def hole_table(sheet: Sheet, x: float, y: float, rows: list[dict], row_h: float = 5.0) -> float:  # table with its upper-left corner at (x, y): tag, x, y, diameter, kind; returns its height
    cols = [10.0, 18.0, 18.0, 18.0, 26.0]
    n = len(rows) + 1
    width = sum(cols)
    sheet.layer = "FRAME"
    sheet.rect(x, y - n * row_h, width, n * row_h)
    for k in range(1, n):
        sheet.line(x, y - k * row_h, x + width, y - k * row_h)
    cx = x
    for w in cols[:-1]:
        cx += w
        sheet.line(cx, y - n * row_h, cx, y)
    sheet.layer = "TEXT"
    def put(i: int, cells: list) -> None:
        cx = x
        for w, t in zip(cols, cells):
            sheet.text(cx + 1.2, y - (i + 1) * row_h + 1.5, str(t), 2.5)
            cx += w
    put(0, ["TAG", "X", "Y", "DIA", "NOTE"])
    for i, r in enumerate(rows, start=1):
        put(i, [r["tag"], f"{r['x']:.2f}", f"{r['y']:.2f}", f"Ø{r['diameter']:g}", r.get("note", "")])
    sheet.layer = "OUTLINE"
    return n * row_h
