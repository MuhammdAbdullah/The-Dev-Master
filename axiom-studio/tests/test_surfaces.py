"""Surface engine and surface analysis: every number is checked against a hand calculation."""  # purpose

import math

import pytest

pytest.importorskip("OCP")  # engine missing: skip

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeSphere  # noqa: E402
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # noqa: E402

from axiom.engines import surface_analysis as san  # noqa: E402
from axiom.engines import surfaces as srf  # noqa: E402
from axiom.engines.features import Feature, FeatureError, _faces, _translate, bbox, build, volume  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402


def sk(*ents):  # sketch from (kind, a, b, c[, d]) tuples
    s = Sketch()
    for e in ents:
        s.add(*e)
    return s.to_dict()


def feat(kind, name, **p):  # feature record
    return Feature(kind, name, p)


def plane_face(x=10.0, y=10.0):  # flat patch 0..x by 0..y in the XY plane, normal +z
    return BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 0, x, 0, y).Face()


# ---- surface makers: areas by formula ------------------------------------------------------------
def test_extruded_surface_of_circle_is_cylinder_wall():
    r = build([feat("surf_extrude", "S", sketch=sk(("circle", 0, 0, 5)), depth=20)])
    assert srf.area(r) == pytest.approx(2 * math.pi * 5 * 20, rel=1e-9)  # 2 pi r h, no end caps
    from axiom.engines.features import mass_props
    assert srf.split_bodies(r)[0] == [] and mass_props(r, 7800.0).volume_mm3 == 0.0  # a surface has no volume and no mass


def test_extruded_surface_of_open_polyline():
    r = build([feat("surf_extrude", "S", sketch=sk(("line", 0, 0, 10, 0), ("line", 10, 0, 10, 5)), depth=4)])  # 10 + 5 mm of path
    assert srf.area(r) == pytest.approx(15 * 4)


def test_revolved_surface_cone_and_half_cone():
    prof = sk(("line", 0, 0, 4, 10))  # line from the axis out to r = 4 at height 10: a cone
    full = build([feat("surf_revolve", "R", sketch=prof, axis="y", angle=360)])
    assert srf.area(full) == pytest.approx(math.pi * 4 * math.hypot(4, 10), rel=1e-9)  # pi r slant
    half = build([feat("surf_revolve", "R", sketch=prof, axis="y", angle=180)])
    assert srf.area(half) == pytest.approx(math.pi * 4 * math.hypot(4, 10) / 2, rel=1e-9)


def test_lofted_surface_between_two_squares():
    a, b = sk(("rect", 0, 0, 10, 10)), sk(("rect", 2, 2, 6, 6))
    r = build([feat("surf_loft", "L", sketch=a, sketch_b=b, height=5, style="smooth")])
    slant = math.hypot(5, 2)  # four trapezoids, parallel sides 10 and 6, height sqrt(5^2 + 2^2)
    assert srf.area(r) == pytest.approx(4 * (10 + 6) / 2 * slant, rel=1e-9)


def test_ruled_surface_between_two_lines():
    a, b = sk(("line", 0, 0, 10, 0)), sk(("line", 0, 0, 10, 0))
    r = build([feat("surf_ruled", "R", sketch=a, sketch_b=b, height=7)])
    assert srf.area(r) == pytest.approx(70.0)


def test_planar_and_boundary_surfaces_of_a_square():
    sq = sk(("rect", 0, 0, 10, 10))
    assert srf.area(build([feat("surf_planar", "P", sketch=sq)])) == pytest.approx(100.0)
    assert srf.area(build([feat("surf_boundary", "B", sketch=sq, style="fill")])) == pytest.approx(100.0, rel=1e-6)  # flat outline: the fit is flat
    assert srf.area(build([feat("surf_boundary", "B", sketch=sq, style="coons")])) == pytest.approx(100.0, rel=1e-6)


def test_swept_surface_along_straight_path_is_a_cylinder():
    prof, path = sk(("circle", 0, 0, 2)), sk(("line", 0, 0, 0, 30))
    r = build([feat("surf_sweep", "S", sketch=prof, sketch_b=path)])
    assert srf.area(r) == pytest.approx(2 * math.pi * 2 * 30, rel=1e-6)


def test_sphere_and_offset_sphere_area():
    sp = BRepPrimAPI_MakeSphere(10).Face()
    assert srf.area(sp) == pytest.approx(4 * math.pi * 100, rel=1e-9)  # 4 pi r^2
    assert srf.area(srf.offset_surface(sp, 2)) == pytest.approx(4 * math.pi * 144, rel=1e-9)  # radius 12
    with pytest.raises(FeatureError):
        srf.offset_surface(sp, 0)


def test_cone_primitive_lateral_area():
    cone = BRepPrimAPI_MakeCone(5, 0, 12).Shape()  # base radius 5, height 12
    lateral = [f for f in _faces(cone) if abs(srf.area(f) - math.pi * 5 * 13) < 1e-6]  # pi r slant, slant 13
    assert len(lateral) == 1


# ---- thicken and knit ----------------------------------------------------------------------------
@pytest.mark.parametrize("side,z0,z1", [("outward", 0, 2), ("inward", -2, 0), ("symmetric", -1, 1)])
def test_thicken_planar_volume_is_area_times_thickness(side, z0, z1):
    s = srf.thicken(plane_face(10, 6), 2.0, side)
    assert volume(s) == pytest.approx(10 * 6 * 2.0, rel=1e-9)
    b = bbox(s)
    assert b[2] == pytest.approx(z0, abs=1e-5) and b[5] == pytest.approx(z1, abs=1e-5)  # which side it grew to


def test_thicken_sphere_shell_volume():
    s = srf.thicken(BRepPrimAPI_MakeSphere(10).Face(), 2.0, "outward")
    assert volume(s) == pytest.approx(4 / 3 * math.pi * (12 ** 3 - 10 ** 3), rel=1e-9)


def test_knit_six_faces_of_a_box_makes_a_solid():
    box = BRepPrimAPI_MakeBox(10, 20, 30).Shape()
    res, rep = srf.knit(_faces(box), 0.01, make_solid=True)
    assert rep.solid and rep.closed and rep.free_edges == 0
    assert volume(res) == pytest.approx(10 * 20 * 30, rel=1e-9)  # 6000
    assert "closed solid" in rep.text()


def test_knit_with_a_missing_face_reports_open_edges_and_refuses_a_solid():
    faces = _faces(BRepPrimAPI_MakeBox(10, 20, 30).Shape())[:5]
    res, rep = srf.knit(faces, 0.01)
    assert rep.free_edges == 4 and not rep.closed and not rep.solid  # the four edges of the missing face
    assert sum(rep.free_edge_lengths) == pytest.approx(2 * (10 + 20)) or sum(rep.free_edge_lengths) == pytest.approx(2 * (10 + 30)) or sum(rep.free_edge_lengths) == pytest.approx(2 * (20 + 30))  # perimeter of whichever face is missing
    with pytest.raises(FeatureError, match="4 edge"):
        srf.knit(faces, 0.01, make_solid=True)


def test_knit_gap_wider_than_tolerance_stays_open_and_wider_tolerance_closes_it():
    a = plane_face(10, 10)
    b = _translate(plane_face(10, 10), 10.05, 0, 0)  # a 0.05 mm gap
    _s1, rep1 = srf.knit([a, b], 0.01)
    assert rep1.free_edges == 8 and len(_faces(_s1)) == 2  # not joined: two squares, 4 free edges each
    s2, rep2 = srf.knit([a, b], 0.2)
    assert rep2.free_edges == 6 and 0.025 <= rep2.max_tolerance <= 0.06  # joined into one strip: 6 boundary edges
    assert srf.area(s2) == pytest.approx(200.0, rel=1e-6)


def test_knit_cylinder_wall_and_two_discs_makes_cylinder_solid():
    r = 5.0
    hist = [feat("extrude", "Extrude 1", sketch=sk(("rect", 40, 0, 10, 10)), depth=10, mode="add"),
            feat("surf_extrude", "Wall", sketch=sk(("circle", 0, 0, r)), depth=20),
            feat("surf_planar", "Bottom", sketch=sk(("circle", 0, 0, r)), z0=0.0),
            feat("surf_planar", "Top", sketch=sk(("circle", 0, 0, r)), z0=20.0),
            feat("surf_knit", "Knit 1", sources="Wall, Bottom, Top", tolerance=0.01, solid="yes")]
    shape = build(hist)
    solids, surfaces = srf.split_bodies(shape)
    assert len(solids) == 2 and not surfaces  # the block and the knitted cylinder do not touch: two solids in one compound
    # block 10 x 10 x 10 plus cylinder pi r^2 h
    assert volume(shape) == pytest.approx(1000 + math.pi * r * r * 20, rel=1e-9)
    assert "closed solid" in srf.REPORTS["Knit 1"]["text"]


# ---- trim, extend, fill, delete ----------------------------------------------------------------------
def test_trim_by_plane_keeps_the_right_area():
    f = plane_face()
    assert srf.area(srf.trim_by_plane(f, (4, 0, 0), (1, 0, 0), "positive")) == pytest.approx(60.0)  # x from 4 to 10
    assert srf.area(srf.trim_by_plane(f, (4, 0, 0), (1, 0, 0), "negative")) == pytest.approx(40.0)
    with pytest.raises(FeatureError):
        srf.trim_by_plane(f, (50, 0, 0), (1, 0, 0), "positive")  # the plane is beyond the patch


def test_trim_by_surface_pieces_and_sides():
    f = plane_face()
    tool = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(3, 0, 0), gp_Dir(1, 0, 0)), -20, 20, -20, 20).Face()  # wall at x = 3
    assert srf.area(srf.trim_by_surface(f, tool, "positive")) == pytest.approx(70.0)  # normal +x side
    assert srf.area(srf.trim_by_surface(f, tool, "negative")) == pytest.approx(30.0)
    assert srf.area(srf.trim_by_surface(f, tool, "smallest")) == pytest.approx(30.0)
    assert srf.area(srf.trim_by_surface(f, tool, "largest")) == pytest.approx(70.0)


def test_trim_in_history_cylinder_wall_by_plane():
    wall = sk(("circle", 0, 0, 5))
    r = build([feat("surf_extrude", "E", sketch=wall, depth=20), feat("surf_trim", "T", source="E", by="z plane", at=8, keep="above")])
    assert srf.area(r) == pytest.approx(2 * math.pi * 5 * 12, rel=1e-9)  # the wall from z = 8 to 20


def test_extend_plane_and_cylinder_patch():
    f = plane_face()
    assert srf.area(srf.extend_surface(f, 5, "u1")) == pytest.approx(150.0)  # one side
    assert srf.area(srf.extend_surface(f, 5, "all")) == pytest.approx(20 * 20)  # all four sides
    wall = build([feat("surf_extrude", "E", sketch=sk(("circle", 0, 0, 5)), depth=20)])
    longer = srf.extend_surface(wall, 3, "v1")  # along the axis
    assert srf.area(longer) == pytest.approx(2 * math.pi * 5 * 23, rel=1e-6)
    with pytest.raises(FeatureError):
        srf.extend_surface(f, 0)


def test_delete_face_and_fill():
    box = BRepPrimAPI_MakeBox(10, 20, 30).Shape()
    top = srf.pick_faces(box, "top")
    assert srf.area(srf.delete_faces(box, top, False)) == pytest.approx(2 * (200 + 300 + 600) - 200)  # five faces left: 2200 - the 10 x 20 top
    from OCP.TopAbs import TopAbs_SOLID
    from axiom.engines.features import _unique
    back = srf.delete_faces(box, top, True)
    assert _unique(back, TopAbs_SOLID, "Solid") and volume(back) == pytest.approx(6000.0, rel=1e-9)  # filled flat, solid again
    open_shell = srf.delete_faces(box, top, False)
    assert srf.area(srf.fill_holes(open_shell)) == pytest.approx(2 * (200 + 300 + 600), rel=1e-9)  # whole box area again
    with pytest.raises(FeatureError):
        srf.pick_faces(box, "9")


def test_fill_curved_hole_with_boundary_fit():
    cyl = BRepPrimAPI_MakeCylinder(5, 10).Shape()
    side = [f for f in _faces(cyl) if abs(srf.area(f) - 2 * math.pi * 5 * 10) < 1e-6][0]
    patched = srf.fill_holes(side)  # two circular holes, each flat
    assert srf.area(patched) == pytest.approx(2 * math.pi * 5 * 10 + 2 * math.pi * 25, rel=1e-6)


def test_history_with_solid_and_surface_and_mass_uses_solid_only():
    hist = [feat("extrude", "Extrude 1", sketch=sk(("rect", 0, 0, 10, 10)), depth=10, mode="add"),
            feat("surf_extrude", "Wall", sketch=sk(("circle", 30, 0, 5)), depth=20)]
    shape = build(hist)
    solids, surfaces = srf.split_bodies(shape)
    assert len(solids) == 1 and len(surfaces) == 1
    from axiom.engines.features import mass_props
    assert mass_props(shape, 1000.0).volume_mm3 == pytest.approx(1000.0)  # the surface adds no volume
    assert srf.body_names(hist) == ["Wall"]


def test_surface_only_history_and_suppression():
    wall = Feature("surf_extrude", "Wall", {"sketch": sk(("circle", 0, 0, 5)), "depth": 20})
    wall.suppressed = True
    with pytest.raises(FeatureError):
        build([wall])
    thick = [feat("surf_planar", "P", sketch=sk(("rect", 0, 0, 10, 6))), feat("surf_thicken", "T", source="P", thickness=3, side="outward")]
    assert volume(build(thick)) == pytest.approx(10 * 6 * 3, rel=1e-9)
    assert srf.body_names(thick) == []  # the surface became the solid


def test_unknown_source_names_the_problem():
    with pytest.raises(FeatureError, match="not found"):
        build([feat("surf_offset", "O", source="Nothing", distance=1)])


# ---- curvature --------------------------------------------------------------------------------
def _values(shape, key):
    return [v for f in san.curvature_field(shape) for t in getattr(f, key) for v in t if v is not None]


def test_cylinder_curvature_is_one_over_r():
    cyl = BRepPrimAPI_MakeCylinder(5, 10).Shape()
    kmax, mean, gauss = _values(cyl, "k_max"), _values(cyl, "mean"), _values(cyl, "gauss")
    assert max(kmax) == pytest.approx(1 / 5, rel=1e-9)  # 1/r around the wall
    assert max(mean) == pytest.approx(1 / 10, rel=1e-9)  # (1/r + 0) / 2
    assert max(abs(g) for g in gauss) == pytest.approx(0.0, abs=1e-12)  # a developable surface
    assert san.curvature_at(cyl, (5.2, 0, 5))["k_max"] == pytest.approx(0.2)


def test_sphere_curvature_and_hollow_sign():
    sph = BRepPrimAPI_MakeSphere(10).Shape()
    assert set(round(v, 9) for v in _values(sph, "mean")) == {0.1}  # 1/r everywhere
    assert set(round(v, 9) for v in _values(sph, "gauss")) == {0.01}  # 1/r^2
    block = BRepPrimAPI_MakeBox(30, 30, 10).Shape()
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    holed = BRepAlgoAPI_Cut(block, _translate(BRepPrimAPI_MakeCylinder(5, 10).Shape(), 15, 15, 0)).Shape()
    at = san.curvature_at(holed, (19.9, 15, 5))  # on the wall of the hole
    assert at["k_min"] == pytest.approx(-0.2, rel=1e-6) and at["mean"] == pytest.approx(-0.1, rel=1e-6)  # concave: negative


def test_curvature_colour_map_and_scale():
    assert san.curvature_colour(-1, 1) == "#1e3cc8" and san.curvature_colour(0, 1) == "#3cbe50" and san.curvature_colour(1, 1) == "#d72828"  # blue, green, red
    assert san.curvature_colour(5, 1) == san.curvature_colour(1, 1)  # clamped
    assert san.curvature_colour(None, 1) == san.GREY and san.curvature_colour(float("nan"), 1) == san.GREY
    mid = san.curvature_colour(0.5, 1)  # halfway to red is yellow
    assert mid == "#f0dc32"
    assert san.scale_max([0.1] * 99 + [50.0]) == pytest.approx(0.1)  # one sharp spot does not set the scale
    assert san.scale_max([]) == 0.0
    assert san.radius_text(0.2) == "R 5 mm (convex)" and san.radius_text(-0.1).startswith("R 10") and san.radius_text(0.0) == "flat"


def test_colour_triangles_for_a_sphere_are_uniform_and_zebra_has_stripes():
    sph = BRepPrimAPI_MakeSphere(10).Shape()
    tris, cols, scale = san.colour_triangles(san.curvature_field(sph), "mean")
    assert len(tris) == len(cols) and scale == pytest.approx(0.1) and set(cols) == {san.curvature_colour(0.1, 0.1)}  # all the same: constant curvature
    _t, zc, _s = san.colour_triangles(san.curvature_field(sph), "zebra")
    assert set(zc) == {"#1a1a1a", "#f2f2f2"}  # both stripe colours appear
    with pytest.raises(FeatureError):
        san.colour_triangles([], "banana")


def test_zebra_value_bands():
    assert san.zebra_value((0, 0, 1), (0, 0, 1), 8) == 0 and san.zebra_value((1, 0, 0), (0, 0, 1), 1) == 1  # 90 degrees with 2 bands over 180: second band
    bands = {san.zebra_value((math.sin(a), 0, math.cos(a)), (0, 0, 1), 4) for a in [i * math.pi / 40 for i in range(41)]}
    assert bands == {0, 1}
