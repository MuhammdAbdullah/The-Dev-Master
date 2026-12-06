"""Small 3D maths and OpenCASCADE helpers shared by assemblies, fasteners and drawings (pure Python vectors, OCP only where real geometry is needed)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # trig and square roots
from dataclasses import dataclass  # plain records

Vec = tuple[float, float, float]  # a 3D point or direction in millimetres
Mat = tuple[Vec, Vec, Vec]  # a 3x3 rotation matrix stored as three rows

IDENTITY: Mat = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))  # no rotation


# ---- vectors -------------------------------------------------------------------------------
def add(a: Vec, b: Vec) -> Vec:  # a + b
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])  # component-wise sum


def sub(a: Vec, b: Vec) -> Vec:  # a - b
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # component-wise difference


def mul(a: Vec, k: float) -> Vec:  # a times a number
    return (a[0] * k, a[1] * k, a[2] * k)  # scaled vector


def dot(a: Vec, b: Vec) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # sum of products


def cross(a: Vec, b: Vec) -> Vec:  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # right-handed


def norm(a: Vec) -> float:  # length
    return math.sqrt(dot(a, a))  # Pythagoras


def unit(a: Vec) -> Vec:  # direction of a (zero stays zero)
    n = norm(a)  # length
    return mul(a, 1.0 / n) if n > 1e-15 else (0.0, 0.0, 0.0)  # scaled to length 1


def any_perpendicular(a: Vec) -> Vec:  # some unit vector at right angles to a
    helper = (1.0, 0.0, 0.0) if abs(a[0]) < 0.9 else (0.0, 1.0, 0.0)  # avoid a helper parallel to a
    return unit(cross(a, helper))  # perpendicular direction


# ---- rotations -------------------------------------------------------------------------------
def mat_vec(m: Mat, v: Vec) -> Vec:  # rotate a vector
    return (dot(m[0], v), dot(m[1], v), dot(m[2], v))  # rows times vector


def mat_mul(a: Mat, b: Mat) -> Mat:  # a then b applied as a*b
    cols = tuple(zip(*b))  # columns of b
    return tuple(tuple(dot(row, col) for col in cols) for row in a)  # type: ignore[return-value]  # row x column


def transpose(m: Mat) -> Mat:  # inverse of a rotation
    return tuple(zip(*m))  # type: ignore[return-value]  # rows become columns


def rot_from_vector(w: Vec) -> Mat:  # rotation vector (axis times angle in radians) to a matrix (Rodrigues)
    angle = norm(w)  # rotation angle
    if angle < 1e-15:  # no rotation
        return IDENTITY  # identity
    k = mul(w, 1.0 / angle)  # unit axis
    c, s, t = math.cos(angle), math.sin(angle), 1.0 - math.cos(angle)  # shorthand
    x, y, z = k  # axis parts
    return ((t * x * x + c, t * x * y - s * z, t * x * z + s * y),  # row 1
            (t * x * y + s * z, t * y * y + c, t * y * z - s * x),  # row 2
            (t * x * z - s * y, t * y * z + s * x, t * z * z + c))  # row 3


def vector_from_rot(m: Mat) -> Vec:  # matrix back to a rotation vector (inverse of rot_from_vector)
    c = max(-1.0, min(1.0, (m[0][0] + m[1][1] + m[2][2] - 1.0) / 2.0))  # cosine of the angle from the trace
    angle = math.acos(c)  # angle 0..pi
    if angle < 1e-12:  # no rotation
        return (0.0, 0.0, 0.0)  # zero vector
    if math.pi - angle < 1e-6:  # half turn: axis from the symmetric part
        xx, yy, zz = (m[0][0] + 1) / 2, (m[1][1] + 1) / 2, (m[2][2] + 1) / 2  # squared axis parts
        x, y, z = math.sqrt(max(xx, 0)), math.sqrt(max(yy, 0)), math.sqrt(max(zz, 0))  # magnitudes
        if x > 1e-6:  # pick signs relative to x
            y, z = math.copysign(y, m[0][1]), math.copysign(z, m[0][2])  # signs from off-diagonals
        elif y > 1e-6:  # x is zero, pick relative to y
            z = math.copysign(z, m[1][2])  # sign from off-diagonal
        return mul(unit((x, y, z)), angle)  # axis times angle
    s = 2.0 * math.sin(angle)  # scale of the skew part
    axis = ((m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)  # axis from the skew part
    return mul(axis, angle)  # axis times angle


def rot_axis_angle(axis: Vec, degrees: float) -> Mat:  # rotation about an axis by an angle in degrees
    return rot_from_vector(mul(unit(axis), math.radians(degrees)))  # via a rotation vector


@dataclass  # plain record
class Placement:  # where a component sits: rotation then translation (world = R * local + t)
    rotation: Mat = IDENTITY  # 3x3 rotation
    translation: Vec = (0.0, 0.0, 0.0)  # offset in mm

    def point(self, p: Vec) -> Vec:  # local point to world
        return add(mat_vec(self.rotation, p), self.translation)  # rotate then move

    def direction(self, d: Vec) -> Vec:  # local direction to world
        return mat_vec(self.rotation, d)  # rotate only

    def inverse_point(self, p: Vec) -> Vec:  # world point to local
        return mat_vec(transpose(self.rotation), sub(p, self.translation))  # move back then rotate back

    def to_json(self) -> dict:  # saved form: rotation vector in degrees, translation in mm
        w = vector_from_rot(self.rotation)  # rotation vector in radians
        return {"translation": list(self.translation), "rotation_deg": [math.degrees(v) for v in w]}  # readable numbers

    @staticmethod  # build from saved form
    def from_json(data: dict) -> "Placement":  # inverse of to_json
        w = tuple(math.radians(v) for v in data.get("rotation_deg", (0, 0, 0)))  # radians
        return Placement(rot_from_vector(w), tuple(float(v) for v in data.get("translation", (0, 0, 0))))  # type: ignore[arg-type]  # record


# ---- OpenCASCADE helpers (imported only when used) -------------------------------------------
def have_occt() -> bool:  # True when the OpenCASCADE bindings (OCP) can be imported
    try:  # try the import
        import OCP  # noqa: F401  OpenCASCADE bindings
        return True  # found
    except ImportError:  # not installed
        return False  # missing


def static(cls, name: str):  # OCP renamed static methods between versions (Edge_s in 7.x, Edge in 8.x); return whichever exists
    return getattr(cls, name + "_s", None) or getattr(cls, name)  # prefer the old name, fall back to the new


def occt_transform(shape, placement: Placement):  # a copy of a shape moved to a placement
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # shape transformer
    from OCP.gp import gp_Trsf  # transformation
    r, t = placement.rotation, placement.translation  # parts
    trsf = gp_Trsf()  # identity
    trsf.SetValues(r[0][0], r[0][1], r[0][2], t[0], r[1][0], r[1][1], r[1][2], t[1], r[2][0], r[2][1], r[2][2], t[2])  # 3x4 matrix
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()  # copied and moved


def occt_bbox(shape) -> tuple[Vec, Vec]:  # axis-aligned bounding box (min corner, max corner)
    from OCP.Bnd import Bnd_Box  # box
    from OCP.BRepBndLib import BRepBndLib  # box builder
    box = Bnd_Box()  # empty
    static(BRepBndLib, "Add")(shape, box)  # grow it round the shape
    lo, hi = box.CornerMin(), box.CornerMax()  # corners (Get() is not wrapped in every OCP version)
    return (lo.X(), lo.Y(), lo.Z()), (hi.X(), hi.Y(), hi.Z())  # min, max


def occt_volume(shape) -> float:  # solid volume in mm^3
    from OCP.BRepGProp import BRepGProp  # property tools
    from OCP.GProp import GProp_GProps  # container
    props = GProp_GProps()  # container
    static(BRepGProp, "VolumeProperties")(shape, props)  # compute
    return abs(props.Mass())  # volume


def occt_triangles(shape, deflection: float = 0.2) -> list[tuple[Vec, Vec, Vec]]:  # mesh a shape into triangles for the 3D view
    from OCP.BRep import BRep_Tool  # mesh access
    from OCP.BRepMesh import BRepMesh_IncrementalMesh  # mesher
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED  # face type and orientation
    from OCP.TopExp import TopExp_Explorer  # walk faces
    from OCP.TopLoc import TopLoc_Location  # face location
    from OCP.TopoDS import TopoDS  # casts
    BRepMesh_IncrementalMesh(shape, deflection)  # mesh it
    tris: list[tuple[Vec, Vec, Vec]] = []  # result
    exp = TopExp_Explorer(shape, TopAbs_FACE)  # every face
    while exp.More():  # each face
        face = static(TopoDS, "Face")(exp.Current())  # cast
        loc = TopLoc_Location()  # filled by the call
        tri = static(BRep_Tool, "Triangulation")(face, loc)  # its triangles
        if tri is not None:  # meshed
            trsf = loc.Transformation()  # face placement
            pts = [tri.Node(i).Transformed(trsf) for i in range(1, tri.NbNodes() + 1)]  # nodes in world space
            flip = face.Orientation() == TopAbs_REVERSED  # reversed faces wind the other way
            for i in range(1, tri.NbTriangles() + 1):  # each triangle
                a, b, c = tri.Triangle(i).Get()  # node numbers
                if flip:  # keep outward normals
                    b, c = c, b  # swap winding
                tris.append(tuple((p.X(), p.Y(), p.Z()) for p in (pts[a - 1], pts[b - 1], pts[c - 1])))  # type: ignore[arg-type]  # one triangle
        exp.Next()  # next face
    return tris  # triangles


def occt_compound(shapes: list):  # several shapes as one compound (for STEP export and projection)
    from OCP.BRep import BRep_Builder  # builder
    from OCP.TopoDS import TopoDS_Compound  # compound
    comp = TopoDS_Compound()  # empty
    builder = BRep_Builder()  # builder
    builder.MakeCompound(comp)  # start it
    for s in shapes:  # each shape
        builder.Add(comp, s)  # add it
    return comp  # compound
