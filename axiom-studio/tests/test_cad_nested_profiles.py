"""Closed loops nested inside another loop are holes (even-odd), for extrude, cut, revolve, loft and the mesh extrude. Volumes are hand calculated."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import features as ft  # engine under test
from axiom.engines.sketch import Sketch, extrude  # sketches and the mesh extrude


def plate_with(*shapes):  # sketch of a 100 x 60 rectangle plus the given extra (kind, args) entities
    s = Sketch()  # empty
    s.add("rect", 0, 0, 100, 60)  # outline
    for kind, *args in shapes:  # extras
        s.add(kind, *args)  # add
    return s  # sketch


def vol(features):  # volume after a rebuild
    return ft.volume(ft.build(features))  # mm^3


def test_plate_with_a_hole_is_cut_not_united():  # 100 x 60 x 10 less a 20 mm hole
    s = plate_with(("circle", 50, 30, 10))  # hole
    got = vol([ft.Feature("extrude", "Plate", {"sketch": s.to_dict(), "depth": 10})])  # build
    assert got == pytest.approx((100 * 60 - math.pi * 100) * 10, rel=1e-9)  # 60000 - 3141.59


def test_island_inside_a_hole_is_material_again():  # outline, hole r=20, island r=10 inside it
    s = plate_with(("circle", 50, 30, 20), ("circle", 50, 30, 10))  # nested circles
    got = vol([ft.Feature("extrude", "Plate", {"sketch": s.to_dict(), "depth": 10})])  # build
    assert got == pytest.approx((6000 - math.pi * 400 + math.pi * 100) * 10, rel=1e-9)  # 60000 - 12566.4 + 3141.6


def test_two_holes_and_a_loose_second_part():  # a second rectangle apart from the first stays separate material
    s = plate_with(("circle", 20, 30, 5), ("circle", 80, 30, 5), ("rect", 200, 0, 10, 10))  # two holes, one far block
    got = vol([ft.Feature("extrude", "Plate", {"sketch": s.to_dict(), "depth": 4})])  # build
    assert got == pytest.approx((6000 - 2 * math.pi * 25 + 100) * 4, rel=1e-9)  # hand sum


def test_hole_made_of_lines_inside_an_outline():  # a square hole drawn as four lines
    s = plate_with()  # outline
    for a, b, c, d in ((40, 20, 60, 20), (60, 20, 60, 40), (60, 40, 40, 40), (40, 40, 40, 20)):  # 20 x 20 square
        s.add("line", a, b, c, d)  # side
    got = vol([ft.Feature("extrude", "Plate", {"sketch": s.to_dict(), "depth": 10})])  # build
    assert got == pytest.approx((6000 - 400) * 10, rel=1e-9)  # 56000


def test_cut_with_a_ring_sketch_removes_a_ring_only():  # the ring-shaped cut leaves the core standing
    base = ft.Feature("extrude", "Base", {"sketch": plate_with().to_dict(), "depth": 10})  # solid plate
    ring = Sketch()  # ring sketch
    ring.add("circle", 50, 30, 20)  # outer
    ring.add("circle", 50, 30, 10)  # inner
    cut = ft.Feature("extrude", "Groove", {"sketch": ring.to_dict(), "depth": 10, "mode": "cut"})  # cut through
    assert vol([base, cut]) == pytest.approx((6000 - math.pi * (400 - 100)) * 10, rel=1e-9)  # the core of r=10 stays


def test_revolve_of_a_profile_with_a_hole_is_hollow():  # annulus section revolved: Pappus
    s = Sketch()  # sketch
    s.add("rect", 10, 0, 20, 20)  # section x 10..30, y 0..20
    s.add("rect", 15, 5, 10, 10)  # hole x 15..25, y 5..15
    got = vol([ft.Feature("revolve", "Turn", {"sketch": s.to_dict(), "axis": "y", "angle": 360.0})])  # about the y axis
    # outer: pi (30^2 - 10^2) * 20 = 16000 pi ; hole: pi (25^2 - 15^2) * 10 = 4000 pi
    assert got == pytest.approx(12000 * math.pi, rel=1e-9)  # 37699.1


def test_loft_with_matching_holes():  # straight loft of two squares, each with a round hole
    a = Sketch()  # bottom
    a.add("rect", 0, 0, 20, 20)  # outline
    a.add("circle", 10, 10, 4)  # hole
    b = Sketch()  # top
    b.add("rect", 0, 0, 20, 20)  # outline
    b.add("circle", 10, 10, 4)  # hole
    got = vol([ft.Feature("loft", "L", {"sketch": a.to_dict(), "sketch_b": b.to_dict(), "height": 10, "style": "straight"})])  # prism-like
    assert got == pytest.approx((400 - math.pi * 16) * 10, rel=1e-6)  # 3497.3


def test_mesh_extrude_counts_the_hole():  # the 3D-view extrude uses the same nesting (64-gon circle)
    s = plate_with(("circle", 50, 30, 10))  # hole
    res = extrude(s, 10)  # mesh
    area_polygon = 0.5 * 64 * 100 * math.sin(2 * math.pi / 64)  # 64-gon of radius 10
    assert res.volume_mm3 == pytest.approx((6000 - area_polygon) * 10, rel=1e-9)  # hand value
    # the triangles of the top cap cover the plate with the hole cut out
    def tri_area(t):  # projected area
        (x1, y1, _a), (x2, y2, _b), (x3, y3, _c) = t  # corners
        return abs((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)) / 2  # triangle
    top = [t for t in res.triangles if all(abs(v[2] - 10) < 1e-9 for v in t) and tri_area(t) > 0]  # cap triangles
    assert sum(tri_area(t) for t in top) == pytest.approx(6000 - area_polygon, rel=1e-9)  # cap area


def test_dxf_plate_with_a_hole_extrudes_with_the_hole(tmp_path):  # DXF in -> sketch -> extrude: the inner circle is a hole
    from axiom.engines import interop as io  # DXF reader
    s = plate_with(("circle", 50, 30, 10))  # outline and one circle
    path = tmp_path / "plate.dxf"  # file
    io.sketch_to_dxf(s, path)  # write
    back = io.dxf_to_sketch(io.read_dxf(path))  # read it again
    got = vol([ft.Feature("extrude", "Plate", {"sketch": back.to_dict(), "depth": 10})])  # build
    assert got == pytest.approx((6000 - math.pi * 100) * 10, rel=1e-6)  # hole is cut
