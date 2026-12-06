"""Evaluate tools on OpenCASCADE parts: section properties, wall thickness, draft and undercut hints, mass table for several bodies, and a model check report. Pure geometry, no UI.

Every function here is an estimate from the exact solid (section, mass) or from its triangle mesh (thickness, draft); LIMITS says what each one does not do.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles
from dataclasses import dataclass, field  # records

from .features import FeatureError, _faces, _s, bbox, volume  # shared OCP helpers

LIMITS = {  # per tool: what the number is and is not
    "section": "Exact area, centroid and second moments of the planar cut of the solid by the plane axis = value (OpenCASCADE surface properties). Pure geometry: it says nothing about stress; thin-walled and composite sections need the real material layout.",  # section
    "thickness": "Estimate from the display triangles: from the middle of each triangle a ray goes straight into the part along the inward normal and the distance to the first surface it meets is the thickness there. It over-reads at sharp wedges and tapers, misses walls that no ray crosses squarely, and depends on the mesh fineness. Not a manufacturing sign-off.",  # thickness
    "draft": "Estimate from the display triangles for ONE pull direction: the angle between each face and the pull direction, and a straight-line blocking test for undercuts. It does not choose a parting line, treats a face that crosses the parting plane as 'straddles', and cannot see side actions or slides.",  # draft
    "mass": "Volume times one density per body, from the exact solid. Uniform density; holes and cut-outs are modelled, fasteners, coatings and electronics are not unless they are bodies in the table.",  # mass
    "check": "Checks the exact solid with OpenCASCADE's validity analyser and its self-intersection test, plus simple size rules (edges and faces below your thresholds, open edges). A clean report does not guarantee the part can be manufactured or exchanged with another CAD tool.",  # check
}  # end limits

Vec = tuple[float, float, float]  # 3D point or direction


# ---- section properties -----------------------------------------------------------------
@dataclass  # plain record
class SectionProps:  # properties of the planar cut of a solid
    axis: str  # plane normal axis: x, y or z
    at: float  # plane position along the axis, mm
    area: float  # mm^2
    centroid: Vec  # world coordinates, mm (the coordinate along the axis equals `at`)
    u_axis: str  # first in-plane axis
    v_axis: str  # second in-plane axis
    iu: float  # second moment about the centroidal axis parallel to u, mm^4 (= integral of v^2 dA)
    iv: float  # second moment about the centroidal axis parallel to v, mm^4 (= integral of u^2 dA)
    iuv: float  # product of inertia, mm^4 (integral of u v dA)
    principal: tuple[float, float]  # principal second moments, mm^4 (larger first)
    principal_angle_deg: float  # angle of the larger principal axis from u, degrees
    polar: float  # iu + iv, mm^4
    radius_gyration: tuple[float, float]  # sqrt(iu / A), sqrt(iv / A), mm
    limits: str = LIMITS["section"]  # honest limits


_IN_PLANE = {"x": ("y", "z"), "y": ("z", "x"), "z": ("x", "y")}  # plane normal axis -> in-plane axes (cyclic)


def section_properties(shape, axis: str, at: float) -> SectionProps:  # area, centroid and second moments of the cut at axis = at
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # intersection
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # plane patch
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # container
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # geometry
    if axis not in _IN_PLANE:  # bad input
        raise FeatureError("Section plane must be x, y or z")  # clear error
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    i = "xyz".index(axis)  # axis number
    lo, hi = (x0, y0, z0)[i], (x1, y1, z1)[i]  # part extent along the axis
    if not lo - 1e-9 <= at <= hi + 1e-9:  # misses the part
        raise FeatureError(f"The section plane {axis} = {at:g} mm is outside the part ({lo:.3f} to {hi:.3f} mm)")  # clear error
    big = 2.0 * max(x1 - x0, y1 - y0, z1 - z0, 1.0) + 10.0  # patch larger than the part
    origin = [0.0, 0.0, 0.0]  # point on the plane
    origin[i] = at  # at the requested position
    normal = [0.0, 0.0, 0.0]  # plane normal
    normal[i] = 1.0  # along the axis
    patch = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)), -big, big, -big, big).Face()  # big square in the plane
    common = BRepAlgoAPI_Common(shape, patch).Shape()  # the part of the plane inside the solid
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(common, props)  # area, centre, inertia of the lamina (unit density)
    area = props.Mass()  # area
    if common.IsNull() or area < 1e-9:  # grazing cut or nothing
        raise FeatureError(f"The plane {axis} = {at:g} mm cuts no area out of the part (it only touches it)")  # clear error
    c = props.CentreOfMass()  # centroid
    m = props.MatrixOfInertia()  # about the centroid, 3D
    ua, va = _IN_PLANE[axis]  # in-plane axes
    iu_, iv_ = "xyz".index(ua) + 1, "xyz".index(va) + 1  # matrix indices (1-based)
    iu, iv, iuv = m.Value(iu_, iu_), m.Value(iv_, iv_), -m.Value(iu_, iv_)  # lamina: I_uu = int v^2 dA, I_vv = int u^2 dA, I_uv(3D) = -int u v dA
    mean, diff = (iu + iv) / 2.0, math.hypot((iu - iv) / 2.0, iuv)  # Mohr's circle
    principal = (mean + diff, mean - diff)  # principal moments
    angle = 0.5 * math.degrees(math.atan2(-2.0 * iuv, iu - iv))  # direction of the first principal axis (iuv here is the integral of uv, positive when the shape leans along u=v)
    if abs(iu - iv) < 1e-12 * max(abs(iu), 1.0) and abs(iuv) < 1e-12 * max(abs(iu), 1.0):  # isotropic section (square, circle)
        angle = 0.0  # any axis is principal
    return SectionProps(axis, at, area, (c.X(), c.Y(), c.Z()), ua, va, iu, iv, iuv, principal, angle, iu + iv, (math.sqrt(iu / area), math.sqrt(iv / area)))  # record


# ---- triangle helpers (numpy) ------------------------------------------------------------
def _triangles(shape, deflection: float):  # (triangles N x 3 x 3, face index of each triangle, Topology, exact unit normals N x 3)
    import numpy as np  # arrays
    from .picking import Topology, tessellate  # numbered faces and display triangles
    topo = Topology(shape)  # face numbering
    mesh = tessellate(shape, deflection, topo)  # triangles with their face
    if not mesh.triangles:  # nothing meshed
        raise FeatureError("The part has no surface to analyse")  # clear error
    tris, tri_face = np.asarray(mesh.triangles, dtype=float), np.asarray(mesh.tri_face, dtype=int)  # arrays
    facet, _a, _c = _normals(tris)  # normals of the flat triangles
    return tris, tri_face, topo, _surface_normals(topo, tris, tri_face, facet)  # exact normals where the face is curved


def _surface_normals(topo, tris, tri_face, facet):  # the true surface normal at the middle of each triangle (curved faces), the facet normal on flat faces
    import numpy as np  # arrays
    from OCP.BRep import BRep_Tool  # triangulation
    from OCP.BRepGProp import BRepGProp_Face  # surface normals
    from OCP.TopLoc import TopLoc_Location  # placement
    from OCP.gp import gp_Pnt, gp_Vec  # outputs
    out = facet.copy()  # start from the flat normals
    k = 0  # running triangle number (same order as tessellate)
    for fi, face in enumerate(topo.face_shapes):  # each face
        tri = _s(BRep_Tool, "Triangulation")(face, TopLoc_Location())  # its triangulation
        if tri is None:  # not meshed
            continue  # no triangles were added
        n = tri.NbTriangles()  # count
        if topo.faces[fi].type != "plane" and tri.HasUVNodes():  # curved: use the surface
            g = BRepGProp_Face(face)  # normal evaluator
            for j in range(1, n + 1):  # each triangle
                i1, i2, i3 = (tri.Triangle(j).Value(m) for m in (1, 2, 3))  # nodes
                uvs = [tri.UVNode(i) for i in (i1, i2, i3)]  # parameters
                u, v = sum(p.X() for p in uvs) / 3.0, sum(p.Y() for p in uvs) / 3.0  # middle
                pt, vec = gp_Pnt(), gp_Vec()  # outputs
                g.Normal(u, v, pt, vec)  # normal there
                w = np.array([vec.X(), vec.Y(), vec.Z()])  # vector
                length = np.linalg.norm(w)  # size
                if length > 1e-12:  # usable
                    w = w / length  # unit
                    out[k + j - 1] = w if float(w @ facet[k + j - 1]) >= 0 else -w  # keep the side of the flat triangle (outward)
        k += n  # next face
    return out  # normals


def _normals(tris):  # unit normals, triangle areas and centroids of an N x 3 x 3 array
    import numpy as np  # arrays
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])  # twice the area vector
    length = np.linalg.norm(cross, axis=1)  # twice the area
    normals = cross / np.maximum(length, 1e-300)[:, None]  # unit
    return normals, length / 2.0, tris.mean(axis=1)  # normals, areas, centroids


def _first_hit(origins, dirs, tris, batch: int = 128):  # distance along each ray to the first triangle it crosses (inf when none); Moller-Trumbore, vectorised
    import numpy as np  # arrays
    v0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]  # triangle origin and edges
    out = np.full(len(origins), np.inf)  # result
    for s in range(0, len(origins), batch):  # chunks keep the working arrays small
        o, d = origins[s:s + batch][:, None, :], dirs[s:s + batch][:, None, :]  # R x 1 x 3
        p = np.cross(d, e2[None, :, :])  # R x T x 3
        det = np.einsum("tk,rtk->rt", e1, p)  # R x T
        ok = np.abs(det) > 1e-12  # ray not parallel to the triangle
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)  # safe inverse
        tvec = o - v0[None, :, :]  # R x T x 3
        u = np.einsum("rtk,rtk->rt", tvec, p) * inv  # barycentric u
        q = np.cross(tvec, e1[None, :, :])  # R x T x 3
        v = np.einsum("rtk,rtk->rt", d.repeat(len(tris), axis=1), q) * inv  # barycentric v
        t = np.einsum("tk,rtk->rt", e2, q) * inv  # distance
        hit = ok & (u >= -1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > 1e-9)  # inside the triangle and in front
        out[s:s + batch] = np.where(hit, t, np.inf).min(axis=1)  # nearest hit
    return out  # distances


# ---- wall thickness ---------------------------------------------------------------------
@dataclass  # plain record
class ThicknessResult:  # wall thickness estimated by ray casting
    triangles: list  # N display triangles (three points each)
    tri_face: list[int]  # face index of each triangle
    thickness: list[float]  # mm per triangle; nan when not sampled, inf when the ray left the part without meeting a surface
    min_mm: float  # thinnest measured wall
    max_mm: float  # thickest finite measurement
    min_point: Vec  # where the thinnest wall starts
    min_face: int  # face index (0-based) where it starts
    sampled: int  # triangles that got a ray
    limits: str = LIMITS["thickness"]  # honest limits

    def thin_faces(self, below_mm: float) -> list[int]:  # faces that have a measurement below a limit
        return sorted({f for f, t in zip(self.tri_face, self.thickness) if t == t and t < below_mm})  # unique face indices


def thickness_analysis(shape, deflection: float = 0.2, max_rays: int = 3000) -> ThicknessResult:  # minimum and per-triangle wall thickness
    import numpy as np  # arrays
    tris, tri_face, _topo, normals = _triangles(shape, deflection)  # display triangles
    _f, areas, centres = _normals(tris)  # areas and middles
    diag = float(np.linalg.norm(tris.reshape(-1, 3).max(axis=0) - tris.reshape(-1, 3).min(axis=0))) or 1.0  # part size
    eps = 1e-5 * diag  # start just inside so the starting triangle is not hit
    live = np.where(areas > 1e-12)[0]  # skip degenerate triangles
    pick = live if len(live) <= max_rays else live[np.linspace(0, len(live) - 1, max_rays).astype(int)]  # evenly spread sample
    d = -normals[pick]  # straight in
    dist = _first_hit(centres[pick] + d * eps, d, tris)  # distance to the opposite wall
    thick = np.full(len(tris), np.nan)  # not sampled
    thick[pick] = dist + eps  # thickness
    finite = thick[np.isfinite(thick)]  # real measurements
    if not len(finite):  # nothing hit (an open surface)
        raise FeatureError("No wall found: the part is not a closed solid, or the mesh is too coarse")  # clear error
    k = int(np.nanargmin(np.where(np.isfinite(thick), thick, np.nan)))  # thinnest triangle
    return ThicknessResult([tuple(map(tuple, t)) for t in tris.tolist()], tri_face.tolist(), thick.tolist(), float(finite.min()), float(finite.max()),  # result
                           tuple(centres[k].tolist()), int(tri_face[k]), int(len(pick)))  # thinnest


def thickness_bands(res: ThicknessResult, edges: list[float]) -> list[list]:  # triangles grouped by thickness band: below edges[0], between each pair, above the last; the last list holds not-measured triangles
    bands: list[list] = [[] for _ in range(len(edges) + 2)]  # one per band plus 'not measured'
    for tri, t in zip(res.triangles, res.thickness):  # each triangle
        if t != t or math.isinf(t):  # not sampled, or the ray never hit
            bands[-1].append(tri)  # grey
            continue  # next
        k = sum(1 for e in edges if t >= e)  # band number
        bands[k].append(tri)  # keep
    return bands  # lists


# ---- draft and undercut -----------------------------------------------------------------
@dataclass  # plain record
class FaceDraft:  # the draft verdict for one face
    index: int  # face index (0-based)
    type: str  # plane, cylinder, ...
    area: float  # mm^2
    draft_min: float  # smallest angle between the face and the pull direction, degrees (signed; + faces the pull direction)
    draft_max: float  # largest angle, degrees
    status: str  # ok_upper, ok_lower, needs_draft, straddles or undercut
    note: str  # one line


@dataclass  # plain record
class DraftResult:  # draft and undercut analysis for one pull direction
    direction: Vec  # unit pull direction
    min_draft_deg: float  # required draft
    faces: list[FaceDraft]  # one per face
    limits: str = LIMITS["draft"]  # honest limits

    def of(self, status: str) -> list[FaceDraft]:  # faces with one verdict
        return [f for f in self.faces if f.status == status]  # filter


def draft_analysis(shape, direction: Vec = (0.0, 0.0, 1.0), min_draft_deg: float = 1.0, deflection: float = 0.2) -> DraftResult:  # per-face draft angle and undercut hints
    import numpy as np  # arrays
    n = math.sqrt(sum(c * c for c in direction))  # length
    if n < 1e-12:  # no direction
        raise FeatureError("The pull direction must not be zero")  # clear error
    d = np.asarray(direction, dtype=float) / n  # unit pull direction
    tris, tri_face, topo, normals = _triangles(shape, deflection)  # display triangles
    _f, areas, centres = _normals(tris)  # areas and middles
    alpha = np.degrees(np.arcsin(np.clip(normals @ d, -1.0, 1.0)))  # angle between the face and the plane square to the pull: 90 = faces the pull, 0 = parallel (a wall)
    diag = float(np.linalg.norm(tris.reshape(-1, 3).max(axis=0) - tris.reshape(-1, 3).min(axis=0))) or 1.0  # size
    out: list[FaceDraft] = []  # result
    for fi, info in enumerate(topo.faces):  # each face
        idx = np.where((tri_face == fi) & (areas > 1e-12))[0]  # its triangles
        if not len(idx):  # not meshed
            continue  # skip
        a = alpha[idx]  # their angles
        lo, hi = float(a.min()), float(a.max())  # range
        wall = np.abs(a) < min_draft_deg  # triangles that are too steep for the pull
        if wall.all() or (wall.any() and not ((a >= min_draft_deg).any() and (a <= -min_draft_deg).any())):  # steep, with no clear side
            out.append(FaceDraft(fi, info.type, info.area, lo, hi, "needs_draft", f"Wall within {min_draft_deg:g} deg of the pull direction: needs at least {min_draft_deg:g} deg of draft."))  # verdict
            continue  # next face
        if (a >= min_draft_deg).any() and (a <= -min_draft_deg).any():  # faces both ways: a parting plane crosses it
            out.append(FaceDraft(fi, info.type, info.area, lo, hi, "straddles", "Faces both halves of the mould (a curved face crossing the parting plane): split it at the parting line."))  # verdict
            continue  # next face
        sign = 1.0 if a.mean() > 0 else -1.0  # which half pulls this face
        eps = 1e-5 * diag  # start just off the surface
        o = centres[idx] + normals[idx] * eps  # outside the part
        blocked = _first_hit(o, np.tile(d * sign, (len(idx), 1)), tris)  # anything in the way?
        if np.isfinite(blocked).any():  # a surface is in the way
            out.append(FaceDraft(fi, info.type, info.area, lo, hi, "undercut", "Another part of the solid lies in the way when this face is pulled out along the direction: an undercut for this pull direction."))  # verdict
        else:  # free
            out.append(FaceDraft(fi, info.type, info.area, lo, hi, "ok_upper" if sign > 0 else "ok_lower", f"Clear for the {'upper' if sign > 0 else 'lower'} half; draft {min(abs(lo), abs(hi)):.1f} deg or more."))  # verdict
    return DraftResult((float(d[0]), float(d[1]), float(d[2])), min_draft_deg, out)  # result


# ---- mass table -------------------------------------------------------------------------
@dataclass  # plain record
class BodyMass:  # one row of the mass table
    name: str  # body name
    volume_mm3: float  # volume
    density_kg_m3: float  # density used
    mass_kg: float  # mass
    com: Vec  # centre of mass, mm


@dataclass  # plain record
class MassTable:  # several bodies and their combination
    rows: list[BodyMass]  # one per body
    total_mass_kg: float  # sum
    total_volume_mm3: float  # sum
    com: Vec  # combined centre of mass, mm (mass weighted)
    limits: str = LIMITS["mass"]  # honest limits


def mass_table(bodies: list[tuple[str, object, float]]) -> MassTable:  # bodies are (name, shape, density kg/m^3)
    from .cad import occt_mass_props  # exact mass properties
    if not bodies:  # nothing
        raise FeatureError("There are no bodies to add up")  # clear error
    rows = []  # result
    for name, shape, density in bodies:  # each body
        mp = occt_mass_props(shape, density)  # volume, mass, centre
        rows.append(BodyMass(name, mp.volume_mm3, density, mp.mass_kg, tuple(mp.com_mm)))  # row
    total = sum(r.mass_kg for r in rows)  # kg
    if total <= 0:  # zero density everywhere
        raise FeatureError("The total mass is zero: check the densities")  # clear error
    com = tuple(sum(r.mass_kg * r.com[i] for r in rows) / total for i in range(3))  # weighted centre
    return MassTable(rows, total, sum(r.volume_mm3 for r in rows), com)  # table


def marker_triangles(centre: Vec, size: float) -> list:  # a small three-axis cross made of thin triangles, for the centre-of-mass marker
    cx, cy, cz = centre  # centre
    h, w = size, size * 0.12  # arm half-length and half-width
    tris = []  # result
    for a, b, c in (((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((0, 1, 0), (0, 0, 1), (1, 0, 0)), ((0, 0, 1), (1, 0, 0), (0, 1, 0))):  # each arm along a, widened along b and c
        for sb, sc in ((1, 0), (0, 1)):  # two crossed ribbons per arm
            p = [(cx + a[0] * s * h + b[0] * t * w * sb + c[0] * t * w * sc, cy + a[1] * s * h + b[1] * t * w * sb + c[1] * t * w * sc, cz + a[2] * s * h + b[2] * t * w * sb + c[2] * t * w * sc) for s, t in ((-1, -1), (1, -1), (1, 1), (-1, 1))]  # ribbon corners
            tris += [(p[0], p[1], p[2]), (p[0], p[2], p[3]), (p[0], p[2], p[1]), (p[0], p[3], p[2])]  # both sides
    return tris  # triangles


# ---- model check ------------------------------------------------------------------------
@dataclass  # plain record
class CheckIssue:  # one finding
    severity: str  # error or warning
    kind: str  # invalid_shape, self_intersection, small_edge, tiny_face, open_edge, negative_volume
    where: str  # "Edge 7", "Face 3" or "Part"
    detail: str  # plain sentence


@dataclass  # plain record
class CheckReport:  # result of check_model
    issues: list[CheckIssue] = field(default_factory=list)  # findings
    counts: dict = field(default_factory=dict)  # faces, edges, volume
    limits: str = LIMITS["check"]  # honest limits

    @property  # computed
    def ok(self) -> bool:  # no errors (warnings allowed)
        return not any(i.severity == "error" for i in self.issues)  # verdict

    def of(self, kind: str) -> list[CheckIssue]:  # findings of one kind
        return [i for i in self.issues if i.kind == kind]  # filter


def check_model(shape, small_edge_mm: float = 0.05, tiny_face_mm2: float = 0.05) -> CheckReport:  # validity, self-intersection and size checks
    from OCP.BOPAlgo import BOPAlgo_ArgumentAnalyzer  # self-intersection test
    from OCP.BRepCheck import BRepCheck_Analyzer  # validity
    from .picking import Topology  # numbered faces and edges
    rep = CheckReport()  # result
    topo = Topology(shape)  # facts
    rep.counts = {"faces": len(topo.faces), "edges": len(topo.edges), "volume_mm3": volume(shape)}  # numbers
    if not BRepCheck_Analyzer(shape).IsValid():  # OpenCASCADE says the shape is not valid
        rep.issues.append(CheckIssue("error", "invalid_shape", "Part", "OpenCASCADE's validity check failed (for example a self-crossing outline, a gap between faces or a bad orientation). Other CAD tools may refuse to open it."))  # finding
    if rep.counts["volume_mm3"] < 0:  # inside-out
        rep.issues.append(CheckIssue("error", "negative_volume", "Part", f"The solid has a negative volume ({rep.counts['volume_mm3']:.3f} mm^3): its faces point inwards."))  # finding
    ana = BOPAlgo_ArgumentAnalyzer()  # test only self-intersection
    ana.SetShape1(shape)  # the part
    ana.SelfInterMode = True  # only this test (all others are off by default)
    try:  # the analyser can fail on broken shapes
        ana.Perform()  # run
        if ana.HasFaulty():  # something found
            rep.issues.append(CheckIssue("error", "self_intersection", "Part", "Faces of the solid cross each other (self-intersection), or two solids in one compound overlap."))  # finding
    except Exception as exc:  # analyser gave up
        rep.issues.append(CheckIssue("warning", "self_intersection", "Part", f"The self-intersection test could not run ({exc}); treat the part as unchecked."))  # finding
    for e in topo.edges:  # short edges
        if e.length < small_edge_mm:  # below the limit
            rep.issues.append(CheckIssue("warning", "small_edge", f"Edge {e.index + 1}", f"Length {e.length:.4f} mm is below {small_edge_mm:g} mm: meshing and manufacturing may struggle."))  # finding
    for f in topo.faces:  # tiny faces
        if f.area < tiny_face_mm2:  # below the limit
            rep.issues.append(CheckIssue("warning", "tiny_face", f"Face {f.index + 1}", f"Area {f.area:.4f} mm^2 is below {tiny_face_mm2:g} mm^2: a sliver face."))  # finding
    uses = _edge_use(shape, topo)  # how many faces use each edge
    for i, n in enumerate(uses):  # each edge
        if n == 1:  # only one face: the shell is open there
            rep.issues.append(CheckIssue("error", "open_edge", f"Edge {i + 1}", "Used by one face only: the surface has a gap (not a closed solid)."))  # finding
    return rep  # report


def _edge_use(shape, topo) -> list[int]:  # number of faces that use each distinct edge (a seam edge counts twice for its own face)
    from OCP.TopAbs import TopAbs_EDGE  # edge type
    from OCP.TopExp import TopExp_Explorer  # walker
    from .features import _cast  # downcast
    counts = [0] * len(topo.edge_shapes)  # result
    for face in _faces(shape):  # each face
        seen: list[int] = []  # edges of this face already counted
        ex = TopExp_Explorer(face, TopAbs_EDGE)  # its edges
        while ex.More():  # each
            cur = _cast("Edge", ex.Current())  # typed
            for i, e in enumerate(topo.edge_shapes):  # find it in the numbering
                if cur.IsSame(e):  # match
                    seen.append(i)  # keep
                    break  # found
            ex.Next()  # next
        for i in set(seen):  # each edge once per face
            counts[i] += 2 if seen.count(i) > 1 else 1  # a seam is met twice in one face
    return counts  # counts
