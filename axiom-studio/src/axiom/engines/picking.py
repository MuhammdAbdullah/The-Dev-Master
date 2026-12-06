"""3D picking support for OpenCASCADE parts: stable face and edge indices, a triangle -> face map and a polyline -> edge map for the viewport, robust pick descriptors that are stored in features, and measuring between picks.

Index rule: faces and edges are numbered in the order OpenCASCADE's explorer first meets them (distinct shapes only). The same history rebuilt on the same machine gives the same numbering, but the numbering changes when upstream features change, so features store a DESCRIPTOR (type, centre, direction, size) and the index only as a hint. See `resolve`."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records

from .features import FeatureError, _cast, _edges, _faces, _s, bbox  # shared OCP helpers

LIMITS = ("Picks carry a persistent name made from the operation history of the build (see topo_names.py) and are found again by that name after a rebuild; a pick whose name the history shows as deleted is reported. "
          "Picks without a name (older files) or whose name the build has never seen are matched by type, position, direction and size instead: if an upstream change moves a picked edge or face by more than 30 % of the part size, or two similar edges are equally close, the feature reports an error instead of guessing.")  # honest limits
TIGHT_MM = 0.01  # a pick that did not move
LOOSE_FRACTION = 0.30  # a pick may move this far (fraction of the part diagonal) when its type and direction still match
AMBIGUITY = 1.5  # the best candidate must be this much closer than the runner-up


Vec = tuple[float, float, float]  # 3D point or direction


@dataclass(frozen=True)  # hashable record
class Pick:  # one clicked face or edge (or a bare point on the surface)
    key: str  # which body ("part", a component name)
    kind: str  # "face" or "edge"
    index: int  # stable index in that body's topology
    point: Vec | None = None  # where the click landed, body coordinates

    @property
    def ident(self) -> tuple[str, str, int]:  # identity without the click point
        return (self.key, self.kind, self.index)  # tuple


@dataclass  # plain record
class FaceInfo:  # facts about one B-rep face
    index: int  # stable index
    type: str  # plane, cylinder, cone, sphere, torus, other
    area: float  # mm^2
    centre: Vec  # centre of mass
    normal: Vec | None  # outward normal for a planar face
    axis: Vec | None = None  # axis direction of a cylinder or cone
    radius: float | None = None  # cylinder or sphere radius


@dataclass  # plain record
class EdgeInfo:  # facts about one B-rep edge
    index: int  # stable index
    type: str  # line, circle, other
    length: float  # mm
    centre: Vec  # centre of mass
    direction: Vec | None  # unit direction of a straight edge
    radius: float | None = None  # circle radius


def _xyz(p) -> Vec:  # gp_Pnt / gp_Dir / gp_Vec -> tuple
    return (p.X(), p.Y(), p.Z())  # tuple


def _dot(a: Vec, b: Vec) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # sum


def _dist(a: Vec, b: Vec) -> float:  # distance between points
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)  # euclid


class Topology:  # numbered faces and edges of one shape
    def __init__(self, shape, names=None) -> None:  # explore it once; names: the NameMap of the build that made this shape (optional)
        self.shape = shape  # the solid
        self.names = names  # persistent names or None
        self.face_shapes = _faces(shape)  # distinct faces in explorer order
        self.edge_shapes = _edges(shape)  # distinct edges in explorer order
        x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
        self.diagonal = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) or 1.0  # part size
        self.faces = [self._face_info(i, f) for i, f in enumerate(self.face_shapes)]  # facts
        self.edges = [self._edge_info(i, e) for i, e in enumerate(self.edge_shapes)]  # facts

    @staticmethod
    def _face_info(i: int, face) -> FaceInfo:  # type, area, centre, normal
        from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
        from OCP.BRepGProp import BRepGProp  # properties
        from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus  # types
        from OCP.GProp import GProp_GProps  # container
        from OCP.TopAbs import TopAbs_REVERSED  # orientation
        props = GProp_GProps()  # container
        _s(BRepGProp, "SurfaceProperties")(face, props)  # area and centre
        surf = BRepAdaptor_Surface(face)  # surface
        t = surf.GetType()  # kind
        normal = axis = radius = None  # optional facts
        name = "other"  # default
        if t == GeomAbs_Plane:  # flat
            name = "plane"  # type
            d = _xyz(surf.Plane().Axis().Direction())  # plane normal
            sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0  # flip for reversed faces so it points out of the solid
            normal = (sign * d[0], sign * d[1], sign * d[2])  # outward
        elif t == GeomAbs_Cylinder:  # round wall
            name, axis, radius = "cylinder", _xyz(surf.Cylinder().Axis().Direction()), surf.Cylinder().Radius()  # facts
        elif t == GeomAbs_Cone:  # cone
            name, axis = "cone", _xyz(surf.Cone().Axis().Direction())  # facts
        elif t == GeomAbs_Sphere:  # ball
            name, radius = "sphere", surf.Sphere().Radius()  # facts
        elif t == GeomAbs_Torus:  # ring
            name = "torus"  # type
        return FaceInfo(i, name, props.Mass(), _xyz(props.CentreOfMass()), normal, axis, radius)  # record

    @staticmethod
    def _edge_info(i: int, edge) -> EdgeInfo:  # type, length, centre, direction
        from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
        from OCP.BRepGProp import BRepGProp  # properties
        from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line  # types
        from OCP.GProp import GProp_GProps  # container
        props = GProp_GProps()  # container
        _s(BRepGProp, "LinearProperties")(edge, props)  # length and centre
        curve = BRepAdaptor_Curve(edge)  # curve
        t = curve.GetType()  # kind
        name, direction, radius = "other", None, None  # defaults
        if t == GeomAbs_Line:  # straight
            name, direction = "line", _xyz(curve.Line().Direction())  # facts
        elif t == GeomAbs_Circle:  # circle or arc
            name, radius = "circle", curve.Circle().Radius()  # facts
        return EdgeInfo(i, name, props.Mass(), _xyz(props.CentreOfMass()), direction, radius)  # record

    # ---- readout -------------------------------------------------------------------------
    def describe(self, kind: str, index: int) -> str:  # one line for the status bar
        if kind == "face":  # face
            f = self.faces[index]  # facts
            extra = f", normal ({f.normal[0]:.2f}, {f.normal[1]:.2f}, {f.normal[2]:.2f})" if f.normal else (f", radius {f.radius:.3f} mm" if f.radius else "")  # detail
            return f"Face {index + 1}: {f.type}, area {f.area:.3f} mm²{extra}"  # text
        e = self.edges[index]  # edge facts
        extra = f", radius {e.radius:.3f} mm" if e.radius else ""  # detail
        return f"Edge {index + 1}: {e.type}, length {e.length:.3f} mm{extra}"  # text

    # ---- descriptors ---------------------------------------------------------------------
    def name_of(self, kind: str, index: int) -> str | None:  # persistent name of one face or edge
        if self.names is None:  # no history
            return None  # unknown
        return self.names.name_of((self.face_shapes if kind == "face" else self.edge_shapes)[index])  # name

    def descriptor(self, kind: str, index: int) -> dict:  # what a feature stores for a pick
        d = self._descriptor(kind, index)  # position facts
        nm = self.name_of(kind, index)  # persistent name
        if nm:  # known
            d["name"] = nm  # store it
        return d  # record

    def _descriptor(self, kind: str, index: int) -> dict:  # position, direction and size facts
        if kind == "face":  # face
            f = self.faces[index]  # facts
            return {"kind": "face", "type": f.type, "c": [round(v, 6) for v in f.centre], "n": [round(v, 6) for v in (f.normal or f.axis or (0, 0, 0))], "size": round(f.area, 6), "index": index}  # record
        e = self.edges[index]  # edge facts
        return {"kind": "edge", "type": e.type, "c": [round(v, 6) for v in e.centre], "n": [round(v, 6) for v in (e.direction or (0, 0, 0))], "size": round(e.length, 6), "index": index}  # record

    def resolve_many(self, desc: dict) -> list[int]:  # every face or edge the pick means in THIS shape: by persistent name first (a split pick gives all pieces), then by position facts
        kind = desc.get("kind", "edge")  # face or edge
        name = desc.get("name")  # persistent name
        if name and self.names is not None and kind in ("face", "edge"):  # history available
            shapes = self.face_shapes if kind == "face" else self.edge_shapes  # candidates
            hits = [i for i, s in enumerate(shapes) if any(n == name or n.startswith(name + "#") for n in self.names.names_of(s))]  # same name or a piece of it
            if hits:  # found
                return hits  # done
            if name in self.names.deleted:  # the history says it is gone
                raise FeatureError(f"A picked {kind} ('{name}') was deleted by feature '{self.names.deleted[name]}'. Pick it again, or change that feature so the {kind} stays.")  # clear error
        return [self.resolve(desc)]  # no usable name: position matching

    def resolve(self, desc: dict) -> int:  # index of the face or edge a descriptor means in THIS shape; FeatureError when it cannot be found safely
        kind = desc.get("kind", "edge")  # face or edge
        infos = self.faces if kind == "face" else self.edges  # candidates
        if kind not in ("face", "edge"):  # corrupt file
            raise FeatureError(f"Unknown pick kind '{kind}'")  # clear error
        c0, size0, n0, typ = tuple(desc["c"]), float(desc.get("size", 0.0)), tuple(desc.get("n", (0, 0, 0))), desc.get("type", "")  # stored facts
        size_of = (lambda i: i.area) if kind == "face" else (lambda i: i.length)  # size accessor
        dir_of = (lambda i: i.normal or i.axis) if kind == "face" else (lambda i: i.direction)  # direction accessor
        hint = desc.get("index")  # where it was last time
        if isinstance(hint, int) and 0 <= hint < len(infos):  # same numbering still valid?
            i = infos[hint]  # candidate
            if i.type == typ and _dist(i.centre, c0) <= TIGHT_MM and abs(size_of(i) - size0) <= 1e-3 * max(size0, 1.0):  # unchanged
                return hint  # done
        exact = [i.index for i in infos if i.type == typ and _dist(i.centre, c0) <= TIGHT_MM and abs(size_of(i) - size0) <= 1e-3 * max(size0, 1.0)]  # numbering changed but the pick did not move
        if len(exact) == 1:  # unique
            return exact[0]  # found
        scored = []  # (distance, index) of picks that moved but still look the same
        for i in infos:  # each
            if i.type != typ:  # other kind of surface or curve
                continue  # skip
            d = dir_of(i)  # its direction
            if any(n0) and d is not None and abs(_dot(d, n0)) < 0.999:  # turned
                continue  # not it
            if any(n0) and d is not None and kind == "face" and i.normal is not None and _dot(d, n0) < 0.999:  # a plane facing the other way
                continue  # not it
            scored.append((_dist(i.centre, c0), i.index))  # candidate
        scored.sort()  # nearest first
        if not scored or scored[0][0] > LOOSE_FRACTION * self.diagonal:  # nothing close enough
            raise FeatureError(f"A picked {kind} no longer exists (it was probably removed or moved by an earlier change). Pick it again.")  # clear error
        if len(scored) > 1 and scored[1][0] < AMBIGUITY * max(scored[0][0], TIGHT_MM):  # two similar candidates
            raise FeatureError(f"A picked {kind} is ambiguous after an earlier change: two similar {kind}s are about equally close. Pick it again.")  # clear error
        return scored[0][1]  # the moved pick

    def resolve_all(self, descs: list[dict], kind: str) -> list[int]:  # many descriptors, no duplicates, in order
        out: list[int] = []  # result
        for d in descs:  # each
            if d.get("kind", kind) != kind:  # an edge pick used where faces are wanted
                raise FeatureError(f"A picked {d.get('kind')} was given where a {kind} is needed")  # clear error
            for i in self.resolve_many(d):  # indices
                if i not in out:  # once
                    out.append(i)  # keep
        return out  # indices


# ---- tessellation for the viewport --------------------------------------------------
@dataclass  # plain record
class PickMesh:  # triangles with their face, and polylines with their edge
    topology: Topology  # the numbered shape
    triangles: list = field(default_factory=list)  # (p, p, p) tuples
    tri_face: list[int] = field(default_factory=list)  # face index of each triangle
    edge_lines: list[tuple[int, list[Vec]]] = field(default_factory=list)  # (edge index, points)

    def describe(self, kind: str, index: int) -> str:  # status bar text
        return self.topology.describe(kind, index)  # delegate


def tessellate(shape, deflection: float = 0.2, topology: Topology | None = None) -> PickMesh:  # mesh every face separately and sample every edge
    from OCP.BRep import BRep_Tool  # triangulation
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.BRepMesh import BRepMesh_IncrementalMesh  # mesher
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection  # curve sampling
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    from OCP.TopLoc import TopLoc_Location  # placement
    topo = topology or Topology(shape)  # numbering
    BRepMesh_IncrementalMesh(shape, deflection)  # mesh it
    mesh = PickMesh(topo)  # result
    tri_of = _s(BRep_Tool, "Triangulation")  # accessor
    for fi, face in enumerate(topo.face_shapes):  # each face
        loc = TopLoc_Location()  # face placement
        tri = tri_of(face, loc)  # its triangulation
        if tri is None:  # not meshed
            continue  # skip
        trsf = loc.Transformation()  # placement as a transform
        nodes = [_xyz(tri.Node(k).Transformed(trsf)) for k in range(1, tri.NbNodes() + 1)]  # points
        flip = face.Orientation() == TopAbs_REVERSED  # keep the outward winding
        for k in range(1, tri.NbTriangles() + 1):  # each triangle
            a, b, c = (tri.Triangle(k).Value(j) - 1 for j in (1, 2, 3))  # node numbers
            if flip:  # reversed face
                b, c = c, b  # swap
            mesh.triangles.append((nodes[a], nodes[b], nodes[c]))  # keep
            mesh.tri_face.append(fi)  # which face
    for ei, edge in enumerate(topo.edge_shapes):  # each edge
        try:  # curves can fail on degenerate edges
            sampler = GCPnts_QuasiUniformDeflection(BRepAdaptor_Curve(edge), deflection / 4)  # polyline within tolerance
            pts = [_xyz(sampler.Value(k)) for k in range(1, sampler.NbPoints() + 1)] if sampler.IsDone() else []  # points
        except Exception:  # degenerate
            pts = []  # none
        if len(pts) >= 2:  # drawable
            mesh.edge_lines.append((ei, pts))  # keep
    return mesh  # triangles and lines


# ---- measuring ------------------------------------------------------------------------
def _vertex(p: Vec):  # a point as a shape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # builder
    from OCP.gp import gp_Pnt  # point
    return BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()  # vertex


def sub_shape(topo: Topology, kind: str, index: int):  # the face or edge shape of a pick
    return (topo.face_shapes if kind == "face" else topo.edge_shapes)[index]  # shape


@dataclass  # plain record
class Measurement:  # result of measuring two picks
    kind: str  # "distance" or "angle"
    value: float  # mm or degrees
    point_a: Vec | None = None  # closest point on the first
    point_b: Vec | None = None  # closest point on the second
    note: str = ""  # explanation with limits

    def text(self) -> str:  # one line
        unit = "mm" if self.kind == "distance" else "°"  # unit
        return f"{self.kind.capitalize()}: {self.value:.3f} {unit}. {self.note}".strip()  # message


def distance(a, b) -> Measurement:  # smallest distance between two shapes (faces, edges, vertices)
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # kernel measure
    ds = BRepExtrema_DistShapeShape(a, b)  # measure
    if not ds.IsDone() or ds.NbSolution() < 1:  # failed
        raise FeatureError("The kernel could not measure between these two picks")  # clear error
    return Measurement("distance", ds.Value(), _xyz(ds.PointOnShape1(1)), _xyz(ds.PointOnShape2(1)), "Smallest distance between the two picked shapes (0 means they touch).")  # result


def distance_points(p: Vec, q: Vec) -> Measurement:  # straight distance between two clicked points
    return Measurement("distance", _dist(p, q), p, q, "Straight line between the two clicked points (the click lands on the displayed mesh, within the display tolerance of the true surface).")  # result


def angle_faces(topo_a: Topology, ia: int, topo_b: Topology, ib: int) -> Measurement:  # angle between two planar faces
    fa, fb = topo_a.faces[ia], topo_b.faces[ib]  # facts
    if fa.normal is None or fb.normal is None:  # curved
        raise FeatureError("Angle needs two flat faces")  # clear error
    c = max(-1.0, min(1.0, _dot(fa.normal, fb.normal)))  # cosine of the angle between outward normals
    between = math.degrees(math.acos(c))  # 0 to 180
    return Measurement("angle", between, None, None, f"Angle between the outward normals. Interior angle between the two faces of a solid corner: {180.0 - between:.3f}°. Between the planes (acute): {min(between, 180.0 - between):.3f}°.")  # result


def angle_edges(topo_a: Topology, ia: int, topo_b: Topology, ib: int) -> Measurement:  # angle between two straight edges
    ea, eb = topo_a.edges[ia], topo_b.edges[ib]  # facts
    if ea.direction is None or eb.direction is None:  # curved
        raise FeatureError("Angle needs two straight edges")  # clear error
    c = abs(max(-1.0, min(1.0, _dot(ea.direction, eb.direction))))  # directions have no sign
    return Measurement("angle", math.degrees(math.acos(c)), None, None, "Acute angle between the two straight edges (0 to 90°).")  # result
