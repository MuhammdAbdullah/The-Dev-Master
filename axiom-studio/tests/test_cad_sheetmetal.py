"""Sheet metal engine: every number is checked against a hand calculation."""  # purpose

import math

import pytest

pytest.importorskip("OCP")  # engine missing: skip

from axiom.engines import sheetmetal as sm  # noqa: E402
from axiom.engines.features import FeatureError, bbox, volume  # noqa: E402

RECT = [(0, 0), (100, 0), (100, 60), (0, 60)]  # 100 x 60 plate


def test_bend_allowance_hand_values():  # BA = angle * (R + K*T)
    assert sm.bend_allowance(90, 2.0, 0.4, 1.5) == pytest.approx(math.pi / 2 * (2.0 + 0.6))  # 4.0841
    assert sm.bend_allowance(90, 2.0, 0.4, 1.5) == pytest.approx(4.0841, abs=1e-3)  # number
    assert sm.bend_allowance(180, 1.0, 0.5, 1.0) == pytest.approx(math.pi * 1.5)  # hem
    # deduction: 2*(R+T)*tan(45) - BA = 7 - BA for R=2, T=1.5 at 90 deg
    assert sm.bend_deduction(90, 2.0, 0.4, 1.5) == pytest.approx(7.0 - 4.0841, abs=1e-3)  # BD


def test_plain_plate_volume_and_flat():  # base flange only
    p = sm.SheetMetal.new(RECT, 2.0, "Mild steel")  # K 0.44, min R 2
    assert volume(sm.build(p)) == pytest.approx(100 * 60 * 2.0, rel=1e-9)  # exact
    fp = sm.flat_pattern(p)  # unfold
    assert fp.area_mm2 == pytest.approx(6000.0) and fp.width == pytest.approx(100) and fp.height == pytest.approx(60)  # plate size


def test_edge_flange_90_up_with_half_k():  # K = 0.5: solid volume equals flat area * T exactly
    p = sm.SheetMetal.new(RECT, 2.0, "Mild steel", k_factor=0.5)  # K .5
    p.flanges.append(sm.Flange("front", 20.0, 90.0, 3.0))  # 20 mm leg, R 3
    solid = sm.build(p)  # 3D
    ba = math.pi / 2 * (3.0 + 0.5 * 2.0)  # 6.2832
    fp = sm.flat_pattern(p)  # flat
    assert fp.height == pytest.approx(60 + ba + 20.0)  # sum of straight lengths + BA
    assert fp.area_mm2 == pytest.approx(100 * (60 + ba + 20.0))  # flat area
    assert volume(solid) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # volume = flat area * T
    x0, y0, z0, x1, y1, z1 = bbox(solid)  # extents
    assert y0 == pytest.approx(-(3.0 + 2.0), abs=1e-4)  # outer bend radius sticks out in -y
    assert z1 == pytest.approx(2.0 + 3.0 + 20.0, abs=1e-4)  # plate + R + leg: flange goes up
    assert z0 == pytest.approx(0.0, abs=1e-6)  # nothing below the plate
    assert [b["side"] for b in fp.bends] == ["front"] and fp.bends[0]["allowance"] == pytest.approx(ba)  # bend record


def test_other_k_volume_differs_by_theory():  # geometry is exact, flat pattern uses K
    p = sm.SheetMetal.new(RECT, 2.0, "Mild steel", k_factor=0.4)  # K .4
    p.flanges.append(sm.Flange("back", 15.0, 90.0, 2.0))  # flange
    solid_v = volume(sm.build(p))  # exact solid
    fp = sm.flat_pattern(p)  # flat
    theta, t = math.pi / 2, 2.0  # angle, thickness
    diff = fp.area_mm2 * t - solid_v  # flat minus solid
    assert diff == pytest.approx(theta * t * t * (0.4 - 0.5) * 100, rel=1e-5)  # theta*T^2*(K-0.5)*width


def test_flange_down_and_angle_and_hem():  # direction, 45 degrees and a hem
    p = sm.SheetMetal.new(RECT, 1.5, "Aluminium 5052-H32", k_factor=0.5)  # K .5
    p.flanges.append(sm.Flange("left", 12.0, 45.0, 2.0, "down"))  # down
    solid = sm.build(p)  # 3D
    assert bbox(solid)[2] < -1.0  # went below the plate
    fp = sm.flat_pattern(p)  # flat
    assert volume(solid) == pytest.approx(fp.area_mm2 * 1.5, rel=1e-6)  # volume
    h = sm.SheetMetal.new(RECT, 1.5, "Aluminium 5052-H32", k_factor=0.5)  # hem plate
    h.flanges.append(sm.Flange("right", 8.0, 180.0, 1.5, "up", hem=True))  # hem
    sh = sm.build(h)  # 3D
    assert volume(sh) == pytest.approx(sm.flat_pattern(h).area_mm2 * 1.5, rel=1e-6)  # volume
    assert bbox(sh)[5] == pytest.approx(1.5 + 2 * 1.5 + 1.5, abs=1e-4)  # plate + gap 2R + hem thickness


def test_corner_relief_and_adjacent_flanges():  # adjacent flanges need relief
    p = sm.SheetMetal.new(RECT, 1.5, "Mild steel", k_factor=0.5)  # plate
    p.flanges += [sm.Flange("front", 15.0, 90.0, 1.5), sm.Flange("left", 15.0, 90.0, 1.5)]  # meet at a corner
    with pytest.raises(FeatureError, match="corner relief"):  # message
        sm.build(p)  # refused
    p.relief = 2.0  # add relief
    solid = sm.build(p)  # works
    fp = sm.flat_pattern(p)  # flat
    ba = math.pi / 2 * (1.5 + 0.75)  # allowance
    expected = 6000.0 + (100 - 2.0) * (ba + 15.0) + (60 - 2.0) * (ba + 15.0)  # plate + two strips narrowed by relief
    assert fp.area_mm2 == pytest.approx(expected, rel=1e-6)  # area
    assert volume(solid) == pytest.approx(expected * 1.5, rel=1e-6)  # volume


def test_validation_messages():  # bad inputs say why
    p = sm.SheetMetal.new(RECT, 2.0, "Mild steel")  # plate
    with pytest.raises(FeatureError, match="shorter than 2 x thickness"):  # short flange
        sm.build(sm.SheetMetal(**{**p.__dict__, "flanges": [sm.Flange("front", 3.0, 90.0, 2.0)]}))  # message
    with pytest.raises(FeatureError, match="minimum bend radius"):  # tight
        sm.build(sm.SheetMetal(**{**p.__dict__, "flanges": [sm.Flange("front", 10.0, 90.0, 0.5)]}))  # message
    with pytest.raises(FeatureError, match="K-factor"):  # K out of range
        sm.SheetMetal.new(RECT, 2.0, k_factor=1.5)  # message
    with pytest.raises(FeatureError, match="thickness"):  # no thickness
        sm.SheetMetal.new(RECT, 0.0)  # message
    with pytest.raises(FeatureError, match="closed outline"):  # no outline
        sm.SheetMetal.new([(0, 0), (1, 1)], 1.0)  # message


def test_dxf_export_and_holes(tmp_path):  # DXF content checked
    p = sm.SheetMetal.new(RECT, 2.0, "Mild steel", k_factor=0.5, holes=[(50, 30, 6.0)])  # one hole
    p.flanges.append(sm.Flange("front", 20.0, 90.0, 2.0))  # flange
    fp = sm.flat_pattern(p)  # flat
    assert fp.area_mm2 == pytest.approx(100 * (60 + math.pi / 2 * 3.0 + 20) - math.pi * 9.0, rel=1e-6)  # hole removed
    assert volume(sm.build(p)) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # solid agrees
    path = sm.write_dxf(fp, tmp_path / "flat.dxf")  # write
    text = path.read_text(encoding="ascii")  # content
    assert text.startswith("0\nSECTION") and text.rstrip().endswith("EOF")  # structure
    ents = sm.read_dxf_entities(path)  # parse back
    lines = [e for e in ents if e["type"] == "LINE" and e[8] == "CUT"]  # outline
    assert len(lines) == 4  # one rectangle (collinear edges merged)
    assert sum(math.hypot(e[11] - e[10], e[21] - e[20]) for e in lines) == pytest.approx(2 * (100 + 60 + math.pi / 2 * 3.0 + 20))  # perimeter
    circles = [e for e in ents if e["type"] == "CIRCLE"]  # holes
    assert len(circles) == 1 and circles[0][40] == pytest.approx(3.0) and circles[0][10] == pytest.approx(50.0)  # hole
    assert len([e for e in ents if e.get(8) == "BEND"]) == 1  # one bend line


def test_save_load_roundtrip(tmp_path):  # persistence
    p = sm.SheetMetal.new(RECT, 2.0, "Mild steel", holes=[(10, 10, 4.0)])  # plate
    p.flanges.append(sm.Flange("back", 10.0, 90.0, 2.0))  # flange
    sm.save(tmp_path / "cad" / "sheetmetal.json", p)  # save
    q = sm.load(tmp_path / "cad" / "sheetmetal.json")  # load
    assert q.to_dict() == p.to_dict()  # same
    sm.save(tmp_path / "cad" / "sheetmetal.json", None)  # remove
    assert sm.load(tmp_path / "cad" / "sheetmetal.json") is None  # gone


# ---- workspace wiring ----------------------------------------------------------------
import json  # noqa: E402

from axiom.core.project import Project  # noqa: E402
from axiom.core.settings import ApiKeyStore, Settings  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402
from axiom.ui.context import AppContext  # noqa: E402
from axiom.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture  # a CAD page with a 100 x 60 sketch
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    p = win.pages["cad"]  # page
    s = Sketch(name="Sketch 1")  # sketch
    s.add("rect", 0, 0, 100, 60)  # outline
    s.add("circle", 50, 30, 3.0)  # hole of diameter 6
    p.sketches.append(s)  # drawn
    p.reports = []  # captured reports
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    return p  # page


def test_ribbon_buttons_enabled_and_planned_ones_stay_planned(page):  # honest ribbon
    for name in ("Base flange", "Edge flange", "Hem", "Flatten", "Corner relief"):  # built
        assert page.tool_buttons[name].isEnabled()  # works
    for name in ("Jog", "Sketched bend"):  # not built
        assert not page.tool_buttons[name].isEnabled()  # planned


def test_workflow_in_the_workspace(page):  # base, flange, relief, flatten, reload
    assert not page.add_sm_flange("front", 20.0)  # no base yet
    assert page.reports and "Base flange first" in page.reports[-1][1]  # message
    assert page.add_sm_base("Sketch 1", 2.0, "Mild steel", 0.5)  # plate with a hole
    assert len(page.view.bodies) == 1  # shown
    assert page.add_sm_flange("front", 20.0, 90.0, 3.0)  # flange
    assert not page.add_sm_flange("back", 3.0, 90.0, 3.0)  # too short: refused
    assert "shorter than 2 x thickness" in page.reports[-1][1]  # message
    assert len(page.sheetmetal.flanges) == 1  # part unchanged by the refusal
    ba = math.pi / 2 * 4.0  # R 3 + 0.5 * 2
    expected = (100 * (60 + ba + 20.0) - math.pi * 9.0) * 2.0  # flat volume
    assert volume(page.sm_shape) == pytest.approx(expected, rel=1e-6)  # solid
    assert page.add_sm_flange("left", 15.0, 90.0, 3.0) is False  # corner with the front flange needs relief
    assert "corner relief" in page.reports[-1][1]  # message
    assert page.set_sm_relief(2.0) and page.add_sm_flange("left", 15.0, 90.0, 3.0)  # now fine
    assert page.sm_flatten() and page.sm_flat  # flat view
    assert page.ctx.project.path("cad/flat_pattern.dxf").exists()  # DXF written
    assert page.sm_flatten() and not page.sm_flat  # back to bent
    data = json.loads(page.ctx.project.path("cad/sheetmetal.json").read_text())  # saved
    assert [f["side"] for f in data["sheetmetal"]["flanges"]] == ["front", "left"] and data["sheetmetal"]["relief"] == 2.0  # content
    page._init_sheetmetal()  # as a new session
    assert volume(page.sm_shape) == pytest.approx(volume(sm.build(sm.load(page.ctx.project.path("cad/sheetmetal.json")))))  # same part back
    rows = [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # tree
    assert any(r.startswith("Sheet metal (2 mm Mild steel") for r in rows)  # listed
