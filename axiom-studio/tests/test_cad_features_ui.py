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
    for name in ("Extrude", "Extruded cut", "Revolve", "Revolved cut", "Hole", "Fillet", "Chamfer", "Linear pattern", "Circular pattern", "Mirror", "Shell"):  # built
        assert page.tool_buttons[name].isEnabled(), name  # works
    for name in ("Sweep", "Loft", "Rib", "Draft", "Reference plane"):  # not built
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


@pytest.mark.parametrize("tool", list(fui.SPECS))  # every tool
def test_dialog_defaults_build_a_valid_feature(page, qtbot, tool):  # defaults in the dialog are sensible, not just present
    plate(page)  # base body
    page.add_feature("hole", {"x": 12, "y": 0, "d": 3, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # something to repeat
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
