"""Model references for drawing dimensions and annotations: the points, circles and straight edges of an exact solid, picking them from a clicked place in a view, and re-attaching a stored reference to a changed model (or flagging it as dangling). Also hole detection for callouts and hole tables."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from .features import _edges, bbox  # solid helpers

LIMITS_REFS = ("A stored reference is re-attached to the nearest vertex, circle centre or straight edge of the same kind within the snap distance, "  # part 1
               "judged at its old place, at its place scaled with the model and at its place shifted with the far faces. If nothing is that close the reference is flagged dangling; it is never guessed. Holes are circles whose axis is along x, y or z.")  # part 2

AX = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}  # axis vectors


def _dist(a, b) -> float:  # distance between 3D points
    return math.dist(a, b)  # Euclid


class Features:  # the pickable points of one solid, collected once
    def __init__(self, shape) -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve of an edge
        from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line  # curve types
        from OCP.TopExp import TopExp  # vertices of an edge
        self.bbox = bbox(shape)  # extent
        self.vertices: list[tuple] = []  # corner points
        self.circles: list[dict] = []  # circular edges: centre, axis, radius
        self.lines: list[tuple] = []  # straight edges: (p, q)
        for e in _edges(shape):  # each edge
            c = BRepAdaptor_Curve(e)  # curve
            t = c.GetType()
            f, l = c.FirstParameter(), c.LastParameter()  # ends
            if t == GeomAbs_Circle:  # circle or arc
                circ = c.Circle()
                d, p = circ.Axis().Direction(), circ.Location()
                self.circles.append({"c": (p.X(), p.Y(), p.Z()), "axis": (d.X(), d.Y(), d.Z()), "r": circ.Radius(), "full": abs((l - f) - 2 * math.pi) < 1e-6})
            elif t == GeomAbs_Line:  # straight
                a, b = c.Value(f), c.Value(l)
                self.lines.append(((a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())))
            for par in (f, l):  # end points of any edge are vertices
                v = c.Value(par)
                p = (v.X(), v.Y(), v.Z())
                if not any(_dist(p, q) < 1e-6 for q in self.vertices):
                    self.vertices.append(p)

    def midpoints(self) -> list[tuple]:  # middles of straight edges
        return [tuple((a[i] + b[i]) / 2 for i in range(3)) for a, b in self.lines]

    def centres(self) -> list[tuple]:  # centres of full circles
        return [c["c"] for c in self.circles if c["full"]]


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _project(p, xdir, ydir) -> tuple[float, float]:  # 3D point -> view (u, v)
    return (_dot(p, xdir), _dot(p, ydir))


# ---- picking ------------------------------------------------------------------------------
def pick(feat: Features, uv: tuple, xdir, ydir, tol: float, want: str = "point") -> dict | None:  # reference nearest to the view point `uv` (view mm) within tol view-mm. want: 'point' (vertex, circle centre, edge middle), 'circle' (a hole or round edge) or 'edge' (a straight edge)
    best, best_d = None, tol
    if want == "point":
        for sub, pts in (("vertex", feat.vertices), ("centre", feat.centres()), ("mid", feat.midpoints())):
            for p in pts:
                d = math.dist(_project(p, xdir, ydir), uv)
                if d < best_d - (1e-9 if sub == "vertex" else 0):  # vertices win ties
                    best, best_d = {"kind": "point", "sub": sub, "p": [round(v, 6) for v in p]}, d
    elif want == "circle":
        for c in feat.circles:
            if not c["full"]:
                continue
            cu = _project(c["c"], xdir, ydir)
            facing = abs(_dot(c["axis"], _cross(xdir, ydir))) > 0.999  # drawn as a circle in this view
            d = abs(math.dist(cu, uv) - c["r"]) if facing else min(math.dist(cu, uv), tol * 2)  # near its rim, or near its centre when seen edge-on
            if d < best_d:
                best, best_d = {"kind": "circle", "c": [round(v, 6) for v in c["c"]], "axis": [round(v, 6) for v in c["axis"]], "r": round(c["r"], 6)}, d
    elif want == "edge":
        for a, b in feat.lines:
            pa, pb = _project(a, xdir, ydir), _project(b, xdir, ydir)
            d = _seg_dist(uv, pa, pb)
            if d < best_d:
                best, best_d = {"kind": "edge", "p": [round(v, 6) for v in a], "q": [round(v, 6) for v in b]}, d
    return best


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _seg_dist(p, a, b) -> float:  # distance from a point to a 2D segment
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = dx * dx + dy * dy
    t = 0.0 if n < 1e-18 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / n))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


# ---- re-attaching ----------------------------------------------------------------------------
def _expectations(p, old_box, new_box) -> list[tuple]:  # where a feature at p may be after the model changed
    out = [tuple(p)]  # unchanged
    shift = tuple(p[i] + (new_box[3 + i] - old_box[3 + i]) for i in range(3))  # attached to the far faces
    out.append(shift)
    rel = []
    for i in range(3):  # scaled with the model
        span = old_box[3 + i] - old_box[i]
        f = (p[i] - old_box[i]) / span if span > 1e-9 else 0.0
        rel.append(new_box[i] + f * (new_box[3 + i] - new_box[i]))
    out.append(tuple(rel))
    return out


def resolve(ref: dict, feat: Features, old_box, tol: float) -> tuple[dict | None, str]:  # (new reference, status) with status 'ok' (same place), 'moved' or 'dangling' (None)
    kind = ref.get("kind")
    new_box = feat.bbox
    if kind == "point":
        pool = {"vertex": feat.vertices, "centre": feat.centres(), "mid": feat.midpoints()}[ref.get("sub", "vertex")]
        found = _nearest(pool, _expectations(ref["p"], old_box, new_box), tol)
        if found is None:
            return None, "dangling"
        out = dict(ref, p=[round(v, 6) for v in found])
        return out, ("ok" if _dist(found, ref["p"]) < 1e-6 else "moved")
    if kind == "circle":
        cands = [c for c in feat.circles if c["full"] and abs(_dot(c["axis"], ref["axis"])) > 0.999]
        best, bd = None, tol
        for exp in _expectations(ref["c"], old_box, new_box):
            for c in cands:
                d = _dist(c["c"], exp)
                if d < bd - 1e-12 or (best is not None and abs(d - bd) < 1e-12 and abs(c["r"] - ref["r"]) < abs(best["r"] - ref["r"])):
                    best, bd = c, d
        if best is None:
            return None, "dangling"
        out = dict(ref, c=[round(v, 6) for v in best["c"]], axis=[round(v, 6) for v in best["axis"]], r=round(best["r"], 6))
        same = _dist(best["c"], ref["c"]) < 1e-6 and abs(best["r"] - ref["r"]) < 1e-6
        return out, ("ok" if same else "moved")
    if kind == "edge":
        best, bd = None, tol
        for ea, eb in _expectations_pair(ref, old_box, new_box):
            for a, b in feat.lines:
                for u, v in ((a, b), (b, a)):
                    d = max(_dist(u, ea), _dist(v, eb))
                    if d < bd:
                        best, bd = (u, v), d
        if best is None:
            return None, "dangling"
        out = dict(ref, p=[round(v, 6) for v in best[0]], q=[round(v, 6) for v in best[1]])
        same = _dist(best[0], ref["p"]) < 1e-6 and _dist(best[1], ref["q"]) < 1e-6
        return out, ("ok" if same else "moved")
    return None, "dangling"


def _expectations_pair(ref, old_box, new_box):
    return list(zip(_expectations(ref["p"], old_box, new_box), _expectations(ref["q"], old_box, new_box)))


def _nearest(pool, expects, tol):
    best, bd = None, tol
    for exp in expects:
        for p in pool:
            d = _dist(p, exp)
            if d < bd:
                best, bd = p, d
    return best


def ref_point(ref: dict) -> tuple:  # a representative 3D point of a reference
    return tuple(ref["c"]) if ref["kind"] == "circle" else (tuple(ref["p"]) if ref["kind"] in ("point", "edge") else (0, 0, 0))


# ---- holes ---------------------------------------------------------------------------------------
def _plain_groups(circles: list, ax: str, other: tuple, box: tuple) -> list[dict]:  # holes of one radius on one axis line, merged along the axis
    i = "xyz".index(ax)
    by_r: dict[float, list] = {}
    for z, r in circles:
        by_r.setdefault(round(r, 3), []).append(z)
    holes = []
    for r, zs in by_r.items():
        lo, hi = min(zs), max(zs)
        through = len(zs) >= 2 and abs(lo - box[i]) < 1e-3 and abs(hi - box[3 + i]) < 1e-3
        centre = [0.0, 0.0, 0.0]
        k = 0
        for j in range(3):
            if j != i:
                centre[j] = other[k]
                k += 1
        centre[i] = (lo + hi) / 2
        holes.append({"axis": ax, "centre": tuple(centre), "diameter": 2 * r, "through": through, "depth": (hi - lo) if len(zs) >= 2 else None, "ends": (lo, hi), "style": "plain"})
    return holes


def _stepped(circles: list, ax: str, other: tuple, box: tuple) -> dict | None:  # a counterbored or countersunk hole: two radii on one axis line, the wide one starting at an outer face. None when the circles do not form one
    i = "xyz".index(ax)
    radii = sorted({round(r, 3) for _z, r in circles})
    if len(radii) != 2:
        return None
    rs, rb = radii
    big = sorted(z for z, r in circles if round(r, 3) == rb)
    small = sorted(z for z, r in circles if round(r, 3) == rs)
    lo_b, hi_b = box[i], box[3 + i]
    entry = next((z for z in big if abs(z - lo_b) < 1e-3 or abs(z - hi_b) < 1e-3), None)
    if entry is None or len(small) < 1:
        return None
    sign = -1.0 if abs(entry - hi_b) < 1e-3 else 1.0  # direction from the entry into the part along the axis
    depth_of = lambda z: (z - entry) * sign  # distance from the entry face
    if len(big) == 2:  # counterbore: big circles at the entry and at the floor
        floor = next(z for z in big if z != entry) if big[0] != big[1] else None
        if floor is None:
            return None
        cb_depth = depth_of(floor)
        pilot = [depth_of(z) for z in small if depth_of(z) > cb_depth - 1e-3]  # circles of the pilot hole, from the floor on
        style, extra = "cbore", {"cbore_d": 2 * rb, "cbore_depth": cb_depth}
        if len(pilot) < 2:
            return None
        far = max(pilot)
    elif len(big) == 1:  # countersink: the cone runs from the entry circle to the pilot's first circle
        near = min(depth_of(z) for z in small)
        if near <= 1e-6 or len(small) < 2:
            return None
        far = max(depth_of(z) for z in small)
        style, extra = "csk", {"csk_d": 2 * rb, "csk_angle": math.degrees(2 * math.atan2(rb - rs, near)), "csk_depth": near}
    else:
        return None
    exit_z = entry + sign * far
    through = abs(exit_z - (lo_b if sign < 0 else hi_b)) < 1e-3
    centre = [0.0, 0.0, 0.0]
    k = 0
    for j in range(3):
        if j != i:
            centre[j] = other[k]
            k += 1
    centre[i] = (entry + exit_z) / 2
    return dict({"axis": ax, "centre": tuple(centre), "diameter": 2 * rs, "through": through, "depth": far, "ends": (min(entry, exit_z), max(entry, exit_z)), "style": style, "entry": entry, "dir": sign}, **extra)


def find_holes(shape, feat: Features | None = None) -> list[dict]:  # holes: full circles with an axis along x, y or z, merged along the axis; each has diameter, axis letter, centre, through flag, depth and style ('plain', 'cbore' with cbore_d and cbore_depth, or 'csk' with csk_d and csk_angle). A counterbore or countersink is one hole with its pilot diameter, not two
    feat = feat or Features(shape)
    box = feat.bbox
    lines: dict[tuple, list] = {}
    for c in feat.circles:
        if not c["full"]:
            continue
        ax = next((k for k, v in AX.items() if abs(abs(_dot(c["axis"], v)) - 1) < 1e-6), None)
        if ax is None:
            continue
        i = "xyz".index(ax)
        other = tuple(round(c["c"][j], 3) for j in range(3) if j != i)  # position across the axis
        lines.setdefault((ax, other), []).append((c["c"][i], c["r"]))
    holes = []
    for (ax, other), circles in lines.items():
        step = _stepped(circles, ax, other, box)
        holes.extend([step] if step else _plain_groups(circles, ax, other, box))
    holes.sort(key=lambda h: (h["axis"], h["diameter"], h["centre"]))
    return holes


# ISO 261 coarse metric threads: name -> (pitch, tap drill diameter), mm
TAP_DRILLS = {"M2": (0.4, 1.6), "M2.5": (0.45, 2.05), "M3": (0.5, 2.5), "M4": (0.7, 3.3), "M5": (0.8, 4.2), "M6": (1.0, 5.0), "M8": (1.25, 6.8), "M10": (1.5, 8.5), "M12": (1.75, 10.2), "M14": (2.0, 12.0), "M16": (2.0, 14.0), "M20": (2.5, 17.5)}


def thread_name(designation: str) -> str:  # "M3" -> "M3x0.5"; names that already carry a pitch are kept
    if "x" in designation.lower():
        return designation
    pitch = TAP_DRILLS.get(designation, (None,))[0]
    return f"{designation}x{pitch:g}" if pitch else designation


def mark_threads(holes: list[dict], specs: list[dict] | None = None, recognise: bool = False, tol: float = 0.015) -> list[dict]:  # add a "thread" name to holes: from explicit specs (each {"thread": "M3", plus "centre": [x, y, z] and/or "diameter": d to say which holes}) and, when `recognise` is on, from a diameter equal to the coarse metric tap drill. A thread is not part of the solid, so a plain hole of exactly a tap-drill size is called out as tapped only when asked to
    for h in holes:
        h.pop("thread", None)
        for sp in specs or []:
            hit = True
            if sp.get("centre") is not None:  # the two coordinates across the hole axis decide
                hit &= math.dist([c for k, c in enumerate(sp["centre"]) if "xyz"[k] != h["axis"]], [c for k, c in enumerate(h["centre"]) if "xyz"[k] != h["axis"]]) < 0.05
            if sp.get("diameter") is not None:
                hit &= abs(sp["diameter"] - h["diameter"]) < tol
            if hit and (sp.get("centre") is not None or sp.get("diameter") is not None):
                h["thread"] = thread_name(sp["thread"])
                break
        else:
            if recognise:
                for name, (pitch, drill) in TAP_DRILLS.items():
                    if abs(h["diameter"] - drill) <= tol:
                        h["thread"] = f"{name}x{pitch:g}"
                        break
    return holes


def hole_groups(holes: list[dict]) -> list[dict]:  # group equal holes: count, diameter, through / depth, style and thread
    groups: dict[tuple, dict] = {}
    for h in holes:
        key = (h["axis"], round(h["diameter"], 3), h["through"], None if h["through"] else (round(h["depth"], 3) if h["depth"] is not None else None), h.get("style", "plain"),
               round(h.get("cbore_d", 0.0), 3), round(h.get("cbore_depth", 0.0), 3), round(h.get("csk_d", 0.0), 3), round(h.get("csk_angle", 0.0), 1), h.get("thread"))
        g = groups.setdefault(key, {"axis": h["axis"], "diameter": h["diameter"], "through": h["through"], "depth": h["depth"], "count": 0, "style": h.get("style", "plain"),
                                    "cbore_d": h.get("cbore_d"), "cbore_depth": h.get("cbore_depth"), "csk_d": h.get("csk_d"), "csk_angle": h.get("csk_angle"), "thread": h.get("thread")})
        g["count"] += 1
    return sorted(groups.values(), key=lambda g: (g["axis"], -g["diameter"]))
