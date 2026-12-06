"""Feature-based solid modelling on OpenCASCADE (OCP): a part is an ordered list of features (extrude, revolve, hole, fillet, chamfer, patterns, mirror, shell) that is rebuilt from the top. Exact B-rep geometry, so volumes and mass properties are exact for the shapes built."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from .sketch import Sketch  # Axiom sketches feed the extrude and revolve features

LIMITS = "Exact OpenCASCADE solids. Edges and faces are chosen by rule (for example 'top' or 'vertical') or by clicking them in the 3D view; clicked picks are stored with a persistent name from the kernel operation history (topo_names.py) plus a descriptor (type, position, direction, size) that is the fallback for older picks and unknown names. Sketch relations are solved in the sketch (lines, circles, arcs), not in 3D."  # honest limits
EPS = 1e-6  # geometric tolerance, mm


class FeatureError(ValueError):  # a feature could not be built; the message says which one and why
    pass


def _s(cls, name):  # static method, called name_s in OCP up to 7.x and plain name in 8.x
    return getattr(cls, name + "_s", None) or getattr(cls, name)


@dataclass  # plain record
class Feature:  # one step in the part's history
    kind: str  # extrude, revolve, hole, fillet, chamfer, linear_pattern, circular_pattern, mirror, shell
    name: str  # shown in the feature tree
    p: dict = field(default_factory=dict)  # parameters (mm, degrees)
    suppressed: bool = False  # skipped when rebuilding

    def to_dict(self) -> dict:  # for saving
        return asdict(self)  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "Feature":  # from saved data
        return cls(d["kind"], d["name"], dict(d.get("p", {})), bool(d.get("suppressed", False)))  # rebuild


# ---- small OpenCASCADE helpers ------------------------------------------------------
def bbox(shape) -> tuple[float, float, float, float, float, float]:  # xmin, ymin, zmin, xmax, ymax, zmax
    from OCP.Bnd import Bnd_Box  # box
    from OCP.BRepBndLib import BRepBndLib  # bounding box of a shape
    box = Bnd_Box()  # container
    _s(BRepBndLib, "Add")(shape, box)  # fill it
    lo, hi = box.CornerMin(), box.CornerMax()  # corners (Bnd_Box.Get() cannot be converted to Python in OCP 8)
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())  # six numbers


def volume(shape) -> float:  # volume in mm^3
    from OCP.BRepGProp import BRepGProp  # property tools
    from OCP.GProp import GProp_GProps  # container
    props = GProp_GProps()  # container
    _s(BRepGProp, "VolumeProperties")(shape, props)  # compute
    return props.Mass()  # volume


def _unique(shape, kind_enum, kind_name: str) -> list:  # every distinct sub-shape of one kind (an explorer visits shared edges once per face)
    from OCP.TopExp import TopExp_Explorer  # walker
    out = []  # distinct shapes
    ex = TopExp_Explorer(shape, kind_enum)  # walk
    while ex.More():  # each hit
        cur = _cast(kind_name, ex.Current())  # typed shape
        if not any(cur.IsSame(o) for o in out):  # not seen yet
            out.append(cur)  # keep it
        ex.Next()  # next
    return out  # list


def _edges(shape) -> list:  # every distinct edge
    from OCP.TopAbs import TopAbs_EDGE  # edge type
    return _unique(shape, TopAbs_EDGE, "Edge")  # edges


def _faces(shape) -> list:  # every distinct face
    from OCP.TopAbs import TopAbs_FACE  # face type
    return _unique(shape, TopAbs_FACE, "Face")  # faces


def _cast(kind: str, shape):  # downcast a TopoDS_Shape to Edge, Face, ...
    from OCP.TopoDS import TopoDS  # casts
    return _s(TopoDS, kind)(shape)  # cast


import threading  # the naming context is per thread

_CTX = threading.local()  # .names (NameMap) and .feature (name of the feature being built) during a tracked build


def _trk():  # the active NameMap, or None outside a tracked build
    return getattr(_CTX, "names", None)  # may be missing


def _track(maker, inputs: list, suffix: str = "") -> None:  # carry persistent names through one kernel operation
    names = _trk()  # active map
    if names is not None:  # tracking
        names.transfer(maker, inputs, getattr(_CTX, "feature", "?"), suffix)  # history


def _fuse(a, b):  # union
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse  # boolean
    op = BRepAlgoAPI_Fuse(a, b)  # run
    _track(op, [a, b])  # names follow the history
    return op.Shape()  # result


def _cut(a, b):  # subtraction
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean
    op = BRepAlgoAPI_Cut(a, b)  # run
    _track(op, [a, b])  # names follow the history
    return op.Shape()  # result


def _transformed(shape, trsf, suffix: str | None = None):  # transformed copy whose faces and edges keep their names (copies of patterns get the pattern suffix)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    mk = BRepBuilderAPI_Transform(shape, trsf, True)  # copy
    _track(mk, [shape], getattr(_CTX, "suffix", "") if suffix is None else suffix)  # names
    return mk.Shape()  # result


def _translate(shape, dx: float, dy: float, dz: float):  # moved copy
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Trsf, gp_Vec  # geometry
    t = gp_Trsf()  # transform
    t.SetTranslation(gp_Vec(dx, dy, dz))  # move
    return _transformed(shape, t)  # copy


def _rotate_z(shape, cx: float, cy: float, degrees: float):  # copy turned about a vertical axis through (cx, cy)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetRotation(gp_Ax1(gp_Pnt(cx, cy, 0), gp_Dir(0, 0, 1)), math.radians(degrees))  # turn
    return _transformed(shape, t)  # copy


def _mirror(shape, plane: str, at: float):  # mirrored copy across x=at, y=at or z=at
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    normal, origin = {"x": (gp_Dir(1, 0, 0), gp_Pnt(at, 0, 0)), "y": (gp_Dir(0, 1, 0), gp_Pnt(0, at, 0)), "z": (gp_Dir(0, 0, 1), gp_Pnt(0, 0, at))}[plane]  # plane
    t = gp_Trsf()  # transform
    t.SetMirror(gp_Ax2(origin, normal))  # mirror
    return _transformed(shape, t)  # copy


# ---- sketch to faces ----------------------------------------------------------------
def sketch_faces(sketch: Sketch, z: float = 0.0) -> list:  # planar faces for every closed outline; circles stay exact
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire  # builders
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt  # geometry
    faces = []  # result
    for e in sketch.entities:  # circles first: exact
        if e.kind == "circle":  # circle
            edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(e.a, e.b, z), gp_Dir(0, 0, 1)), e.c)).Edge()  # circle edge
            faces.append(BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(edge).Wire(), True).Face())  # disc
    from .sketch import polygon_area  # signed area
    from .sketch_geom import edge_loops, loop_polygon  # chains of edges
    polys = []  # polygons from rectangles and line loops
    for e in sketch.entities:  # rectangles
        if e.kind == "rect":  # rectangle
            x0, x1 = sorted((e.a, e.a + e.c))  # x range
            y0, y1 = sorted((e.b, e.b + e.d))  # y range
            polys.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])  # corners
    loops = [lp for lp in edge_loops(sketch.entities) if any(e.kind != "line" for e, _f in lp)]  # chains with arcs or splines: exact curves
    polys += [loop_polygon(lp) for lp in edge_loops(sketch.entities) if all(e.kind == "line" for e, _f in lp)]  # pure line loops
    for lp in loops:  # build a wire from true arcs and splines
        wire = _loop_wire(lp, z)  # wire
        if wire is not None:  # usable
            faces.append(BRepBuilderAPI_MakeFace(wire, True).Face())  # face
    for poly in polys:  # each polygon
        if abs(polygon_area(poly)) < EPS:  # degenerate
            continue  # skip
        mp = BRepBuilderAPI_MakePolygon()  # wire builder
        for x, y in poly:  # corners
            mp.Add(gp_Pnt(x, y, z))  # point
        mp.Close()  # close it
        faces.append(BRepBuilderAPI_MakeFace(mp.Wire(), True).Face())  # face
    if not faces:  # nothing closed
        raise FeatureError("The sketch has no closed outline. Draw a rectangle, a circle or lines, arcs and splines that end where they started.")  # clear error
    return faces  # faces


def _loop_wire(loop, z: float):  # exact OpenCASCADE wire for a closed chain of lines, arcs and splines (None when degenerate)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire  # builders
    from OCP.GC import GC_MakeArcOfCircle  # arc through three points
    from OCP.GeomAPI import GeomAPI_Interpolate  # fit-point spline
    from OCP.gp import gp_Pnt  # point
    try:  # OCP 8 keeps the array class in OCP.collections
        from OCP.collections import HArray1_gp_Pnt as TColgp_HArray1OfPnt  # point array
    except ImportError:  # older wheels
        from OCP.TColgp import TColgp_HArray1OfPnt  # point array
    from .sketch_geom import arc_point, arc_sweep, loop_nodes  # helpers
    nodes = loop_nodes(loop)  # join points, chain order
    mw = BRepBuilderAPI_MakeWire()  # wire
    for k, (e, fwd) in enumerate(loop):  # each edge
        p0, p1 = nodes[k], nodes[(k + 1) % len(nodes)]  # its ends in chain order (the joins are shared exactly)
        a, b = gp_Pnt(p0[0], p0[1], z), gp_Pnt(p1[0], p1[1], z)  # points
        if a.Distance(b) < EPS and e.kind != "spline":  # zero length
            continue  # skip
        if e.kind == "line":  # line
            edge = BRepBuilderAPI_MakeEdge(a, b).Edge()  # straight edge
        elif e.kind == "arc":  # arc: through the start, the middle and the end
            mid = arc_point(e, e.d + arc_sweep(e) / 2)  # middle point
            edge = BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(a, gp_Pnt(mid[0], mid[1], z), b).Value()).Edge()  # arc edge
        else:  # spline through the fit points (end points snapped to the joins)
            pts = [tuple(q) for q in e.pts]  # fit points
            if not fwd:  # drawn backwards
                pts = pts[::-1]  # flip
            pts[0], pts[-1] = p0, p1  # snap
            arr = TColgp_HArray1OfPnt(1, len(pts))  # array
            for i, (x, y) in enumerate(pts, start=1):  # fill
                arr.SetValue(i, gp_Pnt(x, y, z))  # point
            interp = GeomAPI_Interpolate(arr, False, 1e-6)  # interpolate
            interp.Perform()  # run
            edge = BRepBuilderAPI_MakeEdge(interp.Curve()).Edge()  # spline edge
        mw.Add(edge)  # join
    return mw.Wire() if mw.IsDone() else None  # wire


def _union(shapes: list):  # fuse a list of solids into one
    out = shapes[0]  # start
    for s in shapes[1:]:  # each other
        out = _fuse(out, s)  # add it
    return out  # result


def _sketch_of(p: dict) -> Sketch:  # sketch stored inside a feature
    return Sketch.from_dict(p["sketch"])  # rebuild


def _place(tool, sketch: Sketch):  # move a tool built in sketch coordinates (z = along the normal) onto the sketch's plane
    plane = sketch.placement()  # frame
    if plane.is_top():  # world XY: nothing to do
        return tool  # same
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetTransformation(gp_Ax3(gp_Pnt(*plane.origin), gp_Dir(*plane.normal), gp_Dir(*plane.x)))  # world -> sketch frame
    return _transformed(tool, t.Inverted(), "")  # sketch frame -> world, names kept


# ---- tools: the solid each feature adds or removes ----------------------------------
def _name_swept(maker, profile, j: int, first: str, last: str, sketch=None) -> None:  # name the faces of a prism or revolution: the two ends and one side per profile edge, by sketch entity number and role (not by order)
    names = _trk()  # active map
    if names is None:  # not tracking
        return  # nothing
    from OCP.TopAbs import TopAbs_FACE  # type test
    edges = _edges(profile)  # profile edges
    roles = None  # (entity, role) per edge
    if sketch is not None:  # stable naming
        from .topo_names import profile_roles  # geometric match
        roles = profile_roles(sketch, edges)  # roles
        j = min(r[0] for r in roles) if roles else j  # the outline is named by its lowest entity number
    base = f"{getattr(_CTX, 'feature', '?')}.o{j}"  # outline name
    for shp, tag in ((maker.FirstShape(), first), (maker.LastShape(), last)):  # the ends
        if shp.ShapeType() == TopAbs_FACE:  # a face
            names.add(shp, f"{base}.{tag}")  # name
    used: set[str] = set()  # names given in this outline
    for k, e in enumerate(edges):  # each profile edge
        label = f"e{roles[k][0]}.{roles[k][1]}" if roles else f"side{k}"  # entity and role, or order for old callers
        if label in used:  # two edges matched one entity piece
            label = f"{label}~{k}"  # keep unique
        used.add(label)  # taken
        for g in maker.Generated(e):  # side faces it swept
            if g.ShapeType() == TopAbs_FACE:  # a face
                names.add(g, f"{base}.{label}")  # name


def _tool_extrude(p: dict):  # solid swept from the sketch
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Vec  # vector
    depth = float(p["depth"])  # distance
    if depth <= 0:  # must go somewhere
        raise FeatureError("Extrude depth must be greater than zero")  # clear error
    z0 = float(p.get("z0", 0.0))  # start height
    solids = []  # one per outline
    sk = _sketch_of(p)  # sketch
    for j, f in enumerate(sketch_faces(sk, z0)):  # each outline
        mk = BRepPrimAPI_MakePrism(f, gp_Vec(0, 0, depth))  # sweep it
        _name_swept(mk, f, j, "bottom", "top", sk)  # semantic names: caps and one side face per sketch edge
        solids.append(mk.Shape())  # keep
    return _union(solids)  # one tool


def _tool_revolve(p: dict):  # solid revolved from the sketch about the sketch x or y axis
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol  # revolution
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt  # geometry
    angle = float(p.get("angle", 360.0))  # sweep angle
    if not 0 < angle <= 360:  # sensible range
        raise FeatureError("Revolve angle must be between 0 and 360 degrees")  # clear error
    axis = {"x": gp_Dir(1, 0, 0), "y": gp_Dir(0, 1, 0)}[p.get("axis", "y")]  # axis direction through the origin
    z0 = float(p.get("z0", 0.0))  # sketch height
    sk = _sketch_of(p)  # sketch
    faces = sketch_faces(sk, z0)  # profiles
    for f in faces:  # a profile that crosses the axis would overlap itself
        x0, y0, _z0, x1, y1, _z1 = bbox(f)  # extent
        lo, hi = (x0, x1) if p.get("axis", "y") == "y" else (y0, y1)  # distance range from the axis
        if lo < -1e-4 and hi > 1e-4:  # both sides
            raise FeatureError(f"The profile crosses the {p.get('axis', 'y')} axis. Draw it on one side of the axis only (for example from x = 0 outwards).")  # clear error
    solids = []  # one per profile
    for j, f in enumerate(faces):  # each profile
        mk = BRepPrimAPI_MakeRevol(f, gp_Ax1(gp_Pnt(0, 0, z0), axis), math.radians(angle))  # revolve
        _name_swept(mk, f, j, "start", "end", sk)  # semantic names
        solids.append(mk.Shape())  # keep
    return _union(solids)  # revolved tool


def _outer_wire(face):  # the outline of a face
    from OCP.BRepTools import BRepTools  # wire tools
    return _s(BRepTools, "OuterWire")(face)  # outer wire


def _tool_loft(p: dict):  # solid blended from the first outline of one sketch (at z0) to the first outline of another (at z0 + height)
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections  # lofting
    height = float(p["height"])  # distance between the two profiles
    if height <= 0:  # nonsense
        raise FeatureError("Loft height must be greater than zero")  # clear error
    z0 = float(p.get("z0", 0.0))  # start height
    fa = sketch_faces(_sketch_of(p), z0)[0]  # first profile
    fb = sketch_faces(Sketch.from_dict(p["sketch_b"]), z0 + height)[0]  # second profile
    loft = BRepOffsetAPI_ThruSections(True, p.get("style", "smooth") == "straight")  # solid, ruled when straight
    loft.AddWire(_outer_wire(fa))  # bottom
    loft.AddWire(_outer_wire(fb))  # top
    loft.Build()  # run
    if not loft.IsDone():  # failed
        raise FeatureError("The two profiles cannot be blended (try outlines with the same number of corners)")  # clear error
    return loft.Shape()  # solid


def _open_chain(sketch: Sketch) -> list[tuple[float, float]]:  # the sketch's lines joined into one open path (end points snap together)
    from .sketch import SNAP_MM  # snap distance
    lines = [e for e in sketch.entities if e.kind == "line"]  # path segments
    if not lines:  # nothing drawn
        raise FeatureError("The path sketch needs at least one line")  # clear error
    same = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1]) <= SNAP_MM  # touching
    first = lines.pop(0)  # start
    pts = [(first.a, first.b), (first.c, first.d)]  # points so far
    grown = True  # keep going
    while grown and lines:  # until no line touches an end
        grown = False  # assume done
        for ln in lines:  # each remaining line
            a, b = (ln.a, ln.b), (ln.c, ln.d)  # its ends
            if same(a, pts[-1]):  # continues the end
                pts.append(b)  # add
            elif same(b, pts[-1]):  # drawn backwards
                pts.append(a)  # add
            elif same(b, pts[0]):  # continues the start
                pts.insert(0, a)  # add
            elif same(a, pts[0]):  # drawn backwards at the start
                pts.insert(0, b)  # add
            else:  # not touching
                continue  # next
            lines.remove(ln)  # used
            grown = True  # keep going
            break  # restart
    if lines:  # something left over
        raise FeatureError("The path lines must join end to end into one path")  # clear error
    if len(pts) > 3 and same(pts[0], pts[-1]):  # closed loop
        raise FeatureError("The sweep path must be open (not a closed loop)")  # clear error
    return pts  # ordered points


def _tool_sweep(p: dict):  # solid made by moving the profile along a plan-view line path; the profile is drawn as (u, v): u sideways, v up, placed square to the path's first segment
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_RoundCorner, BRepBuilderAPI_Transform  # builders
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell  # sweep
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    z0 = float(p.get("z0", 0.0))  # path height
    pts = _open_chain(Sketch.from_dict(p["sketch_b"]))  # path points
    mp = BRepBuilderAPI_MakePolygon()  # path wire
    for x, y in pts:  # each point
        mp.Add(gp_Pnt(x, y, z0))  # add
    (x0, y0), (x1, y1) = pts[0], pts[1]  # first segment
    length = math.hypot(x1 - x0, y1 - y0)  # its length
    tx, ty = (x1 - x0) / length, (y1 - y0) / length  # direction along the path
    place = gp_Trsf()  # profile plane -> world
    place.SetTransformation(gp_Ax3(gp_Pnt(x0, y0, z0), gp_Dir(tx, ty, 0), gp_Dir(-ty, tx, 0)))  # world -> profile system
    place = place.Inverted()  # profile system -> world: u along the left normal, v up, normal along the path
    solids = []  # one per profile outline
    for face in sketch_faces(_sketch_of(p), 0.0):  # each outline
        shell = BRepOffsetAPI_MakePipeShell(mp.Wire())  # sweep along the path
        shell.SetTransitionMode(BRepBuilderAPI_RoundCorner)  # corners are rounded, not mitred
        shell.Add(BRepBuilderAPI_Transform(_outer_wire(face), place, True).Shape())  # profile at the start
        shell.Build()  # run
        if not shell.IsDone() or not shell.MakeSolid():  # failed
            raise FeatureError("The profile cannot be swept along this path (check that it is a closed outline and the path has no tight turns)")  # clear error
        solids.append(shell.Shape())  # keep it
    return _union(solids)  # one tool


def _tool_rib(p: dict):  # thin wall standing on each line of the sketch
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    t, depth = float(p["thickness"]), float(p["depth"])  # wall thickness and height
    if t <= 0 or depth <= 0:  # nonsense
        raise FeatureError("Rib thickness and height must be greater than zero")  # clear error
    z0 = float(p.get("z0", 0.0))  # start height
    lines = [e for e in _sketch_of(p).entities if e.kind == "line"]  # rib centre lines
    if not lines:  # nothing drawn
        raise FeatureError("A rib needs at least one line in its sketch")  # clear error
    walls = []  # one per line
    for e in lines:  # each line
        length = math.hypot(e.c - e.a, e.d - e.b)  # its length
        if length < EPS:  # degenerate
            continue  # skip
        nx, ny = -(e.d - e.b) / length * t / 2, (e.c - e.a) / length * t / 2  # half-thickness sideways
        mp = BRepBuilderAPI_MakePolygon()  # outline of the wall
        for x, y in ((e.a - nx, e.b - ny), (e.c - nx, e.d - ny), (e.c + nx, e.d + ny), (e.a + nx, e.b + ny)):  # corners
            mp.Add(gp_Pnt(x, y, z0))  # add
        mp.Close()  # close it
        walls.append(BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(mp.Wire(), True).Face(), gp_Vec(0, 0, depth)).Shape())  # prism
    if not walls:  # all degenerate
        raise FeatureError("A rib needs at least one line with a length")  # clear error
    return _union(walls)  # one tool


def _tool_hole(p: dict, top_z: float):  # drill, counterbore or countersink cutter at (x, y) from the top face down
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder  # primitives
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    x, y, d = float(p["x"]), float(p["y"]), float(p["d"])  # position and diameter
    depth = float(p["depth"]) if p.get("depth") else None  # None = through
    if d <= 0:  # sizes must be positive
        raise FeatureError("Hole diameter must be greater than zero")  # clear error
    z_bot = top_z - (depth if depth else 1e4)  # bottom of the drill
    up = gp_Dir(0, 0, 1)  # drill direction
    tool = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z_bot), up), d / 2, top_z - z_bot + 1).Shape()  # drill, sticking out of the top
    kind = p.get("type", "plain")  # style
    if kind == "counterbore":  # flat-bottomed recess
        cd, cdepth = float(p["cbore_d"]), float(p["cbore_depth"])  # size
        if cd <= d or cdepth <= 0:  # nonsense
            raise FeatureError("Counterbore must be wider than the hole and deeper than zero")  # clear error
        tool = _fuse(tool, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, top_z - cdepth), up), cd / 2, cdepth + 1).Shape())  # add the recess
    elif kind == "countersink":  # 90 degree cone
        cd = float(p["csink_d"])  # top diameter
        if cd <= d:  # nonsense
            raise FeatureError("Countersink must be wider than the hole")  # clear error
        h = (cd - d) / 2  # 45 degrees: depth = radius growth
        tool = _fuse(tool, BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(x, y, top_z - h), up), d / 2, cd / 2 + 1e-3, h + 1e-3).Shape())  # add the cone
    elif kind != "plain":  # unknown style
        raise FeatureError(f"Unknown hole type {kind}")  # clear error
    return tool  # cutter


def _tool_hole_on_face(p: dict, shape):  # hole drilled into a picked flat face, into the part; x, y are measured on that face from the world origin projected onto its plane (so on a horizontal face they equal the world x, y)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    from .picking import Topology  # numbering
    topo = Topology(shape, _trk())  # explore
    found = picked_indices(shape, p.get("picked"), "face")  # the face
    if len(found) > 1:  # an upstream change split it
        raise FeatureError(f"The face picked for the hole was split into {len(found)} faces by an earlier change. Pick the face to drill into again.")  # clear error
    idx = found[0]  # the one face
    info = topo.faces[idx]  # its facts
    if info.normal is None:  # curved
        raise FeatureError("A hole can only be placed on a flat face")  # clear error
    n = info.normal  # outward
    c = info.centre  # a point on the plane
    off = n[0] * c[0] + n[1] * c[1] + n[2] * c[2]  # plane offset along the normal
    origin = (n[0] * off, n[1] * off, n[2] * off)  # world origin projected onto the plane
    ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)  # a direction not parallel to the normal
    d = ref[0] * n[0] + ref[1] * n[1] + ref[2] * n[2]  # component along the normal
    xd = (ref[0] - d * n[0], ref[1] - d * n[1], ref[2] - d * n[2])  # in-plane x direction
    frame = gp_Ax3(gp_Pnt(*origin), gp_Dir(*n), gp_Dir(*xd))  # face coordinate system, z out of the part
    local = _tool_hole(p, 0.0)  # drill from z = 0 down along -z (into the part)
    t = gp_Trsf()  # local -> world
    t.SetTransformation(frame)  # world -> local
    return BRepBuilderAPI_Transform(local, t.Inverted(), True).Shape()  # cutter in place


# ---- edge and face selection by rule ------------------------------------------------
EDGE_RULES = ("all", "vertical", "top", "bottom", "top_outer", "bottom_outer", "horizontal")  # what fillet, chamfer can pick


def picked_indices(shape, descs, kind: str) -> list[int]:  # indices in this shape of the faces or edges a feature stored as pick descriptors
    from .picking import Topology  # numbering and matching
    if not descs:  # nothing stored
        raise FeatureError(f"No {kind}s are picked. Select {kind}s in the 3D view first, or choose a rule.")  # clear error
    return Topology(shape, _trk()).resolve_all(list(descs), kind)  # name first, then position facts


def select_edges(shape, rule: str, picked=None) -> list:  # edges chosen by rule, or the picked ones when rule is 'picked'
    if rule == "picked":  # clicked in the 3D view
        from .picking import Topology  # numbering
        topo = Topology(shape, _trk())  # explore
        return [topo.edge_shapes[i] for i in picked_indices(shape, picked, "edge")]  # picked edges
    if rule not in EDGE_RULES:  # unknown rule
        raise FeatureError(f"Edge rule must be one of {', '.join(EDGE_RULES)}")  # clear error
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    out = []  # picks
    for e in _edges(shape):  # each edge
        ex0, ey0, ez0, ex1, ey1, ez1 = bbox(e)  # edge extent
        flat = ez1 - ez0 < 1e-4  # lies in one horizontal plane
        vertical = (ex1 - ex0 < 1e-4) and (ey1 - ey0 < 1e-4)  # runs along z
        outer = ex0 <= x0 + 1e-4 or ex1 >= x1 - 1e-4 or ey0 <= y0 + 1e-4 or ey1 >= y1 - 1e-4  # touches the outline
        if rule == "all" or (rule == "vertical" and vertical) or (rule == "horizontal" and flat) \
           or (rule == "top" and flat and abs(ez1 - z1) < 1e-4) or (rule == "bottom" and flat and abs(ez0 - z0) < 1e-4) \
           or (rule == "top_outer" and flat and abs(ez1 - z1) < 1e-4 and outer) or (rule == "bottom_outer" and flat and abs(ez0 - z0) < 1e-4 and outer):  # rule matches
            out.append(e)  # keep it
    if not out:  # nothing matched
        raise FeatureError(f"No edges match the rule '{rule}'")  # clear error
    return out  # edges


def _face_at(shape, which: str):  # the planar face that is highest ('top') or lowest ('bottom')
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface type
    from OCP.GeomAbs import GeomAbs_Plane  # planar
    best, best_z = None, None  # winner
    z_all = bbox(shape)  # extent
    for f in _faces(shape):  # each face
        if BRepAdaptor_Surface(f).GetType() != GeomAbs_Plane:  # curved
            continue  # skip
        fx0, fy0, fz0, fx1, fy1, fz1 = bbox(f)  # face extent
        if fz1 - fz0 > 1e-4:  # not horizontal
            continue  # skip
        if (which == "top" and abs(fz1 - z_all[5]) < 1e-4) or (which == "bottom" and abs(fz0 - z_all[2]) < 1e-4):  # on the right side
            best, best_z = f, fz1  # take it
    if best is None:  # none found
        raise FeatureError(f"No flat {which} face to open")  # clear error
    return best  # face


# ---- the rebuild --------------------------------------------------------------------
@dataclass  # plain record
class BuildReport:  # result of a rebuild that continues past a failing feature when later features do not depend on it
    shape: object = None  # the part built from every feature that built (None when none did)
    names: object = None  # NameMap of that shape
    errors: list = field(default_factory=list)  # (feature index, feature name, reason) of every feature that failed on its own
    not_built: list = field(default_factory=list)  # names of features that were not tried because they depend on a failed feature
    skipped: list = field(default_factory=list)  # (feature index, feature name, name of the failed feature it depends on)

    @property
    def ok(self) -> bool:  # everything built
        return not self.errors


def _refers_to(value, name: str) -> bool:  # a feature parameter (any nesting) names another feature: as its source, in a picked face or edge name, or as a sketch plane
    import re  # whole-name match
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])")  # "Extrude 1" but not "Extrude 10"
    if isinstance(value, str):  # text
        return bool(pat.search(value))  # found
    if isinstance(value, dict):  # mapping
        return any(_refers_to(v, name) for v in value.values())  # inside
    if isinstance(value, (list, tuple)):  # sequence
        return any(_refers_to(v, name) for v in value)  # inside
    return False  # numbers and the like


def build_report(features: list[Feature]) -> BuildReport:  # rebuild from the top; a failing feature is listed and the rebuild goes on with every later feature that does not refer to it (by source, picked name or plane) and still has a body to work on
    from .topo_names import NameMap  # persistent names
    rep = BuildReport(names=NameMap())  # result
    prev = (getattr(_CTX, "names", None), getattr(_CTX, "feature", None), getattr(_CTX, "suffix", ""))  # allow nesting
    _CTX.names, _CTX.suffix = rep.names, ""  # start tracking
    shape = None  # body so far
    tools: dict[str, tuple[str, object]] = {}  # name -> (mode, tool solid) for patterns and mirror
    dead: list[str] = []  # features that failed or were skipped: later features that refer to them cannot be built
    try:  # always restore the context
        for idx, ft in enumerate(features):  # in order
            if ft.suppressed:  # skipped
                continue  # next
            because = next((d for d in dead if _refers_to(ft.p, d)), None)  # a failed feature it uses
            if because is None and shape is None and dead:  # the base body failed: nothing to build on
                because = dead[0]  # the base
            if because is not None:  # cannot be built
                rep.skipped.append((idx, ft.name, because))  # record
                rep.not_built.append(ft.name)  # list
                dead.append(ft.name)  # features that use this one are skipped too
                continue  # next
            _CTX.feature = ft.name  # for names
            try:  # wrap errors with the feature name
                new = _apply(ft, shape, tools)  # one step
                if new is None or new.IsNull():  # kernel returned nothing
                    raise FeatureError("the result is empty")  # clear error
                rep.names.finish(new, ft.name)  # forget the gone, name the new
                shape = new  # accepted
                continue  # next
            except FeatureError as exc:  # our own clear error
                rep.errors.append((idx, ft.name, str(exc)))  # record
            except Exception as exc:  # OpenCASCADE failure
                rep.errors.append((idx, ft.name, f"the CAD kernel could not build this feature ({type(exc).__name__}: {exc})"))  # record
            tools.pop(ft.name, None)  # a failed feature leaves no tool for patterns
            dead.append(ft.name)  # later features that use it are skipped
    finally:  # restore
        _CTX.names, _CTX.feature, _CTX.suffix = prev  # back
    rep.shape = shape  # partial or full
    if shape is None and not rep.errors:  # no features
        rep.errors.append((0, "", "The part has no features yet"))  # clear error
    if rep.shape is not None:  # names belong to the final shape only
        rep.names.prune(rep.shape)  # tidy
    return rep  # report


def build_tracked(features: list[Feature]):  # (final shape, NameMap); raises FeatureError at the first failing feature
    rep = build_report(features)  # build
    if rep.errors:  # failed
        _i, name, msg = rep.errors[0]  # first problem (the others are in the report)
        raise FeatureError(f"{name}: {msg}" if name else msg)  # same text as before
    return rep.shape, rep.names  # result


def build(features: list[Feature]):  # rebuild the part from its history; returns the final shape
    return build_tracked(features)[0]  # shape only


def _name_tool(tool, ft: Feature) -> None:  # faces of a tool solid that no history named get ordinal names (feature name + position order)
    names = _trk()  # active map
    if names is not None:  # tracking
        names.name_unnamed_faces(tool, f"{ft.name}.t")  # ordinal names


def _apply(ft: Feature, shape, tools: dict):  # apply one feature
    p, kind = ft.p, ft.kind  # shorthand
    if kind in ("extrude", "revolve", "loft", "sweep", "rib"):  # add or remove material from sketches
        tool = {"extrude": _tool_extrude, "revolve": _tool_revolve, "loft": _tool_loft, "sweep": _tool_sweep, "rib": _tool_rib}[kind](p)  # the solid, in sketch coordinates
        _name_tool(tool, ft)  # faces nothing named get ordinal names
        tool = _place(tool, _sketch_of(p))  # on the sketch's plane
        mode = p.get("mode", "add")  # add or cut
        if shape is None:  # first feature must add
            if mode != "add":  # nothing to cut from
                raise FeatureError("The first feature must add material")  # clear error
            tools[ft.name] = ("add", tool)  # remember
            return tool  # base body
        tools[ft.name] = (mode, tool)  # remember
        return _fuse(shape, tool) if mode == "add" else _cut(shape, tool)  # combine
    if shape is None:  # everything else needs a body
        raise FeatureError("Add a base feature (extrude or revolve) first")  # clear error
    if kind == "hole":  # drilled hole
        top = bbox(shape)[5]  # top of the part
        tool = _tool_hole_on_face(p, shape) if p.get("face") == "picked" else _tool_hole(p, float(p.get("top_z", top)))  # cutter
        _name_tool(tool, ft)  # names
        tools[ft.name] = ("cut", tool)  # remember
        return _cut(shape, tool)  # drill
    if kind in ("fillet", "chamfer"):  # round or bevel edges
        from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet  # builders
        size = float(p["size"])  # radius or distance
        if size <= 0:  # nonsense
            raise FeatureError(f"{kind.capitalize()} size must be greater than zero")  # clear error
        maker = BRepFilletAPI_MakeFillet(shape) if kind == "fillet" else BRepFilletAPI_MakeChamfer(shape)  # builder
        for e in select_edges(shape, p.get("edges", "vertical"), p.get("picked")):  # chosen edges
            maker.Add(size, e)  # add it
        maker.Build()  # run
        if not maker.IsDone():  # failed
            raise FeatureError(f"{kind} of {size:g} mm does not fit these edges (too large for the geometry?)")  # clear error
        _track(maker, [shape])  # names follow the history (a filleted edge is deleted, its fillet face is named after it)
        return maker.Shape()  # result
    if kind in ("linear_pattern", "circular_pattern", "mirror"):  # repeat an earlier feature
        src = p.get("source")  # which feature
        if src not in tools:  # unknown
            raise FeatureError(f"Source feature '{src}' not found (it must come earlier and add or cut material)")  # clear error
        mode, tool = tools[src]  # how it was applied
        copies = []  # new tool solids
        if kind == "linear_pattern":  # rows
            n, dx, dy, dz = int(p.get("count", 2)), float(p.get("dx", 0)), float(p.get("dy", 0)), float(p.get("dz", 0))  # settings
            if n < 2 or (dx == dy == dz == 0):  # nothing to repeat
                raise FeatureError("A linear pattern needs 2 or more copies and a spacing")  # clear error
            copies = []  # extra copies
            for i in range(1, n):  # each
                _CTX.suffix = f"@{ft.name}.{i}"  # copy name
                copies.append(_translate(tool, dx * i, dy * i, dz * i))  # copy
        elif kind == "circular_pattern":  # round an axis
            n, total = int(p.get("count", 2)), float(p.get("angle", 360.0))  # settings
            if n < 2:  # nothing to repeat
                raise FeatureError("A circular pattern needs 2 or more copies")  # clear error
            step = total / n if abs(total - 360.0) < EPS else total / (n - 1)  # full circle spaces evenly, partial arcs end on the last copy
            copies = []  # extra copies
            for i in range(1, n):  # each
                _CTX.suffix = f"@{ft.name}.{i}"  # copy name
                copies.append(_rotate_z(tool, float(p.get("cx", 0)), float(p.get("cy", 0)), step * i))  # copy
        else:  # mirror
            _CTX.suffix = f"@{ft.name}.1"  # copy name
            copies = [_mirror(tool, p.get("plane", "x"), float(p.get("at", 0.0)))]  # one mirrored copy
        _CTX.suffix = ""  # done with copies
        for i, c in enumerate(copies, start=1):  # apply each
            tools[f"{ft.name}.{i}"] = (mode, c)  # patterns of patterns work
            shape = _fuse(shape, c) if mode == "add" else _cut(shape, c)  # combine
        return shape  # result
    if kind == "draft":  # tilt the vertical walls so the part can leave a mould (narrower going up from the bottom)
        from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface type
        from OCP.BRepOffsetAPI import BRepOffsetAPI_DraftAngle  # draft
        from OCP.GeomAbs import GeomAbs_Plane  # planar
        from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # geometry
        angle = float(p["angle"])  # degrees
        if not 0 < abs(angle) < 45:  # sensible range
            raise FeatureError("Draft angle must be between 0 and 45 degrees")  # clear error
        draft = BRepOffsetAPI_DraftAngle(shape)  # builder
        neutral = gp_Pln(gp_Pnt(0, 0, bbox(shape)[2]), gp_Dir(0, 0, 1))  # the bottom does not move
        walls = 0  # how many faces
        for f in _faces(shape):  # each face
            surf = BRepAdaptor_Surface(f)  # its surface
            if surf.GetType() == GeomAbs_Plane and abs(surf.Plane().Axis().Direction().Z()) < 1e-6:  # vertical planar wall
                draft.Add(f, gp_Dir(0, 0, 1), math.radians(angle), neutral)  # tilt it
                walls += 1  # count
        if not walls:  # nothing to tilt
            raise FeatureError("No vertical flat walls to draft")  # clear error
        draft.Build()  # run
        if not draft.IsDone():  # failed
            raise FeatureError(f"draft of {angle:g} degrees does not fit this part (angle too large, or walls that meet curved faces)")  # clear error
        _track(draft, [shape])  # names
        return draft.Shape()  # result
    if kind == "shell":  # hollow out, open at the top or bottom face
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid  # hollowing
        t = float(p["thickness"])  # wall thickness
        if t <= 0:  # nonsense
            raise FeatureError("Wall thickness must be greater than zero")  # clear error
        if p.get("open") == "picked":  # faces clicked in the 3D view
            from .picking import Topology  # numbering
            topo = Topology(shape, _trk())  # explore
            opened = [topo.face_shapes[i] for i in picked_indices(shape, p.get("picked"), "face")]  # picked faces
        else:  # highest or lowest flat face
            opened = [_face_at(shape, p.get("open", "top"))]  # the face
        faces = _shape_list(opened)  # faces to open
        maker = BRepOffsetAPI_MakeThickSolid()  # builder
        maker.MakeThickSolidByJoin(shape, faces, -t, 1e-3)  # walls grow inward
        maker.Build()  # run
        if not maker.IsDone():  # failed
            blind = any(mode == "cut" for mode, _tool in tools.values())  # something was already cut: pockets and blind holes are what the kernel cannot hollow out
            raise FeatureError(f"shell of {t:g} mm does not fit (walls too thick for the geometry?)" + (". If the part already has pockets or blind holes, put the Shell before them: the CAD kernel cannot hollow out a part with those." if blind else ""))  # clear error
        _track(maker, [shape])  # names
        return maker.Shape()  # result
    raise FeatureError(f"Unknown feature kind '{kind}'")  # clear error


def _shape_list(shapes: list):  # list type the kernel expects (name differs between OCP releases)
    try:  # OCP 7.x
        from OCP.TopTools import TopTools_ListOfShape as L  # list class
    except ImportError:  # OCP 8.x
        from OCP.collections import List_TopoDS_Shape as L  # list class
    out = L()  # container
    for s in shapes:  # each shape
        out.Append(s)  # add
    return out  # list


# ---- section view -------------------------------------------------------------------
def section(shape, axis: str, at: float, keep: str = "below"):  # the part cut by the plane axis = at; keep the 'below' (smaller) or 'above' side
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # half-space as a big box
    from OCP.gp import gp_Pnt  # point
    if axis not in ("x", "y", "z") or keep not in ("below", "above"):  # bad input
        raise FeatureError("Section plane must be x, y or z and keep must be below or above")  # clear error
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    big = 2 * max(x1 - x0, y1 - y0, z1 - z0, 1.0) + 10  # larger than the part
    lo = {"x": x0, "y": y0, "z": z0}[axis]  # part start on the axis
    hi = {"x": x1, "y": y1, "z": z1}[axis]  # part end on the axis
    if not lo - EPS < at < hi + EPS:  # plane misses the part
        raise FeatureError(f"The section plane {axis} = {at:g} mm is outside the part ({lo:.1f} to {hi:.1f} mm)")  # clear error
    origin = [x0 - big / 2, y0 - big / 2, z0 - big / 2]  # box corner, grown on every side
    size = [big + (x1 - x0), big + (y1 - y0), big + (z1 - z0)]  # box size
    i = "xyz".index(axis)  # axis number
    if keep == "below":  # remove everything above the plane
        origin[i] = at  # box starts at the plane
        size[i] = big + (hi - lo)  # and goes up
    else:  # remove everything below the plane
        size[i] = at - origin[i]  # box ends at the plane
    removed = BRepPrimAPI_MakeBox(gp_Pnt(*origin), *size).Shape()  # the half-space to remove
    out = _cut(shape, removed)  # cut it
    if out.IsNull() or volume(out) < EPS:  # nothing left
        raise FeatureError("The section leaves nothing to show on that side")  # clear error
    return out  # sectioned shape


# ---- results ------------------------------------------------------------------------
def mass_props(shape, density: float):  # mass properties through the CAD engine's helper
    from .cad import occt_mass_props  # shared with the chassis
    return occt_mass_props(shape, density)  # volume, mass, centre, inertia


def save_features(path: Path, features: list[Feature]) -> None:  # write cad/part.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps({"features": [f.to_dict() for f in features]}, indent=2), encoding="utf-8")  # save


def load_features(path: Path) -> list[Feature]:  # read cad/part.json
    if not path.exists():  # nothing saved
        return []  # empty
    return [Feature.from_dict(d) for d in json.loads(path.read_text(encoding="utf-8")).get("features", [])]  # records
