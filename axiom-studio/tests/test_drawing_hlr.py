"""Drawings from real geometry (hidden-line projection of an OpenCASCADE solid)."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import drawing_hlr as hlr  # engine under test
from axiom.engines import features as ft  # to build the shapes
from axiom.engines import manufacturing as mf  # sheets and SVG
from axiom.engines.sketch import Sketch  # sketches


def rect(x, y, w, h):  # sketch dict with one rectangle
    s = Sketch()  # sketch
    s.add("rect", x, y, w, h)  # outline
    return s.to_dict()  # saved form


@pytest.fixture(scope="module")  # build once
def bracket():  # 10 x 20 x 30 block, notch on the +x top corner (x 6..10, z 25..30), 4 mm hole through z at (3, 10)
    return ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, 0, 10, 20), "depth": 30}),
                     ft.Feature("extrude", "N", {"sketch": rect(6, -1, 5, 22), "depth": 6, "z0": 25, "mode": "cut"}),
                     ft.Feature("hole", "H", {"x": 3, "y": 10, "d": 4})])  # solid


def extent(polys):  # (xmin, ymin, xmax, ymax) of polylines
    pts = [p for poly in polys for p in poly]  # all points
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))  # extent


def has_segment(polys, a, b, tol=1e-3):  # some polyline segment runs from a to b (either way)
    for poly in polys:  # each polyline
        for p, q in zip(poly, poly[1:]):  # each segment
            near = lambda u, v: math.hypot(u[0] - v[0], u[1] - v[1]) < tol  # same point
            if (near(p, a) and near(q, b)) or (near(p, b) and near(q, a)):  # matches
                return True  # found
    return False  # not found


def test_front_view_has_the_right_size_and_orientation(bracket):  # x to the right, z up, notch at the top right
    visible, hidden = hlr.view_lines(bracket, "Front")  # front view
    x0, y0, x1, y1 = extent(visible)  # outline
    assert (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)) == (0.0, 0.0, 10.0, 30.0)  # 10 wide, 30 high
    assert has_segment(visible, (6, 25), (10, 25)) and has_segment(visible, (6, 25), (6, 30))  # the notch is at the top right (+x), not the left
    assert not has_segment(visible, (0, 25), (4, 25))  # nothing like it at the left


def test_hidden_hole_shows_dashed_in_front_but_as_a_circle_in_top(bracket):  # hole along z
    _vis, hidden = hlr.view_lines(bracket, "Front")  # front: hole is inside the part
    assert has_segment(hidden, (1, 0), (1, 30)) and has_segment(hidden, (5, 0), (5, 30))  # two hidden lines at x = 3 +- 2, full height
    top_visible, top_hidden = hlr.view_lines(bracket, "Top")  # top: the hole opens upwards
    circle = [poly for poly in top_visible if len(poly) > 8 and all(abs(math.hypot(x - 3, y - 10) - 2) < 0.02 for x, y in poly)]  # points all 2 mm from (3, 10)
    assert circle, "the hole is not drawn as a circle in the top view"  # visible circle
    assert any(len(p) > 8 and all(abs(math.hypot(x - 3, y - 10) - 2) < 0.02 for x, y in p) for p in top_hidden)  # the through-hole's bottom rim lies directly under the top rim and is correctly reported as hidden


def test_left_view_runs_along_minus_y(bracket):  # first-angle left side view: horizontal axis is -y
    visible, _hidden = hlr.view_lines(bracket, "Left side")  # left view
    x0, y0, x1, y1 = extent(visible)  # outline
    assert (round(x0, 2), round(x1, 2), round(y0, 2), round(y1, 2)) == (-20.0, 0.0, 0.0, 30.0)  # 20 deep (negative), 30 high


def test_dashes_follow_the_pattern():  # 3 mm on, 1.5 mm off
    segs = hlr.dashed([(0.0, 0.0), (12.0, 0.0)])  # 12 mm line
    assert [(round(a, 2), round(c, 2)) for a, _b, c, _d in segs] == [(0.0, 3.0), (4.5, 7.5), (9.0, 12.0)]  # three dashes
    assert hlr.dashed([(0.0, 0.0), (0.0, 0.0)]) == []  # zero-length line draws nothing


def test_holes_are_found_with_their_diameter(bracket):  # annotation source
    found = hlr.hole_circles(bracket)  # circles
    assert found == [("Top", pytest.approx(3.0), pytest.approx(10.0), pytest.approx(4.0))]  # one hole, seen once even though it has two rims


def test_sheet_has_views_dimensions_hole_note_and_scale(bracket):  # whole drawing
    sheet = hlr.part_drawing_from_shape("Demo", "Bracket", bracket, "MFG-001")  # build
    texts = [e[3] for e in sheet.entities if e[0] == "text"]  # all text
    assert {"Front", "Top", "Left side"} <= set(texts)  # three views labelled
    assert {"10", "20", "30"} <= set(texts)  # overall dimensions
    assert "Ø4" in texts  # hole note
    assert sheet.scale == "1:1" and len(sheet.entities) > 80  # real geometry: lots of lines
    assert any("exact solid" in e[3] for e in sheet.entities if e[0] == "text")  # honest limits on the sheet
    svg = mf.sheet_svg(sheet)  # exports like the other sheets
    assert svg.startswith("<svg") and "Ø4" in svg  # SVG with the note
    assert "ENTITIES" in mf.sheet_dxf(sheet)  # and DXF


def test_big_parts_are_scaled_down():  # 400 x 300 x 200 does not fit 1:1
    big = ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, 0, 400, 300), "depth": 200})])  # box
    assert hlr.part_drawing_from_shape("Demo", "Big", big).scale == "1:5"  # standard scale that fits
