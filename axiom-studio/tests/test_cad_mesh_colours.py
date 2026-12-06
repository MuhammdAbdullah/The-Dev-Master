"""Colours through OBJ/MTL and 3MF, both directions (write from a shape, read back as a solid with colours). Volumes are hand calculated."""  # module purpose

import math  # hand calculations
import zipfile  # 3MF container

import pytest  # test framework

pytest.importorskip("OCP")  # engine missing: skip

from axiom.engines import interop as io  # noqa: E402
from axiom.engines.features import Feature, _faces, build, volume  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402


def box(w=30.0, d=20.0, h=10.0):  # a plain box on the origin
    s = Sketch(name="S")  # outline
    s.add("rect", 0, 0, w, d)  # rectangle
    return build([Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": h, "z0": 0.0})])  # shape


def top_face_index(shape):  # the face with the highest centre
    best, best_z = 0, -1e9  # result
    for i, f in enumerate(_faces(shape)):  # each
        z = io.face_signature(f)[2]  # centre height
        if z > best_z:  # higher
            best, best_z = i, z  # keep
    return best  # index


def test_obj_mtl_body_colour_round_trip(tmp_path):  # whole-body colour
    b = box()  # 30 x 20 x 10
    out = tmp_path / "red.obj"  # file
    io.export_shape(b, out, colour="#FF0000")  # write
    mtl = (tmp_path / "red.mtl").read_text()  # material file
    assert "Kd 1.0000 0.0000 0.0000" in mtl and "mtllib red.mtl" in out.read_text()  # red material named in the OBJ
    res = io.import_file(out)  # read back
    assert res.shape is not None and volume(res.shape) == pytest.approx(30 * 20 * 10, rel=1e-6)  # 6000 mm3
    assert res.parts[0].colour == "#FF0000" and not res.parts[0].face_colours  # one colour on the body
    tris, cols = io.read_obj_colours(out)  # the raw reader
    assert len(tris) == len(cols) == 12 and set(cols) == {"#FF0000"}  # 12 triangles of a box, all red


def test_obj_mtl_face_colour_round_trip(tmp_path):  # one coloured face on a grey body
    b = box()  # box
    out = tmp_path / "two.obj"  # file
    ti = top_face_index(b)  # top face
    io.export_shape(b, out, colour="#808080", face_colours={ti: "#0000FF"})  # blue top
    res = io.import_file(out)  # read back
    part = res.parts[0]  # the body
    assert part.colour == "#808080"  # body colour is the majority
    assert len(part.face_colours) == 1 and part.face_colours[0][1] == "#0000FF"  # one blue face
    assert io.face_signature(part.face_colours[0][0])[2] == pytest.approx(10.0, abs=1e-3)  # it is the top face (z = 10)
    assert io.face_signature(part.face_colours[0][0])[3] == pytest.approx(30 * 20, abs=1e-2)  # 600 mm2
    assert volume(res.shape) == pytest.approx(6000.0, rel=1e-6)  # geometry unchanged


def test_obj_missing_mtl_only_loses_colours(tmp_path):  # damaged export
    out = tmp_path / "x.obj"  # file
    io.export_shape(box(), out, colour="#00FF00")  # write
    (tmp_path / "x.mtl").unlink()  # lose the library
    res = io.import_file(out)  # read
    assert volume(res.shape) == pytest.approx(6000.0, rel=1e-6) and res.parts[0].colour == ""  # geometry fine, no colour


def test_3mf_body_and_face_colours_round_trip(tmp_path):
    b = box(20.0, 20.0, 5.0)  # 2000 mm3
    out = tmp_path / "c.3mf"  # file
    ti = top_face_index(b)  # top
    io.export_shape(b, out, colour="#FFCC00", face_colours={ti: "#00AA55"})  # write
    with zipfile.ZipFile(out) as z:  # inspect the XML
        xml = z.read("3D/3dmodel.model").decode()  # model
    assert "basematerials" in xml and "#FFCC00" in xml and "#00AA55" in xml  # materials written
    res = io.import_file(out)  # read back
    assert volume(res.shape) == pytest.approx(2000.0, rel=1e-6)  # volume
    part = res.parts[0]  # body
    assert part.colour == "#FFCC00" and [c for _f, c in part.face_colours] == ["#00AA55"]  # colours back
    assert io.face_signature(part.face_colours[0][0])[2] == pytest.approx(5.0, abs=1e-3)  # on the top face


def test_3mf_two_bodies_keep_their_own_colours(tmp_path):  # an assembly written as two objects
    from axiom.engines.features import _translate  # mover
    a, c = box(10, 10, 10), _translate(box(10, 10, 10), 20, 0, 0)  # two cubes
    out = tmp_path / "two.3mf"  # file
    io.write_3mf([("A", a, "#FF0000"), ("C", c, "#0000FF")], out)  # write
    tris, cols, unit = io.read_3mf_colours(out)  # read
    assert unit == "millimeter" and len(tris) == 24 and sorted(set(cols)) == ["#0000FF", "#FF0000"]  # 2 x 12 triangles, two colours
    assert cols.count("#FF0000") == 12 and cols.count("#0000FF") == 12  # per body


def test_obj_assembly_objects_and_colours(tmp_path):  # several bodies in one OBJ
    from axiom.engines.features import _translate  # mover
    out = tmp_path / "asm.obj"  # file
    io.write_obj([("A", box(10, 10, 10), "#FF0000"), ("B", _translate(box(10, 10, 10), 20, 0, 0), "#0000FF")], out)  # write
    text = out.read_text()  # content
    assert text.count("\no ") == 2 and "usemtl c_FF0000" in text and "usemtl c_0000FF" in text  # two objects, two materials
    tris, cols = io.read_obj_colours(out)  # read
    assert len(tris) == 24 and cols.count("#FF0000") == 12 and cols.count("#0000FF") == 12  # colours per body


def test_3mf_colour_group_of_the_materials_extension_is_read(tmp_path):  # files from slicers use colour groups
    xml = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:m="http://schemas.microsoft.com/3dmanufacturing/material/2015/02">'
           '<resources><m:colorgroup id="5"><m:color color="#10203040"/><m:color color="#AABBCC"/></m:colorgroup>'
           '<object id="1" type="model"><mesh><vertices><vertex x="0" y="0" z="0"/><vertex x="1" y="0" z="0"/><vertex x="0" y="1" z="0"/><vertex x="0" y="0" z="1"/></vertices>'
           '<triangles><triangle v1="0" v2="1" v3="2" pid="5" p1="0"/><triangle v1="0" v2="1" v3="3" pid="5" p1="1"/><triangle v1="0" v2="2" v3="3"/></triangles></mesh></object></resources><build><item objectid="1"/></build></model>')  # a tetrahedron's three sides
    path = tmp_path / "g.3mf"  # file
    with zipfile.ZipFile(path, "w") as z:  # container
        z.writestr("3D/3dmodel.model", xml)  # model
    tris, cols, _u = io.read_3mf_colours(path)  # read
    assert cols == ["#102030", "#AABBCC", ""]  # alpha dropped, uncoloured triangle empty
    assert len(tris) == 3  # triangles


def test_reference_mesh_gets_its_dominant_colour(tmp_path):  # an open mesh cannot become a solid but keeps its colour
    out = tmp_path / "open.obj"  # file
    out.write_text("mtllib open.mtl\nv 0 0 0\nv 10 0 0\nv 0 10 0\nusemtl m\nf 1 2 3\n")  # one triangle
    (tmp_path / "open.mtl").write_text("newmtl m\nKd 0.0000 0.5020 0.0000\n")  # green
    res = io.import_file(out)  # read
    assert res.shape is None and res.colour == "#008000"  # reference mesh, green


def test_export_via_the_workspace_helpers_keep_unit_and_colour(tmp_path):  # inches and colour together
    out = tmp_path / "in.3mf"  # file
    io.export_shape(box(25.4, 25.4, 25.4), out, units="in", colour="#123456")  # a 1 in cube
    res = io.import_file(out)  # read
    assert volume(res.shape) == pytest.approx(25.4 ** 3, rel=1e-6) and res.units == "in" and res.parts[0].colour == "#123456"  # size and colour
