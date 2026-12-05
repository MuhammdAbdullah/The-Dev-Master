"""Headless tests of the hardware bench in the Firmware workspace, all against the fake probe and fake board (offscreen Qt only)."""  # module purpose

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines.elf_symbols import Symbol  # watch item
from axiom.engines.motor_bench import FakeMotorBoard  # fake board type
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # window
from axiom.workspaces.templates import load_robot_buggy  # RB-1


@pytest.fixture  # window with the RB-1 template and the Firmware page open
def bench(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    project = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(project)  # pin map and robot
    ctx = AppContext(project, Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # window
    win.confirm_close = False  # no dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("firmware")  # Firmware and MCU
    b = win.pages["firmware"].bench  # the hardware bench
    yield win, b  # hand over
    b.shutdown()  # stop timers, motors and links


def _ticks(b, n, dt=0.02):  # run the motor timer logic without waiting
    for _ in range(n):  # steps
        b.bench.tick(dt)  # bench
        if b.bridge:  # ROS link
            b.bridge.tick(dt)  # bridge
    b._show_motors()  # refresh readouts


def test_probe_tab_explains_missing_probe(bench, monkeypatch):  # no probe: plain advice and the fallback, no crash
    win, b = bench  # parts
    b.fake_probe.setChecked(True)  # fake OpenOCD
    monkeypatch.setenv("AXIOM_FAKE_PROBE", "none")  # nothing plugged in
    assert not b.test_connection()  # fails
    assert "No debug probe found" in b.advice.toPlainText() and "virtual board" in b.advice.toPlainText()  # advice with fallback
    monkeypatch.setenv("AXIOM_FAKE_PROBE", "ok")  # plug it in
    assert b.test_connection() and "✓" in b.probe_status.text()  # works


def test_live_watch_pins_and_registers_on_fake_target(bench):  # live values while running, pin picture, register fields
    win, b = bench  # parts
    b.fake_probe.setChecked(True)  # fake target
    assert b.connect_live()  # Tcl link
    b.watch.add_symbol(Symbol("loop_count", 0x20000000, 4))  # variable
    b.sample_live()  # one round
    b.sample_live()  # another round
    assert b.watch_table.rowCount() == 1 and b.watch.items[0].value is not None  # value shown
    b.setCurrentWidget(b.pins_page)  # open Pins
    b.sample_live()  # read pins
    assert b.pins_view.levels["MOTOR_L_IN2"][1] == 1 and "fake target" in b.pins_view.source  # PA7 high, labelled fake
    pcb_live = {}  # Circuit and PCB pin map listens too
    win.ctx.live_pins.connect(pcb_live.update)  # listen
    b.read_pins()  # again
    assert "MOTOR_L_IN2" in pcb_live  # shared
    b.load_peripherals()  # built-in map
    b.periph_combo.setCurrentText("GPIOA")  # port A
    b.read_registers()  # read
    assert b.regs_tree.topLevelItem(0).text(0) == "MODER" and b.regs_tree.topLevelItem(0).childCount() == 16  # fields shown
    b.disconnect_live()  # stop
    assert b.tcl is None and b.live_btn.text() == "Connect live"  # stopped


def test_motor_panel_arm_ramp_and_stop_all_from_top_bar(bench):  # sliders do nothing until Arm; both STOP ALL buttons work
    win, b = bench  # parts
    b.motor_port.setCurrentText("Fake board (no hardware)")  # pretend board
    b.toggle_motor_link()  # connect
    board = b.bench.transport  # the fake
    assert isinstance(board, FakeMotorBoard)  # fake in use
    b.sliders["left"].setValue(40)  # move a slider while disarmed
    _ticks(b, 20)  # run
    assert board.motors["left"].duty == 0  # nothing moved
    assert b.arm_motors()  # Arm
    b.sliders["left"].setValue(40)  # now it counts
    _ticks(b, 100)  # 2 s
    assert board.motors["left"].duty == 40 and "rpm" in b.readouts["left"].text()  # running with readouts
    assert "FAKE BOARD" in b.motor_plot.title  # labelled as fake
    win.stop_all_btn.click()  # top-bar STOP ALL (visible in every workspace)
    assert board.motors["left"].duty == 0 and not b.bench.armed and b.sliders["left"].value() == 0  # stopped and disarmed
    b.arm_motors()  # arm again
    b.sliders["right"].setValue(-30)  # reverse
    _ticks(b, 100)  # run
    win.pages["firmware"].stop_all_btn.click()  # toolbar STOP ALL
    assert board.motors["right"].duty == 0  # stopped


def test_ros_bridge_and_hil_from_the_panel(bench):  # serial bridge on the in-app bus, then compare the recording
    win, b = bench  # parts
    b.motor_port.setCurrentText("Fake board (no hardware)")  # pretend board
    b.toggle_motor_link()  # connect
    b.cap_spin.setValue(100)  # full range
    for name in ("left", "right"):  # raise limits above start-up current for the test
        b.limits[name].setValue(2000)  # 2 A
    b.toggle_ros()  # start the serial bridge
    b.publish_cmd(0.1, 0.0)  # disarmed: ignored
    assert b.bridge.ignored == 1  # ROS cannot arm motors
    b.arm_motors()  # Arm
    for _ in range(40):  # 0.8 s of teleop
        b.publish_cmd(0.1, 0.0)  # forward
        _ticks(b, 1)  # step
    assert b.bridge.odom.x > 0 and "/odom" in b.ros_status.text()  # moved, status shown
    b.toggle_ros()  # stop link
    b.hil_tau.setValue(0.12)  # fake board's real time constant
    run = b.run_hil()  # compare left motor
    assert run is not None and "R²" in b.hil_result.text() and run.measured.source == "measured (fake board)"  # result shown, honest source
    assert (win.ctx.project.path("runs") / f"hil-{run.id}.json").exists()  # saved with the runs


def test_comms_tab_loopback(bench, qtbot):  # send box, received text, numbers, hex view
    win, b = bench  # parts
    b.comms_port.setCurrentText("loop://")  # loopback
    b.toggle_comms()  # open
    b.comms_send.setText("rpm=120")  # type
    b.send_comms()  # send
    qtbot.waitUntil(lambda: (b._drain_comms() or True) and "rpm=120" in b.comms_text.toPlainText().replace("→ rpm=120", ""), timeout=3000)  # echoed back by the loop
    assert "rpm" in b.comms_plot.series  # number plotted
    b.comms_hex.setChecked(True)  # hex view
    b._drain_comms()  # refresh
    assert "72 70 6D 3D" in b.comms_text.toPlainText()  # "rpm=" in hex
    b.toggle_comms()  # close
    assert b.monitor is None  # closed


def test_board_code_written_once(bench):  # board-side C added to the firmware project without overwriting
    win, b = bench  # parts
    path = b.write_board_code()  # write
    path.write_text("/* mine */")  # user edits it
    b.write_board_code()  # again
    assert path.read_text() == "/* mine */"  # kept
