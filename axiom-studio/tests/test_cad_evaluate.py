"""Evaluate tools (section properties, wall thickness, draft and undercut, mass table, model check) against hand calculations."""  # module purpose

import math  # hand calculations

import pytest  # tests

pytest.importorskip("OCP")  # the kernel is optional
pytest.importorskip("numpy")  # ray casting

from OCP.BRep import BRep_Builder  # compound builder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse  # booleans
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire, BRepBuilderAPI_Transform  # builders
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism  # primitives
from OCP.TopoDS import TopoDS_Compound  # compound
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry

from axiom.engines import evaluate as ev  # engine under test
from axiom.engines.features import FeatureError  # errors


def box(x, y, z, at=(0, 0, 0)):  # box with a corner at `at`
    return BRepPrimAPI_MakeBox(gp_Pnt(*at), x, y, z).Shape()  # solid


def cyl(r, h, z0=0.0):  # cylinder on the z axis
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, z0), gp_Dir(0, 0, 1)), r, h).Shape()  # solid


def polygon_prism(points, height):  # polygon in the xy plane extruded up
    wire = BRepBuilderAPI_MakeWire()  # outline
    for i, p in enumerate(points):  # each side
        q = points[(i + 1) % len(points)]  # next corner
        wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(p[0], p[1], 0), gp_Pnt(q[0], q[1], 0)).Edge())  # edge
    face = BRepBuilderAPI_MakeFace(wire.Wire()).Face()  # planar face
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height)).Shape()  # solid


# ---- section properties -------------------------------------------------------------
def test_section_of_a_rectangle_matches_bh3_over_12():  # 40 x 30 x 10 box
    s = ev.section_properties(box(40, 30, 10), "z", 5.0)  # plan section
    assert s.area == pytest.approx(1200.0, rel=1e-9)  # 40 * 30
    assert s.centroid == pytest.approx((20, 15, 5), abs=1e-9)  # middle
    assert s.iu == pytest.approx(40 * 30 ** 3 / 12, rel=1e-9)  # b h^3 / 12 about the x-parallel axis
    assert s.iv == pytest.approx(30 * 40 ** 3 / 12, rel=1e-9)  # h b^3 / 12
    assert s.iuv == pytest.approx(0.0, abs=1e-6) and s.polar == pytest.approx(s.iu + s.iv)  # symmetric
    assert s.principal[0] == pytest.approx(s.iv) and s.radius_gyration[0] == pytest.approx(math.sqrt(s.iu / 1200))  # ordering and r_g
    side = ev.section_properties(box(40, 30, 10), "x", 10.0)  # section with y horizontal, z vertical
    assert (side.u_axis, side.v_axis) == ("y", "z") and side.area == pytest.approx(300.0)  # 30 * 10
    assert side.iu == pytest.approx(30 * 10 ** 3 / 12, rel=1e-9) and side.iv == pytest.approx(10 * 30 ** 3 / 12, rel=1e-9)  # hand values
    assert side.limits  # limits travel with the number


def test_section_of_a_round_bar_and_a_hollow_tube():  # pi r^4 / 4 and the difference of two circles
    s = ev.section_properties(cyl(5.0, 20.0), "z", 10.0)  # cut across
    assert s.area == pytest.approx(math.pi * 25, rel=1e-6) and s.iu == pytest.approx(math.pi * 5 ** 4 / 4, rel=1e-6)  # pi r^2, pi r^4 / 4
    assert s.polar == pytest.approx(math.pi * 5 ** 4 / 2, rel=1e-6)  # J = pi r^4 / 2
    assert s.centroid[:2] == pytest.approx((0, 0), abs=1e-9)  # on the axis
    tube = BRepAlgoAPI_Cut(cyl(5.0, 20.0), cyl(3.0, 30.0, -1.0)).Shape()  # bore radius 3
    t = ev.section_properties(tube, "z", 10.0)  # tube section
    assert t.area == pytest.approx(math.pi * (25 - 9), rel=1e-6) and t.iu == pytest.approx(math.pi * (5 ** 4 - 3 ** 4) / 4, rel=1e-6)  # annulus


def test_section_of_a_turned_bar_gives_the_principal_angle_and_errors_are_clear():  # 40 x 10 bar turned by 30 degrees
    bar = box(40, 10, 5, (-20, -5, 0))  # centred
    tr = gp_Trsf()  # turn about z
    tr.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(30))  # 30 degrees
    s = ev.section_properties(BRepBuilderAPI_Transform(bar, tr, True).Shape(), "z", 2.0)  # section
    assert s.principal[0] == pytest.approx(10 * 40 ** 3 / 12, rel=1e-9) and s.principal[1] == pytest.approx(40 * 10 ** 3 / 12, rel=1e-9)  # unchanged by turning
    assert (s.principal_angle_deg - 120.0) % 180.0 == pytest.approx(0.0, abs=1e-6) or (s.principal_angle_deg - 120.0) % 180.0 == pytest.approx(180.0, abs=1e-6)  # the axis of the larger moment is square to the long side (30 + 90 degrees)
    with pytest.raises(FeatureError):  # plane misses the part
        ev.section_properties(box(10, 10, 10), "z", 50.0)  # outside
    assert ev.section_properties(box(10, 10, 10), "z", 10.0).area == pytest.approx(100.0)  # a plane lying on the top face returns that face


# ---- thickness ------------------------------------------------------------------------
def test_thickness_of_a_plate_and_a_hollow_box():  # 3 mm plate, 2 mm wall box
    r = ev.thickness_analysis(box(40, 30, 3))  # plate
    assert r.min_mm == pytest.approx(3.0, rel=0.01)  # the thickness
    r2 = ev.thickness_analysis(BRepAlgoAPI_Cut(box(30, 30, 30), box(26, 26, 26, (2, 2, 2))).Shape())  # hollow box, 2 mm walls
    assert r2.min_mm == pytest.approx(2.0, rel=0.01)  # the wall
    assert r2.thin_faces(2.5) and r2.limits  # faces listed, limits kept
    bands = ev.thickness_bands(r2, [2.5, 10.0])  # below 2.5, 2.5 to 10, above 10, not measured
    assert len(bands) == 4 and len(bands[0]) > 0 and sum(len(b) for b in bands) == len(r2.triangles)  # every triangle in one band


def test_thickness_finds_the_thin_fin_of_a_stepped_part():  # 20 mm block with a 2 mm fin
    part = BRepAlgoAPI_Fuse(box(20, 20, 20), box(2, 15, 20, (9, 20, 0))).Shape()  # block with a 2 mm fin standing on its +y face
    r = ev.thickness_analysis(part)  # analyse
    assert r.min_mm == pytest.approx(2.0, rel=0.01)  # the fin... the 2 mm is the fin thickness
    assert r.min_point[1] > 20.0 - 1e-6 and r.min_point[0] in (pytest.approx(9.0), pytest.approx(11.0)) or r.min_point[1] > 20.0  # measured on the fin's own side faces


# ---- draft and undercut -----------------------------------------------------------------
def test_draft_of_a_box_and_a_tapered_cone():  # vertical walls need draft; a 5 degree taper does not
    d = ev.draft_analysis(box(20, 20, 20), (0, 0, 1), 1.0)  # pull along z
    assert len(d.of("needs_draft")) == 4 and len(d.of("ok_upper")) == 1 and len(d.of("ok_lower")) == 1  # four walls, top, bottom
    cone = BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 10.0, 10.0 - 20 * math.tan(math.radians(5)), 20.0).Shape()  # 5 degree taper inwards going up
    dc = ev.draft_analysis(cone, (0, 0, 1), 3.0)  # need 3 degrees
    side = [f for f in dc.faces if f.type == "cone"][0]  # the taper
    assert side.draft_min == pytest.approx(5.0, abs=0.05) and side.status == "ok_upper"  # hand value: the half angle
    assert [f for f in ev.draft_analysis(cone, (0, 0, 1), 6.0).faces if f.type == "cone"][0].status == "needs_draft"  # 6 degrees asked, only 5 present


def test_undercut_is_found_under_a_cap():  # I-shaped part: base, narrow stem, wide cap
    part = BRepAlgoAPI_Fuse(BRepAlgoAPI_Fuse(box(40, 40, 5), box(10, 10, 10, (15, 15, 5))).Shape(), box(40, 40, 5, (0, 0, 15))).Shape()  # base, stem, cap
    d = ev.draft_analysis(part, (0, 0, 1), 1.0)  # pull along z
    under = d.of("undercut")  # blocked faces
    assert len(under) == 2  # the top of the base ring (blocked from above) and the underside of the cap (blocked from below)
    assert sorted(round(f.area) for f in under) == [1500, 1500]  # 40*40 - 10*10
    assert len(d.of("ok_upper")) == 1 and len(d.of("ok_lower")) == 1  # cap top and base bottom are free


# ---- mass table ------------------------------------------------------------------------
def test_mass_table_adds_masses_and_finds_the_combined_centre():  # two boxes
    steel, alu = box(10, 10, 10), box(20, 10, 10, (30, 0, 0))  # 1 cm^3 and 2 cm^3
    t = ev.mass_table([("Steel block", steel, 7850.0), ("Alu block", alu, 2700.0)])  # table
    m1, m2 = 1e-6 * 7850, 2e-6 * 2700  # kg
    assert t.rows[0].mass_kg == pytest.approx(m1, rel=1e-9) and t.rows[1].mass_kg == pytest.approx(m2, rel=1e-9)  # volume * density
    assert t.total_mass_kg == pytest.approx(m1 + m2) and t.total_volume_mm3 == pytest.approx(3000.0)  # sums
    assert t.com[0] == pytest.approx((m1 * 5 + m2 * 40) / (m1 + m2), rel=1e-9) and t.com[1:] == pytest.approx((5, 5))  # weighted centre
    tris = ev.marker_triangles(t.com, 3.0)  # marker
    assert tris and all(len(tri) == 3 for tri in tris)  # drawable
    with pytest.raises(FeatureError):  # nothing to add
        ev.mass_table([])  # empty


# ---- model check ------------------------------------------------------------------------
def test_check_model_passes_a_box_and_flags_known_faults():  # each fault built by hand
    ok = ev.check_model(box(20, 20, 20))  # clean
    assert ok.ok and not ok.issues and ok.counts["faces"] == 6 and ok.counts["volume_mm3"] == pytest.approx(8000.0)  # clean box
    notch = polygon_prism([(0, 0), (10, 0), (10, 5), (10.005, 5), (10.005, 5.005), (10, 5.005), (10, 10), (0, 10)], 5)  # a 0.005 mm jog
    r = ev.check_model(notch)  # check
    assert r.of("small_edge") and r.of("tiny_face")  # 0.005 mm edges and 0.005 x 5 mm faces
    bow = polygon_prism([(0, 0), (10, 10), (10, 0), (0, 10)], 5)  # figure-eight outline
    assert not ev.check_model(bow).ok  # invalid
    comp, b = TopoDS_Compound(), BRep_Builder()  # two solids that overlap, not fused
    b.MakeCompound(comp)  # empty compound
    b.Add(comp, box(10, 10, 10))  # first
    b.Add(comp, box(10, 10, 10, (5, 5, 5)))  # second overlaps it
    assert ev.check_model(comp).of("self_intersection")  # found
    assert ev.check_model(box(5, 5, 5)).limits  # limits kept
