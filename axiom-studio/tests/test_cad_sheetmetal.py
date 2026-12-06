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
