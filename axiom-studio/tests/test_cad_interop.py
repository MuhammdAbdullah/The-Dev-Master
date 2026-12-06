"""Interop engine: import and export round trips, units, meshes, DXF, healing, feature recognition. Every number is checked against a hand calculation."""  # module purpose

import math
import zipfile

import pytest

pytest.importorskip("OCP")  # engine missing: skip

from axiom.engines import interop as io  # noqa: E402
from axiom.engines import interop_recognize as rec  # noqa: E402
from axiom.engines.features import Feature, FeatureError, bbox, build, volume  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402

PLATE = (60.0, 40.0, 10.0)  # x, y, z of the test plate


def plate_features(holes=((10, 10, 4.0), (50, 10, 6.0), (30, 30, 8.0)), extra=()):  # 60 x 40 x 10 plate with through holes (x, y, d)
    s = Sketch(name="S")  # outline
    s.add("rect", 0, 0, PLATE[0], PLATE[1])  # rectangle
    feats = [Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "sketch_name": "S", "depth": PLATE[2], "z0": 0.0})]  # base
    for i, (x, y, d) in enumerate(holes, start=1):  # drilled holes
        feats.append(Feature("hole", f"Hole {i}", {"x": x, "y": y, "d": d}))  # through
    return feats + list(extra)  # history


@pytest.fixture
def plate():  # the built plate
    return build(plate_features())  # shape


def hole_volume(d, h=PLATE[2]):  # cylinder volume
    return math.pi * (d / 2) ** 2 * h


EXPECT = PLATE[0] * PLATE[1] * PLATE[2] - sum(hole_volume(d) for d in (4.0, 6.0, 8.0))  # hand calculation


def test_plate_volume_matches_hand_calculation(plate):  # fixture sanity
    assert volume(plate) == pytest.approx(EXPECT, rel=1e-9)  # exact


@pytest.mark.parametrize("ext", [".step", ".brep", ".iges"])  # exact formats
def test_exact_round_trip_volume_bbox_faces(plate, tmp_path, ext):  # export then import
    path = tmp_path / f"p{ext}"  # file
    assert io.export_shape(plate, path) in ("STEP", "BREP", "IGES")  # written
    res = io.import_file(path)  # read
    assert volume(res.shape) == pytest.approx(EXPECT, rel=1e-6)  # same volume
    for a, b in zip(bbox(res.shape), bbox(plate)):  # same extent
        assert a == pytest.approx(b, abs=1e-4)  # mm
    if ext != ".iges":  # IGES may come back as faces only
        assert io.count(res.shape, "face") == io.count(plate, "face") == 6 + 3  # 6 box faces + 3 cylinder walls
        assert res.health.valid and res.health.free_edges == 0  # clean


def test_step_units_inch_export_reads_back_in_mm(plate, tmp_path):  # units option
    path = tmp_path / "in.step"  # file
    io.export_shape(plate, path, units="in")  # declared in inches
    unit, src = io.step_units(path)  # detect
    assert (unit, src) == ("in", "file")  # file says inches
    res = io.import_file(path)  # read
    assert res.units == "in" and res.unit_source == "file"  # reported
    assert volume(res.shape) == pytest.approx(EXPECT, rel=1e-6)  # scaled back to mm by the reader
    assert bbox(res.shape)[3] == pytest.approx(60.0, abs=1e-4)  # 60 mm


def test_unit_override_scales(plate, tmp_path):  # a file with no unit that was really inches
    path = tmp_path / "x.brep"  # no unit in BREP
    io.export_shape(plate, path)  # write
    res = io.import_file(path, units="in")  # user says inches
    assert bbox(res.shape)[3] == pytest.approx(60.0 * 25.4, abs=1e-3)  # scaled
    assert res.unit_source == "user" and res.scale == pytest.approx(25.4)  # recorded


@pytest.mark.parametrize("ext", [".stl", ".obj", ".3mf"])  # mesh formats
def test_mesh_round_trip_becomes_solid(tmp_path, ext):  # box -> mesh -> solid with merged flat faces
    box = build(plate_features(holes=()))  # plain 60 x 40 x 10
    path = tmp_path / f"b{ext}"  # file
    io.export_shape(box, path)  # write
    res = io.import_file(path)  # read
    assert res.shape is not None, res.warnings  # became a solid
    assert volume(res.shape) == pytest.approx(60 * 40 * 10, rel=1e-6)  # exact box
    assert io.count(res.shape, "face") == 6  # 12 triangles merged to 6 faces
    assert bbox(res.shape)[3] == pytest.approx(60.0, abs=1e-5)  # extent


def test_mesh_with_holes_keeps_hole_volume_within_facet_error(plate, tmp_path):  # cylinders are facets
    path = tmp_path / "p.stl"  # file
    io.export_shape(plate, path)  # write
    res = io.import_file(path)  # read
    assert res.shape is not None, res.warnings  # solid
    assert volume(res.shape) == pytest.approx(EXPECT, rel=0.005)  # tessellation error under 0.5 %
    assert io.count(res.shape, "face") > 9  # faceted cylinders


def test_open_mesh_stays_reference(tmp_path):  # a cube with one side missing
    p = tmp_path / "open.obj"  # file
    verts = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]  # cube corners
    quads = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7)]  # five faces
    p.write_text("".join(f"v {x} {y} {z}\n" for x, y, z in verts) + "".join(f"f {a} {b} {c} {d}\n" for a, b, c, d in quads))  # obj with quads
    res = io.import_file(p)  # read
    assert res.shape is None and len(res.mesh) == 10  # reference mesh: 5 quads = 10 triangles
    assert any("not closed" in w for w in res.warnings)  # explained
    assert io.mesh_bbox(res.mesh)[3] == 10  # extent


def test_3mf_unit_attribute_is_applied(tmp_path):  # a 3MF in inches
    box = build(plate_features(holes=()))  # box
    p = tmp_path / "in.3mf"  # file
    io.export_shape(box, p, units="in")  # inches
    with zipfile.ZipFile(p) as z:  # inspect
        assert b'unit="inch"' in z.read("3D/3dmodel.model")  # declared
    res = io.import_file(p)  # read
    assert res.units == "in" and res.unit_source == "file"  # detected
    assert bbox(res.shape)[3] == pytest.approx(60.0, abs=1e-4)  # back in mm


def test_stl_units_scale_on_export(plate, tmp_path):  # coordinates in the chosen unit
    box = build(plate_features(holes=()))  # box
    p = tmp_path / "cm.stl"  # file
    io.export_shape(box, p, units="cm")  # centimetres
    from axiom.engines import cad  # reader
    tris = cad.read_stl(p)  # triangles
    assert io.mesh_bbox(tris)[3] == pytest.approx(6.0, abs=1e-4)  # 60 mm = 6 cm


def test_step_assembly_names_colours_and_positions(tmp_path):  # XCAF round trip
    a = build(plate_features(holes=()))  # plate
    from axiom.engines.features import _translate  # mover
    b = _translate(a, 100, 0, 0)  # second part
    p = tmp_path / "asm.step"  # file
    io.write_step_assembly([("Base plate", a, "#FF0000"), ("Right plate", b, "#00FF00")], p, top_name="Top")  # two coloured parts
    res = io.import_file(p)  # read
    assert res.is_assembly and len(res.parts) == 2  # two bodies
    by = {q.name: q for q in res.parts}  # by name
    assert set(by) == {"Base plate", "Right plate"}  # names kept
    assert by["Base plate"].colour == "#FF0000" and by["Right plate"].colour == "#00FF00"  # colours kept
    assert bbox(by["Right plate"].shape)[0] == pytest.approx(100.0, abs=1e-4)  # position kept
    assert volume(res.shape) == pytest.approx(2 * 60 * 40 * 10, rel=1e-6)  # both bodies in the compound


def test_store_import_and_feature_with_cut_and_fillet(plate, tmp_path):  # imported body as the base of a history
    src = tmp_path / "p.step"  # file
    io.export_shape(plate, src)  # write
    res = io.import_file(src)  # read
    params = io.store_import(res, tmp_path / "proj" / "cad" / "imports")  # keep in the project
    io.set_project_root(tmp_path / "proj")  # where relative paths live
    try:  # cleanup of the global afterwards
        base = Feature("imported", "Imported 1", params)  # base body
        s = Sketch(name="C")  # pocket outline
        s.add("rect", 20, 15, 20, 10)  # 20 x 10 pocket
        cut = Feature("extrude", "Cut 1", {"sketch": s.to_dict(), "sketch_name": "C", "depth": 4.0, "z0": 6.0, "mode": "cut"})  # 4 mm deep from the top
        shape = build([base, cut])  # history works on the import
        assert volume(shape) == pytest.approx(EXPECT - 20 * 10 * 4, rel=1e-6)  # cut volume removed
        hole = Feature("hole", "Hole 9", {"x": 30, "y": 5, "d": 3.0})  # extra hole drilled into the import
        assert volume(build([base, hole])) == pytest.approx(EXPECT - hole_volume(3.0), rel=1e-6)  # exact
        fil = Feature("fillet", "Fillet 1", {"size": 2.0, "edges": "vertical"})  # round the four vertical outer edges (and hole-free)
        assert volume(build([base, fil])) < EXPECT  # fillet removes material
    finally:  # reset
        io.set_project_root(None)  # clear


def test_missing_import_file_is_a_clear_error(tmp_path):  # moved project
    io.set_project_root(tmp_path)  # root
    try:  # reset after
        with pytest.raises(FeatureError, match="missing"):  # clear message
            build([Feature("imported", "Imported 1", {"file": "cad/imports/gone.brep"})])  # nothing there
    finally:  # clear
        io.set_project_root(None)  # reset


# ---- DXF -------------------------------------------------------------------------------
def test_dxf_sketch_round_trip(tmp_path):  # sketch -> DXF -> sketch
    s = Sketch(name="D")  # sketch
    s.add("line", 0, 0, 50, 0)  # line
    s.add("circle", 20, 20, 5)  # circle
    s.add_arc(10, 10, 8, 30, 120)  # arc
    s.add("rect", 60, 0, 10, 5)  # rectangle (four lines)
    p = tmp_path / "s.dxf"  # file
    assert io.sketch_to_dxf(s, p) == 7  # line + circle + arc + 4 sides
    res = io.read_dxf(p)  # read
    assert res.units == "mm" and res.unit_source == "file"  # unit header
    kinds = sorted(e[0] for e in res.entities)  # kinds
    assert kinds == ["arc", "circle", "line", "line", "line", "line", "line"]  # all back
    arc = next(e for e in res.entities if e[0] == "arc")  # arc
    assert arc[1:4] == pytest.approx((10, 10, 8)) and arc[4] == pytest.approx(30) and arc[5] == pytest.approx(120)  # exact
    back = io.dxf_to_sketch(res)  # sketch
    assert len(back.entities) == 7  # entities


def test_dxf_reader_lwpolyline_bulge_units_and_tolerance(tmp_path):  # hand-written DXF with junk and inches
    # square 2 x 2 inches with one rounded corner by a bulge of tan(22.5deg)=0.41421 (quarter circle), plus a circle of radius 0.5 in
    text = "\n".join(["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "1", "0", "ENDSEC", "garbage line", "0", "SECTION", "2", "ENTITIES",
                      "0", "LWPOLYLINE", "8", "OUT", "90", "4", "70", "1", "10", "0", "20", "0", "10", "2", "20", "0", "42", "0.41421356", "10", "2", "20", "2", "10", "0", "20", "2",
                      "0", "CIRCLE", "8", "HOLES", "10", "1", "20", "1", "40", "0.5", "0", "TEXT", "1", "hello", "0", "ENDSEC", "0", "EOF"])  # file
    p = tmp_path / "t.dxf"  # file
    p.write_text(text)  # write
    res = io.read_dxf(p)  # read
    assert res.units == "in"  # from header
    arcs = [e for e in res.entities if e[0] == "arc"]  # the bulge
    assert len(arcs) == 1  # one bulge
    chord = 2.0 * 25.4  # (2,0)->(2,2) is 2 in long
    assert arcs[0][3] == pytest.approx(chord / (2 * math.sin(math.radians(45))), rel=1e-5)  # r = chord / (2 sin(theta/2)), theta = 90 deg
    assert sum(1 for e in res.entities if e[0] == "line") == 3  # three straight sides
    circle = next(e for e in res.entities if e[0] == "circle")  # circle
    assert circle[3] == pytest.approx(0.5 * 25.4) and circle[1] == pytest.approx(25.4)  # inches to mm
    assert res.layers == {"OUT": 4, "HOLES": 1}  # layers
    assert res.skipped == {"TEXT": 1}  # reported
    assert res.warnings  # said so


def test_dxf_binary_is_refused(tmp_path):  # honest error
    p = tmp_path / "b.dxf"  # file
    p.write_bytes(b"AutoCAD Binary DXF\r\n\x1a\x00" + b"\x00" * 20)  # binary header
    with pytest.raises(FeatureError, match="Binary DXF"):  # message
        io.read_dxf(p)  # refuse


def test_planar_face_dxf_has_outline_and_hole_circles(plate, tmp_path):  # top face of the plate
    from axiom.engines.picking import Topology  # numbering
    topo = Topology(plate)  # faces
    top = next(f for f, info in zip(topo.face_shapes, topo.faces) if info.type == "plane" and info.normal[2] > 0.9)  # +z face
    p = tmp_path / "f.dxf"  # file
    n = io.face_to_dxf(top, p)  # write
    assert n == 4 + 3  # four sides and three hole circles
    res = io.read_dxf(p)  # read
    circles = sorted(e[3] for e in res.entities if e[0] == "circle")  # radii
    assert circles == pytest.approx([2.0, 3.0, 4.0])  # hole diameters 4, 6, 8
    xs = [v for e in res.entities if e[0] == "line" for v in (e[1], e[3])]  # line x
    ys = [v for e in res.entities if e[0] == "line" for v in (e[2], e[4])]  # line y
    assert max(xs) - min(xs) == pytest.approx(60.0) and max(ys) - min(ys) == pytest.approx(40.0)  # outline size


# ---- checking and healing --------------------------------------------------------------
def test_check_reports_a_valid_solid(plate):  # clean part
    r = io.check(plate)  # report
    assert r.valid and r.solids == 1 and r.free_edges == 0 and r.faces == 9  # facts
    assert r.volume_mm3 == pytest.approx(EXPECT, rel=1e-9)  # volume


def test_heal_sews_a_shell_with_gaps_into_a_solid():  # open shell of a box, faces not joined
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # primitive
    from OCP.TopAbs import TopAbs_FACE  # kind
    from OCP.TopExp import TopExp_Explorer  # walker
    box = BRepPrimAPI_MakeBox(10, 20, 30).Shape()  # box
    faces = []  # loose faces
    ex = TopExp_Explorer(box, TopAbs_FACE)  # walk
    while ex.More():  # collect
        faces.append(ex.Current())  # face
        ex.Next()  # next
    loose = io.compound([_copy(f) for f in faces])  # unconnected copies: every edge is free
    before = io.check(loose)  # report
    assert before.solids == 0 and before.free_edges == 24  # 6 faces x 4 edges
    healed, after = io.heal_shape(loose)  # fix
    assert after.solids == 1 and after.free_edges == 0 and after.valid  # solid again
    assert volume(healed) == pytest.approx(10 * 20 * 30, rel=1e-9)  # exact volume
    assert any("Sewed" in f for f in after.fixes)  # logged


def _copy(shape):  # independent copy of a face
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy  # copier
    return BRepBuilderAPI_Copy(shape, True).Shape()  # copy


# ---- feature recognition ---------------------------------------------------------------
def holes_of(found):  # hole records
    return sorted((h for h in found if h.kind == "hole"), key=lambda h: h.params["d"])


@pytest.mark.parametrize("ext", [".step", ".brep"])  # the shape after a file round trip
def test_recognise_holes_matches_the_diameters_used_to_build(plate, tmp_path, ext):  # the key check
    p = tmp_path / f"r{ext}"  # file
    io.export_shape(plate, p)  # write
    shape = io.import_file(p).shape  # read back
    holes = holes_of(rec.recognize(shape))  # recognised
    assert [round(h.params["d"], 6) for h in holes] == [4.0, 6.0, 8.0]  # diameters
    for h in holes:  # each
        assert h.params["through"] and h.params["depth"] == pytest.approx(10.0, abs=1e-6)  # through, 10 mm
        assert h.params["style"] == "plain" and h.editable  # plain, editable
    c = {round(h.params["d"]): h.params["centre"] for h in holes}  # entry centres
    assert c[4][:2] == pytest.approx((10, 10), abs=1e-6) and c[6][:2] == pytest.approx((50, 10), abs=1e-6) and c[8][:2] == pytest.approx((30, 30), abs=1e-6)  # positions
    assert all(h.params["centre"][2] == pytest.approx(10.0) for h in holes)  # entry on the top face
    summary = rec.summarize(rec.recognize(shape))  # counts
    assert summary["holes"] == 3 and summary["holes_by_diameter"] == {4.0: 1, 6.0: 1, 8.0: 1}  # tally


def test_blind_counterbore_and_countersink_holes():  # features built by the hole tool
    feats = plate_features(holes=()) + [
        Feature("hole", "H1", {"x": 15, "y": 20, "d": 5.0, "depth": 6.0}),  # blind 6 mm
        Feature("hole", "H2", {"x": 40, "y": 20, "d": 4.0, "type": "counterbore", "cbore_d": 8.0, "cbore_depth": 3.0}),  # through with counterbore
        Feature("hole", "H3", {"x": 40, "y": 8, "d": 3.0, "type": "countersink", "csink_d": 6.0})]  # through with 90 degree countersink
    found = rec.recognize(build(feats))  # recognise
    holes = {round(h.params["d"], 3): h for h in found if h.kind == "hole"}  # by diameter
    assert set(holes) == {5.0, 4.0, 3.0}  # three holes (counterbore and cone are part of their hole, not extra holes)
    blind = holes[5.0].params  # blind
    assert not blind["through"] and blind["depth"] == pytest.approx(6.0, abs=1e-6) and blind["bottom"] == "low"  # blind from the top
    cb = holes[4.0].params  # counterbore
    assert cb["through"] and cb["style"] == "counterbore" and cb["cbore_d"] == pytest.approx(8.0) and cb["cbore_depth"] == pytest.approx(3.0, abs=1e-6)  # counterbore
    assert cb["depth"] == pytest.approx(7.0, abs=1e-6)  # narrow section = 10 - 3
    cs = holes[3.0].params  # countersink
    assert cs["style"] == "countersink" and cs["csink_d"] == pytest.approx(6.0, abs=1e-2) and cs["csink_angle"] == pytest.approx(90.0, abs=0.01)  # 90 degrees


def test_fillets_bosses_pockets_and_planar_faces():  # other recognised kinds
    s = Sketch(name="B")  # boss circle
    s.add("circle", 30, 20, 5.0)  # 10 mm boss
    p = Sketch(name="P")  # pocket outline
    p.add("rect", 5, 5, 18, 8)  # 18 x 8, clear of the boss
    feats = plate_features(holes=()) + [
        Feature("fillet", "F1", {"size": 3.0, "edges": "vertical"}),  # four R3 corners
        Feature("extrude", "Boss", {"sketch": s.to_dict(), "sketch_name": "B", "depth": 5.0, "z0": 10.0, "mode": "add"}),  # boss 5 high on top
        Feature("extrude", "Pocket", {"sketch": p.to_dict(), "sketch_name": "P", "depth": 4.0, "z0": 6.0, "mode": "cut"})]  # pocket 4 deep
    found = rec.recognize(build(feats))  # recognise
    fil = [f for f in found if f.kind == "fillet"]  # fillets
    assert len(fil) == 4 and all(f.params["radius"] == pytest.approx(3.0) for f in fil)  # four R3
    assert rec.summarize(found)["fillets_by_radius"] == {3.0: 4}  # tally
    boss = [f for f in found if f.kind == "boss"]  # bosses
    assert any(b.params["d"] == pytest.approx(10.0) and b.params["height"] == pytest.approx(5.0, abs=1e-6) for b in boss)  # the pin
    pockets = [f for f in found if f.kind == "pocket"]  # pockets
    assert len(pockets) == 1  # one
    assert pockets[0].params["depth"] == pytest.approx(4.0, abs=1e-6) and pockets[0].params["floor_area"] == pytest.approx(144.0, abs=1e-6)  # 18 x 8 floor
    assert any(f.kind == "planar_face" and f.params["area"] > 100 for f in found)  # flat faces listed


def test_resize_hole_by_replacing_the_cylinder(plate):  # edit action
    before = volume(plate)  # start
    edit = {"op": "resize", "x": 10, "y": 10, "z": 5, "d_old": 4.0, "d_new": 7.0}  # 4 -> 7 mm
    out = rec.apply_hole_edit(plate, edit)  # edit
    assert volume(out) == pytest.approx(before - (hole_volume(7.0) - hole_volume(4.0)), rel=1e-7)  # exact volume change
    ds = [round(h.params["d"], 6) for h in holes_of(rec.recognize(out))]  # new holes
    assert ds == [6.0, 7.0, 8.0]  # re-recognised with the new size


def test_delete_and_move_hole(plate):  # fill and move
    out = rec.apply_hole_edit(plate, {"op": "delete", "x": 50, "y": 10, "z": 5, "d_old": 6.0})  # remove the 6 mm hole
    assert volume(out) == pytest.approx(volume(plate) + hole_volume(6.0), rel=1e-7)  # material back
    moved = rec.apply_hole_edit(plate, {"op": "move", "x": 30, "y": 30, "z": 5, "d_old": 8.0, "dx": 0, "dy": -10, "dz": 0})  # 10 mm down in y
    assert volume(moved) == pytest.approx(volume(plate), rel=1e-7)  # same volume
    h8 = next(h for h in rec.recognize(moved) if h.kind == "hole" and abs(h.params["d"] - 8) < 1e-6)  # moved hole
    assert h8.params["centre"][:2] == pytest.approx((30, 20), abs=1e-6)  # new centre
    with pytest.raises(FeatureError, match="No hole"):  # wrong place
        rec.apply_hole_edit(plate, {"op": "resize", "x": 1, "y": 1, "z": 5, "d_old": 4.0, "d_new": 5.0})  # nothing there


def test_hole_edit_works_as_a_history_feature_on_an_import(plate, tmp_path):  # resize in the feature history
    src = tmp_path / "p.step"  # file
    io.export_shape(plate, src)  # write
    params = io.store_import(io.import_file(src), tmp_path / "proj" / "cad" / "imports")  # keep
    io.set_project_root(tmp_path / "proj")  # root
    try:  # reset after
        feats = [Feature("imported", "Imported 1", params), Feature("hole_edit", "Resize 1", {"op": "resize", "x": 30, "y": 30, "z": 5, "d_old": 8.0, "d_new": 12.0})]  # history
        out = build(feats)  # rebuild
        assert volume(out) == pytest.approx(EXPECT + hole_volume(8.0) - hole_volume(12.0), rel=1e-6)  # exact
    finally:  # reset
        io.set_project_root(None)  # clear


def test_colours_follow_faces_after_a_cut(tmp_path):  # coloured imported face stays coloured
    box = build(plate_features(holes=()))  # box
    p = tmp_path / "c.step"  # file
    io.write_step_assembly([("Red box", box, "#FF0000")], p)  # one coloured part
    res = io.import_file(p)  # read
    params = io.store_import(res, tmp_path / "proj" / "cad" / "imports")  # keep
    io.set_project_root(tmp_path / "proj")  # root
    try:  # reset after
        shape = build([Feature("imported", "I", params), Feature("hole", "H", {"x": 30, "y": 20, "d": 6.0})])  # drilled
        groups = io.colour_groups(shape, io.load_colour_map(params))  # colours of the current faces
        assert list(groups) == ["#FF0000"] and len(groups["#FF0000"]) == 4  # the four side faces keep the colour (top and bottom now have a hole)
    finally:  # reset
        io.set_project_root(None)  # clear
