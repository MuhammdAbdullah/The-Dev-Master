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
