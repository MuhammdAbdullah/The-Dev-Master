"""FC-1 acceptance (headless): the PLC drives the factory scene and counts boxes correctly; workspaces open and run."""  # module purpose

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import factory_sim as fs  # scene
from axiom.engines.plc_project import PLC_FILE  # file path
from axiom.ui.context import AppContext  # shared state
from axiom.workspaces.factory_cell import SCENE_FILE, build_fc1_scene, load_factory_cell, session_for  # FC-1


@pytest.fixture  # project with FC-1 loaded
def fc1(tmp_path):  # temporary project
    project = Project.create(tmp_path / "fc1", "FC-1")  # new project
    load_factory_cell(project)  # template
    return project  # ready


def _press(scene: fs.Scene, cosim: fs.CoSim, name: str) -> None:  # press and release a panel button
    scene.parts[name].pressed = True  # press
    cosim.run(0.1)  # hold 100 ms
    scene.parts[name].pressed = False  # release
    cosim.run(0.1)  # settle


def test_fc1_template_fills_model_and_files(fc1):  # shared model, links, files
    m = fc1.model  # model
    assert m.part_by_designator("PLC1") is not None  # PLC part
    assert m.signal_by_name("MOTOR_EN") and m.signal_by_name("SPEED_REF") and m.signal_by_name("MOTOR_RPM")  # shared signals
    assert len([l for l in m.links.values() if l.id.startswith("link-fc1")]) == 10  # the ten links from the requirements
    assert fc1.path(PLC_FILE).exists() and fc1.path(SCENE_FILE).exists()  # files written
    langs = {p.language for p in session_for(fc1).plc.pous}  # languages used
    assert langs == {"LD", "ST", "SFC", "IL", "FBD"}  # all five IEC languages
    fc1.undo.undo()  # one undo step
    assert m.part_by_designator("PLC1") is None  # model change undone


def test_fc1_acceptance_boxes_sorted_and_counted(fc1):  # "PLC drives the scene; boxes counted correctly"
    sess = session_for(fc1)  # session
    sess.scene.parts["Feeder"].max_boxes = 12  # a fixed batch
    assert sess.start_cosim().ok  # compile and run
    cs = sess.cosim  # co-simulation
    assert cs.unmapped == []  # every scene tag has a PLC tag
    sc, rt = sess.scene, sess.runtime  # short names
    _press(sc, cs, "Start_PB")  # start the cell
    assert rt.read("Running") and rt.read("MOTOR_EN")  # running
    cs.run(90)  # 90 simulated seconds: enough to clear the batch
    assert rt.state == "running", rt.fault  # no PLC fault
    assert sc.emitted == 12 and sc.dropped == 0 and not sc.boxes  # every box ended in a bin
    reject, out = sc.collected.get("Reject", {}), sc.collected.get("Out", {})  # bin contents
    assert set(reject) == {"metal"} and set(out) == {"plastic"}  # sorted correctly
    assert rt.read("Count_In") == 12  # PLC counted every box in
    assert rt.read("Count_Metal") == reject["metal"] == 4  # metal count matches the bin (pattern plastic, metal, plastic)
    assert rt.read("Count_Good") == out["plastic"] == 8  # delivered count matches the bin
    assert 2300 <= rt.read("MOTOR_RPM") <= 2500 or not rt.read("MOTOR_EN")  # RPM over Modbus RTU (80 % of 3000) when running
    assert sess.driver.bus.frames > 100  # real RTU frames were exchanged


def test_fc1_estop_stops_the_cell(fc1):  # E-stop chain opens
    sess = session_for(fc1)  # session
    assert sess.start_cosim().ok  # run
    cs, sc, rt = sess.cosim, sess.scene, sess.runtime  # short names
    _press(sc, cs, "Start_PB")  # start
    cs.run(5)  # run a while
    sc.parts["EStop"].pressed = True  # hit the E-stop (latching)
    cs.run(0.5)  # react
    assert not rt.read("Running") and not rt.read("MOTOR_EN") and rt.read("Lamp_Red")  # stopped, red lamp
    xs = [b.x for b in sc.boxes]  # box positions
    cs.run(2)  # wait
    assert [b.x for b in sc.boxes] == xs  # belt stopped (simulation only: not a safety function)


def test_fc1_hmi_speed_over_modbus_tcp(fc1):  # touchscreen writes Speed_Set through Modbus TCP
    from axiom.engines.modbus import ModbusTcpClient  # client
    sess = session_for(fc1)  # session
    assert sess.start_cosim().ok  # run
    port = sess.start_modbus(0)  # free port
    try:  # always stop
        c = ModbusTcpClient("127.0.0.1", port).connect()  # HMI side
        c.write_register(1024, 500)  # Speed_Set (%MW0)
        sess.cosim.run(0.2)  # scans
        assert sess.runtime.read("SPEED_REF") == 500  # PLC used it
        assert c.read_holding(0, 1) == [500]  # SPEED_REF visible at %QW0
        c.close()  # done
    finally:  # cleanup
        sess.stop_modbus()  # stop


def test_scene_save_load_and_freecad_macro(tmp_path):  # layout round trip and CAD export
    s = build_fc1_scene()  # scene
    t = fs.Scene.from_dict(s.to_dict())  # copy through JSON data
    assert t.to_dict() == s.to_dict()  # identical layout
    macro = s.freecad_macro()  # FreeCAD script
    assert "Part::Box" in macro and "CV1" in macro and "doc.recompute()" in macro  # solids for the cell


def test_pusher_and_arm_alone():  # scene parts without a PLC
    s = fs.Scene()  # empty scene
    s.add(fs.Conveyor("C", 0, 0, length=2, run_tag="", end_stop=True))  # always-on belt
    s.add(fs.Emitter("E", 0.2, 0, period=100, max_boxes=1))  # one box
    s.add(fs.RobotArm("A", 2.2, 0.5, pick_x=1.9, pick_y=0, place_x=2.8, place_y=0.5, start_tag="go", done_tag="done"))  # arm
    s.add(fs.Bin("B", 2.8, 0.5, w=0.4, h=0.4))  # bin
    s.reset()  # start
    for _ in range(100):  # 10 s
        s.step(0.1)  # step
    assert s.boxes[0].x == pytest.approx(1.9, abs=0.01)  # held by the end stop
    s.tags["go"] = True  # start the arm
    for _ in range(60):  # 6 s
        s.step(0.1)  # step
    assert s.collected == {"B": {"plastic": 1}} and s.tags["done"]  # placed and done


# ---- headless UI -----------------------------------------------------------

@pytest.fixture  # main window on an FC-1 project
def window(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    project = Project.create(tmp_path / "proj", "FC-1 UI")  # project
    ctx = AppContext(project, Settings(), ApiKeyStore(use_keyring=False))  # context
    win = MainWindow(ctx)  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    yield win  # test
    session_for(project).stop_all()  # stop servers and the PLC


def test_plc_workspace_loads_fc1_compiles_and_runs(window):  # tested without a Windows GUI, offscreen Qt only
    window.open_workspace("plc")  # PLC workspace
    ws = window.pages["plc"]  # page
    assert type(ws).__module__ == "axiom.workspaces.plc"  # real workspace, not the placeholder
    ws.load_fc1()  # template
    assert ws.tree.topLevelItemCount() == 1 and len(ws.plc.pous) == 5  # device with five blocks
    assert ws.compile()  # Ctrl+F7
    ws.open_pou("Control")  # ladder block
    ws.insert_instruction("NO", "Feeder_On")  # palette into network 1
    assert ws.current.body[0]["elements"][-2]["tag"] == "Feeder_On"  # inserted before the coil
    ws.current.body[0]["elements"].pop(-2)  # take it out again
    assert ws.run()  # RUN
    ws._online_tick()  # one refresh (advances the clock)
    assert "Online" in ws.status.text()  # online status
    ws.diagram.grab()  # paint the ladder online (power flow)
    xml = ws.export_xml()  # PLCopen XML
    assert xml.exists()  # written
    ws.stop()  # STOP


def test_factory_workspace_runs_fc1(window):  # Edit / Run and scene drawing
    window.open_workspace("factory")  # factory workspace
    ws = window.pages["factory"]  # page
    ws.load_fc1()  # template
    ws.run_btn.setChecked(True)  # Run
    assert ws.running  # running
    ws.session.scene.parts["Start_PB"].pressed = True  # operator presses start
    ws.advance(0.2)  # step
    ws.session.scene.parts["Start_PB"].pressed = False  # release
    ws.advance(10)  # ten seconds
    assert ws.session.scene.emitted >= 3  # boxes flowing
    ws.view.grab()  # paint the scene
    ws.edit_btn.setChecked(True)  # back to Edit
    assert not ws.running and ws.session.runtime.state == "stopped"  # stopped
    part = ws.add_part("photo_eye")  # palette
    assert part.name in ws.session.scene.parts  # added
    ws.send_to_freecad()  # CAD export
    assert window.ctx.project.path("cad/factory_cell.FCMacro").exists()  # written


def test_links_workspace_shows_map_and_starts_modbus(window):  # link map and comms
    from axiom.workspaces.factory_cell import load_factory_cell  # template
    load_factory_cell(window.ctx.project)  # FC-1
    window.open_workspace("links")  # links workspace
    ws = window.pages["links"]  # page
    ws.refresh()  # fill
    assert ws.table.rowCount() == 10  # ten links
    ws.map.grab()  # paint the map
    ws.mb_port.setValue(15020)  # a high port
    ws.toggle_modbus()  # start
    assert ws.session.modbus_server is not None  # running
    ws.toggle_modbus()  # stop
    assert ws.session.modbus_server is None  # stopped
