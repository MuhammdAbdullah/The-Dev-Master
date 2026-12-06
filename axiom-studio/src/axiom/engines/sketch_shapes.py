"""More sketch shapes built from the basic entities: ellipse, regular polygon, slot, rectangle of four lines, centre line (construction), sketch fillet and chamfer.

Polygon, slot and the four-line rectangle are ordinary lines and arcs plus the relations that keep their shape (so they can be dimensioned, dragged and extruded like anything else).
Rotatable rectangles (centre rectangle, 3-point rectangle) are one `rect` entity with `rotatable` set; its angle (degrees, about the corner a, b) is a solver unknown, so sides take horizontal, vertical, parallel, perpendicular, angle and length like any line.
Fillet and chamfer: two straight lines that meet (the original case), and any pair of lines, arcs and circles that cross or touch (hand-checked tangent geometry, see fillet_curves).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from . import sketch_geom as _geom  # snap distance


def _rel(sketch, kind: str, ents: list, pts: list | None = None, **extra) -> None:  # record a relation without solving (the geometry is built to satisfy it)
    sketch.relations.append({"kind": kind, "ents": [e.id for e in ents], "pts": list(pts or []), **extra})  # record


def _check_solved(sketch, made: list) -> None:  # the built shape must satisfy its own relations
    res = sketch.solve()  # run
    if not res.ok:  # should not happen
        raise ValueError(res.message)  # report


def add_ellipse(sketch, cx: float, cy: float, rx: float, ry: float, rotation_deg: float = 0.0):  # ellipse: semi-axis rx along the rotation, ry across
    if rx <= 0 or ry <= 0:  # nonsense
        raise ValueError("Both ellipse radii must be greater than zero")  # clear error
    return sketch.add("ellipse", cx, cy, rx, ry, rotation_deg % 180.0)  # entity


def add_polygon(sketch, cx: float, cy: float, radius: float, sides: int, rotation_deg: float = 0.0, circumscribed: bool = False) -> list:  # regular polygon: `radius` is the corner radius, or the distance to the sides when circumscribed
    if sides < 3:  # needs a loop
        raise ValueError("A polygon needs at least 3 sides")  # clear error
    if radius <= 0:  # nonsense
        raise ValueError("The polygon radius must be greater than zero")  # clear error
    big = radius / math.cos(math.pi / sides) if circumscribed else radius  # corner radius
    corners = [(cx + big * math.cos(math.radians(rotation_deg + 360.0 * k / sides)), cy + big * math.sin(math.radians(rotation_deg + 360.0 * k / sides))) for k in range(sides)]  # vertices
    lines = [sketch.add("line", *corners[k], *corners[(k + 1) % sides]) for k in range(sides)]  # sides
    ring = sketch.add("circle", cx, cy, big)  # circle through the corners (construction)
    ring.construction = True  # not a profile
    for k in range(sides):  # keep the loop closed and every corner on the circle
        _rel(sketch, "coincident", [lines[k], lines[(k + 1) % sides]], ["end", "start"])  # joined
        _rel(sketch, "pointon", [lines[k], ring], ["start", ""])  # corner on the circle
    for k in range(1, sides):  # all sides as long as the first
        _rel(sketch, "equal", [lines[0], lines[k]])  # equal
    _check_solved(sketch, lines)  # sanity
    return lines  # the sides (the construction circle is the entity created right after them)


def add_slot(sketch, p1, p2, width: float) -> list:  # slot from the centre of one round end to the other: [bottom line, end arc at p2, top line, end arc at p1]
    r = width / 2.0  # end radius
    length = math.hypot(p2[0] - p1[0], p2[1] - p1[1])  # centre distance
    if r <= 0 or length <= 0:  # nonsense
        raise ValueError("A slot needs a width and two different centres")  # clear error
    th = math.atan2(p2[1] - p1[1], p2[0] - p1[0])  # direction
    nx, ny = -math.sin(th) * r, math.cos(th) * r  # half-width offset
    deg = math.degrees(th)  # direction in degrees
    bottom = sketch.add("line", p1[0] - nx, p1[1] - ny, p2[0] - nx, p2[1] - ny)  # lower side
    arc2 = sketch.add_arc(p2[0], p2[1], r, deg - 90, deg + 90)  # round end at p2
    top = sketch.add("line", p2[0] + nx, p2[1] + ny, p1[0] + nx, p1[1] + ny)  # upper side, drawn back
    arc1 = sketch.add_arc(p1[0], p1[1], r, deg + 90, deg + 270)  # round end at p1
    _rel(sketch, "tangent", [bottom, arc2], ["end", "start"])  # smooth join
    _rel(sketch, "tangent", [arc2, top], ["end", "start"])  # smooth join
    _rel(sketch, "tangent", [top, arc1], ["end", "start"])  # smooth join
    _rel(sketch, "tangent", [arc1, bottom], ["end", "start"])  # smooth join
    _rel(sketch, "equal", [arc1, arc2])  # same radius
    _check_solved(sketch, [bottom, arc2, top, arc1])  # sanity
    return [bottom, arc2, top, arc1]  # parts


def add_rect_lines(sketch, x: float, y: float, w: float, h: float) -> list:  # rectangle of four lines: [bottom, right, top, left]
    if w == 0 or h == 0:  # flat
        raise ValueError("A rectangle needs a width and a height")  # clear error
    bottom = sketch.add("line", x, y, x + w, y)  # bottom
    right = sketch.add("line", x + w, y, x + w, y + h)  # right
    top = sketch.add("line", x + w, y + h, x, y + h)  # top
    left = sketch.add("line", x, y + h, x, y)  # left
    for a, b in ((bottom, right), (right, top), (top, left), (left, bottom)):  # corners
        _rel(sketch, "coincident", [a, b], ["end", "start"])  # joined
    _rel(sketch, "horizontal", [bottom])  # level
    _rel(sketch, "horizontal", [top])  # level
    _rel(sketch, "vertical", [right])  # upright
    _rel(sketch, "vertical", [left])  # upright
    return [bottom, right, top, left]  # sides


def add_rect_center(sketch, cx: float, cy: float, w: float, h: float, rotation_deg: float = 0.0):  # rectangle from its centre and size, turned by rotation_deg (anticlockwise)
    if w <= 0 or h <= 0:  # flat
        raise ValueError("A rectangle needs a width and a height greater than zero")  # clear error
    r = math.radians(rotation_deg)  # turn
    ux, uy = math.cos(r), math.sin(r)  # width direction
    # corner c0 = centre - (w/2) u - (h/2) v with v = (-uy, ux)
    ox, oy = cx - w / 2 * ux + h / 2 * uy, cy - w / 2 * uy - h / 2 * ux  # origin corner
    ent = sketch.add("rect", ox, oy, w, h, rotation_deg % 360.0)  # entity (e holds the angle)
    ent.rotatable = True  # the angle is a solver unknown
    return ent  # rectangle


def add_rect_3pt(sketch, p1, p2, p3):  # rectangle whose first side runs p1 -> p2 and whose far side passes through p3 (a negative height puts it on the right of p1 -> p2)
    w = math.hypot(p2[0] - p1[0], p2[1] - p1[1])  # width
    if w <= 0:  # nothing
        raise ValueError("The first two points of a 3-point rectangle must differ")  # clear error
    ux, uy = (p2[0] - p1[0]) / w, (p2[1] - p1[1]) / w  # width direction
    h = (p3[0] - p1[0]) * -uy + (p3[1] - p1[1]) * ux  # signed distance of the third point from the first side
    if abs(h) < 1e-9:  # flat
        raise ValueError("The third point lies on the first side, so the rectangle would have no height")  # clear error
    ent = sketch.add("rect", p1[0], p1[1], w, h, math.degrees(math.atan2(uy, ux)) % 360.0)  # entity
    ent.rotatable = True  # the angle is a solver unknown
    return ent  # rectangle


def add_centerline(sketch, x1: float, y1: float, x2: float, y2: float):  # a construction line (centre line): dashed, never part of a profile
    if math.hypot(x2 - x1, y2 - y1) <= 0:  # nothing
        raise ValueError("A centre line needs two different points")  # clear error
    ln = sketch.add("line", x1, y1, x2, y2)  # line
    ln.construction = True  # construction
    return ln  # entity


def _corner(l1, l2) -> tuple[str, str, tuple[float, float]]:  # which ends of two lines meet: (part of l1, part of l2, corner point)
    best = None  # best pairing
    for p1 in ("start", "end"):  # ends of the first line
        a = (l1.a, l1.b) if p1 == "start" else (l1.c, l1.d)  # point
        for p2 in ("start", "end"):  # ends of the second
            b = (l2.a, l2.b) if p2 == "start" else (l2.c, l2.d)  # point
            d = math.hypot(a[0] - b[0], a[1] - b[1])  # gap
            if best is None or d < best[0]:  # nearer
                best = (d, p1, p2, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))  # keep
    if best is None or best[0] > _geom.SNAP_MM:  # not touching
        raise ValueError("The two lines do not meet at an end point")  # clear error
    return best[1], best[2], best[3]  # parts and corner


def _directions(l1, l2, p1: str, p2: str, corner) -> tuple[tuple[float, float], float, tuple[float, float], float]:  # unit directions away from the corner and the line lengths
    o1 = (l1.c, l1.d) if p1 == "start" else (l1.a, l1.b)  # far end of line 1
    o2 = (l2.c, l2.d) if p2 == "start" else (l2.a, l2.b)  # far end of line 2
    n1, n2 = math.hypot(o1[0] - corner[0], o1[1] - corner[1]), math.hypot(o2[0] - corner[0], o2[1] - corner[1])  # lengths
    if n1 < 1e-9 or n2 < 1e-9:  # degenerate
        raise ValueError("A line has no length")  # clear error
    return ((o1[0] - corner[0]) / n1, (o1[1] - corner[1]) / n1), n1, ((o2[0] - corner[0]) / n2, (o2[1] - corner[1]) / n2), n2  # result


def _move_end(line, part: str, pt: tuple[float, float]) -> None:  # put one end of a line at a point
    if part == "start":  # first end
        line.a, line.b = pt  # move
    else:  # second end
        line.c, line.d = pt  # move


def _drop_corner_relations(sketch, l1, l2) -> None:  # forget relations that no longer hold once the corner is cut
    ids = {l1.id, l2.id}  # the two lines
    def gone(r) -> bool:  # does the relation stop holding?
        if r["kind"] in ("coincident", "tangent", "perpendicular", "parallel", "angle") and set(r["ents"]) == ids:  # a join between the two lines
            return True  # gone
        return False  # length dimensions stay (at the new length, see _refresh)

    sketch.relations = [r for r in sketch.relations if not gone(r)]  # keep the rest


def _refresh(sketch, *lines) -> None:  # length dimensions of shortened lines follow their new length
    for ln in lines:  # each line
        _geom.refresh_lengths(sketch, ln)  # update


def fillet(sketch, l1, l2, radius: float, picks=None):  # round the corner where two lines meet (or where lines, arcs and circles cross) with an arc of the given radius; returns the arc
    if radius <= 0:  # nonsense
        raise ValueError("The fillet radius must be greater than zero")  # clear error
    if l1.kind != "line" or l2.kind != "line":  # not two lines: the general curve case
        from . import sketch_corners as _corners  # line, arc and circle corners
        return _corners.fillet_curves(sketch, l1, l2, radius, picks)  # delegate
    p1, p2, corner = _corner(l1, l2)  # where they meet
    u1, n1, u2, n2 = _directions(l1, l2, p1, p2, corner)  # directions away from the corner
    cos_phi = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))  # angle between the lines
    phi = math.acos(cos_phi)  # interior angle
    if phi < 1e-6 or phi > math.pi - 1e-6:  # straight or folded
        raise ValueError("The two lines are parallel, so no fillet fits between them")  # clear error
    t = radius / math.tan(phi / 2)  # distance from the corner to the tangent points
    if t >= n1 - 1e-9 or t >= n2 - 1e-9:  # does not fit
        raise ValueError(f"The radius {radius:g} mm is too large: the tangent points would lie {t:.3f} mm from the corner but the shorter line is only {min(n1, n2):.3f} mm long")  # clear error
    t1, t2 = (corner[0] + u1[0] * t, corner[1] + u1[1] * t), (corner[0] + u2[0] * t, corner[1] + u2[1] * t)  # tangent points
    bis = (u1[0] + u2[0], u1[1] + u2[1])  # bisector direction
    bn = math.hypot(*bis)  # length
    dist = radius / math.sin(phi / 2)  # corner to centre
    cx, cy = corner[0] + bis[0] / bn * dist, corner[1] + bis[1] / bn * dist  # arc centre
    a1 = math.degrees(math.atan2(t1[1] - cy, t1[0] - cx)) % 360  # angle of the first tangent point
    a2 = math.degrees(math.atan2(t2[1] - cy, t2[0] - cx)) % 360  # angle of the second
    keep = (list(sketch.relations), [(l1.a, l1.b, l1.c, l1.d), (l2.a, l2.b, l2.c, l2.d)])  # to undo
    _drop_corner_relations(sketch, l1, l2)  # joins at the old corner are gone
    _move_end(l1, p1, t1)  # shorten line 1
    _move_end(l2, p2, t2)  # shorten line 2
    _refresh(sketch, l1, l2)  # their length dimensions follow
    if (a2 - a1) % 360 < 180:  # anticlockwise from the first tangent point
        arc = sketch.add_arc(cx, cy, radius, a1, a2)  # arc
        arc_parts = ("start", "end")  # which arc end meets which line
    else:  # anticlockwise from the second
        arc = sketch.add_arc(cx, cy, radius, a2, a1)  # arc
        arc_parts = ("end", "start")  # which arc end meets which line
    _rel(sketch, "tangent", [l1, arc], [p1, arc_parts[0]])  # smooth join with line 1
    _rel(sketch, "tangent", [l2, arc], [p2, arc_parts[1]])  # smooth join with line 2
    try:  # the relations must hold
        _check_solved(sketch, [arc])  # run
    except ValueError:  # undo everything
        for ln, vals in zip((l1, l2), keep[1]):  # restore the lines
            ln.a, ln.b, ln.c, ln.d = vals  # numbers
        _refresh(sketch, l1, l2)  # length dimensions back to the old length
        sketch.entities = [e for e in sketch.entities if e is not arc]  # drop the arc
        sketch.relations = keep[0]  # relations again
        raise  # report
    return arc  # the fillet arc


def chamfer(sketch, l1, l2, d1: float, d2: float | None = None, picks=None):  # cut the corner where two lines meet with a straight line, d1 along line 1 and d2 along line 2 (default d1); returns the new line
    d2 = d1 if d2 is None else d2  # equal legs by default
    if d1 <= 0 or d2 <= 0:  # nonsense
        raise ValueError("The chamfer distances must be greater than zero")  # clear error
    if l1.kind != "line" or l2.kind != "line":  # not two lines: the general curve case
        from . import sketch_corners as _corners  # line, arc and circle corners
        return _corners.chamfer_curves(sketch, l1, l2, d1, d2, picks)  # delegate
    p1, p2, corner = _corner(l1, l2)  # where they meet
    u1, n1, u2, n2 = _directions(l1, l2, p1, p2, corner)  # directions away from the corner
    if d1 >= n1 - 1e-9 or d2 >= n2 - 1e-9:  # does not fit
        raise ValueError(f"The chamfer ({d1:g} and {d2:g} mm) is longer than a line ({n1:.3f} and {n2:.3f} mm)")  # clear error
    if abs(u1[0] * u2[1] - u1[1] * u2[0]) < 1e-9:  # parallel
        raise ValueError("The two lines are parallel, so no chamfer fits between them")  # clear error
    t1, t2 = (corner[0] + u1[0] * d1, corner[1] + u1[1] * d1), (corner[0] + u2[0] * d2, corner[1] + u2[1] * d2)  # cut points
    _drop_corner_relations(sketch, l1, l2)  # old joins are gone
    _move_end(l1, p1, t1)  # shorten
    _move_end(l2, p2, t2)  # shorten
    _refresh(sketch, l1, l2)  # their length dimensions follow
    cut = sketch.add("line", *t1, *t2)  # the chamfer line
    _rel(sketch, "coincident", [l1, cut], [p1, "start"])  # joined to line 1
    _rel(sketch, "coincident", [l2, cut], [p2, "end"])  # joined to line 2
    return cut  # new line
