"""Sheet metal wave 3: jog, sketched bend, several flanges per edge, flanges on flanges, holes and slots in flanges, click-picked edges, flat-pattern check, DXF bend table, material minimums. Every number is checked against a hand calculation."""  # purpose

import math

import pytest

pytest.importorskip("OCP")  # engine missing: skip

from axiom.engines import sheetmetal as sm  # noqa: E402
from axiom.engines.features import FeatureError, bbox, volume  # noqa: E402

RECT = [(0, 0), (100, 0), (100, 60), (0, 60)]  # 100 x 60 plate, edge 1 = front (y = 0)


def _plate(t=2.0, k=0.5, material="Mild steel", **kw):  # a plate with a chosen K
    return sm.SheetMetal.new(RECT, t, material, k_factor=k, **kw)  # plate


# ---- jog ---------------------------------------------------------------------------------
def test_jog_incline_hand_value():  # s = (H - 2*rho*(1-cos a)) / sin a with rho = R + T/2
    s = sm.jog_incline(2.0, 2.0, 45.0, 10.0)  # rho = 3
    assert s == pytest.approx((10 - 6 * (1 - math.cos(math.radians(45)))) / math.sin(math.radians(45)))  # formula
    assert s == pytest.approx(11.657, abs=1e-3)  # hand number
    assert sm.jog_incline(2.0, 2.0, 90.0, 20.0) == pytest.approx(14.0)  # 20 - 6
    with pytest.raises(FeatureError, match="too small"):  # the two arcs alone rise 6 mm at 90 deg
        sm.jog_incline(2.0, 2.0, 90.0, 5.0)  # message


def test_jog_flange_geometry_flat_and_volume():  # lead 5, 45 deg, height 10, leg 20, R 2, T 2, K .5
    p = _plate()  # K .5: volume equals flat area x T
    p.flanges.append(sm.Flange("front", 20.0, 45.0, 2.0, "up", kind="jog", height=10.0, lead=5.0))  # jog
    s = sm.jog_incline(2.0, 2.0, 45.0, 10.0)  # 11.657
    ba = math.radians(45) * (2.0 + 0.5 * 2.0)  # 2.3562 per bend
    fp = sm.flat_pattern(p)  # unfold
    assert [b["direction"] for b in fp.bends] == ["up", "down"]  # two opposite bends
    assert fp.bends[0]["allowance"] == pytest.approx(2.3562, abs=1e-3)  # BA
    assert fp.height == pytest.approx(60 + 5 + 2 * ba + s + 20)  # blank length: plate + lead + 2 BA + sloping part + leg = 101.37
    assert fp.height == pytest.approx(101.37, abs=0.01)  # hand number
    solid = sm.build(p)  # 3D
    assert volume(solid) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # K .5: exact
    x0, y0, z0, x1, y1, z1 = bbox(solid)  # extents
    assert z1 == pytest.approx(2.0 + 10.0, abs=1e-4)  # second flat part sits H above the plate (top face = 12)
    assert z0 == pytest.approx(0.0, abs=1e-6)  # nothing below
    run = 5 + 2 * 3.0 * math.sin(math.radians(45)) + s * math.cos(math.radians(45)) + 20  # horizontal run: lead + 2*rho*sin + s*cos + leg
    assert y0 == pytest.approx(-run, abs=1e-3)  # far end 37.485 beyond the edge
    d = _plate(); d.flanges.append(sm.Flange("front", 20.0, 45.0, 2.0, "down", kind="jog", height=10.0))  # jog down
    assert bbox(sm.build(d))[2] == pytest.approx(-10.0, abs=1e-4)  # bottom face H below the plate


def test_jog_validation():  # angle and height rules
    p = _plate()
    p.flanges.append(sm.Flange("front", 20.0, 120.0, 2.0, kind="jog", height=10.0))  # too steep
    with pytest.raises(FeatureError, match="at most 90"):
        sm.build(p)  # message
    p.flanges = [sm.Flange("front", 20.0, 90.0, 2.0, kind="jog", height=5.0)]  # arcs rise 6
    with pytest.raises(FeatureError, match="too small"):
        sm.build(p)  # message


# ---- sketched bend ------------------------------------------------------------------------
def test_sketched_bend_90_hand_values():  # line x = 40, fixed side x < 40, R 3, T 2, K .4: BA = pi/2 * (3 + .8) = 5.969
    p = _plate(k=0.4)
    p.sketched.append(sm.SketchedBend((40, 0), (40, 60), 90.0, 3.0, "up", "left"))  # fixed = left of the upward line = x < 40
    fp = sm.flat_pattern(p)  # blank stays the plate
    ba = math.pi / 2 * (3.0 + 0.4 * 2.0)  # 5.9690
    assert ba == pytest.approx(5.969, abs=1e-3)
    assert fp.bends[0]["allowance"] == pytest.approx(ba) and fp.bends[0]["kind"] == "sketched"  # record
    assert (fp.width, fp.height) == (pytest.approx(100.0), pytest.approx(60.0))  # blank size unchanged
    assert fp.bend_lines[0] == pytest.approx((40.0, 0.0, 40.0, 60.0))  # centre line on the sketched line
    solid = sm.build(p)  # 3D
    x0, y0, z0, x1, y1, z1 = bbox(solid)  # extents
    leg = 100 - (40 + ba / 2)  # flat length of the moving part = 57.0155
    assert z1 == pytest.approx(2.0 + 3.0 + leg, abs=1e-4)  # moving part stands up from the bend end (z = T + R)
    assert x0 == pytest.approx(0.0, abs=1e-6)  # fixed side untouched
    assert x1 == pytest.approx(40 - ba / 2 + 3.0 + 2.0, abs=1e-4)  # outside of the leg: end of fixed part + R + T
    exact = 100 * 60 * 2.0  # K = .5 would give exactly this
    gap = fp.volume_mm3 - volume(solid)  # flat minus solid
    assert gap == pytest.approx(math.pi / 2 * 4.0 * (0.4 - 0.5) * 60, rel=1e-5)  # angle*T^2*(K-.5)*width = -37.70
    assert fp.volume_mm3 == pytest.approx(exact)  # blank volume


@pytest.mark.parametrize("angle", [30.0, 120.0, 180.0])  # any angle up to 180
def test_sketched_bend_any_angle_k_half_volume(angle):  # K .5: solid volume equals the blank volume
    p = _plate()
    p.sketched.append(sm.SketchedBend((40, 0), (40, 60), angle, 2.0, "down", "left"))  # bends down
    solid = sm.build(p)  # 3D
    assert volume(solid) == pytest.approx(100 * 60 * 2.0, rel=1e-6)  # volume of the blank
    assert bbox(solid)[2] < -1.0  # went below the plate


def test_sketched_bend_with_flange_on_moving_side_and_errors():  # a flange on the folding part folds with it
    p = _plate()
    p.sketched.append(sm.SketchedBend((40, 0), (40, 60), 90.0, 2.0, "up", "left"))  # fold up
    p.flanges.append(sm.Flange("right", 15.0, 90.0, 2.0, "up"))  # on the moving part (x = 100)
    solid = sm.build(p)  # 3D
    fp = sm.flat_pattern(p)  # unfold
    assert volume(solid) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # K .5
    assert len(fp.bends) == 2  # flange bend and sketched bend
    q = _plate()
    q.sketched.append(sm.SketchedBend((0, 0), (100, 60), 90.0, 2.0))  # slanted line: bend zone ends are oblique
    with pytest.raises(FeatureError, match="not rectangular"):
        sm.build(q)  # message
    h = _plate(holes=[(40, 30, 6.0)])  # hole in the bend zone
    h.sketched.append(sm.SketchedBend((40, 0), (40, 60), 90.0, 2.0))
    with pytest.raises(FeatureError, match="hole"):
        sm.build(h)  # message
    c = _plate()
    c.sketched.append(sm.SketchedBend((40, 0), (40, 60), 90.0, 2.0))
    c.flanges.append(sm.Flange("front", 15.0, 90.0, 2.0))  # front flange spans the bend zone
    with pytest.raises(FeatureError, match="crosses the bend zone"):
        sm.build(c)  # message
    r = _plate()
    r.sketched.append(sm.SketchedBend((40, 0), (40, 60), 90.0, 0.5))  # tighter than the minimum radius
    with pytest.raises(FeatureError, match="minimum bend radius"):
        sm.build(r)  # message


# ---- several flanges on one edge, chains, relief ----------------------------------------------
def test_two_flanges_on_one_edge_split_ranges():  # front edge: 10..40 and 60..90 mm
    p = _plate()
    p.flanges += [sm.Flange("front", 20.0, 90.0, 2.0, u0=10.0, u1=40.0), sm.Flange("front", 15.0, 90.0, 2.0, u0=60.0, u1=90.0)]  # two tabs
    ba = math.pi / 2 * (2.0 + 1.0)  # 4.712
    fp = sm.flat_pattern(p)  # unfold
    assert fp.area_mm2 == pytest.approx(6000 + 30 * (ba + 20) + 30 * (ba + 15), rel=1e-6)  # plate + two strips
    solid = sm.build(p)  # 3D
    assert volume(solid) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # K .5
    assert len(fp.bends) == 2 and fp.bends[0]["width"] == pytest.approx(30.0)  # two bends
    p.flanges[1].u0 = 35.0  # overlaps the first
    with pytest.raises(FeatureError, match="overlap"):
        sm.build(p)  # message


def test_touching_flanges_on_one_edge_need_relief_and_gap_rule():
    p = _plate()
    p.flanges += [sm.Flange("front", 20.0, 90.0, 2.0, u0=0.0, u1=50.0), sm.Flange("front", 20.0, 90.0, 2.0, u0=50.0, u1=100.0)]  # touch at 50
    with pytest.raises(FeatureError, match="corner relief of at least 2 mm"):  # proposed value in the message
        sm.build(p)  # message
    p.relief = 2.0  # relief
    fp = sm.flat_pattern(p)  # each loses 1 mm at the joint
    ba = math.pi / 2 * 3.0
    assert fp.area_mm2 == pytest.approx(6000 + 2 * 49 * (ba + 20), rel=1e-6)  # two strips of 49
    assert volume(sm.build(p)) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # solid
    p.relief = 0.0
    p.flanges[1].u0 = 51.0  # gap of 1 mm: below the 2 mm minimum for 2 mm steel
    with pytest.raises(FeatureError, match="only 1 mm apart"):
        sm.build(p)  # message


def test_flange_on_flange_chain():  # front flange 90 up, then a 90 deg return flange at its end (a C channel)
    p = _plate()
    p.flanges += [sm.Flange("front", 20.0, 90.0, 2.0), sm.Flange("flange 1", 15.0, 90.0, 2.0, parent=1)]  # chain
    ba = math.pi / 2 * 3.0
    fp = sm.flat_pattern(p)  # unfold
    assert fp.height == pytest.approx(60 + 2 * ba + 20 + 15)  # one straight strip: 60 + 2 BA + 35 = 104.42
    assert fp.height == pytest.approx(104.425, abs=1e-3)  # hand number
    assert [b["number"] for b in fp.bends] == [1, 2]  # numbered along the chain
    solid = sm.build(p)  # 3D
    assert volume(solid) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # K .5
    assert bbox(solid)[5] == pytest.approx(2 + 2 + 20 + 2 + 2, abs=1e-4)  # first leg up to z = T + R + 20 = 24, outer radius of the return bend adds R + T
    p.flanges[1].parent = 2  # continues itself
    with pytest.raises(FeatureError, match="earlier flange"):
        sm.build(p)  # message


def test_chain_child_on_part_of_the_width():  # child covers 10 mm of the 40 mm wide parent
    p = _plate()
    p.flanges += [sm.Flange("front", 20.0, 90.0, 2.0, u0=10.0, u1=50.0), sm.Flange("flange 1", 12.0, 90.0, 2.0, parent=1, u0=5.0, u1=15.0)]  # narrow child
    ba = math.pi / 2 * 3.0
    fp = sm.flat_pattern(p)  # unfold
    assert fp.area_mm2 == pytest.approx(6000 + 40 * (ba + 20) + 10 * (ba + 12), rel=1e-6)  # strips
    assert volume(sm.build(p)) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # solid


def test_corner_relief_proposal():  # the engine proposes a relief from the material table
    p = _plate()
    assert sm.min_relief(p) == pytest.approx(2.0) and sm.propose_relief(p) == pytest.approx(2.0)  # steel: 1.0 x T
    a = sm.SheetMetal.new(RECT, 3.0, "Aluminium 6061-T6")  # 1.5 x T = 4.5
    assert sm.propose_relief(a) == pytest.approx(4.5)  # hand number
    p.flanges += [sm.Flange("front", 15.0, 90.0, 2.0), sm.Flange("left", 15.0, 90.0, 2.0)]  # corner
    with pytest.raises(FeatureError, match="proposed 2 mm"):
        sm.build(p)  # message
    p.relief = 1.0  # below the minimum for 2 mm steel
    with pytest.raises(FeatureError, match="below the minimum"):
        sm.build(p)  # message


# ---- holes and slots in flange faces ------------------------------------------------------------
def _point_in_solid(shape, x, y, z, r=0.2):  # volume of the solid inside a small box around a point
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    box = BRepPrimAPI_MakeBox(gp_Pnt(x - r, y - r, z - r), 2 * r, 2 * r, 2 * r).Shape()  # probe
    return volume(BRepAlgoAPI_Common(shape, box).Shape())  # overlap


def test_hole_and_slot_in_a_flange_face():  # front flange, R 3, T 2: leg stands at y between -5 and -3, from z = 5 up
    p = _plate()
    p.flanges.append(sm.Flange("front", 30.0, 90.0, 3.0, holes=[(10.0, 30.0, 5.0)], slots=[(22.0, 70.0, 4.0, 12.0)]))  # hole at u 10, v 30; slot at u 22, v 70
    solid = sm.build(p)  # 3D
    ba = math.pi / 2 * 4.0
    fp = sm.flat_pattern(p)  # unfold
    plain = _plate(); plain.flanges.append(sm.Flange("front", 30.0, 90.0, 3.0))  # same without cut-outs
    slot_area = math.pi * 4 * 4 / 4 + 4.0 * (12.0 - 4.0)  # stadium: circle of d 4 + 4 x 8
    assert slot_area == pytest.approx(12.566 + 32.0, abs=1e-3)  # hand number
    assert fp.area_mm2 == pytest.approx(100 * (60 + ba + 30) - math.pi * 6.25 - slot_area, rel=1e-6)  # hole and slot removed
    assert volume(solid) == pytest.approx(fp.area_mm2 * 2.0, rel=1e-6)  # K .5
    assert volume(sm.build(plain)) - volume(solid) == pytest.approx((math.pi * 6.25 + slot_area) * 2.0, rel=1e-6)  # volume of the cut-outs
    # position in 3D: the hole axis runs along y through x = 30, z = T + R + u = 15
    assert _point_in_solid(solid, 30.0, -4.0, 15.0) == pytest.approx(0.0, abs=1e-9)  # empty in the hole
    assert _point_in_solid(solid, 30.0, -4.0, 22.0) == pytest.approx(0.4 ** 3, rel=1e-6)  # full metal between the hole and the slot
    assert _point_in_solid(solid, 70.0, -4.0, 27.0) == pytest.approx(0.0, abs=1e-9)  # slot centre: u 22 -> z = 5 + 22
    assert _point_in_solid(solid, 74.0, -4.0, 27.0) == pytest.approx(0.0, abs=1e-9)  # still inside the 12 mm long slot (64 to 76 along x)
    assert _point_in_solid(solid, 78.0, -4.0, 27.0) == pytest.approx(0.4 ** 3, rel=1e-6)  # beyond its end
    # position in the flat pattern: x = v, y = -(BA + u)
    assert any(abs(x - 30.0) < 1e-6 and abs(y + (ba + 10.0)) < 1e-6 and d == 5.0 for x, y, d in fp.holes)  # hole
    cx, cy, d, ln, phi = fp.slots[0]  # slot
    assert (cx, cy, d, ln) == (pytest.approx(70.0), pytest.approx(-(ba + 22.0)), 4.0, 12.0) and phi == pytest.approx(0.0)  # along the edge direction


def test_hole_outside_the_leg_is_refused_and_close_hole_warns():
    p = _plate()
    p.flanges.append(sm.Flange("front", 20.0, 90.0, 2.0, holes=[(18.0, 30.0, 6.0)]))  # reaches u = 21 > 20
    with pytest.raises(FeatureError, match="not inside"):
        sm.build(p)  # message
    p.flanges[0].holes = [(5.0, 30.0, 6.0)]  # 2 mm from the bend: under 2 x T
    assert any("closer than 2 x thickness" in w for w in sm.validate(p))  # advice


# ---- material table -----------------------------------------------------------------------------------
def test_material_table_minimum_flange_and_radius():
    a = sm.SheetMetal.new(RECT, 2.0, "Aluminium 6061-T6", k_factor=0.45)  # min radius 6, min flange 3T + R
    assert a.min_radius == pytest.approx(6.0)
    a.flanges.append(sm.Flange("front", 11.0, 90.0, 6.0))  # 11 < 3*2 + 6 = 12
    with pytest.raises(FeatureError, match="minimum 12 mm"):
        sm.build(a)  # message
    a.flanges[0].length = 12.0  # exactly the minimum
    assert volume(sm.build(a)) > 12000.0  # builds


# ---- flat check mode -----------------------------------------------------------------------------------------
def test_flat_check_three_bends_report():  # front flange 90 (1 bend) + back jog 45 (2 bends)
    p = _plate(k=0.4)
    p.flanges += [sm.Flange("front", 20.0, 90.0, 3.0), sm.Flange("back", 20.0, 45.0, 2.0, kind="jog", height=10.0)]  # three bends
    rep = sm.flat_check(p)  # report
    assert [r["number"] for r in rep["bends"]] == [1, 2, 3]  # three bends
    ba1 = math.pi / 2 * (3.0 + 0.4 * 2.0)  # 5.969
    ba2 = math.pi / 4 * (2.0 + 0.4 * 2.0)  # 2.199
    assert [r["blank_length"] for r in rep["bends"]] == pytest.approx([ba1, ba2, ba2], abs=1e-9)  # blank length per bend
    assert rep["total_bend_blank_length"] == pytest.approx(5.969 + 2 * 2.199, abs=2e-3)  # 10.367 mm
    # K = .4 is 0.1 below .5 in every bend: gap = sum(angle) * T^2 * (K - .5) * width = pi * 4 * (-0.1) * 100 = -125.66 mm3
    assert rep["predicted_volume_gap_mm3"] == pytest.approx(-40.0 * math.pi, rel=1e-9)  # hand number
    assert rep["volume_gap_mm3"] == pytest.approx(-125.664, abs=5e-3)  # flat minus solid
    assert rep["ok"] and rep["blank_height"] == pytest.approx(60 + (ba1 + 20) + (2 * ba2 + sm.jog_incline(2.0, 2.0, 45.0, 10.0) + 20), abs=1e-6)  # blank length both ways
    text = sm.format_flat_check(rep)  # text
    assert "B3 jog on back: DOWN 45 deg" in text and "They agree." in text and "-125.664" in text  # content
    half = _plate(k=0.5)
    half.flanges = [sm.Flange("front", 20.0, 90.0, 3.0), sm.Flange("back", 20.0, 45.0, 2.0, kind="jog", height=10.0)]
    assert sm.flat_check(half)["volume_gap_mm3"] == pytest.approx(0.0, abs=1e-6)  # K .5: volumes agree exactly
    assert "solid_volume_mm3" in sm.flat_check(half, with_solid=False)  # no kernel boolean needed for the bend numbers


# ---- DXF -----------------------------------------------------------------------------------------------
def test_dxf_has_bend_lines_direction_angle_text_and_table(tmp_path):
    p = _plate()
    p.flanges += [sm.Flange("front", 20.0, 90.0, 3.0, slots=[(10.0, 50.0, 4.0, 10.0)]), sm.Flange("back", 20.0, 45.0, 2.0, kind="jog", height=10.0)]  # three bends and a slot
    fp = sm.flat_pattern(p)  # unfold
    path = sm.write_dxf(fp, tmp_path / "f.dxf")  # write
    ents = sm.read_dxf_entities(path)  # parse back
    assert len([e for e in ents if e["type"] == "LINE" and e[8] == "BEND"]) == 3  # one line per bend
    labels = [e[1] for e in ents if e["type"] == "TEXT" and e[8] == "BENDTEXT"]  # labels
    assert labels == ["B1 UP 90 deg R3", "B2 UP 45 deg R2", "B3 DOWN 45 deg R2"]  # direction and angle
    table = [e[1] for e in ents if e["type"] == "TEXT" and e[8] == "TABLE"]  # table
    assert table[0].startswith("BEND TABLE") and sum(t.startswith("B") and "BA" in t for t in table) == 3  # a row per bend
    ba = math.pi / 2 * (3.0 + 0.5 * 2.0)  # 6.283
    assert any(f"BA {ba:.3f}" in t for t in table)  # allowance in the table
    assert len([e for e in ents if e["type"] == "ARC"]) == 2 and len([e for e in ents if e["type"] == "LINE" and e[8] == "CUT"]) >= 6  # slot outline: two arcs, two sides
    xs = [e[10] for e in ents if e["type"] == "TEXT" and e[8] == "TABLE"]  # table position
    assert min(xs) > fp.bbox[2]  # beside the blank


# ---- click-picked edge ------------------------------------------------------------------------------------------
def test_picked_edge_defines_the_flange_edge():  # uses the wave-1 picking topology of the built plate
    from axiom.engines import picking as pk
    p = _plate()
    topo = pk.Topology(sm.build(p))  # numbered edges of the plate
    found = {}
    for e in topo.edges:  # every straight edge along the faces
        if e.type == "line" and e.direction is not None and abs(e.direction[2]) < 1e-6 and abs(e.centre[2]) < 1e-6:  # bottom face edges
            found[tuple(round(c, 3) for c in e.centre[:2])] = e  # by centre
    assert sm.edge_from_pick(p, found[(50.0, 0.0)])[0] == "edge 1"  # front
    assert sm.edge_from_pick(p, found[(100.0, 30.0)]) == ("edge 2", None, None)  # right, whole edge
    assert sm.edge_from_pick(p, found[(50.0, 60.0)])[0] == "edge 3"  # back
    assert sm.edge_from_pick(p, found[(0.0, 30.0)])[0] == "edge 4"  # left
    vertical = next(e for e in topo.edges if e.type == "line" and abs(e.direction[2]) > 0.9)  # across the thickness
    with pytest.raises(FeatureError, match="across the thickness"):
        sm.edge_from_pick(p, vertical)  # message
    partial = pk.EdgeInfo(0, "line", 40.0, (40.0, 0.0, 2.0), (1.0, 0.0, 0.0))  # a 40 mm piece of the front edge, from 20 to 60
    assert sm.edge_from_pick(p, partial) == ("edge 1", 20.0, 60.0)  # range from the pick
    with pytest.raises(FeatureError, match="curved"):
        sm.edge_from_pick(p, pk.EdgeInfo(0, "circle", 5.0, (1, 1, 0), None, 2.0))  # message
    with pytest.raises(FeatureError, match="not on the outline"):
        sm.edge_from_pick(p, pk.EdgeInfo(0, "line", 10.0, (50.0, 20.0, 2.0), (1.0, 0.0, 0.0)))  # inside the plate


def test_save_load_roundtrip_with_new_fields(tmp_path):
    p = _plate()
    p.flanges += [sm.Flange("front", 20.0, 90.0, 3.0, u0=10.0, u1=60.0, holes=[(8.0, 20.0, 4.0)], slots=[(12.0, 30.0, 3.0, 8.0)]), sm.Flange("flange 1", 15.0, 90.0, 2.0, parent=1), sm.Flange("back", 20.0, 45.0, 2.0, kind="jog", height=10.0, lead=2.0)]
    p.sketched.append(sm.SketchedBend((40, 0), (40, 60), 90.0, 2.0, "up", "left"))
    sm.save(tmp_path / "s.json", p)  # save
    q = sm.load(tmp_path / "s.json")  # load
    assert q.to_dict() == p.to_dict()  # same
    old = p.to_dict()  # an older file has none of the new fields
    for f in old["flanges"]:
        for k in ("u0", "u1", "parent", "kind", "height", "lead", "holes", "slots"):
            f.pop(k)
    old.pop("sketched")
    assert sm.SheetMetal.from_dict(old).flanges[0].kind == "flange"  # defaults


# ---- workspace wiring ------------------------------------------------------------------------------------------
from axiom.core.project import Project  # noqa: E402
from axiom.core.settings import ApiKeyStore, Settings  # noqa: E402
from axiom.engines.picking import Pick  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402
from axiom.ui.context import AppContext  # noqa: E402
from axiom.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture  # a CAD page with a 100 x 60 outline sketch and a bend-line sketch
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    pg = win.pages["cad"]  # page
    s = Sketch(name="Sketch 1")  # outline
    s.add("rect", 0, 0, 100, 60)
    pg.sketches.append(s)
    b = Sketch(name="Bend line")  # one straight line
    b.add("line", 40, 0, 40, 60)
    pg.sketches.append(b)
    pg.reports = []  # captured reports
    pg.ctx.report = lambda level, msg, ws="": pg.reports.append((level, msg))  # capture Problems entries
    return pg  # page


def _sm_rows(pg):  # tree rows below the sheet metal heading
    root = pg.tree.topLevelItem(0)
    for i in range(root.childCount()):
        if root.child(i).text(0).startswith("Sheet metal ("):
            return [root.child(i).child(j).text(0) for j in range(root.child(i).childCount())]
    return []


def _click_edge(pg, centre):  # click the straight plate edge whose centre is at `centre` in the drawn sheet metal body
    topo = pg._topos["sheetmetal"]  # numbering of the drawn body
    idx = next(e.index for e in topo.edges if e.type == "line" and all(abs(a - b) < 1e-6 for a, b in zip(e.centre, centre)))  # edge
    pg.view.selection = [Pick("sheetmetal", "edge", idx)]  # as a click does


def test_workspace_picked_edge_then_flange_on_that_edge(page):  # the click defines the flange edge
    assert page.add_sm_base("Sketch 1", 2.0, "Mild steel", 0.5)  # plate
    assert "sheetmetal" in page._topos and page.view.body_keys == ["sheetmetal"]  # the body is pickable
    assert not page.add_sm_flange("picked", 20.0, 90.0, 3.0)  # nothing clicked: refused with a message
    assert "click one straight edge" in page.reports[-1][1]
    _click_edge(page, (100.0, 30.0, 0.0))  # right edge, bottom face
    assert page.add_sm_flange("picked", 20.0, 90.0, 3.0)  # flange on it
    assert page.sheetmetal.flanges[0].side == "edge 2" and page.sheetmetal.flanges[0].u0 is None  # whole edge
    assert bbox(sm.build(page.sheetmetal))[3] == pytest.approx(100 + 3 + 2, abs=1e-4)  # outside of the bend sticks out in +x
    _click_edge(page, (50.0, 0.0, 0.0))  # front edge
    assert page.add_sm_jog("picked", 10.0, 45.0, 2.0, 20.0, 0.0, "up", u0=10.0, u1=50.0)  # jog on part of it
    assert [f.kind for f in page.sheetmetal.flanges] == ["flange", "jog"] and page.sheetmetal.flanges[1].u1 == 50.0
    assert page.add_sm_flange("front", 15.0, 90.0, 2.0, u0=60.0, u1=90.0)  # second split range on the same edge
    assert len(page.sheetmetal.flanges) == 3
    _click_edge(page, (100.0, 30.0, 0.0))  # a plate edge that is not drawn whole any more still resolves
    page.view.selection = [Pick("sheetmetal", "face", 0)]  # a face is not an edge
    assert not page.add_sm_flange("picked", 20.0, 90.0, 3.0)  # message
    assert any(r.startswith("Jog edge 1 10 to 50 mm") for r in _sm_rows(page))  # listed with its range


def test_workspace_sketched_bend_chain_and_flat_check(page):
    assert page.add_sm_base("Sketch 1", 2.0, "Mild steel", 0.4)  # K .4
    assert page.add_sm_sketched_bend("Bend line", 90.0, 3.0, "up", "left")  # bend along the sketched line
    ba = math.pi / 2 * (3.0 + 0.4 * 2.0)
    assert bbox(sm.build(page.sheetmetal))[5] == pytest.approx(2.0 + 3.0 + (100 - 40 - ba / 2), abs=1e-4)  # folded plate stands up
    assert not page.add_sm_sketched_bend("Sketch 1", 90.0, 3.0)  # a closed outline has no free line
    assert "exactly one straight line" in page.reports[-1][1]
    assert page.add_sm_flange("front", 12.0, 90.0, 3.0, u0=0.0, u1=30.0)  # flange on the fixed side
    assert page.add_sm_flange("front", 10.0, 90.0, 3.0, parent=1)  # chain: flange on the flange
    rep = page.sm_flat_check()  # check mode
    assert rep["ok"] and [r["kind"] for r in rep["bends"]] == ["flange", "flange", "sketched"]  # three bends
    assert rep["total_bend_blank_length"] == pytest.approx(3 * ba, abs=1e-9)  # all three are 90 deg R3 at K .4: 3 x 5.969
    assert rep["volume_gap_mm3"] == pytest.approx(math.pi / 2 * 4.0 * (0.4 - 0.5) * (30 + 30 + 60), rel=1e-5)  # sum of angle x T^2 x (K-.5) x width = -75.4
    assert page.sm_flatten() and page.ctx.project.path("cad/flat_pattern.dxf").exists()  # DXF
    assert any(r.startswith("Sketched bend (90") for r in _sm_rows(page))  # listed
