"""Tests for firmware: GDB/MI parser, pin header, Arm GCC build, OpenOCD commands and a real debug session on a virtual board."""  # module purpose

import shutil  # tool lookup
import socket  # fake Tcl server
import threading  # fake Tcl server thread

import sys  # platform check
import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.engines import firmware, gdbmi, openocd  # modules under test
from axiom.engines.discovery import find_engine  # tool lookup
from axiom.workspaces.templates import load_robot_buggy  # RB-1 data

HAVE_GCC = bool(find_engine("gcc"))  # Arm GCC installed here
HAVE_DEBUG = HAVE_GCC and bool(find_engine("gdb")) and bool(shutil.which("qemu-system-arm"))  # full debug chain installed


def test_mi_result_and_stopped():  # typical GDB/MI lines
    rec = gdbmi.parse_line('12^done,bkpt={number="1",type="breakpoint",func="main",file="main.c",line="14"}')  # breakpoint result
    assert rec.kind == "result" and rec.token == 12 and rec.cls == "done"  # header parsed
    assert rec.payload["bkpt"]["func"] == "main" and rec.payload["bkpt"]["line"] == "14"  # tuple parsed
    stop = gdbmi.parse_line('*stopped,reason="breakpoint-hit",frame={addr="0x080001a2",func="main",args=[],file="main.c",line="14"},thread-id="1"')  # stop event
    assert stop.cls == "stopped" and stop.payload["frame"]["args"] == []  # empty list parsed
    stack = gdbmi.parse_line('3^done,stack=[frame={level="0",func="clamp"},frame={level="1",func="main"}]')  # list of results
    assert [f["func"] for f in stack.payload["stack"]] == ["clamp", "main"]  # frames in order
    console = gdbmi.parse_line('~"Hello \\"world\\"\\n"')  # console stream with escapes
    assert console.kind == "console" and console.text == 'Hello "world"\n'  # decoded
    assert gdbmi.parse_line("(gdb)") is None  # prompt ignored


def test_pins_header_from_schematic(tmp_path):  # pins.h follows the schematic pin map and renames
    p = Project.create(tmp_path / "rb1", "RB-1")  # new project
    load_robot_buggy(p)  # template with pin map
    text = firmware.pins_header(p.model)  # generate header
    assert "#define MOTOR_L_IN1_PORT GPIOA" in text and "#define MOTOR_L_IN1_PIN  6U" in text  # PA6
    sig = p.model.signal_by_name("MOTOR_L_IN1")  # rename once in Axiom
    p.cmd_rename_signal(sig.id, "LEFT_PWM_A")  # rename
    assert "#define LEFT_PWM_A_PORT GPIOA" in firmware.pins_header(p.model)  # header follows


def test_gcc_diagnostics_parser():  # compiler messages become Problems rows
    out = "main.c:12:5: error: 'x' undeclared (first use in this function)\nmain.c:3:1: warning: unused variable 'y'\n"  # gcc output
    d = firmware.parse_diagnostics(out)  # parse
    assert (d[0].file, d[0].line, d[0].severity) == ("main.c", 12, "error")  # error row
    assert d[1].severity == "warning"  # warning row


def test_openocd_command_lines(tmp_path):  # flash command for an F411 over ST-LINK
    cfg = openocd.OpenOcdConfig("STM32F411CEU6")  # RB-1 MCU
    args = cfg.flash_args(tmp_path / "fw.elf")  # flash command
    assert "interface/stlink.cfg" in args and "target/stm32f4x.cfg" in args  # right scripts
    assert args[-1].startswith('program "') and args[-1].endswith('verify reset exit')  # program, verify, reset
    with pytest.raises(ValueError):  # unknown family is refused, not guessed
        openocd.target_for("ATmega328P")  # not an OpenOCD Arm target


def test_tcl_client_against_fake_server():  # Tcl RPC framing with the 0x1a terminator
    server = socket.socket()  # fake OpenOCD
    server.bind(("127.0.0.1", 0))  # any free port
    server.listen(1)  # accept one client
    port = server.getsockname()[1]  # chosen port

    def serve():  # answer one command
        conn, _ = server.accept()  # client connects
        data = b""  # request bytes
        while not data.endswith(b"\x1a"):  # until terminator
            data += conn.recv(1024)  # read
        assert data == b"read_memory 0x40020010 32 1\x1a"  # GPIOA IDR read
        conn.sendall(b"0x00000040\x1a")  # pin 6 high
        conn.close()  # done

    t = threading.Thread(target=serve, daemon=True)  # run the fake server
    t.start()  # start it
    client = openocd.TclClient(port=port)  # connect
    assert client.read_word(0x40020010) == 0x40  # value decoded
    client.close()  # close
    server.close()  # close


@pytest.mark.skipif(not HAVE_GCC, reason="Arm GCC not installed here")  # real compiler only
def test_build_starter_firmware(tmp_path):  # starter project compiles for the RB-1 MCU
    p = Project.create(tmp_path / "rb1", "RB-1")  # new project
    load_robot_buggy(p)  # template
    folder = p.path("firmware")  # firmware folder
    firmware.new_firmware_project(folder, "STM32F411CEU6", p.model)  # write sources
    ok, log, diags = firmware.FirmwareBuilder(folder, "STM32F411CEU6").build()  # build
    assert ok, log  # builds
    assert not [d for d in diags if d.severity == "error"]  # no errors
    sizes = firmware.FirmwareBuilder(folder, "STM32F411CEU6").size()  # sizes
    assert 0 < sizes["flash"] < 4096  # tiny program


@pytest.mark.xfail(sys.platform == "win32", reason="Known Windows issue: QEMU starts on the Windows CI runner but its GDB port never opens; works on Linux. Being investigated.", strict=False)  # tracked, not hidden
@pytest.mark.skipif(not HAVE_DEBUG, reason="Arm GCC, GDB and QEMU not all installed here")  # full chain only
def test_real_debug_session_on_virtual_board(tmp_path):  # breakpoints, stepping, live variables, registers, real GDB
    from axiom.engines.gdb import GdbSession  # debugger
    from axiom.engines.virtual_board import QemuBoard  # emulator
    folder = tmp_path / "fw"  # project folder
    firmware.new_firmware_project(folder, "STM32F405RG")  # same chip as the QEMU machine
    builder = firmware.FirmwareBuilder(folder, "STM32F405RG")  # builder
    ok, log, _ = builder.build()  # build
    assert ok, log  # builds
    board = QemuBoard(builder.elf, "STM32F405RG")  # virtual board
    board.start()  # start halted
    gdb = GdbSession(str(builder.elf))  # real GDB in MI mode
    try:  # always clean up
        gdb.connect(f"localhost:{board.gdb_port}")  # attach
        bp = gdb.break_insert("main")  # breakpoint on main
        assert bp.get("func") == "main"  # set where asked
        gdb.resume()  # F8
        stop = gdb.wait_stopped(20)  # wait for the breakpoint
        assert stop.reason == "breakpoint-hit" and stop.func == "main"  # stopped in main
        gdb.break_insert("clamp")  # breakpoint in the helper
        gdb.resume()  # F8
        stop = gdb.wait_stopped(20)  # wait
        assert stop.func == "clamp"  # stopped in clamp
        assert [f["func"] for f in gdb.stack()][:2] == ["clamp", "main"]  # call stack
        gdb.step_return()  # F7 back to main
        gdb.wait_stopped(20)  # wait
        assert int(gdb.evaluate("loop_count")) >= 1  # live variable
        assert "pc" in gdb.registers()  # registers view
        names = [v["name"] for v in gdb.locals()]  # locals view works (main has none)
        assert isinstance(names, list)  # list returned
    finally:  # clean up
        gdb.close()  # end GDB
        board.stop()  # stop QEMU


def test_live_pins_from_registers(tmp_path):  # GPIO register bits become signal levels
    from axiom.engines.live_pins import read_pin_states  # module under test
    p = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(p)  # pin map (MOTOR_L_IN1 on PA6)
    regs = {0x40020010: 1 << 6, 0x40020014: 1 << 7}  # GPIOA IDR bit 6 high, ODR bit 7 high
    states = {s.signal: s for s in read_pin_states(p.model, "STM32F411CEU6", lambda a: regs.get(a, 0))}  # read
    assert states["MOTOR_L_IN1"].level == 1 and states["MOTOR_L_IN2"].output == 1  # PA6 in, PA7 out
    assert states["ENC_R_A"].level == 0  # PB6 low


def test_serial_monitor_loopback(tmp_path):  # lines, numbers and log file through pyserial's loop://
    import time  # waiting
    from axiom.engines.serial_monitor import SerialMonitor  # module under test
    mon = SerialMonitor("loop://", 115200, tmp_path / "serial.log")  # loopback port
    try:  # always close
        mon.write("speed=12.5 rpm: 300\r\n")  # board output
        deadline = time.time() + 3  # wait up to 3 s
        while mon.lines.empty() and time.time() < deadline:  # until the line arrives
            time.sleep(0.02)  # wait
        assert mon.lines.get_nowait()[1] == "speed=12.5 rpm: 300"  # line received
        assert mon.series["speed"][-1][1] == 12.5 and mon.series["rpm"][-1][1] == 300  # numbers found
    finally:  # clean up
        mon.close()  # close
    assert "speed=12.5" in (tmp_path / "serial.log").read_text()  # logged
