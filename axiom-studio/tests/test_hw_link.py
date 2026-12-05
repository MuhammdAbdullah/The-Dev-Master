"""Hardware link: I/O mapping, HIL with an emulated PLC, link loss and safe state, Monitor never writes, real protocols on localhost, real OpenPLC as the HIL PLC."""  # module purpose

import socket  # free ports, local OpenPLC check
import threading  # emulated PLC polling over TCP
import time  # waits
import urllib.parse  # address parsing

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.engines import hw_link, modbus  # module under test, Modbus
from axiom.engines.plc_runtime import PlcRuntime  # Axiom PLC runtime used as an emulated external PLC
from axiom.workspaces.factory_cell import load_factory_cell, session_for  # FC-1


@pytest.fixture  # FC-1 project session
def sess(tmp_path):  # session
    project = Project.create(tmp_path / "fc1", "FC-1")  # project
    load_factory_cell(project)  # template (scene, PLC, wiring)
    s = session_for(project)  # session
    yield s  # test
    s.stop_all()  # clean up


def _free_port() -> int:  # a free localhost port
    with socket.socket() as so:  # socket
        so.bind(("127.0.0.1", 0))  # any port
        return so.getsockname()[1]  # number


class EmulatedPlc:  # an Axiom PLC runtime that behaves like an external PLC reading and writing a device memory
    def __init__(self, project, io_map: hw_link.IoMap) -> None:  # set up
        self.rt = PlcRuntime(project)  # its own runtime (the "real" PLC)
        assert self.rt.start().ok  # RUN
        self.map = io_map  # where its I/O lives on the device

    def scan_memory(self, mem: dict) -> None:  # FakeDriver logic: device memory in, scans, device memory out
        for p in self.map.sensors():  # inputs
            self.rt.set_input(p.plc_address, mem.get(p.address, p.safe_value()))  # input image
        self.rt.run_for(20)  # 20 ms of scans per exchange
        for p in self.map.actuators():  # outputs
            mem[p.address] = self.rt.get_output(p.plc_address)  # output image


def test_io_map_comes_from_scene_plc_tags_and_drawing(sess):  # one row per scene tag, linked to the electrical drawing
    m = sess.link.io_map  # default map (Modbus server)
    assert m.protocol == "modbus_server"  # default protocol
    pe = m.point("PE_In")  # infeed eye
    assert pe.direction == "sensor" and pe.address == "DI 0" and pe.plc_address == "%IX0.3"  # remote I/O address and PLC address
    assert "-B1:4" in pe.wiring and "-A1:I" in pe.wiring and "wire" in pe.wiring  # electrical drawing reference
    en = m.point("MOTOR_EN")  # motor enable
    assert en.direction == "actuator" and en.address.startswith("CO ") and "-A3" in en.wiring  # coil, drawn to the driver
    assert m.point("SPEED_REF").address == "HR 0" and m.point("Box_Grams").address.startswith("IR ")  # words
    s7 = sess.default_io_map("s7")  # Siemens suggestion
    assert s7.point("PE_In").address == "M100.0" and s7.point("MOTOR_EN").address == "Q0.0"  # markers in, outputs as programmed
    sess.save_io_map()  # saved
    again = hw_link.IoMap.load(sess.project.path(hw_link.IO_MAP_FILE))  # read back
    assert [p.tag for p in again.points] == [p.tag for p in m.points]  # same rows


def test_hil_with_emulated_plc_sorts_boxes(sess):  # the real-PLC role played by a second runtime behind a fake device
    m = sess.default_io_map("fake")  # device addresses = tag names
    plc = EmulatedPlc(sess.plc, m)  # external PLC
    fake = hw_link.FakeDriver(plc.scan_memory)  # device memory + the PLC's program
    sess.link = hw_link.HardwareLink(hw_link.Endpoint("fake"), m, driver=fake)  # link with the fake device
    sess.link.connect("hil")  # HIL
    assert sess.start_cosim().ok and isinstance(sess.cosim, hw_link.LinkCoSim)  # scene driven by the link
    sess.scene.parts["Feeder"].max_boxes = 6  # short batch
    sc = sess.scene  # scene
    sc.parts["Start_PB"].pressed = True  # operator presses start
    sess.cosim.run(0.2)  # hold
    sc.parts["Start_PB"].pressed = False  # release
    sess.cosim.run(45)  # 45 simulated seconds
    assert sc.emitted == 6 and sc.dropped == 0 and not sc.boxes  # all boxes handled
    assert set(sc.collected["Reject"]) == {"metal"} and set(sc.collected["Out"]) == {"plastic"}  # sorted by the external PLC
    assert plc.rt.read("Count_In") == 6  # the external PLC counted them
    assert sess.link.cycles > 1000 and sess.link.errors == 0  # exchanges ran


def test_link_loss_goes_to_safe_state_and_recovers(sess):  # cable pulled mid-run
    m = sess.default_io_map("fake")  # map
    plc = EmulatedPlc(sess.plc, m)  # external PLC
    fake = hw_link.FakeDriver(plc.scan_memory)  # device
    link = sess.link = hw_link.HardwareLink(hw_link.Endpoint("fake"), m, driver=fake)  # link
    link.retry_s = 0.0  # retry at once in the test
    link.connect("hil")  # HIL
    assert sess.start_cosim().ok  # running
    sess.scene.parts["Start_PB"].pressed = True  # start
    sess.cosim.run(0.2)  # hold
    sess.scene.parts["Start_PB"].pressed = False  # release
    sess.cosim.run(3)  # belt running
    assert sess.scene.tags["MOTOR_EN"] is True  # PLC runs the belt
    fake.fail()  # cable pulled
    sess.cosim.run(0.5)  # a few cycles
    assert link.state == "lost" and "LINK LOST" in link.message  # detected
    assert sess.scene.tags["MOTOR_EN"] is False and sess.scene.tags["PU_Extend"] is False  # actuators safe
    assert sess.scene.parts["CV1"].v == 0  # belt stopped
    fake.fail(False)  # cable back
    sess.cosim.run(0.5)  # retry
    assert link.state == "connected" and "restored" in link.message  # recovered


def test_disconnect_sends_safe_sensor_values(sess):  # E-stop chain reads open after Disconnect
    m = sess.default_io_map("fake")  # map
    fake = hw_link.FakeDriver()  # device
    link = hw_link.HardwareLink(hw_link.Endpoint("fake"), m, driver=fake)  # link
    link.connect("hil")  # HIL
    link.exchange({"EStop": True, "Stop_PB": True, "PE_In": True})  # healthy chain sent
    assert fake.values["EStop"] is True  # on the device
    link.disconnect()  # Disconnect
    assert fake.values["EStop"] is False and fake.values["PE_In"] is False  # safe values sent first
    assert link.state == "disconnected" and link.mode == "sim" and not fake.connected  # closed


def test_monitor_mode_never_writes(sess):  # read a real machine only
    m = sess.default_io_map("fake")  # map
    fake = hw_link.FakeDriver()  # device
    fake.values.update({"MOTOR_EN": True, "SPEED_REF": 800, "Lamp_Green": True, "PE_In": True})  # the machine is running
    link = sess.link = hw_link.HardwareLink(hw_link.Endpoint("fake"), m, driver=fake)  # link
    link.connect("monitor")  # Monitor
    assert sess.start_cosim().ok  # scene follows the machine
    sess.cosim.run(1.0)  # one second
    assert fake.writes == 0  # nothing written, ever
    assert sess.scene.tags["MOTOR_EN"] is True and sess.scene.parts["CV1"].v > 0  # real outputs move the 3D twin
    assert link.values["PE_In"] is True  # real sensor value shown
    with pytest.raises(hw_link.LinkError, match="never writes"):  # explicit refusal
        link.driver.write([(m.point("MOTOR_EN"), False)])  # try to write
    link.disconnect()  # done
    assert fake.writes == 0  # still nothing (Monitor sends no safe values either)


def test_connection_test_reports_plainly(sess):  # Test connection button
    fake = hw_link.FakeDriver()  # device
    ok = hw_link.HardwareLink(hw_link.Endpoint("fake"), sess.default_io_map("fake"), driver=fake).test()  # works
    assert ok.ok and "read" in ok.message and ok.latency_ms >= 0 and fake.writes == 0  # read only
    port = _free_port()  # nothing listening
    bad = hw_link.HardwareLink(hw_link.Endpoint("modbus_tcp", port=port, timeout_s=0.5), sess.default_io_map("modbus_tcp")).test()  # refused
    assert not bad.ok and "Cannot reach" in bad.message  # plain message


def test_modbus_server_mode_with_a_plc_polling_over_tcp(sess):  # Axiom as remote I/O, a client polls it, then stops
    m = sess.default_io_map("modbus_server")  # map
    port = _free_port()  # port
    link = hw_link.HardwareLink(hw_link.Endpoint("modbus_server", "127.0.0.1", port, timeout_s=0.3), m)  # link
    link.connect("hil")  # serve
    stop = threading.Event()  # stops the polling "PLC"
    seen = {}  # what the PLC read

    def plc_poll() -> None:  # a Modbus client like a PLC's MB_CLIENT block
        c = modbus.ModbusTcpClient("127.0.0.1", port).connect()  # connect
        try:  # always close
            while not stop.is_set():  # poll
                seen["di"] = c.read_discrete(0, 11)  # sensors
                c.write_coil(1, True)  # MOTOR_EN on (coil 1 in this map)
                c.write_register(0, 640)  # SPEED_REF
                time.sleep(0.02)  # 20 ms cycle
        finally:  # close
            c.close()  # close

    t = threading.Thread(target=plc_poll, daemon=True)  # PLC thread
    t.start()  # go
    try:  # always stop
        time.sleep(0.2)  # first polls
        res = link.test()  # sees the polling
        assert res.ok and "polling" in res.message  # PLC detected
        got = {}  # last actuator values
        for _ in range(10):  # a few exchanges
            got = link.exchange({"PE_In": True, "EStop": True})  # sensors out, actuators in
            time.sleep(0.03)  # cycle
        assert got["MOTOR_EN"] is True and got["SPEED_REF"] == 640  # PLC outputs arrived
        assert seen["di"][m.point("PE_In").address and int(m.point("PE_In").address.split()[1])] is True  # PLC saw the sensor
        stop.set()  # PLC stops polling (cable pulled)
        t.join(1)  # wait
        time.sleep(0.5)  # longer than the timeout
        got = link.exchange({"PE_In": True})  # next exchange
        assert link.state == "lost" and got["MOTOR_EN"] is False and got["SPEED_REF"] == 0  # safe values
    finally:  # clean up
        stop.set()  # stop
        link.disconnect()  # close the server


def test_modbus_tcp_and_rtu_client_drivers(sess):  # Axiom polls Modbus devices
    store = modbus.DataStore()  # device tables
    srv = modbus.ModbusTcpServer(store, "127.0.0.1", 0).start()  # device on TCP
    try:  # always stop
        m = sess.default_io_map("modbus_tcp")  # map
        link = hw_link.HardwareLink(hw_link.Endpoint("modbus_tcp", "127.0.0.1", srv.port), m)  # link
        link.connect("hil")  # HIL
        store.coils[100 + 1] = True  # device's MOTOR_EN read-back coil (actuator 1 -> CO 101)
        got = link.exchange({"PE_In": True})  # exchange
        assert store.coils[0] is True  # PE_In written to coil 0
        assert got[[p.tag for p in m.actuators() if p.address == "CO 101"][0]] is True  # read back
        link.disconnect()  # close
    finally:  # clean up
        srv.stop()  # stop
    bus = modbus.RtuBus()  # simulated RS-485
    dev = modbus.DataStore(512)  # slave tables
    bus.attach(3, dev)  # unit 3
    drv = hw_link.ModbusClientDriver(modbus.RtuMaster(bus, 3))  # RTU master driver
    pt = hw_link.IoPoint("X", "sensor", "INT", "HR 120")  # one register
    drv.write([(pt, -5)])  # signed value
    assert dev.holding[120] == 65531 and drv.read([pt]) == {"X": -5}  # RTU frames with CRC both ways


def test_opcua_monitor_against_a_real_opcua_server(sess):  # asyncua server on localhost
    pytest.importorskip("asyncua")  # optional extra
    from axiom.engines import opcua  # Axiom's OPC UA server
    port = _free_port()  # port
    nodes = opcua.address_space("PLC_FC1", sess.plc.tags)  # FC-1 tags
    srv = opcua.OpcUaServer("PLC_FC1", nodes, f"opc.tcp://127.0.0.1:{port}/axiom/").start()  # the "machine"
    try:  # always stop
        srv.publish({"MOTOR_EN": True, "SPEED_REF": 777})  # machine values
        m = sess.default_io_map("opcua")  # map
        for p in m.points:  # node ids of this server
            p.address = f"ns=2;s=PLC_FC1.{p.tag}"  # node id
        link = hw_link.HardwareLink(hw_link.Endpoint("opcua", url=f"opc.tcp://127.0.0.1:{port}/axiom/"), m)  # link
        link.connect("monitor")  # Monitor
        got = link.poll()  # read
        assert got["MOTOR_EN"] is True and got["SPEED_REF"] == 777  # real protocol values
        link.disconnect()  # close
    finally:  # clean up
        srv.stop()  # stop


def test_s7_driver_against_a_snap7_server(sess):  # Siemens protocol on localhost
    snap7 = pytest.importorskip("snap7")  # optional extra
    import ctypes  # server memory
    from snap7.type import SrvArea  # areas
    port = _free_port()  # port
    srv = snap7.server.Server()  # server
    mk = (ctypes.c_uint8 * 256)()  # M area
    pa = (ctypes.c_uint8 * 64)()  # Q area
    srv.register_area(SrvArea.MK, 0, mk)  # markers
    srv.register_area(SrvArea.PA, 0, pa)  # outputs
    srv.start(tcp_port=port)  # listen
    try:  # always stop
        m = sess.default_io_map("s7")  # map
        link = hw_link.HardwareLink(hw_link.Endpoint("s7", "127.0.0.1", port, rack=0, slot=1), m)  # link
        link.connect("hil")  # HIL
        from axiom.engines.plc_drivers import SiemensS7  # second client plays the PLC program
        plc = SiemensS7("127.0.0.1", 0, 1, port)  # PLC side
        plc.connect()  # open
        plc.write("Q0.0", True)  # PLC sets Q0.0 (MOTOR_EN)
        got = link.exchange({"PE_In": True})  # exchange
        assert plc.read("M100.0") is True and got["MOTOR_EN"] is True  # M100.0 written, Q0.0 read
        plc.close()  # close
        link.disconnect()  # close
    finally:  # clean up
        srv.stop()  # stop
        srv.destroy()  # free


def test_openplc_hil_program_remap(sess):  # addresses move to OpenPLC's slave-device area
    m = sess.default_io_map("modbus_server")  # map
    prog = hw_link.remap_for_openplc_hil(sess.plc, m)  # copy
    tags = {t.name: t.address for t in prog.tags}  # new addresses
    assert tags["PE_In"] == "%IX100.0" and tags["MOTOR_EN"].startswith("%QX100.") and tags["SPEED_REF"] == "%QW100"  # slave area
    assert {t.name: t.address for t in sess.plc.tags}["PE_In"] == "%IX0.3"  # original untouched
    assert hw_link.io_sizes(m)["DI"] == len([p for p in m.sensors() if p.type == "BOOL"])  # poll sizes


def _local_openplc() -> str | None:  # a real OpenPLC runtime on this machine
    import os  # environment
    url = os.environ.get("AXIOM_OPENPLC_URL", "http://127.0.0.1:8080")  # address
    u = urllib.parse.urlparse(url)  # parts
    if u.hostname not in ("127.0.0.1", "localhost"):  # the runtime must reach Axiom's port on this PC
        return None  # skip
    try:  # listening?
        with socket.create_connection((u.hostname, u.port or 80), timeout=0.5):  # connect
            return url  # yes
    except OSError:  # no
        return None  # skip


@pytest.mark.skipif(_local_openplc() is None, reason="No OpenPLC runtime on this machine (set AXIOM_OPENPLC_URL)")  # real runtime only
def test_real_openplc_runtime_controls_the_simulated_factory(sess):  # HIL with a real soft PLC polling Axiom's remote I/O
    from axiom.engines.openplc_client import OpenPlcClient  # download client
    port = _free_port()  # Axiom's remote I/O port
    m = sess.default_io_map("modbus_server")  # map
    sess.link = hw_link.HardwareLink(hw_link.Endpoint("modbus_server", "127.0.0.1", port, timeout_s=2.0), m)  # link
    sz = hw_link.io_sizes(m)  # table sizes
    client = OpenPlcClient(_local_openplc())  # runtime
    client.login()  # session
    for dev_id, _name in client.slave_devices():  # only our device, so the %IX100 area lines up
        client.delete_slave_device(dev_id)  # remove
    client.add_tcp_slave_device("Axiom remote IO (test)", "127.0.0.1", port, sz["DI"], sz["CO"], sz["IR"], sz["HR"])  # OpenPLC polls Axiom
    sess.link.connect("hil")  # serve
    try:  # always clean up
        r = client.download(hw_link.remap_for_openplc_hil(sess.plc, m).iec_text(), "FC-1 HIL (Axiom test)", wait_s=300)  # real download
        assert r.ok, r.log  # running
        assert sess.start_cosim().ok  # scene driven by the real PLC
        sc = sess.scene  # scene

        def run(seconds: float) -> None:  # real time: the real PLC cannot go faster
            end = time.time() + seconds  # deadline
            while time.time() < end:  # loop
                sess.pacer.pump()  # due ticks
                time.sleep(0.002)  # yield

        run(3.0)  # OpenPLC starts polling
        sc.parts["Start_PB"].pressed = True  # start
        run(1.0)  # hold (OpenPLC polls every 100 ms)
        sc.parts["Start_PB"].pressed = False  # release
        run(30.0)  # half a minute
        assert sess.link.state == "connected" and sess.link.errors == 0  # healthy link
        assert sc.tags.get("MOTOR_EN") is True and sc.tags.get("SPEED_REF") == 800  # real PLC outputs
        assert sc.collected.get("Reject", {}).get("metal", 0) >= 1 and set(sc.collected.get("Reject", {})) == {"metal"}  # metal rejected by the real PLC
        assert set(sc.collected.get("Out", {})) <= {"plastic"}  # only plastic delivered
    finally:  # clean up
        sess.link.disconnect()  # safe values, close
        client.stop()  # stop the runtime's program
        for dev_id, _name in client.slave_devices():  # remove our device
            client.delete_slave_device(dev_id)  # delete


# ---- Hardware Link workspace (headless Qt) ------------------------------------

@pytest.fixture  # main window on an FC-1 project
def window(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    project = Project.create(tmp_path / "proj", "FC-1 HW")  # project
    load_factory_cell(project)  # FC-1 scene, PLC and drawing
    win = MainWindow(AppContext(project, Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    yield win  # test
    session_for(project).stop_all()  # stop servers, PLC and link


def test_hardware_link_workspace_hil_with_fake_device(window):  # the whole panel without real hardware
    window.open_workspace("hwlink")  # Hardware link
    ws = window.pages["hwlink"]  # page
    assert type(ws).__module__ == "axiom.workspaces.hardware_link"  # real workspace
    ws.set_protocol("fake")  # built-in fake device
    assert ws.table.rowCount() == len(ws.link.io_map.points) > 10  # one row per FC-1 signal
    estop = ws.link.io_map.point("EStop")  # E-stop row
    assert estop.wiring and estop.plc_address == "%IX0.2"  # linked to the drawing and the PLC tag
    assert not ws.rows["host"][1].isVisibleTo(ws) or ws.form.isRowVisible(ws.host) is False  # host hidden for the fake
    assert ws.test_connection().ok  # read-only test
    assert ws.badge.button.isEnabled() is False  # nothing to disconnect yet (but the button is always shown)
    ws.mode_buttons["hil"].setChecked(True)  # HIL
    assert ws.connect_link()  # connect
    assert ws.link.state == "connected" and ws.badge.button.isEnabled()  # linked, Disconnect live
    assert "CONNECTED" in ws.banner.text() and "Hardware-in-the-loop" in ws.banner.text()  # banner says it in words
    assert not ws.connect_btn.isEnabled() and not ws.mode_buttons["monitor"].isEnabled()  # one link, fixed mode
    window.open_workspace("factory")  # factory scene
    fac = window.pages["factory"]  # page
    assert fac.link_badge.button.isEnabled() and "Hardware-in-the-loop" in fac.link_badge.label.text()  # same link shown there
    window.open_workspace("plc")  # PLC
    plc = window.pages["plc"]  # page
    plc.bottom.setCurrentIndex(1)  # Hardware I/O tab
    assert plc.io_table.rowCount() == ws.table.rowCount()  # same mapping
    plc.link_badge.button.click()  # Disconnect from the PLC toolbar
    assert ws.link.state == "disconnected" and ws.link.mode == "sim"  # back to simulation everywhere
    assert not fac.link_badge.button.isEnabled()  # factory badge followed


def test_hardware_link_edits_are_saved(window):  # device address and safe value edits survive a reload
    window.open_workspace("hwlink")  # Hardware link
    ws = window.pages["hwlink"]  # page
    ws.set_protocol("modbus_tcp")  # Modbus TCP client
    assert ws.form.isRowVisible(ws.host) and not ws.form.isRowVisible(ws.url)  # only the fields Modbus needs
    row = next(i for i, p in enumerate(ws.link.io_map.points) if p.tag == "EStop")  # E-stop row
    ws.table.item(row, 4).setText("DI 40")  # new device address
    ws.host.setText("192.168.0.50")  # PLC address
    ws.save()  # save
    sess = session_for(window.ctx.project)  # session
    sess.reload()  # read back from disk
    assert sess.link.endpoint.host == "192.168.0.50" and sess.link.io_map.point("EStop").address == "DI 40"  # kept


def test_hardware_link_connect_failure_is_reported(window):  # nothing listening: clear message, still simulation
    window.open_workspace("hwlink")  # Hardware link
    ws = window.pages["hwlink"]  # page
    ws.set_protocol("modbus_tcp")  # client
    ws.host.setText("127.0.0.1")  # local
    ws.port.setValue(_free_port())  # nobody there
    ws.timeout.setValue(0.3)  # quick
    assert not ws.test_connection().ok  # test fails
    ws.mode_buttons["monitor"].setChecked(True)  # Monitor
    assert not ws.connect_link()  # connect fails
    assert ws.link.mode == "sim" and "FAILED" in ws.result.text()  # stays in simulation, says why


def test_electrical_plc_io_tab_shows_mapping(window):  # EPLAN-style PLC overview
    window.open_workspace("wiring")  # electrical
    el = window.pages["wiring"]  # page
    idx = next(i for i in range(el.tabs.count()) if el.tabs.tabText(i) == "PLC I/O")  # tab
    el.tabs.setCurrentIndex(idx)  # open
    assert el.io_table is not None and el.io_table.rowCount() > 10  # rows
    tags = [el.io_table.item(r, 1).text() for r in range(el.io_table.rowCount())]  # tag column
    r = tags.index("EStop")  # E-stop
    assert el.io_table.item(r, 6).text()  # electrical reference shown


def test_factory_transport_buttons(window):  # Factory I/O-style play, pause, stop
    window.open_workspace("factory")  # factory scene
    fac = window.pages["factory"]  # page
    fac.play_btn.click()  # ▶
    assert fac.running and fac.timer.isActive() and "PLC simulator" in fac.note.text()  # running on the simulator
    fac.pause_btn.click()  # ⏸
    assert fac.paused and not fac.timer.isActive() and fac.session.cosim is not None  # held, not stopped
    fac.play_btn.click()  # ▶ again
    assert not fac.paused and fac.timer.isActive()  # carries on
    fac.stop_btn.click()  # ■
    assert not fac.running and fac.edit_btn.isChecked() and fac.session.cosim is None  # back to Edit


def test_factory_runs_from_real_hardware_in_hil(window):  # Hardware link HIL drives the Factory scene play button
    window.open_workspace("hwlink")  # Hardware link
    ws = window.pages["hwlink"]  # page
    ws.set_protocol("fake")  # fake device
    ws.link.driver, ws.link._injected = hw_link.FakeDriver(), True  # keep a handle on the device
    ws.link.driver.values.update({"MOTOR_EN": True, "SPEED_REF": 800})  # the "real PLC" runs the belt
    ws.mode_buttons["hil"].setChecked(True)  # HIL
    assert ws.connect_link()  # linked
    window.open_workspace("factory")  # factory scene
    fac = window.pages["factory"]  # page
    fac.play_btn.click()  # ▶
    assert "real hardware (HIL)" in fac.note.text()  # says who is in charge
    fac.advance(1.0)  # one second
    assert fac.session.scene.parts["CV1"].v > 0 and ws.link.driver.writes > 0  # belt runs, sensors sent
    fac.stop_btn.click()  # ■
