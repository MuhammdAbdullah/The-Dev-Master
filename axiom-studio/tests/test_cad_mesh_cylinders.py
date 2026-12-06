"""Cylinders in triangle meshes: detection by axis and circle fit, and conversion of a closed mesh to a solid whose holes and pins are true cylinders (so hole recognition sees them). Hand calculations."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # engine missing: skip

from axiom.engines import interop as io  # noqa: E402
from axiom.engines import interop_mesh as im  # noqa: E402
from axiom.engines import interop_recognize as rec  # noqa: E402
from axiom.engines.features import Feature, build, volume  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402

HOLES = ((10, 10, 4.0), (50, 10, 6.0), (30, 30, 8.0))  # x, y, diameter


def plate_with_holes():  # 60 x 40 x 10 with three through holes
    s = Sketch(name="S")  # outline
    s.add("rect", 0, 0, 60, 40)  # rectangle
    feats = [Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 10.0, "z0": 0.0})]  # base
    feats += [Feature("hole", f"H{i}", {"x": x, "y": y, "d": d}) for i, (x, y, d) in enumerate(HOLES)]  # holes
    return build(feats)  # shape


def mesh_of_shape(shape, tmp_path, name="m.stl"):  # write an STL and read the triangles back
    path = tmp_path / name  # file
    io.export_shape(shape, path)  # write
    return io.import_file(path, mesh_to_brep=False).mesh  # triangles


def test_detects_the_three_holes_with_diameter_and_length(tmp_path):
    tris = mesh_of_shape(plate_with_holes(), tmp_path)  # facets only
    found = [c for c in im.detect_cylinders(tris) if c.full]  # whole cylinders
    assert sorted(round(2 * c.radius, 3) for c in found) == [4.0, 6.0, 8.0]  # diameters used to build
    assert all(c.concave and c.length == pytest.approx(10.0, abs=1e-4) for c in found)  # holes, 10 mm deep
    assert all(c.rms < 1e-4 for c in found)  # corners are on the circle
    by_d = {round(2 * c.radius): c for c in found}  # lookup
    assert by_d[8].centre[0] == pytest.approx(30.0, abs=1e-3) and by_d[8].centre[1] == pytest.approx(30.0, abs=1e-3)  # position of the 8 mm hole
    assert abs(by_d[8].axis[2]) == pytest.approx(1.0, abs=1e-6)  # vertical axis


def test_facet_solid_has_no_recognised_holes_but_the_converted_one_has(tmp_path):  # the whole point
    shape = plate_with_holes()  # exact plate
    tris = mesh_of_shape(shape, tmp_path)  # facets
    facet_solid, reason = io.mesh_to_solid(tris)  # as before
    assert facet_solid is not None and not [f for f in rec.recognize(facet_solid) if f.kind == "hole"]  # facets: no holes seen
    solid, note, cyls, done = im.mesh_to_solid_with_cylinders(tris)  # with primitives
    assert solid is not None and len(done) == 3 and "3 cylinder(s) found" in note  # all three rebuilt
    holes = sorted((f for f in rec.recognize(solid) if f.kind == "hole"), key=lambda f: f.params["d"])  # recognised now
    assert [round(h.params["d"], 6) for h in holes] == [4.0, 6.0, 8.0]  # diameters
    assert all(h.params["through"] and h.params["depth"] == pytest.approx(10.0, abs=1e-6) for h in holes)  # through, 10 mm
    expect = 60 * 40 * 10 - sum(math.pi * (d / 2) ** 2 * 10 for _x, _y, d in HOLES)  # hand value with true circles
    assert volume(solid) == pytest.approx(expect, rel=1e-6)  # exact cylinders through the mesh corners
    assert volume(facet_solid) > expect  # facet holes are inscribed polygons, a little smaller than the circles, so the facet solid has more material
    assert [f.editable for f in holes] == [True, True, True]  # and editable like any hole


def test_converted_hole_can_be_resized_like_a_native_one(tmp_path):
    solid = im.mesh_to_solid_with_cylinders(mesh_of_shape(plate_with_holes(), tmp_path))[0]  # converted
    out = rec.apply_hole_edit(solid, {"op": "resize", "x": 30, "y": 30, "z": 5, "d_old": 8.0, "d_new": 12.0})  # 8 -> 12 mm
    expect = 60 * 40 * 10 - math.pi * (4 + 9 + 36) * 10  # holes of 4, 6 and 12 mm: radii 2, 3, 6, so (4 + 9 + 36) pi x 10 comes out of 24000
    assert volume(out) == pytest.approx(expect, rel=1e-6)  # exact


def test_pin_on_a_plate_becomes_a_true_boss(tmp_path):
    s, b = Sketch(name="S"), Sketch(name="B")  # outlines
    s.add("rect", 0, 0, 60, 40)  # plate
    b.add("circle", 30, 20, 5.0)  # pin
    shape = build([Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 10.0, "z0": 0.0}),
                   Feature("extrude", "B", {"sketch": b.to_dict(), "sketch_name": "B", "depth": 5.0, "z0": 10.0, "mode": "add"})])  # plate and a 10 mm pin, 5 high
    tris = mesh_of_shape(shape, tmp_path)  # facets
    pins = [c for c in im.detect_cylinders(tris) if c.full and not c.concave]  # pins
    assert len(pins) == 1 and 2 * pins[0].radius == pytest.approx(10.0, abs=1e-3) and pins[0].length == pytest.approx(5.0, abs=1e-4)  # 10 mm x 5 mm
    solid, _note, _c, done = im.mesh_to_solid_with_cylinders(tris)  # convert
    assert len(done) == 1  # rebuilt
    assert volume(solid) == pytest.approx(60 * 40 * 10 + math.pi * 25 * 5, rel=1e-6)  # plate + exact pin
    boss = next(f for f in rec.recognize(solid) if f.kind == "boss")  # recognised
    assert boss.params["d"] == pytest.approx(10.0, abs=1e-6) and boss.params["height"] == pytest.approx(5.0, abs=1e-6) and boss.editable  # as built


def test_blind_hole_keeps_its_floor(tmp_path):  # the cutter must not go through the bottom
    s = Sketch(name="S")  # plate
    s.add("rect", 0, 0, 40, 40)  # 40 x 40
    pocket = Sketch(name="P")  # blind hole outline
    pocket.add("circle", 20, 20, 6.0)  # 12 mm
    shape = build([Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 10.0, "z0": 0.0}),
                   Feature("extrude", "P", {"sketch": pocket.to_dict(), "sketch_name": "P", "depth": 6.0, "z0": 4.0, "mode": "cut"})])  # 6 deep from the top
    solid, _note, _c, done = im.mesh_to_solid_with_cylinders(mesh_of_shape(shape, tmp_path))  # convert
    assert len(done) == 1  # rebuilt
    assert volume(solid) == pytest.approx(40 * 40 * 10 - math.pi * 36 * 6, rel=1e-6)  # 16000 - 216 pi
    hole = next(f for f in rec.recognize(solid) if f.kind == "hole")  # recognised
    assert not hole.params["through"] and hole.params["depth"] == pytest.approx(6.0, abs=1e-6) and hole.params["d"] == pytest.approx(12.0, abs=1e-6)  # blind 6 mm


def test_round_ends_of_a_slot_are_found_as_part_round_walls(tmp_path):  # tangent flats must not hide the arcs
    s = Sketch(name="S")  # stadium: 40 x 20 with R10 ends, drawn as lines and arcs
    s.add("line", 10, 0, 30, 0)  # bottom
    s.add("arc", 30, 10, 10, -90.0, 90.0)  # right end
    s.add("line", 30, 20, 10, 20)  # top
    s.add("arc", 10, 10, 10, 90.0, 270.0)  # left end
    shape = build([Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 8.0, "z0": 0.0})])  # slot-shaped block
    assert volume(shape) == pytest.approx((20 * 20 + math.pi * 100) * 8, rel=1e-3)  # hand value: rectangle + two half discs
    found = im.detect_cylinders(mesh_of_shape(shape, tmp_path))  # facets
    arcs = [c for c in found if not c.full and not c.concave]  # the two round ends
    assert len(arcs) == 2 and all(c.radius == pytest.approx(10.0, abs=1e-3) for c in arcs)  # R10
    assert all(c.span_deg == pytest.approx(180.0, abs=12.0) for c in arcs)  # half circles (to within one facet)


def test_free_form_and_flat_meshes_give_no_cylinders():
    cube = [((0, 0, 0), (1, 0, 0), (1, 1, 0)), ((0, 0, 0), (1, 1, 0), (0, 1, 0))] * 6  # junk flat triangles
    assert im.detect_cylinders(cube) == []  # nothing round
    sphere = []  # a small UV sphere
    n = 12  # segments
    def p(i, j):  # point on the unit sphere
        th, ph = math.pi * i / n, 2 * math.pi * j / n  # angles
        return (math.sin(th) * math.cos(ph), math.sin(th) * math.sin(ph), math.cos(th))  # point
    for i in range(n):  # rings
        for j in range(n):  # segments
            sphere.append((p(i, j), p(i + 1, j), p(i + 1, j + 1)))  # triangle
            sphere.append((p(i, j), p(i + 1, j + 1), p(i, j + 1)))  # triangle
    assert im.detect_cylinders(sphere) == []  # a sphere is not a cylinder


def test_import_file_can_convert_the_mesh_with_primitives(tmp_path):  # engine switch on the generic importer
    path = tmp_path / "plate.stl"  # file
    io.export_shape(plate_with_holes(), path)  # write facets
    plain = io.import_file(path)  # default: facets
    assert not [f for f in rec.recognize(plain.shape) if f.kind == "hole"]  # no holes seen
    res = io.import_file(path, mesh_primitives=True)  # with primitives
    assert len([f for f in rec.recognize(res.shape) if f.kind == "hole"]) == 3  # three holes
    assert any("rebuilt as true cylinders" in w for w in res.warnings)  # said so
