"""Cylinders in triangle meshes: fit an axis and a circle to patches of smoothly joined facets, and rebuild the holes and bosses of a closed mesh as true cylinders so feature recognition (engines/interop_recognize.py) sees them. Plain Python, no numpy."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records

LIMITS = ("A cylinder is found when a patch of facets joined at small angles has normals square to one axis and its corners lie on one circle (default tolerance 0.2 % of the radius). "
          "Patches that are not round (free-form, cones, spheres) are ignored; a flat wall that runs tangent into an arc is split off by refitting. "
          "Conversion only replaces FULL cylinders (holes and pins) of a closed mesh that already becomes a solid; part-round walls (fillets) stay facets. "
          "The new cylinder passes through the mesh corners, so it is a little larger than the facets (about 0.1 % of the diameter for 64 facets); a mesh with very few facets per circle is a coarse estimate of the real part.")  # honest limits


def _dot(a, b) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # number


def _sub(a, b):  # difference
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # tuple


def _cross(a, b):  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # tuple


def _unit(a):  # unit vector (zero stays zero)
    n = math.sqrt(_dot(a, a))  # length
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-300 else (0.0, 0.0, 0.0)  # unit


def _eigen_sym3(m):  # eigenvalues (ascending) and unit eigenvectors of a symmetric 3x3 matrix by Jacobi rotations
    a = [list(r) for r in m]  # work copy
    v = [[1.0 if i == j else 0.0 for j in range(3)] for i in range(3)]  # eigenvectors as columns
    for _ in range(60):  # sweeps
        off = abs(a[0][1]) + abs(a[0][2]) + abs(a[1][2])  # off-diagonal size
        if off < 1e-15:  # diagonal
            break  # done
        for p, q in ((0, 1), (0, 2), (1, 2)):  # each pair
            if abs(a[p][q]) < 1e-18:  # already zero
                continue  # next
            theta = (a[q][q] - a[p][p]) / (2 * a[p][q])  # rotation angle
            t = (1.0 if theta >= 0 else -1.0) / (abs(theta) + math.sqrt(theta * theta + 1))  # tangent
            c = 1 / math.sqrt(t * t + 1)  # cosine
            s = t * c  # sine
            for k in range(3):  # rotate columns
                akp, akq = a[k][p], a[k][q]  # old
                a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq  # new
            for k in range(3):  # rotate rows
                apk, aqk = a[p][k], a[q][k]  # old
                a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk  # new
            for k in range(3):  # eigenvectors
                vkp, vkq = v[k][p], v[k][q]  # old
                v[k][p], v[k][q] = c * vkp - s * vkq, s * vkp + c * vkq  # new
    order = sorted(range(3), key=lambda i: a[i][i])  # ascending
    return [a[i][i] for i in order], [(v[0][i], v[1][i], v[2][i]) for i in order]  # values and vectors


def _fit_circle(pts):  # (cx, cy, r) least-squares circle through 2D points (Kasa), or None when the points are collinear
    n = len(pts)  # count
    if n < 3:  # not enough
        return None  # none
    mx = sum(p[0] for p in pts) / n  # centre of the points
    my = sum(p[1] for p in pts) / n  # centre of the points
    suu = suv = svv = suuu = svvv = suvv = svuu = 0.0  # sums of centred products
    for x, y in pts:  # each
        u, v = x - mx, y - my  # centred
        suu += u * u
        suv += u * v
        svv += v * v
        suuu += u ** 3
        svvv += v ** 3
        suvv += u * v * v
        svuu += v * u * u
    det = suu * svv - suv * suv  # system determinant
    if abs(det) < 1e-18:  # collinear
        return None  # none
    b1, b2 = 0.5 * (suuu + suvv), 0.5 * (svvv + svuu)  # right-hand side
    uc = (b1 * svv - b2 * suv) / det  # centre, centred coordinates
    vc = (b2 * suu - b1 * suv) / det  # centre, centred coordinates
    r = math.sqrt(uc * uc + vc * vc + (suu + svv) / n)  # radius
    return mx + uc, my + vc, r  # circle


@dataclass  # plain record
class MeshCylinder:  # one cylinder found in a mesh
    axis: tuple  # unit direction
    centre: tuple  # point on the axis at the low end (axial position lo)
    radius: float  # mm
    lo: float  # axial position of the low end (along axis, from the origin)
    hi: float  # axial position of the high end
    span_deg: float  # angle covered by facets
    full: bool  # whole circle (a hole or pin)
    concave: bool  # material outside the cylinder (a hole)
    triangles: int  # facets used
    rms: float  # mean deviation of the corners from the circle, mm
    tri_ids: list = field(default_factory=list)  # triangle numbers in the welded mesh
    ring_lo: list = field(default_factory=list)  # corners at the low end, ordered round the axis (full cylinders)

    @property
    def length(self) -> float:  # axial length
        return self.hi - self.lo  # mm

    def label(self) -> str:  # text for panels and reports
        kind = ("hole" if self.concave else "pin") if self.full else ("inside round wall" if self.concave else "outside round wall")  # what it is
        return f"{kind} Ø{2 * self.radius:.4g} x {self.length:.4g} mm ({self.triangles} facets, {self.span_deg:.0f}°)"  # text


def detect_cylinders(tris: list, tol_rel: float = 2e-3, min_tris: int = 8, max_dihedral_deg: float = 45.0) -> list[MeshCylinder]:  # cylinders in a triangle mesh
    from .interop import weld_mesh  # shared welding
    verts, idx = weld_mesh(tris, 1e-5)  # shared corners
    n_t = len(idx)  # triangles
    if n_t < min_tris:  # too small
        return []  # none
    normals, areas = [], []  # per triangle
    for a, b, c in idx:  # each
        n = _cross(_sub(verts[b], verts[a]), _sub(verts[c], verts[a]))  # raw normal (twice the area)
        ln = math.sqrt(_dot(n, n))  # length
        normals.append((n[0] / ln, n[1] / ln, n[2] / ln) if ln > 1e-300 else (0.0, 0.0, 0.0))  # unit
        areas.append(ln / 2)  # area
    users: dict = {}  # undirected edge -> triangles
    for ti, (a, b, c) in enumerate(idx):  # each
        for u, v in ((a, b), (b, c), (c, a)):  # its edges
            users.setdefault((min(u, v), max(u, v)), []).append(ti)  # register
    cos_max = math.cos(math.radians(max_dihedral_deg))  # smooth-edge limit
    parent = list(range(n_t))  # union-find

    def find(i: int) -> int:  # root with path halving
        while parent[i] != i:  # climb
            parent[i] = parent[parent[i]]  # shorten
            i = parent[i]  # up
        return i  # root
    for tl in users.values():  # each edge
        if len(tl) == 2 and _dot(normals[tl[0]], normals[tl[1]]) >= cos_max:  # smooth or flat join
            parent[find(tl[0])] = find(tl[1])  # same patch
    patches: dict = {}  # root -> triangles
    for ti in range(n_t):  # each
        patches.setdefault(find(ti), []).append(ti)  # group
    out: list[MeshCylinder] = []  # result
    for tl in patches.values():  # each patch
        if len(tl) >= min_tris:  # big enough
            out += _fit_patch(verts, idx, normals, tl, tol_rel, min_tris)  # cylinders in it
    return sorted(out, key=lambda c: -c.triangles)  # biggest first


def _fit_patch(verts, idx, normals, tl: list, tol_rel: float, min_tris: int) -> list[MeshCylinder]:  # cylinder (or none) from one patch of smoothly joined facets
    cov = [[0.0] * 3 for _ in range(3)]  # covariance of the normals
    for ti in tl:  # each
        n = normals[ti]  # unit normal
        for i in range(3):  # rows
            for j in range(3):  # columns
                cov[i][j] += n[i] * n[j]  # accumulate
    vals, vecs = _eigen_sym3(cov)  # ascending
    total = sum(vals) or 1.0  # trace
    if vals[0] / total > 1e-3 or vals[1] / total < 0.05:  # normals not square to one axis, or all parallel (a flat patch)
        return []  # not a cylinder
    axis = _unit(vecs[0])  # the axis
    ref = (1.0, 0.0, 0.0) if abs(axis[0]) < 0.9 else (0.0, 1.0, 0.0)  # helper
    ex = _unit(_cross(axis, ref))  # first in-plane direction
    ey = _cross(axis, ex)  # second in-plane direction
    frame = (axis, ex, ey)  # axis and the two in-plane directions
    whole = _cylinder_from(verts, idx, normals, list(tl), frame, tol_rel, min_tris)  # the usual case: the patch is one cylinder
    if whole is not None:  # fits
        return [whole]  # done
    out: list[MeshCylinder] = []  # several round walls in one patch (a slot: two arcs joined by flat walls)
    rest = list(tl)  # triangles not yet explained
    rng = _Lcg(12345)  # fixed seed: same result every run
    for _ in range(8):  # a few arcs at most
        if len(rest) < min_tris:  # nothing left worth fitting
            break  # stop
        ids = sorted({i for ti in rest for i in idx[ti]})  # corners
        pts = {i: (_dot(verts[i], ex), _dot(verts[i], ey)) for i in ids}  # projected
        best, best_n = None, 0  # best circle and its support
        for _try in range(250):  # random triples
            tri3 = [ids[rng.below(len(ids))] for _k in range(3)]  # three corners
            c = _fit_circle([pts[i] for i in tri3])  # circle through them
            if c is None or c[2] < 1e-6:  # degenerate
                continue  # next
            tol = tol_rel * c[2] + 1e-6  # allowed deviation
            n = sum(1 for i in ids if abs(math.hypot(pts[i][0] - c[0], pts[i][1] - c[1]) - c[2]) <= tol)  # corners on it
            if n > best_n:  # better
                best, best_n = c, n  # keep
        if best is None or best_n < 6:  # no circle with enough corners
            break  # stop
        tol = tol_rel * best[2] + 1e-6  # allowed deviation
        inl = [ti for ti in rest if all(abs(math.hypot(pts[i][0] - best[0], pts[i][1] - best[1]) - best[2]) <= tol for i in idx[ti])]  # triangles entirely on it
        cyl = _cylinder_from(verts, idx, normals, inl, frame, tol_rel, max(4, min_tris // 2)) if len(inl) >= 4 else None  # as a record
        if cyl is None:  # not usable
            break  # stop
        out.append(cyl)  # keep
        used = set(inl)  # explained
        rest = [ti for ti in rest if ti not in used]  # remove them
    return out  # arcs found


class _Lcg:  # tiny repeatable random numbers
    def __init__(self, seed: int) -> None:  # start
        self.s = seed  # state

    def below(self, n: int) -> int:  # integer in [0, n)
        self.s = (self.s * 1103515245 + 12345) % 2147483648  # next state
        return (self.s >> 8) % n  # number


def _cylinder_from(verts, idx, normals, tl: list, frame, tol_rel: float, min_tris: int):  # MeshCylinder when all these triangles lie on one cylinder with the given axis, else None
    axis, ex, ey = frame  # axis and in-plane directions
    keep = list(tl)  # triangles in the fit
    circle = None  # (cx, cy, r)
    for _ in range(3):  # refit without a few stray facets
        ids = sorted({i for ti in keep for i in idx[ti]})  # corners used
        pts = [(_dot(verts[i], ex), _dot(verts[i], ey)) for i in ids]  # projected
        circle = _fit_circle(pts)  # fit
        if circle is None or circle[2] < 1e-6:  # degenerate
            return None  # none
        cx, cy, r = circle  # parts
        dev = {i: abs(math.hypot(p[0] - cx, p[1] - cy) - r) for i, p in zip(ids, pts)}  # corner deviations
        bad = {i for i, d in dev.items() if d > tol_rel * r + 1e-6}  # off the circle
        if not bad:  # all on it
            break  # done
        kept = [ti for ti in keep if not any(i in bad for i in idx[ti])]  # triangles with all corners on the circle
        if len(kept) < 0.9 * len(keep) or len(kept) < min_tris:  # more than a few strays: the patch is not one cylinder
            return None  # not one cylinder
        keep = kept  # refit
    else:  # never settled
        return None  # give up
    if len(keep) < min_tris:  # too small
        return None  # none
    ids = sorted({i for ti in keep for i in idx[ti]})  # final corners
    pts = [(_dot(verts[i], ex), _dot(verts[i], ey)) for i in ids]  # projected
    cx, cy, r = circle  # circle
    rms = math.sqrt(sum((math.hypot(p[0] - cx, p[1] - cy) - r) ** 2 for p in pts) / len(pts))  # deviation
    if rms > tol_rel * r + 1e-6:  # not on the circle
        return None  # no
    angles = sorted(math.atan2(p[1] - cy, p[0] - cx) for p in pts)  # corner angles
    if len(angles) < 3:  # too few
        return None  # none
    gaps = [(angles[(k + 1) % len(angles)] - angles[k]) % (2 * math.pi) for k in range(len(angles))]  # gaps between neighbours
    biggest = max(gaps)  # largest gap
    typical = sorted(gaps)[len(gaps) // 2] or 1e-9  # median gap
    full = biggest < 1.7 * typical + 1e-9 and typical < math.radians(60) and len(set(round(a, 4) for a in angles)) >= 6  # an even ring all the way round
    span = 360.0 if full else math.degrees(2 * math.pi - biggest)  # angle covered
    axial = [_dot(verts[i], axis) for i in ids]  # positions along the axis
    lo, hi = min(axial), max(axial)  # ends
    if hi - lo < 1e-6:  # flat ring: a disc, not a cylinder
        return None  # none
    c3 = tuple(cx * ex[k] + cy * ey[k] + lo * axis[k] for k in range(3))  # point on the axis at the low end
    vote = 0.0  # sum of normal . radial direction
    for ti in keep:  # each facet
        d = _sub(_centroid(verts, idx[ti]), c3)  # from the axis point
        t = _dot(d, axis)  # axial part
        radial = (d[0] - t * axis[0], d[1] - t * axis[1], d[2] - t * axis[2])  # sideways part
        vote += _dot(normals[ti], radial)  # positive when the facet faces away from the axis
    concave = vote < 0  # normals point to the axis: a hole wall
    ring = []  # corners at the low end, ordered round the axis
    if full:  # holes and pins need the ring
        tol = max(1e-5, 1e-4 * (hi - lo))  # same level
        at_lo = [(math.atan2(p[1] - cy, p[0] - cx), i) for i, p in zip(ids, pts) if abs(_dot(verts[i], axis) - lo) < tol]  # corners at the low end
        ring = [verts[i] for _a, i in sorted(at_lo)]  # in angle order
    return MeshCylinder(axis, c3, r, lo, hi, span, full, concave, len(keep), rms, keep, ring)  # result


def _centroid(verts, tri) -> tuple:  # centre of a triangle
    a, b, c = (verts[i] for i in tri)  # corners
    return ((a[0] + b[0] + c[0]) / 3, (a[1] + b[1] + c[1]) / 3, (a[2] + b[2] + c[2]) / 3)  # point


def mesh_to_solid_with_cylinders(tris: list, tol_rel: float = 2e-3):  # (solid or None, note, [MeshCylinder found], [converted]): the closed mesh as a solid whose holes and pins are true cylinders
    from . import interop as io  # mesh solid and helpers
    from .features import _cut, _fuse, volume  # booleans and volume
    solid, reason = io.mesh_to_solid(tris)  # facet solid first
    if solid is None:  # not a closed mesh or too curved
        return None, reason, [], []  # report
    cyls = detect_cylinders(tris, tol_rel)  # what is round
    done: list = []  # converted
    for c in cyls:  # each
        if not c.full or len(c.ring_lo) < 6:  # only whole circles
            continue  # next
        try:  # a failed boolean leaves the solid as it was
            new = _replace_with_cylinder(solid, c, io, _cut, _fuse, volume)  # rebuilt
        except Exception:  # kernel refused
            new = None  # keep the facets
        if new is not None:  # worked
            solid = new  # use it
            done.append(c)  # report
    note = f"{len(cyls)} cylinder(s) found in the mesh, {len(done)} rebuilt as true cylinders" + (": " + "; ".join(c.label() for c in done) if done else "") + ". " + LIMITS  # text
    return solid, note, cyls, done  # result


def _replace_with_cylinder(solid, c: MeshCylinder, io, _cut, _fuse, volume):  # swap the facet polygon prism of a hole or pin for an exact cylinder; None when the volume does not move as expected
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism  # primitives
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merge seams
    from OCP.TopAbs import TopAbs_OUT  # state
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec  # geometry
    mp = BRepBuilderAPI_MakePolygon()  # ring at the low end
    for p in c.ring_lo:  # each corner
        mp.Add(gp_Pnt(*p))  # point
    mp.Close()  # close
    h = c.length  # axial length
    prism = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(mp.Wire(), True).Face(), gp_Vec(*(h * x for x in c.axis))).Shape()  # the facet cavity or pin
    pv = abs(volume(prism))  # its volume
    hi_pt = tuple(c.centre[k] + c.axis[k] * h for k in range(3))  # centre of the high end

    def merged(shape):  # seams between coplanar faces removed
        u = ShapeUpgrade_UnifySameDomain(shape, True, True, True)  # merger
        u.Build()  # run
        return u.Shape()  # result

    def outside(p, shape) -> bool:  # point is outside the material
        return BRepClass3d_SolidClassifier(shape, gp_Pnt(*p), 1e-9).State() == TopAbs_OUT  # state
    probe = 0.01 * c.radius + 1e-4  # a little beyond each end
    v0 = volume(solid)  # before
    if c.concave:  # a hole: fill the facet cavity, then drill the true one
        filled = merged(_fuse(solid, prism))  # solid again
        if abs(volume(filled) - v0 - pv) > 1e-6 * max(1.0, v0):  # the cavity was not the prism
            return None  # leave it
        e_lo = 0.5 if outside(tuple(c.centre[k] - c.axis[k] * probe for k in range(3)), filled) else 0.0  # open end: cut through
        e_hi = 0.5 if outside(tuple(hi_pt[k] + c.axis[k] * probe for k in range(3)), filled) else 0.0  # open end: cut through
        start = tuple(c.centre[k] - c.axis[k] * e_lo for k in range(3))  # cutter start
        cutter = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*start), gp_Dir(*c.axis)), c.radius, h + e_lo + e_hi).Shape()  # exact cylinder
        out = merged(_cut(filled, cutter))  # drilled
        expect = v0 + pv - math.pi * c.radius ** 2 * h  # volume if only the cavity changes shape
    else:  # a pin: take off the facet prism, then fit the true cylinder
        bare = merged(_cut(solid, _longer(prism, c, outside, solid, probe, hi_pt)))  # base only
        if abs(v0 - volume(bare) - pv) > 1e-6 * max(1.0, v0):  # the pin was not the prism
            return None  # leave it
        pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*c.centre), gp_Dir(*c.axis)), c.radius, h).Shape()  # exact cylinder
        out = merged(_fuse(bare, pin))  # pin back
        expect = v0 - pv + math.pi * c.radius ** 2 * h  # volume if only the pin changes shape
    if abs(volume(out) - expect) > 1e-4 * max(1.0, expect):  # not what the arithmetic says
        return None  # leave it
    return out  # new solid


def _longer(prism, c: MeshCylinder, outside, solid, probe: float, hi_pt):  # the pin prism, made a little longer at a free end so the cut leaves no sliver
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    e_lo = 0.5 if outside(tuple(c.centre[k] - c.axis[k] * probe for k in range(3)), solid) else 0.0  # free low end
    e_hi = 0.5 if outside(tuple(hi_pt[k] + c.axis[k] * probe for k in range(3)), solid) else 0.0  # free high end
    if not e_lo and not e_hi:  # both ends are fixed or on a face
        return prism  # as is
    mp = BRepBuilderAPI_MakePolygon()  # ring moved to the new start
    for p in c.ring_lo:  # each corner
        mp.Add(gp_Pnt(*(p[k] - c.axis[k] * e_lo for k in range(3))))  # moved point
    mp.Close()  # close
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(mp.Wire(), True).Face(), gp_Vec(*((c.length + e_lo + e_hi) * x for x in c.axis))).Shape()  # longer prism
