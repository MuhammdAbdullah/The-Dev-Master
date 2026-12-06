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
