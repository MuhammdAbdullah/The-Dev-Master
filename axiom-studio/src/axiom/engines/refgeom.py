"""Reference geometry for Mechanical CAD: planes (default, offset, angled, through three points, on a planar face chosen by a rule), axes and points. A plane is an origin plus a right-handed frame (x, y, normal) in world millimetres; sketches and features use it as their placement. Pure Python; only the face rule needs OpenCASCADE."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import dataclass, field  # records
from pathlib import Path  # files

EPS = 1e-9  # numerical zero for frames
LIMITS = ("Planes made from a face, an edge, three points or other reference geometry are associative: they are re-evaluated on every rebuild and flagged BROKEN (frame kept) when the face, edge or vertex they came from can no longer be found safely "
          "(matched by type, position, direction and size, see engines/picking.py, not by true topological names). Sketches follow their plane after the rebuild, one pass only: a plane that depends on a face created by a feature built on that same plane is not iterated. "
          "Sketches on a plane extrude along the plane normal (Front toward -y, Right toward +x) unless the feature uses the flip or both-sides option. Axes and points are inputs for sketch plane choice and for axis fields through axis_in_sketch(); the revolve feature itself still takes the sketch x or y axis.")  # honest limits

Vec = tuple[float, float, float]  # a 3D vector


def _sub(a: Vec, b: Vec) -> Vec: return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # a - b
def _add(a: Vec, b: Vec) -> Vec: return (a[0] + b[0], a[1] + b[1], a[2] + b[2])  # a + b
def _mul(a: Vec, k: float) -> Vec: return (a[0] * k, a[1] * k, a[2] * k)  # scale
def _dot(a: Vec, b: Vec) -> float: return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # dot product
def _cross(a: Vec, b: Vec) -> Vec: return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # cross product
def _len(a: Vec) -> float: return math.sqrt(_dot(a, a))  # length


def _unit(a: Vec) -> Vec:  # length one
    n = _len(a)  # length
    if n < EPS:  # no direction
        raise ValueError("A direction of zero length cannot define a plane or axis")  # clear error
    return (a[0] / n, a[1] / n, a[2] / n)  # scaled


def _rotate(v: Vec, k: Vec, angle: float) -> Vec:  # v turned by angle (radians) about the unit axis k (Rodrigues)
    c, s = math.cos(angle), math.sin(angle)  # trig
    return _add(_add(_mul(v, c), _mul(_cross(k, v), s)), _mul(k, _dot(k, v) * (1 - c)))  # formula


@dataclass  # plain record
class RefPlane:  # an infinite plane with a sketch frame
    name: str  # shown in the tree
    origin: Vec = (0.0, 0.0, 0.0)  # sketch (0, 0) in world mm
    x: Vec = (1.0, 0.0, 0.0)  # sketch x direction
    normal: Vec = (0.0, 0.0, 1.0)  # extrude direction
    note: str = ""  # how it was made
    assoc: dict | None = None  # how it follows the model (None = fixed numbers); see evaluate_plane
    broken: str = ""  # why the last re-evaluation failed (frame kept from the last good one)

    @property
    def y(self) -> Vec:  # sketch y direction (normal x x-direction, right handed)
        return _cross(self.normal, self.x)  # y

    def to_world(self, u: float, v: float, w: float = 0.0) -> Vec:  # sketch point (u, v) at height w along the normal
        o, x, y, n = self.origin, self.x, self.y, self.normal  # frame
        return (o[0] + u * x[0] + v * y[0] + w * n[0], o[1] + u * x[1] + v * y[1] + w * n[1], o[2] + u * x[2] + v * y[2] + w * n[2])  # world point

    def to_local(self, p: Vec) -> Vec:  # world point to (u, v, w)
        d = _sub(p, self.origin)  # relative
        return (_dot(d, self.x), _dot(d, self.y), _dot(d, self.normal))  # components

    def is_top(self) -> bool:  # identical to the world XY plane (no placement needed)
        return _len(self.origin) < 1e-9 and _len(_sub(self.x, (1, 0, 0))) < 1e-9 and _len(_sub(self.normal, (0, 0, 1))) < 1e-9  # same frame

    def to_dict(self) -> dict:  # for saving
        d = self.frame_dict()  # frame and note
        if self.assoc:  # associative planes keep their recipe
            d["assoc"] = self.assoc  # how to re-evaluate
        if self.broken:  # last failure
            d["broken"] = self.broken  # message
        return d  # plain data

    def frame_dict(self) -> dict:  # only the numbers (what a sketch stores)
        return {"name": self.name, "origin": list(self.origin), "x": list(self.x), "normal": list(self.normal), "note": self.note}  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "RefPlane":  # from saved data
        return cls(d["name"], tuple(d["origin"]), _unit(tuple(d["x"])), _unit(tuple(d["normal"])), d.get("note", ""), d.get("assoc"), d.get("broken", ""))  # rebuild


STANDARD = {  # default planes; Top is the world XY plane (z up), so old sketches keep working
    "Top plane": RefPlane("Top plane", (0, 0, 0), (1, 0, 0), (0, 0, 1), "world XY, normal +z"),
    "Front plane": RefPlane("Front plane", (0, 0, 0), (1, 0, 0), (0, -1, 0), "world XZ, sketch y = world z, normal -y"),
    "Right plane": RefPlane("Right plane", (0, 0, 0), (0, 1, 0), (1, 0, 0), "world YZ, sketch y = world z, normal +x"),
}


def resolve_plane(name: str, plane_def: dict | None = None) -> RefPlane:  # the plane a sketch sits on; saved definition first, then the default planes, else Top
    if plane_def:  # user plane stored with the sketch
        return RefPlane.from_dict(plane_def)  # rebuild
    return STANDARD.get(name, STANDARD["Top plane"])  # old files and unknown names are Top


# ---- making planes ------------------------------------------------------------------
def offset_plane(base: RefPlane, distance: float, name: str = "Plane") -> RefPlane:  # parallel to base, moved along its normal
    return RefPlane(name, base.to_world(0, 0, distance), base.x, base.normal, f"{distance:g} mm from {base.name}")  # moved


def angle_plane(base: RefPlane, about: str, degrees: float, name: str = "Plane") -> RefPlane:  # base turned about its own sketch 'x' or 'y' axis (through its origin)
    if about not in ("x", "y"):  # only the two sketch axes
        raise ValueError("Angle planes turn about the base plane's x or y axis")  # clear error
    k = base.x if about == "x" else base.y  # turning axis
    a = math.radians(degrees)  # angle
    return RefPlane(name, base.origin, _unit(_rotate(base.x, k, a)), _unit(_rotate(base.normal, k, a)), f"{degrees:g} deg about {base.name} {about}-axis")  # turned frame


def three_point_plane(p1: Vec, p2: Vec, p3: Vec, name: str = "Plane") -> RefPlane:  # through three points: origin p1, x toward p2, normal by the right-hand rule p1 -> p2 -> p3
    a, b = _sub(p2, p1), _sub(p3, p1)  # two edges
    n = _cross(a, b)  # normal direction
    if _len(n) < 1e-9 * max(_len(a) * _len(b), 1.0):  # collinear or repeated points
        raise ValueError("The three points lie on one line (or two are the same), so they do not define a plane")  # clear error
    return RefPlane(name, tuple(p1), _unit(a), _unit(n), "through three points")  # frame


FACE_RULES = ("top", "bottom", "front", "back", "left", "right")  # faces chosen by direction (front = lowest y)
_FACE_DIR = {"top": (0, 0, 1), "bottom": (0, 0, -1), "front": (0, -1, 0), "back": (0, 1, 0), "left": (-1, 0, 0), "right": (1, 0, 0)}  # outward direction per rule


def face_plane(shape, rule: str = "top", name: str = "Plane") -> RefPlane:  # plane on the biggest flat face that faces the rule's direction furthest out (for example the top face of the part); origin at the face centre
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface type
    from OCP.BRepGProp import BRepGProp  # area and centre
    from OCP.GeomAbs import GeomAbs_Plane  # planar
    from OCP.GProp import GProp_GProps  # container
    from OCP.TopAbs import TopAbs_REVERSED  # orientation flag
    from . import features as ftr  # face walker
    if rule not in FACE_RULES:  # unknown
        raise ValueError(f"Face rule must be one of {', '.join(FACE_RULES)}")  # clear error
    want = _FACE_DIR[rule]  # outward direction
    best = None  # (reach, area, centre, normal)
    for f in ftr._faces(shape):  # each face
        surf = BRepAdaptor_Surface(f)  # surface
        if surf.GetType() != GeomAbs_Plane:  # curved
            continue  # skip
        d = surf.Plane().Axis().Direction()  # surface normal
        n = (d.X(), d.Y(), d.Z())  # as tuple
        if f.Orientation() == TopAbs_REVERSED:  # material side flips it
            n = _mul(n, -1)  # outward normal
        if _dot(n, want) < 1 - 1e-6:  # not facing the wanted way
            continue  # skip
        props = GProp_GProps()  # container
        ftr._s(BRepGProp, "SurfaceProperties")(f, props)  # area and centre
        c = props.CentreOfMass()  # centre
        centre = (c.X(), c.Y(), c.Z())  # tuple
        reach = _dot(centre, want)  # how far out along the direction
        if best is None or reach > best[0] + 1e-6 or (abs(reach - best[0]) <= 1e-6 and props.Mass() > best[1]):  # further out, or bigger at the same reach
            best = (reach, props.Mass(), centre, n)  # keep it
    if best is None:  # none
        raise ValueError(f"The part has no flat {rule} face")  # clear error
    _reach, _area, centre, n = best  # winner
    x = (1.0, 0.0, 0.0) if abs(n[0]) < 0.5 else (0.0, 1.0, 0.0)  # sketch x: world x, or world y for faces looking along x
    return RefPlane(name, centre, x, n, f"{rule} face of the part")  # frame


# ---- axes and points ----------------------------------------------------------------
@dataclass  # plain record
class RefAxis:  # an infinite line
    name: str  # shown in the tree
    origin: Vec = (0.0, 0.0, 0.0)  # a point on it
    direction: Vec = (0.0, 0.0, 1.0)  # unit direction
    assoc: dict | None = None  # how it follows the model (None = fixed)
    broken: str = ""  # why the last re-evaluation failed

    def to_dict(self) -> dict:  # for saving
        d = {"name": self.name, "origin": list(self.origin), "direction": list(self.direction)}  # plain data
        if self.assoc:  # recipe
            d["assoc"] = self.assoc  # keep
        if self.broken:  # failure
            d["broken"] = self.broken  # keep
        return d  # data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "RefAxis":  # from saved data
        return cls(d["name"], tuple(d["origin"]), _unit(tuple(d["direction"])), d.get("assoc"), d.get("broken", ""))  # rebuild


def axis_two_points(p1: Vec, p2: Vec, name: str = "Axis") -> RefAxis:  # through two points
    return RefAxis(name, tuple(p1), _unit(_sub(p2, p1)))  # axis


def axis_plane_normal(plane: RefPlane, name: str = "Axis") -> RefAxis:  # through the plane's origin, square to it
    return RefAxis(name, plane.origin, plane.normal)  # axis


@dataclass  # plain record
class RefPoint:  # a point in world mm
    name: str  # shown in the tree
    p: Vec = (0.0, 0.0, 0.0)  # position
    assoc: dict | None = None  # how it follows the model (None = fixed)
    broken: str = ""  # why the last re-evaluation failed

    def to_dict(self) -> dict:  # for saving
        d = {"name": self.name, "p": list(self.p)}  # plain data
        if self.assoc:  # recipe
            d["assoc"] = self.assoc  # keep
        if self.broken:  # failure
            d["broken"] = self.broken  # keep
        return d  # data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "RefPoint":  # from saved data
        return cls(d["name"], tuple(d["p"]), d.get("assoc"), d.get("broken", ""))  # rebuild


def point_on_plane(plane: RefPlane, u: float, v: float, name: str = "Point") -> RefPoint:  # sketch coordinates on a plane to a world point
    return RefPoint(name, plane.to_world(u, v))  # point


@dataclass  # plain record
class RefSet:  # everything the user added to a part
    planes: list[RefPlane] = field(default_factory=list)  # user planes
    axes: list[RefAxis] = field(default_factory=list)  # user axes
    points: list[RefPoint] = field(default_factory=list)  # user points

    def plane_named(self, name: str) -> RefPlane | None:  # default or user plane by name
        return STANDARD.get(name) or next((p for p in self.planes if p.name == name), None)  # lookup

    def plane_names(self) -> list[str]:  # every plane a sketch can sit on
        return list(STANDARD) + [p.name for p in self.planes]  # defaults first

    def axis_named(self, name: str) -> RefAxis | None:  # user axis by name
        return next((a for a in self.axes if a.name == name), None)  # lookup

    def axis_names(self) -> list[str]:  # every axis a feature dialog can offer
        return [a.name for a in self.axes]  # names

    def refresh(self, shape) -> list[str]:  # re-evaluate every associative item against the current part; returns one message per broken item
        return refresh_refs(self, shape)  # see below

    def next_name(self, kind: str) -> str:  # "Plane 1", "Axis 2", ...
        used = {r.name for r in self.planes + self.axes + self.points}  # taken
        n = 1  # counter
        while f"{kind} {n}" in used:  # taken
            n += 1  # next
        return f"{kind} {n}"  # free

    def to_dict(self) -> dict:  # for saving
        return {"planes": [p.to_dict() for p in self.planes], "axes": [a.to_dict() for a in self.axes], "points": [p.to_dict() for p in self.points]}  # plain data


def save_refs(path: Path, refs: RefSet) -> None:  # write cad/refgeom.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps(refs.to_dict(), indent=2), encoding="utf-8")  # save


def load_refs(path: Path) -> RefSet:  # read cad/refgeom.json (missing file = nothing)
    if not path.exists():  # nothing saved
        return RefSet()  # empty
    d = json.loads(path.read_text(encoding="utf-8"))  # parse
    return RefSet([RefPlane.from_dict(p) for p in d.get("planes", [])], [RefAxis.from_dict(a) for a in d.get("axes", [])], [RefPoint.from_dict(p) for p in d.get("points", [])])  # records


# ---- associative reference geometry ------------------------------------------------
# A recipe ("assoc") is plain JSON stored with the item. refresh_refs() re-evaluates every recipe against the rebuilt part.
#   plane : {"type": "face", "desc": <face descriptor>, "offset": mm} | {"type": "rule", "rule": "top", "offset": mm} | {"type": "points", "pts": [ref, ref, ref]}
#           | {"type": "mid", "a": src, "b": src} (src = {"plane": name} or {"face": desc}) | {"type": "curve_normal", "desc": <edge descriptor>, "t": 0..1}
#           | {"type": "offset", "base": name, "distance": mm} | {"type": "angle", "base": name, "about": "x"|"y", "degrees": deg}
#   axis  : {"type": "cylinder"|"edge", "desc": <descriptor>} | {"type": "plane_normal", "plane": name} | {"type": "points", "pts": [ref, ref]}
#   point : {"type": "axis_plane", "axis": name, "plane": name}
#   ref   : {"fixed": [x, y, z]} | {"point": name} | {"vertex": [x, y, z]} (snaps to the nearest vertex of the part) | {"edge_mid": <edge descriptor>}
def _frame_x(n: Vec) -> Vec:  # a sketch x direction square to the normal
    ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.5 else (0.0, 1.0, 0.0)  # world x, or world y for faces looking along x
    return _unit(_sub(ref, _mul(n, _dot(ref, n))))  # in-plane part


def _need_topo(shape, topo):  # the part's numbered topology
    if topo is not None:  # already built
        return topo  # reuse
    if shape is None:  # no part
        raise ValueError("there is no part to take the reference from (the feature history is empty)")  # clear error
    from .picking import Topology  # numbering
    return Topology(shape)  # explore once


def _resolve_face(topo, desc: dict) -> int:  # index of a stored face pick; a flat face still lying in the same plane wins over a look-alike elsewhere (a boss on a top face must not hide the top face)
    from . import picking as pk  # tolerances
    if desc.get("type") == "plane" and desc.get("n") and any(desc["n"]):  # flat face
        n0, c0 = tuple(desc["n"]), tuple(desc["c"])  # stored normal and centre
        same = [f for f in topo.faces if f.type == "plane" and f.normal and _dot(f.normal, n0) > 0.999 and abs(_dot(f.normal, _sub(f.centre, c0))) < 1e-3]  # coplanar flat faces facing the same way
        if len(same) == 1:  # unique
            return same[0].index  # found
        if len(same) > 1:  # the face was split
            sc = sorted((_len(_sub(f.centre, c0)), f.index) for f in same)  # nearest first
            if sc[1][0] >= pk.AMBIGUITY * max(sc[0][0], pk.TIGHT_MM):  # clearly nearest
                return sc[0][1]  # found
            raise ValueError("the picked face was split and the pieces are about equally close; pick it again")  # clear error
    return topo.resolve(desc)  # moved face: type, direction and distance


def _planar(topo, desc: dict):  # facts of a stored flat face; the descriptor is refreshed so later moves are followed step by step
    fi = topo.faces[_resolve_face(topo, desc)]  # current face
    if fi.normal is None:  # not flat any more
        raise ValueError("the picked face is no longer flat")  # clear error
    desc.update(topo.descriptor("face", fi.index))  # follow it
    return fi  # facts


def _face_frame(fi, offset: float = 0.0) -> tuple[Vec, Vec, Vec]:  # (origin, x, normal) of a flat face, moved along its outward normal
    n = fi.normal  # outward normal
    return _add(fi.centre, _mul(n, offset)), _frame_x(n), n  # frame


def _vertices(shape) -> list[Vec]:  # positions of every distinct vertex
    from OCP.BRep import BRep_Tool  # vertex position
    from OCP.TopAbs import TopAbs_VERTEX  # type
    from . import features as ftr  # walker
    out = []  # points
    for v in ftr._unique(shape, TopAbs_VERTEX, "Vertex"):  # each vertex
        p = ftr._s(BRep_Tool, "Pnt")(v)  # point
        out.append((p.X(), p.Y(), p.Z()))  # tuple
    return out  # list


def snap_vertex(shape, p: Vec, limit: float) -> Vec | None:  # the vertex of the part nearest to p when it is within limit and clearly the nearest; else None
    from . import picking as pk  # tolerance
    sc = sorted((_len(_sub(v, p)), v) for v in _vertices(shape))  # nearest first
    if not sc or sc[0][0] > limit:  # none close
        return None  # no snap
    if len(sc) > 1 and sc[1][0] < pk.AMBIGUITY * max(sc[0][0], pk.TIGHT_MM):  # two about equally near
        return None  # unsafe
    return sc[0][1]  # snapped


def _point_of(ref: dict, refs: "RefSet", shape, topo) -> Vec:  # world position of one point reference (the ref is refreshed in place)
    if "fixed" in ref:  # plain numbers
        return tuple(ref["fixed"])  # position
    if "point" in ref:  # another reference point
        pt = next((q for q in refs.points if q.name == ref["point"]), None)  # lookup
        if pt is None:  # deleted
            raise ValueError(f"reference point '{ref['point']}' no longer exists")  # clear error
        return pt.p  # its position
    if "edge_mid" in ref:  # centre of an edge
        topo = _need_topo(shape, topo)  # topology
        idx = topo.resolve(ref["edge_mid"])  # edge now
        ref["edge_mid"] = topo.descriptor("edge", idx)  # follow it
        return topo.edges[idx].centre  # midpoint of a straight edge
    if "vertex" in ref:  # a vertex of the part
        if shape is None:  # no part
            raise ValueError("there is no part to take the vertex from")  # clear error
        old = tuple(ref["vertex"])  # last position
        topo = _need_topo(shape, topo)  # for the size
        v = snap_vertex(shape, old, 0.3 * topo.diagonal)  # nearest vertex
        if v is None:  # lost
            raise ValueError("the picked vertex no longer exists (or two vertices are about equally close); pick it again")  # clear error
        ref["vertex"] = [round(c, 6) for c in v]  # follow it
        return v  # position
    raise ValueError("unknown point reference")  # corrupt data


def _round_axis(topo, desc: dict) -> tuple[Vec, Vec]:  # (point on the axis, direction) of a cylinder or cone face, a circular edge or a straight edge
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface  # kernel geometry
    xyz = lambda q: (q.X(), q.Y(), q.Z())  # tuple
    if desc.get("kind") == "face":  # round face
        idx = topo.resolve(desc)  # face now
        fi = topo.faces[idx]  # facts
        surf = BRepAdaptor_Surface(topo.face_shapes[idx])  # surface
        if fi.type == "cylinder":  # cylinder
            ax = surf.Cylinder().Axis()  # axis
        elif fi.type == "cone":  # cone
            ax = surf.Cone().Axis()  # axis
        else:  # not round
            raise ValueError("the picked face is not a cylinder or cone, so it has no axis")  # clear error
        desc.update(topo.descriptor("face", idx))  # follow it
        return xyz(ax.Location()), _unit(xyz(ax.Direction()))  # axis
    idx = topo.resolve(desc)  # edge now
    ei = topo.edges[idx]  # facts
    desc.update(topo.descriptor("edge", idx))  # follow it
    if ei.type == "line":  # straight edge
        return ei.centre, _unit(ei.direction)  # through its midpoint
    if ei.type == "circle":  # circle or arc: axis through its centre, square to its plane
        ax = BRepAdaptor_Curve(topo.edge_shapes[idx]).Circle().Axis()  # axis of the circle
        return xyz(ax.Location()), _unit(xyz(ax.Direction()))  # axis
    raise ValueError("the picked edge is neither straight nor circular, so it has no axis")  # clear error


def _curve_point_tangent(topo, desc: dict, t: float) -> tuple[Vec, Vec]:  # point and unit tangent at fraction t (0 to 1 of the curve parameter) of a picked edge
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.gp import gp_Pnt, gp_Vec  # outputs
    idx = topo.resolve(desc)  # edge now
    desc.update(topo.descriptor("edge", idx))  # follow it
    curve = BRepAdaptor_Curve(topo.edge_shapes[idx])  # curve
    u = curve.FirstParameter() + t * (curve.LastParameter() - curve.FirstParameter())  # parameter
    p, v = gp_Pnt(), gp_Vec()  # results
    curve.D1(u, p, v)  # point and derivative
    return (p.X(), p.Y(), p.Z()), _unit((v.X(), v.Y(), v.Z()))  # tangent has length one


def mid_plane(a: RefPlane, b: RefPlane, name: str = "Plane") -> RefPlane:  # halfway between two parallel planes (normals equal or opposite)
    if _len(_cross(a.normal, b.normal)) > 1e-6:  # not parallel
        raise ValueError("A mid-plane needs two parallel planes or faces")  # clear error
    d = _dot(_sub(b.origin, a.origin), a.normal) / 2.0  # half the gap along a's normal
    return RefPlane(name, _add(a.origin, _mul(a.normal, d)), a.x, a.normal, f"midway between {a.name} and {b.name}")  # frame


def curve_normal_plane(point: Vec, tangent: Vec, name: str = "Plane") -> RefPlane:  # square to a curve at a point: normal = tangent
    n = _unit(tangent)  # direction
    x = _frame_x(n) if abs(n[2]) > 0.9 else _unit(_cross((0.0, 0.0, 1.0), n))  # x horizontal when it can be
    return RefPlane(name, tuple(point), x, n, "normal to a curve")  # frame


def axis_plane_point(axis: RefAxis, plane: RefPlane, name: str = "Point") -> RefPoint:  # where the axis pierces the plane
    dn = _dot(axis.direction, plane.normal)  # how square the axis is to the plane
    if abs(dn) < 1e-9:  # parallel
        raise ValueError("The axis is parallel to the plane, so they do not meet at one point")  # clear error
    t = _dot(_sub(plane.origin, axis.origin), plane.normal) / dn  # distance along the axis
    return RefPoint(name, _add(axis.origin, _mul(axis.direction, t)))  # point


def axis_in_sketch(axis: RefAxis, plane: RefPlane) -> tuple[tuple[float, float], tuple[float, float]] | None:  # the axis seen in a sketch plane: ((u, v) of a point on it, unit (du, dv)); None when it is square to the plane
    o = plane.to_local(axis.origin)  # origin in sketch coordinates
    du, dv = _dot(axis.direction, plane.x), _dot(axis.direction, plane.y)  # in-plane components
    m = math.hypot(du, dv)  # length of the projection
    if m < 1e-9:  # square to the plane
        return None  # no line
    return (o[0], o[1]), (du / m, dv / m)  # projected axis


def sketch_axis_choice(axis: RefAxis, plane: RefPlane, tol: float = 1e-6) -> str | None:  # "x" or "y" when the axis IS the sketch x or y axis of the plane (lies in it, through its origin), else None; the revolve feature takes those two
    loc = plane.to_local(axis.origin)  # origin
    if abs(loc[2]) > tol or abs(_dot(axis.direction, plane.normal)) > tol:  # not in the plane
        return None  # no
    for name, d, other in (("x", plane.x, loc[1]), ("y", plane.y, loc[0])):  # each sketch axis
        if abs(abs(_dot(axis.direction, d)) - 1.0) < tol and abs(other) < tol:  # parallel and through the origin
            return name  # match
    return None  # none


def axes_for_plane(refs: "RefSet", plane: RefPlane) -> list[dict]:  # axes a sketch on this plane (or an axis field) can use, each with its place in the sketch
    out = []  # result
    for ax in refs.axes:  # each user axis
        seen = axis_in_sketch(ax, plane)  # projected
        if seen is not None:  # a line in the sketch
            out.append({"name": ax.name, "point": seen[0], "dir": seen[1], "sketch_axis": sketch_axis_choice(ax, plane)})  # entry
    return out  # list


def _eval_plane(a: dict, refs: "RefSet", shape, topo) -> tuple[Vec, Vec, Vec]:  # (origin, x, normal) from a plane recipe
    kind = a["type"]  # recipe type
    if kind == "face":  # on a picked flat face
        return _face_frame(_planar(_need_topo(shape, topo), a["desc"]), float(a.get("offset", 0.0)))  # frame
    if kind == "rule":  # biggest face by direction
        if shape is None:  # no part
            raise ValueError("there is no part to take the face from")  # clear error
        pl = face_plane(shape, a["rule"], "tmp")  # frame
        return _add(pl.origin, _mul(pl.normal, float(a.get("offset", 0.0)))), pl.x, pl.normal  # moved
    if kind == "points":  # three references
        pl = three_point_plane(*[_point_of(r, refs, shape, topo) for r in a["pts"]])  # plane
        return pl.origin, pl.x, pl.normal  # frame
    if kind == "mid":  # between two planes or faces
        frames = []  # two frames
        for src in (a["a"], a["b"]):  # each side
            if "plane" in src:  # a plane by name
                pl = refs.plane_named(src["plane"])  # lookup
                if pl is None:  # deleted
                    raise ValueError(f"plane '{src['plane']}' no longer exists")  # clear error
                frames.append(RefPlane("a", pl.origin, pl.x, pl.normal))  # frame
            else:  # a face
                o, x, n = _face_frame(_planar(_need_topo(shape, topo), src["face"]))  # frame
                frames.append(RefPlane("a", o, x, n))  # frame
        m = mid_plane(frames[0], frames[1])  # halfway
        return m.origin, m.x, m.normal  # frame
    if kind == "curve_normal":  # square to an edge at a point
        p, tan = _curve_point_tangent(_need_topo(shape, topo), a["desc"], float(a.get("t", 0.5)))  # point and direction
        pl = curve_normal_plane(p, tan)  # plane
        return pl.origin, pl.x, pl.normal  # frame
    if kind in ("offset", "angle"):  # from another plane
        base = refs.plane_named(a["base"])  # lookup
        if base is None:  # deleted
            raise ValueError(f"base plane '{a['base']}' no longer exists")  # clear error
        pl = offset_plane(base, float(a["distance"])) if kind == "offset" else angle_plane(base, a["about"], float(a["degrees"]))  # plane
        return pl.origin, pl.x, pl.normal  # frame
    raise ValueError(f"unknown plane recipe '{kind}'")  # corrupt data


def _eval_axis(a: dict, refs: "RefSet", shape, topo) -> tuple[Vec, Vec]:  # (origin, direction) from an axis recipe
    kind = a["type"]  # recipe type
    if kind in ("cylinder", "edge"):  # from a picked round face or an edge
        return _round_axis(_need_topo(shape, topo), a["desc"])  # axis
    if kind == "plane_normal":  # square to a plane
        pl = refs.plane_named(a["plane"])  # lookup
        if pl is None:  # deleted
            raise ValueError(f"plane '{a['plane']}' no longer exists")  # clear error
        return pl.origin, pl.normal  # axis
    if kind == "points":  # through two references
        p, q = (_point_of(r, refs, shape, topo) for r in a["pts"])  # positions
        return p, _unit(_sub(q, p))  # axis
    raise ValueError(f"unknown axis recipe '{kind}'")  # corrupt data


def _eval_point(a: dict, refs: "RefSet", shape, topo) -> Vec:  # position from a point recipe
    if a["type"] == "axis_plane":  # axis meets plane
        ax, pl = refs.axis_named(a["axis"]), refs.plane_named(a["plane"])  # lookups
        if ax is None or pl is None:  # deleted
            raise ValueError("the axis or plane of this point no longer exists")  # clear error
        return axis_plane_point(ax, pl).p  # intersection
    raise ValueError(f"unknown point recipe '{a['type']}'")  # corrupt data


def refresh_refs(refs: "RefSet", shape) -> list[str]:  # re-evaluate planes, then axes, then points (later items may use earlier ones); a failing item keeps its last frame and is flagged
    msgs: list[str] = []  # one per broken item
    topo = None  # built on demand
    if shape is not None and any(i.assoc for i in refs.planes + refs.axes + refs.points):  # something follows the part
        try:  # a shape the explorer cannot read
            from .picking import Topology  # numbering
            topo = Topology(shape)  # explore once
        except Exception:  # keep going: items that need it report
            topo = None  # per-item message
    for kind, items, run in (("plane", refs.planes, _eval_plane), ("axis", refs.axes, _eval_axis), ("point", refs.points, _eval_point)):  # in dependency order
        for it in items:  # each item
            if not it.assoc:  # fixed numbers
                continue  # next
            try:  # evaluate
                got = run(it.assoc, refs, shape, topo)  # new geometry
            except (ValueError, KeyError) as exc:  # lost or invalid
                it.broken = str(exc.args[0] if exc.args else exc)  # message
                msgs.append(f"{it.name}: {it.broken}")  # report
                continue  # keep the last frame
            it.broken = ""  # fine again
            if kind == "plane":  # frame
                o, x, n = tuple(got[0]), _unit(got[1]), _unit(got[2])  # new frame
                if it.assoc["type"] in ("face", "rule", "mid") and _len(_cross(n, it.normal)) < 1e-6 and _dot(n, it.normal) > 0:  # the face only moved along its normal (or changed shape): keep the sketch origin and x where they were, or sketches on it would jump when a hole or boss changes the face centre
                    o, x = _add(it.origin, _mul(n, _dot(_sub(o, it.origin), n))), it.x  # slide along the normal only
                it.origin, it.x, it.normal = o, x, n  # follow
            elif kind == "axis":  # line
                it.origin, it.direction = tuple(got[0]), _unit(got[1])  # follow
            else:  # point
                it.p = tuple(got)  # follow
    return msgs  # broken items


def make_plane(refs: RefSet, shape, assoc: dict, name: str, note: str) -> RefPlane:  # an associative plane from a recipe (raises ValueError when it cannot be evaluated now)
    o, x, n = _eval_plane(assoc, refs, shape, None)  # frame now
    return RefPlane(name, tuple(o), _unit(x), _unit(n), note, assoc)  # plane


def make_axis(refs: RefSet, shape, assoc: dict, name: str) -> RefAxis:  # an associative axis from a recipe
    o, d = _eval_axis(assoc, refs, shape, None)  # line now
    return RefAxis(name, tuple(o), _unit(d), assoc)  # axis


def make_point(refs: RefSet, shape, assoc: dict, name: str) -> RefPoint:  # an associative point from a recipe
    return RefPoint(name, tuple(_eval_point(assoc, refs, shape, None)), assoc)  # point
