"""Surface fixes of wave 3: Coons patch from straight and curved boundary edges, tangent (G1) boundary fill measured along the shared edge, and extending trimmed faces. Every number is checked against a hand calculation."""  # purpose

import math

import pytest

pytest.importorskip("OCP")  # engine missing: skip

from OCP.BRep import BRep_Tool  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Curve  # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeVertex  # noqa: E402
from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere  # noqa: E402
from OCP.GC import GC_MakeArcOfCircle  # noqa: E402
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf  # noqa: E402
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # noqa: E402

from axiom.engines import surfaces as srf  # noqa: E402
from axiom.engines.features import Feature, FeatureError, _edges, _faces, bbox, build  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402


def line(a, b):  # straight edge
    return BRepBuilderAPI_MakeEdge(gp_Pnt(*a), gp_Pnt(*b)).Edge()


def dist_to_edges(p, edges) -> float:  # smallest distance from a point to any of the edges
    v = BRepBuilderAPI_MakeVertex(p).Vertex()
    return min(BRepExtrema_DistShapeShape(v, e).Value() for e in edges)


# ---- 1. Coons patch ----------------------------------------------------------------------------
def test_coons_of_four_straight_edges_is_the_bilinear_patch():
    a, b, c, d = (0, 0, 0), (10, 0, 0), (10, 10, 5), (0, 10, 0)  # a skew quadrilateral
    face = srf._coons([line(a, b), line(b, c), line(c, d), line(d, a)])  # straight edges are degree 1: the kernel used to refuse the Coons style for them
    surf = BRep_Tool.Surface_s(face)
    u0, u1, v0, v1 = surf.Bounds()
    mid = surf.Value(0.5 * (u0 + u1), 0.5 * (v0 + v1))
    assert (mid.X(), mid.Y(), mid.Z()) == pytest.approx((5.0, 5.0, 1.25), abs=1e-9)  # mean of the four corners: (0 + 0 + 5 + 0) / 4
    # the patch is z = x*y/20 (bilinear through the corners); area = integral of sqrt(1 + (y/20)^2 + (x/20)^2) over 10 x 10, midpoint rule with 400 x 400 cells
    n, h, total = 400, 10.0 / 400, 0.0
    for i in range(n):
        for j in range(n):
            x, y = (i + 0.5) * h, (j + 0.5) * h
            total += math.sqrt(1 + (y / 20) ** 2 + (x / 20) ** 2) * h * h
    assert srf.area(face) == pytest.approx(total, rel=1e-5)


def test_coons_patch_passes_through_a_curved_boundary_within_1e6():
    a, b, c, d = (0, 0, 0), (10, 0, 2), (10, 10, 0), (0, 10, 1)
    arc = BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(gp_Pnt(*a), gp_Pnt(5, -1.5, 1.5), gp_Pnt(*b)).Value()).Edge()  # bulging edge
    edges = [arc, line(b, c), line(c, d), line(d, a)]
    face = srf._coons(edges)
    surf = BRep_Tool.Surface_s(face)
    u0, u1, v0, v1 = surf.Bounds()
    worst = 0.0
    for k in range(51):  # the four boundary iso-curves of the patch lie on the four edges
        t = k / 50
        for u, v in ((u0 + (u1 - u0) * t, v0), (u0 + (u1 - u0) * t, v1), (u0, v0 + (v1 - v0) * t), (u1, v0 + (v1 - v0) * t)):
            worst = max(worst, dist_to_edges(surf.Value(u, v), edges))
    assert worst < 1e-6
    for e in edges:  # and every edge lies on the patch
        ad = BRepAdaptor_Curve(e)
        f, l = ad.FirstParameter(), ad.LastParameter()
        for k in range(21):
            pr = GeomAPI_ProjectPointOnSurf(ad.Value(f + (l - f) * k / 20), surf)
            assert pr.LowerDistance() < 1e-6


def test_coons_reports_edges_that_do_not_meet():
    with pytest.raises(FeatureError):
        srf._coons([line((0, 0, 0), (10, 0, 0)), line((10, 0, 0), (10, 10, 0)), line((10, 10, 0), (0, 10, 0)), line((5, 5, 5), (0, 0, 0))])


# ---- 2. tangent (G1) boundary fill ---------------------------------------------------------------------------
def sphere_cap(lat_deg=30.0, r=10.0):  # spherical cap above a latitude, and its rim edge
    cap = _faces(BRepPrimAPI_MakeSphere(r, math.radians(lat_deg), math.radians(90)).Shape())[0]
    rim = max(_edges(cap), key=srf._edge_length)  # the circle at the latitude (longest edge)
    return cap, rim


def test_g0_fill_of_a_cap_rim_is_flat_and_kinks_by_the_hand_calculated_angle():
    cap, rim = sphere_cap(30.0)  # rim at z = 10 sin 30 = 5, radius 10 cos 30 = 8.660
    flat = srf.boundary_surface(srf.free_wires(cap), "fill", "G0")
    assert srf.area(flat) == pytest.approx(math.pi * 75.0, rel=1e-4)  # flat disc, pi r^2 = pi * 75
    # the sphere normal at the rim makes acos(z / R) = acos(0.5) = 60 degrees with the disc's normal (vertical)
    assert srf.tangent_angle(cap, flat, rim) == pytest.approx(60.0, abs=0.01)


def test_g1_fill_is_tangent_to_the_cap_along_the_shared_edge():
    cap, rim = sphere_cap(30.0)
    patch = srf.boundary_surface(srf.free_wires(cap), "fill", "G1", [cap])
    assert srf.LAST_FILL["g1_edges"] == 1 and srf.LAST_FILL["g0_edges"] == 0
    assert srf.tangent_angle(cap, patch, rim) < 0.05  # measured tangent angle along the rim, degrees (G0 gives 60)


def test_g1_fill_through_the_feature_history_and_hole_filling():
    cap, rim = sphere_cap(45.0)
    filled = srf.fill_holes(cap, "auto", 0.01, "G1")  # holes of a body: each patch is tangent to the body's own faces
    faces = _faces(filled)
    assert len(faces) == 2  # cap and patch (the sphere seam counts as an open edge for the sewing check, so closure is not asserted here)
    shared = [e for e in _edges(filled) if abs(srf._edge_length(e) - 2 * math.pi * 10 * math.cos(math.radians(45))) < 1e-3]
    assert shared and srf.tangent_angle(faces[0], faces[1], shared[0]) < 0.05
    flat = srf.fill_holes(cap, "auto", 0.01, "G0")  # the old behaviour: flat disc, a kink of acos(sin 45) = 45 degrees
    fa = _faces(flat)
    rim_flat = [e for e in _edges(flat) if abs(srf._edge_length(e) - 2 * math.pi * 10 * math.cos(math.radians(45))) < 1e-3][0]
    assert srf.tangent_angle(fa[0], fa[1], rim_flat) == pytest.approx(45.0, abs=0.01)


def sk(*ents):
    s = Sketch()
    for e in ents:
        s.add(*e)
    return s.to_dict()


def test_boundary_surface_feature_g1_needs_a_neighbour_and_refuses_a_right_angle():
    c = sk(("circle", 0, 0, 5))
    tube = Feature("surf_extrude", "Tube", dict(sketch=c, depth=10, z0=0))
    with pytest.raises(FeatureError, match="perpendicular"):  # a cylinder meets the end plane at 90 degrees
        build([tube, Feature("surf_boundary", "Cap", dict(sketch=c, z0=10, style="fill", continuity="G1", neighbour="Tube"))])
    with pytest.raises(FeatureError, match="Match tangent"):
        build([tube, Feature("surf_boundary", "Cap", dict(sketch=c, z0=10, style="fill", continuity="G1", neighbour="(none)"))])
    r = build([tube, Feature("surf_boundary", "Cap", dict(sketch=c, z0=10, style="fill", continuity="G0", neighbour="Tube"))])
    assert r is not None  # G0 still works


# ---- 3. extend a trimmed face --------------------------------------------------------------------------------
def test_extend_trimmed_plane_by_hand_checked_area():
    base = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 0, 10, 0, 10).Face()
    trimmed = srf.trim_by_plane(base, (6, 0, 0), (1, 0, 0), "positive")  # x in 6..10
    assert srf.area(trimmed) == pytest.approx(40.0, rel=1e-9)
    ext = srf.extend_surface(trimmed, 3.0, "u0")  # grow the trimmed edge at x = 6 back to x = 3
    assert srf.area(ext) == pytest.approx(7 * 10.0, rel=1e-9)
    assert bbox(ext)[0] == pytest.approx(3.0, abs=1e-6) and bbox(ext)[3] == pytest.approx(10.0, abs=1e-6)
    every = srf.extend_surface(trimmed, 3.0, "all")  # 10 + 3 on each side in y, 4 + 6 in x
    assert srf.area(every) == pytest.approx((4 + 6) * (10 + 6), rel=1e-9)


def test_extend_trimmed_cylinder_by_hand_checked_area():
    wall = [f for f in _faces(BRepPrimAPI_MakeCylinder(5, 20).Shape()) if abs(srf.area(f) - 2 * math.pi * 5 * 20) < 1e-6][0]
    trimmed = srf.trim_by_plane(wall, (0, 0, 12), (0, 0, 1), "negative")  # wall up to z = 12
    assert srf.area(trimmed) == pytest.approx(2 * math.pi * 5 * 12, rel=1e-9)
    ext = srf.extend_surface(trimmed, 3.0, "v1")  # top edge moves from z = 12 to z = 15
    assert srf.area(ext) == pytest.approx(2 * math.pi * 5 * 15, rel=1e-9)
    assert bbox(ext)[5] == pytest.approx(15.0, abs=1e-6)
