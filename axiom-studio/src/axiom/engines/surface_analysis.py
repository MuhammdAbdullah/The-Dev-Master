"""Surface quality analysis for surfaces and solids: curvature display (per-vertex principal, mean and Gaussian curvature from OpenCASCADE, mapped to colours) and zebra stripes (stripes of a reflected direction, to judge how smoothly faces join). The colour maps are plain Python so they can be tested without the kernel.

Sign convention: curvature is positive where the surface bulges towards the viewer on the outside of a solid (a ball or a cylinder seen from outside has positive curvature) and negative on hollows. For an open surface the sign follows the face orientation, so a flipped face flips the sign; the magnitude is always right. The viewport paints one colour per triangle (the mean of its three vertex values) with no lighting, which is coarser than a per-pixel display."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # maths
from dataclasses import dataclass, field  # records

from .features import FeatureError, _faces, _s  # shared helpers

LIMITS = ("Curvature is evaluated at the mesh vertices of the displayed triangulation (deflection 0.2 mm by default) from the exact surface, so values are exact at vertices and interpolated flat per triangle in the viewport. "
          "At sphere poles and other regular points where the parametrisation collapses the kernel has no curvature: the value is the limit, found by evaluating a hair away from the point on four sides, and it is shown like any other vertex. "
          "Where that limit grows without bound (a cone tip, a fold) the point is a true singularity and is shown magenta; grey means the kernel gave no value and no limit could be found. "
          "Zebra stripes are a direction test with a fixed view direction, not a lit reflection. Draft analysis uses the normal of the mesh vertices against one pull direction; it does not know where the parting line is.")  # honest limits
MODES = ("off", "mean", "gaussian", "max", "min", "zebra", "draft")  # analysis modes
GREY = "#8C93A0"  # vertices without curvature
SINGULAR = "#C233C2"  # true singularities (cone tips, folds): the curvature has no finite limit
LIMIT_EPS = 1e-4  # how far from a collapsed point the limit is sampled, as a fraction of the face's parameter range
SINGULAR_RATIO = 1.5  # the limit is infinite when the curvature a hair away is this much larger than twice as far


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
    singular: list = field(default_factory=list)  # per triangle (a, b, c): True where the curvature has no finite limit (cone tip, fold)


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
    h, gauss = s * sl.MeanCurvature(), sl.GaussianCurvature()  # mean and Gaussian curvature (the kernel's own Min/Max are unreliable next to a pole, where they can come back as 0 while the Gaussian value is right)
    disc = math.sqrt(max(h * h - gauss, 0.0))  # k = H +- sqrt(H^2 - K)
    return (h - disc, h + disc, h, gauss, normal)  # values


def _limit_values(surf, u: float, v: float, flip: float, e: tuple[float, float]):  # curvature at a point where the kernel has none, from the limit: ('limit', values) or ('singular', None) or ('none', None)
    centre = surf.Value(u, v)  # the point itself
    def ring(k):  # four points at distance k * e in parameter, keeping those that really move away from the point (at a pole one parameter direction does not move)
        pts = [(u + k * e[0] * c, v + k * e[1] * s) for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1))]  # candidates
        moved = [centre.Distance(surf.Value(a, b)) for a, b in pts]  # distances travelled
        top = max(moved) or 1.0  # largest
        return [q for q, m in zip(pts, moved) if m > 0.5 * top]  # those that moved
    near = [x for x in (_vertex_values(surf, a, b, flip) for a, b in ring(1.0)) if x is not None and x[0] is not None]  # a hair away
    far = [x for x in (_vertex_values(surf, a, b, flip) for a, b in ring(2.0)) if x is not None and x[0] is not None]  # twice as far
    from OCP.GeomLProp import GeomLProp_SLProps  # normal
    mid = GeomLProp_SLProps(surf, u, v, 1, 1e-9)  # the point itself
    if mid.IsNormalDefined():  # a reference side: points across a pole have the normal flipped
        n0 = mid.Normal()  # reference normal
        ref = (flip * n0.X(), flip * n0.Y(), flip * n0.Z())  # as the face is oriented
    else:  # no normal here: take the first neighbour's side
        ref = near[0][4] if near else None  # reference
    if ref is not None:  # keep one side only
        near = [x for x in near if sum(a * b for a, b in zip(x[4], ref)) > 0]  # same side
        far = [x for x in far if sum(a * b for a, b in zip(x[4], ref)) > 0]  # same side
    if not near:  # nothing usable
        return "none", None  # no limit
    size = lambda xs: sum(max(abs(x[0]), abs(x[1])) for x in xs) / len(xs)  # mean largest principal curvature
    k1, k2 = size(near), (size(far) if far else size(near))  # near and far
    if k2 > 1e-12 and k1 / k2 > SINGULAR_RATIO:  # grows towards the point: cone tip, fold
        return "singular", None  # true singularity
    spread = max(abs(x[3] - near[0][3]) for x in near)  # the four sides must agree on the Gaussian curvature
    if spread > 0.25 * max(abs(x[3]) for x in near) + 1e-9:  # they disagree: one-sided, not a regular point
        return "singular", None  # true singularity
    n = len(near)  # count
    mean = lambda i: sum(x[i] for x in near) / n  # average over the four sides
    nrm = near[0][4]  # normal
    return "limit", (mean(0), mean(1), mean(2), mean(3), nrm)  # the limit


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
        from OCP.BRepTools import BRepTools  # parameter range
        u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(face)  # range of the face
        eps = (LIMIT_EPS * max(u1 - u0, 1e-9), LIMIT_EPS * max(v1 - v0, 1e-9))  # distance for limits
        vals = []  # per node
        sing = []  # per node: no finite limit
        pts = []  # per node
        for k in range(1, tri.NbNodes() + 1):  # each node
            q = tri.Node(k).Transformed(trsf)  # position
            pts.append((q.X(), q.Y(), q.Z()))  # keep
            uv = tri.UVNode(k) if tri.HasUVNodes() else None  # parameters
            val = _vertex_values(surf, uv.X(), uv.Y(), flip) if uv is not None else None  # evaluate
            bad = False  # true singularity
            if uv is not None and (val is None or val[0] is None):  # pole or fold: use the limit
                kind, lim = _limit_values(surf, uv.X(), uv.Y(), flip, eps)  # look around it
                bad = kind == "singular"  # no finite limit
                if lim is not None:  # found
                    val = lim  # use it
            vals.append(val)  # keep
            sing.append(bad)  # keep
        ff = FaceField(fi)  # record
        for k in range(1, tri.NbTriangles() + 1):  # each triangle
            a, b, c = (tri.Triangle(k).Value(j) - 1 for j in (1, 2, 3))  # node numbers
            if reversed_face:  # keep the outward winding
                b, c = c, b  # swap
            ff.triangles.append((pts[a], pts[b], pts[c]))  # corners
            for key, i in (("k_min", 0), ("k_max", 1), ("mean", 2), ("gauss", 3)):  # each quantity
                getattr(ff, key).append(tuple((vals[n][i] if vals[n] is not None else None) for n in (a, b, c)))  # values
            ff.singular.append(tuple(sing[n] for n in (a, b, c)))  # singular corners
            ff.normals.append(tuple((vals[n][4] if vals[n] is not None else (0.0, 0.0, 1.0)) for n in (a, b, c)))  # normals
        out.append(ff)  # keep
    return out  # fields


def _tri_value(vs) -> float | None:  # mean of the defined corner values (None when none is defined)
    ok = [v for v in vs if v is not None]  # defined
    return sum(ok) / len(ok) if ok else None  # mean


DRAFT_RED, DRAFT_CORE, DRAFT_CAVITY = "#D72828", "#3CBE50", "#2F6FE0"  # draft analysis: needs draft, core side, cavity side


def draft_angle(normal, pull=(0.0, 0.0, 1.0)) -> float:  # signed draft angle in degrees of a face with this outward normal for a pull direction: 90 = facing along the pull, 0 = parallel to it (vertical wall), negative = facing against it
    ln = math.sqrt(sum(a * a for a in normal)) * math.sqrt(sum(b * b for b in pull)) or 1.0  # lengths
    return math.degrees(math.asin(max(-1.0, min(1.0, sum(a * b for a, b in zip(normal, pull)) / ln))))  # asin of the cosine with the pull


def draft_colour(normal, pull=(0.0, 0.0, 1.0), required: float = 1.0) -> str:  # red when the wall leans less than `required` degrees from the pull direction (needs draft or is an undercut limit), green on the side facing the pull (core), blue on the side facing away (cavity)
    a = draft_angle(normal, pull)  # angle
    if abs(a) < required:  # too steep
        return DRAFT_RED  # needs draft
    return DRAFT_CORE if a > 0 else DRAFT_CAVITY  # sides


def legend(mode: str, scale: float = 0.0, required: float = 1.0) -> list[tuple[str, str]]:  # (label, colour) swatches that explain the colours of a mode
    if mode == "zebra":  # stripes
        return [("dark stripe", "#1a1a1a"), ("light stripe", "#f2f2f2")]  # two
    if mode == "draft":  # draft
        return [(f"needs draft (under {required:g} deg)", DRAFT_RED), ("faces the pull (core)", DRAFT_CORE), ("faces away (cavity)", DRAFT_CAVITY)]  # three
    unit = "1/mm²" if mode == "gaussian" else "1/mm"  # unit
    stops = [(-1.0, "most negative"), (-0.5, ""), (0.0, "zero (flat)"), (0.5, ""), (1.0, "most positive")]  # scale positions
    out = []  # swatches
    for f, word in stops:  # each
        out.append((f"{f * scale:+.3g} {unit}" + (f" {word}" if word else ""), curvature_colour(f * scale, scale) if scale > 0 else GREY))  # swatch
    return out + [("true singularity (no finite limit)", SINGULAR), ("no value", GREY)]  # extra


def colour_triangles(fields: list[FaceField], mode: str = "mean", vmax: float | None = None, direction=(0.0, 0.0, 1.0), frequency: float = 8.0, required_draft: float = 1.0) -> tuple[list, list[str], float]:  # (triangles, one colour per triangle, scale used) for a mode: mean, gaussian, max, min, zebra or draft
    if mode not in MODES[1:]:  # unknown
        raise FeatureError(f"Analysis mode must be one of {', '.join(MODES)}")  # clear error
    tris, vals, sing = [], [], []  # flat lists
    for ff in fields:  # each face
        for i, t in enumerate(ff.triangles):  # each triangle
            tris.append(t)  # keep
            sing.append(any(ff.singular[i]) if i < len(ff.singular) else False)  # touches a true singularity
            if mode in ("zebra", "draft"):  # direction tests
                nm = ff.normals[i]  # corner normals
                avg = tuple(sum(n[j] for n in nm) for j in range(3))  # mean direction
                vals.append(avg)  # keep
            else:  # curvature
                vals.append(_tri_value({"mean": ff.mean, "gaussian": ff.gauss, "max": ff.k_max, "min": ff.k_min}[mode][i]))  # value
    if mode == "zebra":  # stripes
        return tris, [zebra_colour(v, direction, frequency) for v in vals], 0.0  # colours
    if mode == "draft":  # undercuts and walls that need draft
        return tris, [draft_colour(v, direction, required_draft) for v in vals], 0.0  # colours
    scale = vmax if vmax is not None else scale_max([v for v, s in zip(vals, sing) if not s])  # scale (singular points do not set it)
    return tris, [SINGULAR if s else curvature_colour(v, scale) for v, s in zip(vals, sing)], scale  # colours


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


# ---- curvature comb on curves --------------------------------------------------------------------
def curve_curvature(edge, t: float) -> tuple[float, tuple, tuple]:  # (curvature in 1/mm, unit principal normal pointing to the centre of curvature, point) of an edge at a parameter; a straight piece gives 0 and a zero normal
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    ad = BRepAdaptor_Curve(edge)  # edge curve
    p, v1, v2 = gp_Pnt(), gp_Vec(), gp_Vec()  # outputs
    ad.D2(t, p, v1, v2)  # point and derivatives
    a, b = (v1.X(), v1.Y(), v1.Z()), (v2.X(), v2.Y(), v2.Z())  # first and second derivative
    sp = math.sqrt(sum(c * c for c in a))  # speed
    if sp < 1e-12:  # stopped
        return 0.0, (0.0, 0.0, 0.0), (p.X(), p.Y(), p.Z())  # nothing
    cross = (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # a x b
    k = math.sqrt(sum(c * c for c in cross)) / sp ** 3  # |a x b| / |a|^3
    tn = tuple(c / sp for c in a)  # unit tangent
    dot = sum(x * y for x, y in zip(b, tn))  # component of the second derivative along the tangent
    perp = tuple(y - dot * x for x, y in zip(tn, b))  # the rest points to the centre
    ln = math.sqrt(sum(c * c for c in perp))  # its length
    n = tuple(c / ln for c in perp) if ln > 1e-12 else (0.0, 0.0, 0.0)  # unit principal normal
    return k, n, (p.X(), p.Y(), p.Z())  # numbers


def curvature_comb(shape, scale: float, samples: int = 48) -> list[dict]:  # comb of every edge of a shape: for each edge the teeth (segments from the curve outwards, away from the centre of curvature, length = scale x curvature, in mm) and the envelope polyline through the tooth tips. Straight edges give zero-length teeth
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from .features import _edges  # edges
    if scale <= 0:  # nonsense
        raise FeatureError("The comb scale must be greater than zero")  # clear error
    out = []  # result
    for ei, e in enumerate(_edges(shape)):  # each edge
        try:  # degenerate edges have no curve
            ad = BRepAdaptor_Curve(e)  # curve
            f, l = ad.FirstParameter(), ad.LastParameter()  # range
            teeth, env, kmax = [], [], 0.0  # data
            for i in range(samples + 1):  # each sample (ends included)
                k, n, p = curve_curvature(e, f + (l - f) * i / samples)  # curvature there
                tip = tuple(p[j] - scale * k * n[j] for j in range(3))  # away from the centre of curvature
                teeth.append((p, tip))  # tooth
                env.append(tip)  # envelope
                kmax = max(kmax, k)  # largest
        except Exception:  # skip degenerate edges
            continue  # next
        out.append({"edge": ei, "teeth": teeth, "envelope": env, "k_max": kmax})  # keep
    return out  # combs


def comb_scale_for(shape, fraction: float = 0.12) -> float:  # comb scale (mm per 1/mm) that makes the longest tooth `fraction` of the part size
    from .features import bbox  # extent
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # box
    size = max(x1 - x0, y1 - y0, z1 - z0) or 1.0  # largest extent
    kmax = max((c["k_max"] for c in curvature_comb(shape, 1.0, 12)), default=0.0)  # largest curvature of any edge
    return fraction * size / kmax if kmax > 1e-12 else 1.0  # scale
