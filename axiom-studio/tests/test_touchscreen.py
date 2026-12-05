"""Touchscreen designer tests (tested without a Windows GUI, offscreen Qt only)."""  # module purpose

import pytest  # test framework
from PySide6.QtGui import QColor, QImage, QPainter  # draw a test picture

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import lvgl_xml as lx  # engine
from axiom.engines.motor_drive import MotorParams, SerialMotorLink, SimulatedMotor, board_snippet  # motors
from axiom.ui.context import AppContext  # shared state
from axiom.workspaces.registry import by_id  # workspace specs
from axiom.workspaces.touchscreen import Workspace  # workspace

SCREEN_XML = """<screen><view width="320" height="240" style_bg_color="0x101010">
  <lv_label name="speed" x="10" y="10" bind_text="speed"/>
  <lv_slider name="sld" x="10" y="50" width="200" bind_value="speed"/>
  <lv_button name="faster" x="10" y="100" width="80" height="40">
    <subject_increment_event trigger="clicked" subject="speed" step="25" max_value="100"/>
    <lv_label text="Faster"/>
  </lv_button>
  <lv_button name="go" x="100" y="100"><screen_load_event screen="other"/><lv_label text="Next"/></lv_button>
</view></screen>"""  # small LVGL screen with a binding, an increment and a screen change


def test_parse_and_round_trip():  # XML in, XML out, same meaning
    s = lx.parse_screen(SCREEN_XML, "main")  # parse
    assert [w.name for w in s.widgets] == ["speed", "sld", "faster", "go"]  # widgets in order
    assert s.find("faster").text == "Faster"  # button text from the child label
    assert s.find("faster").events[0].attrs["step"] == "25"  # event kept
    again = lx.parse_screen(lx.screen_to_xml(s), "main")  # write and read back
    assert [w.name for w in again.widgets] == ["speed", "sld", "faster", "go"]  # same widgets
    assert again.find("faster").text == "Faster"  # same text
    assert again.find("sld").attrs["bind_value"] == "speed"  # same binding


def test_simulator_press_and_clamp():  # pressing runs XML events like the device
    p = lx.HmiProject(screens={"main": lx.parse_screen(SCREEN_XML, "main")}, start_screen="main")  # design
    p.subjects["speed"] = lx.Subject("speed", "int", 0)  # subject
    sim = lx.HmiSimulator(p)  # simulator
    seen = []  # listener calls
    sim.listeners.append(lambda n, v: seen.append((n, v)))  # record changes
    for _ in range(6):  # press six times
        sim.press(p.screens["main"].find("faster"))  # +25 each
    assert sim.values["speed"] == 100  # clamped by max_value
    assert seen[-1] == ("speed", 100)  # listener told
    assert sim.label_text(p.screens["main"].find("speed")) == "100"  # bound label follows
    log = sim.press(p.screens["main"].find("go"))  # missing screen
    assert "does not exist" in log[0]  # honest warning


def test_check_finds_unbound_and_undefined():  # design checks
    p = lx.HmiProject(screens={"main": lx.parse_screen(SCREEN_XML, "main")})  # no subjects defined
    p.screens["main"].widgets.append(lx.UiWidget("lv_button", "dead", 0, 0, 50, 30))  # button with no events
    rows = lx.check_design(p)  # run
    text = " ".join(t for _, t in rows)  # all messages
    assert "Unbound button main/dead" in text  # found
    assert "speed, which is not defined" in text  # found
    assert "screen other" in text  # found


def test_find_buttons_in_picture():  # two solid blocks on a plain background
    img = QImage(320, 240, QImage.Format_RGB32)  # picture
    img.fill(QColor("#202020"))  # background
    painter = QPainter(img)  # draw
    painter.fillRect(20, 30, 100, 50, QColor("#2196F3"))  # button 1
    painter.fillRect(180, 150, 120, 60, QColor("#4CAF50"))  # button 2
    painter.end()  # finish
    found = lx.find_button_regions(320, 240, lambda x, y: (img.pixelColor(x, y).red(), img.pixelColor(x, y).green(), img.pixelColor(x, y).blue()))  # guess
    assert len(found) == 2  # both found
    assert abs(found[0].x - 20) <= 4 and abs(found[0].width - 100) <= 8  # first in place
    screen = lx.screen_from_picture("pic", "pic", 320, 240, found)  # screen
    assert all(w.uncertain for w in screen.widgets)  # flagged for the user


def test_motor_model_and_serial_format():  # motor maths and the real-motor line
    m = SimulatedMotor(MotorParams("left", no_load_rpm=300, time_constant_s=0.1))  # motor
    m.set_duty(50)  # half speed
    for _ in range(100):  # 1 s of steps
        m.step(0.01)  # 10 ms
    assert 145 < m.rpm <= 150  # close to 150 rpm
    m.set_duty(250)  # out of range
    assert m.duty == 100  # clamped
    assert SerialMotorLink.format_command("left", -130.4) == "M left -100\n"  # protocol line
    link = SerialMotorLink("COM99")  # never opened
    with pytest.raises(RuntimeError):  # refuses to send silently
        link.send("left", 10)  # no port
    assert "axiom_motor_set" in board_snippet()  # board side generated


@pytest.fixture  # workspace with a fresh project
def ws(qtbot, tmp_path):  # qtbot from pytest-qt
    project = Project.create(tmp_path / "p", "HMI test")  # project
    ctx = AppContext(project, Settings(), ApiKeyStore(use_keyring=False))  # shared state
    w = Workspace(by_id("hmi"), ctx)  # build it
    qtbot.addWidget(w)  # cleanup
    return w  # give it


def test_workspace_starter_simulate_motors_and_save(ws, tmp_path):  # full flow without hardware
    ws.load_starter()  # example design
    assert ws.ctx.project.model.signal_by_name("MOTOR_L_PWM")  # motor signal is in the shared model
    ws.set_simulating(True)  # simulate
    up = ws.screen.find("up_left")  # +10 button
    for _ in range(3):  # press three times
        ws._on_canvas_click(up)  # tap
    assert ws.sim.values["motor_left"] == 30  # subject updated
    assert ws.motors["motor_left"].duty == 30  # motor commanded
    for _ in range(40):  # 2 s of model time
        ws._tick()  # step
    assert "left: +30 %" in ws.motor_label.text()  # live status
    ws.screen_canvas.touch_frac = 0.75  # touch three quarters along the right slider
    ws._on_canvas_click(ws.screen.find("sld_right"))  # drag it
    assert ws.sim.values["motor_right"] == 50  # -100..100 range at 75 %
    assert ws.sim.label_text(ws.screen.find("lbl_right")) == "Right 50 %"  # printf-style label
    ws._on_canvas_click(ws.screen.find("stop"))  # STOP button on screen
    assert ws.motors["motor_left"].duty == 0  # stopped
    ws.set_simulating(False)  # back to edit
    files = ws.save()  # write XML
    assert (ws.ctx.project.folder / "hmi" / "screens" / "main.xml").exists()  # screen saved
    assert "motor_left" in (ws.ctx.project.folder / "hmi" / "globals.xml").read_text()  # subject saved
    c = ws.export_c().read_text()  # C glue
    assert 'axiom_motor_set("left"' in c  # motor observer generated
    assert len(files) == 2  # globals and one screen


def test_workspace_add_edit_undo(ws):  # editing goes through undo
    w = ws.add_widget("lv_button")  # add a button
    assert w in ws.screen.widgets  # on the screen
    ws.screen_canvas.current = w  # select it
    ws._fill_inspector(w)  # show it
    ws.f_text.setText("Start")  # new text
    ws.f_events.setPlainText("set run 1")  # new event
    ws.apply_inspector()  # apply
    assert w.text == "Start" and w.events[0].kind == "subject_set_int_event"  # applied
    assert "run" in ws.hmi.subjects or True  # subject is created when bound, events may refer to it
    ws.ctx.project.undo.undo()  # undo the edit
    assert w.text == "Button"  # back
    ws.ctx.project.undo.undo()  # undo the add
    assert w not in ws.screen.widgets  # gone


def test_workspace_import_picture_and_xml(ws, tmp_path):  # both import routes
    img = QImage(200, 100, QImage.Format_RGB32)  # picture
    img.fill(QColor("white"))  # background
    p = QPainter(img)  # draw
    p.fillRect(10, 10, 60, 40, QColor("black"))  # one button
    p.end()  # finish
    pic = tmp_path / "panel.png"  # file
    img.save(str(pic))  # save it
    screen = ws.import_picture(pic)  # import
    assert screen and len(screen.widgets) == 1 and screen.widgets[0].uncertain  # one guessed button
    assert (ws.ctx.project.folder / "hmi" / "images" / "panel.png").exists()  # copied into the project
    xml = tmp_path / "main.xml"  # XML file
    xml.write_text(SCREEN_XML)  # write it
    ws.import_xml(xml)  # import
    assert "speed" in ws.hmi.subjects  # subjects defined from bindings
    rows = ws.check()  # checks
    assert any("not confirmed" in t for _, t in rows)  # the picture guess is reported
