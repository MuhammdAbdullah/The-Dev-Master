"""Geometry helpers for the Axiom sketcher: arcs, fit-point splines, edge chains (closed loops), intersections, trim, extend, offset and mirror. Pure Python, no CAD kernel needed.

Conventions: an arc entity stores its centre in (a, b), its radius in c, and its start and end angles in degrees in d and e. It runs anticlockwise from d to e. A spline stores its fit points in `pts`.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

SNAP_MM = 0.5  # end points closer than this are treated as the same point
ARC_FULL_SEGMENTS = 128  # a full circle would be sampled with this many chords (area error of a polygon: 0.04 %)
SPLINE_SAMPLES = 24  # samples per spline span
EPS = 1e-9  # numeric tolerance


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
def spline_samples(pts: list, per_span: int = SPLINE_SAMPLES) -> list[tuple[float, float]]:  # smooth curve through the fit points (Catmull-Rom)
    p = [tuple(q) for q in pts]  # tuples
    if len(p) < 2:  # nothing to draw
        return p  # as is
    if len(p) == 2:  # a straight segment
        return p  # as is
    out = []  # samples
    for i in range(len(p) - 1):  # each span
        p0 = p[i - 1] if i > 0 else (2 * p[0][0] - p[1][0], 2 * p[0][1] - p[1][1])  # previous (mirrored at the start)
        p1, p2 = p[i], p[i + 1]  # span ends
        p3 = p[i + 2] if i + 2 < len(p) else (2 * p[-1][0] - p[-2][0], 2 * p[-1][1] - p[-2][1])  # next (mirrored at the end)
        for k in range(per_span):  # along the span
            t = k / per_span  # parameter
            t2, t3 = t * t, t * t * t  # powers
            out.append(tuple(0.5 * ((2 * p1[j]) + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2 + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))  # Catmull-Rom point
    out.append(p[-1])  # last fit point
    return out  # samples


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
    unused = [e for e in entities if e.kind in EDGE_KINDS]  # open edges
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
        x0, x1 = sorted((e.a, e.a + e.c))  # x range
        y0, y1 = sorted((e.b, e.b + e.d))  # y range
        return [("seg", x0, y0, x1, y0), ("seg", x1, y0, x1, y1), ("seg", x1, y1, x0, y1), ("seg", x0, y1, x0, y0)]  # sides
    if e.kind == "circle":  # circle
        return [("circ", e.a, e.b, e.c, 0.0, 360.0)]  # full circle
    if e.kind == "arc":  # arc
        return [("circ", e.a, e.b, e.c, e.d % 360, arc_sweep(e))]  # arc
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
        sketch.remove(ent)  # replace it
        for lo, hi in keep:  # remaining pieces
            sketch.add("line", a[0] + lo * dx, a[1] + lo * dy, a[0] + hi * dx, a[1] + hi * dy)  # piece
        return "Line trimmed" if keep else "Line removed (it crosses nothing)"  # message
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
            sketch.remove(ent)  # replace it
            others_cuts = [cuts[(k + 1 + j) % len(cuts)] for j in range(len(cuts) - 1)]  # starts of remaining pieces
            for j, s0 in enumerate(others_cuts):  # each remaining piece runs to the next cut
                s1 = cuts[(k + 2 + j) % len(cuts)]  # its end
                sketch.add("arc", cx, cy, r, s0 % 360, s1 % 360)  # arc piece
            return f"Circle trimmed ({hi - lo if hi > lo else hi - lo + 360:.1f} degrees removed)"  # message
        pick = pick if pick <= sweep else (0.0 if pick - sweep > 360 - pick else sweep)  # pick beyond the ends goes to the nearer end
        cuts = [c for c in cuts if 1e-5 < c < sweep - 1e-5]  # inside the arc
        bounds = [0.0] + cuts + [sweep]  # interval ends
        keep = [(lo, hi) for lo, hi in zip(bounds, bounds[1:]) if not (lo <= pick <= hi)]  # pieces that stay
        if len(keep) == len(bounds) - 1:  # pick on a boundary
            keep = keep[1:]  # drop one
        cx, cy, r = ent.a, ent.b, ent.c  # arc
        sketch.remove(ent)  # replace it
        for lo, hi in keep:  # remaining pieces
            sketch.add("arc", cx, cy, r, (start + lo) % 360, (start + hi) % 360)  # piece
        return "Arc trimmed" if keep else "Arc removed (it crosses nothing)"  # message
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
        elif e.kind == "spline":  # spline
            new = sketch.add("spline", 0, 0, 0)  # container
            new.pts = [list(refl(px, py)) for px, py in e.pts]  # mirrored fit points
            made.append(new)  # keep
        elif e.kind == "rect":  # rectangle
            if abs(math.sin(math.radians(2 * ang))) < 1e-9:  # axis is horizontal or vertical: still a rectangle
                (xa, ya), (xb, yb) = refl(e.a, e.b), refl(e.a + e.c, e.b + e.d)  # opposite corners
                made.append(sketch.add("rect", xa, ya, xb - xa, yb - ya))  # mirrored rectangle
            else:  # tilted axis: four lines
                cs = [refl(e.a, e.b), refl(e.a + e.c, e.b), refl(e.a + e.c, e.b + e.d), refl(e.a, e.b + e.d)]  # corners
                for i in range(4):  # sides
                    made.append(sketch.add("line", *cs[i], *cs[(i + 1) % 4]))  # side
    return made  # new entities
