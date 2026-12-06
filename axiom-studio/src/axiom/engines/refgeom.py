"""Reference geometry for Mechanical CAD: planes (default, offset, angled, through three points, on a planar face chosen by a rule), axes and points. A plane is an origin plus a right-handed frame (x, y, normal) in world millimetres; sketches and features use it as their placement. Pure Python; only the face rule needs OpenCASCADE."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import dataclass, field  # records
from pathlib import Path  # files

EPS = 1e-9  # numerical zero for frames
LIMITS = "Reference geometry is static: a plane made from a face or by three points does not follow later changes to the part. Axes and points are drawn and listed but no feature takes them as input yet (revolve still uses the sketch x or y axis). Sketches on a plane extrude along the plane normal, so Front extrudes toward -y and Right toward +x."  # honest limits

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
        return {"name": self.name, "origin": list(self.origin), "x": list(self.x), "normal": list(self.normal), "note": self.note}  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "RefPlane":  # from saved data
        return cls(d["name"], tuple(d["origin"]), _unit(tuple(d["x"])), _unit(tuple(d["normal"])), d.get("note", ""))  # rebuild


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

    def to_dict(self) -> dict:  # for saving
        return {"name": self.name, "origin": list(self.origin), "direction": list(self.direction)}  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "RefAxis":  # from saved data
        return cls(d["name"], tuple(d["origin"]), _unit(tuple(d["direction"])))  # rebuild


def axis_two_points(p1: Vec, p2: Vec, name: str = "Axis") -> RefAxis:  # through two points
    return RefAxis(name, tuple(p1), _unit(_sub(p2, p1)))  # axis


def axis_plane_normal(plane: RefPlane, name: str = "Axis") -> RefAxis:  # through the plane's origin, square to it
    return RefAxis(name, plane.origin, plane.normal)  # axis


@dataclass  # plain record
class RefPoint:  # a point in world mm
    name: str  # shown in the tree
    p: Vec = (0.0, 0.0, 0.0)  # position

    def to_dict(self) -> dict:  # for saving
        return {"name": self.name, "p": list(self.p)}  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "RefPoint":  # from saved data
        return cls(d["name"], tuple(d["p"]))  # rebuild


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
