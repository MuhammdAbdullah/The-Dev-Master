"""Break views on sections and aligned sections about any axis (drawings3), each checked against a hand calculation."""

import math

import pytest

from axiom.engines import drawing_def as dd
from axiom.engines import drawing_sections as sec
from axiom.engines import drawing_views as dvw
from axiom.engines import features as ft
from axiom.engines.sketch import Sketch


def rect(x, y, w, h):
    s = Sketch()
    s.add("rect", x, y, w, h)
    return s.to_dict()


def plate():  # 60 x 40 x 20 with 4 mm holes at (10, 10) and (50, 30)
    feats = [ft.Feature("extrude", "B", {"sketch": rect(0, 0, 60, 40), "depth": 20}), ft.Feature("hole", "H1", {"x": 10, "y": 10, "d": 4.0}), ft.Feature("hole", "H2", {"x": 50, "y": 30, "d": 4.0})]
    return ft.build(feats)


# ---- break view on a section ------------------------------------------------------------------------
def test_section_break_keeps_closed_hatchable_outlines_and_the_right_area():
    blk = plate()
    v = dvw.section_view(blk, "y", 10)  # plane y = 10 cuts the hole at x = 10 (a 4 mm slot over the full height): 60 x 20 - 4 x 20 = 1120
    assert v.face_area == pytest.approx(1120.0, rel=1e-6) and sec.loops_area(v.loops) == pytest.approx(1120.0, rel=1e-6)
    b, f = sec.break_view(v, "u", -40, -20, 4)  # band x = 20..40 (u = -x) has no hole: 20 x 20 = 400 removed
    assert b.face_area == pytest.approx(1120.0 - 400.0, rel=1e-6)  # 720
    assert dvw.hatch_area(dvw.hatch_segments(b.loops, 0.1), 0.1) == pytest.approx(720.0, rel=0.01)  # the hatch fills exactly the two remaining pieces
    ext = b.extent()
    assert ext[2] - ext[0] == pytest.approx(60 - 20 + 4)  # 44 wide after the break
    gap = (-40.0, -36.0)  # the closed-up gap in new view coordinates
    assert not [1 for x1, y1, x2, y2 in dvw.hatch_segments(b.loops, 0.5) for x in (x1, x2) if gap[0] + 1e-6 < x < gap[1] - 1e-6]  # no hatch inside the gap
    assert f(-50) == -50 and f(-30) is None and f(-10) == pytest.approx(-26.0)


def test_section_break_on_a_sheet_draws_break_lines_and_hatches_both_pieces():
    blk = plate()
    d = dd.new_definition("A3")
    d.views = [{"id": "s", "kind": "section", "style": "plain", "axis": "y", "at": 10, "break": {"axis": "u", "from": -40, "to": -20, "gap": 4}, "pos": [200, 150], "scale": 2.0}]
    d.auto_dims = False
    res = dd.build("p", d, blk)
    assert not res.report["warnings"], res.report
    lay = res.layout["s"]
    hs = [e for e in res.sheet.entities if e[0] == "line" and e.layer == "HATCH"]
    assert hs
    s = lay["scale"]
    x_gap0 = lay["bbox"][0] + (-40 - (-60)) * s  # sheet x of the gap edges: view starts at u = -60
    x_gap1 = x_gap0 + 4 * s
    assert not [1 for e in hs for x in (e[1], e[3]) if x_gap0 + 1e-6 < x < x_gap1 - 1e-6]
    assert any(e.layer == "HATCH" and e[1] < x_gap0 for e in hs) and any(e[1] > x_gap1 for e in hs)  # both pieces carry hatch
    zig = [e for e in res.sheet.entities if e[0] == "line" and e.layer == "DIM"]
    assert len(zig) >= 2 * 3  # a zigzag at each end of the band
    assert res.layout["s"]["bbox"][2] - res.layout["s"]["bbox"][0] == pytest.approx(44 * s)


def test_break_view_on_a_plain_view_is_unchanged():  # no cut face: the old behaviour
    v = dvw.ViewData("x", [[(0, 0), (100, 0)]], [[(0, 5), (100, 5)]])
    b, _f = sec.break_view(v, "u", 30, 70, 4)
    assert b.visible == [[(0, 0), (30, 0)], [(34, 0), (64, 0)]] and b.loops == [] and b.face_area == 0.0


# ---- aligned section about any axis -------------------------------------------------------------------
def bracket():  # arm A along -x, arm B of the same size turned 45 degrees about the y axis (it runs down-right); both 20 x 10 x 10 (x, y, z centred on the xz plane)
    a = ft.build([ft.Feature("extrude", "A", {"sketch": rect(-20, -5, 20, 10), "depth": 10})])
    a = _move(a, 0, 0, -5)
    b = ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, -5, 20, 10), "depth": 10})])
    b = _move(b, 0, 0, -5)
    b = sec._rotate_about(b, (0, 0, 0), "y", 45)
    return ft._fuse(a, b)


def _move(shape, dx, dy, dz):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Trsf, gp_Vec
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(dx, dy, dz))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def test_aligned_section_about_the_y_axis_on_a_horizontal_plane():
    solid = bracket()
    plain = dvw.section_view(solid, "z", 0).face_area
    v = sec.aligned_section(solid, "z", 0, (0, 0, 0), 45, 0, rot_axis="y")  # plane z = 0 holds the y axis; B turned back by 45 degrees about it
    assert v.face_area == pytest.approx(20 * 10 + 20 * 10, rel=1e-5)  # arm A plus arm B at its true length
    assert plain == pytest.approx(200 + 5 * math.sqrt(2) * 10, rel=1e-4)  # the plain cut shows B only where it crosses z = 0: 5 sqrt(2) = 7.07 mm of it
    assert v.extent()[2] == pytest.approx(20.0, abs=0.05) and v.extent()[0] == pytest.approx(-20.0, abs=0.05)


def test_aligned_section_about_the_x_axis_cuts_strips_along_v():
    solid = sec._rotate_about(bracket(), (0, 0, 0), "z", 90)  # arms now run along y; the bend line is the x axis
    v = sec.aligned_section(solid, "z", 0, (0, 0, 0), -45, 0, rot_axis="x")  # rotation about +x by +45 undoes B's tilt
    assert v.face_area == pytest.approx(400.0, rel=1e-5)
    e = v.extent()
    assert e[3] == pytest.approx(20.0, abs=0.05) and e[1] == pytest.approx(-20.0, abs=0.05)  # B unfolded along +v, A along -v


def test_aligned_section_checks_its_inputs():
    solid = bracket()
    with pytest.raises(ft.FeatureError):
        sec.aligned_section(solid, "z", 0, (0, 0, 0), 45, 0, rot_axis="z")  # the bend line would run along the plane's normal
    with pytest.raises(ft.FeatureError):
        sec.aligned_section(solid, "z", 0, (0, 0, 3), 45, 0, rot_axis="y")  # pivot off the plane
    with pytest.raises(ft.FeatureError):
        sec.aligned_section(solid, "y", 0, (0, 0), 45, 0, rot_axis="x")  # two numbers only mean a vertical line
    with pytest.raises(ft.FeatureError):
        sec.aligned_section(solid, "q", 0, (0, 0, 0), 45, 0)


def test_aligned_section_on_a_sheet_with_a_horizontal_bend():
    solid = bracket()
    d = dd.new_definition("A3")
    d.views = [{"id": "al", "kind": "section", "style": "aligned", "axis": "z", "at": 0, "pivot": [0, 0, 0], "angle": 45, "mid": 0, "rot_axis": "y", "pos": [200, 150]}]
    d.auto_dims = False
    res = dd.build("p", d, solid)
    assert not res.report["warnings"], res.report
    assert [e for e in res.sheet.entities if e[0] == "line" and e.layer == "HATCH"]
    from axiom.engines import drawing_store as store
    store.apply_view_command(d, "aligned y 0 0,0,0 45 0 x")
    assert d.views[-1]["pivot"] == [0.0, 0.0, 0.0] and d.views[-1]["rot_axis"] == "x"
