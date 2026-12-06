"""Sketch fillet and chamfer between any two of line, arc and circle (the two-line case stays in sketch_shapes).

Fillet geometry (hand-checked in tests/test_sketch_fix3.py): the centre F of a fillet circle of radius r that touches two curves lies on an offset of each curve.
  - a line: the two parallels at distance r;
  - a circle or arc of radius R and centre C: the concentric circles of radius R + r (fillet outside it) and |R - r| (fillet inside it, or the circle inside the fillet when r > R).
Every intersection of an offset of curve 1 with an offset of curve 2 is a candidate centre. The tangent point on a line is the foot of F; on a circle it is C + R * (F - C)/|F - C| (or the opposite direction when the circle lies inside the fillet circle). The candidate whose tangent points lie on the curves (within the segment or the sweep) and are nearest to the two picked points is used, so the picks choose the quadrant and the part of each curve that is kept.
Each curve is then shortened so that its kept part, the one holding the pick, ends at the tangent point. A circle becomes an arc (same entity, so its relations stay): it is cut at the tangent point and at its crossing X with the other curve that is nearest to it, and the piece that holds the pick is kept.
Chamfer: the cut point on each curve is the point at straight-line distance d from the corner (the crossing nearest to the picks), on the side of the pick; a line joins the two cut points.
Limits: splines, ellipses and rectangles are not accepted (explode a rectangle first); the fillet arc is the shorter of the two arcs between the tangent points; the dimensions that depend on a shortened length (length) and relations naming a moved end point are dropped and counted in the message returned by `last_note`.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from . import sketch_geom as _geom  # arcs and helpers

CURVES = ("line", "arc", "circle")  # what the corner tools accept
TOL = 1e-7  # parameter tolerance


def _unit(x: float, y: float) -> tuple[float, float]:  # unit vector
    n = math.hypot(x, y) or 1.0  # length
    return x / n, y / n  # unit


def _line_geom(e) -> tuple[tuple[float, float], tuple[float, float]]:  # point and unit direction of a line entity
    return (e.a, e.b), _unit(e.c - e.a, e.d - e.b)  # data


def _line_line(p1, u1, p2, u2) -> list[tuple[float, float]]:  # intersection of two infinite lines
    den = u1[0] * u2[1] - u1[1] * u2[0]  # cross product
    if abs(den) < 1e-12:  # parallel
        return []  # none
    t = ((p2[0] - p1[0]) * u2[1] - (p2[1] - p1[1]) * u2[0]) / den  # distance along line 1
    return [(p1[0] + t * u1[0], p1[1] + t * u1[1])]  # point


def _line_circle(p, u, c, r) -> list[tuple[float, float]]:  # intersections of an infinite line and a circle
    fx, fy = p[0] - c[0], p[1] - c[1]  # line start relative to the centre
    b = fx * u[0] + fy * u[1]  # projection
    disc = b * b - (fx * fx + fy * fy - r * r)  # quarter discriminant
    if disc < -1e-12:  # miss
        return []  # none
    root = math.sqrt(max(0.0, disc))  # root
    return [(p[0] + (-b + s * root) * u[0], p[1] + (-b + s * root) * u[1]) for s in ((1, -1) if root > 1e-12 else (1,))]  # points


def _circle_circle(c1, r1, c2, r2) -> list[tuple[float, float]]:  # intersections of two circles
    d = math.hypot(c2[0] - c1[0], c2[1] - c1[1])  # centre distance
    if d < 1e-12 or d > r1 + r2 + 1e-9 or d < abs(r1 - r2) - 1e-9:  # concentric or apart
        return []  # none
    a = (r1 * r1 - r2 * r2 + d * d) / (2 * d)  # distance to the chord along the centre line
    h = math.sqrt(max(0.0, r1 * r1 - a * a))  # half chord
    ux, uy = (c2[0] - c1[0]) / d, (c2[1] - c1[1]) / d  # direction
    mx, my = c1[0] + a * ux, c1[1] + a * uy  # chord middle
    pts = [(mx - h * uy, my + h * ux), (mx + h * uy, my - h * ux)]  # both crossings
    return pts if h > 1e-9 else pts[:1]  # one when tangent


def _curve_param(e, pt) -> float:  # position of a point along a curve: line fraction 0..1, arc or circle degrees from the start
    if e.kind == "line":  # line
        dx, dy = e.c - e.a, e.d - e.b  # direction
        return ((pt[0] - e.a) * dx + (pt[1] - e.b) * dy) / (dx * dx + dy * dy)  # fraction
    ang = math.degrees(math.atan2(pt[1] - e.b, pt[0] - e.a))  # angle
    return (ang - (e.d if e.kind == "arc" else 0.0)) % 360.0  # from the start


def _on_curve(e, pt) -> bool:  # a point of the curve's carrier lies on the entity itself
    if e.kind == "circle":  # whole circle
        return True  # always
    t = _curve_param(e, pt)  # position
    if e.kind == "line":  # segment
        return -1e-9 <= t <= 1 + 1e-9  # within it
    return t <= _geom.arc_sweep(e) + 1e-7  # within the sweep


def _offsets(e, r: float) -> list[tuple]:  # carriers of the fillet centre: ("line", point, direction) or ("circ", centre, radius)
    if e.kind == "line":  # two parallels
        p, u = _line_geom(e)  # line
        n = (-u[1], u[0])  # left normal
        return [("line", (p[0] + s * r * n[0], p[1] + s * r * n[1]), u) for s in (1, -1)]  # both sides
    radii = {e.c + r}  # outside
    radii.add(abs(e.c - r))  # inside (or the circle inside the fillet circle)
    return [("circ", (e.a, e.b), rr) for rr in sorted(radii) if rr > 1e-12]  # concentric circles


def _meet(o1: tuple, o2: tuple) -> list[tuple[float, float]]:  # intersections of two carriers
    if o1[0] == "line" and o2[0] == "line":  # two parallels
        return _line_line(o1[1], o1[2], o2[1], o2[2])  # point
    if o1[0] == "line":  # line and circle
        return _line_circle(o1[1], o1[2], o2[1], o2[2])  # points
    if o2[0] == "line":  # circle and line
        return _line_circle(o2[1], o2[2], o1[1], o1[2])  # points
    return _circle_circle(o1[1], o1[2], o2[1], o2[2])  # two circles


def _tangent_point(e, f, r: float) -> tuple[float, float]:  # where a fillet circle of radius r centred at f touches a curve
    if e.kind == "line":  # foot of the centre
        p, u = _line_geom(e)  # line
        t = (f[0] - p[0]) * u[0] + (f[1] - p[1]) * u[1]  # along the line
        return (p[0] + t * u[0], p[1] + t * u[1])  # foot
    c, big = (e.a, e.b), e.c  # circle
    d = math.hypot(f[0] - c[0], f[1] - c[1])  # centre distance
    ux, uy = _unit(f[0] - c[0], f[1] - c[1])  # direction from the circle centre to f
    if abs(d - (big - r)) < 1e-7 and r > big:  # the circle lies inside the fillet circle: touch on the far side
        ux, uy = -ux, -uy  # opposite
    return (c[0] + big * ux, c[1] + big * uy)  # tangent point


def default_pick(e, other) -> tuple[float, float]:  # a pick when none is given: a line's middle, an arc's middle, a circle's point farthest from the other curve
    if e.kind == "line":  # middle
        return ((e.a + e.c) / 2, (e.b + e.d) / 2)  # point
    if e.kind == "arc":  # middle of the sweep
        return _geom.arc_point(e, e.d + _geom.arc_sweep(e) / 2)  # point
    ox, oy = (other.a, other.b) if other.kind != "line" else ((other.a + other.c) / 2, (other.b + other.d) / 2)  # where the other curve is
    ux, uy = _unit(e.a - ox, e.b - oy) if math.hypot(e.a - ox, e.b - oy) > 1e-9 else (1.0, 0.0)  # away from it
    return (e.a + e.c * ux, e.b + e.c * uy)  # far point


def _check_curves(l1, l2) -> None:  # accepted entities
    for e in (l1, l2):  # each
        if e.kind not in CURVES:  # no
            raise ValueError(f"Sketch fillet and chamfer work on lines, arcs and circles, not on a {e.kind}")  # clear error
    if l1 is l2:  # same
        raise ValueError("Pick two different entities")  # clear error


class _Snapshot:  # everything a corner tool may change, to undo on failure
    def __init__(self, sketch, ents) -> None:  # record
        self.sketch = sketch  # the sketch
        self.ents = [(e, e.kind, e.a, e.b, e.c, e.d, e.e) for e in ents]  # numbers
        self.relations = list(sketch.relations)  # relations
        self.entities = list(sketch.entities)  # entity list
        self.next_id = sketch.next_id  # counter
        self.lengths = {r["ents"][0]: r["value"] for r in sketch.relations if r["kind"] == "length" and len(r["ents"]) == 1}  # length dimension values

    def restore(self) -> None:  # undo
        for e, kind, a, b, c, d, ee in self.ents:  # each entity
            e.kind, e.a, e.b, e.c, e.d, e.e = kind, a, b, c, d, ee  # numbers back
        self.sketch.relations = self.relations  # relations
        self.sketch.entities = self.entities  # entities
        self.sketch.next_id = self.next_id  # counter
        for e, *_rest in self.ents:  # length dimensions that followed a shortened line go back
            if e.kind == "line":  # lines only
                for r in self.relations:  # each relation
                    if r["kind"] == "length" and r["ents"] == [e.id] and not (r.get("pts") or [""])[0]:  # its length dimension
                        r["value"] = self.lengths.get(e.id, r["value"])  # old value


def _drop_end_relations(sketch, ent, part: str) -> int:  # forget relations that no longer hold once an end of an entity moved; returns how many
    def gone(r) -> bool:  # does it stop holding?
        if ent.id not in r["ents"]:  # not about this entity
            return False  # stays
        parts = list(r.get("pts") or []) + [""] * (len(r["ents"]) - len(r.get("pts") or []))  # parts
        for eid, p in zip(r["ents"], parts):  # each reference
            if eid == ent.id and p in (part, "mid"):  # names the moved end or the middle
                return True  # gone
        if ent.kind == "line" and r["kind"] in ("fixed", "equal"):  # its length changed (a length dimension stays, at the new length: see refresh_lengths)
            return True  # gone
        return r["kind"] == "fixed" and r["ents"] == [ent.id]  # numbers changed

    before = len(sketch.relations)  # count
    sketch.relations = [r for r in sketch.relations if not gone(r)]  # keep the rest
    return before - len(sketch.relations)  # dropped


def _shorten(sketch, e, t_pt, pick, x_pt) -> tuple[str, int]:  # cut a curve at the tangent or cut point so the part holding the pick stays; returns (which end of the entity is the new point, relations dropped)
    if e.kind == "line":  # line
        tt, tp = _curve_param(e, t_pt), _curve_param(e, pick)  # positions
        if not (TOL < tt < 1 - TOL):  # outside the line
            raise ValueError(f"Line {e.id} is too short: the tangent point lies outside it")  # clear error
        part = "end" if tp < tt else "start"  # the end on the far side of the pick moves
        dropped = _drop_end_relations(sketch, e, part)  # relations that no longer hold
        if part == "end":  # move the end
            e.c, e.d = t_pt  # point
        else:  # move the start
            e.a, e.b = t_pt  # point
        _geom.refresh_lengths(sketch, e)  # length dimensions follow
        return part, dropped  # result
    ang_t = math.degrees(math.atan2(t_pt[1] - e.b, t_pt[0] - e.a)) % 360.0  # angle of the cut point
    if e.kind == "arc":  # arc
        sweep = _geom.arc_sweep(e)  # sweep
        st = (ang_t - e.d) % 360.0  # cut position
        sp = (math.degrees(math.atan2(pick[1] - e.b, pick[0] - e.a)) - e.d) % 360.0  # pick position
        if sp > sweep:  # pick beyond an end: nearer end
            sp = 0.0 if (360.0 - sp) < (sp - sweep) else sweep  # nearer
        if not (1e-7 < st < sweep - 1e-7):  # outside the arc
            raise ValueError(f"Arc {e.id} is too short: the tangent point lies outside it")  # clear error
        part = "end" if sp < st else "start"  # the far end moves
        dropped = _drop_end_relations(sketch, e, part)  # relations
        if part == "end":  # new end
            e.e = ang_t  # angle
        else:  # new start
            e.d = ang_t  # angle
        return part, dropped  # result
    # circle: becomes an arc between the cut point and its crossing X with the other curve
    if x_pt is None:  # no crossing
        raise ValueError("A circle can only be filleted or chamfered where it crosses the other curve")  # clear error
    ang_x = math.degrees(math.atan2(x_pt[1] - e.b, x_pt[0] - e.a)) % 360.0  # angle of the crossing
    ang_p = math.degrees(math.atan2(pick[1] - e.b, pick[0] - e.a)) % 360.0  # pick angle
    if (ang_p - ang_t) % 360.0 <= (ang_x - ang_t) % 360.0:  # the pick lies on the way from the cut point to the crossing
        e.kind, e.d, e.e, part = "arc", ang_t, ang_x, "start"  # cut point is the start
    else:  # the other way round
        e.kind, e.d, e.e, part = "arc", ang_x, ang_t, "end"  # cut point is the end
    return part, 0  # result


def _corner_candidates(e1, e2) -> list[tuple[float, float]]:  # crossings of two curves that lie on both entities
    g = []  # carriers
    for e in (e1, e2):  # each
        g.append(("line", *_line_geom(e)) if e.kind == "line" else ("circ", (e.a, e.b), e.c))  # carrier
    return [q for q in _meet(g[0], g[1]) if _on_curve(e1, q) and _on_curve(e2, q)]  # on both


def fillet_curves(sketch, e1, e2, radius: float, picks=None):  # round the corner between two of line, arc, circle; returns the fillet arc
    if radius <= 0:  # nonsense
        raise ValueError("The fillet radius must be greater than zero")  # clear error
    _check_curves(e1, e2)  # accepted
    p1 = picks[0] if picks else default_pick(e1, e2)  # kept part of curve 1
    p2 = picks[1] if picks else default_pick(e2, e1)  # kept part of curve 2
    best = None  # (score, F, T1, T2)
    for o1 in _offsets(e1, radius):  # each carrier of the centre for curve 1
        for o2 in _offsets(e2, radius):  # and curve 2
            for f in _meet(o1, o2):  # candidate centres
                t1, t2 = _tangent_point(e1, f, radius), _tangent_point(e2, f, radius)  # tangent points
                if not (_on_curve(e1, t1) and _on_curve(e2, t2)):  # off the entities
                    continue  # reject
                score = math.hypot(t1[0] - p1[0], t1[1] - p1[1]) + math.hypot(t2[0] - p2[0], t2[1] - p2[1])  # nearness to the picks
                if best is None or score < best[0]:  # better
                    best = (score, f, t1, t2)  # keep
    if best is None:  # nothing fits
        raise ValueError(f"No fillet of radius {radius:g} mm fits between these two curves (try a smaller radius, or pick curves that cross)")  # clear error
    _s, f, t1, t2 = best  # winner
    x1 = x2 = None  # crossings for circles
    cands = _corner_candidates(e1, e2) if "circle" in (e1.kind, e2.kind) else []  # crossings
    if "circle" in (e1.kind, e2.kind) and not cands:  # circle with no crossing
        raise ValueError("A circle can only be filleted where it crosses the other curve")  # clear error
    if e1.kind == "circle":  # crossing nearest the tangent point
        x1 = min(cands, key=lambda q: math.hypot(q[0] - t1[0], q[1] - t1[1]))  # nearest
    if e2.kind == "circle":  # likewise
        x2 = min(cands, key=lambda q: math.hypot(q[0] - t2[0], q[1] - t2[1]))  # nearest
    snap = _Snapshot(sketch, [e1, e2])  # to undo
    dropped = 0  # relations lost
    try:  # work
        part1, d1 = _shorten(sketch, e1, t1, p1, x1)  # cut curve 1
        part2, d2 = _shorten(sketch, e2, t2, p2, x2)  # cut curve 2
        dropped = d1 + d2  # count
        a1 = math.degrees(math.atan2(t1[1] - f[1], t1[0] - f[0])) % 360.0  # angle of tangent point 1
        a2 = math.degrees(math.atan2(t2[1] - f[1], t2[0] - f[0])) % 360.0  # and 2
        if (a2 - a1) % 360.0 <= 180.0:  # shorter way is anticlockwise from 1 to 2
            arc, parts = sketch.add_arc(f[0], f[1], radius, a1, a2), ("start", "end")  # arc and which end meets which curve
        else:  # anticlockwise from 2 to 1
            arc, parts = sketch.add_arc(f[0], f[1], radius, a2, a1), ("end", "start")  # arc
        for e, part, apart in ((e1, part1, parts[0]), (e2, part2, parts[1])):  # smooth joins
            sketch.relations.append({"kind": "tangent", "ents": [e.id, arc.id], "pts": [part, apart]})  # record
        res = sketch.solve()  # the relations must hold
        if not res.ok:  # should not happen
            raise ValueError(res.message)  # report
    except ValueError:  # undo everything
        snap.restore()  # back
        raise  # report
    sketch.last_note = f"{dropped} relation(s) on the shortened curves were dropped" if dropped else ""  # tell the caller
    return arc  # the fillet arc


def chamfer_curves(sketch, e1, e2, d1: float, d2: float | None = None, picks=None):  # cut the corner between two of line, arc, circle with a straight line; returns the new line
    d2 = d1 if d2 is None else d2  # equal legs by default
    if d1 <= 0 or d2 <= 0:  # nonsense
        raise ValueError("The chamfer distances must be greater than zero")  # clear error
    _check_curves(e1, e2)  # accepted
    p1 = picks[0] if picks else default_pick(e1, e2)  # kept part of curve 1
    p2 = picks[1] if picks else default_pick(e2, e1)  # kept part of curve 2
    xs = _corner_candidates(e1, e2)  # corners
    if not xs:  # no crossing
        raise ValueError("The two curves do not cross, so there is no corner to cut")  # clear error
    mid = ((p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2)  # between the picks
    x = min(xs, key=lambda q: math.hypot(q[0] - mid[0], q[1] - mid[1]))  # the corner nearest the picks

    def cut_point(e, d: float, pick) -> tuple[float, float]:  # point of the curve at straight distance d from the corner, on the pick's side
        if e.kind == "line":  # line
            carrier = ("line", *_line_geom(e))  # carrier
        else:  # round
            carrier = ("circ", (e.a, e.b), e.c)  # carrier
        pts = _meet(carrier, ("circ", x, d))  # points at distance d from the corner
        pts = [q for q in pts if _on_curve(e, q)]  # on the entity
        if not pts:  # none
            raise ValueError(f"The chamfer distance {d:g} mm does not fit on the curve")  # clear error
        return min(pts, key=lambda q: math.hypot(q[0] - pick[0], q[1] - pick[1]))  # the one on the pick's side

    t1, t2 = cut_point(e1, d1, p1), cut_point(e2, d2, p2)  # cut points
    x1 = x2 = None  # crossings for circles
    if e1.kind == "circle":  # circle: cut at the point and at the corner
        x1 = x  # corner
    if e2.kind == "circle":  # likewise
        x2 = x  # corner
    snap = _Snapshot(sketch, [e1, e2])  # to undo
    try:  # work
        part1, dr1 = _shorten(sketch, e1, t1, p1, x1)  # cut curve 1
        part2, dr2 = _shorten(sketch, e2, t2, p2, x2)  # cut curve 2
        cut = sketch.add("line", *t1, *t2)  # the chamfer line
        sketch.relations.append({"kind": "coincident", "ents": [e1.id, cut.id], "pts": [part1, "start"]})  # joined to curve 1
        sketch.relations.append({"kind": "coincident", "ents": [e2.id, cut.id], "pts": [part2, "end"]})  # joined to curve 2
        res = sketch.solve()  # the relations must hold
        if not res.ok:  # should not happen
            raise ValueError(res.message)  # report
    except ValueError:  # undo
        snap.restore()  # back
        raise  # report
    sketch.last_note = f"{dr1 + dr2} relation(s) on the shortened curves were dropped" if dr1 + dr2 else ""  # tell the caller
    return cut  # the chamfer line
