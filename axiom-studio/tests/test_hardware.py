"""Tests for the real-hardware side with no hardware: probe advice, fake OpenOCD, live watch, registers, motor bench, ROS 2 bridge, HIL comparison."""  # module purpose

import shutil  # tool lookup
import struct  # ELF building
import sys  # python executable for the fake OpenOCD
import time  # waiting

import pytest  # test framework

from axiom.engines import fake_openocd, hil, live_watch, motor_bench, probe, ros_bridge, svd  # modules under test
from axiom.engines.elf_symbols import Symbol, ram_symbols, read_symbols  # ELF reader
from axiom.engines.motor_drive import MotorParams  # motor model
from axiom.engines.openocd import OpenOcd, OpenOcdConfig, OpenOcdError, TclClient  # OpenOCD wrapper

FAKE = fake_openocd.FAKE_EXE  # pretend OpenOCD, in-process
FAKE_SUBPROCESS = [sys.executable, fake_openocd.__file__]  # the same fake as a real separate program (checks the subprocess path)


# ---- probes and OpenOCD advice ------------------------------------------------------

def test_detect_probes_merges_usb_and_com_port():  # one probe seen twice (USB list and COM list) becomes one entry with its COM port
    devs = [probe.UsbDevice(0x0483, 0x374B, "066DFF123"), probe.UsbDevice(0x0483, 0x374B, "066DFF123", "ST-Link VCP", "COM7"),  # Nucleo ST-LINK
            probe.UsbDevice(0x2E8A, 0x000C, "E6614"), probe.UsbDevice(0x046D, 0xC52B, "mouse")]  # Pi debug probe and a mouse
    found = probe.detect_probes(lambda: devs)  # detect
    assert [(p.kind, p.serial, p.com_port) for p in found] == [("ST-LINK", "066DFF123", "COM7"), ("CMSIS-DAP", "E6614", "")]  # two probes, mouse ignored


@pytest.mark.parametrize("scenario,code", [("none", "no_probe"), ("driver", "driver"), ("no_power", "no_power"), ("no_target", "no_target"), ("protected", "protected"), ("verify_fail", "verify_failed")])  # every story
def test_openocd_failures_are_explained(scenario, code, monkeypatch, tmp_path):  # fake OpenOCD fails; the error says why in plain words
    monkeypatch.setenv("AXIOM_FAKE_PROBE", scenario)  # pick the story
    ocd = OpenOcd(OpenOcdConfig("STM32F411CEU6"), FAKE)  # wrapper around the fake
    with pytest.raises(OpenOcdError) as err:  # must fail
        ocd.flash(tmp_path / "fw.elf")  # try to flash
    assert err.value.diagnosis.code == code  # right reason
    assert err.value.diagnosis.advice  # with advice
    if code == "no_probe":  # nothing plugged in
        assert probe.NO_PROBE_FALLBACK in err.value.diagnosis.advice  # points to the virtual board and fake bench


def test_fake_openocd_flash_and_check_succeed(monkeypatch, tmp_path):  # happy path: verified flash and a connection test
    monkeypatch.setenv("AXIOM_FAKE_PROBE", "ok")  # working probe
    ocd = OpenOcd(OpenOcdConfig("STM32F411CEU6", serial="066DFF123", connect_under_reset=True), FAKE)  # wrapper
    assert "Verified OK" in ocd.flash(tmp_path / "fw.elf")  # flash verified
    assert "cortex_m" in ocd.check()  # target listed
    args = ocd.config.check_args("openocd")  # real command line
    assert "adapter serial 066DFF123" in args and "reset_config srst_only srst_nogate connect_assert_srst" in args  # probe chosen, under reset


def test_fake_openocd_as_separate_program(monkeypatch, tmp_path):  # the subprocess path that real OpenOCD uses
    monkeypatch.setenv("AXIOM_FAKE_PROBE", "no_target")  # wiring fault
    with pytest.raises(OpenOcdError) as err:  # must fail
        OpenOcd(OpenOcdConfig("STM32F411CEU6"), FAKE_SUBPROCESS).check()  # run as a program
    assert err.value.diagnosis.code == "no_target"  # explained from stderr
    monkeypatch.setenv("AXIOM_FAKE_PROBE", "ok")  # working
    assert "Verified OK" in OpenOcd(OpenOcdConfig("STM32F411CEU6"), FAKE_SUBPROCESS).flash(tmp_path / "fw.elf")  # verified


def test_unknown_log_still_gives_last_line():  # unrecognised failure falls back honestly
    d = probe.explain_openocd("Info : something\nError: a brand new failure\n")  # odd log
    assert d.code == "unknown" and d.log_line == "Error: a brand new failure"  # last line shown


# ---- live watch through the fake Tcl port ----------------------------------------------

def _tiny_elf(symbols: list[tuple[str, int, int, int]]) -> bytes:  # minimal 32-bit little-endian ELF with a symbol table
    strtab = b"\x00" + b"".join(n.encode() + b"\x00" for n, *_ in symbols)  # names
    syms = b"\x00" * 16  # null symbol
    off = 1  # name offset
    for name, value, size, stt in symbols:  # each symbol
        syms += struct.pack("<IIIBBH", off, value, size, (1 << 4) | stt, 0, 1)  # global, given type, section 1
        off += len(name) + 1  # next name
    shstr = b"\x00.symtab\x00.strtab\x00"  # section names
    body = syms + strtab + shstr  # data after the header
    data_off = 52  # right after the ELF header
    sh_off = data_off + len(body)  # section headers after the data
    hdr = b"\x7fELF" + bytes([1, 1, 1]) + b"\x00" * 9 + struct.pack("<HHIIIIIHHHHHH", 2, 40, 1, 0, 0, sh_off, 0, 52, 0, 0, 40, 4, 3)  # ELF32 header
    sh = struct.pack("<10I", *[0] * 10)  # null section
    sh += struct.pack("<10I", 1, 2, 0, 0, data_off, len(syms), 2, 1, 4, 16)  # .symtab linked to section 2
    sh += struct.pack("<10I", 9, 3, 0, 0, data_off + len(syms), len(strtab), 0, 0, 1, 0)  # .strtab
    sh += struct.pack("<10I", 0, 3, 0, 0, data_off + len(syms) + len(strtab), len(shstr), 0, 0, 1, 0)  # .shstrtab
    return hdr + body + sh  # whole file


def test_elf_symbols_without_toolchain(tmp_path):  # pure-Python reader finds RAM variables, skips functions
    elf = tmp_path / "fw.elf"  # file
    elf.write_bytes(_tiny_elf([("loop_count", 0x20000000, 4, 1), ("speed_left", 0x20000004, 4, 1), ("main", 0x08000100, 40, 2), ("table", 0x08001000, 64, 1)]))  # objects and a function
    syms = read_symbols(elf)  # read
    assert {s.name for s in syms} == {"loop_count", "speed_left", "table"}  # objects only
    assert [s.name for s in ram_symbols(syms)] == ["loop_count", "speed_left"]  # RAM only


@pytest.mark.skipif(not shutil.which("arm-none-eabi-gcc"), reason="Arm GCC not installed here")  # real ELF check
def test_elf_symbols_from_real_build(tmp_path):  # the starter firmware's globals are found
    from axiom.engines import firmware  # builder
    firmware.new_firmware_project(tmp_path, "STM32F411CEU6")  # sources
    ok, log, _ = firmware.FirmwareBuilder(tmp_path, "STM32F411CEU6").build()  # build
    assert ok, log  # builds
    names = {s.name: s for s in ram_symbols(read_symbols(tmp_path / "build" / "firmware.elf"))}  # RAM variables
    assert names["loop_count"].size == 4 and names["speed_left"].address >= 0x20000000  # found with size and RAM address


def test_live_watch_reads_running_target_over_tcl():  # values change while the fake firmware runs; halted target freezes them
    server = fake_openocd.FakeTclServer()  # pretend OpenOCD
    tcl = TclClient(port=server.port)  # real client
    try:  # always close
        watch = live_watch.LiveWatch(tcl)  # watch list
        watch.add_symbol(Symbol("loop_count", 0x20000000, 4))  # variable
        watch.add_address("GPIOA.IDR", 0x40020010)  # register
        first = watch.sample()["loop_count"]  # one read
        time.sleep(0.05)  # firmware keeps running
        second = watch.sample()["loop_count"]  # later read
        assert second > first  # moving while running
        tcl.call("halt")  # halt the target
        a = watch.sample()["loop_count"]  # read
        time.sleep(0.03)  # wait
        assert watch.sample()["loop_count"] == a  # frozen while halted
        watch.add_address("bad", 0x20000010, "float")  # float decode
        tcl.write_memory(0x20000010, struct.pack("<f", 1.5))  # user writes a value
        assert watch.sample()["bad"] == 1.5  # read back
        assert "torn" in live_watch.LIMITS  # honest limits text names the tearing risk
    finally:  # clean up
        tcl.close()  # client
        server.close()  # server


def test_live_watch_export_and_errors(tmp_path):  # a failing address shows its error, others continue; CSV export
    class Reader:  # reader that fails on one address
        def read_memory(self, address, length):  # read
            if address == 0xDEAD:  # bad address
                raise RuntimeError("bus fault")  # fail
            return struct.pack("<i", -5)[:length]  # value
    w = live_watch.LiveWatch(Reader())  # watch
    w.add_address("ok", 0x20000000, "int32")  # good
    bad = w.add_address("bad", 0xDEAD)  # bad
    assert w.sample(now=1.0) == {"ok": -5}  # only good value
    assert bad.error == "bus fault"  # error kept for the view
    assert "ok" in w.export_csv(tmp_path / "w.csv").read_text()  # exported
    with pytest.raises(ValueError):  # unknown type refused
        w.add_address("x", 0, "complex")  # bad type


def test_live_pins_while_running_through_tcl(tmp_path):  # GPIO levels without halting the CPU
    from axiom.core.project import Project  # projects
    from axiom.engines.live_pins import read_pin_states  # pins
    from axiom.workspaces.templates import load_robot_buggy  # RB-1 pin map
    p = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(p)  # pins
    server = fake_openocd.FakeTclServer()  # pretend OpenOCD
    tcl = TclClient(port=server.port)  # client
    try:  # always close
        states = {s.signal: s for s in read_pin_states(p.model, "STM32F411CEU6", tcl.read_word)}  # read
        assert states["MOTOR_L_IN2"].output == 1  # PA7 driven high by the fake firmware
    finally:  # clean up
        tcl.close()  # client
        server.close()  # server


# ---- peripheral registers -----------------------------------------------------------------

def test_builtin_registers_decode():  # GPIO mode fields and timer counter
    periph, source = svd.peripherals_for("STM32F411CEU6")  # built-in set
    assert "built-in" in source  # honest source
    gpioa = next(p for p in periph if p.name == "GPIOA")  # port A
    moder = next(r for r in gpioa.registers if r.name == "MODER")  # mode register
    fields = {n: v for n, v, _ in svd.decode(moder, 0b01 << 12 | 0b10 << 14)}  # PA6 output, PA7 alternate
    assert fields["MODER6"] == 1 and fields["MODER7"] == 2  # decoded
    assert gpioa.address_of("IDR") == 0x40020010  # address
    assert next(p for p in periph if p.name == "TIM3").address_of("CNT") == 0x40000424  # timer counter


def test_svd_file_parse_with_derived_peripheral(tmp_path):  # vendor SVD format, derivedFrom and bitRange
    (tmp_path / "chip.svd").write_text("""<device><peripherals>
<peripheral><name>GPIOA</name><baseAddress>0x40020000</baseAddress><registers>
<register><name>ODR</name><addressOffset>0x14</addressOffset><size>32</size><fields>
<field><name>ODR0</name><bitOffset>0</bitOffset><bitWidth>1</bitWidth></field>
<field><name>HIGH</name><bitRange>[15:8]</bitRange></field></fields></register></registers></peripheral>
<peripheral derivedFrom="GPIOA"><name>GPIOB</name><baseAddress>0x40020400</baseAddress></peripheral>
</peripherals></device>""")  # small SVD
    periph, source = svd.peripherals_for("LPC55S69", tmp_path)  # file wins over built-in
    assert source == "SVD file chip.svd"  # from the file
    gpiob = next(p for p in periph if p.name == "GPIOB")  # derived port
    assert gpiob.address_of("ODR") == 0x40020414  # parent's registers at its own base
    assert dict((n, v) for n, v, _ in svd.decode(gpiob.registers[0], 0xAB01)) == {"ODR0": 1, "HIGH": 0xAB}  # fields


# ---- motor bench on the fake board -------------------------------------------------------

def _run(bench, seconds, dt=0.02):  # advance the bench (and fake board) for a while
    for _ in range(int(seconds / dt)):  # steps
        bench.tick(dt)  # one tick


def test_motor_bench_needs_arm_and_ramps():  # nothing moves before Arm; output ramps at the set rate
    bench = motor_bench.MotorBench(ramp_pct_per_s=50, max_duty=60)  # gentle defaults
    board = motor_bench.FakeMotorBoard()  # pretend board
    with pytest.raises(RuntimeError):  # not connected
        bench.arm()  # refused
    bench.connect(board)  # connect
    with pytest.raises(RuntimeError):  # not armed
        bench.set_target("left", 40)  # refused
    bench.arm()  # user presses Arm
    assert "L left 800" in board.received  # board-side limit sent
    assert bench.set_target("left", 90) == 60  # clamped to the cap
    _run(bench, 0.5)  # half a second
    assert 20 <= bench.channels["left"].output <= 30  # 50 %/s ramp: about 25 % after 0.5 s
    _run(bench, 1.5)  # settle
    assert bench.channels["left"].output == 60 and board.motors["left"].duty == 60  # reached the target on the board
    assert bench.channels["left"].rpm > 150  # telemetry flowing (60 % of 300 rpm = 180)


def test_stop_all_works_in_every_state():  # immediate, no ramp, disarms; also when disconnected
    bench = motor_bench.MotorBench(ramp_pct_per_s=200)  # fast ramp
    board = motor_bench.FakeMotorBoard()  # pretend board
    bench.connect(board)  # connect
    bench.arm()  # arm
    bench.set_target("right", -50)  # reverse
    _run(bench, 0.6)  # run
    assert board.motors["right"].duty == -50  # moving
    bench.stop_all()  # STOP ALL
    bench.tick(0.001)  # board handles it in one tick
    assert board.motors["right"].duty == 0 and bench.channels["right"].output == 0 and not bench.armed  # stopped at once
    with pytest.raises(RuntimeError):  # must re-arm
        bench.set_target("right", 10)  # refused
    motor_bench.MotorBench().stop_all()  # disconnected: still safe to press


def test_overcurrent_trips_and_latches():  # jammed wheel: host-side limit trips, fault stays until cleared
    bench = motor_bench.MotorBench(ramp_pct_per_s=200, max_duty=100, limit_ma=500)  # strict limit
    board = motor_bench.FakeMotorBoard()  # pretend board
    board.motors["left"].stalled = True  # jam the wheel: current rises to supply/R
    bench.connect(board)  # connect
    bench.arm()  # arm
    bench.set_target("left", 80)  # drive into the jam
    _run(bench, 1.0)  # run
    assert bench.fault and "left" in bench.fault  # tripped (host side or board side)
    assert board.motors["left"].duty == 0 and not bench.armed  # stopped
    with pytest.raises(RuntimeError):  # fault latched
        bench.arm()  # refused
    bench.clear_fault()  # user acknowledges
    bench.arm()  # allowed again


def test_board_watchdog_stops_when_pc_goes_quiet():  # PC freezes: board stops the motors by itself
    bench = motor_bench.MotorBench(ramp_pct_per_s=200)  # bench
    board = motor_bench.FakeMotorBoard()  # pretend board
    bench.connect(board)  # connect
    bench.arm()  # arm
    bench.set_target("left", 40)  # run
    _run(bench, 0.5)  # moving
    assert board.motors["left"].duty == 40  # on
    board.advance(1.0)  # one second with no lines from the PC
    assert board.motors["left"].duty == 0  # watchdog stopped it
    bench.tick(0.02)  # PC reads the fault report
    assert "watchdog" in bench.fault  # latched on the PC too


def test_board_snippet_has_safety_parts():  # generated C has STOP first, watchdog and limit
    c = motor_bench.board_snippet()  # code
    assert "AXIOM_WATCHDOG_MS" in c and "overcurrent" in c and "line[0] == 'S'" in c  # parts present
    assert all(line.rstrip().endswith("*/") for line in c.splitlines() if line.strip())  # every line commented


@pytest.mark.skipif(not shutil.which("gcc"), reason="no host C compiler")  # compile check
def test_board_snippet_compiles(tmp_path):  # the generated C is valid C (host compiler, syntax only)
    import subprocess  # run gcc
    src = tmp_path / "axiom_motor.c"  # file
    src.write_text(motor_bench.board_snippet())  # write
    proc = subprocess.run(["gcc", "-std=c99", "-Wall", "-fsyntax-only", str(src)], capture_output=True, text=True)  # compile
    assert proc.returncode == 0, proc.stderr  # no errors


# ---- ROS 2 bridge -------------------------------------------------------------------------

def test_kinematics_and_odometry():  # straight line and turning on the spot
    g = ros_bridge.DriveGeometry()  # RB-1 defaults
    assert ros_bridge.twist_to_wheels(0.2, 0.0, g) == (0.2, 0.2)  # straight
    left, right = ros_bridge.twist_to_wheels(0.0, 1.0, g)  # spin left
    assert left == pytest.approx(-0.06) and right == pytest.approx(0.06)  # opposite wheels
    odo = ros_bridge.Odometry(g)  # pose
    odo.update(0, 0, 0.1)  # reference
    odo.update(1400, 1400, 1.0)  # one revolution each
    assert odo.x == pytest.approx(2 * 3.14159265 * 0.0215, rel=1e-4) and abs(odo.y) < 1e-9  # one wheel circumference forward
    odo.update(1400 - 700, 1400 + 700, 1.0)  # half a revolution opposite
    assert odo.theta == pytest.approx((2 * 3.14159265 * 0.0215) / 0.12, rel=1e-4)  # turned left by arc/track


def test_geometry_from_rb1_model(tmp_path):  # wheel radius and track come from the robot model
    from axiom.core.project import Project  # projects
    from axiom.workspaces.templates import load_robot_buggy  # template
    p = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(p)  # model
    g = ros_bridge.geometry_from_model(p.model)  # read
    assert g.wheel_radius_m == pytest.approx(0.0215) and g.track_m == pytest.approx(0.12)  # RB-1 numbers


def test_serial_bridge_cmd_vel_drives_fake_board():  # cmd_vel -> motors -> ticks -> odom, and ROS cannot arm the motors
    bench = motor_bench.MotorBench(ramp_pct_per_s=200, max_duty=100)  # bench
    board = motor_bench.FakeMotorBoard()  # pretend board
    bench.connect(board)  # connect
    bus = ros_bridge.FakeRosBus()  # no ROS 2 needed
    bridge = ros_bridge.SerialRosBridge(bench, bus)  # bridge
    bus.publish("/cmd_vel", {"linear_x": 0.2, "angular_z": 0.0})  # command while disarmed
    assert bridge.ignored == 1 and bench.channels["left"].target == 0  # ignored
    bench.arm()  # user arms
    for _ in range(50):  # one second at 20 ms
        bus.publish("/cmd_vel", {"linear_x": 0.2, "angular_z": 0.0})  # teleop keeps sending
        bench.tick(0.02)  # motors
        bridge.tick(0.02)  # topics
    assert bus.last["/rb1/wheel_ticks"]["data"][0] > 0  # ticks published
    assert bus.last["/odom"]["x"] > 0.05 and abs(bus.last["/odom"]["y"]) < 0.01  # moved forward in a straight line
    for _ in range(50):  # one second with no cmd_vel
        bench.tick(0.02)  # motors
        bridge.tick(0.02)  # topics
    assert bench.channels["left"].target == 0  # timed out to zero


def test_micro_ros_agent_command():  # agent command line for the board's COM port
    cmd = ros_bridge.micro_ros_agent_command("COM5", 115200)  # build
    assert cmd[-5:] == ["serial", "--dev", "COM5", "-b", "115200"]  # serial transport on that port


# ---- hardware-in-the-loop comparison --------------------------------------------------------

def test_hil_compare_identical_and_lagged():  # same curve passes; a late copy shows its lag
    t = [i * 0.01 for i in range(200)]  # 2 s
    y = [100 * (1 - 2.718281828 ** (-ti / 0.1)) for ti in t]  # step response
    same = hil.compare(hil.Series("m", t, y), hil.Series("s", t, y), tolerance=1.0)  # identical
    assert same.within and same.rmse < 1e-9 and same.r2 == pytest.approx(1.0)  # perfect
    late = [100 * (1 - 2.718281828 ** (-max(0, ti - 0.05) / 0.1)) for ti in t]  # 50 ms late
    res = hil.compare(hil.Series("m", t, late), hil.Series("s", t, y), tolerance=1.0)  # compare
    assert res.lag_s == pytest.approx(0.05, abs=0.011) and not res.within  # lag found, outside tolerance
    assert "not a validation" in res.disclaimer  # honest label


def test_hil_motor_run_against_fake_board(tmp_path):  # record a step on the fake board, compare with the model, save the run
    bench = motor_bench.MotorBench(ramp_pct_per_s=1000, max_duty=100, limit_ma=2000)  # near-step ramp; limit above the 1.2 A start-up current
    board = motor_bench.FakeMotorBoard()  # pretend board (time constant 0.12 s)
    bench.connect(board)  # connect
    bench.arm()  # arm
    bench.set_target("left", 50)  # step
    _run(bench, 1.5)  # record
    good = hil.motor_step_run(bench.channels["left"].history, MotorParams("left", 300, 0.12), 10.0, "measured (fake board)")  # right model
    assert good.result.within and good.result.final_measured == pytest.approx(150, rel=0.05)  # agrees
    off = hil.motor_step_run(bench.channels["left"].history, MotorParams("left", 300, 0.40), 3.0, "measured (fake board)")  # slow model
    assert not off.result.within and off.suggested_time_constant_s == pytest.approx(0.12, abs=0.06)  # suggests the measured value
    assert any("update the motor model" in n for n in off.notes)  # suggestion, not auto-applied
    assert off.save(tmp_path / "runs").exists()  # saved
