"""Mechanical CAD workspace: the feature tools (Extrude, Cut, Revolve, Hole, Fillet, Chamfer, patterns, Mirror, Shell) end to end, headless."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # the feature engine needs the OpenCASCADE wheel

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import features as ftr  # engine
from axiom.engines.sketch import Sketch  # sketches
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # main window
from axiom.workspaces import cad_features_ui as fui  # dialogs


@pytest.fixture  # a CAD page with a centred 40 x 30 rectangle sketch
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # Mechanical CAD
    p = win.pages["cad"]  # its page
    s = Sketch(name="Sketch 1")  # a sketch
    s.add("rect", -20, -15, 40, 30)  # centred plate outline
    p.sketches.append(s)  # drawn
    c = Sketch(name="Sketch 2")  # a second sketch
    c.add("circle", 0, 0, 5)  # a disc
    p.sketches.append(c)  # drawn
    p.reports = []  # what the page reported
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    return p  # the page


def plate(page, depth=10.0):  # base feature through the same entry point the ribbon uses
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": depth, "z0": 0.0})  # builds


def volume(page):  # volume of the current part
    return ftr.volume(page.part_shape)  # mm^3


def test_ribbon_feature_tools_are_enabled_and_the_rest_stay_planned(page):  # no silent gaps
    for name in ("Extrude", "Extruded cut", "Revolve", "Revolved cut", "Hole", "Fillet", "Chamfer", "Linear pattern", "Circular pattern", "Mirror", "Shell", "Sweep", "Loft", "Rib", "Draft", "Reference plane", "Reference axis", "Reference point", "Sketch on plane"):  # built
        assert page.tool_buttons[name].isEnabled(), name  # works
    for name in ("Motion study",):  # not built
        assert not page.tool_buttons[name].isEnabled() and "Planned" in page.tool_buttons[name].text(), name  # tagged


def test_extrude_then_every_tool_changes_the_part_as_calculated(page):  # the whole chain on one part
    plate(page)  # 40 x 30 x 10
    assert volume(page) == pytest.approx(12000, rel=1e-9)  # box
    assert page.add_feature("hole", {"x": 10, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # through hole
    assert volume(page) == pytest.approx(12000 - math.pi * 4 * 10, rel=1e-6)  # drilled
    assert page.add_feature("circular_pattern", {"source": "Hole 1", "count": 4, "angle": 360.0, "cx": 0, "cy": 0})  # four holes round the centre
    assert volume(page) == pytest.approx(12000 - 4 * math.pi * 4 * 10, rel=1e-6)  # four drills
    assert page.add_feature("fillet", {"size": 3, "edges": "vertical"})  # round the corners
    assert volume(page) == pytest.approx(12000 - 4 * math.pi * 4 * 10 - 4 * (1 - math.pi / 4) * 9 * 10, rel=1e-6)  # rounded
    names = [f.name for f in page.features]  # history
    assert names == ["Extrude 1", "Hole 1", "Circular pattern 1", "Fillet 1"]  # in order


def test_cut_revolve_mirror_shell_and_chamfer(page):  # the remaining tools
    plate(page)  # 40 x 30 x 10
    assert page.add_feature("cut", {"sketch": "Sketch 2", "depth": 6.0, "z0": 4.0})  # disc pocket from the top (bottom of the cut at z=4)
    assert volume(page) == pytest.approx(12000 - math.pi * 25 * 6, rel=1e-6)  # pocket
    assert page.add_feature("chamfer", {"size": 2, "edges": "vertical"})  # cut the corners
    assert volume(page) == pytest.approx(12000 - math.pi * 25 * 6 - 4 * 2 * 10, rel=1e-6)  # chamfered


def test_shell_hollows_the_part_and_explains_its_limit(page):  # shell before pockets works; after a pocket the kernel cannot, and the message says what to do
    plate(page)  # 40 x 30 x 10
    assert page.add_feature("chamfer", {"size": 2, "edges": "vertical"})  # cut the corners
    assert page.add_feature("shell", {"thickness": 1.0, "open": "top"})  # hollow, open at the top
    assert 0 < volume(page) < 0.25 * 12000  # a thin-walled tray
    assert page.add_feature("cut", {"sketch": "Sketch 2", "depth": 3.0, "z0": 0.0})  # a pocket after the shell is fine
    other = page.features[:]  # history so far
    page.features.clear()  # start again on the same page
    page.part_shape = None  # empty
    plate(page)  # base
    assert page.add_feature("cut", {"sketch": "Sketch 2", "depth": 6.0, "z0": 4.0})  # pocket first
    assert not page.add_feature("shell", {"thickness": 1.0, "open": "top"})  # kernel limit
    assert any("put the Shell before" in m for _l, m in page.reports)  # actionable message
    assert len(other) == 4  # earlier history was recorded


def test_revolve_and_mirror(page):  # revolve a profile, mirror a hole
    washer = Sketch(name="Sketch 3")  # profile
    washer.add("rect", 5, 0, 5, 20)  # inner 5, outer 10, 20 high
    page.sketches.append(washer)  # drawn
    assert page.add_feature("revolve", {"sketch": "Sketch 3", "axis": "y", "angle": 360.0})  # washer
    assert volume(page) == pytest.approx(math.pi * 75 * 20, rel=1e-6)  # tube
    assert page.add_feature("hole", {"x": 7.5, "y": 0, "d": 2, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # hole in the wall? it drills along z through the tube wall
    assert page.add_feature("mirror", {"source": "Hole 1", "plane": "x", "at": 0.0})  # to the other side
    assert page.features[-1].kind == "mirror"  # recorded


def test_bad_feature_is_refused_and_history_is_unchanged(page):  # a fillet that cannot fit
    plate(page)  # 40 x 30 x 10
    before = [f.name for f in page.features]  # history
    assert not page.add_feature("fillet", {"size": 40, "edges": "vertical"})  # too big
    assert [f.name for f in page.features] == before  # unchanged
    assert any("Fillet" in msg for _lvl, msg in page.reports)  # reported in Problems, naming the feature
    assert not page.add_feature("linear_pattern", {"source": "Nothing", "count": 3, "dx": 5, "dy": 0, "dz": 0})  # unknown source
    assert volume(page) == pytest.approx(12000, rel=1e-9)  # part untouched


def test_suppress_and_delete_from_the_tree(page):  # right-click actions
    plate(page)  # base
    page.add_feature("hole", {"x": 0, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # drilled
    assert page.set_suppressed(1, True)  # hole off
    assert volume(page) == pytest.approx(12000, rel=1e-9)  # as if never drilled
    rows = [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # tree rows
    assert any(r.startswith("Hole 1") and "[suppressed]" in r for r in rows)  # marked
    assert page.set_suppressed(1, False)  # back on
    assert volume(page) == pytest.approx(12000 - math.pi * 4 * 10, rel=1e-6)  # drilled again
    page.add_feature("fillet", {"size": 2, "edges": "vertical"})  # later feature
    assert page.delete_feature(2)  # delete the fillet
    assert [f.name for f in page.features] == ["Extrude 1", "Hole 1"]  # gone
    assert not page.delete_feature(0)  # the hole needs the base body: refused
    assert [f.name for f in page.features] == ["Extrude 1", "Hole 1"]  # history restored
    assert volume(page) == pytest.approx(12000 - math.pi * 4 * 10, rel=1e-6)  # shape restored


def test_part_is_saved_and_exported(page):  # files for reload, STEP and the viewport
    plate(page)  # base
    assert page._part_file().exists()  # history saved
    assert [f.name for f in ftr.load_features(page._part_file())] == ["Extrude 1"]  # readable
    assert page.ctx.project.path("cad/part.step").read_text(encoding="latin-1").startswith("ISO-10303-21")  # STEP written
    assert page.ctx.project.model.files["part_step"] == "cad/part.step"  # remembered for other workspaces
    assert "mass" in page.part_label.text() and "Exact OpenCASCADE" in page.part_label.text()  # numbers with limits


def test_ribbon_button_asks_then_adds(page, monkeypatch):  # the real click path, with the dialog replaced
    monkeypatch.setattr(page, "_ask_params", lambda tool: {"sketch": "Sketch 1", "depth": 7.0, "z0": 0.0})  # user fills the form
    page.tool_buttons["Extrude"].click()  # ribbon Extrude (sketch-page button uses the same engine)
    assert page.part_shape is not None  # extruded
    monkeypatch.setattr(page, "_ask_params", lambda tool: None)  # user cancels
    n = len(page.features)  # history length
    page.tool_buttons["Fillet"].click()  # ribbon Fillet
    assert len(page.features) == n  # nothing added


def test_tools_that_need_a_body_or_sketch_say_so(page):  # friendly warnings, no dialog
    page.sketches.clear()  # nothing drawn
    assert not page.feat_extrude()  # needs a sketch
    assert not page.feat_fillet()  # needs a body
    assert any("sketch" in m.lower() for _l, m in page.reports) and any("body" in m.lower() for _l, m in page.reports)  # both explained


NEEDS_SETUP = ("thread", "fillet_face", "fillet_full", "dome", "wrap")  # tools that need a shaft, a round face, a rib or picked faces: their defaults are checked in test_cad_features_more_ui


@pytest.mark.parametrize("tool", [t for t in fui.SPECS if t not in NEEDS_SETUP])  # every other tool
def test_dialog_defaults_build_a_valid_feature(page, qtbot, tool):  # defaults in the dialog are sensible, not just present
    plate(page)  # base body
    page.add_feature("hole", {"x": 12, "y": 0, "d": 3, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # something to repeat
    path = Sketch(name="Sketch 4")  # a path (for sweep) and rib line
    path.add("line", -10, 0, 10, 0)  # 20 mm line
    page.sketches.append(path)  # drawn
    off_axis = Sketch(name="Sketch 3")  # a profile beside the axis
    off_axis.add("rect", 5, 0, 5, 20)  # x from 5 to 10
    page.sketches.append(off_axis)  # drawn
    sources = [f.name for f in page.features if f.kind in ("extrude", "revolve", "hole")]  # choices
    dlg = fui.FeatureDialog(tool, [s.name for s in page.sketches], sources, page)  # form
    qtbot.addWidget(dlg)  # cleanup
    values = dlg.values()  # defaults as shown
    assert set(values) == {f.key for f in fui.SPECS[tool][2]}  # every field present
    if "sketch" in values:  # use the disc sketch for cuts so it fits inside the plate
        values["sketch"] = "Sketch 2"  # disc
    if tool == "cut":  # sit the pocket inside the plate
        values["z0"] = 5.0  # from the middle up
    if tool in ("revolve", "revolved_cut"):  # the profile must not cross the axis
        values["sketch"] = "Sketch 3"  # off-axis rectangle
    if tool == "sweep":  # profile = disc, path = the line
        values["sketch"], values["sketch_b"] = "Sketch 2", "Sketch 4"  # sketches
    if tool == "rib":  # rib on the line, standing on the plate
        values["sketch"], values["z0"] = "Sketch 4", 10.0  # sketch and start height
    if tool == "loft":  # blend the rectangle into the disc
        values["sketch"], values["sketch_b"], values["z0"] = "Sketch 1", "Sketch 2", 10.0  # on top of the plate
    if tool == "hole":  # inside the plate and away from the existing hole
        values["x"], values["y"] = -12.0, 0.0  # position
    before = len(page.features)  # history
    ok = page.add_feature(tool, values)  # build
    assert ok, [m for _l, m in page.reports]  # defaults must build on a plate with a hole
    assert len(page.features) == before + 1  # added


def test_edit_feature_changes_the_part_and_a_bad_edit_is_undone(page):  # double-click edit
    plate(page)  # 40 x 30 x 10
    page.add_feature("hole", {"x": 0, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # drilled
    assert page.update_feature(0, {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})  # twice as thick
    assert volume(page) == pytest.approx(40 * 30 * 20 - math.pi * 4 * 20, rel=1e-6)  # the hole still goes through
    assert page.update_feature(1, {"x": 0, "y": 0, "d": 6, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # wider hole
    assert volume(page) == pytest.approx(40 * 30 * 20 - math.pi * 9 * 20, rel=1e-6)  # new diameter
    assert not page.update_feature(1, {"x": 0, "y": 0, "d": 0.0, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # nonsense
    assert page.features[1].p["d"] == 6 and volume(page) == pytest.approx(40 * 30 * 20 - math.pi * 9 * 20, rel=1e-6)  # old value kept


def test_dialog_starts_from_the_stored_values(page, qtbot):  # editing shows what is there
    plate(page, depth=12.0)  # base
    f = page.features[0]  # extrude
    tool = fui.tool_of(f.kind, f.p)  # tool
    assert tool == "extrude"  # add mode
    dlg = fui.FeatureDialog(tool, [s.name for s in page.sketches], [], page, fui.initial_values(tool, f.p))  # editing form
    qtbot.addWidget(dlg)  # cleanup
    assert dlg.values() == {"sketch": "Sketch 1", "depth": 12.0, "z0": 0.0}  # stored values
    assert fui.tool_of("extrude", {"mode": "cut"}) == "cut" and fui.tool_of("revolve", {"mode": "cut"}) == "revolved_cut"  # cut modes map to their tools


def test_part_follows_its_sketch(page):  # change a sketch dimension, the part changes
    plate(page)  # 40 x 30 x 10
    sketch = page.sketches[0]  # the plate outline
    page.sketch_view.sketch = sketch  # being edited
    sketch.set_size(sketch.entities[0], 50.0, "width")  # drive the width
    page._sketch_changed()  # as the sketch tool does after a dimension
    assert volume(page) == pytest.approx(50 * 30 * 10, rel=1e-6)  # part followed
    assert page.sketch_users("Sketch 1") == ["Extrude 1"]  # tracked
    sketch.remove(sketch.entities[0])  # break it: no outline left
    page._sketch_changed()  # sketch tool reports the change
    assert volume(page) == pytest.approx(50 * 30 * 10, rel=1e-6)  # last good shape kept
    assert any("no longer builds" in m for _l, m in page.reports)  # explained


def test_rollback_bar(page):  # build only up to a feature
    plate(page)  # 40 x 30 x 10
    page.add_feature("hole", {"x": 0, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # hole
    page.add_feature("fillet", {"size": 3, "edges": "vertical"})  # fillet
    full = volume(page)  # everything
    page.set_rollback(1)  # after the hole
    assert volume(page) == pytest.approx(12000 - math.pi * 4 * 10, rel=1e-6)  # no fillet yet
    rows = [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # tree rows
    assert any(r.startswith("Fillet 1") and "[rolled back]" in r for r in rows)  # marked
    assert not page.add_feature("shell", {"thickness": 1.0, "open": "top"})  # new features go at the end
    assert any("Roll forward" in m for _l, m in page.reports)  # explained
    page.set_rollback(None)  # roll forward
    assert volume(page) == pytest.approx(full, rel=1e-9)  # everything again


def test_section_view_is_display_only(page):  # cut view, whole part
    plate(page)  # 40 x 30 x 10
    assert page.tool_buttons["Section view"].isEnabled()  # ribbon tool works
    n = len(page.view.bodies)  # bodies drawn
    assert page.set_section("y", 0.0, "below")  # cut through the middle
    assert len(page.view.bodies) == n  # one body replaced by the cut one
    assert page.ctx.project.path("cad/part_section.stl").exists()  # cut mesh written
    assert volume(page) == pytest.approx(12000, rel=1e-9)  # part is still whole
    assert not page.set_section("z", 99.0, "below")  # plane misses the part
    assert page.section == ("y", 0.0, "below")  # previous section kept
    assert any("outside the part" in m for _l, m in page.reports)  # explained
    page.clear_section()  # back to whole
    assert page.section is None  # off


def test_section_dialog_starts_in_the_middle(page, qtbot):  # sensible defaults
    dlg = fui.SectionDialog({"x": (-20, 20), "y": (-15, 15), "z": (0, 10)}, page)  # form
    qtbot.addWidget(dlg)  # cleanup
    assert dlg.values() == ("y", 0.0, "below")  # centre of the y range
    dlg.axis.setCurrentText("z")  # change plane
    assert dlg.values()[1] == 5.0  # centre of the z range


# ---- assembly -------------------------------------------------------------------------
def two_plates(page, mate_gap=0.0):  # a plate part inserted twice, the second mated on top of the first
    plate(page)  # 40 x 30 x 10
    assert page.add_component("Part (features)")  # Part-1
    assert page.add_component("Part (features)", x=0, y=0, z=0)  # Part-2, at first on top of Part-1
    assert page.add_mate("rest_on", "Part-1", "Part-2", mate_gap)  # on top of it


def test_assembly_ribbon_tools_work_and_the_rest_stay_planned(page):  # honest ribbon
    for name in ("Insert component", "Mate", "Interference", "Measure", "Fasteners"):  # built
        assert page.tool_buttons[name].isEnabled(), name  # works
    for name in ("Explode editor", "Motion study"):  # not built
        assert not page.tool_buttons[name].isEnabled() and "Planned" in page.tool_buttons[name].text(), name  # tagged


def test_insert_mate_interference_and_clearance(page):  # the whole assembly flow with hand-calculated numbers
    plate(page)  # 40 x 30 x 10
    assert page.add_component("Part (features)")  # Part-1
    assert page.add_component("Part (features)")  # Part-2 in the same place
    hits = page.interference_tool()  # identical plates overlap completely
    assert len(hits) == 1 and hits[0].volume_mm3 == pytest.approx(12000, rel=1e-6)  # whole plate
    assert page.add_mate("rest_on", "Part-1", "Part-2", 0.0)  # Part-2 onto Part-1
    assert page.assembly.find("Part-2").z == pytest.approx(10.0, abs=1e-5)  # one plate thickness up
    assert page.interference_tool() == []  # touching only
    assert page.measure_clearance("Part-1", "Part-2").distance_mm == pytest.approx(0.0, abs=1e-6)  # no gap
    assert page.add_mate("rest_on", "Part-1", "Part-2", 2.0)  # second mate: 2 mm gap (solved after the first)
    assert page.measure_clearance("Part-1", "Part-2").distance_mm == pytest.approx(2.0, abs=1e-6)  # gap
    assert page.add_mate("rest_on", "Part-1", "Part-2", -3.0)  # sink it 3 mm
    hits = page.interference_tool()  # check again
    assert len(hits) == 1 and hits[0].volume_mm3 == pytest.approx(40 * 30 * 3, rel=1e-6)  # overlap volume
    assert any("overlap" in m and "3600" in m for _l, m in page.reports)  # reported in Problems
    assert len(page.view.bodies) == 2  # both components drawn


def test_assembly_is_saved_listed_and_editable(page):  # files, tree and right-click actions
    two_plates(page)  # two plates
    from axiom.engines import assembly as asm  # engine
    saved = asm.load_assembly(page.ctx.project.path("cad/assembly.json"))  # file
    assert [c.name for c in saved.components] == ["Part-1", "Part-2"] and len(saved.mates) == 1  # saved
    rows = [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # tree rows
    assert any(r.startswith("Assembly (2 components, 1 mates)") for r in rows)  # listed
    assert page.move_component("Part-2", x=100.0)  # slide it sideways (the mate only controls z)
    assert page.assembly.find("Part-2").x == pytest.approx(100.0)  # moved
    assert page.interference_tool() == []  # still clear
    assert page.remove_component("Part-1")  # take the first away
    assert [c.name for c in page.assembly.components] == ["Part-2"] and page.assembly.mates == []  # its mate went too


def test_assembly_follows_the_part(page):  # edit the part, the mated component moves with it
    two_plates(page)  # Part-2 on top of Part-1
    assert page.update_feature(0, {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})  # twice as thick
    assert page.assembly.find("Part-2").z == pytest.approx(20.0, abs=1e-5)  # still on top
    assert page.interference_tool() == []  # still touching only


def test_assembly_tools_explain_what_is_missing(page):  # friendly warnings, no dialog
    drawn = page.sketches[:]  # keep the sketches for later
    page.sketches.clear()  # nothing drawn
    assert not page.insert_component()  # nothing to insert
    assert not page.mate_tool()  # fewer than two
    assert page.interference_tool() == [] and page.clearance_tool() is None  # fewer than two
    assert not page.add_component("STEP file: nothing.step")  # unknown source
    page.sketches.extend(drawn)  # draw them again
    plate(page)  # a part now exists
    assert not page.add_mate("rest_on", "Nope", "Nada", 0.0)  # unknown components
    assert page.assembly.mates == []  # nothing kept
    texts = " ".join(m for _l, m in page.reports)  # everything reported
    assert "nothing to insert" in texts and "at least two" in texts and "not found" in texts  # explained


def test_assembly_dialogs_have_sensible_defaults(page, qtbot):  # forms for insert, mate, measure
    sources = ["Part (features)", "Chassis (RB-1)"]  # example choices
    d = fui.FeatureDialog("component", [], [], page, None, {"@source": sources})  # insert
    qtbot.addWidget(d)  # cleanup
    assert d.values()["source"] == "Part (features)" and d.values()["z"] == 0.0 and set(d.values()) == {"source", "x", "y", "z", "rx", "ry", "rz"}  # fields
    d = fui.FeatureDialog("mate", [], [], page, None, {"@component": ["A", "B"]})  # mate
    qtbot.addWidget(d)  # cleanup
    assert d.values() == {"kind": "rest_on", "a": "A", "b": "A", "gap": 0.0}  # defaults
    d = fui.FeatureDialog("clearance", [], [], page, None, {"@component": ["A", "B"]})  # measure
    qtbot.addWidget(d)  # cleanup
    assert set(d.values()) == {"a", "b"}  # fields


def test_ribbon_insert_asks_then_adds(page, monkeypatch):  # the real click path with the dialog replaced
    plate(page)  # a part to insert
    monkeypatch.setattr(page, "_ask_assembly", lambda tool, extra: {"source": "Part (features)", "x": 50.0, "y": 0.0, "z": 0.0, "rx": 0.0, "ry": 0.0, "rz": 90.0})  # user fills the form
    page.tool_buttons["Insert component"].click()  # ribbon
    c = page.assembly.find("Part-1")  # inserted
    assert (c.x, c.rz) == (50.0, 90.0)  # as asked
    monkeypatch.setattr(page, "_ask_assembly", lambda tool, extra: None)  # user cancels
    page.tool_buttons["Insert component"].click()  # ribbon again
    assert len(page.assembly.components) == 1  # nothing added


def test_documents_draws_the_real_cad_part(page):  # hidden-line drawing of the feature part appears in Documents
    plate(page)  # 40 x 30 x 10
    page.add_feature("hole", {"x": 10, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # drilled
    win = page.window()  # main window
    win.open_workspace("docs")  # Documents and manufacturing
    docs = win.pages["docs"]  # its page
    docs.refresh()  # pick up the new part
    names = [docs.sheet_pick.itemText(i) for i in range(docs.sheet_pick.count())]  # sheet list
    assert names[-1] == "CAD part (exact geometry)"  # offered last
    docs.sheet_pick.setCurrentIndex(len(names) - 1)  # choose it
    texts = [e[3] for e in docs.current_sheet.entities if e[0] == "text"]  # drawing text
    assert "\u00d84" in texts and {"Front", "Top", "Left side"} <= set(texts)  # real geometry: the hole is annotated
    assert any("exact solid" in t for t in texts)  # honest limits for this kind of sheet
    assert docs.sheets()[-1].title == "CAD part"  # also in the PDF/SVG/DXF set


# ---- loft, sweep, rib, draft ----------------------------------------------------------
def extra_sketches(page):  # sketches for the new tools
    for name, kind, args in (("Sq10", "rect", (-5, -5, 10, 10)), ("Sq4", "rect", (-2, -2, 4, 4)), ("Prof", "rect", (-2, 0, 4, 3))):  # profiles
        sk = Sketch(name=name)  # sketch
        sk.add(kind, *args)  # outline
        page.sketches.append(sk)  # drawn
    path = Sketch(name="Path")  # path
    path.add("line", 0, 0, 30, 0)  # 30 mm
    page.sketches.append(path)  # drawn


def test_loft_sweep_rib_draft_through_the_workspace(page):  # each tool end to end with hand-calculated volumes
    extra_sketches(page)  # drawn
    assert page.add_feature("loft", {"sketch": "Sq10", "sketch_b": "Sq4", "height": 20.0, "z0": 0.0, "style": "straight"})  # frustum
    assert volume(page) == pytest.approx(20 / 3 * (100 + 40 + 16), rel=1e-6)  # frustum formula
    page.features.clear()  # start again
    page.part_shape = None  # empty
    assert page.add_feature("sweep", {"sketch": "Prof", "sketch_b": "Path", "z0": 0.0})  # rail
    assert volume(page) == pytest.approx(12 * 30, rel=1e-6)  # area times length
    page.features.clear()  # start again
    page.part_shape = None  # empty
    plate(page)  # 40 x 30 x 10
    page.sketches.append(Sketch(name="RibLine"))  # rib sketch
    page.sketches[-1].add("line", -15, 0, 15, 0)  # 30 mm
    assert page.add_feature("rib", {"sketch": "RibLine", "thickness": 2.0, "depth": 5.0, "z0": 10.0})  # on top
    assert volume(page) == pytest.approx(12000 + 30 * 2 * 5, rel=1e-6)  # plate plus wall
    page.features.clear()  # start again
    page.part_shape = None  # empty
    plate(page)  # 40 x 30 x 10
    assert page.add_feature("draft", {"angle": 2.0})  # tilt the walls
    t, h = math.tan(math.radians(2)), 10.0  # slope and height
    assert volume(page) == pytest.approx(1200 * h - 70 * t * h ** 2 + 4 / 3 * t ** 2 * h ** 3, rel=1e-6)  # integral of (40 - 2tz)(30 - 2tz)


def test_sweep_follows_both_of_its_sketches(page):  # change the path sketch, the rail changes
    extra_sketches(page)  # drawn
    assert page.add_feature("sweep", {"sketch": "Prof", "sketch_b": "Path", "z0": 0.0})  # rail
    assert page.sketch_users("Path") == ["Sweep 1"] and page.sketch_users("Prof") == ["Sweep 1"]  # both tracked
    path = next(s for s in page.sketches if s.name == "Path")  # the path sketch
    page.sketch_view.sketch = path  # being edited
    path.set_size(path.entities[0], 45.0)  # longer path
    page._sketch_changed()  # as the sketch tool does
    assert volume(page) == pytest.approx(12 * 45, rel=1e-6)  # rail follows
    rows = [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # tree
    assert any(r.startswith("Sweep 1") for r in rows)  # listed


def test_loft_and_sweep_ask_for_two_sketches(page):  # friendly warning
    page.sketches[:] = page.sketches[:1]  # only one sketch
    assert not page.feat_loft() and not page.feat_sweep()  # need two
    assert sum("two sketches" in m for _l, m in page.reports) == 2  # explained twice


# ---- fasteners -------------------------------------------------------------------------
def test_screw_in_a_plate_clashes_without_a_hole_and_clears_with_one(page):  # M3 x 10 through a 10 mm plate
    plate(page)  # 40 x 30 x 10
    assert page.add_component("Part (features)")  # Part-1
    assert page.add_fastener("screw", "M3", 10.0, x=10.0, y=0.0, z=10.0)  # head underside on the plate top, shank pointing down into it
    assert page.assembly.find("Screw-M3-1").source == "fastener:screw:M3:10"  # remembered by key
    hits = page.interference_tool()  # solid plate, so the shank is inside the material
    assert len(hits) == 1 and hits[0].volume_mm3 == pytest.approx(math.pi * 1.5 ** 2 * 10, rel=1e-6)  # the whole shank
    page.add_feature("hole", {"x": 10, "y": 0, "d": 3.4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # M3 clearance hole
    assert page.interference_tool() == []  # the screw now passes through
    assert page.measure_clearance("Part-1", "Screw-M3-1").distance_mm == pytest.approx(0.0, abs=1e-6)  # the head sits on the plate


def test_all_four_fastener_kinds_can_be_inserted(page):  # screw, nut, washer, standoff
    plate(page)  # a part first so the assembly has a context
    for kind in ("screw", "nut", "washer", "standoff"):  # each kind
        assert page.add_fastener(kind, "M4", 12.0)  # insert
    assert [c.name for c in page.assembly.components] == ["Screw-M4-1", "Nut-M4-1", "Washer-M4-1", "Standoff-M4-1"]  # named by kind and size
    assert len(page.view.bodies) == 4  # all drawn


def test_fasteners_survive_a_reload(page):  # saved by key, rebuilt from the library
    plate(page)  # base
    assert page.add_fastener("nut", "M5", 0.0, z=3.0)  # a nut
    page._init_assembly()  # as when the project is opened again
    assert page._refresh_assembly()  # shapes rebuilt from their keys
    assert page.assembly.find("Nut-M5-1").z == 3.0 and "Nut-M5-1" in page._asm_placed  # back in place


def test_bad_fasteners_are_refused(page):  # clear messages
    assert not page.add_fastener("screw", "M7", 10.0) and not page.add_fastener("rivet", "M3", 10.0) and not page.add_fastener("screw", "M3", 0.0)  # all refused
    assert page.assembly.components == []  # nothing kept
    assert sum("Fastener" in m for _l, m in page.reports) == 3  # each one explained


def test_fastener_dialog_and_ribbon(page, qtbot, monkeypatch):  # form defaults and the real click path
    d = fui.FeatureDialog("fastener", [], [], page, None, {})  # form
    qtbot.addWidget(d)  # cleanup
    assert d.values()["kind"] == "screw" and d.values()["size"] == "M3" and d.values()["length"] == 10.0 and set(d.values()) >= {"x", "y", "z", "rz"}  # defaults
    monkeypatch.setattr(page, "_ask_assembly", lambda tool, extra: {"kind": "washer", "size": "M6", "length": 10.0, "x": 5.0, "y": 0.0, "z": 0.0, "rx": 0.0, "ry": 0.0, "rz": 0.0})  # user fills the form
    page.tool_buttons["Fasteners"].click()  # ribbon
    assert page.assembly.find("Washer-M6-1").x == 5.0  # inserted as asked
