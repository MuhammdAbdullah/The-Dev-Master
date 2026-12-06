"""Whole-body and face tools for the Mechanical CAD part history: scale, move/copy, split, combine, dome, thicken and wrap (emboss or deboss a sketch on a cylinder). Dispatched from features_more.apply."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles and formulas

from .features import EPS, FeatureError, _cast, _cut, _edges, _face_at, _faces, _fuse, _s, _sketch_of, _translate, bbox, picked_indices, volume  # shared helpers
from .features_more import _common, _transformed  # shared helpers
from .sketch import Sketch  # sketches


def _gtransform(shape, fx: float, fy: float, fz: float, about: tuple):  # non-uniform scale about a point
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform  # general transform
    from OCP.gp import gp_GTrsf, gp_XYZ  # transform
    g = gp_GTrsf()  # identity
    for i, f in enumerate((fx, fy, fz), start=1):  # diagonal
        g.SetValue(i, i, f)  # scale
    g.SetTranslationPart(gp_XYZ(about[0] * (1 - fx), about[1] * (1 - fy), about[2] * (1 - fz)))  # keep the centre fixed
    return BRepBuilderAPI_GTransform(shape, g, True).Shape()  # copy


def scale_apply(p: dict, shape):  # scale the whole body, about the origin or the centre of its bounding box
    f = float(p.get("factor", 1.0))  # uniform factor
    fx, fy, fz = (float(p.get(k, 0.0) or f) for k in ("fx", "fy", "fz"))  # per axis (0 or missing = the uniform factor)
    if min(f, fx, fy, fz) <= 0:  # nonsense
        raise FeatureError("Scale factors must be greater than zero")  # clear error
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    about = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2) if p.get("about", "origin") == "centre" else (0.0, 0.0, 0.0)  # fixed point
    if abs(fx - fy) < 1e-12 and abs(fy - fz) < 1e-12:  # uniform: exact surfaces stay exact
        from OCP.gp import gp_Pnt, gp_Trsf  # geometry
        t = gp_Trsf()  # transform
        t.SetScale(gp_Pnt(*about), fx)  # scale
        return _transformed(shape, t)  # copy
    return _gtransform(shape, fx, fy, fz, about)  # curved faces become approximations


def _compound(shapes: list):  # several solids as one shape (separate bodies)
    from OCP.BRep import BRep_Builder  # builder
    from OCP.TopoDS import TopoDS_Compound  # compound
    comp, b = TopoDS_Compound(), BRep_Builder()  # container
    b.MakeCompound(comp)  # empty
    for s in shapes:  # each
        b.Add(comp, s)  # put in
    return comp  # compound


def move_apply(p: dict, shape):  # move and/or turn the whole body; with copy = yes the original stays and the moved copy is added (two bodies when they do not touch)
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    moved = shape  # start
    for axis, key in (((1, 0, 0), "rx"), ((0, 1, 0), "ry"), ((0, 0, 1), "rz")):  # turns about the world axes through the origin, x then y then z
        a = float(p.get(key, 0.0) or 0.0)  # degrees
        if a:  # turned
            t = gp_Trsf()  # transform
            t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*axis)), math.radians(a))  # turn
            moved = _transformed(moved, t)  # copy
    d = (float(p.get("dx", 0.0) or 0.0), float(p.get("dy", 0.0) or 0.0), float(p.get("dz", 0.0) or 0.0))  # shift
    if any(d):  # moved
        moved = _translate(moved, *d)  # copy
    if str(p.get("copy", "no")) == "yes":  # keep the original too
        if moved is shape:  # nothing moved
            raise FeatureError("Copy needs a move or a turn")  # clear error
        return _fuse(shape, moved)  # both
    return moved  # moved body


def split_apply(p: dict, shape):  # cut the body at an x, y or z plane; keep the lower side, the upper side or both as two bodies
    from .features import section  # half-space cut
    axis, at, keep = p.get("plane", "z"), float(p.get("at", 0.0)), p.get("keep", "both")  # choices
    if keep in ("below", "above"):  # one side
        return section(shape, axis, at, keep)  # kept part
    if keep != "both":  # unknown
        raise FeatureError("Keep must be below, above or both")  # clear error
    return _compound([section(shape, axis, at, "below"), section(shape, axis, at, "above")])  # two bodies


def combine_apply(p: dict, shape, tools: dict):  # boolean of the body with the solid of an earlier feature (add, subtract, common), or merge the bodies of a split
    op = p.get("op", "common")  # which
    if op == "merge_bodies":  # fuse the solids of a compound
        from OCP.TopAbs import TopAbs_SOLID  # type
        from .features import _unique, _union  # helpers
        solids = _unique(shape, TopAbs_SOLID, "Solid")  # bodies
        return _union(solids) if len(solids) > 1 else shape  # fused (bodies that do not touch stay separate bodies)
    src = p.get("source")  # earlier feature
    if src not in tools or src.startswith("\0"):  # unknown
        raise FeatureError(f"Source feature '{src}' not found (it must come earlier and add or cut material)")  # clear error
    tool = tools[src][1]  # its solid
    if op == "add":  # union
        return _fuse(shape, tool)  # result
    if op == "subtract":  # remove it
        return _cut(shape, tool)  # result
    if op == "common":  # keep only the overlap
        res = _common(shape, tool)  # result
        if res.IsNull() or volume(res) < EPS:  # nothing left
            raise FeatureError("The body and that feature's solid do not overlap")  # clear error
        return res  # overlap
    raise FeatureError("Combine must be add, subtract, common or merge_bodies")  # clear error


def _target_face(shape, p: dict):  # the face a feature works on: clicked, or the highest or lowest flat face
    if p.get("face") == "picked":  # clicked in the 3D view
        from .picking import Topology  # numbering
        topo = Topology(shape)  # explore
        return topo.face_shapes[picked_indices(shape, p.get("picked"), "face")[0]]  # the one face
    return _face_at(shape, p.get("face", "top"))  # top or bottom


def dome_apply(p: dict, shape):  # a spherical cap on a circular flat face (raised dome, or a dimple when the height is negative); the cap height is at most the face radius
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve facts
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere  # primitives
    from OCP.GeomAbs import GeomAbs_Circle  # type
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    from .picking import Topology  # facts
    h = float(p["height"])  # signed cap height
    if abs(h) < 1e-6:  # nothing
        raise FeatureError("Dome height must not be zero")  # clear error
    face = _target_face(shape, p)  # flat circular face
    info = Topology._face_info(0, face)  # facts
    edges = _edges(face)  # outline
    if info.normal is None or len(edges) != 1 or BRepAdaptor_Curve(edges[0]).GetType() != GeomAbs_Circle:  # not a disc
        raise FeatureError("A dome needs a flat face bounded by one circle (a round boss, a bar end)")  # clear error
    circ = BRepAdaptor_Curve(edges[0]).Circle()  # outline circle
    a, c = circ.Radius(), (circ.Location().X(), circ.Location().Y(), circ.Location().Z())  # base radius and centre
    n = info.normal  # outward
    if abs(h) > a + 1e-9:  # more than a hemisphere
        raise FeatureError(f"A dome higher than the face radius ({a:g} mm) is more than a hemisphere; use a revolve instead")  # clear error
    R = (a * a + h * h) / (2 * abs(h))  # sphere radius from base radius and height
    up = h > 0  # raised or dimple
    s = 1.0 if up else -1.0  # direction along the normal
    k = s * (abs(h) - R)  # sphere centre offset along the normal
    sphere = BRepPrimAPI_MakeSphere(gp_Pnt(c[0] + n[0] * k, c[1] + n[1] * k, c[2] + n[2] * k), R).Shape()  # ball
    if up:  # column from the face outwards
        cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*c), gp_Dir(*n)), a, abs(h) + 1).Shape()  # over the face
    else:  # column from below the face up to it
        cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(c[0] - n[0] * (abs(h) + 1), c[1] - n[1] * (abs(h) + 1), c[2] - n[2] * (abs(h) + 1)), gp_Dir(*n)), a, abs(h) + 1).Shape()  # under the face
    cap = _common(sphere, cyl)  # the cap
    return _fuse(shape, cap) if up else _cut(shape, cap)  # dome or dimple


def thicken_apply(p: dict, shape):  # give a picked face thickness: out along its normal, in, or centred on it; added to the body (mode add) or cut from it (mode cut)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Vec  # vector
    from .picking import Topology  # facts
    t = float(p["thickness"])  # distance
    if t <= 0:  # nonsense
        raise FeatureError("Thickness must be greater than zero")  # clear error
    face = _target_face(shape, p)  # the face
    info = Topology._face_info(0, face)  # facts
    side = p.get("direction", "out")  # out, in or centred
    if side not in ("out", "in", "centred"):  # unknown
        raise FeatureError("Direction must be out, in or centred")  # clear error
    if info.normal is not None:  # flat: prism
        n = info.normal  # outward
        start = {"out": 0.0, "in": -t, "centred": -t / 2}[side]  # offset of the lower face along the normal
        base = _translate(face, n[0] * start, n[1] * start, n[2] * start) if start else face  # moved face
        solid = BRepPrimAPI_MakePrism(base, gp_Vec(n[0] * t, n[1] * t, n[2] * t)).Shape()  # slab
    else:  # curved: offset surface and ruled sides
        solid = _thicken_curved(face, t, side)  # solid
    return _cut(shape, solid) if p.get("mode", "add") == "cut" else _fuse(shape, solid)  # combine


def _thicken_curved(face, t: float, side: str):  # solid between two offsets of a curved face (sides ruled between matching edges)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing  # builders
    from OCP.BRepFill import BRepFill  # ruled faces
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape  # offset surface
    from OCP.GProp import GProp_GProps  # container
    from OCP.TopAbs import TopAbs_SHELL  # type
    from OCP.TopExp import TopExp_Explorer  # walker
    lo, hi = {"out": (0.0, t), "in": (-t, 0.0), "centred": (-t / 2, t / 2)}[side]  # offsets of the two skins

    def skin(d):  # the face moved by d along its normal
        if abs(d) < 1e-12:  # no move
            return face
        m = BRepOffsetAPI_MakeOffsetShape()  # builder
        m.PerformBySimple(face, d)  # offset
        return m.Shape()  # offset face

    def centre(e):  # edge centre
        g = GProp_GProps()  # container
        _s(BRepGProp, "LinearProperties")(e, g)  # length and centre
        c = g.CentreOfMass()  # point
        return (c.X(), c.Y(), c.Z())  # tuple
    fa, fb = skin(lo), skin(hi)  # skins
    eb = _edges(fb)  # edges of the upper skin
    sew = BRepBuilderAPI_Sewing(1e-5)  # stitcher
    sew.Add(fa)  # lower skin
    sew.Add(fb)  # upper skin
    for e in _edges(fa):  # each lower edge
        ca = centre(e)  # its centre
        best = min(eb, key=lambda o: abs(math.dist(ca, centre(o)) - (hi - lo)))  # the edge one thickness away
        if abs(math.dist(ca, centre(best)) - (hi - lo)) > 1e-3 * max(1.0, t):  # no match
            raise FeatureError("This curved face cannot be thickened (its offset has a different outline)")  # clear error
        sew.Add(BRepFill.Face_s(e, best))  # ruled side
    sew.Perform()  # stitch
    ex = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)  # find the shell
    if not ex.More():  # not closed
        raise FeatureError("This curved face cannot be thickened (the skins would not close)")  # clear error
    solid = BRepBuilderAPI_MakeSolid(_cast("Shell", ex.Current())).Solid()  # solid
    return solid if volume(solid) > 0 else solid.Reversed()  # outward-facing


# ---- wrap: emboss or deboss a sketch on a cylinder ----------------------------------
def sketch_polygons(sk: Sketch, arc_points: int = 72) -> list[list[tuple[float, float]]]:  # outlines of a sketch as polygons (rectangles exact, circles and curves sampled)
    from .sketch_geom import edge_loops, loop_polygon  # chains
    polys = []  # result
    for e in sk.entities:  # rectangles and circles
        if e.kind == "rect":  # four corners
            polys.append([(e.a, e.b), (e.a + e.c, e.b), (e.a + e.c, e.b + e.d), (e.a, e.b + e.d)])  # corners
        elif e.kind == "circle":  # sampled
            polys.append([(e.a + e.c * math.cos(2 * math.pi * k / arc_points), e.b + e.c * math.sin(2 * math.pi * k / arc_points)) for k in range(arc_points)])  # points
    for lp in edge_loops(sk.entities):  # chains of lines, arcs, splines
        polys.append(list(loop_polygon(lp)))  # polygon
    if not polys:  # nothing closed
        raise FeatureError("The sketch has no closed outline to wrap")  # clear error
    return polys  # polygons


def _wrap_solid(poly, cx: float, cy: float, r_map: float, r_in: float, r_out: float, th0: float, zc: float):  # solid between two cylinders over the region whose outline is the polygon mapped by theta = th0 + u / r_map, z = zc + v
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Sewing  # builders
    from OCP.BRepFill import BRepFill  # ruled faces
    from OCP.BRepLib import BRepLib  # 3D curves
    from OCP.Geom import Geom_CylindricalSurface  # surface
    from OCP.Geom2d import Geom2d_Line  # line in surface parameters
    from OCP.gp import gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d  # geometry
    from OCP.TopAbs import TopAbs_SHELL  # type
    from OCP.TopExp import TopExp_Explorer  # walker
    pts = [(th0 + u / r_map, zc + v) for u, v in poly]  # outline in (angle, z)
    skins = []  # (face, edges) for the inner and outer radius
    for r in (r_in, r_out):  # both skins
        surf = Geom_CylindricalSurface(gp_Ax3(gp_Pnt(cx, cy, 0), gp_Dir(0, 0, 1)), r)  # cylinder
        mw, edges = BRepBuilderAPI_MakeWire(), []  # wire and its edges
        for i in range(len(pts)):  # each segment
            a, b = pts[i], pts[(i + 1) % len(pts)]  # ends
            length = math.hypot(b[0] - a[0], b[1] - a[1])  # length in parameter space
            if length < 1e-9:  # repeated point
                continue  # skip
            edge = BRepBuilderAPI_MakeEdge(Geom2d_Line(gp_Pnt2d(*a), gp_Dir2d(b[0] - a[0], b[1] - a[1])), surf, 0.0, length).Edge()  # segment on the surface
            BRepLib.BuildCurves3d_s(edge)  # 3D curve
            edges.append(edge)  # keep
            mw.Add(edge)  # join
        skins.append((BRepBuilderAPI_MakeFace(surf, mw.Wire()).Face(), edges))  # face
    sew = BRepBuilderAPI_Sewing(1e-6)  # stitcher
    sew.Add(skins[0][0])  # inner skin
    sew.Add(skins[1][0])  # outer skin
    for ea, eb in zip(skins[0][1], skins[1][1]):  # radial walls
        sew.Add(BRepFill.Face_s(ea, eb))  # ruled
    sew.Perform()  # stitch
    ex = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)  # the shell
    if not ex.More():  # not closed
        raise FeatureError("The wrapped outline could not be closed into a solid")  # clear error
    solid = BRepBuilderAPI_MakeSolid(_cast("Shell", ex.Current())).Solid()  # solid
    return solid if volume(solid) > 0 else solid.Reversed()  # outward-facing


def _outside_cylinder(shape, face) -> bool:  # the face is the outside of a post (material on the axis side), not a bore: test a point a hair outside the surface
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.BRepTools import BRepTools  # parameter bounds
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_OUT  # state
    surf = BRepAdaptor_Surface(face)  # surface
    u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(face)  # parameter box
    c = surf.Cylinder()  # geometry
    p = surf.Value((u0 + u1) / 2, (v0 + v1) / 2)  # a point on the face
    ax = c.Axis()  # axis line
    rx, ry, rz = p.X() - ax.Location().X(), p.Y() - ax.Location().Y(), p.Z() - ax.Location().Z()  # from the axis point
    d = ax.Direction()  # axis direction
    k = rx * d.X() + ry * d.Y() + rz * d.Z()  # along the axis
    rx, ry, rz = rx - k * d.X(), ry - k * d.Y(), rz - k * d.Z()  # radial part
    n = math.sqrt(rx * rx + ry * ry + rz * rz) or 1.0  # length
    q = gp_Pnt(p.X() + 1e-3 * rx / n, p.Y() + 1e-3 * ry / n, p.Z() + 1e-3 * rz / n)  # a hair outward
    return BRepClass3d_SolidClassifier(shape, q, 1e-7).State() == TopAbs_OUT  # outside the solid: this is a post surface


def _auto_cylinder(shape):  # the largest convex cylindrical face around the world z axis
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.GeomAbs import GeomAbs_Cylinder  # type
    from .picking import Topology  # facts
    best = None  # winner
    for f in _faces(shape):  # each face
        s = BRepAdaptor_Surface(f)  # surface
        if s.GetType() == GeomAbs_Cylinder and abs(abs(s.Cylinder().Axis().Direction().Z()) - 1) < 1e-6 and _outside_cylinder(shape, f):  # outside, vertical
            area = Topology._face_info(0, f).area  # size
            if best is None or area > best[0]:  # bigger
                best = (area, f)  # keep
    if best is None:  # none
        raise FeatureError("No vertical cylindrical face to wrap onto (pick one in the 3D view)")  # clear error
    return best[1]  # face


def wrap_apply(p: dict, shape):  # emboss (raise) or deboss (cut) the sketch on a cylinder whose axis is the world z axis; the sketch is unrolled: x along the circumference, y along z, (0, 0) at angle 'angle0' and height 'zc'
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface facts
    from OCP.GeomAbs import GeomAbs_Cylinder  # type
    h = float(p["depth"])  # emboss height or deboss depth
    if h <= 0:  # nonsense
        raise FeatureError("Wrap height must be greater than zero")  # clear error
    face = _target_face(shape, p) if p.get("face") == "picked" else _auto_cylinder(shape)  # the cylinder face
    surf = BRepAdaptor_Surface(face)  # its surface
    if surf.GetType() != GeomAbs_Cylinder:  # not round
        raise FeatureError("Wrap needs a cylindrical face")  # clear error
    cyl = surf.Cylinder()  # geometry
    ax, loc, r = cyl.Axis().Direction(), cyl.Location(), cyl.Radius()  # axis, a point on it, radius
    if abs(abs(ax.Z()) - 1) > 1e-6:  # not vertical
        raise FeatureError("Wrap works on cylinders whose axis is the world z axis")  # clear error
    if not _outside_cylinder(shape, face):  # a bore
        raise FeatureError("Wrap works on the outside of a cylinder, not on a bore")  # clear error
    th0, zc = math.radians(float(p.get("angle0", 0.0))), float(p.get("zc", 0.0))  # where the sketch origin lands
    deboss = p.get("mode", "emboss") == "deboss"  # cut or add
    margin = min(0.3 * h, 0.5)  # the tool reaches this far past the surface so the boolean has overlap
    r_in, r_out = (r - h, r + margin) if deboss else (r - margin, r + h)  # tool radii
    tools = []  # one per outline
    for poly in sketch_polygons(_sketch_of(p)):  # each outline
        us = [u for u, _v in poly]  # extent around
        if (max(us) - min(us)) / r >= 2 * math.pi - 1e-6:  # wraps past itself
            raise FeatureError(f"The sketch is wider than the circumference of the cylinder ({2 * math.pi * r:.2f} mm)")  # clear error
        tools.append(_wrap_solid(poly, loc.X(), loc.Y(), r, r_in, r_out, th0, zc))  # wrapped solid
    from .features import _union  # fuse
    tool = _union(tools)  # all outlines
    return _cut(shape, tool) if deboss else _fuse(shape, tool)  # result
