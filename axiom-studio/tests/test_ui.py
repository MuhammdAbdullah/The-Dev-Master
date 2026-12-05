"""Headless tests of the main window (tested without a Windows GUI, offscreen Qt only)."""  # module purpose

import sys  # platform check
import pytest  # test framework

from axiom.assistant.provider import ScriptedProvider  # fake AI provider
from axiom.core.navigation import SelectionItem  # carried selection
from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import SETTINGS_ID, MainWindow  # window
from axiom.workspaces.registry import WORKSPACES  # workspace list


@pytest.fixture  # fresh window per test
def window(qtbot, tmp_path, monkeypatch):  # qtbot comes from pytest-qt
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    project = Project.create(tmp_path / "proj", "Test project")  # new project
    ctx = AppContext(project, Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no "save changes?" dialog when the test closes it
    qtbot.addWidget(win)  # let pytest-qt clean it up
    return win  # give it to the test


def test_every_workspace_opens(window):  # every rail entry opens a page without errors
    for spec in WORKSPACES:  # each workspace
        window.open_workspace(spec.id)  # switch to it
        assert window.stack.currentWidget() is window.pages[spec.id]  # its page is shown
        assert spec.title in window.windowTitle()  # title says where we are
    errors = [window.problems.item(i).text() for i in range(window.problems.count())]  # Problems dock rows
    assert not [e for e in errors if e.startswith("Error")], errors  # no workspace failed to load


def test_back_forward_and_carried_selection(window):  # browser-style history with a carried item
    window.ctx.project.selection.set([SelectionItem("part", "r1", "R1")])  # select R1
    window.open_workspace("pcb")  # go to PCB
    window.open_workspace("cad")  # go to CAD
    assert "R1" in window.carried.text()  # chip shows the carried item
    window.go_back()  # Alt Left
    assert window.current_workspace_id() == "pcb"  # back on PCB
    window.go_forward()  # Alt Right
    assert window.current_workspace_id() == "cad"  # forward to CAD
    assert "Test project / Mechanical CAD" in window.breadcrumb.text()  # breadcrumb


def test_settings_screen_saves_without_key_in_file(window, tmp_path):  # settings save and the key stays out of files
    window.open_workspace(SETTINGS_ID)  # open settings
    page = window.pages[SETTINGS_ID]  # settings page
    page.key_input.setText("sk-ant-api03-secretsecretsecret")  # type a fake key
    page.save_key()  # store it
    page.theme.setCurrentText("light")  # switch theme
    page.save()  # save settings
    text = (tmp_path / "settings" / "settings.json").read_text()  # saved file
    assert '"theme": "light"' in text  # theme saved
    assert "secret" not in text  # key not in the file
    assert "secret" not in window.console.toPlainText()  # key not in the console


def test_assistant_preview_apply_undo(window):  # preview first, one undo step
    panel = window.assistant  # assistant panel
    panel.provider_override = ScriptedProvider({  # fake answer
        "message": "Added a status LED.", "title": "Add status LED", "limits": "Resistor value assumes a 2 V red LED at 3.3 V.",  # reply
        "ops": [  # two changes
            {"op": "add_part", "args": {"designator": "D1", "value": "LED red"}, "reason": "status light"},  # LED
            {"op": "add_part", "args": {"designator": "R9", "value": "1k"}, "reason": "current limit"},  # resistor
        ],  # end ops
    })  # end answer
    window.toggle_assistant()  # Ctrl J
    panel.input.setText("add a status LED")  # type a request
    panel.ask()  # send it
    assert window.ctx.project.model.part_by_designator("D1") is None  # nothing changed yet
    assert panel.preview.count() == 3  # two changes plus the limits line
    panel.apply()  # press Apply
    assert window.ctx.project.model.part_by_designator("D1")  # LED added
    window.undo()  # one Ctrl Z
    assert window.ctx.project.model.part_by_designator("D1") is None  # LED gone
    assert window.ctx.project.model.part_by_designator("R9") is None  # resistor gone too


def test_assistant_without_key_explains(window):  # no key: plain message, no crash
    window.toggle_assistant()  # open it
    window.assistant.input.setText("hello")  # type
    window.assistant.ask()  # send
    assert "API key" in window.assistant.log.toPlainText()  # tells the user what to do


def test_hub_template_loads_buggy(window):  # RB-1 template fills the model in one undo step
    hub = window.pages["hub"]  # hub page
    hub._load_buggy()  # press the template button
    m = window.ctx.project.model  # short name
    assert m.part_by_designator("U1").value == "STM32F411CEU6"  # MCU present
    assert any(p.pin == "PA8" or p.pin == "PA6" for p in m.pins)  # pins assigned
    assert "base_link" in m.robot_links  # robot present
    assert window.signals_list.count() > 10  # Signals dock refreshed


def test_pcb_workspace_imports_and_draws(window, tmp_path):  # PCB screen imports KiCad files and draws the board
    from pathlib import Path  # paths
    fix = Path(__file__).parent / "fixtures"  # fixtures
    window.open_workspace("pcb")  # open Circuit and PCB
    page = window.pages["pcb"]  # its page
    page.import_sch(str(fix / "led.kicad_sch"))  # import schematic
    page.import_pcb(str(fix / "buggy.kicad_pcb"))  # import board
    assert page.sch_table.rowCount() == 2  # R1 and R2 listed
    assert "R1" in page.board.items_by_ref  # R1 drawn
    assert (window.ctx.project.folder / "pcb" / "led.kicad_sch").exists()  # copied into the project
    page.run_erc()  # no kicad-cli here: clear error in Problems, no crash
    assert window.problems.count() >= 1  # problem reported


@pytest.mark.xfail(sys.platform == "win32", reason="Known Windows issue: QEMU starts on the Windows CI runner but its GDB port never opens; works on Linux. Being investigated.", strict=False)  # tracked, not hidden
def test_firmware_workspace_debugs_virtual_board(window, qtbot):  # build, debug, stop at main, step, read variables (needs Arm GCC, GDB, QEMU)
    import shutil  # tool lookup
    from axiom.engines.discovery import find_engine  # tool lookup
    if not (find_engine("gcc") and find_engine("gdb") and shutil.which("qemu-system-arm")):  # tools missing
        pytest.skip("Arm GCC, GDB and QEMU not all installed here")  # skip honestly
    window.pages["hub"]._load_buggy() if "hub" in window.pages else None  # hub page exists from start
    window.open_workspace("firmware")  # open Firmware and MCU
    page = window.pages["firmware"]  # its page
    page.new_project()  # starter project from the schematic
    assert "pins.h" in [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # pins.h written
    page.start_debug()  # F11 on the virtual board
    try:  # always stop
        qtbot.waitUntil(lambda: "in main" in page.where.text(), timeout=60000)  # stopped at main
        page.watch_input.setCurrentText("loop_count")  # live expression
        page.add_watch()  # add it
        page.step_over()  # F6
        qtbot.waitUntil(lambda: "end-stepping-range" in page.where.text(), timeout=20000)  # stepped
        assert page.stack_table.rowCount() >= 1  # call stack shown
        assert page.regs_table.rowCount() > 5  # registers shown
    finally:  # clean up
        page.stop_debug()  # stop


def test_cad_to_robot_flow(window, tmp_path):  # template -> chassis in CAD -> mass to robot -> URDF and ROS 2 package
    from axiom.engines import cad  # CAD engine
    if not cad.backend_name():  # no CAD kernel
        pytest.skip("no CAD kernel installed")  # skip honestly
    window.pages["hub"]._load_buggy()  # RB-1 template
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    page.inputs["thickness"].setValue(5.0)  # change a dimension
    page.rebuild()  # rebuild
    assert page.result and page.view.bodies  # built and drawn
    page.send_to_robot()  # mass properties to base_link
    base = window.ctx.project.model.robot_links["base_link"]  # robot body
    assert base.mesh.endswith("chassis.stl") and base.mass_kg == pytest.approx(page.result.mass.mass_kg)  # from CAD
    window.open_workspace("robotics")  # Robotics
    rob = window.pages["robotics"]  # its page
    assert "chassis.stl" in rob.urdf_text.toPlainText()  # URDF uses the CAD mesh
    assert rob.status.text() == "Robot model OK"  # no problems
    rob.export()  # ROS 2 package
    pkg = window.ctx.project.path("robot/rb1_description")  # package folder
    assert (pkg / "meshes" / "chassis.stl").exists() and (pkg / "urdf" / "rb1.urdf").exists()  # files written
    rob.check()  # check_urdf (if installed)
    assert not [window.problems.item(i).text() for i in range(window.problems.count()) if "check_urdf" in window.problems.item(i).text()]  # passed


def test_device_bridge_follows_firmware_target(window):  # switching in one place shows everywhere
    window.open_workspace("firmware")  # Firmware page
    page = window.pages["firmware"]  # its page
    window.ctx.bridge.set_mode("mcu:U1", "real")  # switch through the bridge
    assert page.target.currentText() == "Real board (USB)"  # firmware target follows
    assert "real" in window.bridge.text()  # top bar shows it
    page.target.setCurrentIndex(0)  # switch back in the firmware page
    assert window.ctx.bridge.mode("mcu:U1") == "virtual"  # bridge follows


def test_cad_ribbon_marks_planned_tools_and_roadmap(window):  # unfinished CAD tools are greyed out and listed, never silently missing
    from pathlib import Path  # file paths
    from axiom.workspaces import cad_roadmap as rm  # roadmap data
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    assert not page.tool_buttons["Fillet"].isEnabled() and "Planned" in page.tool_buttons["Fillet"].text()  # planned tool tagged
    assert page.tool_buttons["Rebuild"].isEnabled()  # working tool enabled
    assert page.roadmap.topLevelItemCount() >= 5  # roadmap groups shown
    doc = Path(__file__).resolve().parents[1] / "docs" / "cad_todo.md"  # checklist file
    assert doc.read_text(encoding="utf-8") == rm.to_markdown()  # file matches the panel


def test_cad_sketch_dimension_and_extrude(window):  # Sketch tab -> rectangle -> smart dimension -> extrude -> new body and tree rows
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    page.tool_buttons["Sketch"].click()  # new sketch
    assert page.view_stack.currentIndex() == 1  # sketch canvas shown
    page.tool_buttons["Rectangle"].click()  # rectangle tool
    page.sketch_view.click_mm(0, 0)  # first corner
    rect = page.sketch_view.click_mm(30, 20)  # opposite corner
    assert rect and rect.kind == "rect"  # rectangle made
    page.dim_value.setValue(50)  # smart dimension: width 50
    page.apply_dimension()  # apply
    assert abs(rect.c) == 50  # width driven
    bodies = len(page.view.bodies)  # bodies before
    page.depth.setValue(8)  # depth
    page.extrude_sketch()  # extrude
    assert page.view_stack.currentIndex() == 0 and len(page.view.bodies) == bodies + 1  # back to 3D with a new body
    rows = [page.tree.topLevelItem(0).child(i).text(0) for i in range(page.tree.topLevelItem(0).childCount())]  # tree rows
    assert any(r.startswith("Extrude 1 (8 mm)") for r in rows)  # feature listed
    assert page.run_command("fillet") == "planned" and page.run_command("Exit sketch") == "ran"  # command search


def test_slim_strip_shows_only_related_workspaces(window):  # PCB work does not show PLC; All and Settings always there
    window.open_workspace("pcb")  # Circuit and PCB
    shown = set(window.rail.buttons)  # visible buttons
    assert {"hub", "pcb", "sim", "firmware", "cad", "__all__", "settings"} <= shown  # hub, current, related, All, Settings
    assert "plc" not in shown and "fluid" not in shown  # unrelated work hidden
    assert window.rail.width() <= 70  # slim (the old rail was 240 px)
    window.open_workspace("plc")  # PLC programming
    assert "plc" in window.rail.buttons and "wiring" in window.rail.buttons  # PLC and its related ones
    assert "pcb" in window.rail.buttons  # PCB stays reachable as recent


def test_workspace_themes_and_global_override(window):  # PCB dark, CAD light; one switch turns it off
    window.open_workspace("pcb")  # PCB
    assert "#25272B" in window.pages["pcb"].styleSheet() and window.theme_name("pcb") == "EDA dark"  # dark EDA colours on the page only
    window.open_workspace("cad")  # CAD
    assert "#E9EBEE" in window.pages["cad"].styleSheet()  # light grey CAD colours
    assert "#25272B" not in window.styleSheet()  # shell chrome keeps the global theme
    window.ctx.settings.workspace_themes = False  # one theme everywhere
    window.apply_theme()  # re-theme
    assert window.pages["cad"].styleSheet() == "" and window.theme_name("cad").startswith("Axiom")  # pages follow the global theme


def test_settings_engine_setup_button(window, tmp_path, monkeypatch):  # Check engines / Set up engines
    import json  # report file
    from axiom.ui import settings_page  # module under test
    data = tmp_path / "Axiom Studio"  # fake LOCALAPPDATA folder
    data.mkdir()  # create it
    (data / "engine-check.json").write_text(json.dumps({"results": [{"status": "ok"}, {"status": "missing"}]}))  # two checks
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # point at it
    page = settings_page.SettingsPage(window.ctx)  # fresh page reads the report
    assert page.check_label.text() == "1 of 2 engines passed"  # summary read
    assert not page.setup_button.isEnabled()  # from source: no setup tool
    assert page.run_engine_setup() is False  # nothing started
