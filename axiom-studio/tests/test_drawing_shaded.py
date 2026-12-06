"""Shaded isometric hidden-surface check (drawings3): an L-shaped and a U-shaped prism, visible area per face direction against a hand calculation.

View direction toward the viewer n = (1, -1, 1) / sqrt(3), so the visible faces face +x, -y or +z and a face of area A shows with area A / sqrt(3)."""

import math

import pytest

from axiom.engines import drawing_sections as sec
from axiom.engines import features as ft
from axiom.engines.sketch import Sketch

H = 20.0
S3 = math.sqrt(3)


def prism(points, h=H):
    s = Sketch()
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        s.add("line", x1, y1, x2, y2)
    return ft.build([ft.Feature("extrude", "P", {"sketch": s.to_dict(), "depth": h})])


L_SHAPE = [(0, 0), (40, 0), (40, 10), (10, 10), (10, 40), (0, 40)]
U_SHAPE = [(0, 0), (40, 0), (40, 40), (30, 40), (30, 10), (10, 10), (10, 40), (0, 40)]


def gray_of(normal):  # the shading rule of the module for a unit normal
    light = sec._unit(sec.LIGHT)
    return round(min(1.0, 0.35 + 0.6 * max(0.0, sum(a * b for a, b in zip(normal, light)))) * sec.SHADE_LEVELS)  # the level the module quantises to


def area_by_gray(fills):  # polygon areas summed by gray (rounded to 2 places)
    out = {}
    for poly, g in fills:
        a = 0.0
        for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
            a += x1 * y2 - x2 * y1
        k = round(g * sec.SHADE_LEVELS)
        out[k] = out.get(k, 0.0) + abs(a) / 2
    return out


@pytest.mark.parametrize("name, pts, top, front, right", [
    # L: top 40x10 + 10x30 = 700; wall y=0 is 40 x 20; walls facing +x: x=40 (10 x 20) and the inner x=10 wall, of which min(20, s) of height shows at distance s from the leg: 200 + 200 = 400 -> 600
    ("L", L_SHAPE, 700.0, 800.0, 200.0 + 400.0),
    # U: top 40x10 + two 10x30 = 1000; wall y=0 40 x 20; x=40 wall 40 x 20 = 800 and the inner x=10 wall 400 -> 1200
    ("U", U_SHAPE, 1000.0, 800.0, 800.0 + 400.0)])
def test_visible_area_per_face_direction(name, pts, top, front, right):
    fills = sec.shaded_fills(prism(pts), sec.ISO_NORMAL, sec.ISO_XDIR)
    areas = area_by_gray(fills)
    g_top, g_front, g_right = (gray_of(n) for n in ((0, 0, 1), (0, -1, 0), (1, 0, 0)))
    assert len({g_top, g_front, g_right}) == 3
    assert areas.get(g_top, 0) == pytest.approx(top / S3, rel=0.015)
    assert areas.get(g_front, 0) == pytest.approx(front / S3, rel=0.015)
    assert areas.get(g_right, 0) == pytest.approx(right / S3, rel=0.02)
    assert sum(areas.values()) == pytest.approx((top + front + right) / S3, rel=0.015)  # and nothing else is drawn


def test_fills_do_not_overlap_each_other():  # a depth buffer gives one colour per place, so no two rectangles share area
    fills = sec.shaded_fills(prism(U_SHAPE), sec.ISO_NORMAL, sec.ISO_XDIR)
    boxes = [(min(p[0] for p in poly), min(p[1] for p in poly), max(p[0] for p in poly), max(p[1] for p in poly)) for poly, _g in fills]
    assert len(boxes) > 10
    eps = 1e-9
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            assert not (a[0] < b[2] - eps and b[0] < a[2] - eps and a[1] < b[3] - eps and b[1] < a[3] - eps), (a, b)


def test_iso_view_shaded_still_has_outlines_and_no_hidden_lines():
    vd = sec.iso_view(prism(L_SHAPE), "shaded")
    assert vd.fills and vd.visible and not vd.hidden
