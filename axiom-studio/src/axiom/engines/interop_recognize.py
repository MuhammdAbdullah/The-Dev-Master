"""Feature recognition on solids that came from a file (no history): cylindrical holes (diameter, depth, through or blind, counterbore, countersink), bosses, fillets by radius, pockets and planar faces; plus editing by replacing geometry (resize, move or delete a hole)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records

from .features import FeatureError, _cast, _edges, _faces, _s, bbox, volume  # shared helpers

LIMITS = ("Recognition reads the B-rep surfaces, so it works on STEP, IGES and BREP solids and on solids built here, not on meshes (a mesh cylinder is many flat facets). "
          "A hole is a full concave cylinder (a split cylinder from another tool is joined); fillets are partly-round cylinder faces up to 91 degrees; a pocket is a flat floor whose every sharp edge is concave. "
          "Threads, tapered holes with a non-conical bottom, free-form blends and features that merge into each other can be missed or merged. Depth is the length of the cylinder wall; check anything you plan to manufacture against the drawing.")  # honest limits
EPS = 1e-6  # tolerance, mm


@dataclass  # plain record
class Recognized:  # one recognised feature
    kind: str  # hole, boss, fillet, pocket, planar_face
    label: str  # text for the panel
    faces: list[int] = field(default_factory=list)  # indices into picking.Topology(shape).face_shapes
    params: dict = field(default_factory=dict)  # numbers (mm, degrees)
    editable: bool = False  # resize, move or delete is supported


def _v(p) -> tuple:  # gp_Pnt / gp_Dir -> tuple
    return (p.X(), p.Y(), p.Z())  # tuple


def _dot(a, b) -> float:  # dot product
    return sum(x * y for x, y in zip(a, b))  # number


def _sub(a, b):  # difference
    return tuple(x - y for x, y in zip(a, b))  # tuple


def _norm(a) -> tuple:  # unit vector
    n = math.sqrt(_dot(a, a)) or 1.0  # length
    return tuple(x / n for x in a)  # unit


def _first_solid(shape):  # the solid to classify points against
    from OCP.TopAbs import TopAbs_SOLID  # kind
    from OCP.TopExp import TopExp_Explorer  # walker
    ex = TopExp_Explorer(shape, TopAbs_SOLID)  # find
    return _cast("Solid", ex.Current()) if ex.More() else shape  # first solid


def _ancestors(shape):  # edge -> faces map
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE  # kinds
    from OCP.TopExp import TopExp  # map builder
    try:  # name differs between releases
        from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as Map  # OCP 8
    except ImportError:  # OCP 7
        from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape as Map  # older
    m = Map()  # map
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, m)  # fill
    return m  # map


def _neighbours(m, edge, face) -> list:  # faces sharing an edge with this face (not the face itself)
    out = []  # result
    for f in m.FindFromKey(edge):  # users of the edge
        if not f.IsSame(face) and not any(f.IsSame(o) for o in out):  # another face
            out.append(f)  # keep
    return [_cast("Face", f) for f in out]  # typed faces


@dataclass  # plain record
class _Cyl:  # one cylinder-like face
    index: int  # face index
    face: object  # the face
    origin: tuple  # point on the axis
    axis: tuple  # unit axis
    radius: float  # radius
    v0: float  # axial start (distance from origin along axis)
    v1: float  # axial end
    span: float  # angle covered, radians
    concave: bool  # material outside the cylinder (a hole wall)


def _cylinders(shape, face_shapes) -> list[_Cyl]:  # all cylindrical faces
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepTools import BRepTools  # parameter range
    from OCP.GeomAbs import GeomAbs_Cylinder  # type
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    out = []  # result
    for i, f in enumerate(face_shapes):  # each face
        s = BRepAdaptor_Surface(f)  # surface
        if s.GetType() != GeomAbs_Cylinder:  # not round
            continue  # next
        cyl = s.Cylinder()  # geometry
        u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(f)  # parameter box
        axis = _v(cyl.Axis().Direction())  # axis
        loc = _v(cyl.Location())  # point on the axis
        pt, n = face_mid(f)  # a point and its outward normal
        w = _sub(pt, loc)  # from the axis point
        radial = _sub(w, tuple(_dot(w, axis) * a for a in axis))  # sideways part
        out.append(_Cyl(i, f, loc, axis, cyl.Radius(), v0, v1, abs(u1 - u0), _dot(n, radial) < 0))  # record: material outside the cylinder when the normal points to the axis
    return out  # cylinders


def _on_axis(c: _Cyl, o: _Cyl) -> bool:  # same infinite axis and radius
    if abs(abs(_dot(c.axis, o.axis)) - 1) > 1e-7 or abs(c.radius - o.radius) > 1e-6 or c.concave != o.concave:  # parallel, same radius, same side
        return False  # no
    d = _sub(o.origin, c.origin)  # offset
    t = _dot(d, c.axis)  # along the axis
    perp = _sub(d, tuple(t * a for a in c.axis))  # sideways
    return math.sqrt(_dot(perp, perp)) < 1e-5  # on the line


def _group_cylinders(cyls: list[_Cyl]) -> list[dict]:  # join faces of one cylinder (split halves) into groups with their axial range; coaxial cylinders separated by material stay apart
    groups: list[dict] = []  # result
    for c in cyls:  # each
        t0 = _dot(c.origin, c.axis)  # axial position of its origin
        a = (t0 + c.v0, t0 + c.v1)  # axial range along c.axis
        placed = False  # joined?
        for g in groups:  # try an existing group
            ref = g["cyl"]  # its first face
            if not _on_axis(ref, c):  # not the same cylinder
                continue  # next
            sign = 1.0 if _dot(ref.axis, c.axis) > 0 else -1.0  # same direction?
            tc = _dot(c.origin, ref.axis)  # origin along the reference axis
            lo, hi = sorted((tc + sign * c.v0, tc + sign * c.v1))  # range along the reference axis
            if abs(lo - g["lo"]) < 1e-5 and abs(hi - g["hi"]) < 1e-5:  # the other half of the same wall
                g["faces"].append(c)  # join
                g["span"] += c.span  # more angle
                placed = True  # done
                break  # stop
        if not placed:  # new group
            tr = _dot(c.origin, c.axis)  # origin along its own axis
            groups.append({"cyl": c, "faces": [c], "span": c.span, "lo": tr + c.v0, "hi": tr + c.v1})  # start
    return groups  # groups


def _edge_mid(edge) -> tuple:  # point in the middle of an edge
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    c = BRepAdaptor_Curve(edge)  # curve
    return _v(c.Value((c.FirstParameter() + c.LastParameter()) / 2))  # point


def _face_normal_at(face, p) -> tuple:  # outward normal of a face near a point on it
    from OCP.BRep import BRep_Tool  # surface
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.ShapeAnalysis import ShapeAnalysis_Surface  # projection
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    surf = _s(BRep_Tool, "Surface")(face)  # surface
    uv = ShapeAnalysis_Surface(surf).ValueOfUV(gp_Pnt(*p), 1e-6)  # parameters
    a = BRepAdaptor_Surface(face)  # adaptor
    pt, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()  # out values
    a.D1(uv.X(), uv.Y(), pt, du, dv)  # derivatives
    n = _v(du.Crossed(dv))  # raw normal
    n = _norm(n)  # unit
    return tuple(-x for x in n) if face.Orientation() == TopAbs_REVERSED else n  # outward


def face_mid(face) -> tuple:  # (point, outward unit normal) near the middle of a face, from the surface itself so mirrored parametrisations are handled
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepTools import BRepTools  # parameter range
    u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(face)  # range
    a = BRepAdaptor_Surface(face)  # adaptor
    p = _v(a.Value((u0 + u1) / 2, (v0 + v1) / 2))  # point on the surface
    return p, _face_normal_at(face, p)  # point and normal


def edge_is_concave(solid, edge, f1, f2, eps: float) -> bool | None:  # True concave, False convex, None smooth (tangent faces)
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # classifier
    from OCP.TopAbs import TopAbs_IN  # state
    from OCP.gp import gp_Pnt  # point
    p = _edge_mid(edge)  # edge point
    n1, n2 = _face_normal_at(f1, p), _face_normal_at(f2, p)  # outward normals
    if _dot(n1, n2) > 0.9999:  # tangent
        return None  # smooth
    s = _norm(tuple(a - b for a, b in zip(n1, n2)))  # difference of the outward normals: points along one face's surface, away from the other
    q = gp_Pnt(*(p[i] + eps * s[i] for i in range(3)))  # probe a little way along face 2's side
    return BRepClass3d_SolidClassifier(solid, q, 1e-9).State() == TopAbs_IN  # inside material: the corner opens into the void on the far side, so it is concave (at a convex edge this point is outside)


def recognize(shape, topology=None) -> list[Recognized]:  # find features of a solid
    from .picking import Topology  # numbering
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface  # geometry
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cone, GeomAbs_Plane, GeomAbs_Torus  # types
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    topo = topology or Topology(shape)  # same numbering as picking
    faces = topo.face_shapes  # numbered faces
    index_of = lambda f: next((i for i, g in enumerate(faces) if g.IsSame(f)), -1)  # face number
    amap = _ancestors(shape)  # edge -> faces
    solid = _first_solid(shape)  # for classification
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    diag = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) or 1.0  # size
    eps = max(1e-4, diag * 1e-4)  # probe distance
    out: list[Recognized] = []  # result
    groups = _group_cylinders(_cylinders(shape, faces))  # cylinder walls
    hole_faces: set[int] = set()  # faces that belong to a hole (cylinder, step or cone)
    for g in groups:  # holes, bosses, fillets
        c, span = g["cyl"], g["span"]  # reference face, angle
        ax = c.axis  # unit axis
        lo, hi = g["lo"], g["hi"]  # axial range along the axis
        base = tuple(c.origin[i] - ax[i] * _dot(c.origin, ax) for i in range(3))  # origin projected so that point(t) = base + ax * t
        full = span > 2 * math.pi - 1e-3  # whole circumference
        idx = [f.index for f in g["faces"]]  # face numbers
        if full and c.concave:  # a hole
            ends = []  # classification of both ends
            for sign, t_end in ((1.0, hi), (-1.0, lo)):  # high end looks along +axis, low end along -axis
                out_dir = tuple(sign * a for a in ax)  # direction leaving the hole through this end
                info = {"type": "open", "faces": [], "D": None, "depth": 0.0, "angle": None}  # default: plain opening
                for f in g["faces"]:  # end edges of the wall
                    for e in _edges(f.face):  # each edge
                        ce = BRepAdaptor_Curve(e)  # curve
                        if ce.GetType() != GeomAbs_Circle:  # seam lines etc.
                            continue  # skip
                        tm = _dot(_edge_mid(e), ax)  # axial position of the edge
                        if abs(tm - t_end) > 1e-5:  # other end
                            continue  # skip
                        for nb in _neighbours(amap, e, f.face):  # what lies beyond
                            ni = index_of(nb)  # number
                            sb = BRepAdaptor_Surface(nb)  # its surface
                            if sb.GetType() == GeomAbs_Plane:  # flat: surface, step or floor
                                n = face_mid(nb)[1]  # outward normal
                                along = _dot(n, out_dir)  # towards the outside?
                                if along < -0.5:  # faces into the hole: a floor
                                    info = {"type": "bottom", "faces": [ni]}  # blind end
                                else:  # open side: maybe a counterbore step
                                    step = _counterbore_beyond(nb, ax, base, c.radius, amap, faces, index_of)  # larger coaxial hole wall on the far side
                                    info = {"type": "counterbore", "faces": [ni] + step["faces"], "D": step["D"], "depth": step["depth"]} if step else {"type": "open", "faces": [ni]}  # classify
                            elif sb.GetType() == GeomAbs_Cone and _concave_conic(nb):  # concave cone
                                cone = sb.Cone()  # geometry
                                r_edge = c.radius  # radius at the shared circle
                                h = abs((_dot(_v(cone.Location()), ax)) - t_end)  # not used for the shape, only to be explicit
                                ub = _cone_far_radius(nb, ax, t_end)  # radius at the other end of the cone
                                if ub is not None and ub > r_edge + 1e-6:  # widens outwards: countersink
                                    info = {"type": "countersink", "faces": [ni], "D": 2 * ub, "angle": math.degrees(2 * abs(cone.SemiAngle()))}  # record
                                else:  # narrows: drill point
                                    info = {"type": "bottom", "faces": [ni]}  # blind end
                            else:  # sphere or other: dome bottom
                                info = {"type": "bottom", "faces": [ni]}  # blind end
                ends.append(info)  # keep
            hi_end, lo_end = ends  # high and low
            bottoms = [e for e in ends if e["type"] == "bottom"]  # blind ends
            through = not bottoms  # open both ends
            if len(bottoms) == 2:  # closed cavity: not a hole
                continue  # skip
            entry_is_high = (lo_end["type"] == "bottom") if bottoms else True  # which end is the entry
            entry = hi_end if entry_is_high else lo_end  # entry classification
            direction = tuple(-a for a in ax) if entry_is_high else ax  # into the material from the entry
            t_entry = hi if entry_is_high else lo  # axial position of the entry
            centre = tuple(base[i] + ax[i] * t_entry for i in range(3))  # entry centre
            depth = hi - lo  # cylinder wall length
            extra = [i for e in ends for i in e.get("faces", [])]  # step, cone or floor faces belonging to it
            hole_faces.update(idx + extra)  # claim
            p = {"d": 2 * c.radius, "depth": depth, "through": through, "centre": centre, "axis_in": direction, "p_low": tuple(base[i] + ax[i] * lo for i in range(3)), "p_high": tuple(base[i] + ax[i] * hi for i in range(3)), "bottom": "high" if (hi_end["type"] == "bottom") else ("low" if lo_end["type"] == "bottom" else ""), "style": "plain"}  # numbers
            p["extra_faces"], p["cyl_faces"] = extra, idx  # for the ownership check
            p["style_owner"] = True  # candidate for removal when another hole owns its faces
            style = entry["type"] if entry["type"] in ("counterbore", "countersink") else "plain"  # top feature
            p["style"] = style  # style
            if style == "counterbore":  # recess
                p.update({"cbore_d": entry["D"], "cbore_depth": entry["depth"]})  # numbers
            elif style == "countersink":  # cone
                p.update({"csink_d": entry["D"], "csink_angle": entry["angle"]})  # numbers
            text = f"Hole Ø{p['d']:.3g} x {depth:.3g} mm {'through' if through else 'blind'}"  # label
            text += f", counterbore Ø{p['cbore_d']:.3g} x {p['cbore_depth']:.3g}" if style == "counterbore" else (f", countersink Ø{p['csink_d']:.3g} x {p['csink_angle']:.0f}°" if style == "countersink" else "")  # extra
            out.append(Recognized("hole", text, sorted(set(idx + extra)), p, True))  # record
        elif full and not c.concave:  # a round boss or pin
            out.append(Recognized("boss", f"Cylindrical boss Ø{2 * c.radius:.3g} x {hi - lo:.3g} mm", idx, {"d": 2 * c.radius, "height": hi - lo, "axis": ax, "centre": tuple(base[i] + ax[i] * (lo + hi) / 2 for i in range(3))}))  # record
        elif span <= math.radians(91):  # a fillet
            out.append(Recognized("fillet", f"Fillet R{c.radius:.3g} ({'inside' if c.concave else 'outside'} corner)", idx, {"radius": c.radius, "concave": c.concave, "length": hi - lo}))  # record
        else:  # larger partial wall: slot end or half round
            out.append(Recognized("round_wall", f"Round wall R{c.radius:.3g}, {math.degrees(span):.0f}°", idx, {"radius": c.radius, "angle": math.degrees(span)}))  # record
    claimed = {i for r in out if r.kind == "hole" for i in r.params["extra_faces"]}  # step and cone faces owned by a hole
    out = [r for r in out if not (r.kind == "hole" and set(r.params["cyl_faces"]) <= claimed and r.params["style_owner"])]  # a counterbore wall is part of its hole, not a hole of its own
    for i, f in enumerate(faces):  # torus blends and flat faces and pockets
        s = BRepAdaptor_Surface(f)  # surface
        if s.GetType() == GeomAbs_Torus:  # corner blend
            out.append(Recognized("fillet", f"Corner blend, tube radius {s.Torus().MinorRadius():.3g}", [i], {"radius": s.Torus().MinorRadius(), "concave": f.Orientation() == TopAbs_REVERSED, "length": 0.0}))  # record
    ti = _topo_info(topo)  # face areas and normals
    for i, f in enumerate(faces):  # flat faces
        info = ti[i]  # facts
        if info.type != "plane" or i in hole_faces:  # not flat, or part of a hole
            continue  # next
        pt, nrm = face_mid(f)  # own normal (picking's plane normal ignores mirrored frames)
        info.normal, info.centre = nrm, info.centre  # corrected
        floor = _pocket(solid, shape, f, i, faces, amap, eps, index_of, info)  # pocket floor?
        if floor is not None:  # a pocket
            out.append(floor)  # record
            continue  # not also a plain face
        n = info.normal  # outward normal
        out.append(Recognized("planar_face", f"Flat face {info.area:.4g} mm², normal ({n[0]:.2f}, {n[1]:.2f}, {n[2]:.2f})", [i], {"area": info.area, "normal": n, "centre": info.centre}))  # record
    return out  # features


def _concave_conic(face) -> bool:  # a cylinder or cone face whose material is outside it (a hole wall)
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.GeomAbs import GeomAbs_Cone  # type
    a = BRepAdaptor_Surface(face)  # adaptor
    ax = a.Cone().Axis() if a.GetType() == GeomAbs_Cone else a.Cylinder().Axis()  # axis
    loc, d = _v(ax.Location()), _v(ax.Direction())  # point and direction
    pt, n = face_mid(face)  # point and outward normal
    w = _sub(pt, loc)  # offset
    radial = _sub(w, tuple(_dot(w, d) * x for x in d))  # sideways
    return _dot(n, radial) < 0  # normal points to the axis


def _topo_info(topo):  # the FaceInfo list
    return topo.faces  # info per face


def _counterbore_beyond(step_face, ax, base, r_small, amap, faces, index_of):  # a larger concave coaxial cylinder reachable across this flat ring: the counterbore wall
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface  # geometry
    from OCP.BRepTools import BRepTools  # parameter range
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Cylinder  # types
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    for e in _edges(step_face):  # each edge of the ring
        ce = BRepAdaptor_Curve(e)  # curve
        if ce.GetType() != GeomAbs_Circle or ce.Circle().Radius() <= r_small + 1e-6:  # not the larger circle
            continue  # next
        centre = _v(ce.Circle().Location())  # circle centre
        perp = _sub(centre, tuple(base[i] + ax[i] * _dot(centre, ax) for i in range(3)))  # offset from the axis
        if math.sqrt(_dot(perp, perp)) > 1e-5:  # not coaxial
            continue  # next
        for nb in _neighbours(amap, e, step_face):  # the wall above it
            sb = BRepAdaptor_Surface(nb)  # surface
            if sb.GetType() == GeomAbs_Cylinder and _concave_conic(nb):  # concave cylinder
                u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(nb)  # range
                return {"D": 2 * sb.Cylinder().Radius(), "depth": abs(v1 - v0), "faces": [index_of(nb)]}  # counterbore wall
    return None  # none


def _cone_far_radius(cone_face, ax, t_end):  # radius of a cone face at the end away from the hole
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.GeomAbs import GeomAbs_Circle  # type
    best = None  # result
    for e in _edges(cone_face):  # each edge
        ce = BRepAdaptor_Curve(e)  # curve
        if ce.GetType() == GeomAbs_Circle:  # a circle of the cone
            t = _dot(_edge_mid(e), ax)  # axial position
            if abs(t - t_end) > 1e-5:  # the far one
                r = ce.Circle().Radius()  # radius
                best = r if best is None else max(best, r)  # largest
    return best  # radius or None


def _pocket(solid, shape, face, i, faces, amap, eps, index_of, info):  # a flat floor whose sharp edges are all concave: depth and size; None otherwise
    from OCP.TopAbs import TopAbs_VERTEX  # kind
    from .features import _unique  # distinct explorer
    from OCP.BRep import BRep_Tool  # points
    sharp, concave = 0, 0  # edge counts
    walls: list = []  # side faces
    for e in _edges(face):  # each boundary edge
        for nb in _neighbours(amap, e, face):  # across the edge
            res = edge_is_concave(solid, e, face, nb, eps)  # concave?
            if res is None:  # smooth blend (fillet at the floor corner)
                continue  # ignore
            sharp += 1  # count
            if res:  # concave
                concave += 1  # count
                walls.append(nb)  # side wall
    if sharp < 1 or concave != sharp:  # not a pocket floor
        return None  # no
    n = info.normal  # outward (points up out of the floor)
    c0 = info.centre  # point on the floor
    top = 0.0  # highest wall vertex above the floor
    for w in walls:  # side walls
        for v in _unique(w, TopAbs_VERTEX, "Vertex"):  # corners
            p = _v(_s(BRep_Tool, "Pnt")(v))  # point
            top = max(top, _dot(_sub(p, c0), n))  # height above the floor
    if top < 1e-6:  # nothing above
        return None  # no
    x0, y0, z0, x1, y1, z1 = bbox(face)  # floor extent
    size = sorted([x1 - x0, y1 - y0, z1 - z0], reverse=True)[:2]  # two largest extents (axis aligned estimate)
    return Recognized("pocket", f"Pocket {size[0]:.3g} x {size[1]:.3g} mm, {top:.3g} mm deep (floor {info.area:.4g} mm²)", [i] + [index_of(w) for w in walls], {"depth": top, "floor_area": info.area, "normal": n, "centre": c0, "size": tuple(size)})  # record


# ---- summaries ----------------------------------------------------------------------
def summarize(found: list[Recognized]) -> dict:  # counts and the numbers people ask for
    holes = [f for f in found if f.kind == "hole"]  # holes
    by_d: dict = {}  # diameter -> count
    for h in holes:  # each
        key = round(h.params["d"], 3)  # diameter
        by_d[key] = by_d.get(key, 0) + 1  # count
    by_r: dict = {}  # fillet radius -> count
    for f in found:  # each
        if f.kind == "fillet":  # fillet
            key = round(f.params["radius"], 3)  # radius
            by_r[key] = by_r.get(key, 0) + 1  # count
    return {"holes": len(holes), "holes_by_diameter": dict(sorted(by_d.items())), "fillets_by_radius": dict(sorted(by_r.items())), "bosses": sum(1 for f in found if f.kind == "boss"), "pockets": sum(1 for f in found if f.kind == "pocket"), "planar_faces": sum(1 for f in found if f.kind == "planar_face")}  # summary


# ---- editing ------------------------------------------------------------------------
def _cylinder_solid(p0, p1, radius: float, extend0: float = 0.0, extend1: float = 0.0):  # solid cylinder from p0 to p1, optionally longer at either end
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # primitive
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    d = _sub(p1, p0)  # axis vector
    length = math.sqrt(_dot(d, d))  # length
    u = _norm(d)  # direction
    start = tuple(p0[i] - u[i] * extend0 for i in range(3))  # extended start
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*start), gp_Dir(*u)), radius, length + extend0 + extend1).Shape()  # cylinder


def find_hole(shape, centre, d: float, tol_d: float = 1e-3, tol_pos: float = 0.05) -> Recognized:  # the hole with this diameter whose axis passes nearest the point; raises when there is none
    best, best_dist = None, None  # result
    for f in recognize(shape):  # every feature
        if f.kind != "hole" or abs(f.params["d"] - d) > max(tol_d, 1e-3 * d):  # wrong kind or size
            continue  # next
        lo, hi = f.params["p_low"], f.params["p_high"]  # axis ends
        ax = _norm(_sub(hi, lo))  # axis
        w = _sub(tuple(centre), lo)  # offset of the wanted point
        t = _dot(w, ax)  # along
        perp = _sub(w, tuple(t * a for a in ax))  # sideways
        dist = math.sqrt(_dot(perp, perp))  # distance from the axis
        if best_dist is None or dist < best_dist:  # nearer
            best, best_dist = f, dist  # keep
    if best is None or best_dist > max(tol_pos, 0.5 * d):  # none close enough
        raise FeatureError(f"No hole of diameter {d:g} mm near ({centre[0]:.2f}, {centre[1]:.2f}, {centre[2]:.2f}) in the current model (did an earlier feature change it?)")  # clear error
    return best  # found


def fill_hole(shape, hole: Recognized):  # solid with the hole's cylinder wall filled in (counterbore and countersink remain)
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merger
    from .features import _fuse  # boolean
    p = hole.params  # numbers
    filler = _cylinder_solid(p["p_low"], p["p_high"], p["d"] / 2)  # exactly the old cavity
    out = _fuse(shape, filler)  # add material back
    u = ShapeUpgrade_UnifySameDomain(out, True, True, True)  # merge the seams the filler left
    u.Build()  # run
    return u.Shape()  # result


def apply_hole_edit(shape, p: dict):  # feature 'hole_edit': op = resize | move | delete, found by diameter and position
    from .features import _cut  # boolean
    hole = find_hole(shape, (p["x"], p["y"], p["z"]), float(p["d_old"]))  # the hole as it is now
    op = p.get("op", "resize")  # what to do
    if op not in ("resize", "move", "delete"):  # nonsense
        raise FeatureError("Hole edit must be resize, move or delete")  # clear error
    filled = fill_hole(shape, hole)  # remove the old wall
    if op == "delete":  # done
        return filled  # result
    hp = hole.params  # numbers
    d_new = float(p.get("d_new", hp["d"]))  # new diameter
    if d_new <= 0:  # nonsense
        raise FeatureError("Hole diameter must be greater than zero")  # clear error
    shift = (float(p.get("dx", 0.0)), float(p.get("dy", 0.0)), float(p.get("dz", 0.0))) if op == "move" else (0.0, 0.0, 0.0)  # new position
    lo = tuple(hp["p_low"][i] + shift[i] for i in range(3))  # new start
    hi = tuple(hp["p_high"][i] + shift[i] for i in range(3))  # new end
    over = 0.5  # overshoot through open ends so the cut is clean
    e_lo = 0.0 if hp["bottom"] == "low" else over  # blind end stays put
    e_hi = 0.0 if hp["bottom"] == "high" else over  # blind end stays put
    cutter = _cylinder_solid(lo, hi, d_new / 2, e_lo, e_hi)  # new cavity
    out = _cut(filled, cutter)  # drill
    if volume(out) <= 0:  # nothing left
        raise FeatureError("The edited hole removes the whole part")  # clear error
    return out  # result
