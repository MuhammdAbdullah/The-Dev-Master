"""Sketch editing tools that build on the basic entities: move, copy, rotate and scale entities, linear and circular sketch patterns, convert entities (project edges of the part onto the sketch plane), and offset of connected chains and splines.

Transforms: p' = centre + scale * R(rot) * (p - centre) + shift. Lines, circles, arcs, ellipses, splines, text and rectangles are carried exactly (a plain rectangle turned by other than a multiple of 90 degrees becomes a rotatable one).
Patterns copy the entities and the relations among them (not `fixed`), so a patterned slot stays a slot; the copies are independent of the original (no dynamic pattern: editing the original does not move the copies).
Move, rotate and scale act in place and then re-solve, so relations to entities that were not moved pull the moved ones back (and a failure restores everything).
Convert entities: edges of an OpenCASCADE shape (indexes or the pick descriptors of axiom.engines.picking) are projected along the sketch plane's normal. Straight edges become lines, circles parallel to the plane become circles or arcs, a whole circle on a tilted plane becomes the exact ellipse, anything else (B-splines, partial tilted arcs) becomes a fit-point spline through points within CONVERT_DEFLECTION_MM of the edge. The copies are not linked: they do not follow later changes of the part.
Offset of chains: lines, arcs and splines joined end to end. Inner corners are trimmed to the crossing of the offset curves, outer corners are rounded with an arc of the offset radius about the old corner (corners="round") or extended to a sharp miter (corners="miter"); the offsets of lines and arcs are exact. Splines are offset by sampling (normal to the curve) into a new fit-point spline whose distance from the original is d within OFFSET_TOL_MM, tolerance reported in Sketch.last_note; a spline joined to a line or arc at a corner is always rounded.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # relation copies
import math  # geometry

from . import sketch_geom as _geom  # arcs, splines, edges
from . import sketch_corners as _corners  # intersections of lines and circles

CONVERT_DEFLECTION_MM = 0.02  # chord deflection used to sample curved edges that become splines
OFFSET_TOL_MM = 0.01  # a sampled spline offset stays within this of the true offset distance
SCALED_DIMENSIONS = ("length", "radius", "diameter", "distance", "hdist", "vdist", "major", "minor")  # dimensions that scale with the geometry


# ---- transforms ------------------------------------------------------------------------------
def _mapper(rot_deg: float, scale: float, centre, shift):  # point map p -> centre + scale * R (p - centre) + shift
    c, s = math.cos(math.radians(rot_deg)), math.sin(math.radians(rot_deg))  # turn

    def f(x: float, y: float) -> tuple[float, float]:  # map one point
        dx, dy = x - centre[0], y - centre[1]  # relative
        return (centre[0] + scale * (c * dx - s * dy) + shift[0], centre[1] + scale * (s * dx + c * dy) + shift[1])  # moved

    return f  # function


def _fields(e, f, rot: float, scale: float) -> dict:  # the numbers of entity e after the transform (without creating anything)
    k = e.kind  # kind
    out = {"kind": k, "pts": [list(q) for q in e.pts], "rotatable": e.rotatable, "meta": copy.deepcopy(e.meta)}  # defaults
    if k == "line":  # two end points
        (out["a"], out["b"]), (out["c"], out["d"]), out["e"] = f(e.a, e.b), f(e.c, e.d), 0.0  # ends
    elif k == "circle":  # centre and radius
        (out["a"], out["b"]), out["c"], out["d"], out["e"] = f(e.a, e.b), e.c * scale, 0.0, 0.0  # numbers
    elif k == "arc":  # centre, radius, angles
        (out["a"], out["b"]), out["c"], out["d"], out["e"] = f(e.a, e.b), e.c * scale, (e.d + rot) % 360.0, (e.e + rot) % 360.0  # numbers
    elif k == "ellipse":  # centre, axes, rotation
        (out["a"], out["b"]), out["c"], out["d"], out["e"] = f(e.a, e.b), e.c * scale, e.d * scale, (e.e + rot) % 180.0  # numbers
    elif k == "rect":  # rectangle
        quarter = abs(rot / 90.0 - round(rot / 90.0)) < 1e-9  # a multiple of 90 degrees
        if e.rotatable:  # turned rectangle: keeps being one
            (out["a"], out["b"]), out["c"], out["d"], out["e"] = f(e.a, e.b), e.c * scale, e.d * scale, (e.e + rot) % 360.0  # numbers
        elif quarter:  # still axis aligned: opposite corners
            cs = _geom.rect_corners(e)  # corners
            p0, p2 = f(*cs[0]), f(*cs[2])  # opposite corners
            out["a"], out["b"], out["c"], out["d"], out["e"] = p0[0], p0[1], p2[0] - p0[0], p2[1] - p0[1], 0.0  # numbers
        else:  # becomes a rotatable rectangle
            (out["a"], out["b"]), out["c"], out["d"], out["e"], out["rotatable"] = f(e.a, e.b), e.c * scale, e.d * scale, rot % 360.0, True  # numbers
    elif k == "spline":  # fit points
        out["a"] = out["b"] = out["c"] = out["d"] = out["e"] = 0.0  # unused
        out["pts"] = [list(f(q[0], q[1])) for q in e.pts]  # points
    elif k == "text":  # position, height, turn
        (out["a"], out["b"]), out["c"], out["d"], out["e"] = f(e.a, e.b), e.c * scale, 0.0, (e.e + rot) % 360.0  # numbers
    else:  # unknown
        raise ValueError(f"A {k} cannot be moved, rotated or scaled")  # clear error
    return out  # numbers


def _clone(sketch, e, f, rot: float, scale: float):  # a transformed copy added to the sketch
    d = _fields(e, f, rot, scale)  # numbers
    new = sketch.add(d["kind"], d["a"], d["b"], d["c"], d["d"], d["e"])  # new entity
    new.pts, new.rotatable, new.meta, new.construction = d["pts"], d["rotatable"], d["meta"], e.construction  # the rest
    return new  # entity


def _copy_relations(sketch, mapping: dict, rot: float, scale: float) -> int:  # copy the relations among copied entities; returns how many were copied
    n = 0  # count
    plain_rect = {e.id for e in sketch.entities if e.kind == "rect" and not e.rotatable}  # sides change names when turned
    for r in list(sketch.relations):  # each relation
        if r["kind"] in ("fixed", "pin") or not set(r["ents"]) <= set(mapping):  # not wholly inside the set
            continue  # skip
        if abs(rot) > 1e-9 and (set(r["ents"]) & plain_rect):  # a turned axis-aligned rectangle's side names change meaning
            continue  # skip
        new = copy.deepcopy(r)  # copy
        new["ents"] = [mapping[i].id for i in r["ents"]]  # new entities
        if "value" in new and r["kind"] in SCALED_DIMENSIONS and scale != 1.0:  # sizes scale
            new["value"] = float(new["value"]) * abs(scale)  # scaled
        sketch.relations.append(new)  # keep
        n += 1  # count
    return n  # copied


# ---- move, copy, rotate, scale -----------------------------------------------------------------
class _Backup:  # the numbers of entities and the relations, to undo a failed edit
    def __init__(self, sketch, ents) -> None:  # record
        self.sketch, self.ents = sketch, list(ents)  # data
        self.state = [(e, e.kind, e.a, e.b, e.c, e.d, e.e, [list(q) for q in e.pts], e.rotatable, copy.deepcopy(e.meta)) for e in self.ents]  # numbers
        self.relations = copy.deepcopy(sketch.relations)  # relations

    def restore(self) -> None:  # undo
        for e, k, a, b, c, d, ee, pts, rot, meta in self.state:  # each entity
            e.kind, e.a, e.b, e.c, e.d, e.e, e.pts, e.rotatable, e.meta = k, a, b, c, d, ee, pts, rot, meta  # numbers
        self.sketch.relations = self.relations  # relations


def transform_in_place(sketch, ents: list, rot_deg: float = 0.0, scale: float = 1.0, centre=(0.0, 0.0), shift=(0.0, 0.0)) -> object:  # move, rotate and scale entities where they are, then re-solve
    if scale <= 0:  # nonsense
        raise ValueError("The scale factor must be greater than zero")  # clear error
    if not ents:  # nothing
        raise ValueError("Pick at least one entity")  # clear error
    f = _mapper(rot_deg, scale, centre, shift)  # point map
    backup = _Backup(sketch, ents)  # undo
    try:  # work
        for e in ents:  # each entity
            d = _fields(e, f, rot_deg, scale)  # new numbers
            e.kind, e.a, e.b, e.c, e.d, e.e, e.pts, e.rotatable, e.meta = d["kind"], d["a"], d["b"], d["c"], d["d"], d["e"], d["pts"], d["rotatable"], d["meta"]  # apply
        ids = {e.id for e in ents}  # moved set
        for r in sketch.relations:  # sizes scale with the geometry
            if scale != 1.0 and "value" in r and r["kind"] in SCALED_DIMENSIONS and set(r["ents"]) <= ids:  # inside the set
                r["value"] = float(r["value"]) * scale  # scaled
        res = sketch.solve() if sketch.relations else None  # relations to other entities pull the moved ones back
        if res is not None and not res.ok:  # cannot hold
            raise ValueError("The move conflicts with the relations: " + res.message)  # clear error
    except ValueError:  # undo
        backup.restore()  # back
        raise  # report
    return res  # result (None without relations)


def copy_entities(sketch, ents: list, dx: float = 0.0, dy: float = 0.0, rot_deg: float = 0.0, scale: float = 1.0, centre=(0.0, 0.0)) -> list:  # independent copies, moved by (dx, dy) after turning about `centre`
    if scale <= 0:  # nonsense
        raise ValueError("The scale factor must be greater than zero")  # clear error
    f = _mapper(rot_deg, scale, centre, (dx, dy))  # point map
    mapping = {e.id: _clone(sketch, e, f, rot_deg, scale) for e in ents}  # copies
    kept = _copy_relations(sketch, mapping, rot_deg, scale)  # their relations
    sketch.last_note = f"{kept} relation(s) copied with the entities"  # report
    return list(mapping.values())  # new entities


# ---- patterns --------------------------------------------------------------------------------------
def linear_pattern(sketch, ents: list, count: int, dx: float, dy: float, rows: int = 1, row_dx: float = 0.0, row_dy: float = 0.0) -> list:  # copies at i*(dx, dy) + j*(row_dx, row_dy); the originals stay (count and rows include them)
    if count < 1 or rows < 1 or count * rows < 2:  # nothing to add
        raise ValueError("A pattern needs at least two places (count times rows)")  # clear error
    if count * rows > 400:  # runaway
        raise ValueError("A sketch pattern is limited to 400 places")  # clear error
    if math.hypot(dx, dy) < 1e-9 and (rows == 1 or math.hypot(row_dx, row_dy) < 1e-9):  # copies on top of each other
        raise ValueError("The spacing of the pattern is zero")  # clear error
    made = []  # new entities
    total = 0  # relations copied
    for j in range(rows):  # each row
        for i in range(count):  # each place
            if i == 0 and j == 0:  # the original
                continue  # skip
            made += copy_entities(sketch, ents, i * dx + j * row_dx, i * dy + j * row_dy)  # copy
            total += int(sketch.last_note.split()[0])  # relations
    sketch.last_note = f"Linear pattern: {count * rows - 1} copies, {total} relation(s) copied"  # report
    return made  # new entities


def circular_pattern(sketch, ents: list, count: int, centre, total_angle: float = 360.0) -> list:  # copies turned about a centre; a full circle spaces `count` places evenly, otherwise the first and last places are total_angle apart
    if count < 2:  # nothing to add
        raise ValueError("A pattern needs at least two places")  # clear error
    if count > 400:  # runaway
        raise ValueError("A sketch pattern is limited to 400 places")  # clear error
    step = total_angle / count if abs(abs(total_angle) - 360.0) < 1e-9 else total_angle / (count - 1)  # angle between places
    made, total = [], 0  # results
    for k in range(1, count):  # each copy
        made += copy_entities(sketch, ents, 0.0, 0.0, k * step, 1.0, centre)  # turned copy
        total += int(sketch.last_note.split()[0])  # relations
    sketch.last_note = f"Circular pattern: {count - 1} copies every {step:g} degrees, {total} relation(s) copied"  # report
    return made  # new entities


# ---- convert entities -----------------------------------------------------------------------------------
def convert_edges(sketch, shape, picks=None, plane=None) -> list:  # project edges of a shape onto the sketch plane; picks are edge indexes or pick descriptors (None = every edge)
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection  # sampling
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line  # types
    from .picking import Topology  # numbering and descriptors
    plane = plane or sketch.placement()  # where the sketch sits
    topo = Topology(shape)  # numbered edges
    indexes = []  # edge numbers
    for p in (picks if picks is not None else range(len(topo.edge_shapes))):  # each pick
        indexes.append(topo.resolve(p) if isinstance(p, dict) else int(p))  # descriptor or index
    made, skipped = [], 0  # results
    nrm = plane.normal  # projection direction

    def loc(p) -> tuple[float, float]:  # world point to sketch coordinates
        u, v, _w = plane.to_local((p.X(), p.Y(), p.Z()))  # components
        return u, v  # projected

    for i in dict.fromkeys(indexes):  # each edge once
        curve = BRepAdaptor_Curve(topo.edge_shapes[i])  # its curve
        t0, t1 = curve.FirstParameter(), curve.LastParameter()  # parameter range
        kind = curve.GetType()  # line, circle, other
        p0, p1 = loc(curve.Value(t0)), loc(curve.Value(t1))  # end points
        if kind == GeomAbs_Line:  # straight
            if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1e-7:  # edge along the normal: a point
                skipped += 1  # nothing to draw
                continue  # next
            made.append(sketch.add("line", *p0, *p1))  # line
        elif kind == GeomAbs_Circle:  # circle or arc
            circ = curve.Circle()  # circle
            ax = circ.Axis().Direction()  # its normal
            cosang = abs(ax.X() * nrm[0] + ax.Y() * nrm[1] + ax.Z() * nrm[2])  # between the planes
            c = loc(circ.Location())  # centre
            r = circ.Radius()  # radius
            full = abs((t1 - t0) - 2 * math.pi) < 1e-7  # whole circle
            if cosang > 1 - 1e-9:  # parallel to the sketch plane: true circle or arc
                if full:  # circle
                    made.append(sketch.add("circle", c[0], c[1], r))  # circle
                else:  # arc through the end points and the middle
                    pm = loc(curve.Value((t0 + t1) / 2))  # middle
                    made.append(sketch.add_arc_3pt(p0, pm, p1))  # arc
            elif full and cosang > 1e-6:  # tilted whole circle: exact ellipse
                m = (nrm[1] * ax.Z() - nrm[2] * ax.Y(), nrm[2] * ax.X() - nrm[0] * ax.Z(), nrm[0] * ax.Y() - nrm[1] * ax.X())  # line where the planes meet
                mu, mv = plane.to_local((plane.origin[0] + m[0], plane.origin[1] + m[1], plane.origin[2] + m[2]))[:2]  # its direction in the sketch
                made.append(sketch.add_ellipse(c[0], c[1], r, r * cosang, math.degrees(math.atan2(mv, mu))))  # ellipse
            else:  # tilted arc: spline
                made.append(_sampled_spline(sketch, curve, loc))  # spline
        else:  # B-spline and anything else
            made.append(_sampled_spline(sketch, curve, loc))  # spline
    for e in made:  # remember where they came from
        e.meta["converted"] = True  # flag
    sketch.last_note = f"Converted {len(made)} edge(s); {skipped} edge(s) along the sketch normal projected to a point and were skipped. The copies are not linked to the part." + ""  # report
    return made  # new entities


def _sampled_spline(sketch, curve, loc):  # a fit-point spline through points of an edge, chord deflection at most CONVERT_DEFLECTION_MM
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection  # sampling
    smp = GCPnts_QuasiUniformDeflection(curve, CONVERT_DEFLECTION_MM)  # points
    pts = [loc(smp.Value(k)) for k in range(1, smp.NbPoints() + 1)] if smp.IsDone() else [loc(curve.Value(curve.FirstParameter())), loc(curve.Value(curve.LastParameter()))]  # points
    clean = [pts[0]]  # drop points that coincide after projection
    for q in pts[1:]:  # each
        if math.hypot(q[0] - clean[-1][0], q[1] - clean[-1][1]) > 1e-6:  # a new place
            clean.append(q)  # keep
    if len(clean) < 2:  # a point
        raise ValueError("An edge projects to a single point")  # clear error
    ux, uy = _unit(clean[-1][0] - clean[0][0], clean[-1][1] - clean[0][1]) if math.hypot(clean[-1][0] - clean[0][0], clean[-1][1] - clean[0][1]) > 1e-6 else _unit(clean[1][0] - clean[0][0], clean[1][1] - clean[0][1])  # a direction to test straightness against
    if all(abs((q[0] - clean[0][0]) * -uy + (q[1] - clean[0][1]) * ux) < 1e-7 for q in clean):  # a curve seen edge-on projects to a straight segment
        along = [(q[0] - clean[0][0]) * ux + (q[1] - clean[0][1]) * uy for q in clean]  # positions along it
        lo, hi = clean[along.index(min(along))], clean[along.index(max(along))]  # extremes
        return sketch.add("line", *lo, *hi)  # one line
    return sketch.add_spline(clean)  # spline


# ---- offsets of chains and splines ---------------------------------------------------------------------------------
def _unit(x: float, y: float) -> tuple[float, float]:  # unit vector
    n = math.hypot(x, y) or 1.0  # length
    return x / n, y / n  # unit


def edge_chain(entities: list, start) -> tuple[list, bool]:  # lines, arcs and splines joined end to end through `start`: ([(entity, forward)], closed); a T-junction ends the chain
    pool = [e for e in entities if e.kind in _geom.EDGE_KINDS and not e.construction and e is not start]  # candidates
    chain = [(start, True)]  # edges so far
    head, tail = _geom.edge_ends(start)  # ends
    first = head  # where the chain began
    while pool:  # grow at the tail
        for e in pool:  # find a neighbour
            a, b = _geom.edge_ends(e)  # its ends
            if _geom._same(a, tail):  # starts at the tail
                chain.append((e, True))  # forward
                tail = b  # new tail
            elif _geom._same(b, tail):  # ends at the tail
                chain.append((e, False))  # drawn backwards
                tail = a  # new tail
            else:  # not touching
                continue  # next
            pool.remove(e)  # used
            break  # restart
        else:  # nothing touches
            break  # stop
        if _geom._same(tail, first) and len(chain) >= 2:  # closed
            return chain, True  # done
    while pool:  # grow at the head
        for e in pool:  # find a neighbour
            a, b = _geom.edge_ends(e)  # its ends
            if _geom._same(b, head):  # ends at the head
                chain.insert(0, (e, True))  # forward
                head = a  # new head
            elif _geom._same(a, head):  # starts at the head
                chain.insert(0, (e, False))  # backwards
                head = b  # new head
            else:  # not touching
                continue  # next
            pool.remove(e)  # used
            break  # restart
        else:  # nothing touches
            break  # stop
    return chain, False  # open chain


def _piece(e, fwd: bool) -> dict:  # one edge as a travelled piece
    if e.kind == "line":  # line
        p0, p1 = ((e.a, e.b), (e.c, e.d)) if fwd else ((e.c, e.d), (e.a, e.b))  # travel order
        return {"k": "line", "p0": p0, "p1": p1}  # piece
    if e.kind == "arc":  # arc: travelled anticlockwise when drawn forward
        sweep = _geom.arc_sweep(e)  # sweep
        if fwd:  # anticlockwise
            return {"k": "arc", "c": (e.a, e.b), "r": e.c, "a0": e.d % 360.0, "sw": sweep}  # piece
        return {"k": "arc", "c": (e.a, e.b), "r": e.c, "a0": e.e % 360.0, "sw": -sweep}  # clockwise
    pts = [tuple(q) for q in e.pts]  # fit points
    return {"k": "spline", "pts": pts if fwd else pts[::-1]}  # piece


def _ends(pc: dict) -> tuple[tuple[float, float], tuple[float, float]]:  # start and end of a piece
    if pc["k"] == "line":  # line
        return pc["p0"], pc["p1"]  # ends
    if pc["k"] == "arc":  # arc
        c, r = pc["c"], pc["r"]  # centre and radius
        return tuple((c[0] + r * math.cos(math.radians(a)), c[1] + r * math.sin(math.radians(a))) for a in (pc["a0"], pc["a0"] + pc["sw"]))  # ends
    return pc["pts"][0], pc["pts"][-1]  # spline


def _side(pc: dict, toward) -> float:  # +1 when the point is left of the travel direction of the piece, else -1
    if pc["k"] == "line":  # line
        ux, uy = _unit(pc["p1"][0] - pc["p0"][0], pc["p1"][1] - pc["p0"][1])  # direction
        return 1.0 if ux * (toward[1] - pc["p0"][1]) - uy * (toward[0] - pc["p0"][0]) >= 0 else -1.0  # side
    if pc["k"] == "arc":  # arc
        inside = math.hypot(toward[0] - pc["c"][0], toward[1] - pc["c"][1]) < pc["r"]  # nearer the centre
        left = inside if pc["sw"] > 0 else not inside  # anticlockwise travel has the centre on its left
        return 1.0 if left else -1.0  # side
    smp = _geom.spline_samples([list(q) for q in pc["pts"]])  # curve
    best = min(range(len(smp) - 1), key=lambda i: _seg_dist(toward, smp[i], smp[i + 1]))  # nearest piece
    ux, uy = _unit(smp[best + 1][0] - smp[best][0], smp[best + 1][1] - smp[best][1])  # direction
    return 1.0 if ux * (toward[1] - smp[best][1]) - uy * (toward[0] - smp[best][0]) >= 0 else -1.0  # side


def _seg_dist(p, a, b) -> float:  # point to segment distance
    dx, dy = b[0] - a[0], b[1] - a[1]  # direction
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy or 1.0)))  # projection
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)  # distance


def offset_spline_points(pts: list, dist: float, side: float, tol: float = OFFSET_TOL_MM) -> tuple[list, float, int]:  # fit points of the offset of a spline, the largest error of the offset distance, and the number of points used
    curve = _geom.SplineCurve(pts)  # exact curve
    ref = curve.samples(48)  # a fine polyline of the original for the error test
    total = curve.length_param  # parameter length
    n = max(8, 2 * len(pts))  # first guess
    last_err, best = float("inf"), None  # results
    while True:  # refine until within tolerance
        cand = []  # offset points
        for k in range(n + 1):  # uniform in the chord parameter
            t = total * k / n  # parameter
            x, y = curve.point(t)  # point
            tx, ty = curve.tangent(t)  # slope
            ux, uy = _unit(tx, ty)  # direction
            cand.append((x - side * dist * uy, y + side * dist * ux))  # left normal times side times distance
        off = _geom.SplineCurve(cand).samples(4)  # the new curve (fit points included)
        err = max(abs(min(_seg_dist(q, ref[i], ref[i + 1]) for i in range(len(ref) - 1)) - dist) for q in off)  # distance error against the original
        best, last_err = cand, err  # keep
        if err <= tol or n >= 160:  # good enough or limit
            break  # stop
        n *= 2  # more points
    if last_err > max(5 * tol, 0.1 * dist):  # loops: the distance exceeds the radius of curvature
        raise ValueError("The offset distance is larger than the radius of curvature of the spline on the inner side, so the offset would fold over itself. Use a smaller distance.")  # clear error
    return best, last_err, n + 1  # result


def _carrier(pc: dict):  # line or circle carrier of a piece (None for splines)
    if pc["k"] == "line":  # line
        return ("line", pc["p0"], _unit(pc["p1"][0] - pc["p0"][0], pc["p1"][1] - pc["p0"][1]))  # carrier
    if pc["k"] == "arc":  # arc
        return ("circ", pc["c"], pc["r"])  # carrier
    return None  # spline


def _pos(pc: dict, p) -> float:  # distance (mm for lines, degrees for arcs) along the piece from its start to the point's foot
    if pc["k"] == "line":  # line
        ux, uy = _unit(pc["p1"][0] - pc["p0"][0], pc["p1"][1] - pc["p0"][1])  # direction
        return (p[0] - pc["p0"][0]) * ux + (p[1] - pc["p0"][1]) * uy  # along
    ang = math.degrees(math.atan2(p[1] - pc["c"][1], p[0] - pc["c"][0]))  # angle
    d = ((ang - pc["a0"]) * (1.0 if pc["sw"] > 0 else -1.0)) % 360.0  # travelled angle
    return d if d <= 180.0 + abs(pc["sw"]) / 2 else d - 360.0  # wrapped so that "before the start" is negative


def _length(pc: dict) -> float:  # extent in the units of _pos
    if pc["k"] == "line":  # line
        return math.hypot(pc["p1"][0] - pc["p0"][0], pc["p1"][1] - pc["p0"][1])  # mm
    if pc["k"] == "spline":  # polyline length of the fit points
        return sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(pc["pts"], pc["pts"][1:]))  # mm
    return abs(pc["sw"])  # degrees


def _set_end(pc: dict, p) -> None:  # move the end of a piece to a point on its carrier
    if pc["k"] == "line":  # line
        pc["p1"] = p  # end
    else:  # arc
        ang = math.degrees(math.atan2(p[1] - pc["c"][1], p[0] - pc["c"][0]))  # angle
        pc["sw"] = math.copysign(((ang - pc["a0"]) * (1.0 if pc["sw"] > 0 else -1.0)) % 360.0, pc["sw"])  # new signed sweep


def _set_start(pc: dict, p) -> None:  # move the start of a piece to a point on its carrier
    if pc["k"] == "line":  # line
        pc["p0"] = p  # start
    else:  # arc: keep the end angle
        end = pc["a0"] + pc["sw"]  # end angle
        ang = math.degrees(math.atan2(p[1] - pc["c"][1], p[0] - pc["c"][0]))  # new start
        pc["a0"] = ang % 360.0  # start
        pc["sw"] = math.copysign(((end - ang) * (1.0 if pc["sw"] > 0 else -1.0)) % 360.0, pc["sw"])  # sweep


def offset_chain(sketch, ent, distance: float, toward=None, corners: str = "round") -> list:  # offset a whole chain (or a lone spline): new entities, joined; the original stays
    if corners not in ("round", "miter"):  # nonsense
        raise ValueError("corners must be 'round' or 'miter'")  # clear error
    dist = abs(distance)  # size
    if dist <= 0:  # nothing
        raise ValueError("The offset distance must be greater than zero")  # clear error
    if ent.kind not in _geom.EDGE_KINDS:  # no chain
        raise ValueError(f"A {ent.kind} is not part of a chain (lines, arcs and splines only)")  # clear error
    chain, closed = edge_chain(sketch.entities, ent)  # the chain
    pieces = [_piece(e, f) for e, f in chain]  # travelled pieces
    base = pieces[next(i for i, (e, _f) in enumerate(chain) if e is ent)]  # the picked piece
    side = _side(base, toward) if toward is not None else (1.0 if distance >= 0 else -1.0)  # left or right of the travel direction
    notes = []  # tolerance remarks
    off = []  # offset pieces
    for pc in pieces:  # offset each
        if pc["k"] == "line":  # parallel
            ux, uy = _unit(pc["p1"][0] - pc["p0"][0], pc["p1"][1] - pc["p0"][1])  # direction
            n = (-uy * side * dist, ux * side * dist)  # shift
            off.append({"k": "line", "p0": (pc["p0"][0] + n[0], pc["p0"][1] + n[1]), "p1": (pc["p1"][0] + n[0], pc["p1"][1] + n[1]), "u": (ux, uy)})  # piece (with its travel direction, to catch a piece that trimming turns round)
        elif pc["k"] == "arc":  # concentric
            r = pc["r"] - side * dist if pc["sw"] > 0 else pc["r"] + side * dist  # anticlockwise travel has its left side inside
            if r <= 1e-9:  # collapsed
                raise ValueError("The offset distance is larger than the radius of an arc in the chain on its inner side")  # clear error
            off.append({"k": "arc", "c": pc["c"], "r": r, "a0": pc["a0"], "sw": pc["sw"]})  # piece
        else:  # spline by sampling
            pts, err, n_pts = offset_spline_points([list(q) for q in pc["pts"]], dist, side)  # new fit points
            off.append({"k": "spline", "pts": pts})  # piece
            notes.append(f"spline offset sampled with {n_pts} points, distance within {err:.4f} mm of {dist:g} mm")  # tolerance
    joints = range(len(off)) if closed else range(len(off) - 1)  # joints between a piece and the next
    fills = []  # arcs that round outer corners
    for i in joints:  # each corner
        a, b = off[i], off[(i + 1) % len(off)]  # the two pieces
        ea, sb = _ends(a)[1], _ends(b)[0]  # end of the first, start of the second
        if math.hypot(ea[0] - sb[0], ea[1] - sb[1]) <= 1e-7:  # already joined (smooth joints)
            continue  # nothing to do
        v = _ends(pieces[i])[1]  # the old corner
        ca, cb = _carrier(a), _carrier(b)  # carriers
        hit = None  # crossing
        if ca is not None and cb is not None:  # lines and arcs: crossing of the offsets
            cands = _corners._meet(ca, cb)  # candidates
            if cands:  # nearest the old corner
                hit = min(cands, key=lambda q: math.hypot(q[0] - v[0], q[1] - v[1]))  # nearest
        if hit is not None:  # classify
            la, lb = _length(a), _length(b)  # extents
            pa, pb = _pos(a, hit), _pos(b, hit)  # where along each
            if 1e-9 < pa <= la + 1e-7 and -1e-7 <= pb < lb - 1e-9:  # both overshoot: inner corner, trim
                _set_end(a, hit)  # shorten the first
                _set_start(b, hit)  # shorten the second
                continue  # done
            if pa <= 1e-9 or pb >= lb - 1e-9:  # the crossing lies behind the start of the first piece or beyond the end of the second: the offset has eaten a whole segment
                raise ValueError("The offset distance is too large for this chain: a segment disappears at an inner corner")  # clear error
            if corners == "miter" and pa > la - 1e-7 and pb < 1e-7:  # both fall short: outer corner, extend to a sharp point
                _set_end(a, hit)  # lengthen the first
                _set_start(b, hit)  # lengthen the second
                continue  # done
        a1 = math.degrees(math.atan2(ea[1] - v[1], ea[0] - v[0]))  # round the outer corner: arc about the old corner
        a2 = math.degrees(math.atan2(sb[1] - v[1], sb[0] - v[0]))  # to the start of the next
        sweep = (a2 - a1 + 180.0) % 360.0 - 180.0  # shorter way round
        fills.append((i, {"k": "arc", "c": v, "r": dist, "a0": a1 % 360.0, "sw": sweep}))  # fill arc
    for pc in off:  # check what is left
        flipped = pc["k"] == "line" and (pc["p1"][0] - pc["p0"][0]) * pc["u"][0] + (pc["p1"][1] - pc["p0"][1]) * pc["u"][1] <= 1e-9  # trimmed past its own end: it now runs backwards
        if flipped or _length(pc) <= 1e-7 or (pc["k"] == "arc" and pc["sw"] == 0):  # collapsed
            raise ValueError("The offset distance is too large for this chain: a segment disappears at an inner corner")  # clear error
    made = []  # new entities

    def build(pc: dict):  # an entity from a piece
        if pc["k"] == "line":  # line
            return sketch.add("line", *pc["p0"], *pc["p1"])  # line
        if pc["k"] == "arc":  # arc
            a0, a1 = (pc["a0"], pc["a0"] + pc["sw"]) if pc["sw"] > 0 else (pc["a0"] + pc["sw"], pc["a0"])  # anticlockwise range
            return sketch.add_arc(pc["c"][0], pc["c"][1], pc["r"], a0, a1)  # arc
        return sketch.add_spline(pc["pts"])  # spline

    fill_after = dict(fills)  # corner index -> fill arc
    for i, pc in enumerate(off):  # in chain order
        made.append(build(pc))  # the piece
        if i in fill_after:  # round corner after it
            made.append(build(fill_after[i]))  # the arc
    sketch.last_note = "; ".join([f"Offset of a chain of {len(chain)} edge(s), {'closed' if closed else 'open'}, corners {corners}"] + notes)  # report
    return made  # new entities
