"""Weldments engine: profile areas, member volumes, mitre and butt trims, end caps, gussets, weld beads and the cut list, each against a hand calculation."""
import math

import pytest

pytest.importorskip("OCP")

from axiom.engines import weldments as w  # noqa: E402
from axiom.engines.features import FeatureError, volume  # noqa: E402


def test_profile_areas_by_hand():
    assert w.profile_area("SHS 40x40x3") == pytest.approx(40 * 40 - 34 * 34)  # 444
    assert w.profile_area("RHS 60x40x3") == pytest.approx(60 * 40 - 54 * 34)
    assert w.profile_area("L 50x50x5") == pytest.approx(50 * 5 + 45 * 5)  # two legs minus the shared corner
    assert w.profile_area("IPE 100") == pytest.approx(2 * 55 * 5.7 + (100 - 2 * 5.7) * 4.1)
    assert w.profile_area("UPN 100") == pytest.approx(2 * 50 * 8.5 + (100 - 17) * 6)
    assert w.profile_area("FB 50x6") == pytest.approx(300)
    assert w.profile_area("CHS 48.3x3.2") == pytest.approx(math.pi * (24.15 ** 2 - 20.95 ** 2))
    # 444 mm2 of steel is 3.485 kg/m
    assert w.profile_mass_per_m("SHS 40x40x3") == pytest.approx(3.4854, rel=1e-4)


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
    assert bm.volume == pytest.approx(444 * 500, rel=1e-9)


def test_mitre_corner_volume_and_lengths():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (1000, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 600, 0)], "SHS 40x40x3")
    b = w.build(wm)
    assert [j.kind for j in b.joints] == ["mitre"]
    a, c = b.members["Member1"], b.members["Member2"]
    # symmetric section: mitred volume equals area x centre-line length
    assert a.volume == pytest.approx(444 * 1000, rel=1e-7)
    assert c.volume == pytest.approx(444 * 600, rel=1e-7)
    # long point is half a section width further, short point half a width shorter
    assert a.length == pytest.approx(1000 + 20, abs=1e-6)
    assert a.short == pytest.approx(1000 - 20, abs=1e-6)
    assert a.cut0 == pytest.approx(45.0, abs=1e-6)
    assert a.cut1 == pytest.approx(0.0, abs=1e-6)
    # material cut away by the mitre against a plain 40 x 40 box run to the corner point
    removed = 444 * (1000 + 20) - a.volume
    assert removed == pytest.approx(444 * 20, rel=1e-7)


def test_mitre_faces_meet_flush_and_do_not_overlap():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 500, 0)], "SHS 40x40x3")
    b = w.build(wm)
    from axiom.engines.features import _fuse
    fused = _fuse(b.members["Member1"].shape, b.members["Member2"].shape)
    assert volume(fused) == pytest.approx(444 * 1000, rel=1e-6)  # no common volume


def test_mitre_at_60_degrees_cut_angle():
    wm = w.Weldment()
    w.members_from_points(wm, [(0, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (250, 250 * math.sqrt(3), 0)], "SHS 40x40x3")  # 60 degrees between arms
    b = w.build(wm)
    assert b.joints[0].angle == pytest.approx(60.0)
    # n = (a - b)/|a - b| with a.b = cos 60 gives n.a = sin(30)... = 0.5, so the plane is tilted acos(0.5) = 60 degrees from a square cut
    assert b.members["Member1"].cut0 == pytest.approx(60.0, abs=1e-6)
    assert b.members["Member1"].volume == pytest.approx(444 * 500, rel=1e-6)


def test_tee_butt_trim_against_envelope():
    wm = w.Weldment()
    w.members_from_points(wm, [(-500, 0, 0), (500, 0, 0)], "SHS 40x40x3")
    w.members_from_points(wm, [(0, 0, 0), (0, 400, 0)], "SHS 40x40x3")
    b = w.build(wm)
    assert [j.kind for j in b.joints] == ["tee"]
    # the branch stops on the outside of the run: 20 mm of its 400 mm are inside the run envelope
    assert b.members["Member2"].volume == pytest.approx(444 * 380, rel=1e-7)
    assert b.members["Member1"].volume == pytest.approx(444 * 1000, rel=1e-9)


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
    assert volume(cap) == pytest.approx(40 * 40 * 6.0, rel=1e-9)  # full outline, hollow section is closed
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
    area = 60 * 40 - 54 * 34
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
    assert sum(bm.volume for bm in b.members.values()) == pytest.approx(444 * 2000, rel=1e-6)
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
