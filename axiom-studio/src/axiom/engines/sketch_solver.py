"""Constraint solver for Axiom sketches (our own, pure Python; FreeCAD's planegcs is not used).

Relations: horizontal, vertical, coincident, equal, parallel, perpendicular, tangent, fixed, midpoint, concentric, collinear, symmetric, pointon.
Driving dimensions: length (line or one side of a rectangle), radius, diameter, distance (point to point), hdist and vdist (horizontal and vertical distance), angle (between two lines), major and minor (ellipse).
Works on lines, circles, arcs, ellipses, rectangles (axis-aligned; a relation names one side or one corner) and fit-point splines (end points, fit points, tangent at the ends).
A relation refers to entities by id (`ents`) and to the point or side used on each by name (`pts`, same order): start, end, mid, centre, c0..c3 (rectangle corners), p<i> (spline fit point), bottom, right, top, left (rectangle sides).

Method: damped Gauss-Newton (Levenberg-Marquardt) with a finite-difference Jacobian, run separately on each group of entities that share relations.
The step is the smallest change that satisfies the relations, so unconstrained parts stay where they were drawn. If a solve fails it is retried from slightly nudged starting points.
Analysis at the solution: degrees of freedom = unknowns - rank of the Jacobian; every entity is classed fully defined (no unknown of it can move), under-defined, over-defined (it takes part in a redundant relation) or conflicting (it takes part in a relation set that cannot hold; the relations are named in the message).
Limits: tolerance 1e-6 mm on every relation; the rank test uses a fixed numerical threshold, so a nearly singular sketch can be reported one degree off; no conics; rectangles stay axis-aligned (use Sketch.add_rect_lines for a rotatable one).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records

from .sketch_geom import arc_point, spline_end_tangent  # arc ends, spline end directions

RELATIONS = ("horizontal", "vertical", "coincident", "equal", "parallel", "perpendicular", "tangent", "fixed", "midpoint", "concentric", "collinear", "symmetric", "pointon")  # names
DIMENSIONS = ("length", "radius", "diameter", "distance", "hdist", "vdist", "angle", "major", "minor")  # driving sizes
RECT_SIDES = ("bottom", "right", "top", "left")  # sides of a rectangle
ACCEPT_ERR = 1e-6  # a solution is accepted when every relation is within this (mm)
RANK_TOL = 1e-5  # threshold of the rank test on normalised rows
MAX_TRIALS = 40  # most relations tried one by one when looking for the cause of a conflict


@dataclass  # plain record
class SolveResult:  # outcome of a solve
    ok: bool  # relations and dimensions satisfied
    residual: float  # remaining error (mm)
    iterations: int  # steps taken
    dof: int  # degrees of freedom left (unknowns minus independent constraints)
    message: str  # plain-language result
    status: str = "under"  # "fully" (fully defined), "under" (under-defined), "over" (redundant relations), "conflict" (cannot be satisfied)
    entity_state: dict = field(default_factory=dict)  # entity id -> "fully", "under", "over" or "conflict"
    conflicts: list = field(default_factory=list)  # indexes (in the relation list) of the relations that cannot hold together
    redundant: list = field(default_factory=list)  # indexes of relations that add nothing


# ---- variables and named parts ------------------------------------------------------
def _params(e) -> list:  # keys of the numbers that define an entity
    k = e.kind  # kind
    if k in ("line", "rect"):  # four numbers
        return ["a", "b", "c", "d"]  # ends or origin and size
    if k == "circle":  # circle
        return ["a", "b", "c"]  # centre, radius
    if k in ("arc", "ellipse"):  # five numbers
        return ["a", "b", "c", "d", "e"]  # centre, radius or axes, angles
    if k == "spline":  # fit points
        return [("pts", i, j) for i in range(len(e.pts)) for j in (0, 1)]  # every coordinate
    return []  # unknown kind


def _get(e, key) -> float:  # value of a variable
    return getattr(e, key) if isinstance(key, str) else e.pts[key[1]][key[2]]  # attribute or fit-point coordinate


def _set(e, key, v: float) -> None:  # write a variable
    if isinstance(key, str):  # attribute
        setattr(e, key, v)  # set
    else:  # fit point
        e.pts[key[1]][key[2]] = v  # set


def _point(e, part: str) -> tuple[float, float]:  # a named point of an entity
    k = e.kind  # kind
    if k == "line":  # line
        if part == "start":  # first end
            return (e.a, e.b)  # point
        if part == "end":  # second end
            return (e.c, e.d)  # point
        if part == "mid":  # middle
            return ((e.a + e.c) / 2, (e.b + e.d) / 2)  # point
    elif k in ("circle", "ellipse"):  # centre only
        if part in ("", "centre"):  # centre
            return (e.a, e.b)  # point
    elif k == "arc":  # arc
        if part == "centre":  # centre
            return (e.a, e.b)  # point
        if part in ("start", "end"):  # ends
            return arc_point(e, e.d if part == "start" else e.e)  # point
        if part == "mid":  # middle of the arc
            return arc_point(e, e.d + ((e.e - e.d) % 360.0 or 360.0) / 2)  # point
    elif k == "rect":  # rectangle
        cs = [(e.a, e.b), (e.a + e.c, e.b), (e.a + e.c, e.b + e.d), (e.a, e.b + e.d)]  # corners
        if part in ("c0", "c1", "c2", "c3"):  # corner
            return cs[int(part[1])]  # point
        if part == "centre":  # middle
            return (e.a + e.c / 2, e.b + e.d / 2)  # point
    elif k == "spline":  # spline
        if part == "start":  # first fit point
            return (e.pts[0][0], e.pts[0][1])  # point
        if part == "end":  # last fit point
            return (e.pts[-1][0], e.pts[-1][1])  # point
        if part.startswith("p") and part[1:].isdigit() and int(part[1:]) < len(e.pts):  # fit point
            q = e.pts[int(part[1:])]  # point
            return (q[0], q[1])  # point
    raise ValueError(f"{_name(e)} has no point '{part}'" + ("; say which end (start or end)" if k in ("line", "arc", "spline") and not part else ""))  # clear error


def _line(e, part: str) -> tuple[float, float, float, float]:  # a line or one rectangle side as (x1, y1, x2, y2)
    if e.kind == "line":  # line
        return (e.a, e.b, e.c, e.d)  # ends
    if e.kind == "rect" and part in RECT_SIDES:  # side
        cs = [(e.a, e.b), (e.a + e.c, e.b), (e.a + e.c, e.b + e.d), (e.a, e.b + e.d)]  # corners
        i = RECT_SIDES.index(part)  # which side
        return (*cs[i], *cs[(i + 1) % 4])  # its ends
    raise ValueError(f"{_name(e)} is not a line; pick a line or one side of a rectangle (bottom, right, top, left)")  # clear error


def _size(e, part: str) -> float:  # length of a line or rectangle side, radius of a circle or arc
    if e.kind == "line":  # line
        return math.hypot(e.c - e.a, e.d - e.b)  # length
    if e.kind == "rect":  # side
        if part in ("bottom", "top"):  # width
            return abs(e.c)  # width
        if part in ("left", "right"):  # height
            return abs(e.d)  # height
        raise ValueError(f"{_name(e)}: pick one side (bottom, right, top, left)")  # clear error
    return e.c  # radius


def _is_linelike(e) -> bool:  # lines and rectangle sides
    return e.kind in ("line", "rect")  # kinds


def _is_round(e) -> bool:  # circle or arc
    return e.kind in ("circle", "arc")  # kinds


def _name(e) -> str:  # "Line 3"
    return f"{e.kind.capitalize()} {e.id}"  # short name


def _parts(r: dict) -> list[str]:  # part names padded to the entity count
    p = list(r.get("pts") or [])  # given
    return p + [""] * (len(r["ents"]) - len(p))  # pad


def _unit_dir(x1, y1, x2, y2) -> tuple[float, float]:  # unit direction of a segment
    n = math.hypot(x2 - x1, y2 - y1) or 1.0  # length
    return (x2 - x1) / n, (y2 - y1) / n  # unit vector


def _end_dir(e, part: str) -> tuple[float, float]:  # unit direction of a curve at one of its end points
    if e.kind == "line":  # line
        return _unit_dir(e.a, e.b, e.c, e.d)  # direction
    if e.kind == "arc":  # perpendicular to the radius
        ang = math.radians(e.d if part == "start" else e.e)  # angle of the end
        return (-math.sin(ang), math.cos(ang))  # direction of travel
    return spline_end_tangent(e.pts, part)  # spline


def _tangent_error(a, b, inside: bool) -> float:  # distance by which a line and a circle, or two circles, miss being tangent
    if a.kind == "line" and b.kind != "line":  # line and circle
        length = math.hypot(a.c - a.a, a.d - a.b) or 1.0  # length
        dist = abs((a.c - a.a) * (b.b - a.b) - (a.d - a.b) * (b.a - a.a)) / length  # centre to line
        return dist - b.c  # equal to the radius when tangent
    if b.kind == "line" and a.kind != "line":  # swapped
        return _tangent_error(b, a, inside)  # same thing
    d = math.hypot(a.a - b.a, a.b - b.b)  # centre distance
    return d - abs(a.c - b.c) if inside else d - (a.c + b.c)  # internal or external tangency


def _wrap(angle: float) -> float:  # angle in radians wrapped to (-pi, pi]
    return (angle + math.pi) % (2 * math.pi) - math.pi  # wrapped


def _angle_between(l1, l2) -> float:  # directed angle (radians) from line 1 to line 2
    ax, ay, bx, by = l1  # first line
    cx, cy, dx, dy = l2  # second line
    u, v = (bx - ax, by - ay), (dx - cx, dy - cy)  # directions
    return math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1])  # from u to v


# ---- residuals ----------------------------------------------------------------------
def _rows(r: dict, by_id: dict, start: dict) -> list[float]:  # error of one relation; zero means satisfied
    k = r["kind"]  # its kind
    ents = [by_id[i] for i in r["ents"]]  # entities involved
    parts = _parts(r)  # parts
    if k == "pin":  # temporary pull on a point (dragging)
        p = _point(ents[0], parts[0])  # the point
        w = r.get("weight", 1.0)  # strength
        return [w * (p[0] - r["value"][0]), w * (p[1] - r["value"][1])]  # distance to the target
    if k in ("horizontal", "vertical"):  # level or upright
        if len(ents) == 2:  # two points
            p, q = _point(ents[0], parts[0]), _point(ents[1], parts[1])  # the points
            return [p[1] - q[1]] if k == "horizontal" else [p[0] - q[0]]  # same y or same x
        x1, y1, x2, y2 = _line(ents[0], parts[0])  # the line
        return [y2 - y1] if k == "horizontal" else [x2 - x1]  # dy or dx
    if k == "coincident":  # two points meet
        p, q = _point(ents[0], parts[0]), _point(ents[1], parts[1])  # the points
        return [p[0] - q[0], p[1] - q[1]]  # both coordinates
    if k == "equal":  # same length or radius
        return [_size(ents[0], parts[0]) - _size(ents[1], parts[1])]  # difference
    if k in ("parallel", "perpendicular"):  # two lines
        a, b = _line(ents[0], parts[0]), _line(ents[1], parts[1])  # lines
        la, lb = math.hypot(a[2] - a[0], a[3] - a[1]) or 1.0, math.hypot(b[2] - b[0], b[3] - b[1]) or 1.0  # lengths
        u, v = (a[2] - a[0], a[3] - a[1]), (b[2] - b[0], b[3] - b[1])  # directions
        cross, dot = (u[0] * v[1] - u[1] * v[0]) / (la * lb), (u[0] * v[0] + u[1] * v[1]) / (la * lb)  # sine and cosine
        return [(cross if k == "parallel" else dot) * min(la, lb)]  # scaled to mm
    if k == "tangent":  # line to circle, circle to circle, or curve ends meeting smoothly
        if parts[0] and parts[1]:  # end points: same point and same direction
            p, q = _point(ents[0], parts[0]), _point(ents[1], parts[1])  # the points
            d1, d2 = _end_dir(ents[0], parts[0]), _end_dir(ents[1], parts[1])  # directions
            return [p[0] - q[0], p[1] - q[1], 10.0 * (d1[0] * d2[1] - d1[1] * d2[0])]  # joined and parallel
        return [_tangent_error(ents[0], ents[1], r.get("inside", False))]  # gap
    if k == "fixed":  # keep the numbers it had
        return [_get(ents[0], key) - start[(ents[0].id, key)] for key in _params(ents[0])]  # drift
    if k == "midpoint":  # a point at the middle of a line
        p = _point(ents[0], parts[0])  # the point
        x1, y1, x2, y2 = _line(ents[1], parts[1])  # the line
        return [p[0] - (x1 + x2) / 2, p[1] - (y1 + y2) / 2]  # offset from the middle
    if k == "concentric":  # same centre
        p, q = _point(ents[0], "centre"), _point(ents[1], "centre")  # centres
        return [p[0] - q[0], p[1] - q[1]]  # offset
    if k == "collinear":  # second line on the first line's infinite line
        x1, y1, x2, y2 = _line(ents[0], parts[0])  # first line
        ux, uy = _unit_dir(x1, y1, x2, y2)  # its direction
        bx1, by1, bx2, by2 = _line(ents[1], parts[1])  # second line
        return [ux * (by1 - y1) - uy * (bx1 - x1), ux * (by2 - y1) - uy * (bx2 - x1)]  # distance of both ends from the line
    if k == "symmetric":  # two points mirror images about a line
        p, q = _point(ents[0], parts[0]), _point(ents[1], parts[1])  # the points
        x1, y1, x2, y2 = _line(ents[2], parts[2])  # the mirror line
        ux, uy = _unit_dir(x1, y1, x2, y2)  # direction
        mx, my = (p[0] + q[0]) / 2, (p[1] + q[1]) / 2  # middle of the two points
        return [ux * (my - y1) - uy * (mx - x1), (q[0] - p[0]) * ux + (q[1] - p[1]) * uy]  # middle on the line, joint square to it
    if k == "pointon":  # a point on a line or a circle
        p = _point(ents[0], parts[0])  # the point
        t = ents[1]  # target
        if t.kind in ("line", "rect"):  # distance to the infinite line
            x1, y1, x2, y2 = _line(t, parts[1])  # the line
            ux, uy = _unit_dir(x1, y1, x2, y2)  # direction
            return [ux * (p[1] - y1) - uy * (p[0] - x1)]  # signed distance
        return [math.hypot(p[0] - t.a, p[1] - t.b) - t.c]  # distance from the circle
    # driving dimensions
    val = float(r["value"])  # target
    if k == "length":  # size of a line or side
        return [_size(ents[0], parts[0]) - val]  # error
    if k == "radius":  # circle or arc radius
        return [ents[0].c - val]  # error
    if k == "diameter":  # circle or arc diameter
        return [2 * ents[0].c - val]  # error
    if k in ("distance", "hdist", "vdist"):  # between two points
        p, q = _point(ents[0], parts[0]), _point(ents[1], parts[1])  # the points
        if k == "distance":  # straight distance
            return [math.hypot(q[0] - p[0], q[1] - p[1]) - val]  # error
        return [(q[0] - p[0]) - val] if k == "hdist" else [(q[1] - p[1]) - val]  # signed offset in x or y
    if k == "angle":  # between two lines
        ang = _angle_between(_line(ents[0], parts[0]), _line(ents[1], parts[1]))  # current
        return [10.0 * _wrap(ang - math.radians(val))]  # scaled to mm
    if k == "major":  # ellipse semi-axis along its rotation
        return [ents[0].c - val]  # error
    if k == "minor":  # ellipse other semi-axis
        return [ents[0].d - val]  # error
    raise ValueError(f"Unknown relation '{k}'")  # not reachable after _check


def describe(sketch, r: dict) -> str:  # plain-language name of a relation, for messages
    by_id = {e.id: e for e in sketch.entities}  # lookup
    parts = _parts(r)  # parts
    refs = []  # "Line 1 end"
    for i, p in zip(r["ents"], parts):  # each entity
        e = by_id.get(i)  # entity
        refs.append((_name(e) if e is not None else f"entity {i}") + (f" {p}" if p else ""))  # name and part
    if "value" in r and r["kind"] != "pin":  # a dimension
        v = r["value"]  # value
        unit = "°" if r["kind"] == "angle" else " mm"  # unit
        return f"{r['kind']} {v:g}{unit} on " + " and ".join(refs)  # text
    return f"{r['kind']} on " + " and ".join(refs)  # text


def _check(sketch, rels: list[dict]) -> None:  # refuse relations that cannot be solved, with a plain message
    by_id = {e.id: e for e in sketch.entities}  # lookup
    for r in rels:  # each constraint
        kind = r["kind"]  # kind
        if kind not in RELATIONS + DIMENSIONS + ("pin",):  # unknown
            raise ValueError(f"Unknown relation '{kind}'")  # clear error
        for i in r["ents"]:  # entities
            if i not in by_id:  # deleted
                raise ValueError(f"Relation refers to entity {i}, which no longer exists")  # clear error
            if not _params(by_id[i]):  # nothing to solve
                raise ValueError(f"Relations are not available for a {by_id[i].kind}")  # clear error
        _check_kind(kind, [by_id[i] for i in r["ents"]], _parts(r), r)  # per-kind rules (point and side lookups raise ValueError themselves)


def _need(cond: bool, text: str) -> None:  # raise a clear error unless a condition holds
    if not cond:  # failed
        raise ValueError(text)  # error


def _check_kind(kind: str, es: list, parts: list, r: dict) -> None:  # rules for the number and type of entities
    n = len(es)  # count
    if kind == "pin":  # internal
        _point(es[0], parts[0])  # valid point
    elif kind in ("horizontal", "vertical"):  # one line or two points
        _need(n in (1, 2), f"'{kind}' needs one line, or two points")  # arity
        if n == 1:  # line
            _line(es[0], parts[0])  # valid line
        else:  # two points
            _point(es[0], parts[0]), _point(es[1], parts[1])  # valid points
    elif kind == "coincident":  # two points
        _need(n == 2, "'coincident' needs two points")  # arity
        _point(es[0], parts[0]), _point(es[1], parts[1])  # valid points
    elif kind == "equal":  # two lines or two round
        _need(n == 2 and ((_is_linelike(es[0]) and _is_linelike(es[1])) or (_is_round(es[0]) and _is_round(es[1]))), "'equal' needs two lines (or rectangle sides) or two circles/arcs")  # types
        for e, p in zip(es, parts):  # sizes exist
            _size(e, p)  # valid
    elif kind in ("parallel", "perpendicular", "collinear", "angle"):  # two lines
        _need(n == 2 and all(_is_linelike(e) for e in es), f"'{kind}' needs two lines (or rectangle sides)")  # types
        _line(es[0], parts[0]), _line(es[1], parts[1])  # valid
    elif kind == "tangent":  # curve pairs
        _need(n == 2, "'tangent' needs two entities")  # arity
        ends = bool(parts[0] and parts[1])  # end point mode
        if ends:  # curves meeting smoothly
            _need(all(e.kind in ("line", "arc", "spline") for e in es), "end-point tangency needs lines, arcs or splines")  # types
            _need(all(p in ("start", "end") for p in parts), "end-point tangency names start or end on both entities")  # parts
            _point(es[0], parts[0]), _point(es[1], parts[1])  # valid
        else:  # line to circle or circle to circle
            _need(not all(e.kind == "line" for e in es) and all(e.kind in ("line", "circle", "arc") for e in es), "'tangent' needs a line and a circle/arc, or two circles/arcs (or name the end points of two curves)")  # types
    elif kind == "fixed":  # one entity
        _need(n == 1, "'fixed' needs one entity")  # arity
    elif kind == "midpoint":  # point and line
        _need(n == 2 and _is_linelike(es[1]), "'midpoint' needs a point and a line")  # types
        _point(es[0], parts[0]), _line(es[1], parts[1])  # valid
    elif kind == "concentric":  # two round
        _need(n == 2 and all(e.kind in ("circle", "arc", "ellipse") for e in es), "'concentric' needs two circles, arcs or ellipses")  # types
    elif kind == "symmetric":  # two points and a line
        _need(n == 3 and _is_linelike(es[2]), "'symmetric' needs two points and the mirror line")  # types
        _point(es[0], parts[0]), _point(es[1], parts[1]), _line(es[2], parts[2])  # valid
    elif kind == "pointon":  # point and curve
        _need(n == 2 and (_is_linelike(es[1]) or _is_round(es[1])), "'pointon' needs a point and a line, circle or arc")  # types
        _point(es[0], parts[0])  # valid point
        if _is_linelike(es[1]):  # line
            _line(es[1], parts[1])  # valid
    elif kind == "length":  # size of a line
        _need(n == 1 and _is_linelike(es[0]), "'length' needs a line (or one side of a rectangle)")  # types
        _size(es[0], parts[0])  # valid
    elif kind in ("radius", "diameter"):  # round
        _need(n == 1 and _is_round(es[0]), f"'{kind}' needs a circle or an arc")  # types
    elif kind in ("distance", "hdist", "vdist"):  # two points
        _need(n == 2, f"'{kind}' needs two points")  # arity
        _point(es[0], parts[0]), _point(es[1], parts[1])  # valid
    elif kind in ("major", "minor"):  # ellipse
        _need(n == 1 and es[0].kind == "ellipse", f"'{kind}' needs an ellipse")  # types


# ---- linear algebra -----------------------------------------------------------------
def _solve_linear(a: list[list[float]], b: list[float]) -> list[float]:  # Gaussian elimination with partial pivoting
    n = len(b)  # size
    m = [row[:] + [b[i]] for i, row in enumerate(a)]  # augmented matrix
    for c in range(n):  # each column
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))  # pivot row
        m[c], m[piv] = m[piv], m[c]  # swap
        p = m[c][c]  # pivot
        if abs(p) < 1e-14:  # singular (damping prevents this)
            continue  # skip
        for r in range(c + 1, n):  # eliminate
            f = m[r][c] / p  # factor
            if f:  # something to do
                for k in range(c, n + 1):  # row update
                    m[r][k] -= f * m[c][k]  # subtract
    x = [0.0] * n  # solution
    for r in range(n - 1, -1, -1):  # back substitution
        s = m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))  # rest
        x[r] = s / m[r][r] if abs(m[r][r]) > 1e-14 else 0.0  # unknown
    return x  # solution


def _normalise(jac: list[list[float]], n: int) -> list[list[float]]:  # unit rows, then unit columns (zero stays zero), so one threshold fits every row and column
    rows = []  # result
    for row in jac:  # each row
        nrm = math.sqrt(sum(v * v for v in row))  # length
        rows.append([v / nrm for v in row] if nrm > 1e-9 else [0.0] * n)  # unit or zero
    for j in range(n):  # each column
        nrm = math.sqrt(sum(r[j] * r[j] for r in rows))  # length
        if nrm > 1e-9:  # usable
            for r in rows:  # scale
                r[j] /= nrm  # unit
        else:  # no relation touches it
            for r in rows:  # clear
                r[j] = 0.0  # zero
    return rows  # normalised copy


def _rref(m: list[list[float]], n: int) -> tuple[list[list[float]], list[int]]:  # reduced row echelon form; returns the matrix and the pivot columns
    m = [row[:] for row in m]  # copy
    pivots: list[int] = []  # pivot columns
    rank = 0  # rows used
    for c in range(n):  # each column
        if rank >= len(m):  # no rows left
            break  # done
        piv = max(range(rank, len(m)), key=lambda r: abs(m[r][c]))  # best row
        if abs(m[piv][c]) < 1e-6:  # nothing usable: a free column
            continue  # next
        m[rank], m[piv] = m[piv], m[rank]  # swap
        p = m[rank][c]  # pivot
        m[rank] = [v / p for v in m[rank]]  # scale to one
        for r in range(len(m)):  # clear the column elsewhere
            if r != rank and m[r][c] != 0.0:  # something to remove
                f = m[r][c]  # factor
                m[r] = [m[r][k] - f * m[rank][k] for k in range(n)]  # subtract
        pivots.append(c)  # record
        rank += 1  # next row
    return m, pivots  # result


def _mobile(jn: list[list[float]], n: int) -> tuple[set[int], int]:  # variables that can still move (any null-space vector has a component there), and the rank
    red, pivots = _rref(jn, n)  # echelon form
    free = [c for c in range(n) if c not in set(pivots)]  # free columns
    mobile = set(free)  # free columns move
    for i, pc in enumerate(pivots):  # a pivot variable moves when it depends on a free one
        if any(abs(red[i][f]) > 1e-6 for f in free):  # coupled
            mobile.add(pc)  # moves
    return mobile, len(pivots)  # answer


def _redundant_groups(row_groups: list[list[list[float]]]) -> list[int]:  # indexes of relation groups whose rows add nothing to the earlier ones
    basis: list[list[float]] = []  # orthonormal rows so far
    out = []  # redundant groups
    for gi, rows in enumerate(row_groups):  # each relation in order
        added = 0  # independent rows it brings
        for row in rows:  # each row
            nrm = math.sqrt(sum(v * v for v in row))  # length
            if nrm < 1e-9:  # a row of zeros constrains nothing
                continue  # no contribution
            v = [x / nrm for x in row]  # unit row
            for _ in range(2):  # two passes of Gram-Schmidt for accuracy
                for b in basis:  # remove projections
                    d = sum(v[k] * b[k] for k in range(len(v)))  # dot
                    v = [v[k] - d * b[k] for k in range(len(v))]  # subtract
            rn = math.sqrt(sum(x * x for x in v))  # what is left
            if rn > RANK_TOL:  # independent
                basis.append([x / rn for x in v])  # keep
                added += 1  # count
        if added < len(rows):  # some rows are implied by earlier ones
            out.append(gi)  # flag
    return out  # list


# ---- the solver -----------------------------------------------------------------------
def _clusters(sketch, rels: list[dict]) -> list[tuple[list, list[int]]]:  # groups of entities that share relations: (entities, relation indexes)
    parent = {e.id: e.id for e in sketch.entities}  # union-find

    def find(i):  # root
        while parent[i] != i:  # climb
            parent[i] = parent[parent[i]]  # compress
            i = parent[i]  # next
        return i  # root

    for r in rels:  # join entities of one relation
        ids = r["ents"]  # entities
        for i in ids[1:]:  # each other
            parent[find(i)] = find(ids[0])  # merge
    groups: dict[int, tuple[list, list[int]]] = {}  # root -> (entities, relation indexes)
    for e in sketch.entities:  # each entity
        groups.setdefault(find(e.id), ([], []))[0].append(e)  # add
    for ri, r in enumerate(rels):  # each relation
        groups[find(r["ents"][0])][1].append(ri)  # add to its group
    return [g for g in groups.values() if g[1]]  # only groups with relations


class _Problem:  # one cluster ready to solve
    def __init__(self, ents: list, rels: list[dict], by_id: dict) -> None:  # set up
        self.ents, self.rels, self.by_id = ents, rels, by_id  # data
        self.slots = [(e, k) for e in ents for k in _params(e)]  # unknowns
        self.start = {(e.id, k): _get(e, k) for e, k in self.slots}  # values before solving (for 'fixed')
        self.x0 = [_get(e, k) for e, k in self.slots]  # starting vector
        self.touch: dict[int, list[int]] = {}  # entity id -> relations using it
        for i, r in enumerate(rels):  # each relation
            for eid in set(r["ents"]):  # each entity
                self.touch.setdefault(eid, []).append(i)  # record

    def put(self, x: list[float]) -> None:  # write a vector into the entities
        for (e, k), v in zip(self.slots, x):  # each unknown
            _set(e, k, v)  # set

    def block(self, i: int) -> list[float]:  # residuals of relation i at the current state
        return _rows(self.rels[i], self.by_id, self.start)  # rows

    def all_rows(self, x: list[float]) -> list[list[float]]:  # every relation's rows at a vector
        self.put(x)  # apply
        return [self.block(i) for i in range(len(self.rels))]  # blocks

    def jacobian(self, x: list[float], blocks: list[list[float]], central: bool = False) -> list[list[float]]:  # dense Jacobian (one row per residual)
        offsets, m = [], 0  # first row of each relation
        for b in blocks:  # each block
            offsets.append(m)  # offset
            m += len(b)  # rows
        n = len(x)  # unknowns
        jac = [[0.0] * n for _ in range(m)]  # matrix
        for j, (e, k) in enumerate(self.slots):  # each unknown
            h = 1e-6 * max(1.0, abs(x[j])) if central else 1e-7 * max(1.0, abs(x[j]))  # step
            idx = self.touch.get(e.id, [])  # relations that depend on it
            _set(e, k, x[j] + h)  # forward
            plus = [self.block(i) for i in idx]  # shifted rows
            if central:  # also backward
                _set(e, k, x[j] - h)  # back
                minus = [self.block(i) for i in idx]  # shifted rows
                den = 2 * h  # step span
            else:  # compare with the base
                minus = [blocks[i] for i in idx]  # base rows
                den = h  # step span
            _set(e, k, x[j])  # restore
            for ii, i in enumerate(idx):  # fill the column
                for q in range(len(blocks[i])):  # each row
                    jac[offsets[i] + q][j] = (plus[ii][q] - minus[ii][q]) / den  # derivative
        return jac  # matrix


def _lm(p: _Problem, x_start: list[float], tol: float, max_iter: int) -> tuple[bool, float, int, list[float]]:  # Levenberg-Marquardt from a start; returns (ok, error, iterations, solution)
    x = x_start[:]  # current
    blocks = p.all_rows(x)  # residual blocks
    flat = [v for b in blocks for v in b]  # residual vector
    f = sum(v * v for v in flat)  # squared error
    lam, it, n, stall = 1e-3, 0, len(x), 0  # damping, counter, size, steps that barely helped
    while it < max_iter and math.sqrt(f) > tol:  # until satisfied
        it += 1  # count
        jac = p.jacobian(x, blocks)  # Jacobian
        m = len(flat)  # residual count
        jtj = [[sum(jac[k][i] * jac[k][j] for k in range(m) if jac[k][i] != 0.0 and jac[k][j] != 0.0) for j in range(n)] for i in range(n)]  # normal matrix
        jtr = [sum(jac[k][i] * flat[k] for k in range(m)) for i in range(n)]  # gradient
        improved = False  # step accepted?
        for _ in range(14):  # raise damping until the step helps
            damped = [[jtj[i][j] + (lam if i == j else 0.0) for j in range(n)] for i in range(n)]  # add damping
            dx = _solve_linear(damped, [-v for v in jtr])  # step
            xn = [x[i] + dx[i] for i in range(n)]  # candidate
            nb = p.all_rows(xn)  # its residuals
            nflat = [v for b in nb for v in b]  # vector
            fn = sum(v * v for v in nflat)  # squared error
            if fn == fn and fn < f:  # better (and not NaN)
                stall = stall + 1 if f - fn < 1e-7 * f else 0  # creeping progress counts as a stall
                x, blocks, flat, f, improved = xn, nb, nflat, fn, True  # accept
                lam = max(lam / 5, 1e-12)  # relax damping
                break  # next iteration
            lam *= 10  # try more damping
        if not improved or stall >= 5:  # stuck, or only creeping (a conflicting system never reaches zero)
            break  # give up
    p.put(x)  # leave the best state in the entities
    return math.sqrt(f) <= ACCEPT_ERR, math.sqrt(f), it, x  # result


def _jitter(x: list[float], seed: int, size: float) -> list[float]:  # deterministic small nudge of a start vector
    out, s = [], 12345 + 7919 * seed  # generator state
    for v in x:  # each unknown
        s = (1103515245 * s + 12345) % 2147483648  # linear congruential step
        out.append(v + (s / 2147483648.0 - 0.5) * 2 * size)  # shifted
    return out  # nudged


def _solve_problem(p: _Problem, tol: float, max_iter: int, retries: int = 3) -> tuple[bool, float, int]:  # solve one cluster, retrying from nudged starts
    ok, err, its, x = _lm(p, p.x0, tol, max_iter)  # first try
    total = its  # steps so far
    if any(r.get("weight", 1.0) < 1.0 for r in p.rels):  # a soft pull (dragging) never reaches zero error: the compromise is the answer
        return True, err, total  # accept
    best = (err, x)  # best attempt
    attempt = 0  # retries
    while not ok and attempt < retries:  # retry from a nudged start
        attempt += 1  # count
        scale = 0.02 * (1.0 + max((abs(v) for v in p.x0), default=0.0) / 50.0)  # nudge size grows with the sketch
        ok, err, its, x = _lm(p, _jitter(p.x0, attempt, scale), tol, max_iter)  # try again
        total += its  # steps
        if err < best[0]:  # better
            best = (err, x)  # keep
    if ok:  # solved
        return True, err, total  # done
    p.put(p.x0)  # nothing worked: leave the drawing as it was
    return False, best[0], total  # failed


def _find_conflicts(p: _Problem, tol: float, max_iter: int) -> list[int]:  # relations (indexes in the cluster) whose removal makes the rest solvable
    candidates = range(len(p.rels)) if len(p.rels) <= MAX_TRIALS else range(len(p.rels) - 12, len(p.rels))  # a big group: only the twelve newest relations are tried (the one just added is last)
    found = []  # culprits
    for skip in candidates:  # leave one out
        sub = _Problem(p.ents, [r for i, r in enumerate(p.rels) if i != skip], p.by_id)  # smaller problem
        sub.start = p.start  # same reference for 'fixed'
        if not sub.rels:  # nothing left
            continue  # skip
        ok, _err, _it = _solve_problem(sub, tol, max_iter, retries=1)  # try (one nudged retry)
        p.put(p.x0)  # back to the start
        if ok:  # this relation is part of the conflict
            found.append(skip)  # record
    return found or list(candidates)  # all candidates when no single one explains it


def solve(sketch, rels: list[dict] | None = None, tol: float = 1e-8, max_iter: int = 200, fixed_ref: dict | None = None) -> SolveResult:  # move the entities until every relation holds, then analyse
    rels = sketch.relations if rels is None else rels  # constraints
    _check(sketch, rels)  # validate
    by_id = {e.id: e for e in sketch.entities}  # lookup
    state: dict[int, str] = {e.id: "under" for e in sketch.entities}  # per entity
    saved = [(e, [(k, _get(e, k)) for k in _params(e)]) for e in sketch.entities]  # every number, to restore on failure
    total_dof, iterations, worst, redundant_all = 0, 0, 0.0, []  # totals
    clusters = _clusters(sketch, rels)  # groups
    in_cluster = {e.id for ents, _ in clusters for e in ents}  # entities with relations
    for e in sketch.entities:  # entities nobody constrains are completely free
        if e.id not in in_cluster:  # alone
            total_dof += len(_params(e))  # all numbers free
    has_pins = any(r["kind"] == "pin" for r in rels)  # dragging: skip the analysis
    for ents, idx in clusters:  # each group
        p = _Problem(ents, [rels[i] for i in idx], by_id)  # problem
        if fixed_ref:  # 'fixed' keeps the numbers it had before a drag started
            p.start.update({k: v for k, v in fixed_ref.items() if k in p.start})  # reference values
        ok, err, its = _solve_problem(p, tol, max_iter)  # solve
        iterations += its  # count
        worst = max(worst, err)  # worst error
        if not ok:  # failed: name the culprits, restore the drawing
            culprits = [idx[i] for i in _find_conflicts(p, tol, max_iter)]  # relation indexes
            for e, vals in saved:  # restore every number
                for k, v in vals:  # each
                    _set(e, k, v)  # put back
            names = "; ".join(describe(sketch, rels[i]) for i in culprits if rels[i]["kind"] != "pin")  # readable list
            for i in culprits:  # mark entities
                for eid in rels[i]["ents"]:  # each
                    state[eid] = "conflict"  # red
            return SolveResult(False, err, iterations, 0, f"These relations cannot all be satisfied (error {err:.4g} mm left): {names}. Remove or change one of them.", "conflict", state, [i for i in culprits if rels[i]["kind"] != "pin"], [])  # failure
        if has_pins:  # dragging needs no analysis
            continue  # next group
        blocks = p.all_rows([_get(e, k) for e, k in p.slots])  # residual blocks at the solution
        jac = p.jacobian([_get(e, k) for e, k in p.slots], blocks, central=True)  # accurate Jacobian
        p.put([_get(e, k) for e, k in p.slots])  # keep the solution in the entities
        n = len(p.slots)  # unknowns
        jn = _normalise(jac, n)  # normalised
        mobile, rank = _mobile(jn, n) if jn else (set(range(n)), 0)  # what can still move
        total_dof += n - rank  # freedom left
        moving = {p.slots[j][0].id for j in mobile}  # entities with a movable number
        for e in ents:  # classify
            state[e.id] = "under" if e.id in moving else "fully"  # state
        row_groups, pos = [], 0  # rows per relation
        for b in blocks:  # each relation
            row_groups.append(jn_rows(jac, pos, len(b)))  # its rows
            pos += len(b)  # next
        for gi in _redundant_groups(row_groups):  # flag relations that add nothing
            redundant_all.append(idx[gi])  # index in the full list
            for eid in rels[idx[gi]]["ents"]:  # mark entities
                state[eid] = "over"  # redundant
    for e in sketch.entities:  # entities that are not in any group and have no numbers count as fully defined
        if not _params(e):  # nothing to solve
            state[e.id] = "fully"  # trivial
    if has_pins:  # drag result
        return SolveResult(True, worst, iterations, 0, f"Dragged in {iterations} step(s)", "under", state)  # done
    status = "over" if redundant_all else "fully" if total_dof == 0 else "under"  # overall state
    text = {"fully": "fully defined", "under": f"under-defined, {total_dof} degree(s) of freedom left", "over": "over-defined (redundant relations: " + "; ".join(describe(sketch, rels[i]) for i in redundant_all) + ")"}[status]  # wording
    return SolveResult(True, worst, iterations, total_dof, f"Solved in {iterations} step(s); {total_dof} degree(s) of freedom left; {text}", status, state, [], redundant_all)  # success


def jn_rows(jac: list[list[float]], start: int, count: int) -> list[list[float]]:  # a slice of Jacobian rows
    return [jac[start + q] for q in range(count)]  # rows


# ---- dragging -----------------------------------------------------------------------
def _body_points(e) -> list[str]:  # points that define where an entity sits
    if e.kind == "line":  # line
        return ["start", "end"]  # both ends
    if e.kind in ("circle", "ellipse"):  # centre
        return ["centre"]  # centre
    if e.kind == "arc":  # arc
        return ["centre", "start", "end"]  # centre and ends
    if e.kind == "rect":  # two opposite corners
        return ["c0", "c2"]  # corners
    return [f"p{i}" for i in range(len(e.pts))]  # every fit point


def drag(sketch, ent, part: str | None, x: float, y: float, dx: float = 0.0, dy: float = 0.0) -> SolveResult:  # move a point (part given: pulled to x, y) or the whole entity (part None: shifted by dx, dy) and let the solver move the rest
    if part is not None:  # one point goes to the target
        targets = [(part, (x, y))]  # pin
    else:  # translate the entity
        targets = [(p, (_point(ent, p)[0] + dx, _point(ent, p)[1] + dy)) for p in _body_points(ent)]  # every defining point shifted
    saved = [(e, [(k, _get(e, k)) for k in _params(e)]) for e in sketch.entities]  # to restore
    ref = {(e.id, k): v for e, vals in saved for k, v in vals}  # what 'fixed' means during the whole drag

    def restore() -> None:  # undo every change
        for e, vals in saved:  # each entity
            for k, v in vals:  # each number
                _set(e, k, v)  # put back

    for weight in (1.0, 0.02):  # hard pull first; then a soft pull that slides along the constraints
        pins = [{"kind": "pin", "ents": [ent.id], "pts": [p], "value": list(t), "weight": weight} for p, t in targets]  # pull rows
        res = solve(sketch, list(sketch.relations) + pins, fixed_ref=ref)  # solve with the pull
        if res.ok and weight == 1.0:  # followed exactly
            return SolveResult(True, res.residual, res.iterations, 0, "Moved", "under", res.entity_state)  # done
        if res.ok:  # soft pull: polish so every relation holds exactly
            polish = solve(sketch, fixed_ref=ref) if sketch.relations else res  # without the pull
            if polish.ok:  # consistent
                return SolveResult(True, polish.residual, polish.iterations, polish.dof, "Moved as far as the relations allow", polish.status, polish.entity_state)  # done
        restore()  # try the next way
    restore()  # nothing worked
    return SolveResult(False, 0.0, 0, 0, "The relations do not let this move", "conflict", {})  # refused
