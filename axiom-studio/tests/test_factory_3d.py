"""Factory 3D view, STEP export, richer parts, SCARA kinematics, real-time pacing, OpenPLC download and the STM32 board PLC."""  # module purpose

import http.server  # fake OpenPLC web interface
import math  # angles
import os  # environment
import shutil  # find tools
import socket  # check for a local OpenPLC
import threading  # fake server thread
import time  # waits
import urllib.parse  # form parsing

import pytest  # test framework

from axiom.engines import factory_3d as f3  # 3D model
from axiom.engines import factory_sim as fs  # scene
from axiom.engines import mcu_plc  # board PLC
from axiom.engines.openplc_client import OpenPlcClient, OpenPlcError  # download client
from axiom.engines.plc_runtime import RealTimePacer, RealTimeRunner, find_iec2c  # pacing, MatIEC
from axiom.workspaces.factory_cell import build_fc1_plc, build_fc1_scene, load_factory_cell, session_for  # FC-1


def _scene_with(*parts) -> fs.Scene:  # small scene helper
    s = fs.Scene("test")  # scene
    for p in parts:  # each part
        s.add(p)  # add
    s.reset()  # initial state
    return s  # ready


# ---- richer parts ---------------------------------------------------------------

def test_distance_vision_scale_and_capacitive_sensors():  # analog and coded sensors see the box
    s = _scene_with(fs.Conveyor("CV", 0, 0, length=3, speed=0.0),  # stopped belt
                    fs.DistanceSensor("D", 1.0, 0.5, heading=-90, range_max=1.0, tag="Dist"),  # looks down -y across the belt
                    fs.VisionSensor("V", 1.0, 0.0, tag="Code"), fs.Scale("S", 1.0, 0.0, w=0.4, h=0.5, tag="G"),  # camera and scale
                    fs.CapacitiveSensor("C", 1.0, -0.2, tag="Cap"), fs.ProximitySensor("P", 1.0, -0.2, tag="Ind"))  # plastic seen by capacitive only
    s.step(0.01)  # empty belt
    assert s.tags["Dist"] == 1000 and s.tags["Code"] == 0 and s.tags["G"] == 0  # nothing seen
    s.boxes.append(fs.Box(1, 1.0, 0.0, "plastic"))  # plastic box under everything
    s.step(0.01)  # sense
    assert s.tags["Dist"] == 400  # beam hits the box face 0.4 m away (0.5 - 0.1)
    assert s.tags["Code"] == 1 and s.tags["G"] == 500  # plastic code and 0.5 kg
    assert s.tags["Cap"] and not s.tags["Ind"]  # capacitive sees plastic, inductive does not


def test_y_axis_belt_reverses_and_ramps_with_speed_feedback():  # new conveyor options
    c = fs.Conveyor("CV", 0, 0, length=2, axis="y", speed=0.5, run_tag="Run", reverse_tag="Rev", accel=1.0, speed_fb_tag="Fb")  # 1 s ramp
    s = _scene_with(c)  # scene
    s.boxes.append(fs.Box(1, 0.0, 1.0))  # box in the middle of the belt
    s.tags["Run"] = True  # start
    s.step(0.5)  # half the ramp
    assert 450 <= s.tags["Fb"] <= 550  # about half speed
    s.step(1.0)  # full speed
    assert s.tags["Fb"] == 1000 and s.boxes[0].y > 1.0 and s.boxes[0].x == 0.0  # moves along +y only
    y = s.boxes[0].y  # position
    s.tags["Rev"] = True  # reverse
    for _ in range(40):  # 2 s
        s.step(0.05)  # step
    assert s.boxes[0].y < y  # came back


def test_encoder_counts_belt_travel_and_stopper_holds_boxes():  # encoder and pop-up stopper
    s = _scene_with(fs.Conveyor("CV", 0, 0, length=3, speed=0.5), fs.Encoder("E", 0, -0.3, conveyor="CV", ppm=1000, tag="Cnt"),  # belt and encoder
                    fs.Stopper("ST", 1.5, 0.0, up_tag="Down"))  # spring-up stopper
    s.boxes.append(fs.Box(1, 0.5, 0.0))  # box before the stopper
    for _ in range(80):  # 4 s
        s.step(0.05)  # step
    assert abs(s.boxes[0].x - 1.4) < 1e-6  # held with its front face at the blade
    assert s.tags["Cnt"] == ((2000 + 32768) % 65536) - 32768  # 0.5 m/s * 4 s * 1000 ppm, 16-bit wrap
    s.tags["Down"] = True  # lower the blade
    s.step(0.5)  # step
    assert s.boxes[0].x > 1.5  # released


def test_linear_axis_trapezoid_move_and_gripper():  # servo axis with in-position and gripper
    ax = fs.LinearAxis("AX", 0, 1, stroke=1.0, vmax=0.5, acc=1.0, target_tag="Tgt", pos_tag="Pos", in_pos_tag="InPos", grip_tag="Grip")  # axis
    s = _scene_with(ax, fs.Conveyor("CV", -0.5, 1.0, length=2.0, speed=0.0))  # axis over a stopped belt
    s.boxes.append(fs.Box(1, 0.6, 1.0))  # box under the travel
    s.tags["Tgt"] = 600  # go to 600 mm
    t = 0.0  # time
    while not s.tags.get("InPos") or t < 0.1:  # until in position
        s.step(0.01)  # step
        t += 0.01  # time
        assert t < 5  # no endless loop
    assert s.tags["Pos"] == 600 and abs(t - 1.7) < 0.05  # 0.5 s ramp, 0.7 s cruise, 0.5 s brake: 1.7 s
    s.tags["Grip"] = True  # grip
    s.tags["Tgt"] = 100  # carry it back
    for _ in range(300):  # 3 s
        s.step(0.01)  # step
    assert abs(s.boxes[0].x - 0.1) < 1e-6 and s.boxes[0].state == "held"  # carried
    s.tags["Grip"] = False  # release
    s.step(0.01)  # step
    assert s.boxes[0].state == "free"  # dropped where it is


def test_scara_kinematics_round_trip_and_limits():  # inverse then forward kinematics returns the point
    a = fs.RobotArm("A", 0, 0, link1=0.6, link2=0.5)  # arm
    for x, y in ((0.8, 0.2), (-0.3, 0.7), (0.2, -0.9), (0.0, 0.3)):  # points in reach
        q = a.ik(x, y)  # joints
        assert q is not None  # reachable
        fx, fy = a.fk(*q)  # back
        assert math.hypot(fx - x, fy - y) < 1e-9  # same point
        assert abs(math.degrees(q[0])) <= a.q1_limit and abs(math.degrees(q[1])) <= a.q2_limit  # within the limits
    assert a.ik(1.2, 0.0) is None and a.ik(0.05, 0.0) is None  # beyond and inside the envelope
    a.q2_limit = 30  # stiff elbow
    assert a.ik(0.0, 0.3) is None  # needs a big elbow angle: refused


def test_arm_faults_on_unreachable_pick_point():  # honest fault instead of teleporting
    a = fs.RobotArm("A", 0, 0, pick_x=2.0, pick_y=0.0, place_x=0.5, place_y=0.5, start_tag="Go", fault_tag="Flt", busy_tag="Busy")  # pick out of reach
    s = _scene_with(a)  # scene
    s.tags["Go"] = True  # start
    s.step(0.05)  # step
    assert a.phase == "fault" and s.tags["Flt"] and not s.tags["Busy"] and "out of reach" in a.fault  # faulted
    s.reset()  # reset clears it
    assert a.phase == "home" and not a.fault  # home again


def test_linear_motion_keeps_the_tool_on_a_straight_line():  # linear interpolation mode
    a = fs.RobotArm("A", 0, 0, pick_x=0.8, pick_y=-0.3, place_x=0.8, place_y=0.3, start_tag="Go", motion="linear", move_time=1.0)  # arm
    s = _scene_with(a)  # scene
    s.tags["Go"] = True  # start
    s.step(0.01)  # begin the move to pick
    a.phase, a.t = "to_place", 0.0  # jump to the straight place move for the check
    a.tool_x, a.tool_y = 0.8, -0.3  # at the pick point
    a.q1, a.q2 = a.ik(0.8, -0.3)  # matching joints
    assert a.begin_move((0.8, 0.3))  # plan
    for _ in range(10):  # follow
        a.t += 0.1  # time
        a.follow()  # move
        assert abs(a.tool_x - 0.8) < 1e-9  # stays on x = 0.8
    assert abs(a.tool_y - 0.3) < 1e-9  # arrived


def test_new_parts_save_and_load():  # layout round trip keeps the new parts and drops run state
    s = build_fc1_scene()  # FC-1 with encoder, camera and scale
    s.add(fs.LinearAxis("AX", 7, 0, target_tag="T"))  # axis
    s.add(fs.Stopper("ST", 2.0, 0.0))  # stopper
    s.add(fs.DistanceSensor("D", 1, 1, tag="D"))  # distance
    back = fs.Scene.from_dict(s.to_dict())  # round trip
    assert set(back.parts) == set(s.parts)  # same parts
    assert isinstance(back.parts["AX"], fs.LinearAxis) and back.parts["ENC1"].conveyor == "CV1"  # types and fields kept
    assert "q1" not in s.to_dict()["parts"][-4] and "pos" not in s.to_dict()["parts"][-3]  # run state not saved


# ---- 3D view and STEP -------------------------------------------------------------

def test_3d_bodies_follow_the_2d_scene():  # one scene, two views
    s = build_fc1_scene()  # FC-1
    before = {b.solid.name: b for b in f3.bodies(s)}  # solids now
    assert "CV1_belt" in before and "Arm_link1" in before and "Stack_lamp3" in before  # main parts present
    plate0 = max(v[1] for f in before["PU1_plate"].solid.faces for v in f)  # plate y before
    s.parts["PU1"].pos = 0.5  # pusher extends (as the PLC would make it)
    s.parts["CV1"].x += 1.0  # belt dragged 1 m in the 2D view
    s.boxes.append(fs.Box(1, 2.0, 0.0, "metal"))  # a box arrives
    after = {b.solid.name: b for b in f3.bodies(s)}  # solids again
    plate1 = max(v[1] for f in after["PU1_plate"].solid.faces for v in f)  # plate y after
    assert abs((plate0 - plate1) - 500.0) < 1e-6  # plate moved 500 mm towards -y
    x0 = min(v[0] for f in before["CV1_belt"].solid.faces for v in f)  # belt x before
    x1 = min(v[0] for f in after["CV1_belt"].solid.faces for v in f)  # belt x after
    assert abs((x1 - x0) - 1000.0) < 1e-6  # belt moved 1000 mm
    assert after["box_1"].colour == "#9CA3AF" and after["box_1"].product  # metal box drawn


def test_step_export_loads_in_opencascade(tmp_path):  # every solid is closed and has the expected size
    gmsh = pytest.importorskip("gmsh")  # OpenCASCADE through gmsh
    s = build_fc1_scene()  # FC-1
    path = f3.export_step(s, tmp_path / "fc1.step")  # write
    n = len(f3.bodies(s, include_boxes=False))  # solids written
    gmsh.initialize()  # start
    try:  # always finalise
        gmsh.option.setNumber("General.Terminal", 0)  # quiet
        gmsh.model.occ.importShapes(str(path))  # read
        gmsh.model.occ.synchronize()  # build
        vols = gmsh.model.getEntities(3)  # solids
        assert len(vols) == n  # every solid came through
        masses = [gmsh.model.occ.getMass(3, t) for _, t in vols]  # volumes in mm3
        assert all(m > 0 for m in masses)  # closed, outward faces
        assert any(abs(m - 5000 * 500 * 100) / (5000 * 500 * 100) < 1e-6 for m in masses)  # CV1 frame: 5 m x 0.5 m x 0.1 m
    finally:  # clean up
        gmsh.finalize()  # stop


# ---- real-time pacing -------------------------------------------------------------

def test_real_time_pacer_follows_a_fake_clock():  # deterministic pacing, skips and stats
    now = [0.0]  # fake wall clock (s)
    ticks = []  # tick log
    pacer = RealTimePacer(lambda: ticks.append(now[0]) or True, tick_ms=10, speed=1.0, max_catch_up=20, clock=lambda: now[0])  # pacer
    pacer.pump()  # tick 0
    now[0] = 0.105  # 105 ms later
    pacer.pump()  # ticks 1..10 due
    assert len(ticks) == 11 and pacer.stats.skipped == 0  # caught up exactly
    now[0] = 1.0  # PC stalled ~0.9 s
    pacer.pump()  # far behind
    assert pacer.stats.skipped > 0  # dropped ticks instead of a burst
    half = RealTimePacer(lambda: True, tick_ms=10, speed=0.5, clock=lambda: now[0])  # half speed
    now[0] = 10.0  # start
    half.pump()  # tick 0
    now[0] = 10.1  # 100 ms wall
    half.pump()  # 50 ms simulated
    assert half.stats.ticks == 6  # ticks 0..5


def test_real_time_runner_keeps_the_plc_on_the_wall_clock(tmp_path):  # threaded soft-PLC timing
    from axiom.core.project import Project  # projects
    project = Project.create(tmp_path / "rt", "RT")  # project
    load_factory_cell(project)  # FC-1
    sess = session_for(project)  # session
    assert sess.start_cosim().ok  # PLC running (simulated clock)
    runner = RealTimeRunner(sess.cosim.tick, sess.runtime.base_ms).start()  # paced thread
    time.sleep(1.0)  # one second of wall time
    stats = runner.stop()  # stop
    sim_s = sess.runtime.now_ms / 1000.0  # simulated time
    assert 0.8 <= sim_s <= 1.2  # within 20 % of the wall clock on a busy CI machine
    assert stats.ticks >= 80 and "not a real-time OS" in stats.summary()  # measured and labelled


# ---- OpenPLC download -------------------------------------------------------------

class _FakeOpenPlc(http.server.BaseHTTPRequestHandler):  # just enough of OpenPLC v3's web pages
    state = {"logged": False, "status": "Stopped", "files": {}, "compiled": None, "fail": False}  # shared state

    def log_message(self, *_a) -> None:  # quiet
        pass  # nothing

    def _send(self, body: str, code: int = 200) -> None:  # reply
        data = body.encode()  # bytes
        self.send_response(code)  # status
        self.send_header("Content-Type", "text/html")  # type
        self.send_header("Content-Length", str(len(data)))  # size
        self.end_headers()  # done
        self.wfile.write(data)  # body

    def _body(self) -> bytes:  # request body
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))  # read

    def do_POST(self) -> None:  # forms
        st = self.state  # state
        body = self._body()  # data
        if self.path == "/login":  # log in
            form = urllib.parse.parse_qs(body.decode())  # fields
            ok = form.get("username") == ["openplc"] and form.get("password") == ["openplc"]  # check
            st["logged"] = ok  # remember
            if not ok:  # refused: the login page again
                return self._send("<center>Bad credentials! Try again</center>")  # page
            self.send_response(302)  # like Flask's redirect
            self.send_header("Location", "/dashboard")  # to the dashboard
            self.send_header("Content-Length", "0")  # no body
            self.end_headers()  # done
            return None  # redirected
        if self.path == "/upload-program":  # file
            st["files"]["123.st"] = body  # keep it
            return self._send("<input type='hidden' value='123.st' id='prog_file' name='prog_file'/>")  # program info page
        if self.path == "/upload-program-action":  # info
            return self._send("<meta http-equiv='refresh' content='0; url=/compile-program?file=123.st'>")  # redirect page
        self._send("?", 404)  # unknown

    def do_GET(self) -> None:  # pages
        st = self.state  # state
        if self.path.startswith("/compile-program"):  # start compile
            st["compiled"] = "Generating C files...\nCompilation finished with errors!" if st["fail"] else "Generating C files...\nCompilation finished successfully!"  # result
            return self._send("Compiling")  # page
        if self.path == "/compilation-logs":  # log
            return self._send(st["compiled"] or "")  # text
        if self.path == "/start_plc":  # start
            st["status"] = "Running"  # running
        if self.path == "/stop_plc":  # stop
            st["status"] = "Stopped"  # stopped
        self._send(f"<h3>Status: <i>{st['status']}</i></h3>")  # dashboard


@pytest.fixture  # fake runtime on a free port
def fake_openplc():  # server
    _FakeOpenPlc.state.update({"logged": False, "status": "Stopped", "files": {}, "compiled": None, "fail": False})  # fresh state
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _FakeOpenPlc)  # server
    threading.Thread(target=srv.serve_forever, daemon=True).start()  # run
    yield f"http://127.0.0.1:{srv.server_address[1]}", _FakeOpenPlc.state  # address and state
    srv.shutdown()  # stop


def test_openplc_download_steps_against_a_fake_runtime(fake_openplc):  # the browser steps, in order
    url, state = fake_openplc  # server
    st_text = build_fc1_plc().iec_text()  # FC-1 program
    r = OpenPlcClient(url).download(st_text, "FC-1")  # download
    assert r.ok and r.status == "Running" and r.file == "123.st"  # compiled and running
    assert b"CONFIGURATION Config0" in state["files"]["123.st"]  # the real program text was uploaded
    state["fail"] = True  # next compile fails
    r2 = OpenPlcClient(url).download(st_text, "FC-1")  # again
    assert not r2.ok and "with errors" in r2.log  # failure reported with the runtime's words
    with pytest.raises(OpenPlcError, match="refused"):  # wrong password
        OpenPlcClient(url, password="wrong").login()  # log in


def test_openplc_unreachable_is_a_plain_error():  # nothing listening
    with socket.socket() as s:  # find a closed port
        s.bind(("127.0.0.1", 0))  # free port
        port = s.getsockname()[1]  # number
    with pytest.raises(OpenPlcError, match="Cannot reach"):  # plain message
        OpenPlcClient(f"http://127.0.0.1:{port}", timeout=1).login()  # try


def _local_openplc() -> str | None:  # a real OpenPLC runtime to test against (AXIOM_OPENPLC_URL or localhost:8080)
    url = os.environ.get("AXIOM_OPENPLC_URL", "http://127.0.0.1:8080")  # address
    host, port = urllib.parse.urlparse(url).hostname, urllib.parse.urlparse(url).port or 80  # parts
    try:  # is it listening?
        with socket.create_connection((host, port), timeout=0.5):  # connect
            return url  # yes
    except OSError:  # no
        return None  # skip


@pytest.mark.skipif(_local_openplc() is None, reason="No OpenPLC runtime listening (set AXIOM_OPENPLC_URL)")  # real runtime only
def test_fc1_downloads_and_runs_on_a_real_openplc_runtime():  # compile on the runtime, then check the scan over Modbus
    from axiom.engines.modbus import ModbusTcpClient  # Modbus client
    r = OpenPlcClient(_local_openplc()).download(build_fc1_plc().iec_text(), "FC-1 (Axiom test)", wait_s=300)  # real download
    assert r.ok, r.log  # compiled and started
    assert r.status == "Running"  # running
    time.sleep(2.0)  # let the runtime start its Modbus server
    mb = ModbusTcpClient("127.0.0.1", int(os.environ.get("AXIOM_OPENPLC_MODBUS_PORT", "502"))).connect()  # OpenPLC's Modbus server
    try:  # always close
        mb.write_register(1024, 345)  # %MW0 Speed_Set (OpenPLC map: holding 1024+)
        time.sleep(0.5)  # a few scans
        assert mb.read_holding(0, 1)[0] == 345  # %QW0 SPEED_REF = LIMIT(0, Speed_Set, 1000): the program is scanning
    finally:  # clean up
        mb.close()  # close


# ---- STM32 board as a PLC ---------------------------------------------------------

def test_board_pin_map_and_scan_loop_text():  # glue code without any tools
    names = ["__IX0_0", "__IX1_2", "__QX0_3", "__IW0", "__MW0", "__MX0_0"]  # located variables
    pins = mcu_plc.default_pin_map(names)  # default map
    assert pins == {"%IX0.0": "PA0", "%IX1.2": "PB2", "%QX0.3": "PC3"}  # bits only, memory stays in RAM
    text = mcu_plc.main_c(names, pins, 10)  # scan loop
    assert "config_run__(tick++);" in text and "*__IX1_2 = (GPIO_IDR(1) >> 2) & 1u;" in text and "GPIO_BSRR(2) = *__QX0_3 ? (1u << 3)" in text  # glue
    assert all("/*" in ln for ln in text.splitlines() if ln.strip() and not ln.startswith(("{", "}")) and ln.strip() not in ("{", "}"))  # a comment on every code line
    with pytest.raises(ValueError):  # other families refused honestly
        mcu_plc.build_board_plc(build_fc1_plc(), "x", "STM32F103C8")  # F1


HAVE_BOARD_TOOLS = bool(find_iec2c()) and bool(shutil.which("arm-none-eabi-gcc")) and mcu_plc.matiec_c_lib() is not None  # MatIEC and Arm GCC


@pytest.mark.skipif(not HAVE_BOARD_TOOLS, reason="MatIEC (iec2c + C headers) and Arm GCC not both installed")  # real tools only
def test_fc1_builds_for_stm32_and_scans_on_the_virtual_board(tmp_path):  # MatIEC -> C -> Arm GCC -> QEMU + GDB
    r = mcu_plc.build_board_plc(build_fc1_plc(), tmp_path / "bplc", "STM32F405RG")  # same chip as the QEMU machine
    assert r.ok, r.log  # builds
    assert r.pins["%IX0.0"] == "PA0" and r.pins["%QX0.0"] == "PC0" and not r.unmapped  # every bit on a pin
    from axiom.engines.discovery import find_engine  # tools
    if not (find_engine("gdb") and shutil.which("qemu-system-arm")):  # no virtual board here
        pytest.skip("GDB and QEMU not installed: built only")  # honest skip
    from axiom.engines.gdb import GdbSession  # debugger
    from axiom.engines.virtual_board import QemuBoard  # emulator
    board = QemuBoard(r.elf, "STM32F405RG")  # virtual STM32
    board.start()  # halted
    gdb = GdbSession(str(r.elf))  # GDB
    try:  # always clean up
        gdb.connect(f"localhost:{board.gdb_port}")  # attach
        gdb.resume()  # run
        time.sleep(1.5)  # let it scan
        gdb.pause()  # stop
        gdb.wait_stopped(20)  # wait
        assert int(gdb.evaluate("plc_scans")) > 10  # the scan loop runs
        assert int(gdb.evaluate("*__QW0")) == 800  # SPEED_REF = LIMIT(0, Speed_Set = 800, 1000)
        assert gdb.evaluate("*__QX0_6").startswith("1")  # Lamp_Red: E-stop input reads FALSE (pull-down), so red is on
    finally:  # clean up
        gdb.close()  # end GDB
        board.stop()  # stop QEMU


# ---- workspaces --------------------------------------------------------------------

@pytest.fixture  # main window on an empty project (same set-up as test_factory.py)
def window(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    project = Project.create(tmp_path / "proj", "FC-1 3D")  # project
    win = MainWindow(AppContext(project, Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    yield win  # test
    session_for(project).stop_all()  # stop servers and the PLC


def test_factory_workspace_3d_view_step_and_real_time(window):  # 3D view, STEP button, pacing
    window.open_workspace("factory")  # workspace
    ws = window.pages["factory"]  # page
    ws.load_fc1()  # template
    ws.view_pick.setCurrentText("3D")  # 3D only
    assert ws.view3d.rebuild(ws.session.scene) > 500  # solids built
    ws.view3d.grab()  # paint
    path = ws.export_step()  # STEP
    assert path.exists() and "MANIFOLD_SOLID_BREP" in path.read_text()  # written
    ws.view_pick.setCurrentText("2D + 3D")  # both
    ws.run_btn.setChecked(True)  # Run (real time by default)
    assert ws.session.pacer is not None  # paced
    ws.session.scene.parts["Start_PB"].pressed = True  # start
    ws.advance(0.2)  # fixed step
    ws.session.scene.parts["Start_PB"].pressed = False  # release
    ws._frame()  # first frame starts the wall clock
    time.sleep(0.2)  # wall time passes
    ws._frame()  # one timer frame: runs the due ticks
    assert ws.session.pacer.stats.ticks >= 10 and "jitter" in ws.note.text()  # paced, stats shown
    ws.speed.setCurrentIndex(3)  # fast mode
    ws._frame()  # one frame
    assert ws.session.pacer is None and "Fast mode" in ws.note.text()  # not paced
    ws.view3d.grab()  # paint the running cell in 3D
    ws.edit_btn.setChecked(True)  # stop
    for kind, _ in __import__("axiom.workspaces.factory", fromlist=["PALETTE"]).PALETTE:  # every palette part
        ws.add_part(kind)  # placed
    ws.refresh()  # draw them
    ws.view.grab()  # 2D paint with every kind
    ws.view3d.grab()  # 3D paint with every kind


def test_plc_workspace_downloads_to_openplc(window, fake_openplc):  # Download button, OpenPLC target
    url, state = fake_openplc  # fake runtime
    window.open_workspace("plc")  # workspace
    ws = window.pages["plc"]  # page
    ws.load_fc1()  # template
    ws.target.setCurrentIndex([ws.target.itemData(i) for i in range(ws.target.count())].index("openplc"))  # OpenPLC target
    ws.dl_url.setText(url)  # fake address
    ok, text = ws.download(blocking=True)  # download
    assert ok and "Started the PLC" in text and state["status"] == "Running"  # done
    ws.target.setCurrentIndex([ws.target.itemData(i) for i in range(ws.target.count())].index("s7"))  # Siemens
    assert ws.download(blocking=True) is None  # refused with an explanation (needs the vendor software)
