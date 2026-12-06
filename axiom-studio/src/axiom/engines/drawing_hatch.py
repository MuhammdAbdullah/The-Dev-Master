"""Section hatch by material: steel, cast iron, aluminium, copper alloys, plastic, rubber, glass and concrete each get their own pattern, hatch direction and spacing, and the bodies of an assembly section are hatched in different directions where they touch (ISO 128-50 practice). Also a density table for the mass in the title block. Pure Python; all lengths are model millimetres of the view, the sheet pitch divided by the view scale."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

LIMITS_HATCH = ("Hatch patterns are Axiom's own drawing of ISO 128-50 style conventions, chosen from the material name by keyword; an unknown material gets the general 45 degree hatch. "
                "Density values are typical handbook figures (g/cm3) for the mass estimate, not the grade you specified. Detail views keep the general hatch.")  # honest note

# material key -> (density g/cm3, pattern, angle in degrees, spacing factor)
MATERIALS = {
    "general": (None, "lines", 45.0, 1.0),
    "steel": (7.85, "lines", 45.0, 1.0),
    "stainless": (7.9, "lines", 45.0, 1.0),
    "cast_iron": (7.2, "pairs", 45.0, 1.0),
    "aluminium": (2.70, "dash_alt", 45.0, 1.0),
    "titanium": (4.5, "dash_alt", 45.0, 1.0),
    "copper": (8.96, "chain_alt", 45.0, 1.0),
    "brass": (8.5, "chain_alt", 45.0, 1.0),
    "bronze": (8.8, "chain_alt", 45.0, 1.0),
    "plastic": (1.2, "cross", 45.0, 1.5),
    "rubber": (1.2, "lines", 45.0, 0.5),
    "glass": (2.5, "lines", 45.0, 2.0),
    "wood": (0.6, "lines", 90.0, 1.0),
    "concrete": (2.4, "stipple", 0.0, 1.0)}

KEYWORDS = (("stainless", ("stainless", "1.4301", "304", "316", "inox")), ("cast_iron", ("cast iron", "grey iron", "gray iron", "gg25", "en-gjl", "gjl", "gjs", "ductile")),
            ("steel", ("steel", "s235", "s275", "s355", "c45", "aisi", "1018", "1045", "4140", "42crmo")), ("aluminium", ("alumin", "alu ", "6061", "7075", "5052", "al-", "al ")),
            ("titanium", ("titan", "ti-6al")), ("brass", ("brass", "cuzn")), ("bronze", ("bronze",)), ("copper", ("copper", "cu-", "c110")),
            ("rubber", ("rubber", "epdm", "nbr", "silicone")), ("plastic", ("plastic", "abs", "pla", "petg", "nylon", "pa6", "pa12", "pom", "delrin", "polycarb", "pc ", "ptfe", "pvc", "pe-", "hdpe", "acryl", "pmma", "resin")),
            ("glass", ("glass",)), ("wood", ("wood", "oak", "pine", "plywood", "mdf")), ("concrete", ("concrete", "cement")))
BODY_STYLES = ((45.0, 1.0), (135.0, 1.0), (45.0, 2.0), (135.0, 2.0), (90.0, 1.0), (0.0, 1.0))  # (angle, spacing factor) given to touching bodies, in turn


def material_key(name: str | None) -> str:  # "S235JR structural steel" -> "steel"; unknown -> "general"
    t = (" " + (name or "").lower() + " ")
    for key, words in KEYWORDS:
        if any(w in t for w in words):
            return key
    return "general"


def density(name: str | None) -> float | None:  # g/cm3 from the material name, None when unknown
    return MATERIALS[material_key(name)][0]


def mass_kg(volume_mm3: float, name: str | None) -> float | None:  # estimate in kilograms: volume x handbook density
    rho = density(name)
    return None if rho is None else volume_mm3 * rho * 1e-6


# ---- pattern lines --------------------------------------------------------------------------------------------
def lines_at(loops: list, pitch: float, angle: float = 45.0, offset: float = 0.5) -> list[tuple[float, float, float, float]]:  # hatch lines at `angle` degrees (from the u axis) with the given spacing, clipped to the outline by the even-odd rule; `offset` shifts the first line by that fraction of a pitch so lines never run along an edge
    segs = [(p, q) for poly in loops for p, q in zip(poly, poly[1:])]
    if not segs or pitch <= 0:
        return []
    a = math.radians(angle)
    d = (math.cos(a), math.sin(a))  # along the hatch line
    n = (-d[1], d[0])  # across the lines
    ts = [(p[0] * n[0] + p[1] * n[1], q[0] * n[0] + q[1] * n[1]) for p, q in segs]
    tmin, tmax = min(min(x) for x in ts), max(max(x) for x in ts)
    out = []
    k = math.floor(tmin / pitch)
    t = (k + offset) * pitch
    while t < tmax:
        ss = []
        for (p, q), (tp, tq) in zip(segs, ts):
            lo, hi = (tp, tq) if tp <= tq else (tq, tp)
            if hi - lo < 1e-12 or not lo <= t < hi:
                continue
            f = (t - tp) / (tq - tp)
            x, y = p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f
            ss.append(x * d[0] + y * d[1])
        ss.sort()
        for s0, s1 in zip(ss[0::2], ss[1::2]):
            out.append((s0 * d[0] + t * n[0], s0 * d[1] + t * n[1], s1 * d[0] + t * n[0], s1 * d[1] + t * n[1]))
        t += pitch
    return out


def inside(loops: list, x: float, y: float) -> bool:  # even-odd point-in-outline test
    c = False
    for poly in loops:
        for p, q in zip(poly, poly[1:]):
            if (p[1] > y) != (q[1] > y) and x < p[0] + (q[0] - p[0]) * (y - p[1]) / (q[1] - p[1]):
                c = not c
    return c


def primitives(loops: list, pitch: float, material: str | None = None, angle: float | None = None, spacing: float = 1.0) -> list[tuple]:  # hatch drawing of a cut face as (kind, x1, y1, x2, y2): kind is 'line' (continuous), 'dash' (dashed), 'chain' (long dash with dots) or 'dot' (x2, y2 unused). `angle` and `spacing` override the material's direction and spacing (used for touching bodies)
    key = material_key(material)
    _rho, pattern, ang, fac = MATERIALS[key]
    if angle is not None:
        ang = angle
    p = pitch * fac * spacing
    out: list[tuple] = []
    if pattern == "lines":
        out += [("line", *s) for s in lines_at(loops, p, ang)]
    elif pattern == "pairs":  # two close lines per step
        out += [("line", *s) for s in lines_at(loops, p, ang, 0.5)]
        out += [("line", *s) for s in lines_at(loops, p, ang, 0.5 + 0.28)]
    elif pattern in ("dash_alt", "chain_alt"):  # continuous lines alternating with dashed (aluminium) or chain (copper alloys) lines
        out += [("line", *s) for s in lines_at(loops, 2 * p, ang, 0.5)]
        out += [("dash" if pattern == "dash_alt" else "chain", *s) for s in lines_at(loops, 2 * p, ang, 1.0)]
    elif pattern == "cross":  # two directions
        out += [("line", *s) for s in lines_at(loops, p, ang)]
        out += [("line", *s) for s in lines_at(loops, p, ang + 90.0)]
    elif pattern == "stipple":  # dots on a staggered grid (concrete)
        xs = [pt[0] for poly in loops for pt in poly]
        ys = [pt[1] for poly in loops for pt in poly]
        step = p * 1.2
        j = 0
        y = math.floor(min(ys) / step) * step + step / 2
        while y < max(ys):
            x = math.floor(min(xs) / step) * step + (step / 2 if j % 2 == 0 else 0.0) + step / 4
            while x < max(xs):
                if inside(loops, x, y):
                    out.append(("dot", x, y, x, y))
                x += step
            y += step * 0.866
            j += 1
    return out


def touching_styles(boxes: list[tuple], tol: float = 0.05) -> list[tuple[float, float]]:  # (angle, spacing factor) for each body so that bodies whose 3D boxes touch never share a style (greedy colouring); boxes are (x0, y0, z0, x1, y1, z1)
    def near(a, b):
        return all(a[i] <= b[3 + i] + tol and b[i] <= a[3 + i] + tol for i in range(3))
    chosen: list[int] = []
    for i, b in enumerate(boxes):
        used = {chosen[j] for j in range(i) if near(b, boxes[j])}
        k = 0
        while k in used:
            k += 1
        chosen.append(k)
    return [BODY_STYLES[k % len(BODY_STYLES)] for k in chosen]
