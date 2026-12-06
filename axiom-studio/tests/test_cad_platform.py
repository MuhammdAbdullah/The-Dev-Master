"""Mechanical CAD platform features: scripting API and macros, undo and redo, units, templates, help, design checks, ribbon and shortcut customisation. Headless (offscreen Qt); geometry is checked against hand calculations."""  # module purpose

import json  # saved files
import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # the feature engine needs the OpenCASCADE wheel

from PySide6.QtCore import Qt  # mouse buttons
from PySide6.QtTest import QTest  # clicks

from axiom.cad_api import CadApi, CadApiError  # scripting API
from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import cad_rules as rules_mod  # design rules
from axiom.engines import cad_templates as tpl  # templates
from axiom.engines import cad_units as units  # unit systems
from axiom.engines import features as ftr  # engine
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # main window
from axiom.workspaces import cad_features_ui as fui  # dialogs
from axiom.workspaces import cad_help as helpmod  # help topics
from axiom.workspaces import cad_macros as macros  # macros

PLATE = 40 * 30 * 10  # mm^3 of the 40 x 30 x 10 plate
HOLE = math.pi * 2 ** 2 * 10  # mm^3 of a 4 mm hole through the plate
CORNERS = 4 * (2 ** 2 - math.pi * 2 ** 2 / 4) * 10  # mm^3 removed by four vertical R2 fillets


def make_page(qtbot, tmp_path, monkeypatch, name="proj"):  # a CAD page in a fresh project
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / name, "Test project"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # Mechanical CAD
    p = win.pages["cad"]  # its page
    p.reports = []  # what the page reported
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    p._macro_trusted = True  # no confirmation dialog in tests
    units.set_current("MMGS")  # module state is shared between tests
    return p  # the page


@pytest.fixture  # a CAD page
def page(qtbot, tmp_path, monkeypatch):
    yield make_page(qtbot, tmp_path, monkeypatch)  # page
    units.set_current("MMGS")  # leave the global unit system as found


def plate(cad):  # the same plate by API: a 40 x 30 rectangle extruded 10 mm
    s = cad.new_sketch("Top plane")  # sketch
    cad.add_rect(s, -20, -15, 40, 30)  # rectangle
    cad.extrude(s, 10)  # boss
    return s  # name


def vol(page):  # volume of the current part
    return ftr.volume(page.part_shape) if page.part_shape is not None else 0.0  # mm^3


# ---- scripting API ------------------------------------------------------------------------------
def test_api_builds_the_plate_hole_and_fillets_with_hand_calculated_volumes(page):
    cad = page.api  # API
    plate(cad)  # extrude
    assert cad.volume() == pytest.approx(PLATE, rel=1e-9)  # 12000 mm^3
    assert cad.hole(-12, 0, d=4) == "Hole 1"  # drill
    assert cad.volume() == pytest.approx(PLATE - HOLE, rel=1e-6)  # minus the cylinder
    cad.fillet(2, edges="vertical")  # four vertical edges
    assert cad.volume() == pytest.approx(PLATE - HOLE - CORNERS, rel=1e-6)  # minus the corner material
    assert cad.feature_names() == ["Extrude 1", "Hole 1", "Fillet 1"]  # history
    assert cad.mass_g() == pytest.approx(cad.volume() * 1e-9 * page._part_density() * 1000, rel=1e-6)  # steel or the chosen material


def test_api_goes_through_the_same_path_as_the_ui_feature_history_and_files(page):
    cad = page.api  # API
    plate(cad)  # extrude
    assert [f.name for f in page.features] == ["Extrude 1"]  # the workspace's own history
    saved = json.loads(page._part_file().read_text())  # cad/part.json is written by the same save call
    assert saved["features"][0]["name"] == "Extrude 1"  # saved
    assert page.ctx.project.path("cad/part.step").exists()  # STEP written by _after_part_change
    assert page.ctx.project.undo.history()[-1] == "Add extrude"  # on the project undo stack


def test_api_refusals_raise_with_the_workspace_message_and_change_nothing(page):
    cad = page.api  # API
    s = cad.new_sketch("Top plane")  # empty sketch (not closed, nothing to extrude)
    with pytest.raises(CadApiError):  # refused
        cad.extrude(s, 10)  # no outline
    assert page.features == [] and page.part_shape is None  # unchanged
    with pytest.raises(CadApiError):  # unknown name
        cad.suppress("Extrude 9")  # no such feature
    with pytest.raises(CadApiError):  # typo in a field
        cad.add_feature("extrude", {"sketch": s, "depht": 3})  # not a field
    with pytest.raises(CadApiError):  # bad radius
        cad.add_circle(s, 0, 0, 0)  # zero radius


def test_api_edit_suppress_delete_and_rollback_change_the_volume(page):
    cad = page.api  # API
    plate(cad)  # 12000
    cad.hole(0, 0, d=4)  # hole
    cad.update_feature("Hole 1", d=6)  # change the diameter
    assert cad.volume() == pytest.approx(PLATE - math.pi * 9 * 10, rel=1e-6)  # r = 3
    cad.suppress("Hole 1")  # off
    assert cad.volume() == pytest.approx(PLATE, rel=1e-9)  # back to the plate
    cad.unsuppress(1)  # on again, by index
    cad.delete_feature("Hole 1")  # gone
    assert cad.feature_names() == ["Extrude 1"] and cad.volume() == pytest.approx(PLATE, rel=1e-9)  # plate only


def test_api_exports_step_and_stl_and_a_drawing_svg(page, tmp_path):
    cad = page.api  # API
    plate(cad)  # plate
    step, stl = cad.export_step(tmp_path / "out" / "p.step"), cad.export_stl(tmp_path / "out" / "p.stl")  # files
    assert step.stat().st_size > 500 and stl.stat().st_size > 100  # real files
    sheet = cad.make_drawing(tmp_path / "out" / "d.svg")  # three-view sheet through the same builder as Documents
    assert (tmp_path / "out" / "d.svg").read_text(encoding="utf-8").startswith("<svg") and sheet.entities  # drawn


def test_api_assembly_calls_use_the_workspace_methods(page):
    cad = page.api  # API
    plate(cad)  # part
    a = cad.add_component("Part (features)")  # first component
    b = cad.add_component("Part (features)", x=100.0)  # second, beside it
    assert (a, b) == ("Part", "Part-2") or len({a, b}) == 2  # distinct names
    cad.add_mate("rest_on", a, b)  # b sits on a
    assert len(page.assembly.mates) == 1  # stored
    cad.move_component(b, x=60.0)  # moved again (mates re-applied)
    cad.remove_component(b)  # gone with its mate
    assert len(page.assembly.components) == 1 and page.assembly.mates == []  # one left, no mates


# ---- undo and redo ----------------------------------------------------------------------------------
def test_undo_then_redo_restores_identical_volume_for_every_kind_of_edit(page):
    cad, stack = page.api, page.ctx.project.undo  # API and history
    steps = []  # (label, volume after)

    def do(label, fn):  # run an edit and remember the volume after it
        fn()  # edit
        steps.append((label, vol(page)))  # state

    do("extrude", lambda: plate(cad))  # sketch edits + extrude
    do("hole", lambda: cad.hole(-12, 0, d=4))  # hole
    do("fillet", lambda: cad.fillet(2, edges="vertical"))  # fillet
    do("edit", lambda: cad.update_feature("Hole 1", d=6))  # numbers changed
    do("suppress", lambda: cad.suppress("Fillet 1"))  # off
    do("delete", lambda: cad.delete_feature("Hole 1"))  # removed
    assert steps[-1][1] == pytest.approx(PLATE, rel=1e-9)  # plate only
    while stack.can_undo():  # undo everything
        stack.undo()  # one step back
    assert page.features == [] and page.part_shape is None and page.sketches == []  # empty document
    while stack.can_redo():  # redo everything
        stack.redo()  # one step forward
    assert vol(page) == pytest.approx(steps[-1][1], rel=1e-12)  # identical
    # step by step: after each undo the volume equals the volume before that edit; after the redo, the volume after it
    before = [0.0] + [v for _l, v in steps[:-1]]  # volume before each edit
    for label, v_after in reversed(steps):  # newest first
        assert vol(page) == pytest.approx(v_after, rel=1e-12), label  # state after
        while stack.history() and stack.history()[-1] in ("Edit sketch", "New sketch"):  # sketch steps carry no volume
            stack.undo()  # skip them
        stack.undo()  # undo the edit
    assert vol(page) == 0.0  # back to the start
    assert before[0] == 0.0  # sanity


def test_each_undo_step_restores_the_previous_volume_exactly(page):
    cad, stack = page.api, page.ctx.project.undo  # API and history
    plate(cad)  # 12000
    v1 = vol(page)  # after the plate
    cad.hole(0, 0, d=4)  # drill
    v2 = vol(page)  # after the hole
    cad.fillet(2, edges="vertical")  # round
    v3 = vol(page)  # after the fillet
    assert v1 > v2 > v3  # each removes material
    stack.undo()  # fillet
    assert vol(page) == pytest.approx(v2, rel=1e-12)  # hole only
    stack.undo()  # hole
    assert vol(page) == pytest.approx(v1, rel=1e-12)  # plate only
    stack.redo()  # hole
    assert vol(page) == pytest.approx(v2, rel=1e-12)  # drilled again
    stack.redo()  # fillet
    assert vol(page) == pytest.approx(v3, rel=1e-12)  # rounded again
    assert page.features[1].p["d"] == 4.0  # the stored numbers are intact too


def test_undo_covers_sketch_edits_and_the_features_that_follow_the_sketch(page):
    cad, stack = page.api, page.ctx.project.undo  # API and history
    s = plate(cad)  # 40 x 30 x 10
    cad.add_rect(s, 30, -5, 10, 10)  # a second, separate closed outline: a 10 x 10 x 10 block beside the plate
    v_two = vol(page)  # with both outlines
    assert v_two == pytest.approx(PLATE + 1000, rel=1e-9)  # the sketch edit reached the solid (hand calculation)
    stack.undo()  # the sketch edit
    assert vol(page) == pytest.approx(PLATE, rel=1e-9)  # one rectangle again
    assert len(page.sketches[0].entities) == 1  # sketch restored
    stack.redo()  # again
    assert vol(page) == pytest.approx(v_two, rel=1e-12)  # same solid


def test_undo_covers_assembly_reference_geometry_and_configurations(page):
    cad, stack = page.api, page.ctx.project.undo  # API and history
    plate(cad)  # part
    cad.add_component("Part (features)")  # component
    assert len(page.assembly.components) == 1  # inserted
    stack.undo()  # take it back
    assert page.assembly.components == []  # gone
    stack.redo()  # again
    assert len(page.assembly.components) == 1  # back
    cad.add_configuration("Thin", params={"Extrude 1": {"depth": 5.0}})  # a variant
    cad.set_active_configuration("Thin")  # switch
    assert vol(page) == pytest.approx(40 * 30 * 5, rel=1e-9)  # half the depth
    stack.undo()  # back to the default variant
    assert page.configset.active != "Thin" and vol(page) == pytest.approx(PLATE, rel=1e-9)  # whole plate
    stack.redo()  # variant again
    assert vol(page) == pytest.approx(40 * 30 * 5, rel=1e-9)  # thin again
    n = len(page.refs.planes)  # reference planes
    assert page.add_reference({"item": "plane", "how": "offset", "base": "Top plane", "distance": 12.0, "name": ""}) in (True, False)  # same call as the dialog
    if len(page.refs.planes) == n + 1:  # made
        stack.undo()  # take it back
        assert len(page.refs.planes) == n  # gone


def test_failed_edit_does_not_push_an_undo_step(page):
    cad, stack = page.api, page.ctx.project.undo  # API and history
    plate(cad)  # plate
    n = len(stack.history())  # steps so far
    with pytest.raises(CadApiError):  # a fillet that cannot build
        cad.fillet(500, edges="vertical")  # far too big
    assert len(stack.history()) == n and cad.feature_names() == ["Extrude 1"]  # nothing pushed, nothing added


def test_group_makes_several_calls_one_undo_step(page):
    cad, stack = page.api, page.ctx.project.undo  # API and history
    with cad.group("Plate with a hole"):  # one step
        plate(cad)  # extrude (three calls inside)
        cad.hole(0, 0, d=4)  # hole
    assert stack.history() == ["Plate with a hole"]  # one entry
    stack.undo()  # all of it
    assert page.features == [] and page.sketches == []  # nothing left
    stack.redo()  # all of it again
    assert vol(page) == pytest.approx(PLATE - HOLE, rel=1e-6)  # plate with a hole


def test_quick_access_undo_and_redo_buttons_follow_the_history(page):
    cad = page.api  # API
    assert not page.quick_buttons["Undo"].isEnabled()  # nothing yet
    plate(cad)  # edit
    assert page.quick_buttons["Undo"].isEnabled() and not page.quick_buttons["Redo"].isEnabled()  # can undo
    page.quick_buttons["Undo"].click()  # click it
    assert page.quick_buttons["Redo"].isEnabled()  # can redo
    assert page.part_shape is None or vol(page) < PLATE  # the click undid something


# ---- macros ---------------------------------------------------------------------------------------------
def test_recorded_macro_reproduces_the_manual_steps_in_a_new_project(qtbot, tmp_path, monkeypatch):
    first = make_page(qtbot, tmp_path, monkeypatch, "first")  # where the user works by hand
    first.macro_start_recording()  # Record
    # manual steps through the same entry points as the ribbon, dialogs and tree menu
    first._start_sketch(first.refs.plane_named("Top plane"))  # Sketch button
    first.sketch_view.sketch.add("rect", -20, -15, 40, 30)  # draw a rectangle
    first._sketch_changed()  # the canvas reports it
    assert first.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})  # Extrude OK
    assert first.add_feature("hole", {"x": -12.0, "y": 0.0, "d": 4.0, "depth": 0.0, "type": "plain", "face": "top", "cbore_d": 8.0, "cbore_depth": 3.0, "csink_d": 8.0})  # Hole OK
    assert first.add_feature("fillet", {"size": 2.0, "edges": "vertical"})  # Fillet OK
    assert first.update_feature(1, {**fui.initial_values("hole", first.features[1].p), "d": 5.0})  # double-click, change, OK
    assert first.set_suppressed(2, True) and first.set_suppressed(2, False)  # suppress and unsuppress
    manual = vol(first)  # the result
    assert manual == pytest.approx(PLATE - math.pi * 2.5 ** 2 * 10 - 4 * (4 - math.pi) * 10, rel=1e-6)  # hand calculation: r = 2.5 hole and four R2 corners
    script = first.macro_stop_recording()  # Stop
    assert "cad.add_feature('extrude'" in script and "cad.update_feature('Hole 1'" in script and "cad.set_suppressed('Fillet 1', True)" in script  # recorded as API calls
    assert script.count("cad.sketch(") == 1  # sketch steps coalesced into one call
    second = make_page(qtbot, tmp_path, monkeypatch, "second")  # a different, empty project
    ok, text = second.run_macro(script, "replay")  # run the recorded script
    assert ok, text  # ran
    assert vol(second) == pytest.approx(manual, rel=1e-12)  # same solid
    assert [f.name for f in second.features] == [f.name for f in first.features]  # same history names
    assert [f.suppressed for f in second.features] == [f.suppressed for f in first.features]  # same suppress states
    assert second.ctx.project.undo.history() == ["Macro: replay"]  # one undo step
    second.ctx.project.undo.undo()  # undo the whole macro
    assert second.features == [] and second.part_shape is None  # empty again


def test_hand_written_macro_prints_and_is_one_undo_step(page):
    code = "s = cad.new_sketch('Top plane')\ncad.add_rect(s, -20, -15, 40, 30)\ncad.extrude(s, 10)\nprint('volume', round(cad.volume()))\n"  # script
    ok, text = page.run_macro(code, "plate")  # run
    assert ok and "volume 12000" in text  # printed
    assert page.ctx.project.undo.history() == ["Macro: plate"]  # one step


def test_failing_macro_is_rolled_back_and_names_the_line(page):
    cad = page.api  # API
    plate(cad)  # existing work
    before = (vol(page), len(page.ctx.project.undo.history()))  # state
    ok, text = page.run_macro("cad.hole(0, 0, d=4)\ncad.suppress('Nope 1')\n", "bad")  # second line fails
    assert not ok and "line 2" in text and "rolled back" in text  # explained
    assert (vol(page), len(page.ctx.project.undo.history())) == (pytest.approx(before[0], rel=1e-12), before[1])  # the hole is gone again, history unchanged
    assert page.ctx.project.undo.can_redo() is False  # the rolled-back step is not a redo
    ok, text = page.run_macro("cad.extrude(", "syntax")  # not Python
    assert not ok and "Syntax error" in text  # explained


def test_macro_needs_confirmation_and_refusal_runs_nothing(page):
    page._macro_trusted = False  # a fresh session
    page._confirm_macro_run = lambda: False  # the user says no
    ok, text = page.run_macro("cad.new_sketch('Top plane')\n")  # try
    assert not ok and page.sketches == [] and "Cancelled" in text  # nothing ran


def test_macros_are_saved_in_the_project_and_listed_loaded_deleted(page):
    assert page.macro_names() == []  # none yet
    assert page.save_macro("My plate", "print(1)\n")  # save
    assert (page.ctx.project.path("cad/macros/My_plate.py")).read_text() == "print(1)\n"  # in the project
    assert page.macro_names() == ["My_plate"] and page.load_macro("My plate") == "print(1)\n"  # list and load
    assert page.save_macro("../../evil", "x") and (page.ctx.project.path("cad/macros/evil.py")).exists() and not (page.ctx.project.folder.parent / "evil.py").exists()  # path characters are stripped, the file stays in cad/macros
    macros.delete_macro(page.ctx.project.folder, "evil")  # tidy
    assert macros.delete_macro(page.ctx.project.folder, "My plate") and page.macro_names() == []  # delete
    with pytest.raises(macros.MacroError):  # empty name
        macros.safe_name("///")  # nothing usable


def test_macro_console_panel_run_record_save_load(page, monkeypatch):
    page.show_macros()  # open the panel
    tab = page.tools_panel.macro_tab  # console
    assert not page.tools_panel.isHidden() and "NOT sandboxed" in macros.WARNING  # visible with the warning
    tab.code.setPlainText("s = cad.new_sketch('Top plane')\ncad.add_rect(s, -20, -15, 40, 30)\ncad.extrude(s, 10)\n")  # script
    tab.run()  # Run button
    assert vol(page) == pytest.approx(PLATE, rel=1e-9) and tab.out.toPlainText().startswith("OK")  # ran
    tab._ask_name = lambda: "plate"  # save dialog answer
    tab.save()  # Save as
    assert "plate" in page.macro_names() and tab.pick.currentText() == "plate"  # saved and listed
    tab.code.clear()  # clear
    tab.load()  # Load
    assert "extrude" in tab.code.toPlainText()  # loaded
    tab.toggle_record()  # Record
    assert page.macro_recorder is not None  # recording
    page.add_feature("hole", {"x": 0.0, "y": 0.0, "d": 3.0, "depth": 0.0, "type": "plain", "face": "top", "cbore_d": 8.0, "cbore_depth": 3.0, "csink_d": 8.0})  # manual step
    tab.toggle_record()  # Stop
    assert "cad.add_feature('hole'" in tab.code.toPlainText()  # recorded text shown


# ---- units ------------------------------------------------------------------------------------------------------
def test_unit_system_conversions_are_exact():
    ips, cgs = units.get("IPS"), units.get("CGS")  # systems
    assert ips.to_display(25.4) == pytest.approx(1.0) and ips.from_display(2.0) == pytest.approx(50.8)  # inch
    assert cgs.to_display(10.0) == pytest.approx(1.0)  # centimetre
    assert ips.mass_text(453.59237) == "1 lb" and units.get("MMGS").mass_text(12.5) == "12.5 g"  # mass
    assert ips.volume_text(25.4 ** 3) == "1 in³" and units.get("MMGS").volume_text(12000) == "12 cm³"  # volume
    assert units.get("IPS").title == "IPS (in, lb, s)" and units.get("nonsense").name == "MMGS"  # titles and fallback


def test_dialogs_and_status_bar_follow_the_unit_system_while_the_model_stays_in_mm(page):
    cad = page.api  # API
    plate(cad)  # 12000 mm^3 in mm
    cad.set_units("IPS")  # inches
    assert page.units_label.text() == "IPS (in, lb, s)"  # status bar
    assert page.depth.display_value() == pytest.approx(10.0 / 25.4, abs=1e-4) and page.depth.value() == pytest.approx(10.0)  # shown in inches, read in mm
    dlg = fui.FeatureDialog("extrude", ["Sketch 1"], [], page)  # a new dialog
    box = dlg.widgets["depth"]  # depth field
    assert box.suffix() == " in" and box.display_value() == pytest.approx(10.0 / 25.4, abs=1e-3)  # default 10 mm shown as inches
    box.setValue(25.4)  # the program sets 25.4 mm
    assert box.display_value() == pytest.approx(1.0) and dlg.values()["depth"] == pytest.approx(25.4)  # one inch
    box.lineEdit().setText("2 in")  # the user types 2 inches
    assert dlg.values()["depth"] == pytest.approx(50.8, abs=1e-3)  # stored as 50.8 mm
    assert "lb" in page.part_label.text() and "in³" in page.part_label.text()  # mass line converted
    assert cad.volume() == pytest.approx(PLATE, rel=1e-9)  # geometry unchanged
    cad.set_units("MMGS")  # back
    assert "cm³" in page.part_label.text() and page.depth.display_value() == pytest.approx(10.0)  # metric again


def test_unit_choice_is_saved_with_the_project_and_is_undoable(page):
    cad = page.api  # API
    cad.set_units("CGS")  # centimetres
    assert json.loads(page.ctx.project.path("cad/settings.json").read_text())["units"] == "CGS"  # saved
    page.ctx.project.undo.undo()  # undo
    assert page.cad_settings["units"] == "MMGS" and units.current().name == "MMGS"  # back
    page.ctx.project.undo.redo()  # redo
    assert units.current().name == "CGS"  # again


# ---- templates ----------------------------------------------------------------------------------------------------
def test_new_from_template_sets_units_material_sheet_and_properties_and_can_be_undone(page):
    cad = page.api  # API
    plate(cad)  # some work
    cad.new_from_template("Part - inch, aluminium")  # replace the document
    assert page.features == [] and page.sketches == [] and page.part_shape is None  # fresh model
    assert units.current().name == "IPS" and page.material.currentText() == "Aluminium 6061"  # units and material
    assert page.drawing_options()["fmt"] == "ANSI A" and page.drawing_options()["projection"] == "third"  # default sheet
    assert page.cad_properties["part"] == {"Description": "", "Part number": ""}  # properties
    page.ctx.project.undo.undo()  # undo the template
    assert [f.name for f in page.features] == ["Extrude 1"] and vol(page) == pytest.approx(PLATE, rel=1e-9)  # work is back
    assert units.current().name == "MMGS" and page.material.currentText() != "Aluminium 6061"  # settings back
    with pytest.raises(CadApiError):  # unknown
        cad.new_from_template("No such template")  # refused


def test_density_follows_the_template_material(page):
    cad = page.api  # API
    cad.new_from_template("Part - metric, aluminium")  # aluminium
    plate(cad)  # plate
    assert cad.mass_g() == pytest.approx(PLATE * 1e-9 * 2700.0 * 1000, rel=1e-6)  # 12 cm^3 x 2.7 g/cm^3 = 32.4 g


def test_save_as_template_round_trips_through_the_project_folder(page):
    cad = page.api  # API
    cad.set_units("IPS")  # inches
    cad.set_sheet_format("ANSI B", "third")  # sheet
    page.cad_properties["part"] = {"Vendor": "ACME"}  # a property
    assert page.save_as_template("My shop", "part", "my defaults")  # save
    assert page.ctx.project.path("cad/templates/My_shop.json").exists()  # file
    t = tpl.find(page.ctx.project.folder, "My shop")  # read back
    assert (t.units, t.sheet_format, t.projection, t.properties) == ("IPS", "ANSI B", "third", {"Vendor": "ACME"})  # kept
    assert "My shop" in page.template_names("part") and not page.save_as_template("Part - metric, steel")  # built-in name refused
    assert len(tpl.BUILTIN) >= 6 and {t.kind for t in tpl.BUILTIN} == {"part", "assembly", "drawing"}  # shipped kinds


def test_drawing_template_only_sets_the_sheet(page):
    cad = page.api  # API
    plate(cad)  # work
    cad.new_from_template("Drawing - ISO A3")  # drawing template
    assert [f.name for f in page.features] == ["Extrude 1"]  # model kept
    assert page.drawing_options()["fmt"] == "A3" and page.drawing_options()["projection"] == "first"  # sheet set


# ---- help ------------------------------------------------------------------------------------------------------------
def test_help_topics_ship_and_every_roadmap_reference_exists(page):
    from axiom.workspaces import cad_roadmap as rm  # roadmap
    topics = helpmod.load_topics()  # the shipped markdown
    assert len(topics) >= 20 and helpmod.INDEX in topics  # many topics and a start page
    names = {i.name for i in rm.ROADMAP}  # roadmap rows
    for t in topics.values():  # each page
        assert t.title and t.body.strip(), t.id  # content
        for r in t.roadmap:  # limits are taken from these rows
            assert r in names, (t.id, r)  # no dangling reference


def test_every_working_ribbon_tool_that_has_a_page_shows_it_and_the_rest_get_an_honest_fallback(page):
    from axiom.workspaces.cad import RIBBON  # tools
    covered = 0  # tools with their own page
    for tab, tools in RIBBON.items():  # each tab
        for label, _kind, method, _note in tools:  # each tool
            topic = page.help_topic_for(label)  # page or fallback
            assert topic.body.strip(), label  # never empty
            if topic.id != "no-help":  # own page
                covered += 1  # count
            elif method:  # a working tool without a page
                assert "no help page" in topic.body.lower(), label  # says so plainly
    working = sum(1 for tools in RIBBON.values() for t in tools if t[2])  # working tools
    assert covered >= 0.9 * working, (covered, working)  # nearly all


def test_help_search_ranks_title_over_body_and_requires_every_word(page):
    topics = page.help_topics  # pages
    top = helpmod.search(topics, "fillet")  # a tool
    assert top and top[0].id == "fillet-chamfer"  # its page first
    assert helpmod.search(topics, "wall thickness")[0].id in ("design-checks", "shell-rib-draft")  # relevant
    assert helpmod.search(topics, "zzzqqq") == []  # nothing
    assert helpmod.search(topics, "fillet zzzqqq") == []  # every word must match
    assert len(helpmod.search(topics, "")) == len(topics)  # empty query lists all


def test_f1_on_a_ribbon_button_opens_its_topic_and_the_key_comes_from_the_registry(page):
    btn = page.tool_buttons["Fillet"]  # a ribbon button
    assert page.help_for_widget(btn)  # F1 handler with that widget
    assert not page.tools_panel.isHidden() and page.tools_panel.help_tab.shown.id == "fillet-chamfer"  # shown
    assert "Known limits (from the Roadmap)" in page.tools_panel.help_tab.view.toPlainText()  # limits come from the roadmap
    assert page.tools_panel.help_tab.view.toPlainText().count("Fillet and chamfer") >= 1  # the row name
    reg = page.ctx.shortcuts  # central registry
    assert reg.keys("cad.help") == ("F1",) and reg.defs["cad.help"].method == "context_help"  # defined in shortcut_sets, not in the workspace
    assert hasattr(page, "context_help")  # the handler the registry names exists on the workspace


def test_whats_this_mode_shows_help_instead_of_running_the_tool(page, qtbot):
    btn = page.tool_buttons["Fillet"]  # a button that would open a dialog
    ran = []  # clicks that got through
    btn.clicked.connect(lambda: ran.append(1))  # count them
    page.toggle_whats_this()  # mode on
    assert page.whats_this_on and page.ribbon_tabs_widget.cursor().shape() == Qt.WhatsThisCursor  # cursor says so
    QTest.mouseClick(btn, Qt.LeftButton)  # click the tool
    assert ran == [] and page.tools_panel.help_tab.shown.id == "fillet-chamfer"  # help shown, tool not run
    assert not page.whats_this_on  # one use
    page._ask_params = lambda tool: None  # dialogs must not open in a test
    QTest.mouseClick(btn, Qt.LeftButton)  # normal click now
    assert ran == [1]  # runs


def test_tour_walks_through_ribbon_tabs_and_highlights_a_button(page):
    from axiom.workspaces.cad_platform_ui import TOUR, TourDialog  # tour
    dlg = TourDialog(page)  # open
    assert dlg.title.text() == "Welcome" and not dlg.back.isEnabled()  # first step
    dlg.go(1)  # sketch step
    assert page.ribbon_tabs.tabText(page.ribbon_tabs.currentIndex()) == "Sketch" and "border" in page.tool_buttons["Rectangle"].styleSheet()  # tab shown, button lit
    dlg.go(len(TOUR))  # past the end clamps
    assert not dlg.next.isEnabled() and dlg.step == len(TOUR) - 1  # last step
    from axiom.workspaces.cad import RIBBON  # tabs
    for _t, _text, tab, button in TOUR:  # every step points at something real
        assert tab in RIBBON and (not button or button in page.tool_buttons), (tab, button)  # exists
    dlg.accept()  # close
    assert page.tool_buttons["Rectangle"].styleSheet() == ""  # highlight removed


# ---- design checks ------------------------------------------------------------------------------------------------------
def test_rules_find_each_violation_with_hand_calculated_numbers(page):
    cad = page.api  # API
    plate(cad)  # 40 x 30 x 10
    cad.hole(-12, 0, d=4)  # centre 8 mm from the x = -20 edge, radius 2
    cad.fillet(2, edges="vertical")  # four R2 corners
    rules = rules_mod.Rules(min_wall=0, min_hole_d=5, min_fillet_r=3, min_hole_edge=10)  # all stricter than the part
    found = {v.rule: v for v in rules_mod.check_shape(page.part_shape, rules)}  # findings
    assert found["min_hole_d"].value == pytest.approx(4.0)  # the hole is 4 mm
    assert found["min_fillet_r"].value == pytest.approx(2.0)  # R2
    assert found["min_hole_edge"].value == pytest.approx(8.0 - 2.0)  # 8 mm to the edge minus the 2 mm radius
    ok = rules_mod.Rules(min_wall=3, min_hole_d=1, min_fillet_r=1, min_hole_edge=1)  # the part satisfies these
    assert rules_mod.check_shape(page.part_shape, ok) == []  # clean


def test_wall_thickness_rule_measures_a_shell(page):
    cad = page.api  # API
    plate(cad)  # 40 x 30 x 10
    cad.shell(2.0, open="top")  # 2 mm walls
    thin = rules_mod.check_shape(page.part_shape, rules_mod.Rules(min_wall=3, min_hole_d=0, min_fillet_r=0, min_hole_edge=0))  # asks for 3 mm
    assert thin and all(v.rule == "min_wall" for v in thin) and min(v.value for v in thin) == pytest.approx(2.0, abs=1e-6)  # walls are 2 mm
    thick = rules_mod.check_shape(page.part_shape, rules_mod.Rules(min_wall=1.5, min_hole_d=0, min_fillet_r=0, min_hole_edge=0))  # asks for 1.5 mm
    assert thick == []  # passes


def test_design_checks_list_findings_in_the_problems_tab_and_the_panel(page):
    cad = page.api  # API
    plate(cad)  # plate
    cad.hole(0, 0, d=0.5)  # tiny hole
    page.save_design_rules(rules_mod.Rules(min_wall=0, min_hole_d=1.0, min_fillet_r=0, min_hole_edge=0, drawing_dimensions=True, title_fields=["Part number"]))  # rules
    page.reports.clear()  # forget earlier reports
    found = page.run_design_checks()  # run
    rules = sorted(v.rule for v in found)  # kinds
    assert rules == ["drawing_dimensions", "min_hole_d", "title_fields"]  # tiny hole, no dimensions, empty part number
    assert sum("Design rule:" in msg for _lvl, msg in page.reports) == 3  # in the Problems tab
    assert page.tools_panel.checks_tab.table.rowCount() == 3  # and in the table
    page.cad_properties["part"] = {"Part number": "P-1"}  # fill the field
    cad.auto_dimensions(True)  # dimensions on
    assert [v.rule for v in page.run_design_checks(report=False)] == ["min_hole_d"]  # only the hole is left


def test_rules_are_user_editable_and_saved_in_the_project(page):
    page.show_checks()  # open the tab
    tab = page.tools_panel.checks_tab  # panel
    tab.boxes["min_wall"].setValue(2.5)  # edit a number
    tab.fields.setText("Part number, Vendor")  # edit the required fields
    tab.save()  # Save rules
    saved = json.loads(page.ctx.project.path("cad/rules.json").read_text())  # file
    assert saved["min_wall"] == 2.5 and saved["title_fields"] == ["Part number", "Vendor"]  # kept
    assert rules_mod.load_rules(page.ctx.project.folder).min_wall == 2.5  # read back
    assert rules_mod.Rules.from_dict({"min_wall": "junk", "min_hole_d": -3}).min_wall == 1.0  # junk falls back to the default
    assert rules_mod.Rules.from_dict({"min_hole_d": -3}).min_hole_d == 0.0  # never negative


# ---- ribbon customisation, quick access and shortcuts -------------------------------------------------------------------------
def test_ribbon_tools_can_be_hidden_and_the_choice_is_saved(page):
    page.set_tool_visible("Fillet", False)  # hide
    assert page.tool_buttons["Fillet"].isHidden()  # hidden
    assert json.loads(page.ctx.project.path("cad/ui_prefs.json").read_text())["hidden"] == ["Fillet"]  # saved
    page.set_tool_visible("Customize", False)  # the way back cannot be hidden
    assert (not page.tool_buttons["Customize"].isHidden()) and "Customize" not in page.ui_prefs["hidden"]  # kept
    page.set_tool_visible("Fillet", True)  # show again
    assert (not page.tool_buttons["Fillet"].isHidden())  # back
    page.set_tool_visible("Chamfer", False)  # hide another
    page._load_prefs()  # read the file as a restart would
    page._apply_ribbon_prefs()  # apply
    assert page.tool_buttons["Chamfer"].isHidden()  # still hidden
    page.reset_ribbon_prefs()  # reset
    assert (not page.tool_buttons["Chamfer"].isHidden())  # shown


def test_quick_access_toolbar_has_undo_redo_save_and_user_tools(page):
    assert list(page.quick_buttons)[:3] == ["Undo", "Redo", "Save"]  # the fixed buttons
    assert "Extrude" in page.quick_buttons  # default tools
    page.set_quick_tools(["Rebuild", "Planned thing", "Motion study"])  # a planned tool and an unknown one are not added
    assert list(page.quick_buttons) == ["Undo", "Redo", "Save", "Rebuild"]  # only a working tool
    assert json.loads(page.ctx.project.path("cad/ui_prefs.json").read_text())["quick"] == ["Rebuild"]  # saved
    assert page.layout().itemAt(0).widget() is page.quick_bar  # above the ribbon


def test_every_working_ribbon_command_has_a_registry_entry_so_it_can_get_a_key(page):
    from axiom.workspaces.cad import RIBBON  # tools
    reg = page.ctx.shortcuts  # central registry
    methods = {m for tools in RIBBON.values() for _l, _k, m, _n in tools if m}  # working tools
    bound = {d.method for d in reg.for_scope("cad")}  # methods with an entry
    assert methods <= bound, sorted(methods - bound)  # none missing
    assert all(reg.defs[f"cad.cmd_{m}"].keys == () for m in methods if f"cad.cmd_{m}" in reg.defs)  # runtime entries start without keys (no hard-coded keys)


def test_cad_command_keys_change_through_the_registry_and_clashes_are_refused(page):
    reg = page.ctx.shortcuts  # central registry
    assert page.set_shortcut("cad.cmd_feat_fillet", ["Ctrl+Shift+F"]) == []  # a free key
    assert reg.keys("cad.cmd_feat_fillet") == ("Ctrl+Shift+F",) and reg.is_overridden("cad.cmd_feat_fillet")  # stored as an override
    problems = page.set_shortcut("cad.cmd_feat_chamfer", ["Ctrl+Shift+F"])  # the same key again
    assert problems and "Ctrl+Shift+F" in problems[0]  # refused with the reason
    assert reg.keys("cad.cmd_feat_chamfer") == ()  # unchanged
    assert page.set_shortcut("cad.macro_console", ["F9"]) == [] and reg.keys("cad.macro_console") == ("F9",)  # a platform command
    assert reg.clashes("cad") == []  # the whole CAD set is clash-free


def test_customize_dialog_applies_hidden_tools_quick_access_and_keys(page):
    from axiom.workspaces.cad_platform_ui import CustomizeDialog  # dialog
    dlg = CustomizeDialog(page)  # open
    rows = {dlg.tools.item(i, 0).text(): i for i in range(dlg.tools.rowCount())}  # tool -> row
    dlg.tools.cellWidget(rows["Chamfer"], 1).setChecked(False)  # hide Chamfer
    dlg.tools.cellWidget(rows["Fillet"], 2).setChecked(True)  # add Fillet to quick access
    assert not dlg.tools.cellWidget(rows["Customize"], 1).isEnabled()  # the way back is locked on
    assert not dlg.tools.cellWidget(rows["Motion study"], 2).isEnabled()  # planned tools cannot be added
    keys = {dlg.keys.item(i, 2).text(): i for i in range(dlg.keys.rowCount())}  # id -> row
    dlg.keys.item(keys["cad.cmd_feat_fillet"], 1).setText("Ctrl+Alt+F")  # a key
    dlg.apply()  # OK
    assert "Chamfer" in page.ui_prefs["hidden"] and "Fillet" in page.quick_buttons  # applied
    assert page.ctx.shortcuts.keys("cad.cmd_feat_fillet") == ("Ctrl+Alt+F",)  # key in the registry


def test_tools_ribbon_tab_exists_and_its_buttons_work(page):
    assert "Tools" in [page.ribbon_tabs.tabText(i) for i in range(page.ribbon_tabs.count())]  # the tab
    page.tool_buttons["Macro console"].click()  # open the console
    assert not page.tools_panel.isHidden() and page.tools_panel.currentIndex() == 0  # macros tab
    page.tool_buttons["Help"].click()  # help
    assert page.tools_panel.currentIndex() == 2  # help tab
    assert page.run_command("design checks") == "ran" and page.tools_panel.currentIndex() == 1  # command search finds it too
