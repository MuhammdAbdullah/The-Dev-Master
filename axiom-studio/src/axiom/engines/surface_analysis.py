"""Surface quality analysis for surfaces and solids: curvature display (per-vertex principal, mean and Gaussian curvature from OpenCASCADE, mapped to colours) and zebra stripes (stripes of a reflected direction, to judge how smoothly faces join). The colour maps are plain Python so they can be tested without the kernel.

Sign convention: curvature is positive where the surface bulges towards the viewer on the outside of a solid (a ball or a cylinder seen from outside has positive curvature) and negative on hollows. For an open surface the sign follows the face orientation, so a flipped face flips the sign; the magnitude is always right. The viewport paints one colour per triangle (the mean of its three vertex values) with no lighting, which is coarser than a per-pixel display."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # maths
from dataclasses import dataclass, field  # records

from .features import FeatureError, _faces, _s  # shared helpers

LIMITS = ("Curvature is evaluated at the mesh vertices of the displayed triangulation (deflection 0.2 mm by default) from the exact surface, so values are exact at vertices and interpolated flat per triangle in the viewport. "
          "Curvature is undefined at cone tips, sphere poles and sharp folds: those vertices are left out of the range and shown grey. Zebra stripes are a direction test with a fixed view direction, not a lit reflection.")  # honest limits
MODES = ("off", "mean", "gaussian", "max", "min", "zebra")  # analysis modes
GREY = "#8C93A0"  # vertices without curvature


# ---- pure-Python colour maps -------------------------------------------------------------------
_STOPS = [(-1.0, (30, 60, 200)), (-0.5, (40, 190, 220)), (0.0, (60, 190, 80)), (0.5, (240, 220, 50)), (1.0, (215, 40, 40))]  # blue - cyan - green - yellow - red


def curvature_colour(value: float | None, vmax: float) -> str:  # '#rrggbb' for a curvature, scaled so +-vmax are the ends of the scale (None, NaN: grey)
    if value is None or value != value or vmax <= 0:  # no value
        return GREY  # grey
    t = max(-1.0, min(1.0, value / vmax))  # clamp to the scale
    for (t0, c0), (t1, c1) in zip(_STOPS, _STOPS[1:]):  # find the segment
        if t <= t1:  # inside it
            f = (t - t0) / (t1 - t0)  # position
            return "#%02x%02x%02x" % tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))  # blend
    return "#%02x%02x%02x" % _STOPS[-1][1]  # top end


def scale_max(values: list[float | None], percentile: float = 95.0) -> float:  # curvature that maps to the ends of the scale: the given percentile of |value| so a few sharp spots do not wash out the rest
    vals = sorted(abs(v) for v in values if v is not None and v == v and math.isfinite(v))  # magnitudes
    if not vals:  # nothing
        return 0.0  # no scale
    k = min(len(vals) - 1, max(0, int(math.ceil(percentile / 100.0 * len(vals))) - 1))  # index
    return vals[k] or vals[-1]  # robust maximum (falls back to the largest when most values are zero)


def radius_text(k: float | None) -> str:  # readable radius for a curvature
    if k is None or k != k:  # unknown
        return "undefined"  # text
    if abs(k) < 1e-9:  # flat
        return "flat"  # text
    return f"R {1.0 / abs(k):.4g} mm ({'convex' if k > 0 else 'concave'})"  # radius and sense


def zebra_value(normal: tuple[float, float, float], direction: tuple[float, float, float] = (0.0, 0.0, 1.0), frequency: float = 8.0) -> int:  # 1 (dark stripe) or 0 (light) for a surface normal: stripes are bands of the angle between the normal and a fixed direction
    d = max(-1.0, min(1.0, sum(a * b for a, b in zip(normal, direction)) / ((math.sqrt(sum(a * a for a in normal)) * math.sqrt(sum(b * b for b in direction))) or 1.0)))  # cosine
    return int(math.floor(math.acos(d) / math.pi * 2.0 * frequency)) % 2  # 2 x frequency equal bands over 0..180 degrees, alternating dark and light


def zebra_colour(normal, direction=(0.0, 0.0, 1.0), frequency: float = 8.0) -> str:  # black or white
    return "#1a1a1a" if zebra_value(normal, direction, frequency) else "#f2f2f2"  # stripe colour


# ---- exact curvature at mesh vertices ----------------------------------------------------------------
@dataclass  # plain record
class FaceField:  # triangles of one face with per-vertex values
    face_index: int  # numbering as in picking.Topology
    triangles: list = field(default_factory=list)  # ((p0, p1, p2), ...) world coordinates
    k_min: list = field(default_factory=list)  # per triangle (a, b, c): minimum principal curvature, 1/mm
    k_max: list = field(default_factory=list)  # maximum principal curvature
    mean: list = field(default_factory=list)  # mean curvature
    gauss: list = field(default_factory=list)  # Gaussian curvature, 1/mm^2
    normals: list = field(default_factory=list)  # per triangle (a, b, c): unit normal, outward


def _vertex_values(surf, u: float, v: float, flip: float):  # (kmin, kmax, mean, gauss, normal) at one parameter, signed so convex is positive; None for undefined
    from OCP.GeomLProp import GeomLProp_SLProps  # local properties
    sl = GeomLProp_SLProps(surf, u, v, 2, 1e-7)  # up to second derivatives
    if not sl.IsNormalDefined():  # pole or fold
        return None  # undefined
    n = sl.Normal()  # normal
    normal = (flip * n.X(), flip * n.Y(), flip * n.Z())  # as the face is oriented
    if not sl.IsCurvatureDefined():  # no curvature here
        return (None, None, None, None, normal)  # normal only
    s = -flip  # the kernel signs curvature against the normal, so convex shapes come out negative; flip them
    k1, k2 = s * sl.MinCurvature(), s * sl.MaxCurvature()  # principal curvatures (before ordering)
    lo, hi = min(k1, k2), max(k1, k2)  # ordered
    return (lo, hi, 0.5 * (k1 + k2), sl.GaussianCurvature(), normal)  # values


def curvature_field(shape, deflection: float = 0.2) -> list[FaceField]:  # triangulate and evaluate the exact curvature at every triangle corner
    from OCP.BRep import BRep_Tool  # triangulation and surface
    from OCP.BRepMesh import BRepMesh_IncrementalMesh  # mesher
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    from OCP.TopLoc import TopLoc_Location  # placement
    if shape is None or shape.IsNull():  # nothing
        raise FeatureError("There is no shape to analyse")  # clear error
    BRepMesh_IncrementalMesh(shape, deflection)  # mesh
    out = []  # result
    for fi, face in enumerate(_faces(shape)):  # each face
        loc = TopLoc_Location()  # placement
        tri = _s(BRep_Tool, "Triangulation")(face, loc)  # triangles
        if tri is None:  # not meshed
            continue  # skip
        surf = _s(BRep_Tool, "Surface")(face)  # surface (already placed in space)
        trsf = loc.Transformation()  # triangulation placement
        reversed_face = face.Orientation() == TopAbs_REVERSED  # flips the normal
        flip = -1.0 if reversed_face else 1.0  # sign
        vals = []  # per node
        pts = []  # per node
        for k in range(1, tri.NbNodes() + 1):  # each node
            q = tri.Node(k).Transformed(trsf)  # position
            pts.append((q.X(), q.Y(), q.Z()))  # keep
            uv = tri.UVNode(k) if tri.HasUVNodes() else None  # parameters
            vals.append(_vertex_values(surf, uv.X(), uv.Y(), flip) if uv is not None else None)  # evaluate
        ff = FaceField(fi)  # record
        for k in range(1, tri.NbTriangles() + 1):  # each triangle
            a, b, c = (tri.Triangle(k).Value(j) - 1 for j in (1, 2, 3))  # node numbers
            if reversed_face:  # keep the outward winding
                b, c = c, b  # swap
            ff.triangles.append((pts[a], pts[b], pts[c]))  # corners
            for key, i in (("k_min", 0), ("k_max", 1), ("mean", 2), ("gauss", 3)):  # each quantity
                getattr(ff, key).append(tuple((vals[n][i] if vals[n] is not None else None) for n in (a, b, c)))  # values
            ff.normals.append(tuple((vals[n][4] if vals[n] is not None else (0.0, 0.0, 1.0)) for n in (a, b, c)))  # normals
        out.append(ff)  # keep
    return out  # fields


def _tri_value(vs) -> float | None:  # mean of the defined corner values (None when none is defined)
    ok = [v for v in vs if v is not None]  # defined
    return sum(ok) / len(ok) if ok else None  # mean


def colour_triangles(fields: list[FaceField], mode: str = "mean", vmax: float | None = None, direction=(0.0, 0.0, 1.0), frequency: float = 8.0) -> tuple[list, list[str], float]:  # (triangles, one colour per triangle, scale used) for a mode: mean, gaussian, max, min or zebra
    if mode not in MODES[1:]:  # unknown
        raise FeatureError(f"Analysis mode must be one of {', '.join(MODES)}")  # clear error
    tris, vals = [], []  # flat lists
    for ff in fields:  # each face
        for i, t in enumerate(ff.triangles):  # each triangle
            tris.append(t)  # keep
            if mode == "zebra":  # direction stripes
                nm = ff.normals[i]  # corner normals
                avg = tuple(sum(n[j] for n in nm) for j in range(3))  # mean direction
                vals.append(avg)  # keep
            else:  # curvature
                vals.append(_tri_value({"mean": ff.mean, "gaussian": ff.gauss, "max": ff.k_max, "min": ff.k_min}[mode][i]))  # value
    if mode == "zebra":  # stripes
        return tris, [zebra_colour(v, direction, frequency) for v in vals], 0.0  # colours
    scale = vmax if vmax is not None else scale_max(vals)  # scale
    return tris, [curvature_colour(v, scale) for v in vals], scale  # colours


def curvature_at(shape, point: tuple[float, float, float]) -> dict:  # curvature of the face nearest to a point: principal, mean, Gaussian (exact, at the nearest surface point)
    from OCP.BRep import BRep_Tool  # surface
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf  # projection
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    best = None  # nearest face
    for face in _faces(shape):  # each face
        surf = _s(BRep_Tool, "Surface")(face)  # surface
        proj = GeomAPI_ProjectPointOnSurf(gp_Pnt(*point), surf)  # nearest point
        if proj.NbPoints() and (best is None or proj.LowerDistance() < best[0]):  # nearer
            u, v = proj.LowerDistanceParameters()  # parameters
            best = (proj.LowerDistance(), surf, u, v, -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0)  # keep
    if best is None:  # nothing
        raise FeatureError("No surface near that point")  # clear error
    vals = _vertex_values(best[1], best[2], best[3], best[4])  # evaluate
    if vals is None or vals[0] is None:  # undefined
        raise FeatureError("Curvature is undefined at that point (pole or sharp fold)")  # clear error
    return {"k_min": vals[0], "k_max": vals[1], "mean": vals[2], "gaussian": vals[3], "distance": best[0]}  # numbers
