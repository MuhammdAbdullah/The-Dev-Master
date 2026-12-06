"""Direct editing: moved-face volume change, offset of a hole, delete face with heal, replace face, split and booleans, each against a hand calculation."""
import math

import pytest

pytest.importorskip("OCP")

from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder  # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402

from axiom.engines import direct_edit as de  # noqa: E402
from axiom.engines.features import FeatureError, _cut, bbox, volume  # noqa: E402
from axiom.engines.picking import Topology  # noqa: E402


def box(a=40.0, b=30.0, c=20.0):
    return BRepPrimAPI_MakeBox(a, b, c).Shape()


def cyl(x, y, r, h, z=0.0):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


def face_with(shape, normal, kind="plane"):
    t = Topology(shape)
    for f in t.faces:
        if f.type == kind and (normal is None or (f.normal and sum(a * b for a, b in zip(f.normal, normal)) > 0.99)):
            return f.index, t
    raise AssertionError("no such face")


def test_move_top_face_changes_volume_by_area_times_distance():
    part = _cut(box(), cyl(20, 15, 5, 20))
    i, t = face_with(part, (0, 0, 1))
    area = t.faces[i].area
    assert area == pytest.approx(40 * 30 - math.pi * 25)
    for d in (5.0, -5.0):
        out = de.move_face(part, i, (0, 0, d))
        assert volume(out) == pytest.approx(volume(part) + area * d, rel=1e-6)
        assert bbox(out)[5] == pytest.approx(20 + d, abs=1e-4)


def test_move_face_ignores_the_sideways_part_of_the_vector():
    i, _ = face_with(box(), (1, 0, 0))
    out = de.move_face(box(), i, (3.0, 50.0, 50.0))
    assert volume(out) == pytest.approx((40 + 3) * 30 * 20, rel=1e-6)


def test_move_side_face_extends_neighbours():
    i, _ = face_with(box(), (-1, 0, 0))
    out = de.move_face(box(), i, (-7, 0, 0))
    assert volume(out) == pytest.approx(47 * 30 * 20, rel=1e-6)
    assert len(Topology(out).faces) == 6


def test_offset_cylinder_face_resizes_the_hole():
    part = _cut(box(), cyl(20, 15, 5, 20))
    i, _ = face_with(part, None, "cylinder")
    out = de.offset_face(part, i, 1.0)  # material grows into the hole: radius 5 -> 4
    assert volume(out) == pytest.approx(40 * 30 * 20 - math.pi * 16 * 20, rel=1e-6)
    out2 = de.offset_face(part, i, -2.0)  # hole grows: radius 7
    assert volume(out2) == pytest.approx(40 * 30 * 20 - math.pi * 49 * 20, rel=1e-6)


def test_move_refuses_a_round_face():
    part = _cut(box(), cyl(20, 15, 5, 20))
    i, _ = face_with(part, None, "cylinder")
    with pytest.raises(FeatureError):
        de.move_face(part, i, (0, 0, 1))


def test_delete_hole_face_heals_the_block():
    part = _cut(box(), cyl(20, 15, 5, 20))
    i, _ = face_with(part, None, "cylinder")
    out = de.delete_faces(part, [i])
    assert volume(out) == pytest.approx(40 * 30 * 20, rel=1e-9)
    assert len(Topology(out).faces) == 6


def test_delete_boss_face_heals_back_to_the_base():
    boss = BRepPrimAPI_MakeBox(gp_Pnt(10, 10, 20), 10, 10, 8).Shape()
    from axiom.engines.features import _fuse
    part = _fuse(box(), boss)
    t = Topology(part)
    boss_faces = [f.index for f in t.faces if f.centre[2] > 20.5]  # the four walls and the top of the 10 x 10 x 8 boss
    assert len(boss_faces) == 5
    out = de.delete_faces(part, boss_faces)
    assert volume(out) == pytest.approx(40 * 30 * 20, rel=1e-9)
    assert bbox(out)[5] == pytest.approx(20.0, abs=1e-4)


def test_delete_with_no_faces_is_an_error():
    with pytest.raises(FeatureError):
        de.delete_faces(box(), [])
    with pytest.raises(FeatureError):
        de.delete_faces(box(), [99])


def test_replace_face_by_a_plane_adds_and_removes_material():
    i, _ = face_with(box(), (0, 0, 1))
    up = de.replace_face(box(), i, (0, 0, 26), (0, 0, 1))
    assert volume(up) == pytest.approx(40 * 30 * 26, rel=1e-6)
    down = de.replace_face(box(), i, (0, 0, 12), (0, 0, 1))
    assert volume(down) == pytest.approx(40 * 30 * 12, rel=1e-6)


def test_replace_face_by_a_tilted_plane_matches_the_wedge_volume():
    # top face z = 20 replaced by a plane rising 10 mm over the 40 mm length: z = 20 + x/4  -> added wedge 0.5 * 40 * 10 * 30
    i, _ = face_with(box(), (0, 0, 1))
    n = (-0.25, 0.0, 1.0)
    out = de.replace_face(box(), i, (0, 0, 20), n)
    assert volume(out) == pytest.approx(40 * 30 * 20 + 0.5 * 40 * 10 * 30, rel=1e-6)


def test_split_body_volumes_add_up():
    a, b = de.split_body(box(), (0, 0, 8), (0, 0, 1))
    assert volume(a) == pytest.approx(40 * 30 * 12, rel=1e-9)
    assert volume(b) == pytest.approx(40 * 30 * 8, rel=1e-9)
    c, d = de.split_body(box(), (20, 15, 10), (1, 1, 0))  # diagonal cut through the centre
    assert volume(c) == pytest.approx(volume(d), rel=1e-9) and volume(c) + volume(d) == pytest.approx(24000, rel=1e-9)
    with pytest.raises(FeatureError):
        de.split_body(box(), (0, 0, 100), (0, 0, 1))


def test_boolean_combinations():
    a = box(40, 30, 20)
    b = BRepPrimAPI_MakeBox(gp_Pnt(30, 0, 0), 20, 30, 20).Shape()  # overlaps 10 x 30 x 20
    overlap = 10 * 30 * 20
    va, vb = 24000.0, 20 * 30 * 20
    assert volume(de.combine(a, b, "union")) == pytest.approx(va + vb - overlap, rel=1e-9)
    assert volume(de.combine(a, b, "subtract")) == pytest.approx(va - overlap, rel=1e-9)
    assert volume(de.combine(a, b, "intersect")) == pytest.approx(overlap, rel=1e-9)
    with pytest.raises(FeatureError):
        de.combine(a, BRepPrimAPI_MakeBox(gp_Pnt(100, 0, 0), 5, 5, 5).Shape(), "intersect")  # nothing in common
    with pytest.raises(FeatureError):
        de.combine(a, b, "xor")


def test_stored_pick_descriptor_survives_a_rebuild_and_applies():
    part = box()
    t = Topology(part)
    i = face_with(part, (0, 0, 1))[0]
    p = {"op": "move_face", "picked": [t.descriptor("face", i)], "distance": 4.0}
    out = de.apply(part, p)
    assert volume(out) == pytest.approx(40 * 30 * 24, rel=1e-6)
    # the same edit on a part that is 5 mm taller finds its face by position and type (numbering may differ)
    taller = box(40, 30, 25)
    out2 = de.apply(taller, {"op": "move_face", "picked": [t.descriptor("face", i)], "distance": 4.0})
    assert volume(out2) == pytest.approx(40 * 30 * 29, rel=1e-6)


def test_replace_face_takes_the_plane_of_another_picked_face():
    from axiom.engines.features import _fuse
    step = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 30, 26).Shape()
    part = _fuse(box(), step)  # 10 mm wide tower of height 26 beside the 20 mm high slab
    t = Topology(part)
    low = next(f for f in t.faces if f.normal and f.normal[2] > 0.99 and abs(f.centre[2] - 20) < 1e-6)
    high = next(f for f in t.faces if f.normal and f.normal[2] > 0.99 and abs(f.centre[2] - 26) < 1e-6)
    out = de.apply(part, {"op": "replace_face", "picked": [t.descriptor("face", low.index), t.descriptor("face", high.index)]})
    assert volume(out) == pytest.approx(40 * 30 * 26, rel=1e-6)  # the slab is raised to 26: +30 x 30 x 6
    with pytest.raises(FeatureError):  # one pick is not enough
        de.apply(part, {"op": "replace_face", "picked": [t.descriptor("face", low.index)]})
    with pytest.raises(FeatureError):  # replacing the top by the bottom plane would empty the body
        de.apply(box(), {"op": "replace_face", "picked": [t.descriptor("face", low.index), {"kind": "face", "type": "plane", "c": [20, 15, 0], "n": [0, 0, -1], "size": 1200, "index": 0}]})


def test_apply_split_keep_one_half_and_errors():
    out = de.apply(box(), {"op": "split", "point": [0, 0, 5], "normal": [0, 0, 1], "keep": "below"})
    assert volume(out) == pytest.approx(40 * 30 * 5, rel=1e-9)
    with pytest.raises(FeatureError):
        de.apply(box(), {"op": "nonsense"})
    with pytest.raises(FeatureError):
        de.apply(box(), {"op": "move_face", "picked": []})


# ---- wave 3: delete boss, combine as a history feature, offset conflicts ---------------
def _slab_with_boss(round_boss=False):
    from axiom.engines.features import _fuse
    boss = cyl(20, 15, 6, 8, z=20) if round_boss else BRepPrimAPI_MakeBox(gp_Pnt(10, 10, 20), 10, 10, 8).Shape()
    return _fuse(box(), boss)


@pytest.mark.parametrize("round_boss", [False, True])
def test_delete_boss_from_one_side_face_removes_the_whole_boss(round_boss):
    part = _slab_with_boss(round_boss)
    t = Topology(part)
    side = next(f for f in t.faces if f.centre[2] > 20.5 and f.area < 400 and (f.type == "cylinder" or abs(f.normal[2]) < 0.1))  # one wall of the boss, not the top
    group = de.feature_faces(part, side.index)
    assert len(group) == (5 if not round_boss else 2)  # four walls and the top / the cylinder wall and the top
    assert all(t.faces[i].centre[2] > 20.5 for i in group)
    out = de.delete_feature(part, side.index)
    assert volume(out) == pytest.approx(40 * 30 * 20, rel=1e-9)  # the boss volume (800 or pi 36 8) is gone, the slab is whole
    assert bbox(out)[5] == pytest.approx(20.0, abs=1e-4)
    assert len(Topology(out).faces) == 6
    # picking only the TOP gives the same set, and the stored feature does the same through apply()
    top = next(f for f in t.faces if f.normal and f.normal[2] > 0.99 and abs(f.centre[2] - 28) < 1e-6)
    assert de.feature_faces(part, top.index) == group
    out2 = de.apply(part, {"op": "delete_boss", "picked": [t.descriptor("face", side.index)]})
    assert volume(out2) == pytest.approx(40 * 30 * 20, rel=1e-9)


def test_delete_boss_refuses_a_face_of_the_main_body():
    part = _slab_with_boss()
    t = Topology(part)
    bottom = next(f for f in t.faces if f.normal and f.normal[2] < -0.99)
    with pytest.raises(FeatureError, match="not part of a boss"):
        de.feature_faces(part, bottom.index)
    # a pocket is the mirror case: walk over concave edges
    pocket = _cut(box(), BRepPrimAPI_MakeBox(gp_Pnt(10, 10, 12), 10, 10, 8.0).Shape())
    tp = Topology(pocket)
    floor = next(f for f in tp.faces if f.normal and f.normal[2] > 0.99 and abs(f.centre[2] - 12) < 1e-6)
    out = de.delete_feature(pocket, floor.index, "pocket")
    assert volume(out) == pytest.approx(40 * 30 * 20, rel=1e-9)


def test_combine_is_a_history_feature_that_rebuilds():
    a = box()
    b = BRepPrimAPI_MakeBox(gp_Pnt(30, 0, 0), 20, 30, 20).Shape()
    overlap = 10 * 30 * 20
    text = de.shape_to_text(b)
    assert isinstance(text, str) and len(text) < 5000
    for mode, want in (("union", 24000 + 12000 - overlap), ("subtract", 24000 - overlap), ("intersect", overlap)):
        out = de.apply(a, {"op": "combine", "mode": mode, "tool": text})
        assert volume(out) == pytest.approx(want, rel=1e-9)
    # as a history feature, applied by the same dispatcher the rebuild uses
    from axiom.engines import features as ftr
    comb = ftr.Feature("direct", "Combine 1", {"op": "combine", "mode": "union", "tool": text})
    assert volume(ftr._apply(comb, a, {})) == pytest.approx(24000 + 12000 - overlap, rel=1e-9)
    with pytest.raises(FeatureError, match="cannot be read"):
        de.apply(a, {"op": "combine", "mode": "union", "tool": "not a body"})


def test_offset_that_runs_into_a_feature_is_reported_and_merge_is_offered():
    from axiom.engines.features import _fuse
    slab = box()
    tower = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 30, 26).Shape()
    part = _fuse(slab, tower)  # 40 x 30 x 20 slab with a 10 x 30 tower to 26 mm
    t = Topology(part)
    top = next(f for f in t.faces if f.normal and f.normal[2] > 0.99 and abs(f.centre[2] - 20) < 1e-6)
    assert top.area == pytest.approx(30 * 30)
    v0 = volume(part)  # 24000 + 10 * 30 * 6 = 25800
    ok = de.offset_face(part, top.index, 4.0)  # stays below the tower top: the plain case still works
    assert volume(ok) == pytest.approx(v0 + 900 * 4)
    with pytest.raises(de.OffsetConflict) as err:  # slab top raised to 28, past the 26 tower: the tower would be swallowed
        de.offset_face(part, top.index, 8.0)
    msg = str(err.value)
    assert "runs into another feature" in msg and "offset and merge" in msg and "unchanged" in msg
    assert len(err.value.blockers) == 1 and t.faces[err.value.blockers[0]].centre[0] == pytest.approx(10.0)  # the tower wall is named
    merged = de.offset_face(part, top.index, 8.0, on_conflict="merge")
    # the 30 x 30 face grows a 30 x 30 x 8 block on top of the slab (z 20 to 28); the tower part above z = 20 (10 x 30 x 6 = 1800) is overlapped by nothing
    # (the block stands at x 10 to 40), so the union is 25800 + 7200
    assert volume(merged) == pytest.approx(v0 + 30 * 30 * 8, rel=1e-9)
    assert bbox(merged)[5] == pytest.approx(28.0, abs=1e-4)
    # the same through a stored feature
    out = de.apply(part, {"op": "offset_face", "picked": [t.descriptor("face", top.index)], "distance": 8.0, "merge": True})
    assert volume(out) == pytest.approx(volume(merged), rel=1e-9)
    with pytest.raises(de.OffsetConflict):
        de.apply(part, {"op": "offset_face", "picked": [t.descriptor("face", top.index)], "distance": 8.0})


def test_merge_fallback_for_round_faces_by_hand():
    hole = _cut(box(), cyl(20, 15, 5, 20))
    i, _ = face_with(hole, None, "cylinder")
    v0 = 40 * 30 * 20 - math.pi * 25 * 20
    shrunk = de._merge_round(hole, i, 2.0)  # a positive offset closes a hole: r 5 -> 3, the ring between is added back
    assert volume(shrunk) == pytest.approx(40 * 30 * 20 - math.pi * 9 * 20, rel=1e-9)
    grown = de._merge_round(hole, i, -1.5)  # r 5 -> 6.5
    assert volume(grown) == pytest.approx(40 * 30 * 20 - math.pi * 6.5 ** 2 * 20, rel=1e-9)
    pin = _slab_with_boss(True)
    j = next(f.index for f in Topology(pin).faces if f.type == "cylinder")
    assert volume(de._merge_round(pin, j, 1.0)) == pytest.approx(40 * 30 * 20 + math.pi * 49 * 8, rel=1e-9)  # boss r 6 -> 7
    assert v0 > 0
