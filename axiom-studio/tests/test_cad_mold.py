"""Mold tools: draft analysis, parting line, shut-offs, parting surface, tooling split and shrinkage, against hand calculations."""
import math

import pytest

pytest.importorskip("OCP")

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakeCone  # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402

from axiom.engines import mold as md  # noqa: E402
from axiom.engines.features import FeatureError, _cut, _fuse, volume
from axiom.engines.mold import bbox  # noqa: E402

Z = (0.0, 0.0, 1.0)


def box(a=40.0, b=30.0, c=20.0):
    return BRepPrimAPI_MakeBox(a, b, c).Shape()


def cyl(x, y, r, h, z=0.0):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


def test_draft_angle_numbers():
    assert md.draft_angle_deg((0, 0, 1), Z) == pytest.approx(90.0)
    assert md.draft_angle_deg((1, 0, 0), Z) == pytest.approx(0.0)
    a = math.radians(3)
    assert md.draft_angle_deg((math.cos(a), 0, -math.sin(a)), Z) == pytest.approx(-3.0)


def test_box_draft_analysis():
    rows = md.draft_analysis(box(), Z, min_draft=1.0)
    status = sorted(r.status for r in rows)
    assert status.count("insufficient") == 4  # the four vertical walls
    assert status.count("cavity") == 1 and status.count("core") == 1
    top = next(r for r in rows if r.status == "cavity")
    assert top.area == pytest.approx(40 * 30) and top.phi_min == pytest.approx(90.0)
    assert top.colour == md.COLOURS["cavity"]
    assert md.draft_summary(rows)["insufficient"]["area"] == pytest.approx(2 * (40 + 30) * 20)


def test_drafted_part_has_no_insufficient_faces():
    # frustum: 40 mm base radius, 3 degree taper over 20 mm height; the cone wall has draft exactly 3 degrees on the cavity side
    r0, h = 20.0, 20.0
    r1 = r0 - h * math.tan(math.radians(3))
    cone = BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), r0, r1, h).Shape()
    rows = md.draft_analysis(cone, Z, min_draft=2.0)
    wall = next(r for r in rows if r.status not in ("cavity", "core") or abs(r.phi_max) < 10)
    assert wall.phi_min == pytest.approx(3.0, abs=1e-6) and wall.phi_max == pytest.approx(3.0, abs=1e-6)
    assert wall.status == "cavity"
    assert not any(r.status == "insufficient" for r in rows)
    assert any(r.status == "insufficient" for r in md.draft_analysis(cone, Z, min_draft=4.0))


def test_undercut_found_with_neutral_plane():
    # a block with a flange: the underside of the flange faces against the pull but lies above the neutral plane -> undercut
    base = box(40, 30, 10)
    flange = BRepPrimAPI_MakeBox(gp_Pnt(-10, -10, 10), 60, 50, 5).Shape()
    part = _fuse(base, flange)
    rows = md.draft_analysis(part, Z, min_draft=1.0, neutral=2.0)
    under = [r for r in rows if r.status == "undercut"]
    assert under and any(r.phi_max == pytest.approx(-90.0) for r in under)


def test_sphere_face_is_mixed():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    rows = md.draft_analysis(BRepPrimAPI_MakeSphere(10.0).Shape(), Z, min_draft=1.0)
    assert [r.status for r in rows] == ["mixed"]


def test_parting_line_of_box_depends_on_wall_side():
    core = md.parting_line(box(), Z, walls_to="core")
    assert len(core.edges) == 4 and core.length == pytest.approx(2 * (40 + 30)) and core.planar
    assert core.height == pytest.approx(20.0)
    cav = md.parting_line(box(), Z, walls_to="cavity")
    assert cav.height == pytest.approx(0.0) and len(cav.edges) == 4


def test_parting_line_of_a_frustum_is_its_big_rim():
    r0, h = 20.0, 20.0
    cone = BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), r0, r0 - h * math.tan(math.radians(3)), h).Shape()
    pl = md.parting_line(cone, Z)
    assert pl.planar and pl.height == pytest.approx(0.0, abs=1e-6)
    assert pl.length == pytest.approx(2 * math.pi * r0, rel=1e-6)


def test_parting_line_for_other_pull_direction():
    pl = md.parting_line(box(), (1, 0, 0), walls_to="core")  # pull along x: the +x face meets four walls
    assert pl.height == pytest.approx(40.0) and pl.length == pytest.approx(2 * (30 + 20))


def test_shut_offs_close_through_holes_only():
    part = _cut(box(), cyl(12, 15, 4, 20))  # through hole r 4
    part = _cut(part, cyl(30, 15, 3, 12, z=8))  # blind hole from the top, r 3
    outs = md.shut_off_surfaces(part, Z)
    assert len(outs) == 2  # two mouths of the through hole
    assert sorted(s.side for s in outs) == ["cavity", "core"]
    for s in outs:
        assert s.area == pytest.approx(math.pi * 16, rel=1e-6)
    assert sorted(round(s.height, 6) for s in outs) == [0.0, 20.0]


def test_parting_surface_area():
    face, area = md.parting_surface(box(), Z, 10.0, margin=15.0)
    assert area == pytest.approx((40 + 30) * (30 + 30) - 40 * 30)  # block 70 x 60 minus the 40 x 30 section
    assert bbox(face)[2] == pytest.approx(10.0, abs=1e-6)
    # a hole in the part adds nothing back to the surface only when the plane cuts through the hole
    holed = _cut(box(), cyl(20, 15, 5, 20))
    _, area2 = md.parting_surface(holed, Z, 10.0, margin=15.0)
    assert area2 == pytest.approx((70 * 60) - (40 * 30 - math.pi * 25) )


def test_tooling_split_volumes_add_up():
    part = _cut(box(), cyl(20, 15, 5, 20))
    sp = md.tooling_split(part, Z, 10.0, margin=15.0, margin_pull=10.0)
    block = (40 + 30) * (30 + 30) * (20 + 20)
    assert sp.block_volume == pytest.approx(block)
    assert sp.part_volume == pytest.approx(40 * 30 * 20 - math.pi * 25 * 20, rel=1e-9)
    # hand calculation: the plane at 10 mm cuts the block into two halves of 70 x 60 x 20 (upper half 10 + 10 above the part top...)
    assert sp.cavity_volume == pytest.approx(70 * 60 * (30 - 10) - (40 * 30 * 10 - math.pi * 25 * 10), rel=1e-9)
    assert sp.core_volume == pytest.approx(70 * 60 * (10 + 10) - (40 * 30 * 10 - math.pi * 25 * 10), rel=1e-9)
    assert sp.balance_error < 1e-9
    assert volume(sp.core) == pytest.approx(sp.core_volume) and volume(sp.cavity) == pytest.approx(sp.cavity_volume)


def test_tooling_split_in_another_pull_direction():
    sp = md.tooling_split(box(), (1, 0, 0), 20.0, margin=10.0)
    assert sp.balance_error < 1e-9
    # box 40 x 30 x 20 pulled along x with 10 mm margins: across the pull 30 + 20 and 20 + 20, along the pull 40 + 20
    assert sorted(sp.block_size) == pytest.approx([40.0, 50.0, 60.0], abs=1e-6)
    assert sp.block_volume == pytest.approx(50 * 40 * 60, rel=1e-9)


def test_tooling_split_refuses_a_plane_outside_the_block():
    with pytest.raises(FeatureError):
        md.tooling_split(box(), Z, 500.0)
    with pytest.raises(FeatureError):
        md.tooling_split(box(), Z, 10.0, margin=0.0)


def test_shrinkage_scaling_volumes():
    v0 = volume(box())
    big = md.scale_shrinkage(box(), 0.01)
    assert volume(big) == pytest.approx(v0 * 1.01 ** 3, rel=1e-9)
    x0, y0, z0, x1, y1, z1 = bbox(big)
    assert (x1 - x0, y1 - y0, z1 - z0) == pytest.approx((40.4, 30.3, 20.2), abs=1e-5)
    alt = md.scale_shrinkage(box(), 0.02, mode="1/(1-s)")
    assert volume(alt) == pytest.approx(v0 / 0.98 ** 3, rel=1e-9)
    aniso = md.scale_shrinkage(box(), (0.01, 0.02, 0.0), about=(20, 15, 10))
    assert volume(aniso) == pytest.approx(v0 * 1.01 * 1.02, rel=1e-6)
    b = bbox(aniso)
    assert (b[0] + b[3]) / 2 == pytest.approx(20.0, abs=1e-5)  # centre stays put
    with pytest.raises(FeatureError):
        md.scale_shrinkage(box(), 0.5)


def test_split_with_shrinkage_cuts_the_bigger_part():
    sp = md.tooling_split(box(), Z, 10.0, margin=10.0, shrinkage=0.005)
    assert sp.part_volume == pytest.approx(40 * 30 * 20 * 1.005 ** 3, rel=1e-9)
    assert sp.balance_error < 1e-9


# ---- wave 3: hidden faces, mixed-face split, stepped parting, undercut volumes --------------
def blk(x, y, z, a, b, c):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), a, b, c).Shape()


def bridge():  # slab 60 x 40 x 10, post 10 x 40 x 10 on its left end, plate 30 x 40 x 10 on the post: a slot 20 wide, 40 deep and 10 high is open to the +X and both Y sides
    return _fuse(_fuse(blk(0, 0, 0, 60, 40, 10), blk(0, 0, 10, 10, 40, 10)), blk(0, 0, 20, 30, 40, 10))


def test_face_hidden_behind_another_is_an_undercut_not_a_cavity_face():
    part = bridge()
    old = md.draft_analysis(part, Z, 1.0, visibility=False)  # normals only: what the first version said
    new = md.draft_analysis(part, Z, 1.0)
    step_top = next(r for r in new if r.area == pytest.approx(2000) and abs(r.centre[2] - 10) < 1e-6)  # the slab top beside the post: 50 x 40
    assert next(r for r in old if r.index == step_top.index).status == "cavity"  # looked fine from the normal alone
    assert step_top.status == "undercut"
    # its sample columns at x = 16.25, 28.75, 41.25, 53.75: the first two are under the plate (x < 30)
    assert step_top.shadow == pytest.approx(0.5)
    underside = next(r for r in new if abs(r.centre[2] - 20) < 1e-6 and abs(r.phi_max + 90) < 1e-6)  # plate underside, hidden by the slab below it
    assert underside.status == "undercut" and underside.shadow == pytest.approx(1.0)
    top = next(r for r in new if abs(r.centre[2] - 30) < 1e-6)
    assert top.status == "cavity" and top.shadow == 0.0  # the plate top is in plain view
    # a plain box has no shadows at all
    assert all(r.shadow == 0.0 for r in md.draft_analysis(box(), Z, 1.0))


def test_undercut_volume_of_the_slot_and_its_slide():
    regs = md.undercut_regions(bridge(), Z)
    assert len(regs) == 1
    r = regs[0]
    assert r.volume == pytest.approx(20 * 40 * 10, rel=1e-9)  # the slot: x 10 to 30, y 0 to 40, z 10 to 20 = 8000 mm3
    assert r.action == "slide" and r.direction is not None
    assert abs(r.direction[2]) < 1e-9  # square to the pull
    assert md.undercut_regions(box(), Z) == []  # a plain box has none


def test_cross_hole_is_an_undercut_with_the_hole_volume_and_a_slide_along_its_axis():
    part = _cut(box(40, 30, 20), BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-5, 15, 10), gp_Dir(1, 0, 0)), 4.0, 50.0).Shape())
    regs = md.undercut_regions(part, Z)
    assert len(regs) == 1
    assert regs[0].volume == pytest.approx(math.pi * 16 * 40, rel=1e-6)  # pi r^2 L = 2010.6
    assert regs[0].action == "slide" and abs(abs(regs[0].direction[0]) - 1.0) < 1e-9  # pulled out along the hole axis X
    blind = _cut(box(40, 30, 20), cyl(20, 15, 4, 25, z=5))  # a blind hole along the pull is no undercut
    assert md.undercut_regions(blind, Z) == []


def test_enclosed_cavity_has_no_way_out_and_needs_an_insert():
    sealed = _cut(box(40, 30, 20), blk(15, 10, 6, 10, 10, 8))  # a 10 x 10 x 8 void inside the solid
    assert volume(sealed) == pytest.approx(40 * 30 * 20 - 800)
    regs = md.undercut_regions(sealed, Z)
    assert len(regs) == 1 and regs[0].volume == pytest.approx(800, rel=1e-9)
    assert regs[0].action == "insert" and regs[0].direction is None  # no straight or angled way out


def test_mixed_sphere_face_is_split_along_the_equator():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    sp = BRepPrimAPI_MakeSphere(10.0).Shape()
    lines = md.mixed_split_lines(sp, Z)
    assert len(lines) == 1 and lines[0].planar and lines[0].height == pytest.approx(0.0, abs=1e-6)
    assert lines[0].length == pytest.approx(2 * math.pi * 10, rel=0.005)  # the equator, traced numerically
    new, _lines, bad = md.split_mixed_faces(sp, Z)
    assert bad == []
    assert volume(new) == pytest.approx(4 / 3 * math.pi * 1000, rel=1e-9)  # nothing added or lost
    rows = md.draft_analysis(new, Z, 1.0)
    assert sorted(r.status for r in rows) == ["cavity", "core"]  # no 'mixed' left
    assert [r.area for r in rows] == [pytest.approx(2 * math.pi * 100, rel=1e-6)] * 2  # two hemispheres of 2 pi r^2
    assert md.mixed_split_lines(new, Z) == []


def test_mixed_cylinder_lying_across_the_pull_splits_along_its_two_silhouette_lines():
    c = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), 5.0, 30.0).Shape()  # axis along X, pull Z
    lines = md.mixed_split_lines(c, Z)
    assert len(lines) == 1 and lines[0].planar and lines[0].height == pytest.approx(0.0, abs=1e-6)  # the plane through the axis
    assert lines[0].length == pytest.approx(2 * 30.0, rel=1e-6)  # two lines of 30 mm
    new, _l, bad = md.split_mixed_faces(c, Z)
    assert bad == [] and volume(new) == pytest.approx(math.pi * 25 * 30, rel=1e-9)


def test_stepped_parting_split_volumes_and_surface_area_by_hand():
    part = _fuse(blk(0, 0, 0, 30, 40, 10), blk(30, 0, 0, 30, 40, 20))  # 30 x 40 x 10 beside 30 x 40 x 20
    regions = md.stepped_regions(Z, "x", [(-1e4, 10.0), (30.0, 20.0)])  # parting at z = 10 for x < 30, at z = 20 beyond
    sp = md.stepped_tooling_split(part, Z, 10.0, regions, margin=10.0)
    assert sp.part_volume == pytest.approx(12000 + 24000)
    assert sp.block_volume == pytest.approx(80 * 60 * 40)  # block 80 x 60 x 40 (margin 10 on every side)
    assert sp.cavity_volume == pytest.approx(40 * 60 * 20 + 40 * 60 * 10)  # left 40 wide, 20 above z = 10; right 40 wide, 10 above z = 20; the part is below both surfaces
    assert sp.core_volume == pytest.approx(80 * 60 * 40 - 72000 - 36000)
    assert sp.balance_error < 1e-9
    face, area = md.stepped_parting_surface(part, Z, 10.0, regions, 10.0)
    # strip at z = 10: 40 x 60 minus the 30 x 40 top of the low block = 1200; strip at z = 20: 40 x 60 minus the 30 x 40 top of the tall block = 1200;
    # the step wall at x = 30: 60 wide, 10 high, of which the 40 wide part is the tall block's own side = 200
    assert area == pytest.approx(1200 + 1200 + 200)
    with pytest.raises(FeatureError):
        md.stepped_regions(Z, "z", [(0, 5.0)])  # steps along the pull make no sense
    with pytest.raises(FeatureError):
        md.stepped_tooling_split(part, Z, 10.0, [md.PartingRegion([(0, 0), (1, 0), (1, 1)], 500.0)], margin=10.0)  # a region outside the block


def test_split_mixed_is_a_direct_feature_op():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from axiom.engines import direct_edit as de
    from axiom.engines.features import Feature, _apply, _faces
    out = _apply(Feature("direct", "Split mixed faces 1", {"op": "split_mixed", "pull": [0, 0, 1]}), BRepPrimAPI_MakeSphere(10.0).Shape(), {})
    assert len(_faces(out)) == 2 and volume(out) == pytest.approx(4 / 3 * math.pi * 1000, rel=1e-9)
    assert "split_mixed" in de.OPS
