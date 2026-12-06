"""Reference planes, axes, points and sketches on any plane, checked against hand-calculated volumes and positions."""  # purpose

import json
import math

import pytest

from axiom.engines import refgeom as rg
from axiom.engines.sketch import Sketch, load_sketches, save_sketches

ocp = pytest.importorskip("OCP")
from axiom.engines import features as ftr  # noqa: E402


def sk_rect(x, y, w, h, plane=None):  # sketch with one rectangle, optionally on a plane
    s = Sketch("S")
    s.add("rect", x, y, w, h)
    if plane is not None:
        s.place_on(plane)
    return s


def feat(kind, sketch, mode="add", **p):
    return ftr.Feature(kind, kind, {"sketch": sketch.to_dict(), "mode": mode, **p})


def base_box():  # 100 x 100 x 100 mm block on the Top plane
    return feat("extrude", sk_rect(0, 0, 100, 100), depth=100)


def test_standard_frames_are_right_handed():
    for pl in rg.STANDARD.values():
        assert rg._dot(rg._cross(pl.x, pl.y), pl.normal) == pytest.approx(1.0)
    assert rg.STANDARD["Front plane"].to_world(3, 4) == (3, 0, 4)  # sketch (u, v) -> world (x, 0, z)
    assert rg.STANDARD["Right plane"].to_world(3, 4) == (0, 3, 4)  # -> (0, y, z)


def test_front_plane_cut_volume_and_position():
    cut = feat("extrude", sk_rect(10, 20, 30, 40, rg.STANDARD["Front plane"]), mode="cut", depth=15, z0=-15)  # y from 0 to 15 (Front normal is -y)
    shape = ftr.build([base_box(), cut])
    assert ftr.volume(shape) == pytest.approx(1e6 - 30 * 40 * 15, rel=1e-6)  # 30 x 40 x 15 pocket
    deep = feat("extrude", sk_rect(10, 20, 30, 40, rg.STANDARD["Front plane"]), mode="cut", depth=100, z0=-100)  # through slot, y 0..100
    assert ftr.volume(ftr.build([base_box(), deep])) == pytest.approx(1e6 - 30 * 40 * 100, rel=1e-6)
    only = ftr.build([feat("extrude", sk_rect(10, 20, 30, 40, rg.STANDARD["Front plane"]), depth=15)])  # position of the plain extrude: toward -y
    x0, y0, z0, x1, y1, z1 = ftr.bbox(only)
    assert (x0, x1, z0, z1) == pytest.approx((10, 40, 20, 60), abs=1e-6) and (y0, y1) == pytest.approx((-15, 0), abs=1e-6)


def test_right_plane_extrude_position():
    shape = ftr.build([feat("extrude", sk_rect(10, 0, 20, 20, rg.STANDARD["Right plane"]), depth=5)])  # u = y 10..30, v = z 0..20, x 0..5
    assert ftr.volume(shape) == pytest.approx(5 * 20 * 20, rel=1e-6)
    assert ftr.bbox(shape) == pytest.approx((0, 10, 0, 5, 30, 20), abs=1e-6)


def test_offset_plane():
    pl = rg.offset_plane(rg.STANDARD["Top plane"], 25, "P")
    shape = ftr.build([feat("extrude", sk_rect(0, 0, 10, 10, pl), depth=5)])
    assert ftr.bbox(shape)[2] == pytest.approx(25) and ftr.bbox(shape)[5] == pytest.approx(30)
    assert ftr.volume(shape) == pytest.approx(500, rel=1e-6)
    fr = rg.offset_plane(rg.STANDARD["Front plane"], 12, "F")  # 12 mm along -y
    assert fr.origin == (0, -12, 0)


def test_angle_plane_45_degrees():
    pl = rg.angle_plane(rg.STANDARD["Top plane"], "x", 45, "A")
    s = math.sqrt(0.5)
    assert pl.normal == pytest.approx((0, -s, s)) and pl.y == pytest.approx((0, s, s))
    shape = ftr.build([feat("extrude", sk_rect(0, 0, 10, 10, pl), depth=10)])
    assert ftr.volume(shape) == pytest.approx(1000, rel=1e-6)
    x0, y0, z0, x1, y1, z1 = ftr.bbox(shape)
    assert (y0, y1, z1) == pytest.approx((-10 * s, 10 * s, 20 * s), abs=1e-6)  # v cos45 - w sin45, v sin45 + w cos45


def test_three_point_plane():
    pl = rg.three_point_plane((0, 0, 0), (10, 0, 0), (0, 10, 10), "T")
    s = math.sqrt(0.5)
    assert pl.normal == pytest.approx((0, -s, s)) and pl.x == pytest.approx((1, 0, 0))
    assert pl.to_world(0, math.sqrt(200)) == pytest.approx((0, 10, 10))  # p3 lies on the plane at v = |p3|
    with pytest.raises(ValueError):
        rg.three_point_plane((0, 0, 0), (1, 1, 1), (2, 2, 2))  # collinear


def test_face_plane_top_face_and_cut_from_it():
    box = ftr.build([feat("extrude", sk_rect(0, 0, 20, 10), depth=5)])
    pl = rg.face_plane(box, "top", "Face")
    assert pl.origin == pytest.approx((10, 5, 5)) and pl.normal == pytest.approx((0, 0, 1))
    assert rg.face_plane(box, "bottom").normal == pytest.approx((0, 0, -1))
    assert rg.face_plane(box, "front").origin == pytest.approx((10, 0, 2.5))  # lowest y face
    s = Sketch("C")
    s.add("circle", 0, 0, 2)  # centred on the top face
    s.place_on(pl)
    hole = ftr.Feature("extrude", "cut", {"sketch": s.to_dict(), "mode": "cut", "depth": 3, "z0": -3})  # z 2..5
    out = ftr.build([feat("extrude", sk_rect(0, 0, 20, 10), depth=5), hole])
    assert ftr.volume(out) == pytest.approx(20 * 10 * 5 - math.pi * 4 * 3, rel=1e-6)


def test_revolve_loft_rib_on_other_planes():
    fr = rg.STANDARD["Front plane"]
    rev = feat("revolve", sk_rect(5, 0, 5, 10, fr), axis="y", angle=360)  # sketch y = world z: ring around the z axis
    shape = ftr.build([rev])
    assert ftr.volume(shape) == pytest.approx(math.pi * (100 - 25) * 10, rel=1e-6)
    assert ftr.bbox(shape) == pytest.approx((-10, -10, 0, 10, 10, 10), abs=1e-6)
    loft = ftr.Feature("loft", "loft", {"sketch": sk_rect(0, 0, 10, 10, fr).to_dict(), "sketch_b": sk_rect(0, 0, 10, 10, fr).to_dict(), "height": 7, "style": "straight", "mode": "add"})
    lo = ftr.build([loft])
    assert ftr.volume(lo) == pytest.approx(700, rel=1e-6) and ftr.bbox(lo)[1] == pytest.approx(-7, abs=1e-6)  # toward -y
    rs = Sketch("R")
    rs.add("line", 0, 0, 20, 0)
    rs.place_on(rg.STANDARD["Right plane"])
    rib = ftr.Feature("rib", "rib", {"sketch": rs.to_dict(), "thickness": 2, "depth": 5, "mode": "add"})
    rb = ftr.build([rib])
    assert ftr.volume(rb) == pytest.approx(20 * 2 * 5, rel=1e-6)
    assert ftr.bbox(rb) == pytest.approx((0, 0, -1, 5, 20, 1), abs=1e-6)  # stands out along +x from the Right plane


def test_sketch_plane_persistence_and_old_files(tmp_path):
    pl = rg.offset_plane(rg.STANDARD["Front plane"], 4, "Plane 1")
    a, b, c = sk_rect(0, 0, 1, 1), sk_rect(0, 0, 1, 1, rg.STANDARD["Right plane"]), sk_rect(0, 0, 1, 1, pl)
    assert a.plane == "Top plane" and "plane_def" not in a.to_dict()
    assert b.plane == "Right plane" and b.plane_def is None  # defaults need no frame
    f = tmp_path / "cad" / "sketches.json"
    save_sketches(f, [a, b, c], [])
    back, _ = load_sketches(f)
    assert [s.plane for s in back] == ["Top plane", "Right plane", "Plane 1"]
    assert back[2].placement().origin == (0, -4, 0)
    old = {"sketches": [{"name": "Old", "next_id": 2, "entities": [{"kind": "rect", "a": 0, "b": 0, "c": 5, "d": 5, "id": 1}]}], "extrudes": []}  # no plane field at all
    f.write_text(json.dumps(old), encoding="utf-8")
    s = load_sketches(f)[0][0]
    assert s.plane == "Top plane" and s.placement().is_top()


def test_refset_roundtrip_axes_points(tmp_path):
    refs = rg.RefSet()
    refs.planes.append(rg.offset_plane(rg.STANDARD["Top plane"], 5, refs.next_name("Plane")))
    refs.axes.append(rg.axis_two_points((0, 0, 0), (0, 3, 4), refs.next_name("Axis")))
    refs.points.append(rg.point_on_plane(rg.STANDARD["Front plane"], 2, 3, refs.next_name("Point")))
    assert refs.axes[0].direction == pytest.approx((0, 0.6, 0.8)) and refs.points[0].p == (2, 0, 3)
    rg.save_refs(tmp_path / "r.json", refs)
    back = rg.load_refs(tmp_path / "r.json")
    assert back.plane_names() == ["Top plane", "Front plane", "Right plane", "Plane 1"] and back.points[0].p == (2, 0, 3)
    assert rg.load_refs(tmp_path / "none.json").planes == []


def test_tests_import_this_copy():
    import axiom
    assert "refplanes" in axiom.__file__
