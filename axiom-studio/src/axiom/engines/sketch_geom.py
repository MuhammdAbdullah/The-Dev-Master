"""Geometry helpers for the Axiom sketcher: arcs, fit-point splines, edge chains (closed loops), intersections, trim, extend, offset and mirror. Pure Python, no CAD kernel needed.

Conventions: an arc entity stores its centre in (a, b), its radius in c, and its start and end angles in degrees in d and e. It runs anticlockwise from d to e. A spline stores its fit points in `pts`.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

SNAP_MM = 0.5  # end points closer than this are treated as the same point
ARC_FULL_SEGMENTS = 128  # a full circle would be sampled with this many chords (area error of a polygon: 0.04 %)
SPLINE_SAMPLES = 24  # samples per spline span
ELLIPSE_SEGMENTS = 96  # an ellipse is meshed with this many chords (area error 0.07 %)
EPS = 1e-9  # numeric tolerance


# ---- rectangles (axis-aligned, or turned by `e` degrees about the corner (a, b) when `rotatable`) -----
def rect_corners(e) -> list[tuple[float, float]]:  # corners c0 (origin), c1 (along the width), c2 (opposite), c3 (along the height)
    ang = math.radians(e.e) if getattr(e, "rotatable", False) else 0.0  # turn
    ux, uy = math.cos(ang), math.sin(ang)  # width direction
    c0 = (e.a, e.b)  # origin
    c1 = (e.a + e.c * ux, e.b + e.c * uy)  # along the width
    c3 = (e.a - e.d * uy, e.b + e.d * ux)  # along the height (turned 90 degrees anticlockwise)
    c2 = (c1[0] + c3[0] - c0[0], c1[1] + c3[1] - c0[1])  # opposite corner
    return [c0, c1, c2, c3]  # corners


# ---- arcs ---------------------------------------------------------------------------
def arc_sweep(e) -> float:  # anticlockwise sweep in degrees, (0, 360]
    s = (e.e - e.d) % 360.0  # raw sweep
    return s if s > 1e-9 else 360.0  # equal angles mean a full circle


def arc_point(e, deg: float) -> tuple[float, float]:  # point on an arc's circle at an angle
    t = math.radians(deg)  # radians
    return (e.a + e.c * math.cos(t), e.b + e.c * math.sin(t))  # point


def arc_from_three_points(p1, p2, p3) -> tuple[float, float, float, float, float]:  # circle through three points -> centre x, y, radius, start deg, end deg (the arc passes through p2)
    ax, ay = p1  # first
    bx, by = p2  # middle
    cx, cy = p3  # last
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))  # determinant
    if abs(d) < 1e-12:  # collinear
        raise ValueError("The three points lie on one line, so no arc passes through them")  # clear error
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d  # centre x
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d  # centre y
    r = math.hypot(ax - ux, ay - uy)  # radius
    a1 = math.degrees(math.atan2(ay - uy, ax - ux)) % 360  # angle of the first point
    a2 = math.degrees(math.atan2(by - uy, bx - ux)) % 360  # middle
    a3 = math.degrees(math.atan2(cy - uy, cx - ux)) % 360  # last
    if (a2 - a1) % 360 < (a3 - a1) % 360:  # middle lies between first and last going anticlockwise
        return ux, uy, r, a1, a3  # first -> last anticlockwise
    return ux, uy, r, a3, a1  # otherwise the arc runs the other way: last -> first


def arc_from_centre_ends(cx, cy, p_start, p_end) -> tuple[float, float, float, float, float]:  # centre, start point, and a point giving the end angle (anticlockwise)
    r = math.hypot(p_start[0] - cx, p_start[1] - cy)  # radius from the start point
    if r < 1e-9:  # degenerate
        raise ValueError("The arc radius must be greater than zero")  # clear error
    a1 = math.degrees(math.atan2(p_start[1] - cy, p_start[0] - cx)) % 360  # start angle
    a2 = math.degrees(math.atan2(p_end[1] - cy, p_end[0] - cx)) % 360  # end angle
    return cx, cy, r, a1, a2  # arc


# ---- splines ------------------------------------------------------------------------
def _chord_params(p: list) -> list[float]:  # chord-length parameter of every fit point (the parametrisation OpenCASCADE's interpolation uses)
    t = [0.0]  # first point
    for i in range(1, len(p)):  # each next point
        t.append(t[-1] + max(1e-9, math.hypot(p[i][0] - p[i - 1][0], p[i][1] - p[i - 1][1])))  # add the chord
    return t  # parameters


def _lagrange_node_derivative(ts: list[float], ys: list[float], k: int) -> float:  # slope at node k of the polynomial through all (ts, ys)
    tk = ts[k]  # the node
    d = sum(1.0 / (tk - ts[m]) for m in range(len(ts)) if m != k) * ys[k]  # own term
    for j in range(len(ts)):  # other terms
        if j == k:  # own term done
            continue  # skip
        w = 1.0 / (ts[j] - tk)  # factor
        for m in range(len(ts)):  # product over the rest
            if m not in (j, k):  # not these two
                w *= (tk - ts[m]) / (ts[j] - ts[m])  # factor
        d += w * ys[j]  # add
    return d  # slope


def _lagrange(ts: list[float], ys: list[float], s: float, deriv: bool) -> float:  # value or slope of the polynomial through all (ts, ys)
    total = 0.0  # sum
    for j in range(len(ts)):  # each basis polynomial
        others = [m for m in range(len(ts)) if m != j]  # other nodes
        den = 1.0  # denominator
        for m in others:  # product
            den *= ts[j] - ts[m]  # factor
        if not deriv:  # value
            val = 1.0  # numerator
            for m in others:  # product
                val *= s - ts[m]  # factor
        else:  # slope: sum over the omitted factor
            val = 0.0  # numerator derivative
            for skip in others:  # leave one factor out
                term = 1.0  # product
                for m in others:  # other factors
                    if m != skip:  # not the skipped one
                        term *= s - ts[m]  # factor
                val += term  # add
        total += ys[j] * val / den  # basis times value
    return total  # result


class SplineCurve:
    """The one fit-point spline used everywhere (sketch canvas, mesh extrude, solver) and the same curve OpenCASCADE builds in the features.

    Two points: a straight segment. Three: the parabola through them. Four or more: a C2 cubic spline with a knot at every fit point, chord-length parametrisation, and the end slopes taken from the cubic through the first (last) four points. This is what GeomAPI_Interpolate produces without tangent constraints; a test compares the two."""  # class purpose

    def __init__(self, pts: list) -> None:  # build from fit points
        self.p = [(float(q[0]), float(q[1])) for q in pts]  # points
        self.n = len(self.p)  # count
        self.t = _chord_params(self.p) if self.n >= 2 else [0.0]  # parameters
        self.m: list[list[float]] = []  # second derivatives per coordinate (cubic case)
        if self.n >= 4:  # clamped cubic spline
            h = [self.t[i + 1] - self.t[i] for i in range(self.n - 1)]  # spans
            for k in (0, 1):  # x then y
                y = [q[k] for q in self.p]  # values
                m0 = _lagrange_node_derivative(self.t[:4], y[:4], 0)  # start slope
                m1 = _lagrange_node_derivative(self.t[-4:], y[-4:], 3)  # end slope
                lo = [0.0] * self.n  # sub-diagonal
                di = [0.0] * self.n  # diagonal
                up = [0.0] * self.n  # super-diagonal
                rhs = [0.0] * self.n  # right-hand side
                di[0], up[0], rhs[0] = 2 * h[0], h[0], 6 * ((y[1] - y[0]) / h[0] - m0)  # start slope condition
                for i in range(1, self.n - 1):  # continuity of the second derivative
                    lo[i], di[i], up[i] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]  # row
                    rhs[i] = 6 * ((y[i + 1] - y[i]) / h[i] - (y[i] - y[i - 1]) / h[i - 1])  # right side
                lo[-1], di[-1], rhs[-1] = h[-1], 2 * h[-1], 6 * (m1 - (y[-1] - y[-2]) / h[-1])  # end slope condition
                for i in range(1, self.n):  # forward sweep
                    w = lo[i] / di[i - 1]  # factor
                    di[i] -= w * up[i - 1]  # eliminate
                    rhs[i] -= w * rhs[i - 1]  # eliminate
                mm = [0.0] * self.n  # solution
                mm[-1] = rhs[-1] / di[-1]  # last
                for i in range(self.n - 2, -1, -1):  # back substitution
                    mm[i] = (rhs[i] - up[i] * mm[i + 1]) / di[i]  # unknown
                self.m.append(mm)  # keep

    @property
    def length_param(self) -> float:  # parameter at the last fit point
        return self.t[-1]  # chord length total

    def _eval(self, s: float, deriv: bool) -> tuple[float, float]:  # point or derivative at parameter s
        if self.n == 1:  # degenerate
            return (0.0, 0.0) if deriv else self.p[0]  # nothing
        if self.n < 4:  # straight or parabola
            return tuple(_lagrange(self.t, [q[k] for q in self.p], s, deriv) for k in (0, 1))  # polynomial
        i = 0  # span index
        while i < self.n - 2 and s > self.t[i + 1]:  # find the span
            i += 1  # next
        h = self.t[i + 1] - self.t[i]  # span length
        a, b = self.t[i + 1] - s, s - self.t[i]  # distances to the ends
        out = []  # coordinates
        for k in (0, 1):  # x then y
            m0, m1 = self.m[k][i], self.m[k][i + 1]  # second derivatives
            y0, y1 = self.p[i][k], self.p[i + 1][k]  # values
            if deriv:  # slope
                out.append(-m0 * a * a / (2 * h) + m1 * b * b / (2 * h) - (y0 / h - m0 * h / 6) + (y1 / h - m1 * h / 6))  # derivative
            else:  # value
                out.append(m0 * a ** 3 / (6 * h) + m1 * b ** 3 / (6 * h) + (y0 / h - m0 * h / 6) * a + (y1 / h - m1 * h / 6) * b)  # value
        return out[0], out[1]  # point

    def point(self, s: float) -> tuple[float, float]:  # point at parameter s (0 .. length_param)
        return self._eval(s, False)  # value

    def tangent(self, s: float) -> tuple[float, float]:  # derivative with respect to the parameter
        return self._eval(s, True)  # slope

    def samples(self, per_span: int = SPLINE_SAMPLES) -> list[tuple[float, float]]:  # points along the curve, fit points included exactly
        if self.n <= 2:  # nothing or a straight segment
            return list(self.p)  # as is
        out = []  # samples
        for i in range(self.n - 1):  # each span
            out.append(self.p[i])  # the fit point itself
            for k in range(1, per_span):  # inside the span
                out.append(self.point(self.t[i] + (self.t[i + 1] - self.t[i]) * k / per_span))  # curve point
        out.append(self.p[-1])  # last fit point
        return out  # samples


def spline_samples(pts: list, per_span: int = SPLINE_SAMPLES) -> list[tuple[float, float]]:  # smooth curve through the fit points (same curve as the exact features)
    return SplineCurve(pts).samples(per_span)  # sampled


def spline_end_tangent(pts: list, which: str) -> tuple[float, float]:  # unit direction of the curve at its start or end (pointing along the curve)
    c = SplineCurve(pts)  # curve
    tx, ty = c.tangent(0.0 if which == "start" else c.length_param)  # slope
    n = math.hypot(tx, ty) or 1.0  # length
    return tx / n, ty / n  # unit vector


# ---- ellipses -----------------------------------------------------------------------
def ellipse_point(e, t_deg: float) -> tuple[float, float]:  # point on an ellipse at eccentric angle t (centre a, b; semi-axis c along the rotation e, semi-axis d across)
    t, r = math.radians(t_deg), math.radians(e.e)  # radians
    x, y = e.c * math.cos(t), e.d * math.sin(t)  # in the ellipse frame
    return (e.a + x * math.cos(r) - y * math.sin(r), e.b + x * math.sin(r) + y * math.cos(r))  # rotated


def ellipse_polygon(e, n: int = ELLIPSE_SEGMENTS) -> list[tuple[float, float]]:  # closed outline as chords
    return [ellipse_point(e, 360.0 * k / n) for k in range(n)]  # points


# ---- edges (line, arc, spline) ------------------------------------------------------
EDGE_KINDS = ("line", "arc", "spline")  # open edges that can join into loops


def edge_ends(e) -> tuple[tuple[float, float], tuple[float, float]]:  # start and end point
    if e.kind == "line":  # line
        return (e.a, e.b), (e.c, e.d)  # ends
    if e.kind == "arc":  # arc
        return arc_point(e, e.d), arc_point(e, e.e)  # ends
    return tuple(e.pts[0]), tuple(e.pts[-1])  # spline


def edge_samples(e) -> list[tuple[float, float]]:  # points along an edge, start to end
    if e.kind == "line":  # line
        return [(e.a, e.b), (e.c, e.d)]  # two points
    if e.kind == "arc":  # arc
        n = max(2, math.ceil(arc_sweep(e) / 360.0 * ARC_FULL_SEGMENTS))  # chords
        s = arc_sweep(e)  # sweep
        return [arc_point(e, e.d + s * k / n) for k in range(n + 1)]  # points
    return spline_samples(e.pts)  # spline


def _same(p, q) -> bool:  # two points coincide
    return math.hypot(p[0] - q[0], p[1] - q[1]) <= SNAP_MM  # within snap distance


def edge_loops(entities: list) -> list[list[tuple[object, bool]]]:  # closed chains of edges: lists of (entity, forward)
    unused = [e for e in entities if e.kind in EDGE_KINDS and not getattr(e, "construction", False)]  # open edges (construction geometry never forms outlines)
    loops = []  # results
    while unused:  # start a chain
        first = unused.pop(0)  # first edge
        chain = [(first, True)]  # edges so far
        start = edge_ends(first)[0]  # chain start
        end = edge_ends(first)[1]  # chain end
        closed = False  # not yet
        while True:  # grow
            if _closes(chain, start, end):  # back at the start
                closed = True  # done
                break  # stop
            for ed in unused:  # find an edge touching the chain end
                a, b = edge_ends(ed)  # its ends
                if _same(a, end):  # starts at the end
                    chain.append((ed, True))  # extend
                    end = b  # new end
                elif _same(b, end):  # drawn backwards
                    chain.append((ed, False))  # extend
                    end = a  # new end
                else:  # not touching
                    continue  # next
                unused.remove(ed)  # used
                break  # restart the search
            else:  # nothing found
                break  # stuck
        if closed:  # closed chain
            loops.append(chain)  # keep it
    return loops  # closed loops


def _closes(chain, start, end) -> bool:  # chain is closed when the end meets the start
    if not _same(start, end):  # apart
        return False  # open
    if len(chain) >= 2:  # two or more edges
        return True  # closed
    e = chain[0][0]  # the single edge
    return e.kind == "spline" and len(e.pts) >= 3  # a lone spline may close on itself


def loop_polygon(loop) -> list[tuple[float, float]]:  # a closed chain as a polygon (arcs and splines sampled)
    poly = []  # points
    for e, fwd in loop:  # each edge in order
        pts = edge_samples(e)  # its samples
        if not fwd:  # drawn backwards
            pts = pts[::-1]  # flip
        poly += pts[:-1]  # the end point is the next edge's start
    return poly  # polygon


def loop_nodes(loop) -> list[tuple[float, float]]:  # the join points of a chain: node k is where edge k starts
    nodes = []  # points
    for e, fwd in loop:  # each edge
        a, b = edge_ends(e)  # ends
        nodes.append(a if fwd else b)  # where this edge starts in chain order
    return nodes  # points


# ---- intersections ------------------------------------------------------------------
def primitives(e) -> list[tuple]:  # simple pieces an entity is made of: ("seg", x1, y1, x2, y2) or ("circ", cx, cy, r, start_deg, sweep_deg)
    if e.kind == "line":  # line
        return [("seg", e.a, e.b, e.c, e.d)]  # one segment
    if e.kind == "rect":  # four sides
        cs = rect_corners(e)  # corners
        return [("seg", *cs[i], *cs[(i + 1) % 4]) for i in range(4)]  # sides
    if e.kind == "circle":  # circle
        return [("circ", e.a, e.b, e.c, 0.0, 360.0)]  # full circle
    if e.kind == "arc":  # arc
        return [("circ", e.a, e.b, e.c, e.d % 360, arc_sweep(e))]  # arc
    if e.kind == "ellipse":  # closed polyline
        pts = ellipse_polygon(e)  # chords
        pts.append(pts[0])  # close it
    else:  # spline
        pts = spline_samples(e.pts)  # spline as a polyline
    return [("seg", *pts[i], *pts[i + 1]) for i in range(len(pts) - 1)]  # segments


def _on_arc(prim, x: float, y: float) -> bool:  # a point of the circle lies within the arc's angular range
    _, cx, cy, _r, start, sweep = prim  # parts
    if sweep >= 360 - 1e-9:  # full circle
        return True  # always
    ang = (math.degrees(math.atan2(y - cy, x - cx)) - start) % 360  # angle from the start
    return ang <= sweep + 1e-7 or ang >= 360 - 1e-7  # within the sweep


def line_hits(px, py, dx, dy, prim) -> list[float]:  # parameters t of the infinite line P + t*D where it meets a primitive
    if prim[0] == "seg":  # segment
        _, x1, y1, x2, y2 = prim  # ends
        ex, ey = x2 - x1, y2 - y1  # segment direction
        den = dx * ey - dy * ex  # cross product
        if abs(den) < 1e-12:  # parallel
            return []  # no single hit
        t = ((x1 - px) * ey - (y1 - py) * ex) / den  # along the line
        u = ((x1 - px) * dy - (y1 - py) * dx) / den  # along the segment
        return [t] if -1e-9 <= u <= 1 + 1e-9 else []  # hit within the segment
    _, cx, cy, r, _s, _sw = prim  # circle or arc
    a = dx * dx + dy * dy  # quadratic coefficients
    b = 2 * (dx * (px - cx) + dy * (py - cy))  # linear
    c = (px - cx) ** 2 + (py - cy) ** 2 - r * r  # constant
    disc = b * b - 4 * a * c  # discriminant
    if a < 1e-18 or disc < -1e-9:  # no hit
        return []  # none
    root = math.sqrt(max(0.0, disc))  # root
    ts = {(-b - root) / (2 * a), (-b + root) / (2 * a)}  # one or two solutions
    return [t for t in sorted(ts) if _on_arc(prim, px + t * dx, py + t * dy)]  # keep those on the arc


def circle_hits(cx, cy, r, prim) -> list[float]:  # angles (degrees, 0..360) on a circle where it meets a primitive
    out = []  # angles
    if prim[0] == "seg":  # segment
        _, x1, y1, x2, y2 = prim  # ends
        for t in line_hits(x1, y1, x2 - x1, y2 - y1, ("circ", cx, cy, r, 0.0, 360.0)):  # along the segment
            if -1e-9 <= t <= 1 + 1e-9:  # within it
                out.append(math.degrees(math.atan2(y1 + t * (y2 - y1) - cy, x1 + t * (x2 - x1) - cx)) % 360)  # angle
        return out  # angles
    _, x2, y2, r2, _s, _sw = prim  # other circle
    d = math.hypot(x2 - cx, y2 - cy)  # centre distance
    if d < 1e-12 or d > r + r2 + 1e-9 or d < abs(r - r2) - 1e-9:  # concentric or apart
        return []  # no hit
    a = (r * r - r2 * r2 + d * d) / (2 * d)  # distance to the chord
    h = math.sqrt(max(0.0, r * r - a * a))  # half chord
    mx, my = cx + a * (x2 - cx) / d, cy + a * (y2 - cy) / d  # chord middle
    for sgn in (1, -1):  # both crossings
        x, y = mx - sgn * h * (y2 - cy) / d, my + sgn * h * (x2 - cx) / d  # point
        if _on_arc(prim, x, y):  # within the other arc
            out.append(math.degrees(math.atan2(y - cy, x - cx)) % 360)  # angle
        if h < 1e-9:  # tangent: one point
            break  # stop
    return out  # angles


def _others(sketch, ent) -> list[tuple]:  # primitives of every other entity
    out = []  # primitives
    for o in sketch.entities:  # each entity
        if o is not ent:  # not itself
            out += primitives(o)  # its pieces
    return out  # list


# ---- keeping relations when an entity is cut into pieces ------------------------------------
POINT_SLOTS = {"coincident": (0, 1), "distance": (0, 1), "hdist": (0, 1), "vdist": (0, 1), "symmetric": (0, 1), "pointon": (0,), "midpoint": (0,)}  # which references of a relation are points
LOSES_MEANING = ("fixed",)  # relations that describe the exact old numbers and are dropped when the entity is cut (a length dimension is kept at the new length instead)


def refresh_lengths(sketch, ent) -> int:  # a line was shortened: its length dimensions follow its new length, so the sketch stays as defined as before; returns how many were updated
    n = 0  # count
    if ent.kind != "line":  # only lines have a length dimension here
        return 0  # none
    for r in sketch.relations:  # each relation
        if r["kind"] == "length" and r["ents"] == [ent.id] and not (r.get("pts") or [""])[0]:  # a length dimension of this line
            r["value"] = float(ent.length())  # new value
            n += 1  # count
    return n  # updated


def retarget_relations(sketch, old, old_rels: list, pieces: list) -> int:  # re-attach the relations of a removed entity to the pieces that replace it; returns how many were dropped
    """`pieces` is a list of (entity, {old part name: new part name}).
    - A relation that names an end point or middle goes to the piece that still has that point (same place), otherwise it is dropped.
    - Direction and size relations (horizontal, vertical, parallel, perpendicular, collinear, angle, concentric, radius, diameter, tangent to a circle, equal radius, point on it) are copied to every piece, because every piece keeps the old direction or radius.
    - a length dimension is kept on each line piece at the piece's new length (so the piece stays as defined as before); fixed, the midpoint of the old line and equal length of a line are dropped.
    Dimensions that are points (distance, hdist, vdist) therefore survive when the point they measure to survives."""
    dropped = 0  # count
    for r in old_rels:  # each relation
        if r["kind"] in LOSES_MEANING or (r["kind"] == "midpoint" and r["ents"][1] == old.id) or (r["kind"] == "equal" and old.kind == "line") or r["kind"] == "pin":  # no longer true
            dropped += 1  # count
            continue  # next
        parts = list(r.get("pts") or []) + [""] * (len(r["ents"]) - len(r.get("pts") or []))  # parts
        made = 0  # copies made
        for piece, pmap in pieces:  # each piece
            new_parts, ok = [], True  # parts for this piece
            for slot, (eid, part) in enumerate(zip(r["ents"], parts)):  # each reference
                if eid != old.id:  # another entity
                    new_parts.append(part)  # unchanged
                elif part in pmap:  # a named point that survives
                    new_parts.append(pmap[part])  # mapped
                elif part in ("start", "end", "mid"):  # a point that is gone
                    ok = False  # cannot keep
                    new_parts.append(part)  # placeholder
                elif part == "" and old.kind == "circle" and piece.kind == "arc" and slot in POINT_SLOTS.get(r["kind"], ()):  # a circle's centre was named by ""
                    new_parts.append("centre")  # arcs name it
                else:  # direction, size, sides, centre
                    new_parts.append(part)  # unchanged
            if not ok:  # lost a point
                continue  # next piece
            if r["kind"] in POINT_SLOTS and any(old.id == eid and parts[i] in ("start", "end") for i, eid in enumerate(r["ents"])) and made:  # a point relation goes to one piece only
                continue  # already placed
            new = dict(r)  # copy
            if r["kind"] == "length" and piece.kind == "line":  # keep the dimension on the piece, at its new length
                new["value"] = float(piece.length())  # new value
            new["ents"] = [piece.id if e == old.id else e for e in r["ents"]]  # swap the entity
            new["pts"] = new_parts if any(new_parts) else []  # parts
            sketch.relations.append(new)  # keep
            made += 1  # count
        if not made:  # nowhere to go
            dropped += 1  # count
    return dropped  # lost


# ---- trim ---------------------------------------------------------------------------
def trim(sketch, ent, x: float, y: float) -> str:  # remove the part of an entity nearest the click, up to the next crossings; returns a short message
    others = _others(sketch, ent)  # cutters
    if ent.kind == "line":  # line
        dx, dy = ent.c - ent.a, ent.d - ent.b  # direction
        ts = sorted({round(t, 9) for prim in others for t in line_hits(ent.a, ent.b, dx, dy, prim) if 1e-7 < t < 1 - 1e-7})  # cuts along the line
        len2 = dx * dx + dy * dy or 1.0  # squared length
        tp = max(0.0, min(1.0, ((x - ent.a) * dx + (y - ent.b) * dy) / len2))  # pick parameter
        bounds = [0.0] + ts + [1.0]  # interval ends
        keep = [(lo, hi) for lo, hi in zip(bounds, bounds[1:]) if not (lo <= tp <= hi)]  # pieces that stay
        if len(keep) == len(bounds) - 1:  # pick exactly on a boundary: drop the first interval touching it
            keep = keep[1:]  # drop one
        a, b = (ent.a, ent.b), (ent.c, ent.d)  # original ends
        old_rels = [r for r in sketch.relations if ent.id in r["ents"]]  # relations to carry over
        sketch.remove(ent)  # replace it
        pieces = []  # (entity, part map)
        for lo, hi in keep:  # remaining pieces
            piece = sketch.add("line", a[0] + lo * dx, a[1] + lo * dy, a[0] + hi * dx, a[1] + hi * dy)  # piece
            piece.construction = ent.construction  # same kind of line
            pieces.append((piece, {**({"start": "start"} if lo < 1e-9 else {}), **({"end": "end"} if hi > 1 - 1e-9 else {})}))  # old ends that survive
        lost = retarget_relations(sketch, ent, old_rels, pieces)  # keep what still holds
        sketch.last_note = f"{lost} relation(s) on the trimmed line could not be kept" if lost else ""  # tell the caller
        return ("Line trimmed" if keep else "Line removed (it crosses nothing)") + (f"; {len(old_rels) - lost} relation(s) kept, {lost} dropped" if old_rels else "")  # message
    if ent.kind in ("arc", "circle"):  # arc or circle
        full = ent.kind == "circle"  # a circle
        start = 0.0 if full else ent.d % 360  # start angle
        sweep = 360.0 if full else arc_sweep(ent)  # sweep
        cuts = sorted({round((a - start) % 360, 7) for prim in others for a in circle_hits(ent.a, ent.b, ent.c, prim)})  # cut positions measured from the start
        pick = (math.degrees(math.atan2(y - ent.b, x - ent.a)) - start) % 360  # pick position
        if full:  # a circle needs two crossings to leave an arc
            if len(cuts) < 2:  # not enough
                raise ValueError("A circle can only be trimmed where at least two other entities cross it")  # clear error
            cuts = [c for c in cuts if c < 360 - 1e-6]  # drop a duplicate of the start
            k = max((i for i, c in enumerate(cuts) if c <= pick), default=len(cuts) - 1)  # cut before the pick (wraps)
            lo, hi = cuts[k], cuts[(k + 1) % len(cuts)]  # removed interval
            cx, cy, r = ent.a, ent.b, ent.c  # circle
            old_rels = [r_ for r_ in sketch.relations if ent.id in r_["ents"]]  # relations to carry over
            sketch.remove(ent)  # replace it
            others_cuts = [cuts[(k + 1 + j) % len(cuts)] for j in range(len(cuts) - 1)]  # starts of remaining pieces
            pieces = []  # (entity, part map)
            for j, s0 in enumerate(others_cuts):  # each remaining piece runs to the next cut
                s1 = cuts[(k + 2 + j) % len(cuts)]  # its end
                pieces.append((sketch.add("arc", cx, cy, r, s0 % 360, s1 % 360), {}))  # arc piece (a circle has no start or end to keep)
            lost = retarget_relations(sketch, ent, old_rels, pieces)  # keep radius, diameter, concentric, centre relations
            sketch.last_note = f"{lost} relation(s) on the trimmed circle could not be kept" if lost else ""  # tell the caller
            return f"Circle trimmed ({hi - lo if hi > lo else hi - lo + 360:.1f} degrees removed)" + (f"; {len(old_rels) - lost} relation(s) kept, {lost} dropped" if old_rels else "")  # message
        pick = pick if pick <= sweep else (0.0 if pick - sweep > 360 - pick else sweep)  # pick beyond the ends goes to the nearer end
        cuts = [c for c in cuts if 1e-5 < c < sweep - 1e-5]  # inside the arc
        bounds = [0.0] + cuts + [sweep]  # interval ends
        keep = [(lo, hi) for lo, hi in zip(bounds, bounds[1:]) if not (lo <= pick <= hi)]  # pieces that stay
        if len(keep) == len(bounds) - 1:  # pick on a boundary
            keep = keep[1:]  # drop one
        cx, cy, r = ent.a, ent.b, ent.c  # arc
        old_rels = [r_ for r_ in sketch.relations if ent.id in r_["ents"]]  # relations to carry over
        sketch.remove(ent)  # replace it
        pieces = []  # (entity, part map)
        for lo, hi in keep:  # remaining pieces
            piece = sketch.add("arc", cx, cy, r, (start + lo) % 360, (start + hi) % 360)  # piece
            piece.construction = ent.construction  # same kind of arc
            pieces.append((piece, {"centre": "centre", **({"start": "start"} if lo < 1e-9 else {}), **({"end": "end"} if hi > sweep - 1e-9 else {})}))  # old points that survive
        lost = retarget_relations(sketch, ent, old_rels, pieces)  # keep what still holds
        sketch.last_note = f"{lost} relation(s) on the trimmed arc could not be kept" if lost else ""  # tell the caller
        return ("Arc trimmed" if keep else "Arc removed (it crosses nothing)") + (f"; {len(old_rels) - lost} relation(s) kept, {lost} dropped" if old_rels else "")  # message
    raise ValueError(f"A {ent.kind} cannot be trimmed (trim works on lines, arcs and circles; explode rectangles into lines first)")  # clear error


# ---- extend -------------------------------------------------------------------------
def extend(sketch, ent, x: float, y: float) -> str:  # lengthen the end nearest the click to the next entity in its way
    others = _others(sketch, ent)  # targets
    if ent.kind == "line":  # line
        dx, dy = ent.c - ent.a, ent.d - ent.b  # direction
        at_end = math.hypot(x - ent.c, y - ent.d) <= math.hypot(x - ent.a, y - ent.b)  # nearer the end point
        hits = sorted({t for prim in others for t in line_hits(ent.a, ent.b, dx, dy, prim)})  # all hits on the infinite line
        if at_end:  # extend beyond t = 1
            beyond = [t for t in hits if t > 1 + 1e-7]  # candidates
            if not beyond:  # nothing in the way
                raise ValueError("Nothing to extend to: no other entity lies beyond that end of the line")  # clear error
            t = beyond[0]  # nearest
            ent.c, ent.d = ent.a + t * dx, ent.b + t * dy  # move the end
        else:  # extend before t = 0
            before = [t for t in hits if t < -1e-7]  # candidates
            if not before:  # nothing in the way
                raise ValueError("Nothing to extend to: no other entity lies beyond that end of the line")  # clear error
            t = before[-1]  # nearest
            ent.a, ent.b = ent.a + t * dx, ent.b + t * dy  # move the start
        return "Line extended"  # message
    if ent.kind == "arc":  # arc
        sweep = arc_sweep(ent)  # sweep
        start = ent.d % 360  # start angle
        angles = sorted({(a - start) % 360 for prim in others for a in circle_hits(ent.a, ent.b, ent.c, prim)})  # positions from the start
        px = (math.degrees(math.atan2(y - ent.b, x - ent.a)) - start) % 360  # pick
        at_end = abs(px - sweep) <= abs(px) if px <= sweep else (px - sweep) <= (360 - px)  # nearer the end
        if at_end:  # extend the end anticlockwise
            beyond = [a for a in angles if a > sweep + 1e-5]  # candidates
            if not beyond:  # nothing
                raise ValueError("Nothing to extend to: no other entity crosses the arc's circle beyond that end")  # clear error
            ent.e = (start + beyond[0]) % 360  # new end
        else:  # extend the start clockwise
            before = [a for a in angles if a < -1e-5 or a > sweep + 1e-5]  # candidates going clockwise from the start
            if not before:  # nothing
                raise ValueError("Nothing to extend to: no other entity crosses the arc's circle beyond that end")  # clear error
            back = min((360 - a) % 360 or 360 for a in before)  # smallest clockwise distance
            ent.d = (start - back) % 360  # new start
        return "Arc extended"  # message
    raise ValueError(f"A {ent.kind} cannot be extended (lines and arcs only)")  # clear error


# ---- offset -------------------------------------------------------------------------
def offset_entity(sketch, ent, distance: float, toward: tuple[float, float] | None = None):  # parallel copy at a distance; `toward` (a point) picks the side, otherwise positive = left of a line / outward of a circle
    dist = abs(distance)  # size
    if dist <= 0:  # nothing
        raise ValueError("The offset distance must be greater than zero")  # clear error
    if ent.kind == "line":  # parallel line
        length = math.hypot(ent.c - ent.a, ent.d - ent.b)  # length
        nx, ny = -(ent.d - ent.b) / length, (ent.c - ent.a) / length  # left normal
        if toward is not None:  # side from the click
            side = 1.0 if ((toward[0] - ent.a) * nx + (toward[1] - ent.b) * ny) >= 0 else -1.0  # which side
        else:  # sign of the distance
            side = 1.0 if distance >= 0 else -1.0  # left or right
        return sketch.add("line", ent.a + side * dist * nx, ent.b + side * dist * ny, ent.c + side * dist * nx, ent.d + side * dist * ny)  # new line
    if ent.kind in ("circle", "arc"):  # concentric
        if toward is not None:  # outward when the click is outside the circle
            outward = math.hypot(toward[0] - ent.a, toward[1] - ent.b) >= ent.c  # side
        else:  # sign of the distance
            outward = distance >= 0  # outward
        r = ent.c + dist if outward else ent.c - dist  # new radius
        if r <= 0:  # collapsed
            raise ValueError("The offset would make the radius zero or negative")  # clear error
        if ent.kind == "circle":  # circle
            return sketch.add("circle", ent.a, ent.b, r)  # new circle
        return sketch.add("arc", ent.a, ent.b, r, ent.d, ent.e)  # new arc
    if ent.kind == "rect" and getattr(ent, "rotatable", False):  # turned rectangle: grow along its own axes
        ang = math.radians(ent.e)  # turn
        ux, uy = math.cos(ang), math.sin(ang)  # width direction
        w, h = abs(ent.c), abs(ent.d)  # sizes
        sw, sh = math.copysign(1.0, ent.c), math.copysign(1.0, ent.d)  # drawn directions
        if toward is not None:  # outward when the click is outside
            rx, ry = toward[0] - ent.a, toward[1] - ent.b  # click relative to the origin corner
            lx, ly = (rx * ux + ry * uy) * sw, (-rx * uy + ry * ux) * sh  # click in the rectangle's own axes
            outward = not (0 <= lx <= w and 0 <= ly <= h)  # side
        else:  # sign of the distance
            outward = distance >= 0  # outward
        g = dist if outward else -dist  # growth per side
        if w + 2 * g <= 0 or h + 2 * g <= 0:  # collapsed
            raise ValueError("The offset would make the rectangle disappear")  # clear error
        # origin moves by -g along each drawn direction (u scaled by sw, v = (-uy, ux) scaled by sh)
        new = sketch.add("rect", ent.a - g * sw * ux + g * sh * uy, ent.b - g * sw * uy - g * sh * ux, sw * (w + 2 * g), sh * (h + 2 * g), ent.e)  # new rectangle
        new.rotatable = True  # still turned
        return new  # rectangle
    if ent.kind == "rect":  # grown or shrunk rectangle
        x0, x1 = sorted((ent.a, ent.a + ent.c))  # x range
        y0, y1 = sorted((ent.b, ent.b + ent.d))  # y range
        if toward is not None:  # outward when the click is outside
            outward = not (x0 <= toward[0] <= x1 and y0 <= toward[1] <= y1)  # side
        else:  # sign of the distance
            outward = distance >= 0  # outward
        g = dist if outward else -dist  # growth per side
        if (x1 - x0) + 2 * g <= 0 or (y1 - y0) + 2 * g <= 0:  # collapsed
            raise ValueError("The offset would make the rectangle disappear")  # clear error
        return sketch.add("rect", x0 - g, y0 - g, (x1 - x0) + 2 * g, (y1 - y0) + 2 * g)  # new rectangle
    raise ValueError(f"A {ent.kind} cannot be offset (lines, arcs, circles and rectangles only)")  # clear error


# ---- mirror -------------------------------------------------------------------------
def mirror_entities(sketch, ents: list, axis) -> list:  # mirrored copies about a line entity or the sketch axis "x" or "y"
    if axis == "x":  # about the x axis
        p0, ang = (0.0, 0.0), 0.0  # point and direction angle
    elif axis == "y":  # about the y axis
        p0, ang = (0.0, 0.0), 90.0  # point and direction angle
    elif getattr(axis, "kind", "") == "line":  # about a drawn line
        if math.hypot(axis.c - axis.a, axis.d - axis.b) < 1e-9:  # degenerate
            raise ValueError("The mirror line has no length")  # clear error
        p0, ang = (axis.a, axis.b), math.degrees(math.atan2(axis.d - axis.b, axis.c - axis.a))  # point and direction
    else:  # not usable
        raise ValueError("Mirror about a line entity, or about the x or y axis")  # clear error
    ux, uy = math.cos(math.radians(ang)), math.sin(math.radians(ang))  # axis direction

    def refl(px, py):  # reflect a point
        vx, vy = px - p0[0], py - p0[1]  # relative
        k = 2 * (vx * ux + vy * uy)  # twice the projection
        return p0[0] + k * ux - vx, p0[1] + k * uy - vy  # mirrored

    made = []  # new entities
    for e in ents:  # each source
        if e is axis:  # the mirror line itself stays
            continue  # skip
        if e.kind == "line":  # line
            made.append(sketch.add("line", *refl(e.a, e.b), *refl(e.c, e.d)))  # mirrored line
        elif e.kind == "circle":  # circle
            made.append(sketch.add("circle", *refl(e.a, e.b), e.c))  # mirrored circle
        elif e.kind == "arc":  # arc: angles mirror to 2*axis - angle, and the direction flips
            cx, cy = refl(e.a, e.b)  # centre
            made.append(sketch.add("arc", cx, cy, e.c, (2 * ang - e.e) % 360, (2 * ang - e.d) % 360))  # mirrored arc
        elif e.kind == "ellipse":  # ellipse: the long axis mirrors to 2*axis - angle
            made.append(sketch.add("ellipse", *refl(e.a, e.b), e.c, e.d, (2 * ang - e.e) % 180))  # mirrored ellipse
        elif e.kind == "spline":  # spline
            new = sketch.add("spline", 0, 0, 0)  # container
            new.pts = [list(refl(px, py)) for px, py in e.pts]  # mirrored fit points
            made.append(new)  # keep
        elif e.kind == "rect":  # rectangle
            if abs(math.sin(math.radians(2 * ang))) < 1e-9 and not getattr(e, "rotatable", False):  # axis is horizontal or vertical: still a rectangle
                (xa, ya), (xb, yb) = refl(e.a, e.b), refl(e.a + e.c, e.b + e.d)  # opposite corners
                made.append(sketch.add("rect", xa, ya, xb - xa, yb - ya))  # mirrored rectangle
            else:  # tilted axis: four lines
                cs = [refl(*q) for q in rect_corners(e)]  # corners
                for i in range(4):  # sides
                    made.append(sketch.add("line", *cs[i], *cs[(i + 1) % 4]))  # side
    return made  # new entities
