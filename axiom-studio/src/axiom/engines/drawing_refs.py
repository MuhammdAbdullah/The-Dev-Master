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
def find_holes(shape, feat: Features | None = None) -> list[dict]:  # holes: full circles with an axis along x, y or z, merged along the axis; each has diameter, axis letter, centre, through flag and depth
    feat = feat or Features(shape)
    box = feat.bbox
    groups: dict[tuple, list] = {}
    for c in feat.circles:
        if not c["full"]:
            continue
        ax = next((k for k, v in AX.items() if abs(abs(_dot(c["axis"], v)) - 1) < 1e-6), None)
        if ax is None:
            continue
        i = "xyz".index(ax)
        other = tuple(round(c["c"][j], 3) for j in range(3) if j != i)  # position across the axis
        groups.setdefault((ax, other, round(c["r"], 3)), []).append(c["c"][i])
    holes = []
    for (ax, other, r), zs in groups.items():
        i = "xyz".index(ax)
        lo, hi = min(zs), max(zs)
        through = len(zs) >= 2 and abs(lo - box[i]) < 1e-3 and abs(hi - box[3 + i]) < 1e-3
        centre = [0.0, 0.0, 0.0]
        k = 0
        for j in range(3):
            if j != i:
                centre[j] = other[k]
                k += 1
        centre[i] = (lo + hi) / 2
        holes.append({"axis": ax, "centre": tuple(centre), "diameter": 2 * r, "through": through, "depth": (hi - lo) if len(zs) >= 2 else None, "ends": (lo, hi)})
    holes.sort(key=lambda h: (h["axis"], h["diameter"], h["centre"]))
    return holes


def hole_groups(holes: list[dict]) -> list[dict]:  # group equal holes: count, diameter, through / depth
    groups: dict[tuple, dict] = {}
    for h in holes:
        key = (h["axis"], round(h["diameter"], 3), h["through"], None if h["through"] else (round(h["depth"], 3) if h["depth"] is not None else None))
        g = groups.setdefault(key, {"axis": h["axis"], "diameter": h["diameter"], "through": h["through"], "depth": h["depth"], "count": 0})
        g["count"] += 1
    return sorted(groups.values(), key=lambda g: (g["axis"], -g["diameter"]))
