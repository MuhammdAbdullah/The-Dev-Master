"""Curvature display fixes of wave 3: torus Gaussian curvature against the closed formula, sphere poles by limit, cone tip as a true singularity, curvature comb on edges, draft analysis and the legend. Hand calculations in the comments."""  # purpose

import math

import pytest

pytest.importorskip("OCP")  # engine missing: skip

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus  # noqa: E402
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Elips, gp_Pnt  # noqa: E402

from axiom.engines import surface_analysis as san  # noqa: E402
from axiom.engines.features import FeatureError  # noqa: E402


def corners(fields):  # (point, field, triangle index, corner index) of every triangle corner
    for f in fields:
        for ti, tri in enumerate(f.triangles):
            for ci, p in enumerate(tri):
                yield p, f, ti, ci


def test_torus_gaussian_and_mean_curvature_match_the_closed_formulas():
    big_r, small_r = 10.0, 3.0  # ring radius R, tube radius r
    torus = BRepPrimAPI_MakeTorus(big_r, small_r).Shape()
    fields = san.curvature_field(torus, 0.1)
    n, worst_k, worst_h, kmin, kmax = 0, 0.0, 0.0, 1e9, -1e9
    for p, f, ti, ci in corners(fields):
        rho = math.hypot(p[0], p[1])  # distance from the axis = R + r cos v
        cosv = (rho - big_r) / small_r  # cos of the tube angle
        k_expected = cosv / (small_r * (big_r + small_r * cosv))  # K = cos v / (r (R + r cos v)); the brief names the two radii the other way round
        h_expected = (big_r + 2 * small_r * cosv) / (2 * small_r * (big_r + small_r * cosv))  # H = (1/r + cos v / (R + r cos v)) / 2, convex positive
        k, h = f.gauss[ti][ci], f.mean[ti][ci]
        assert k is not None and h is not None  # every vertex has a value
        worst_k, worst_h = max(worst_k, abs(k - k_expected)), max(worst_h, abs(h - h_expected))
        kmin, kmax = min(kmin, k), max(kmax, k)
        n += 1
    assert n > 500 and worst_k < 1e-9 and worst_h < 1e-9
    assert kmax == pytest.approx(1 / (3 * 13), rel=1e-3)  # outer equator: cos v = 1, K = 1 / (3 x 13) = 0.025641
    assert kmin == pytest.approx(-1 / (3 * 7), rel=1e-3)  # inner equator: cos v = -1, K = -1 / (3 x 7) = -0.047619


def test_sphere_poles_use_the_limit_and_are_not_grey_or_singular():
    sph = BRepPrimAPI_MakeSphere(10).Shape()
    fields = san.curvature_field(sph)
    pole_corners = [(p, f, ti, ci) for p, f, ti, ci in corners(fields) if abs(abs(p[2]) - 10.0) < 1e-6]  # the two poles
    assert pole_corners  # the mesh has them
    for _p, f, ti, ci in pole_corners:
        assert f.mean[ti][ci] == pytest.approx(0.1, rel=1e-6) and f.gauss[ti][ci] == pytest.approx(0.01, rel=1e-6)  # 1/r and 1/r^2 by limit
        assert not f.singular[ti][ci]
    _tris, cols, _scale = san.colour_triangles(fields, "mean")
    assert san.GREY not in cols and san.SINGULAR not in cols


def test_cone_tip_is_a_true_singularity_shown_distinctly():
    cone = BRepPrimAPI_MakeCone(5, 0, 12).Shape()  # apex at z = 12
    fields = san.curvature_field(cone)
    tips = [(f, ti, ci) for p, f, ti, ci in corners(fields) if abs(p[2] - 12.0) < 1e-6 and math.hypot(p[0], p[1]) < 1e-6]
    assert tips and all(f.singular[ti][ci] for f, ti, ci in tips)  # the curvature of a cone grows like 1/distance towards the tip
    away = [f.singular[ti][ci] for p, f, ti, ci in corners(fields) if p[2] < 6.0]
    assert not any(away)  # regular elsewhere
    _t, cols, scale = san.colour_triangles(fields, "max")
    assert san.SINGULAR in cols and san.GREY not in cols
    assert scale < 1.0  # the tip does not set the colour scale


def test_curvature_comb_of_a_circle_a_line_and_an_ellipse():
    circle = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 5.0)).Edge()
    comb = san.curvature_comb(circle, scale=10.0)[0]
    for p, tip in comb["teeth"]:
        assert math.hypot(p[0], p[1]) == pytest.approx(5.0, abs=1e-9)  # on the circle
        assert math.dist(p, tip) == pytest.approx(10.0 * 0.2, abs=1e-9)  # length = scale x curvature = 10 x 1/5 = 2 mm
        assert math.hypot(tip[0], tip[1]) == pytest.approx(7.0, abs=1e-9)  # pointing away from the centre: 5 + 2
    line = BRepBuilderAPI_MakeEdge(gp_Pnt(0, 0, 0), gp_Pnt(10, 0, 0)).Edge()
    assert all(math.dist(p, tip) < 1e-12 for p, tip in san.curvature_comb(line, 10.0)[0]["teeth"])  # a straight edge has no curvature
    ell = BRepBuilderAPI_MakeEdge(gp_Elips(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 6.0, 3.0)).Edge()
    lengths = [math.dist(p, tip) for p, tip in san.curvature_comb(ell, 1.0)[0]["teeth"]]
    assert max(lengths) == pytest.approx(6.0 / 9.0, rel=1e-9)  # at the end of the major axis k = a / b^2 = 6 / 9
    assert min(lengths) == pytest.approx(3.0 / 36.0, rel=1e-9)  # at the end of the minor axis k = b / a^2 = 3 / 36
    with pytest.raises(FeatureError):
        san.curvature_comb(circle, 0.0)
    assert san.comb_scale_for(circle) == pytest.approx(0.12 * 10.0 / 0.2, rel=1e-6)  # longest tooth = 12 % of the 10 mm part size


def test_draft_angle_and_colours():
    assert san.draft_angle((1, 0, 0)) == pytest.approx(0.0, abs=1e-12)  # vertical wall
    assert san.draft_angle((math.cos(math.radians(2)), 0, math.sin(math.radians(2)))) == pytest.approx(2.0, abs=1e-9)  # leans 2 degrees
    assert san.draft_angle((0, 0, -1)) == pytest.approx(-90.0)  # facing away
    assert san.draft_colour((1, 0, 0)) == san.DRAFT_RED  # no draft
    assert san.draft_colour((math.cos(math.radians(0.5)), 0, math.sin(math.radians(0.5)))) == san.DRAFT_RED  # under the 1 degree asked for
    assert san.draft_colour((math.cos(math.radians(2)), 0, math.sin(math.radians(2)))) == san.DRAFT_CORE
    assert san.draft_colour((math.cos(math.radians(2)), 0, -math.sin(math.radians(2)))) == san.DRAFT_CAVITY
    assert san.draft_colour((1, 0, 0), (1, 0, 0)) == san.DRAFT_CORE  # pulled along x the same face looks straight at the pull
    cone = BRepPrimAPI_MakeCone(5, 2, 10).Shape()  # walls lean atan(3/10) = 16.7 degrees from the vertical: 3 mm radius change over 10 mm
    _t, cols, _s = san.colour_triangles(san.curvature_field(cone), "draft")
    assert set(cols) == {san.DRAFT_CORE, san.DRAFT_CAVITY}  # leaning wall and top face the pull, the base faces away: no triangle needs draft


def test_legend_for_each_mode():
    leg = san.legend("gaussian", 0.04)
    assert [c for _l, c in leg[:5]] == [san.curvature_colour(v, 0.04) for v in (-0.04, -0.02, 0.0, 0.02, 0.04)]
    assert leg[0][0].startswith("-0.04 1/mm²") and leg[-2][1] == san.SINGULAR and leg[-1][1] == san.GREY
    assert san.legend("mean", 0.2)[0][0].startswith("-0.2 1/mm ")
    assert [c for _l, c in san.legend("draft")] == [san.DRAFT_RED, san.DRAFT_CORE, san.DRAFT_CAVITY]
    assert len(san.legend("zebra")) == 2
