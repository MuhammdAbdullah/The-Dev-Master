"""Files and imported geometry in the CAD workspace (headless): import as a body or sub-assembly, history on an import, recognition and hole edits, export, DXF, design library."""  # module purpose

import math

import pytest

pytest.importorskip("OCP")  # features need the kernel

from PySide6.QtCore import QMimeData, QUrl  # drops

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import design_library as lib  # library
from axiom.engines import interop as io  # engine
from axiom.engines.features import Feature, bbox, build, volume  # shapes
from axiom.engines.sketch import Sketch  # sketches
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # window
from axiom.workspaces import cad_interop as ci  # module under test


def plate(holes=((10, 10, 4.0), (50, 10, 6.0), (30, 30, 8.0))):  # 60 x 40 x 10 plate with through holes
    s = Sketch(name="S")  # outline
    s.add("rect", 0, 0, 60, 40)  # rectangle
    feats = [Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 10.0, "z0": 0.0})]  # base
    feats += [Feature("hole", f"Hole {i}", {"x": x, "y": y, "d": d}) for i, (x, y, d) in enumerate(holes, start=1)]  # holes
    return feats  # history


EXPECT = 60 * 40 * 10 - sum(math.pi * (d / 2) ** 2 * 10 for d in (4.0, 6.0, 8.0))  # hand calculation


@pytest.fixture  # an empty CAD page with a private library
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    monkeypatch.setenv(lib.ENV, str(tmp_path / "library"))  # private library
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    p = win.pages["cad"]  # page
    p.reports = []  # captured reports
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    return p  # page


@pytest.fixture  # a STEP file of the plate
def step_file(tmp_path):
    path = tmp_path / "plate.step"  # file
    io.export_shape(build(plate()), path)  # write
    return path  # path


def test_files_tab_is_in_the_ribbon_and_enabled(page):  # ribbon
    for name in ("Import file", "Export file", "Export DXF", "Recognise features", "Check and heal", "Design library"):  # tools
        assert page.tool_buttons[name].isEnabled(), name  # working


def test_import_step_shows_as_an_editable_body(page, step_file):  # the central requirement
    res = page.import_path(step_file)  # import
    assert res is not None and page.part_shape is not None  # a body exists
    assert [f.kind for f in page.features] == ["imported"]  # one history step
    assert volume(page.part_shape) == pytest.approx(EXPECT, rel=1e-6)  # exact volume
    assert len(page.view.bodies) == 1 and page.view.bodies[0][0]  # drawn in the viewport
    assert page.ctx.project.path("cad/imports/plate.brep").exists()  # kept in the project
    cut = Sketch(name="C")  # pocket
    cut.add("rect", 20, 15, 20, 10)  # 20 x 10
    page.sketches.append(cut)  # drawn
    assert page.add_feature("cut", {"sketch": "C", "depth": 4.0, "z0": 6.0})  # a cut works on the import
    assert volume(page.part_shape) == pytest.approx(EXPECT - 20 * 10 * 4, rel=1e-6)  # exact
    assert page.add_feature("hole", {"x": 30, "y": 5, "d": 3.0, "type": "plain", "depth": 0})  # a hole too
    assert volume(page.part_shape) == pytest.approx(EXPECT - 800 - math.pi * 1.5 ** 2 * 10, rel=1e-6)  # exact


def test_imported_body_survives_a_reload(page, step_file):  # saved history finds its file again
    page.import_path(step_file)  # import
    page._init_interop()  # as a new session does
    page.features = __import__("axiom.engines.features", fromlist=["x"]).load_features(page._part_file())  # saved history
    assert page._rebuild_part()  # rebuilt from the project's BREP file
    assert volume(page.part_shape) == pytest.approx(EXPECT, rel=1e-6)  # same


def test_recognition_panel_data_and_hole_resize(page, step_file):  # key check on the workspace
    page.import_path(step_file)  # import
    found = page.recognize_features()  # recognise
    holes = sorted((f for f in found if f.kind == "hole"), key=lambda f: f.params["d"])  # holes
    assert [round(h.params["d"], 6) for h in holes] == [4.0, 6.0, 8.0]  # diameters used to build
    i = found.index(holes[0])  # the 4 mm hole
    assert page.edit_hole(i, "resize", d_new=7.0)  # edit
    assert [f.kind for f in page.features] == ["imported", "hole_edit"]  # history
    assert volume(page.part_shape) == pytest.approx(EXPECT + math.pi * 2 ** 2 * 10 - math.pi * 3.5 ** 2 * 10, rel=1e-6)  # exact
    ds = sorted(round(f.params["d"], 6) for f in page.recognize_features() if f.kind == "hole")  # again
    assert ds == [6.0, 7.0, 8.0]  # new size found
    page.select_recognized(page.recognized.index(next(f for f in page.recognized if f.kind == "hole")))  # highlight
    assert page.view.selection and all(p.kind == "face" for p in page.view.selection)  # faces picked in the view
    dlg = ci.RecognizeDialog(page, page)  # panel
    assert dlg.tree.topLevelItemCount() >= 2 and "3 hole" in dlg.summary.text()  # listed with counts


def test_hole_edit_row_label_and_edit(page, step_file):  # tree row and double-click edit
    page.import_path(step_file)  # import
    found = page.recognize_features()  # recognise
    page.edit_hole(next(i for i, f in enumerate(found) if f.kind == "hole" and abs(f.params["d"] - 8) < 1e-6), "resize", d_new=9.0)  # 8 -> 9
    assert "resize" in page._feature_label(page.features[1])  # label
    assert page.features[1].p["d_new"] == 9.0 and page.features[1].p["d_old"] == 8.0  # parameters kept


def test_imported_assembly_becomes_components_with_names_and_colours(page, tmp_path):  # sub-assembly
    from axiom.engines.features import _translate  # mover
    base = build(plate(holes=()))  # plain plate
    p = tmp_path / "asm.step"  # file
    io.write_step_assembly([("Base", base, "#FF0000"), ("Cover", _translate(base, 0, 0, 20), "#0000FF")], p, top_name="Box")  # two parts
    page.import_path(p)  # import
    assert [c.name for c in page.assembly.components] == ["Base-1", "Cover-1"]  # names from the file (the assembly numbers them)
    assert page.appearance == {"Base-1": "#FF0000", "Cover-1": "#0000FF"}  # colours from the file
    assert page.import_groups == {"asm": ["Base-1", "Cover-1"]}  # grouped
    assert io.exact_bbox(page._asm_placed["Cover-1"])[2] == pytest.approx(20.0, abs=1e-4)  # position kept
    assert [b[1].name().upper() for b in page.view.bodies] == ["#FF0000", "#0000FF"]  # drawn in their colours
    assert not page.features  # not a single body


def test_face_colours_of_an_imported_part_are_drawn_and_stay_pickable(page, tmp_path):  # colours in the viewport
    p = tmp_path / "red.step"  # file
    io.write_step_assembly([("Red plate", build(plate(holes=())), "#FF0000")], p)  # one coloured part
    page.import_path(p, as_assembly=False)  # as a body
    assert [b[1].name().upper() for b in page.view.bodies] == ["#FF0000"]  # red
    page.add_feature("hole", {"x": 30, "y": 20, "d": 6.0, "type": "plain", "depth": 0})  # drill it
    names = sorted(b[1].name().upper() for b in page.view.bodies)  # colours now
    assert names == ["#9AA4B1", "#FF0000"]  # side faces keep red, the new hole wall and the cut top and bottom are default grey
    assert all(k == "part" for k in page.view.body_keys)  # still pickable as the part


def test_mesh_import_solid_and_reference(page, tmp_path):  # STL
    box = build(plate(holes=()))  # plate
    stl = tmp_path / "box.stl"  # file
    io.export_shape(box, stl)  # write
    assert page.import_path(stl) is not None and volume(page.part_shape) == pytest.approx(24000, rel=1e-6)  # solid
    page2 = page  # an open mesh stays a reference
    obj = tmp_path / "open.obj"  # file
    verts = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0), (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10)]  # corners
    quads = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7)]  # five faces
    obj.write_text("".join(f"v {x} {y} {z}\n" for x, y, z in verts) + "".join(f"f {a} {b} {c} {d}\n" for a, b, c, d in quads))  # file
    before = len(page2.view.bodies)  # drawn bodies
    page2.import_path(obj)  # import
    assert len(page2.ref_meshes) == 1 and len(page2.view.bodies) == before + 1  # shown as reference
    page2._init_interop()  # reload
    assert len(page2.ref_meshes) == 1  # remembered


def test_bad_files_are_reported_not_raised(page, tmp_path):  # errors
    bad = tmp_path / "x.step"  # file
    bad.write_text("not a step file")  # junk
    assert page.import_path(bad) is None and page.import_path(tmp_path / "none.step") is None  # refused
    (tmp_path / "a.xyz").write_text("x")  # exists but unknown
    assert page.import_path(tmp_path / "a.xyz") is None  # unknown format
    assert any("Cannot import" in m for _l, m in page.reports) and len(page.reports) >= 3  # explained


def test_export_formats_with_units_round_trip(page, step_file, tmp_path):  # export then import compares volume, bbox, faces
    page.import_path(step_file)  # import
    base_faces = io.count(page.part_shape, "face")  # faces now
    for ext, tol in ((".step", 1e-6), (".brep", 1e-9), (".iges", 1e-6)):  # exact formats
        out = tmp_path / f"out{ext}"  # file
        assert page.export_to(out, "in" if ext == ".step" else "mm")  # write
        back = io.import_file(out)  # read
        assert volume(back.shape) == pytest.approx(EXPECT, rel=max(tol, 1e-6))  # same volume
        assert io.exact_bbox(back.shape)[3] == pytest.approx(60.0, abs=1e-4)  # same extent
        if ext != ".iges":  # IGES may lose the solid structure
            assert io.count(back.shape, "face") == base_faces  # same faces
    for ext in (".stl", ".obj", ".3mf"):  # mesh formats
        out = tmp_path / f"out{ext}"  # file
        assert page.export_to(out, "mm")  # write
        assert volume(io.import_file(out).shape) == pytest.approx(EXPECT, rel=0.005)  # facet error only
    assert not page.export_to(tmp_path / "out.xyz")  # unknown suffix reported
    assert any("Cannot export" in m for _l, m in page.reports)  # explained


def test_assembly_export_keeps_names_and_colours(page, step_file, tmp_path):  # STEP assembly out
    page.import_path(step_file)  # body
    assert page.add_component("Part (features)", x=0, y=0, z=0) and page.add_component("Part (features)", x=100, y=0, z=0)  # two components
    page.set_appearance("Part-1", "#00FF00")  # colour one
    out = tmp_path / "asm.step"  # file
    assert page.export_to(out)  # write
    back = io.import_file(out)  # read
    assert len(back.parts) == 2 and {p.name for p in back.parts} == {"Part-1", "Part-2"}  # names
    assert "#00FF00" in [p.colour for p in back.parts]  # colour
    assert volume(back.shape) == pytest.approx(2 * EXPECT, rel=1e-6)  # both bodies


def test_dxf_import_and_export_from_the_workspace(page, tmp_path):  # DXF
    s = Sketch(name="Outline")  # sketch
    s.add("rect", 0, 0, 50, 30)  # rectangle
    s.add("circle", 25, 15, 5)  # hole
    page.sketches.append(s)  # drawn
    out = tmp_path / "o.dxf"  # file
    assert page.export_sketch_dxf("Outline", out)  # write
    new = page.import_dxf(out)  # read back as a sketch
    assert new is not None and new.name == "DXF o" and len(new.entities) == 5  # four sides and a circle
    assert page.add_feature("extrude", {"sketch": new.name, "depth": 5.0, "z0": 0.0})  # the sketch extrudes: the outline closed up
    assert volume(page.part_shape) == pytest.approx((50 * 30 - math.pi * 25) * 5, rel=1e-6)  # the inner circle is a hole: (1500 - 78.54) x 5
    assert not page.export_sketch_dxf("nope", tmp_path / "x.dxf")  # unknown sketch


def test_export_face_dxf_needs_a_picked_flat_face(page, step_file, tmp_path):  # face DXF
    page.import_path(step_file)  # body
    assert not page.export_face_dxf(tmp_path / "f.dxf")  # nothing picked
    from axiom.engines import picking as pk  # picks
    topo = page._topos["part"]  # numbering
    top = next(i for i, (f, info) in enumerate(zip(topo.face_shapes, topo.faces)) if info.type == "plane" and info.centre[2] > 9.9)  # top face
    page.view.selection = [pk.Pick("part", "face", top)]  # picked
    assert page.export_face_dxf(tmp_path / "f.dxf")  # write
    res = io.read_dxf(tmp_path / "f.dxf")  # read
    assert sorted(round(e[3], 6) for e in res.entities if e[0] == "circle") == [2.0, 3.0, 4.0]  # hole circles


def test_check_and_heal_of_an_imported_body(page, tmp_path):  # healing
    from OCP.TopAbs import TopAbs_FACE  # kind
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy  # copier
    box = build(plate(holes=()))  # box
    faces, ex = [], TopExp_Explorer(box, TopAbs_FACE)  # loose faces
    while ex.More():  # collect
        faces.append(BRepBuilderAPI_Copy(ex.Current(), True).Shape())  # copy
        ex.Next()  # next
    loose = io.compound(faces)  # unconnected faces
    brep = tmp_path / "loose.brep"  # file
    io.write_brep(loose, brep)  # write
    page.import_path(brep)  # import: no solid
    assert page.part_shape is not None  # shown anyway
    r = page.check_part()  # check
    assert r.solids == 0 and r.free_edges == 24  # open
    assert any("No solid" in m for _l, m in page.reports)  # explained
    healed = page.heal_imported()  # fix
    assert healed.solids == 1 and healed.free_edges == 0  # solid now
    assert volume(page.part_shape) == pytest.approx(24000, rel=1e-9)  # exact
    assert page.features[0].p["file"].endswith("_healed.brep")  # new file used


def test_design_library_part_features_and_assembly(page, step_file, tmp_path):  # library round trip
    page.import_path(step_file)  # body to save
    e = page.save_part_to_library("Test plate", "60x40 plate", "plate, Test")  # save
    assert e is not None and e.thumbnail.exists() and e.thumbnail.stat().st_size > 200  # thumbnail written
    assert e.tags == ["plate", "test"] and e.size_mm == pytest.approx((60, 40, 10), abs=1e-4)  # metadata
    assert e.volume_mm3 == pytest.approx(EXPECT, rel=1e-6)  # volume
    assert [x.id for x in lib.list_entries(page.library_root, "plate")] == [e.id] and lib.list_entries(page.library_root, "nothing") == []  # search
    assert page.insert_library(e.id) and page.assembly.components[0].source.endswith(".brep")  # drag-in as a component (a part already exists)
    assert volume(page._asm_local[page.assembly.components[0].name]) == pytest.approx(EXPECT, rel=1e-6)  # same geometry
    # a feature set
    s = Sketch(name="F")  # sketch
    s.add("rect", 0, 0, 20, 20)  # square
    page.sketches.append(s)  # drawn
    page2_feats = [Feature("extrude", "Base", {"sketch": s.to_dict(), "sketch_name": "F", "depth": 5.0, "z0": 0.0}), Feature("hole", "Drill", {"x": 10, "y": 10, "d": 4.0})]  # steps
    fe = lib.save_features(page2_feats, "Washer plate", "20 x 20 with hole", ["washer"], page.library_root)  # save
    page.features, page.assembly.components, page.assembly.mates = [], [], []  # empty model
    page._refresh_assembly(quiet=True)  # none
    assert page.insert_library(fe.id)  # insert steps
    assert [f.name for f in page.features] == ["Base", "Drill"]  # names kept
    assert volume(page.part_shape) == pytest.approx(20 * 20 * 5 - math.pi * 4 * 5, rel=1e-6)  # exact
    assert page.insert_library(fe.id)  # again: names made unique
    assert [f.name for f in page.features][2:] == ["Base 2", "Drill 2"]  # unique
    # an assembly
    page.add_fastener("screw", "M3", 10.0)  # library fastener
    page.add_component("Part (features)")  # and the part
    page.add_mate("centre_xy", page.assembly.components[0].name, page.assembly.components[1].name)  # a mate
    ae = page.save_assembly_to_library("Screw on plate", tags="demo")  # save
    assert ae.count == 2 and ae.kind == "assembly"  # saved
    n = len(page.assembly.components)  # before
    assert page.insert_library(ae.id, x=100.0)  # insert shifted
    assert len(page.assembly.components) == n + 2 and len(page.assembly.mates) == 2  # components and the mate copied
    assert any(c.source.startswith("fastener:") for c in page.assembly.components[n:])  # fastener rebuilt from its key
    # edit and delete
    lib.update(e.id, page.library_root, name="Renamed", tags="a, b")  # re-tag
    assert lib.get(e.id, page.library_root).name == "Renamed" and lib.get(e.id, page.library_root).tags == ["a", "b"]  # saved
    dlg = ci.LibraryDialog(page, page)  # panel
    assert dlg.list.count() == 3  # three entries
    lib.delete(e.id, page.library_root)  # remove
    assert len(lib.list_entries(page.library_root)) == 2  # gone


def test_library_damaged_entries_are_skipped(page, step_file):  # safety
    page.import_path(step_file)  # body
    e = page.save_part_to_library("Good")  # a good entry
    bad = lib.library_dir(page.library_root) / "broken"  # damaged entry
    bad.mkdir()  # make it
    (bad / "meta.json").write_text("{not json")  # junk
    assert [x.id for x in lib.list_entries(page.library_root)] == [e.id]  # skipped
    assert page.save_part_to_library("Empty") is not None  # still works
    page.part_shape = None  # nothing to save
    assert page.save_part_to_library("None") is None  # refused


def test_dropping_files_and_library_entries_on_the_view(page, step_file, tmp_path):  # drag-in
    md = QMimeData()  # payload
    md.setUrls([QUrl.fromLocalFile(str(step_file))])  # a file
    assert page.handle_drop(md) == 1 and page.part_shape is not None  # imported
    e = page.save_part_to_library("Dropped")  # entry
    md2 = QMimeData()  # payload
    md2.setData(ci.LIB_MIME, e.id.encode())  # a library entry
    assert page.handle_drop(md2) == 1 and len(page.assembly.components) == 1  # inserted as a component
    md3 = QMimeData()  # payload
    md3.setUrls([QUrl.fromLocalFile(str(tmp_path / "x.txt"))])  # unknown file
    assert page.handle_drop(md3) == 0 and any("Cannot import" in m for _l, m in page.reports)  # reported


def test_recognised_fillet_boss_and_pocket_edit_as_history_steps(page, tmp_path):  # gap: imported solids were not parametric beyond holes
    s, b, pk = Sketch(name="S"), Sketch(name="B"), Sketch(name="P")  # outlines
    s.add("rect", 0, 0, 60, 40)  # plate
    b.add("circle", 30, 20, 5.0)  # boss
    pk.add("rect", 5, 5, 18, 8)  # pocket
    feats = [Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 10.0, "z0": 0.0}), Feature("fillet", "F", {"size": 3.0, "edges": "vertical"}),
             Feature("extrude", "Boss", {"sketch": b.to_dict(), "sketch_name": "B", "depth": 5.0, "z0": 10.0, "mode": "add"}),
             Feature("extrude", "Pocket", {"sketch": pk.to_dict(), "sketch_name": "P", "depth": 4.0, "z0": 6.0, "mode": "cut"})]  # history
    path = tmp_path / "mix.step"  # file
    io.export_shape(build(feats), path)  # write
    page.import_path(path)  # import
    v0 = volume(page.part_shape)  # start
    corner = lambda r: r * r * (1 - math.pi / 4) * 10  # volume of one vertical R fillet
    found = page.recognize_features()  # recognise
    assert page.edit_recognized(next(i for i, f in enumerate(found) if f.kind == "fillet"), "resize", r_new=5.0)  # R3 -> R5
    assert volume(page.part_shape) == pytest.approx(v0 + corner(3.0) - corner(5.0), rel=1e-6)  # hand value
    found = page.recognize_features()  # again
    assert page.edit_recognized(next(i for i, f in enumerate(found) if f.kind == "boss"), "resize", d_new=20.0, h_new=5.0)  # 10 -> 20 mm
    assert volume(page.part_shape) == pytest.approx(v0 + corner(3.0) - corner(5.0) + math.pi * (100 - 25) * 5, rel=1e-6)  # bigger pin
    found = page.recognize_features()  # again
    assert page.edit_recognized(next(i for i, f in enumerate(found) if f.kind == "pocket"), "resize", depth_new=6.0)  # 4 -> 6 deep
    assert volume(page.part_shape) == pytest.approx(v0 + corner(3.0) - corner(5.0) + math.pi * 75 * 5 - 18 * 8 * 2, rel=1e-6)  # deeper pocket
    assert [f.kind for f in page.features] == ["imported", "feature_edit", "feature_edit", "feature_edit"]  # saved as history steps
    assert "fillet resize" in page._feature_label(page.features[1])  # tree label


def test_feature_set_with_an_imported_body_is_saved_by_copy_and_inserted_into_another_project(page, step_file, tmp_path):  # gap: imported bodies could not go into feature sets
    page.import_path(step_file)  # imported plate with three holes
    page.edit_hole(next(i for i, f in enumerate(page.recognize_features()) if f.kind == "hole" and abs(f.params["d"] - 8) < 1e-6), "resize", d_new=12.0)  # plus an edit step
    e = page.save_features_to_library("Plate set", tags="plate")  # saved
    assert e is not None and e.count == 2 and (e.path / "bodies" / "0.brep").exists()  # body copied into the entry
    assert page.features[0].p["file"].startswith("cad/imports/")  # the project's own step still points at its file
    expect = EXPECT + math.pi * 16 * 10 - math.pi * 36 * 10  # 8 -> 12 mm hole, hand value
    assert e.volume_mm3 == pytest.approx(expect, rel=1e-6)  # entry built from its own copy
    # insert into an empty model: the body is copied into the project, the project's file can be deleted
    import shutil
    shutil.rmtree(page.ctx.project.path("cad/imports"))  # original body gone
    page.features = []  # empty history
    page._rebuild_part(quiet=True)  # empty
    assert page.insert_library(e.id)  # insert
    assert [f.kind for f in page.features] == ["imported", "hole_edit"]  # both steps
    assert page.features[0].p["file"].startswith("cad/imports/") and "library_body" not in page.features[0].p  # now a project file
    assert volume(page.part_shape) == pytest.approx(expect, rel=1e-6)  # same part


def test_library_scale_on_insert(page, step_file):  # gap: entries kept their saved size
    page.import_path(step_file)  # 60 x 40 x 10 plate with holes
    e = page.save_part_to_library("Plate")  # part
    page.features, page.assembly.components = [], []  # empty
    page._rebuild_part(quiet=True)  # empty
    assert page.insert_library(e.id, scale=2.0)  # twice the size, as a body
    assert io.exact_bbox(page.part_shape)[3] - io.exact_bbox(page.part_shape)[0] == pytest.approx(120.0, abs=1e-3)  # 60 -> 120
    assert volume(page.part_shape) == pytest.approx(EXPECT * 8, rel=1e-6)  # volume grows with the cube
    assert not page.insert_library(e.id, scale=0.0)  # nonsense refused
    # scale from a wanted size
    from axiom.engines import design_library as lb
    assert lb.scale_for_size(e, 30.0, "x") == pytest.approx(0.5)  # 60 mm -> 30 mm
    # a feature set scales as one body, an assembly scales geometry and positions
    s = Sketch(name="F")  # sketch
    s.add("rect", 0, 0, 20, 20)  # square
    fe = lb.save_features([Feature("extrude", "Base", {"sketch": s.to_dict(), "sketch_name": "F", "depth": 5.0, "z0": 0.0})], "Square", root=page.library_root)  # steps
    page.features = []  # empty
    page._rebuild_part(quiet=True)  # empty
    assert page.insert_library(fe.id, scale=3.0)  # scaled feature set
    assert volume(page.part_shape) == pytest.approx(20 * 20 * 5 * 27, rel=1e-6)  # 3^3
    page.assembly.components = []  # empty
    page._refresh_assembly(quiet=True)  # none
    page.features = []  # empty
    page._rebuild_part(quiet=True)  # a part to save as an assembly component
    assert page.insert_library(e.id, as_="component", scale=0.5)  # half size component
    comp = page.assembly.components[0].name  # its name
    assert volume(page._asm_local[comp]) == pytest.approx(EXPECT / 8, rel=1e-6)  # (1/2)^3


def test_imported_step_groups_show_as_folders_in_the_tree_and_survive_export(page, tmp_path):  # gap: groups were flat
    base = build(plate(holes=()))  # plain plate
    from axiom.engines.features import _translate  # mover
    src = tmp_path / "grp.step"  # file
    io.write_step_assembly([("Frame", base, "#FF0000", ""), ("Cover", _translate(base, 0, 0, 20), "#0000FF", "Lid"), ("Hinge", _translate(base, 0, 0, 40), "", "Lid")], src, top_name="Machine")  # two levels
    back = io.read_step(src)  # the engine reads the tree
    assert sorted(p.path for p in back.parts) == ["Machine/Frame", "Machine/Lid/Cover", "Machine/Lid/Hinge"]  # paths from the file
    page.import_path(src)  # import as components
    assert {c.name for c in page.assembly.components} == {"Frame-1", "Cover-1", "Hinge-1"}  # three components
    page._refresh_tree()  # draw the tree
    top = next(page.tree.topLevelItem(0).child(i) for i in range(page.tree.topLevelItem(0).childCount()) if page.tree.topLevelItem(0).child(i).text(0).startswith("Assembly"))  # assembly row
    def find(item, text):  # a row below an item
        for i in range(item.childCount()):  # children
            c = item.child(i)  # child
            if c.text(0).startswith(text):  # match
                return c  # found
        return None  # none
    lid = None  # the "Lid" group row
    stack = [top]  # walk
    while stack:  # depth first
        it = stack.pop()  # row
        if it.text(0) == "Lid (group)":  # found
            lid = it  # keep
        stack += [it.child(i) for i in range(it.childCount())]  # children
    assert lid is not None  # a folder exists
    assert find(lid, "Cover-1") is not None and find(lid, "Hinge-1") is not None  # components are inside it
    assert lid.parent().text(0) == "Machine (group)"  # nested in the file's root assembly
    assert find(top, "Cover-1") is None  # not flat any more
    # export keeps the hierarchy
    out = tmp_path / "out.step"  # file
    assert page.export_to(out)  # write
    again = io.read_step(out)  # read
    assert sorted(p.path.split("/")[-2:] for p in again.parts if p.name.startswith("Cover")) == [["Lid", "Cover-1"]]  # still under Lid


def test_workspace_exports_and_imports_colours_through_obj_and_3mf(page, tmp_path):  # gap: colours survived STEP only
    page.part_shape = build(plate(holes=()))  # a plain plate
    page.appearance["part"] = "#CC3300"  # the user coloured the part
    for ext in (".obj", ".3mf"):  # both formats
        out = tmp_path / f"coloured{ext}"  # file
        assert page.export_to(out)  # write
        res = io.import_file(out)  # read back
        assert volume(res.shape) == pytest.approx(60 * 40 * 10, rel=1e-6) and res.parts[0].colour == "#CC3300"  # geometry and colour
    # an imported mesh with a colour is drawn in it
    page.import_path(tmp_path / "coloured.obj")  # the body comes back as a solid with its colour
    assert {c for _sig, c in page._imported_colour_map()} == {"#CC3300"}  # the file's colour is kept on the imported faces


def test_picks_on_an_imported_body_feed_fillet_chamfer_and_shell(page, tmp_path):  # gap: only checked on bodies made here
    from tests.test_cad_picking_ui import click  # real mouse clicks on the 3D view
    from axiom.workspaces import cad_features_ui as fui  # dialogs
    path = tmp_path / "plain.step"  # a plate without holes
    io.export_shape(build(plate(holes=())), path)  # write
    page.import_path(path)  # imported body (a STEP file)
    page.view.resize(700, 560)  # room to click
    page.view.set_view("View", -30.0, 30.0)  # faces visible
    v, v0 = page.view, volume(page.part_shape)  # view and start volume: 60 x 40 x 10 = 24000
    assert v0 == pytest.approx(24000.0, rel=1e-9)  # hand value
    click(v, (60, 0, 5))  # vertical edge at the front right corner
    click(v, (0, 0, 5), ctrl=True)  # and at the front left corner
    assert [s.kind for s in v.selection] == ["edge", "edge"] and all(s.key == "part" for s in v.selection)  # picked on the imported body
    dlg = fui.FeatureDialog("fillet", [], [], None, picks=page.pick_counts())  # the fillet dialog
    assert dlg.widgets["edges"].currentText() == "picked"  # offers the picks
    assert page.add_feature("fillet", dlg.values())  # build
    assert v0 - volume(page.part_shape) == pytest.approx(2 * (1 - math.pi / 4) * 2.0 ** 2 * 10.0, rel=1e-6)  # two R2 corners, 10 long
    assert page.features[-1].p["edges"] == "picked" and len(page.features[-1].p["picked"]) == 2  # stored
    v1 = volume(page.part_shape)  # after the fillets
    v.clear_selection()  # fresh
    click(v, (60, 40, 5))  # back right vertical edge
    dlg = fui.FeatureDialog("chamfer", [], [], None, picks=page.pick_counts())  # the chamfer dialog
    assert dlg.widgets["edges"].currentText() == "picked"  # offers it
    assert page.add_feature("chamfer", dict(dlg.values(), size=2.0))  # 2 mm
    assert v1 - volume(page.part_shape) == pytest.approx(0.5 * 2.0 * 2.0 * 10.0, rel=1e-6)  # triangle 2 x 2 / 2 x 10 long = 20
    # shell on a fresh imported plate (a shell must come before other cuts in this kernel)
    page.features, page.part_shape = [], None  # empty history
    page._rebuild_part(quiet=True)  # empty
    page.import_path(path)  # plain plate again
    v.clear_selection()  # fresh
    click(v, (60, 20, 5))  # the +x side
    assert [s.kind for s in v.selection] == ["face"]  # a face of the imported body
    dlg = fui.FeatureDialog("shell", [], [], None, picks=page.pick_counts())  # shell dialog
    assert dlg.widgets["open"].currentText() == "picked"  # offers the face
    assert page.add_feature("shell", dict(dlg.values(), thickness=2.0))  # open towards +x
    assert page.features[-1].p["open"] == "picked"  # stored
    assert volume(page.part_shape) == pytest.approx(60 * 40 * 10 - 58 * 36 * 6, rel=1e-6)  # cavity x 2..60, y 2..38, z 2..8: 24000 - 12528


def test_shell_that_removes_nothing_on_an_imported_body_is_an_error_not_a_silent_no_op(page, tmp_path):  # found while testing picks: filleted import + shell returned the part unchanged
    from axiom.engines import features as ftr  # engine
    s = Sketch(name="S")  # plate
    s.add("rect", 0, 0, 60, 40)  # 60 x 40
    feats = [Feature("extrude", "E", {"sketch": s.to_dict(), "sketch_name": "S", "depth": 10.0, "z0": 0.0}), Feature("fillet", "F", {"size": 2.0, "edges": "top"})]  # rounded top edges
    path = tmp_path / "round.step"  # file
    io.export_shape(build(feats), path)  # write
    page.import_path(path)  # import
    n = len(page.features)  # steps so far
    assert not page.add_feature("shell", {"thickness": 2.0, "open": "top"})  # refused with a message
    assert len(page.features) == n and any("shell" in m.lower() for _l, m in page.reports)  # explained, history unchanged


def test_mesh_to_solid_rebuilds_holes_so_recognition_and_hole_edit_work(page, tmp_path):  # gap: mesh cylinders stayed facets
    from axiom.engines import interop_recognize as rc  # recognition
    path = tmp_path / "plate.stl"  # mesh of the plate with three holes
    io.export_shape(build(plate()), path)  # write facets
    page.import_path(path)  # plain import: facets
    assert not [f for f in page.recognize_features() if f.kind == "hole"]  # no holes seen
    page.features, page.part_shape = [], None  # start again
    page._rebuild_part(quiet=True)  # empty
    res = page.import_path(path, mesh_primitives=True)  # with cylinder detection
    assert res is not None and any("rebuilt as true cylinders" in m for _l, m in page.reports)  # said so
    holes = sorted((f for f in page.recognize_features() if f.kind == "hole"), key=lambda f: f.params["d"])  # recognised now
    assert [round(h.params["d"], 6) for h in holes] == [4.0, 6.0, 8.0]  # as built
    assert volume(page.part_shape) == pytest.approx(EXPECT, rel=1e-6)  # exact cylinders: the hand value
    assert page.edit_hole(page.recognized.index(holes[0]), "resize", d_new=7.0)  # editable like a STEP hole
    assert volume(page.part_shape) == pytest.approx(EXPECT + math.pi * 4 * 10 - math.pi * 12.25 * 10, rel=1e-6)  # 4 -> 7 mm
    # a reference mesh that is closed can be converted later
    assert not page.convert_reference_mesh("nope")  # unknown name explained
    assert any("no reference mesh" in m for _l, m in page.reports)  # said so
