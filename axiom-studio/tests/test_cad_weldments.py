"""Weldments engine: profile areas, member volumes, mitre and butt trims, end caps, gussets, weld beads and the cut list, each against a hand calculation."""
import math

import pytest

pytest.importorskip("OCP")

from axiom.engines import weldments as w  # noqa: E402
from axiom.engines.features import FeatureError, volume  # noqa: E402

A40 = 444 - (4 - math.pi) * (6 ** 2 - 3 ** 2)  # SHS 40x40x3: sharp 444 mm2 minus the corner radii Ro = 2t = 6, Ri = 3 (EN 10219 catalogue: 4.21 cm2)


def test_profile_areas_by_hand():
    assert w.profile_area("SHS 40x40x3") == pytest.approx(A40)  # 444 sharp, less (4-pi)(6^2-3^2) for the corner radii 6 and 3
    ro, ri = 6.0, 3.0  # RHS 60x40x3 corner radii
    assert w.profile_area("RHS 60x40x3") == pytest.approx(60 * 40 - 54 * 34 - (4 - math.pi) * (ro ** 2 - ri ** 2))
    # L 50x50x5: two legs minus the shared corner, + root fillet r1 = 7, - two toe fillets r2 = 3.5, each (1 - pi/4) r^2
    assert w.profile_area("L 50x50x5") == pytest.approx(50 * 5 + 45 * 5 + (1 - math.pi / 4) * (7 ** 2 - 2 * 3.5 ** 2))
    # IPE 100: flanges and web, + four root fillets r = 7
    assert w.profile_area("IPE 100") == pytest.approx(2 * 55 * 5.7 + (100 - 2 * 5.7) * 4.1 + 4 * (1 - math.pi / 4) * 7 ** 2)
    assert w.profile_area("FB 50x6") == pytest.approx(300)
    assert w.profile_area("CHS 48.3x3.2") == pytest.approx(math.pi * (24.15 ** 2 - 20.95 ** 2))
    # 420.82 mm2 of steel is 3.303 kg/m
    assert w.profile_mass_per_m("SHS 40x40x3") == pytest.approx(3.3036, rel=1e-4)


# areas in cm2 as printed in the rolled-section catalogues (EN 10219 / 10056 / 10365 / DIN 1026)
CATALOGUE_CM2 = {"SHS 100x100x5": 18.4, "SHS 80x80x6": 16.8, "SHS 150x150x8": 43.2, "L 50x50x5": 4.80, "L 100x100x10": 19.2, "L 40x40x4": 3.08, "L 60x60x6": 6.91, "L 120x80x10": 19.1,
                 "IPE 80": 7.64, "IPE 100": 10.3, "IPE 120": 13.2, "IPE 160": 20.1, "IPE 200": 28.5, "HEA 100": 21.2, "HEA 160": 38.8, "HEA 200": 53.8,
                 "UPN 80": 11.0, "UPN 100": 13.5, "UPN 120": 17.0, "UPN 140": 20.4, "UPN 160": 24.0, "UPN 200": 32.2}


@pytest.mark.parametrize("name,cm2", sorted(CATALOGUE_CM2.items()))
def test_area_and_solid_match_the_catalogue_within_half_a_percent(name, cm2):
    assert w.profile_area(name) == pytest.approx(cm2 * 100, rel=0.005)  # was 1 to 5 % off with sharp corners
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (0, 0, 100)], name)
    assert w.build(wm).members["Member1"].volume == pytest.approx(cm2 * 100 * 100, rel=0.005)  # the OpenCASCADE solid, not only the formula


def test_rounded_profile_perimeter_by_hand():
    # SHS 40x40x3: outer 4*(40-12) straight + 2 pi 6 arcs; inner 4*(34-6) + 2 pi 3
    assert w._loop_perimeter(w.profile_loops("SHS 40x40x3")[0]) == pytest.approx(4 * 28 + 2 * math.pi * 6)
    assert w._loop_perimeter(w.profile_loops("SHS 40x40x3")[1]) == pytest.approx(4 * 28 + 2 * math.pi * 3)


def test_every_library_profile_builds_with_the_right_volume():
    for name in w.PROFILES:
        wm = w.Weldment()
        w.members_from_points(wm, [(0, 0, 0), (0, 0, 100)], name)
        b = w.build(wm)
        assert b.members["Member1"].volume == pytest.approx(w.profile_area(name) * 100, rel=1e-6), name


def test_straight_member_in_any_direction_and_roll():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (300, 400, 0)], "SHS 40x40x3", roll=30)
    b = w.build(wm)
    bm = b.members["Member1"]
    assert bm.length == pytest.approx(500.0, abs=1e-6)
    assert bm.volume == pytest.approx(A40 * 500, rel=1e-9)


def test_mitre_corner_volume_and_lengths():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (1000, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 600, 0)], "SHS 40x40x3")
    b = w.build(wm)
    assert [j.kind for j in b.joints] == ["mitre"]
    a, c = b.members["Member1"], b.members["Member2"]
    # symmetric section: mitred volume equals area x centre-line length
    assert a.volume == pytest.approx(A40 * 1000, rel=1e-7)
    assert c.volume == pytest.approx(A40 * 600, rel=1e-7)
    # long point is half a section width further, short point half a width shorter
    assert a.length == pytest.approx(1000 + 20, abs=1e-6)
    assert a.short == pytest.approx(1000 - 20, abs=1e-6)
    assert a.cut0 == pytest.approx(45.0, abs=1e-6)
    assert a.cut1 == pytest.approx(0.0, abs=1e-6)
    # material cut away by the mitre against a plain 40 x 40 box run to the corner point
    removed = A40 * (1000 + 20) - a.volume
    assert removed == pytest.approx(A40 * 20, rel=1e-7)


def test_mitre_faces_meet_flush_and_do_not_overlap():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 500, 0)], "SHS 40x40x3")
    b = w.build(wm)
    from axiom.engines.features import _fuse
    fused = _fuse(b.members["Member1"].shape, b.members["Member2"].shape)
    assert volume(fused) == pytest.approx(A40 * 1000, rel=1e-6)  # no common volume


def test_mitre_at_60_degrees_cut_angle():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (250, 250 * math.sqrt(3), 0)], "SHS 40x40x3")  # 60 degrees between arms
    b = w.build(wm)
    assert b.joints[0].angle == pytest.approx(60.0)
    # n = (a - b)/|a - b| with a.b = cos 60 gives n.a = sin(30)... = 0.5, so the plane is tilted acos(0.5) = 60 degrees from a square cut
    assert b.members["Member1"].cut0 == pytest.approx(60.0, abs=1e-6)
    assert b.members["Member1"].volume == pytest.approx(A40 * 500, rel=1e-6)


def test_tee_butt_trim_against_envelope():
    wm = w.Weldment()
    w.members_from_points(wm, [(-500, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 400, 0)], "FB 40x5")  # a flat bar, flat in the plane of the corner: well inside the flat top of the run, clear of its rounded corners
    b = w.build(wm)
    assert [j.kind for j in b.joints] == ["tee"]
    # the branch stops on the outside of the run: 20 mm of its 400 mm are inside the run envelope, 40 x 5 x 380 is left
    assert b.members["Member2"].volume == pytest.approx(40 * 5 * 380, rel=1e-7)
    assert b.members["Member1"].volume == pytest.approx(A40 * 1000, rel=1e-9)


def test_trim_extend_moves_end_to_other_axis():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, -300, 0), (0, 300, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(-200, 0, 0), (-50, 0, 0)], "SHS 40x40x3")  # short of the run
    moved = w.trim_extend(wm, "Member2", 1, "Member1")
    assert moved == pytest.approx(50.0)
    assert wm.member("Member2").p1 == pytest.approx((0, 0, 0), abs=1e-9)
    with pytest.raises(FeatureError):
        w.members_from_points(wm, [(0, 0, 100), (0, 100, 100)], "SHS 40x40x3")
        w.trim_extend(wm, "Member3", 1, "Member2")  # parallel to... skew from Member2


def test_end_cap_and_gusset_volumes():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 500, 0)], "SHS 40x40x3")
    wm.corner = "butt"
    wm.caps.append(w.EndCap("Member1", 1, 6.0))
    wm.gussets.append(w.Gusset("Member1", "Member2", 100.0, 80.0, 5.0))
    b = w.build(wm)
    cap = b.caps[0][1]
    assert volume(cap) == pytest.approx((40 * 40 - (4 - math.pi) * 6 ** 2) * 6.0, rel=1e-9)  # full outline (corner radius 6), hollow section is closed
    gus = b.gussets[0][1]
    assert volume(gus) == pytest.approx(0.5 * 100 * 80 * 5.0, rel=1e-9)
    # the gusset rests on the outside of the tubes: nothing in common with them
    from axiom.engines.features import _fuse
    both = _fuse(b.members["Member1"].shape, gus)
    assert volume(both) == pytest.approx(b.members["Member1"].volume + volume(gus), rel=1e-6)


def test_weld_bead_volume_and_summary():
    bead = w.bead_solid((0, 0, 0), (0, 0, 200), (1, 0, 0), (0, 1, 0), 6.0)
    assert volume(bead) == pytest.approx(0.5 * 36 * 200, rel=1e-9)
    welds = [w.Weld("a", "b", 5.0, 100.0), w.Weld("a", "c", 4.0, 50.0, both_sides=True)]
    s = w.weld_summary(welds)
    assert s["volume"] == pytest.approx(0.5 * 25 * 100 + 2 * 0.5 * 16 * 50)
    assert s["length"] == pytest.approx(200.0)
    assert s["mass"] == pytest.approx(s["volume"] * 7850e-9)


def test_cut_list_groups_and_csv(tmp_path):
    wm = w.Weldment()
    for x in (0, 100, 200):  # three identical bars
        w.members_from_points(wm, [(x, 0, 0), (x, 0, 750)], "RHS 60x40x3")
    w.members_from_points(wm, [(0, 100, 0), (0, 100, 1200)], "FB 50x6")
    wm.welds.append(w.Weld("Member1", "Member4", 4.0, 100.0))
    rows = w.write_cut_list(tmp_path / "cut.csv", wm)
    assert len(rows) == 2
    rhs = next(r for r in rows if r.profile.startswith("RHS"))
    assert rhs.quantity == 3 and rhs.length == pytest.approx(750.0)
    area = 60 * 40 - 54 * 34 - (4 - math.pi) * (6 ** 2 - 3 ** 2)  # rounded corners Ro 6, Ri 3
    assert rhs.mass_each == pytest.approx(area * 750 * 7850e-9, rel=1e-6)
    assert rhs.total_length == pytest.approx(2250.0)
    text = (tmp_path / "cut.csv").read_text()
    assert text.splitlines()[0].startswith("Item,Profile")
    assert "TOTAL" in text and "Fillet welds (1)" in text
    total = sum(r.total_mass for r in rows)
    assert f"{total:.3f}" in text
    bom = w.bom_rows(rows, first_item=5)
    assert [r.item for r in bom] == [5, 6] and sum(r.quantity for r in bom) == 4


def test_sketch_lines_become_members_and_save_roundtrip(tmp_path):
    from axiom.engines.sketch import Entity, Sketch
    sk = Sketch("S1", "Top plane", [Entity("rect", 0, 0, 600, 400, id=1)], 2)
    wm = w.Weldment()
    ms = w.members_from_sketch(wm, sk, "SHS 40x40x3")
    assert len(ms) == 4 and sum(m.length for m in ms) == pytest.approx(2000.0)
    b = w.build(wm)
    assert len([j for j in b.joints if j.kind == "mitre"]) == 4
    # a closed rectangular frame of mitred tubes: volume = area x centre-line perimeter
    assert sum(bm.volume for bm in b.members.values()) == pytest.approx(A40 * 2000, rel=1e-6)
    w.save(tmp_path / "w.json", wm)
    again = w.load(tmp_path / "w.json")
    assert [m.name for m in again.members] == [m.name for m in wm.members]


def test_bad_inputs_are_refused():
    with pytest.raises(FeatureError):
        w.profile_loops("nonsense 1")
    with pytest.raises(FeatureError):
        w.profile_loops("SHS 40x40x3", "middle")
    wm = w.Weldment()
    with pytest.raises(FeatureError):
        w.members_from_points(wm, [(0, 0, 0)], "SHS 40x40x3")


def _tee():  # SHS 20x20x2 branch (+Y) on the side of an SHS 40x40x3 run along X: the branch end lies on the flat side face of the run
    wm = w.Weldment()
    w.members_from_points(wm, [(-500, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 400, 0)], "SHS 20x20x2")
    return wm


def test_fillet_bead_is_a_solid_all_round_with_the_pappus_volume():
    wm = _tee()
    wm.welds.append(w.Weld("Member2", "Member1", 4.0, 0.0, False, "all"))
    b = w.build(wm)
    bw = b.welds[0]
    assert bw.shape is not None, bw.note
    # triangle of legs 4: area 8 mm2. Centre-line: 4 straight pieces of 20 - 2*4 = 12 mm and four corner arcs of radius 4;
    # the triangle centroid lies s/3 outside the outline, so on the arcs it runs at radius 4 + 4/3 (Pappus)
    path = 4 * 12 + 2 * math.pi * (4 + 4 / 3)
    assert volume(bw.shape) == pytest.approx(0.5 * 16 * path, rel=1e-3)
    assert bw.volume == pytest.approx(volume(bw.shape), rel=1e-9)
    assert bw.mass == pytest.approx(bw.volume * 7850e-9)
    assert bw.length == pytest.approx(w._loop_perimeter(w.profile_loops("SHS 20x20x2")[0]))
    # the bead is in the assembled shape and lies on the outside: it touches the branch and the run but has no volume in common with them
    from axiom.engines.direct_edit import _common
    assert volume(_common(bw.shape, b.members["Member2"].shape)) == pytest.approx(0.0, abs=1e-3)
    assert volume(_common(bw.shape, b.members["Member1"].shape)) == pytest.approx(0.0, abs=1e-3)
    assert volume(b.shape) == pytest.approx(b.members["Member1"].volume + b.members["Member2"].volume + volume(bw.shape), rel=1e-6)


def test_straight_bead_on_one_side_and_partial_length():
    wm = _tee()
    wm.welds += [w.Weld("Member2", "Member1", 4.0, 0.0, False, "top"), w.Weld("Member2", "Member1", 4.0, 8.0, False, "left")]
    b = w.build(wm)
    assert volume(b.welds[0].shape) == pytest.approx(0.5 * 16 * 12, rel=1e-9)  # the flat of one side is 12 mm
    assert b.welds[0].length == pytest.approx(12.0)
    assert volume(b.welds[1].shape) == pytest.approx(0.5 * 16 * 8, rel=1e-9)  # asked for 8 mm
    assert b.welds[1].length == pytest.approx(8.0)


def test_weld_summary_cut_list_and_bom_use_the_drawn_beads():
    wm = _tee()
    wm.welds.append(w.Weld("Member2", "Member1", 4.0, 0.0, False, "top"))
    b = w.build(wm)
    s = w.weld_summary(wm.welds, b.welds)
    assert s["length"] == pytest.approx(12.0) and s["volume"] == pytest.approx(96.0) and s["drawn"] == 1
    rows = w.cut_list(wm, b)
    text = w.cut_list_csv(rows, wm.welds, b.welds)
    assert "Fillet welds (1)" in text and "drawn" in text and "12.0" in text
    bom = w.bom_rows(rows, 1, s)
    assert "Fillet welds: 12 mm of bead, 96 mm3" in bom[-1].designation


def test_weld_without_a_joint_or_on_a_mitre_stays_an_annotation_with_a_reason():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 500, 0)], "SHS 40x40x3")  # a mitre corner
    w.members_from_points(wm, [(900, 900, 0), (900, 1000, 0)], "SHS 40x40x3")  # touches nothing
    wm.welds += [w.Weld("Member1", "Member2", 4.0, 100.0), w.Weld("Member1", "Member3", 4.0, 100.0)]
    b = w.build(wm)
    assert all(bw.shape is None for bw in b.welds)
    assert "groove" in b.welds[0].note and "no joint" in b.welds[1].note
    assert b.welds[0].volume == pytest.approx(0.5 * 16 * 100)  # formula is still counted
    assert len(b.warnings) == 2
    with pytest.raises(FeatureError):
        wm.welds.append(w.Weld("Member1", "Member2", 4.0, 100.0, False, "diagonal"))
        w.build(wm)


# ---- wave 3: unequal mitres, three members, bends, copes ------------------------------
def _box_of(shape):
    from axiom.engines.mold import bbox
    return bbox(shape)


def test_mitre_of_different_widths_is_flush_at_both_faces():
    from axiom.engines.direct_edit import _common
    from axiom.engines.features import _fuse
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (1000, 0, 0)], "SHS 40x40x3")  # half width 20
    w.members_from_points(wm, [(0, 0, 0), (0, 800, 0)], "SHS 60x60x4")  # half width 30
    b = w.build(wm)
    assert [j.kind for j in b.joints] == ["mitre"]
    a, c = b.members["Member1"], b.members["Member2"]
    # a's outer face is y = -20, b's outer face is x = -30: the outer corner is (-30, -20), the inner corner (30, 20)
    assert _box_of(a.shape)[0] == pytest.approx(-30.0, abs=1e-4)  # a's outer face reaches the outer corner
    assert _box_of(c.shape)[1] == pytest.approx(-20.0, abs=1e-4)  # so does b's
    assert volume(_common(a.shape, c.shape)) == pytest.approx(0.0, abs=1e-3)  # no overlap
    assert volume(_fuse(a.shape, c.shape)) == pytest.approx(a.volume + c.volume, rel=1e-9)  # the two cut faces coincide
    # the plane passes through the middle of the corner, so the centre lines keep their full length
    assert a.volume == pytest.approx(w.profile_area("SHS 40x40x3") * 1000, rel=1e-9)
    assert c.volume == pytest.approx(w.profile_area("SHS 60x60x4") * 800, rel=1e-9)
    assert a.length == pytest.approx(1030.0, abs=1e-4) and c.length == pytest.approx(820.0, abs=1e-4)  # long points: the outer corner is 30 and 20 past the axes' meeting point


def test_mitre_plane_of_equal_widths_is_the_bisector_as_before():
    a = w.Member("a", "SHS 40x40x3", (0, 0, 0), (100, 0, 0))
    b = w.Member("b", "SHS 40x40x3", (0, 0, 0), (0, 100, 0))
    pt, n = w.mitre_plane(a, 0, b, 0, (0, 0, 0))
    assert n == pytest.approx((1 / math.sqrt(2), -1 / math.sqrt(2), 0), abs=1e-9)
    assert sum(nc * pc for nc, pc in zip(n, pt)) == pytest.approx(0.0, abs=1e-9)  # the plane (through the outer corner) contains the meeting point of the axes


def test_three_members_at_a_corner_are_trimmed_by_every_earlier_one():
    from axiom.engines.features import _fuse
    wm = w.Weldment()
    for end in ((500, 0, 0), (0, 500, 0), (0, 0, 500)):  # three flat bars 40 x 5 leave the origin along x, y, z
        w.members_from_points(wm, [(0, 0, 0), end], "FB 40x5")
    b = w.build(wm)
    assert len(b.joints) == 3 and all(j.kind == "butt" for j in b.joints)
    m1, m2, m3 = (b.members[f"Member{i}"] for i in (1, 2, 3))
    # Member1 runs through; Member2 loses its 20 x 20 x 5 overlap with it; Member3 loses what it shares with Member1 (20 x 5 x 2.5)
    # and with Member2 (40 x 2.5 x 2.5), which overlap each other in 20 x 2.5 x 2.5
    assert m1.volume == pytest.approx(100000)
    assert m2.volume == pytest.approx(100000 - 2000)
    assert m3.volume == pytest.approx(100000 - (250 + 250 - 125))
    union = _fuse(_fuse(m1.shape, m2.shape), m3.shape)
    assert volume(union) == pytest.approx(m1.volume + m2.volume + m3.volume, rel=1e-9)  # nothing is counted twice
    assert volume(union) == pytest.approx(300000 - 2000 - 250 - 250 + 125)  # inclusion-exclusion on the three untrimmed bars
    wm.priority = ["Member3", "Member1", "Member2"]  # the order can be changed
    b2 = w.build(wm)
    assert b2.members["Member3"].volume == pytest.approx(100000)
    assert sum(bm.volume for bm in b2.members.values()) == pytest.approx(297625)  # the same union whichever runs through
    assert w.Weldment.from_dict(wm.to_dict()).priority == wm.priority


def test_bent_path_volume_length_and_cut_list_by_hand():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0), (500, 500, 0)], "SHS 40x40x3", bend_radius=100.0)
    assert len(wm.members) == 2 and len(wm.bends) == 1
    assert wm.members[0].p1 == pytest.approx((400, 0, 0)) and wm.members[1].p0 == pytest.approx((500, 100, 0))  # shortened by R tan(45 deg) = 100
    bd = wm.bends[0]
    assert bd.angle == pytest.approx(math.pi / 2) and bd.length == pytest.approx(100 * math.pi / 2)
    assert bd.centre == pytest.approx((400, 100, 0)) and bd.end == pytest.approx((500, 100, 0))
    b = w.build(wm)
    area = w.profile_area("SHS 40x40x3")
    assert b.bends[0].volume == pytest.approx(area * 100 * math.pi / 2, rel=1e-9)  # Pappus: the centroid stays on the axis
    assert sum(bm.volume for bm in b.members.values()) == pytest.approx(area * 800, rel=1e-9)
    rows = w.cut_list(wm, b)
    bent = next(r for r in rows if r.bent)
    assert bent.length == pytest.approx(157.1, abs=0.05) and bent.bent == "R100 x 90.0 deg"
    assert bent.mass_each == pytest.approx(area * 100 * math.pi / 2 * 7850e-9, rel=1e-6)
    assert "bent R100 x 90.0 deg" in w.cut_list_csv(rows)
    assert any("bent R100" in r.designation for r in w.bom_rows(rows))
    again = w.Weldment.from_dict(wm.to_dict())
    assert len(again.bends) == 1 and again.bends[0].radius == 100.0
    with pytest.raises(FeatureError):
        w.members_from_points(w.Weldment(), [(0, 0, 0), (50, 0, 0), (50, 500, 0)], "SHS 40x40x3", bend_radius=100.0)  # the 50 mm leg is shorter than the 100 mm tangent length
    with pytest.raises(FeatureError):
        w.members_from_points(w.Weldment(), [(0, 0, 0), (500, 0, 0), (500, 500, 0)], "SHS 40x40x3", bend_radius=15.0)  # tighter than the section's own half width


def test_bend_extent_by_hand_for_a_quarter_turn():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0), (500, 500, 0)], "SHS 40x40x3", bend_radius=100.0)
    x0, y0, z0, x1, y1, z1 = _box_of(w.build(wm).bends[0].shape)
    # arc from (400, 0) to (500, 100) about (400, 100); the section is 40 wide, so the outer arc has radius 120 and the inner 80
    assert (x0, y0) == pytest.approx((400.0, -20.0), abs=1e-4) and (x1, y1) == pytest.approx((520.0, 100.0), abs=1e-4)
    assert (z0, z1) == pytest.approx((-20.0, 20.0), abs=1e-4)


def test_coped_end_depth_of_a_square_tube_on_a_round_tube():
    wm = w.Weldment()
    w.members_from_points(wm, [(-600, 0, 0), (600, 0, 0)], "CHS 60.3x3.6")  # run along X
    w.members_from_points(wm, [(0, 0, 0), (0, 400, 0)], "SHS 20x20x2")  # branch along +Y, 20 wide
    b = w.build(wm)
    assert [j.kind for j in b.joints] == ["tee"]
    r = 30.15
    # the cut follows y^2 + z^2 = r^2: the branch reaches y = r only in the middle of its side faces (z = 0) and y = sqrt(r^2 - 100) on its top and bottom faces (z = +-10)
    assert b.members["Member2"].cope0 == pytest.approx(r - math.sqrt(r * r - 100), abs=0.02)  # 1.707 mm
    assert any("coped" in n for n in b.members["Member2"].notes)
    assert b.members["Member2"].length == pytest.approx(400.0 - math.sqrt(r * r - 100), abs=0.02)  # the bar is cut to its long point, on the top and bottom faces (371.56 mm)
    assert b.members["Member2"].length - (400.0 - r) == pytest.approx(b.members["Member2"].cope0, abs=0.02)  # the short point, in the middle of the side faces, is the cope depth shorter
