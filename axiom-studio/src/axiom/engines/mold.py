"""Mold tools on OpenCASCADE solids: draft analysis against a pull direction (per-face angle numbers and a colour map), parting line detection, shut-off surfaces for through holes, a planar parting surface, tooling split into core and cavity blocks, and shrinkage scaling. The pull direction is the direction the cavity half moves away from the part; faces whose normal points along it belong to the cavity half."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records

from .features import FeatureError, _cast, _cut, _edges, _faces, _s, _unique, volume  # shared OCP helpers


def bbox(shape) -> tuple[float, float, float, float, float, float]:  # tight box (no tolerance gap, which would show up in block volumes)
    from OCP.Bnd import Bnd_Box  # box
    from OCP.BRepBndLib import BRepBndLib  # builder
    box = Bnd_Box()  # container
    _s(BRepBndLib, "AddOptimal")(shape, box, False, False)  # exact for planes and quadrics
    lo, hi = box.CornerMin(), box.CornerMax()  # corners
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())  # six numbers


LIMITS = ("Draft angles are sampled on a 5 x 5 grid per curved face and exact for flat faces. A face that looks the right way is also ray-tested along the pull (4 x 4 sample points): a face that another part of the solid shadows is an undercut, not a cavity or core face. "
          "A face is 'mixed' when its draft changes sign inside the face (a sphere or a cylinder lying across the pull): its zero-draft curve is traced and, when it lies in one plane square to the pull, the face can be split there. "
          "The parting line is found from face normals only, so a hidden edge is judged by its faces. Undercut volumes are the space that has part material both above and below along the pull (faces that change draft sign are not swept, so a pocket formed only by such faces can be missed); "
          "the slide or lifter direction is the first of 8 straight plan directions (then 8 angled ones) in which sample rays from inside the pocket meet no part material, which is a screening rule and not a slide design. "
          "The parting surface and tooling split are planar, or stepped / sketched in regions with a vertical step between them. Core and cavity are plain blocks: no cooling, ejector, gate, vent or slide design. Shrinkage values are typical mid-range figures "
          "that depend on the grade, wall thickness and process; confirm them with your resin supplier and toolmaker.")  # honest limits
SHRINKAGE = {"ABS": 0.005, "PC": 0.006, "PS": 0.005, "PMMA": 0.004, "PP": 0.015, "PA66": 0.015, "POM": 0.020, "PE-HD": 0.025}  # typical linear shrinkage (fraction), mid-range values
COLOURS = {"cavity": "#3B82F6", "core": "#22A055", "insufficient": "#E8C020", "undercut": "#D63030", "mixed": "#E67E22"}  # status -> colour
Vec = tuple[float, float, float]  # 3D point or direction


def _unit(d: Vec) -> Vec:  # unit vector
    n = math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)  # length
    if n < 1e-12:  # zero
        raise FeatureError("The pull direction must not be zero.")  # message
    return (d[0] / n, d[1] / n, d[2] / n)  # tuple


def _dot(a: Vec, b: Vec) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # sum


# ---- local frame (pull = +Z) --------------------------------------------------------
def _frame(pull: Vec):  # gp_Ax3 whose Z is the pull direction
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt  # geometry
    d = _unit(pull)  # unit
    ref = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)  # any helper axis
    x = (ref[1] * d[2] - ref[2] * d[1], ref[2] * d[0] - ref[0] * d[2], ref[0] * d[1] - ref[1] * d[0])  # perpendicular to the pull
    return gp_Ax3(gp_Pnt(0, 0, 0), gp_Dir(*d), gp_Dir(*x))  # frame


def to_local(shape, pull: Vec):  # copy of the shape with the pull direction turned onto +Z
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetTransformation(_frame(pull))  # world -> local
    return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy


def from_local(shape, pull: Vec):  # back to world coordinates
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetTransformation(_frame(pull))  # world -> local
    return BRepBuilderAPI_Transform(shape, t.Inverted(), True).Shape()  # local -> world


# ---- face normals -------------------------------------------------------------------
def face_normals(face, n: int = 5) -> list[Vec]:  # outward unit normals at an n x n grid of the face's parameter box (one normal for a flat face)
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepLProp import BRepLProp_SLProps  # local properties
    from OCP.BRepTools import BRepTools  # parameter box
    from OCP.GeomAbs import GeomAbs_Plane  # type
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    surf = BRepAdaptor_Surface(face)  # surface
    sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0  # outward of the solid
    if surf.GetType() == GeomAbs_Plane:  # flat: one normal
        d = surf.Plane().Axis().Direction()  # plane normal
        return [(sign * d.X(), sign * d.Y(), sign * d.Z())]  # list
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)  # box
    out = []  # normals
    for i in range(n):  # each column
        for j in range(n):  # each row
            u = u0 + (u1 - u0) * (i + 0.5) / n  # parameter
            v = v0 + (v1 - v0) * (j + 0.5) / n  # parameter
            sl = BRepLProp_SLProps(surf, u, v, 1, 1e-7)  # properties
            if sl.IsNormalDefined():  # defined here
                nn = sl.Normal()  # normal
                out.append((sign * nn.X(), sign * nn.Y(), sign * nn.Z()))  # keep
    if not out:  # degenerate
        raise FeatureError("A face has no defined normal.")  # message
    return out  # list


def _face_area_centre(face) -> tuple[float, Vec]:  # area and centre of mass
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # container
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(face, props)  # compute
    c = props.CentreOfMass()  # centre
    return props.Mass(), (c.X(), c.Y(), c.Z())  # numbers


def draft_angle_deg(normal: Vec, pull: Vec) -> float:  # signed draft angle: +90 = face looks along the pull, 0 = wall parallel to the pull, -90 = looks against it
    return math.degrees(math.asin(max(-1.0, min(1.0, _dot(normal, _unit(pull))))))  # degrees


# ---- draft analysis -----------------------------------------------------------------
@dataclass  # plain record
class FaceDraft:  # draft of one face
    index: int  # face index in the explorer order of picking.Topology
    area: float  # mm^2
    centre: Vec  # mm
    phi_min: float  # degrees, smallest sampled draft angle
    phi_max: float  # degrees, largest
    status: str  # cavity, core, insufficient, undercut or mixed
    colour: str  # hex colour of the status
    shadow: float = 0.0  # share of the face's sample points that another part of the solid shadows along the pull (0 = free, 1 = fully hidden)


def classify(phi_min: float, phi_max: float, min_draft: float, side: str | None = None) -> str:  # status of one face; side = "cavity" or "core" when a neutral plane says where the face lies
    if phi_min >= min_draft and side in (None, "cavity"):  # looks along the pull with enough draft
        return "cavity"  # fine for the cavity half
    if phi_max <= -min_draft and side in (None, "core"):  # looks against the pull
        return "core"  # fine for the core half
    if phi_min >= min_draft or phi_max <= -min_draft:  # draft is fine but the face is on the wrong side of the neutral plane
        return "undercut"  # would lock the part in the mold
    if abs(phi_min) < min_draft and abs(phi_max) < min_draft:  # nearly parallel to the pull
        return "insufficient"  # needs more draft
    if side == "cavity" and phi_min >= -min_draft:  # leans only a little the wrong way
        return "insufficient"  # needs more draft
    if side == "core" and phi_max <= min_draft:  # leans only a little the wrong way
        return "insufficient"  # needs more draft
    return "mixed" if side is None else "undercut"  # changes sign inside the face / reaches the wrong way


def draft_analysis(shape, pull: Vec, min_draft: float = 1.0, neutral: float | None = None, visibility: bool = True) -> list[FaceDraft]:  # draft of every face; neutral = position of the parting plane along the pull (mm, measured from the world origin) to find undercuts
    if min_draft < 0:  # nonsense
        raise FeatureError("The minimum draft angle must not be negative.")  # message
    d = _unit(pull)  # unit
    out = []  # records
    rays = None  # ray caster, made when the first face needs it
    for i, face in enumerate(_faces(shape)):  # each face
        phis = [draft_angle_deg(n, d) for n in face_normals(face)]  # sampled drafts
        area, centre = _face_area_centre(face)  # facts
        side = None  # which half the face lies in
        if neutral is not None:  # neutral plane given
            side = "cavity" if _dot(centre, d) > neutral else "core"  # above or below
            if min(phis) < -min_draft and max(phis) > min_draft:  # straddles
                side = None  # decided by its own sign
        status = classify(min(phis), max(phis), min_draft, side)  # status
        shadow = 0.0  # share hidden
        if visibility and status in ("cavity", "core"):  # looks the right way: is it also reachable? (a face hidden behind another one cannot be formed by its half)
            rays = rays or _Rays(shape)  # caster, loaded once
            shadow = shadow_fraction(shape, face, d, rays)  # hidden share
            if shadow > 0:  # some of it is shadowed
                status = "undercut"  # not moulded by either half
        out.append(FaceDraft(i, area, centre, min(phis), max(phis), status, COLOURS[status], shadow))  # record
    return out  # list


def draft_colour(phi: float, min_draft: float = 1.0) -> str:  # colour of a single draft angle on a continuous scale: red below -min_draft (core side leaning wrong), yellow near zero, blue to green with growing draft
    a = abs(phi)  # size
    if a < min_draft:  # not enough
        return COLOURS["insufficient"]  # yellow
    return COLOURS["cavity"] if phi > 0 else COLOURS["core"]  # sides


def draft_summary(rows: list[FaceDraft]) -> dict:  # counts and areas per status
    out: dict = {}  # status -> [count, area]
    for r in rows:  # each
        c = out.setdefault(r.status, [0, 0.0])  # entry
        c[0] += 1  # count
        c[1] += r.area  # area
    return {k: {"faces": v[0], "area": v[1]} for k, v in out.items()}  # plain dict


# ---- visibility along the pull (real undercuts) -------------------------------------------
def face_samples(face, n: int = 4) -> list[tuple[Vec, Vec]]:  # (point, outward unit normal) on an n x n grid of the face's parameter box, only points that lie inside the face
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepClass import BRepClass_FaceClassifier  # inside test
    from OCP.BRepLProp import BRepLProp_SLProps  # local properties
    from OCP.BRepTools import BRepTools  # parameter box
    from OCP.gp import gp_Pnt2d  # parameter point
    from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED  # states
    surf = BRepAdaptor_Surface(face)  # surface
    sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0  # outward of the solid
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)  # box
    out = []  # samples
    for i in range(n):  # each column
        for j in range(n):  # each row
            u, v = u0 + (u1 - u0) * (i + 0.5) / n, v0 + (v1 - v0) * (j + 0.5) / n  # parameter
            if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:  # outside the trimmed face
                continue  # skip
            sl = BRepLProp_SLProps(surf, u, v, 1, 1e-7)  # properties
            if not sl.IsNormalDefined():  # degenerate
                continue  # skip
            p, nn = sl.Value(), sl.Normal()  # point and normal
            out.append(((p.X(), p.Y(), p.Z()), (sign * nn.X(), sign * nn.Y(), sign * nn.Z())))  # keep
    return out  # list


class _Rays:  # ray casting against one shape (loaded once)
    def __init__(self, shape) -> None:
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector  # intersector
        self.x = IntCurvesFace_ShapeIntersector()  # object
        self.x.Load(shape, 1e-6)  # prepare

    def blocked(self, p: Vec, d: Vec) -> bool:  # does the ray p + t d (t > 0.001 mm) hit the solid?
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt  # geometry
        self.x.Perform(gp_Lin(gp_Pnt(*p), gp_Dir(*d)), 1e-3, 1e9)  # cast
        return self.x.NbPnt() > 0  # any hit


def shadow_fraction(shape, face, pull: Vec, rays: "_Rays | None" = None, n: int = 4, wall_deg: float = 0.5) -> float:  # share of the face's sample points that cannot be reached by the mold half that has to form them: points looking along the pull need a clear way up, points looking against it a clear way down
    d = _unit(pull)  # unit
    rays = rays or _Rays(shape)  # caster
    pts = [(p, nn) for p, nn in face_samples(face, n) if abs(draft_angle_deg(nn, d)) > wall_deg]  # walls are judged by their draft, not by shadows
    if not pts:  # nothing to test
        return 0.0  # clear
    bad = 0  # shadowed
    for p, nn in pts:  # each sample
        way = d if _dot(nn, d) > 0 else (-d[0], -d[1], -d[2])  # the half that forms this point moves this way
        if rays.blocked(p, way):  # another part of the solid is in the way
            bad += 1  # shadowed
    return bad / len(pts)  # fraction


# ---- faces that change draft sign: where to split them ----------------------------------
@dataclass  # plain record
class SplitLine:  # the zero-draft curve of one mixed face
    face: int  # face index
    points: list = field(default_factory=list)  # 3D points on the curve (segments from a marching-squares trace, unordered)
    length: float = 0.0  # mm, traced length
    height_min: float = 0.0  # position along the pull
    height_max: float = 0.0  # position along the pull

    @property
    def planar(self) -> bool:  # the whole curve lies in one plane square to the pull, so one planar cut splits the face
        return bool(self.points) and self.height_max - self.height_min < 0.02  # mm

    @property
    def height(self) -> float:  # height of that plane
        return 0.5 * (self.height_min + self.height_max)  # mm


def mixed_split_lines(shape, pull: Vec, n: int = 40, wall_deg: float = 0.5) -> list[SplitLine]:  # for every face whose draft changes sign inside, the curve where the draft is zero (face normal square to the pull)
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepLProp import BRepLProp_SLProps  # local properties
    from OCP.BRepTools import BRepTools  # parameter box
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    d = _unit(pull)  # unit
    out = []  # result
    for fi, face in enumerate(_faces(shape)):  # each face
        if _face_class([draft_angle_deg(nn, d) for nn in face_normals(face)], wall_deg) != "x":  # not mixed
            continue  # skip
        surf = BRepAdaptor_Surface(face)  # surface
        sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0  # outward
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)  # box
        grid = {}  # (i, j) -> (value, point)
        for i in range(n + 1):  # nodes
            for j in range(n + 1):
                u, v = u0 + (u1 - u0) * i / n, v0 + (v1 - v0) * j / n  # parameter
                sl = BRepLProp_SLProps(surf, u, v, 1, 1e-7)  # properties
                if not sl.IsNormalDefined():  # pole
                    sl = BRepLProp_SLProps(surf, u, v + 1e-6 * (v1 - v0), 1, 1e-7)  # nudge
                    if not sl.IsNormalDefined():  # still
                        continue  # skip
                nn, p = sl.Normal(), sl.Value()  # normal and point
                val = sign * (nn.X() * d[0] + nn.Y() * d[1] + nn.Z() * d[2])  # n . d
                grid[(i, j)] = (val if abs(val) > 1e-9 else 1e-9, (p.X(), p.Y(), p.Z()))  # a node exactly on the curve counts as positive, so the crossing is still found
        sl_ = SplitLine(fi)  # record
        for i in range(n):  # each cell
            for j in range(n):
                pts = []  # crossing points of this cell
                for (a, b) in (((i, j), (i + 1, j)), ((i + 1, j), (i + 1, j + 1)), ((i, j + 1), (i + 1, j + 1)), ((i, j), (i, j + 1))):  # four sides
                    if a in grid and b in grid and grid[a][0] * grid[b][0] < 0:  # sign change
                        t = grid[a][0] / (grid[a][0] - grid[b][0])  # linear crossing
                        pa, pb = grid[a][1], grid[b][1]  # ends
                        pts.append(tuple(pa[k] + t * (pb[k] - pa[k]) for k in range(3)))  # point
                if len(pts) == 2:  # a segment through the cell
                    sl_.length += math.dist(pts[0], pts[1])  # length
                    sl_.points += pts  # keep
        if sl_.points:  # found
            hs = [_dot(p, d) for p in sl_.points]  # heights
            sl_.height_min, sl_.height_max = min(hs), max(hs)  # extent
            out.append(sl_)  # keep
    return out  # list


def split_mixed_faces(shape, pull: Vec, n: int = 40):  # split every mixed face along its zero-draft curve when that curve lies in one plane square to the pull; returns (new shape, split lines, faces that could not be split). The volume does not change; the faces simply become two, one on each side
    from OCP.BOPAlgo import BOPAlgo_Splitter  # splitter
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # plane face
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # geometry
    d = _unit(pull)  # unit
    lines = mixed_split_lines(shape, d, n)  # curves
    planar = [s for s in lines if s.planar]  # one plane each
    if not planar:  # nothing to do
        return shape, lines, [s.face for s in lines]  # unchanged
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # size
    big = 4.0 * math.dist((x0, y0, z0), (x1, y1, z1)) + 100.0  # tool size
    heights = sorted({round(s.height, 4) for s in planar})  # distinct planes
    sp = BOPAlgo_Splitter()  # splitter
    sp.AddArgument(shape)  # the solid
    for h in heights:  # one plane per height
        centre = (d[0] * h, d[1] * h, d[2] * h)  # point of the plane
        sp.AddTool(BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*centre), gp_Dir(*d)), -big, big, -big, big).Face())  # big flat sheet
    sp.Perform()  # run
    if sp.HasErrors():  # failed
        return shape, lines, [s.face for s in lines]  # unchanged
    pieces = [sh for sh in _solids(sp.Shape())]  # parts (a splitter cuts the solid in two as well: fuse back to keep one body)
    from .features import _fuse  # union
    whole = pieces[0]  # fuse them back without merging faces on the same surface
    for extra in pieces[1:]:  # each other piece
        whole = _fuse(whole, extra)  # union
    # the plane cut the solid into pieces; fusing them with the 'glue' keeps one solid whose faces stay split at the planes
    return whole, lines, [s.face for s in lines if not s.planar]  # result


def _solids(shape) -> list:  # distinct solids
    from OCP.TopAbs import TopAbs_SOLID  # kind
    return _unique(shape, TopAbs_SOLID, "Solid")  # list


# ---- parting line -------------------------------------------------------------------
def _edge_faces(shape) -> tuple[list, list, dict[int, list[int]]]:  # (faces, edges, edge index -> indices of the faces that use it)
    faces, edges = _faces(shape), _edges(shape)  # distinct
    adj: dict[int, list[int]] = {i: [] for i in range(len(edges))}  # result
    for fi, f in enumerate(faces):  # each face
        for fe in _edges(f):  # its edges
            for ei, e in enumerate(edges):  # find the same edge
                if fe.IsSame(e):  # match
                    adj[ei].append(fi)  # record
                    break  # next
    return faces, edges, adj  # tuple


def _face_class(phis: list[float], wall_deg: float) -> str:  # "+" looks along the pull, "-" against it, "0" wall, "x" changes sign
    if min(phis) > wall_deg:  # all along
        return "+"  # cavity-facing
    if max(phis) < -wall_deg:  # all against
        return "-"  # core-facing
    if max(abs(p) for p in phis) <= wall_deg:  # all nearly parallel
        return "0"  # wall
    return "x"  # mixed


@dataclass  # plain record
class PartingLine:  # result of the search
    edges: list = field(default_factory=list)  # OpenCASCADE edges
    edge_indices: list[int] = field(default_factory=list)  # their indices in picking.Topology numbering
    length: float = 0.0  # mm, total
    height_min: float = 0.0  # position along the pull of the lowest point
    height_max: float = 0.0  # position of the highest point
    mixed_faces: list[int] = field(default_factory=list)  # faces that change draft sign inside (the line crosses them)

    @property
    def planar(self) -> bool:  # all points at one height
        return bool(self.edges) and self.height_max - self.height_min < 0.01  # mm

    @property
    def height(self) -> float:  # position of the parting plane (mid height)
        return 0.5 * (self.height_min + self.height_max)  # mm


def parting_line(shape, pull: Vec, walls_to: str = "core", wall_deg: float = 0.5) -> PartingLine:  # edges where the part turns from the cavity side to the core side; walls_to says which half keeps the walls that are parallel to the pull
    if walls_to not in ("core", "cavity"):  # unknown
        raise FeatureError("walls_to must be 'core' or 'cavity'.")  # message
    d = _unit(pull)  # unit
    faces, edges, adj = _edge_faces(shape)  # topology
    cls = [_face_class([draft_angle_deg(n, d) for n in face_normals(f)], wall_deg) for f in faces]  # class per face
    want = {frozenset("+-"), frozenset("+0") if walls_to == "core" else frozenset("-0")}  # accepted pairs
    res = PartingLine()  # result
    res.mixed_faces = [i for i, c in enumerate(cls) if c == "x"]  # report them
    from OCP.BRepGProp import BRepGProp  # length
    from OCP.GProp import GProp_GProps  # container
    heights = []  # positions along the pull
    for ei, e in enumerate(edges):  # each edge
        fs = adj[ei]  # its faces
        if len(fs) == 2 and frozenset((cls[fs[0]], cls[fs[1]])) in want:  # a turning edge
            res.edges.append(e)  # keep
            res.edge_indices.append(ei)  # index
            props = GProp_GProps()  # container
            _s(BRepGProp, "LinearProperties")(e, props)  # length
            res.length += props.Mass()  # add
            for v in _vertex_points(e):  # end points
                heights.append(_dot(v, d))  # position
    if heights:  # at least one edge
        res.height_min, res.height_max = min(heights), max(heights)  # extent
    return res  # result


def _vertex_points(edge) -> list[Vec]:  # end points of an edge
    from OCP.BRep import BRep_Tool  # point access
    from OCP.TopAbs import TopAbs_VERTEX  # kind
    out = []  # points
    for v in _unique(edge, TopAbs_VERTEX, "Vertex"):  # each
        p = _s(BRep_Tool, "Pnt")(v)  # point
        out.append((p.X(), p.Y(), p.Z()))  # tuple
    return out  # list


# ---- shut-off surfaces --------------------------------------------------------------
@dataclass  # plain record
class ShutOff:  # one flat patch closing the mouth of a through hole
    hole: int  # hole number
    side: str  # "cavity" (upper mouth) or "core" (lower mouth)
    height: float  # position of the patch along the pull
    area: float  # mm^2
    face: object  # OpenCASCADE face
    wire_edges: int = 0  # edges of the mouth


def _order_chain(edges: list) -> list:  # edges sorted into a chain by their end points
    pts = [[_round(p) for p in _vertex_points(e)] for e in edges]  # end keys per edge
    left = list(range(len(edges)))  # not placed
    chain = [left.pop(0)]  # start
    end = pts[chain[0]]  # open ends of the chain: just use connectivity
    while left:  # place the rest
        last = set(pts[chain[-1]])  # end points of the last edge
        for k in left:  # find a neighbour
            if last & set(pts[k]):  # shares a vertex
                chain.append(k)  # place
                left.remove(k)  # placed
                break  # next round
        else:
            break  # not connected
    return [edges[k] for k in chain] if not left else []  # [] when the loop is broken


def _round(p: Vec) -> tuple[float, float, float]:  # position key (0.001 mm)
    return (round(p[0], 3) + 0.0, round(p[1], 3) + 0.0, round(p[2], 3) + 0.0)  # tuple


def _components(edges_between: dict[int, set[int]], members: list[int]) -> list[list[int]]:  # connected groups of faces
    seen: set[int] = set()  # visited
    groups = []  # result
    for s in members:  # each start
        if s in seen:  # done
            continue  # skip
        stack, group = [s], []  # walk
        while stack:  # depth first
            x = stack.pop()  # next
            if x in seen:  # visited
                continue  # skip
            seen.add(x)  # mark
            group.append(x)  # keep
            stack += [y for y in edges_between.get(x, ()) if y not in seen]  # neighbours
        groups.append(sorted(group))  # keep
    return groups  # list


def shut_off_surfaces(shape, pull: Vec, wall_deg: float = 20.0) -> list[ShutOff]:  # flat patches that close the mouths of through holes parallel to the pull; walls within wall_deg of the pull count as hole wall
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire  # builders
    from OCP.BRepGProp import BRepGProp  # area
    from OCP.BRepTools import BRepTools  # outer wire
    from OCP.GProp import GProp_GProps  # container
    d = _unit(pull)  # unit
    faces, edges, adj = _edge_faces(shape)  # topology
    cls = [_face_class([draft_angle_deg(n, d) for n in face_normals(f)], wall_deg) for f in faces]  # classes
    walls = [i for i, c in enumerate(cls) if c == "0"]  # wall-like faces
    wall_set = set(walls)  # fast test
    link: dict[int, set[int]] = {i: set() for i in walls}  # wall face -> wall faces that share an edge
    for ei, fs in adj.items():  # each edge
        if len(fs) == 2 and fs[0] in wall_set and fs[1] in wall_set:  # joins two walls
            link[fs[0]].add(fs[1])  # link
            link[fs[1]].add(fs[0])  # link
    out: list[ShutOff] = []  # result
    hole_no = 0  # counter
    for group in _components(link, walls):  # each connected set of walls
        gset = set(group)  # members
        boundary = [ei for ei, fs in adj.items() if any(f in gset for f in fs) and not all(f in gset for f in fs)]  # edges leaving the group
        loops = _loops(edges, boundary)  # closed chains of boundary edges
        mouths = []  # loops that are inner wires of a neighbouring face
        for loop in loops:  # each
            e0 = edges[loop[0]]  # a sample edge
            for fi in adj[loop[0]]:  # its faces
                if fi in gset:  # a wall of the group
                    continue  # skip
                outer = BRepTools.OuterWire_s(_cast("Face", faces[fi]))  # outer boundary of the neighbour
                if not any(e0.IsSame(oe) for oe in _edges(outer)):  # not on the outer boundary: a hole in that face
                    mouths.append(loop)  # mouth
                break  # decided
        if len(mouths) < 2:  # blind hole or a boss
            continue  # no shut-off
        hole_no += 1  # numbered
        for loop in mouths:  # each mouth
            chain = _order_chain([edges[k] for k in loop])  # edges in order
            if not chain:  # broken loop
                continue  # skip
            mw = BRepBuilderAPI_MakeWire()  # wire
            for e in chain:  # add each edge
                mw.Add(_cast("Edge", e))  # add
            if not mw.IsDone():  # could not close
                continue  # skip
            mf = BRepBuilderAPI_MakeFace(mw.Wire(), True)  # flat patch
            if not mf.IsDone():  # not flat
                continue  # skip
            face = mf.Face()  # patch
            props = GProp_GProps()  # container
            _s(BRepGProp, "SurfaceProperties")(face, props)  # area
            h = _dot((props.CentreOfMass().X(), props.CentreOfMass().Y(), props.CentreOfMass().Z()), d)  # position
            out.append(ShutOff(hole_no, "", h, props.Mass(), face, len(chain)))  # record
    for k in sorted({s.hole for s in out}):  # name the sides: upper mouth to the cavity half
        mine = sorted((s for s in out if s.hole == k), key=lambda s: s.height)  # low to high
        for s in mine:  # each
            s.side = "cavity" if s is mine[-1] else "core"  # upper / lower
    return out  # list


def _loops(edges: list, indices: list[int]) -> list[list[int]]:  # split edge indices into connected closed chains by shared vertices
    keys = {i: set(_round(p) for p in _vertex_points(edges[i])) for i in indices}  # vertex keys
    left, loops = list(indices), []  # work
    while left:  # grow components
        group = [left.pop(0)]  # seed
        grown = True  # repeat
        while grown:  # until stable
            grown = False  # reset
            for i in list(left):  # test the rest
                if any(keys[i] & keys[g] for g in group):  # shares a vertex
                    group.append(i)  # join
                    left.remove(i)  # placed
                    grown = True  # again
        loops.append(group)  # one loop
    return loops  # list


# ---- parting surface and tooling split ---------------------------------------------
def _local_box(shape_local, margin: float, margin_z: float) -> tuple[float, float, float, float, float, float]:  # block extent around the part (local frame)
    x0, y0, z0, x1, y1, z1 = bbox(shape_local)  # part box
    return (x0 - margin, y0 - margin, z0 - margin_z, x1 + margin, y1 + margin, z1 + margin_z)  # block


def _box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float):  # axis-aligned solid
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # builder
    from OCP.gp import gp_Pnt  # point
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), x1 - x0, y1 - y0, z1 - z0).Shape()  # box


def parting_surface(shape, pull: Vec, height: float, margin: float = 20.0):  # flat surface at `height` (position along the pull) that spans the block and has the part's section cut out of it; returns (face, area mm^2)
    if margin <= 0:  # nonsense
        raise FeatureError("The block margin must be greater than zero.")  # message
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # builder
    from OCP.BRepGProp import BRepGProp  # area
    from OCP.GProp import GProp_GProps  # container
    from OCP.gp import gp_Pln, gp_Pnt, gp_Dir  # geometry
    loc = to_local(shape, pull)  # pull = +Z
    x0, y0, _z0, x1, y1, _z1 = _local_box(loc, margin, margin)  # block
    sheet = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, height), gp_Dir(0, 0, 1)), x0, x1, y0, y1).Face()  # rectangle
    cut = _cut(sheet, loc)  # remove the part's section
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(cut, props)  # area
    return from_local(cut, pull), props.Mass()  # world coordinates


@dataclass  # plain record
class ToolingSplit:  # core and cavity blocks around a part
    core: object  # solid (maybe several pieces) on the side against the pull
    cavity: object  # solid on the side along the pull
    part_volume: float  # mm^3 (after shrinkage scaling when requested)
    block_volume: float  # mm^3
    core_volume: float  # mm^3
    cavity_volume: float  # mm^3
    block_size: tuple[float, float, float] = (0.0, 0.0, 0.0)  # mm along the local x, y and the pull
    warnings: list[str] = field(default_factory=list)  # advice

    @property
    def balance_error(self) -> float:  # |core + cavity + part - block| / block
        return abs(self.core_volume + self.cavity_volume + self.part_volume - self.block_volume) / self.block_volume  # relative


def tooling_split(shape, pull: Vec, height: float, margin: float = 20.0, margin_pull: float | None = None, shrinkage: float = 0.0) -> ToolingSplit:  # cavity = upper half of the block minus the part, core = lower half minus the part
    if margin <= 0:  # nonsense
        raise FeatureError("The block margin must be greater than zero.")  # message
    mz = margin if margin_pull is None else margin_pull  # margin along the pull
    if mz <= 0:  # nonsense
        raise FeatureError("The block margin along the pull must be greater than zero.")  # message
    part = scale_shrinkage(shape, shrinkage) if shrinkage else shape  # cavity is cut for the bigger, hot part
    loc = to_local(part, pull)  # pull = +Z
    x0, y0, z0, x1, y1, z1 = _local_box(loc, margin, mz)  # block
    warnings = []  # advice
    if not (z0 + 1e-6 < height < z1 - 1e-6):  # plane outside the block
        raise FeatureError(f"The parting plane at {height:g} mm is outside the block ({z0:g} to {z1:g} mm along the pull).")  # message
    _, _, pz0, _, _, pz1 = bbox(loc)  # part extent along the pull
    if not (pz0 + 1e-6 < height < pz1 - 1e-6):  # plane outside the part: one half is empty of part
        warnings.append("The parting plane is outside the part, so the whole part lies in one half of the mold.")  # advice
    cav = _cut(_box(x0, y0, height, x1, y1, z1), loc)  # upper block minus part
    cor = _cut(_box(x0, y0, z0, x1, y1, height), loc)  # lower block minus part
    block_vol = (x1 - x0) * (y1 - y0) * (z1 - z0)  # exact
    return ToolingSplit(from_local(cor, pull), from_local(cav, pull), volume(loc), block_vol, volume(cor), volume(cav), (x1 - x0, y1 - y0, z1 - z0), warnings)  # result


# ---- shrinkage ----------------------------------------------------------------------
def scale_shrinkage(shape, shrink: float | tuple[float, float, float], about: Vec = (0.0, 0.0, 0.0), mode: str = "1+s"):  # make the tool cavity bigger by the shrinkage: factor 1+s (default) or 1/(1-s); a triple gives x, y, z separately
    s = tuple(shrink) if isinstance(shrink, (tuple, list)) else (shrink,) * 3  # per axis
    if any(v < 0 or v >= 0.2 for v in s):  # not a plausible shrinkage
        raise FeatureError("Shrinkage must be between 0 and 0.2 (0 to 20 %); typical plastics shrink 0.4 to 2.5 %.")  # message
    if mode not in ("1+s", "1/(1-s)"):  # unknown
        raise FeatureError("mode must be '1+s' or '1/(1-s)'.")  # message
    k = tuple((1.0 + v) if mode == "1+s" else 1.0 / (1.0 - v) for v in s)  # scale factors
    if k[0] == k[1] == k[2]:  # uniform: exact scaling keeps the surface types
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
        from OCP.gp import gp_Pnt, gp_Trsf  # geometry
        t = gp_Trsf()  # transform
        t.SetScale(gp_Pnt(*about), k[0])  # scale about the point
        return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy
    from OCP.BRepBuilderAPI import BRepBuilderAPI_GTransform  # general transform
    from OCP.gp import gp_GTrsf, gp_Mat, gp_XYZ  # geometry
    g = gp_GTrsf()  # transform
    g.SetVectorialPart(gp_Mat(k[0], 0, 0, 0, k[1], 0, 0, 0, k[2]))  # diagonal scale
    g.SetTranslationPart(gp_XYZ(about[0] * (1 - k[0]), about[1] * (1 - k[1]), about[2] * (1 - k[2])))  # keep the centre fixed
    return BRepBuilderAPI_GTransform(shape, g, True).Shape()  # copy


# ---- undercut volumes, slides and lifters ------------------------------------------------
@dataclass  # plain record
class UndercutRegion:  # a pocket of space that neither mold half can reach: a slide, lifter or insert has to form it
    volume: float  # mm^3 of the pocket (the steel a slide must occupy)
    shape: object  # the pocket as a solid
    faces: list[int] = field(default_factory=list)  # part faces that bound it
    action: str = "insert"  # slide, lifter or insert
    direction: Vec | None = None  # withdrawal direction of the slide or lifter (world), None for an insert
    box: tuple = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)  # bounding box of the pocket


def _prism_of(face, vec: Vec):  # a face extruded along a vector
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrude
    from OCP.gp import gp_Vec  # vector
    return BRepPrimAPI_MakePrism(face, gp_Vec(*vec)).Shape()  # solid


def trapped_space(shape, pull: Vec):  # the space outside the part that has part material both above and below it along the pull: no mold half can fill it, so it needs a slide, lifter or insert. Returns a shape (maybe empty) built as (swept up AND swept down) minus the part
    from .direct_edit import _common  # boolean
    d = _unit(pull)  # unit
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    length = math.dist((x0, y0, z0), (x1, y1, z1)) + 10.0  # sweep length: past the far end of the part
    up, down = shape, shape  # sweeps start from the part itself
    from .features import _fuse  # union
    for face in _faces(shape):  # each face
        ns = [n for _p, n in face_samples(face, 3)] or face_normals(face, 3)  # normals
        if max(_dot(n, d) for n in ns) < -1e-6:  # looks wholly against the pull: everything above it is shadowed from below (faces that change sign are skipped)
            up = _fuse(up, _prism_of(face, tuple(c * length for c in d)))  # swept up
        if min(_dot(n, d) for n in ns) > 1e-6:  # looks wholly along the pull
            down = _fuse(down, _prism_of(face, tuple(-c * length for c in d)))  # swept down
    return _cut(_common(up, down), shape)  # between two layers of material


def undercut_regions(shape, pull: Vec, min_volume: float = 1e-3) -> list[UndercutRegion]:  # every pocket the two mold halves cannot form, with its volume and how a slide could pull out of it
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # classifier
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # distance
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_IN  # state
    d = _unit(pull)  # unit
    pocket = trapped_space(shape, d)  # all trapped space
    rays = _Rays(shape)  # caster against the part
    ref = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)  # helper
    ex = _unit((ref[1] * d[2] - ref[2] * d[1], ref[2] * d[0] - ref[0] * d[2], ref[0] * d[1] - ref[1] * d[0]))  # plan axis 1
    ey = (d[1] * ex[2] - d[2] * ex[1], d[2] * ex[0] - d[0] * ex[2], d[0] * ex[1] - d[1] * ex[0])  # plan axis 2
    plan = [ex, ey, (-ex[0], -ex[1], -ex[2]), (-ey[0], -ey[1], -ey[2])]  # straight pulls in the parting plane
    plan += [_unit((a[0] + b[0], a[1] + b[1], a[2] + b[2])) for a, b in ((ex, ey), (ey, (-ex[0], -ex[1], -ex[2])), ((-ex[0], -ex[1], -ex[2]), (-ey[0], -ey[1], -ey[2])), ((-ey[0], -ey[1], -ey[2]), ex))]  # and the diagonals
    tilted = [_unit((a[0] + s * d[0], a[1] + s * d[1], a[2] + s * d[2])) for a in plan[:4] for s in (1.0, -1.0)]  # lifters work at an angle to the pull
    out = []  # result
    faces = _faces(shape)  # part faces
    for piece in _solids(pocket):  # each separate pocket
        v = volume(piece)  # size
        if v < min_volume:  # numerical dust
            continue  # skip
        px0, py0, pz0, px1, py1, pz1 = bbox(piece)  # box
        samples = []  # points inside the pocket
        for i in range(5):  # grid
            for j in range(5):
                for k in range(5):
                    q = (px0 + (px1 - px0) * (i + 0.5) / 5, py0 + (py1 - py0) * (j + 0.5) / 5, pz0 + (pz1 - pz0) * (k + 0.5) / 5)  # point
                    if BRepClass3d_SolidClassifier(piece, gp_Pnt(*q), 1e-7).State() == TopAbs_IN:  # inside
                        samples.append(q)  # keep
        reg = UndercutRegion(v, piece, [], "insert", None, (px0, py0, pz0, px1, py1, pz1))  # record
        for kind, cands in (("slide", plan), ("lifter", tilted)):  # a straight plan pull first, then an angled one
            free = next((c for c in cands if samples and not any(rays.blocked(q, c) for q in samples)), None)  # a direction no sample ray is blocked in
            if free is not None:  # found
                reg.action, reg.direction = kind, free  # decided
                break  # done
        for fi, f in enumerate(faces):  # which part faces bound the pocket
            dist = BRepExtrema_DistShapeShape(f, piece)  # distance
            if dist.IsDone() and dist.Value() < 1e-4:  # touching
                reg.faces.append(fi)  # remember
        out.append(reg)  # keep
    return sorted(out, key=lambda r: -r.volume)  # biggest first


# ---- stepped and sketched parting --------------------------------------------------------
@dataclass  # plain record
class PartingRegion:  # a part of the plan view where the parting surface lies at its own height
    polygon: list  # [(x, y), ...] in the plan view (the local frame whose Z is the pull), closed implicitly
    height: float  # position of the parting surface along the pull inside the polygon


def to_plan(pull: Vec, points: list[Vec]) -> list[tuple[float, float]]:  # world points -> (x, y) of the plan view of that pull (the pull itself is dropped), the same local frame the tooling tools use
    from OCP.gp import gp_Pnt, gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetTransformation(_frame(pull))  # world -> local
    out = []  # points
    for p in points:  # each
        q = gp_Pnt(*p).Transformed(t)  # local point
        out.append((q.X(), q.Y()))  # plan position
    return out  # list


def _hull(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:  # convex hull (counter-clockwise), enough for a slab seen from the side
    P = sorted(set((round(x, 9), round(y, 9)) for x, y in pts))  # unique, sorted
    if len(P) < 3:  # degenerate
        return P  # as is

    def cross(o, a, b):  # turn
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])  # z of the cross product
    lower, upper = [], []  # chains
    for p in P:  # lower
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:  # not a left turn
            lower.pop()  # drop
        lower.append(p)  # keep
    for p in reversed(P):  # upper
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:  # not a left turn
            upper.pop()  # drop
        upper.append(p)  # keep
    return lower[:-1] + upper[:-1]  # hull


def stepped_regions(pull: Vec, axis: str, steps: list[tuple[float, float]], extent: float = 1e5) -> list[PartingRegion]:  # a staircase: steps = [(position along the world axis, height from there on), ...]; use a very low first position for the base level. Each step is a slab of the plan view up to the next step
    if axis not in ("x", "y", "z"):  # unknown
        raise FeatureError("The step axis must be x, y or z.")  # message
    i = "xyz".index(axis)  # index
    if abs(_unit(pull)[i]) > 0.99:  # the steps would lie along the pull
        raise FeatureError("The steps must run square to the pull direction.")  # message
    pos = sorted(steps)  # in order
    if len({round(p, 6) for p, _h in pos}) != len(pos):  # two steps at one place
        raise FeatureError("Two steps are at the same position.")  # message
    out = []  # regions
    for k, (p0, h) in enumerate(pos):  # each slab
        p1 = pos[k + 1][0] if k + 1 < len(pos) else extent  # up to the next step
        lo, hi = [-extent] * 3, [extent] * 3  # box in the world
        lo[i], hi[i] = max(p0, -extent), p1  # slab along the axis
        corners = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]  # eight corners
        out.append(PartingRegion(_hull(to_plan(pull, corners)), h))  # region
    return out  # list


def _region_prism(poly: list, z0: float, z1: float):  # plan polygon extruded from z0 to z1 (local frame)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.gp import gp_Pnt  # point
    if len(poly) < 3:  # not an area
        raise FeatureError("A parting region needs at least three corners.")  # message
    mp = BRepBuilderAPI_MakePolygon()  # outline
    for x, y in poly:  # each corner
        mp.Add(gp_Pnt(x, y, z0))  # add
    mp.Close()  # close
    return _prism_of(BRepBuilderAPI_MakeFace(mp.Wire(), True).Face(), (0.0, 0.0, z1 - z0))  # solid


def cavity_block(loc, height: float, regions: list[PartingRegion], margin: float, margin_pull: float | None = None):  # the cavity half of the block BEFORE the part is cut out of it: the box above `height`, with every region raised or lowered to its own height. Returns (cavity solid, block box solid, (x0, y0, z0, x1, y1, z1))
    mz = margin if margin_pull is None else margin_pull  # margin along the pull
    x0, y0, z0, x1, y1, z1 = _local_box(loc, margin, mz)  # block
    for r in regions:  # each region must lie inside the block along the pull
        if not (z0 + 1e-6 < r.height < z1 - 1e-6):  # outside
            raise FeatureError(f"A parting region at {r.height:g} mm is outside the block ({z0:g} to {z1:g} mm along the pull).")  # message
    if not (z0 + 1e-6 < height < z1 - 1e-6):  # base plane outside
        raise FeatureError(f"The parting plane at {height:g} mm is outside the block ({z0:g} to {z1:g} mm along the pull).")  # message
    from .direct_edit import _common  # boolean
    from .features import _fuse  # union
    block = _box(x0, y0, z0, x1, y1, z1)  # whole block
    cav = _box(x0, y0, height, x1, y1, z1)  # base cavity
    for r in regions:  # later regions overwrite earlier ones
        cav = _cut(cav, _region_prism(r.polygon, z0 - 1.0, z1 + 1.0))  # clear the region
        cav = _fuse(cav, _common(_region_prism(r.polygon, r.height, z1 + 1.0), block))  # refill it from its own height
    return cav, block, (x0, y0, z0, x1, y1, z1)  # result


def stepped_tooling_split(shape, pull: Vec, height: float, regions: list[PartingRegion], margin: float = 20.0, margin_pull: float | None = None, shrinkage: float = 0.0) -> ToolingSplit:  # core and cavity with a stepped or sketched parting surface: cavity = block above the (non-planar) surface minus the part, core = the rest minus the part
    part = scale_shrinkage(shape, shrinkage) if shrinkage else shape  # cavity is cut for the hot part
    loc = to_local(part, pull)  # pull = +Z
    cav_full, block, (x0, y0, z0, x1, y1, z1) = cavity_block(loc, height, regions, margin, margin_pull)  # block with the stepped surface
    cav = _cut(cav_full, loc)  # minus the part
    cor = _cut(_cut(block, cav_full), loc)  # everything below the surface, minus the part
    warnings = ["The parting surface is stepped: every vertical step is a shut-off face that needs draft and a good fit in the real tool."]  # advice
    block_vol = (x1 - x0) * (y1 - y0) * (z1 - z0)  # exact
    return ToolingSplit(from_local(cor, pull), from_local(cav, pull), volume(loc), block_vol, volume(cor), volume(cav), (x1 - x0, y1 - y0, z1 - z0), warnings)  # result


def stepped_parting_surface(shape, pull: Vec, height: float, regions: list[PartingRegion], margin: float = 20.0):  # the stepped surface itself: every face of the cavity block that is not on the outside of the block (horizontal strips and vertical risers), with the part's section cut out; returns (shape, area mm^2)
    from OCP.BRepGProp import BRepGProp  # area
    from OCP.GProp import GProp_GProps  # container
    from .weldments import _compound  # helper
    loc = to_local(shape, pull)  # pull = +Z
    cav_full, _block, (x0, y0, _z0, x1, y1, z1) = cavity_block(loc, height, regions, margin)  # block
    keep = []  # interior faces
    for f in _faces(cav_full):  # each face
        _area, c = _face_area_centre(f)  # centre
        n = face_normals(f, 2)[0]  # outward normal
        on_outside = (abs(n[0]) > 0.99 and (abs(c[0] - x0) < 1e-6 or abs(c[0] - x1) < 1e-6)) or (abs(n[1]) > 0.99 and (abs(c[1] - y0) < 1e-6 or abs(c[1] - y1) < 1e-6)) or (abs(n[2]) > 0.99 and abs(c[2] - z1) < 1e-6)  # on a wall or the top of the block
        if not on_outside:  # part of the parting surface
            keep.append(f)  # keep
    if not keep:  # nothing
        raise FeatureError("The parting regions leave no parting surface.")  # message
    cut = _cut(_compound(keep), loc)  # remove the part's section
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(cut, props)  # area
    return from_local(cut, pull), props.Mass()  # world coordinates
