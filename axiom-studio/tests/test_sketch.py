"""Sketch model and extrude tests (no CAD kernel needed)."""  # module purpose
import math  # comparisons
import pytest  # test framework
from axiom.engines import sketch as sk  # sketch engine


def test_rectangle_and_circle_extrude_volume():  # exact prism volume
    s = sk.Sketch()  # empty sketch
    s.add("rect", 0, 0, 40, 20)  # 40 x 20 rectangle
    r = sk.extrude(s, 10)  # extrude 10 mm
    assert r.volume_mm3 == pytest.approx(8000)  # 40 * 20 * 10
    assert r.profiles == 1 and len(r.triangles) == 2 * 2 + 4 * 2  # two caps of 2 triangles, four walls of 2
    s.add("circle", 100, 0, 5)  # circle r 5
    r = sk.extrude(s, 10)  # extrude both
    assert r.volume_mm3 == pytest.approx(8000 + math.pi * 25 * 10, rel=0.002)  # 64-gon within 0.2 %


def test_closed_line_loop_and_open_chain():  # lines only count when they close
    s = sk.Sketch()  # empty sketch
    s.add("line", 0, 0, 30, 0)  # bottom
    s.add("line", 30, 0, 30, 30)  # right
    s.add("line", 0, 30, 30, 30)  # top drawn backwards
    with pytest.raises(ValueError):  # still open
        sk.extrude(s, 5)  # nothing to extrude
    s.add("line", 0, 30, 0.2, 0.1)  # left, ends within snap distance of the start
    assert sk.extrude(s, 5).volume_mm3 == pytest.approx(30 * 30 * 5, rel=0.01)  # closed square


def test_l_shape_triangulates_concave():  # ear clipping handles a concave outline
    s = sk.Sketch()  # empty sketch
    pts = [(0, 0), (20, 0), (20, 10), (10, 10), (10, 20), (0, 20)]  # L shape
    for i in range(6):  # six lines
        s.add("line", *pts[i], *pts[(i + 1) % 6])  # edge
    r = sk.extrude(s, 1)  # extrude
    assert r.volume_mm3 == pytest.approx(300)  # 20*20 - 10*10
    caps = [t for t in r.triangles if t[0][2] == t[1][2] == t[2][2] == 1]  # top cap triangles
    area = sum(abs(sk.polygon_area([p[:2] for p in t])) for t in caps)  # their area
    assert area == pytest.approx(300)  # cap covers the L exactly once


def test_smart_dimension_and_save(tmp_path):  # driving sizes and saving
    s = sk.Sketch()  # empty sketch
    ln = s.add("line", 0, 0, 3, 4)  # 5 mm line
    s.set_size(ln, 10)  # make it 10 mm
    assert ln.length() == pytest.approx(10) and (ln.c, ln.d) == pytest.approx((6, 8))  # same direction
    c = s.add("circle", 0, 0, 1)  # circle
    s.set_size(c, 12)  # diameter 12
    assert c.c == 6  # radius 6
    with pytest.raises(ValueError):  # zero is refused
        s.set_size(c, 0)  # bad size
    sk.save_sketches(tmp_path / "s.json", [s], [{"sketch": s.name, "depth": 5}])  # save
    loaded, ex = sk.load_sketches(tmp_path / "s.json")  # load
    assert loaded[0].entities[1].c == 6 and ex[0]["depth"] == 5  # same data
