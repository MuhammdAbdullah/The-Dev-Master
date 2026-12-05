"""Tests of the IEC 61131-3 engine: ST interpreter, LD/FBD/SFC/IL translators, runtime, PLCopen XML, MatIEC."""  # module purpose

import os  # MatIEC location
from pathlib import Path  # paths

import pytest  # test framework

from axiom.engines import iec_st  # ST engine
from axiom.engines.plc_project import PlcProject, PouSource, Tag, Task, check_address, export_plcopen, import_plcopen  # project
from axiom.engines.plc_runtime import PlcRuntime, compile_with_matiec, find_iec2c  # runtime


def run_st(src: str, scans: int = 1, step_ms: int = 10, prog: str = "Main", inputs: dict | None = None):  # helper: run ST, return the instance
    interp = iec_st.Interpreter(iec_st.parse(src))  # compile
    inst = interp.instantiate(prog)  # instance
    for k in range(scans):  # scans
        interp.now_ms = k * step_ms  # clock
        for n, v in (inputs or {}).items():  # inputs
            inst.set(n.upper(), v)  # store
        inst.call(interp)  # run
    return inst, interp  # results


# ---- Structured Text ----------------------------------------------------------

def test_st_expressions_types_and_control_flow():  # operators, wrapping, loops, CASE
    src = """
    PROGRAM Main
    VAR i, s : INT; w : WORD := 16#00FF; r : REAL; b : BOOL; small : SINT := 127; n : INT := -7; arr : ARRAY[1..4] OF INT := [1, 2, 3, 4]; t : TIME := T#1m30s; k : INT; END_VAR
    FOR i := 1 TO 4 DO s := s + arr[i]; END_FOR;
    small := small + 1;
    r := INT_TO_REAL(s) / 4.0;
    b := (s = 10) AND NOT (r < 2.0) XOR FALSE;
    w.0 := FALSE;
    k := n / 2 + n MOD 3;
    CASE s OF 1..9: s := 0; 10, 11: s := 100; ELSE s := -1; END_CASE;
    WHILE i > 0 DO i := i - 1; IF i = 2 THEN EXIT; END_IF; END_WHILE;
    END_PROGRAM"""  # program
    inst, _ = run_st(src)  # run once
    v = inst.vars  # values
    assert v["S"] == 100 and v["R"] == 2.5 and v["B"] is True  # arithmetic and logic
    assert v["SMALL"] == -128  # SINT wraps
    assert v["W"] == 0xFE  # bit write
    assert v["K"] == -3 + -1  # IEC integer division and MOD truncate toward zero
    assert v["T"] == 90000 and v["I"] == 2  # time literal, EXIT


def test_st_timers_counters_and_edges():  # standard function blocks on the simulated clock
    src = """
    PROGRAM Main
    VAR in1 : BOOL; t1 : TON; t2 : TOF; c : CTU; e : R_TRIG; edges : INT; q1, q2 : BOOL; END_VAR
    t1(IN := in1, PT := T#100ms, Q => q1);
    t2(IN := in1, PT := T#50ms, Q => q2);
    e(CLK := in1);
    IF e.Q THEN edges := edges + 1; END_IF;
    c(CU := in1, PV := 1);
    END_PROGRAM"""  # program
    interp = iec_st.Interpreter(iec_st.parse(src))  # compile
    m = interp.instantiate("Main")  # instance
    trace = []  # (time, q1, q2)
    for k in range(30):  # 300 ms
        interp.now_ms = k * 10  # clock
        m.set("IN1", 5 <= k < 20)  # input on from 50 ms to 190 ms
        m.call(interp)  # scan
        trace.append((k * 10, m.vars["Q1"], m.vars["Q2"]))  # record
    q1_on = [t for t, q1, _ in trace if q1]  # TON output times
    q2_on = [t for t, _, q2 in trace if q2]  # TOF output times
    assert q1_on[0] == 150 and q1_on[-1] == 190  # on 100 ms after IN, off with IN
    assert q2_on[0] == 50 and q2_on[-1] == 240  # on with IN; IN falls at 200 ms, off at 250 ms
    assert m.vars["EDGES"] == 1 and m.vars["C"].get("CV") == 1 and m.vars["C"].get("Q")  # one edge, one count


def test_st_user_function_block_and_function():  # user FBs and FUNCTIONs
    src = """
    FUNCTION Sq : INT VAR_INPUT x : INT; END_VAR Sq := x * x; END_FUNCTION
    FUNCTION_BLOCK Acc VAR_INPUT inc : INT; END_VAR VAR_OUTPUT total : INT; END_VAR total := total + inc; END_FUNCTION_BLOCK
    PROGRAM Main VAR a : Acc; y, z : INT; END_VAR a(inc := 2, total => y); z := Sq(5) + Sq(x := 1); END_PROGRAM"""  # program
    inst, _ = run_st(src, scans=3)  # three scans
    assert inst.vars["Y"] == 6 and inst.vars["Z"] == 26  # FB keeps state; function does not


def test_st_errors_have_lines():  # friendly compile and run-time errors
    with pytest.raises(iec_st.StError) as err:  # syntax error
        iec_st.parse("PROGRAM Main\nVAR x : INT; END_VAR\nx := ;\nEND_PROGRAM")  # missing value
    assert err.value.line == 3  # right line
    with pytest.raises(iec_st.StError, match="Unknown type"):  # bad type
        iec_st.Interpreter(iec_st.parse("PROGRAM Main VAR x : FOO; END_VAR END_PROGRAM"))  # unknown type
    with pytest.raises(iec_st.StError, match="Division by zero"):  # run-time fault
        run_st("PROGRAM Main VAR a, b : INT; END_VAR a := 1 / b; END_PROGRAM")  # divide by zero
    with pytest.raises(iec_st.StError, match="Watchdog"):  # endless loop
        run_st("PROGRAM Main VAR a : BOOL := TRUE; END_VAR WHILE a DO END_WHILE; END_PROGRAM")  # never ends


# ---- the other four languages ----------------------------------------------

def _cell(language: str, body, decls: str = "") -> PlcProject:  # one-program project with Start/Stop/Motor
    p = PlcProject()  # project
    for t in (Tag("Start", "BOOL", "%IX0.0"), Tag("Stop", "BOOL", "%IX0.1"), Tag("Motor", "BOOL", "%QX0.0"), Tag("Lamp", "BOOL", "%QX0.1"), Tag("Count", "INT", "%QW0")):  # tags
        p.add_tag(t)  # add
    p.pous.append(PouSource("Main", "PROGRAM", language, decls, body))  # program
    return p  # finished


def _press(rt: PlcRuntime, addr: str, ms: int = 30) -> None:  # pulse an input
    rt.set_input(addr, True)  # press
    rt.run_for(ms)  # hold
    rt.set_input(addr, False)  # release
    rt.run_for(ms)  # settle


def test_ladder_latch_timer_and_edge_counter():  # TIA-style networks
    rungs = [  # three networks
        {"title": "Latch", "elements": [{"t": "BRANCH", "paths": [[{"t": "NO", "tag": "Start"}], [{"t": "NO", "tag": "Motor"}]]}, {"t": "NC", "tag": "Stop"}, {"t": "COIL", "tag": "Motor"}]},  # start/stop
        {"title": "Lamp after 1 s", "elements": [{"t": "NO", "tag": "Motor"}, {"t": "BOX", "fb": "TON", "inst": "T1", "params": {"PT": "T#1s"}}, {"t": "COIL", "tag": "Lamp"}]},  # delay
        {"title": "Count starts", "elements": [{"t": "P", "tag": "Start"}, {"t": "MOVE", "src": "Count + 1", "dst": "Count"}]},  # edge count
    ]  # end rungs
    rt = PlcRuntime(_cell("LD", rungs))  # runtime
    assert rt.start().ok  # compiles
    _press(rt, "%IX0.0")  # start
    assert rt.get_output("%QX0.0") is True and rt.get_output("%QX0.1") is False  # latched, lamp not yet
    rt.run_for(1000)  # wait
    assert rt.get_output("%QX0.1") is True  # lamp on after the delay
    _press(rt, "%IX0.0")  # second start press
    assert rt.read("Count") == 2  # counted rising edges only
    _press(rt, "%IX0.1")  # stop
    assert rt.get_output("%QX0.0") is False and rt.get_output("%QX0.1") is False  # stopped


def test_fbd_network():  # AND into a timer
    nets = [{"blocks": [{"id": "a", "type": "AND", "in": ["Start", "NOT Stop"]}, {"id": "t", "type": "TP", "inst": "P1", "in": {"IN": "@a", "PT": "T#200ms"}, "out": "Lamp"}, {"id": "c", "type": "ADD", "in": ["Count", "1"], "out": "Count"}]}]  # one network
    rt = PlcRuntime(_cell("FBD", nets))  # runtime
    assert rt.start().ok  # compiles
    rt.set_input("%IX0.0", True)  # start held
    rt.run_for(100)  # 100 ms
    assert rt.get_output("%QX0.1") is True  # pulse on
    rt.run_for(200)  # past the pulse
    assert rt.get_output("%QX0.1") is False and rt.read("Count") == 30  # pulse ended; ADD ran every scan


def test_sfc_sequence_with_step_time_and_priority():  # steps, timed transition, P action
    chart = {"steps": [{"name": "Idle", "initial": True}, {"name": "Run", "actions": [{"q": "N", "var": "Motor"}, {"q": "P", "code": "Count := Count + 1;"}]}, {"name": "Stopped", "actions": [{"q": "N", "var": "Lamp"}]}],  # steps
             "transitions": [{"from": "Idle", "to": "Run", "cond": "Start"}, {"from": "Run", "to": "Stopped", "cond": "Stop"}, {"from": "Run", "to": "Idle", "cond": "Run_T >= T#500ms"}, {"from": "Stopped", "to": "Idle", "cond": "NOT Stop"}]}  # transitions
    rt = PlcRuntime(_cell("SFC", chart))  # runtime
    assert rt.start().ok  # compiles
    _press(rt, "%IX0.0", 20)  # start
    assert rt.get_output("%QX0.0") is True and rt.read("Count") == 1  # in Run, entry action once
    rt.run_for(600)  # step time passes
    assert rt.get_output("%QX0.0") is False and rt.read("Main.Idle_X") is True  # back to Idle by time
    _press(rt, "%IX0.0", 20)  # start again
    rt.set_input("%IX0.1", True)  # stop
    rt.run_for(20)  # scan
    assert rt.get_output("%QX0.1") is True and rt.read("Main.Run_X") is False  # Stopped step lamp


def test_il_parentheses_and_forward_jump():  # IL with AND( ... ) and JMPC
    il = "LD Start\nAND( Motor\nOR Stop\n)\nST Lamp\nJMPC skip\nLD 5\nST Count\nskip:\nLDN Lamp\nS Motor\n"  # program
    rt = PlcRuntime(_cell("IL", il))  # runtime
    assert rt.start().ok  # compiles
    rt.run_for(20)  # scans
    assert rt.read("Count") == 5 and rt.get_output("%QX0.0") is True  # jump not taken; Motor set
    rt.set_input("%IX0.0", True)  # Start
    rt.run_for(20)  # scans
    assert rt.get_output("%QX0.1") is True  # Start AND (Motor OR Stop)


def test_il_backward_jump_is_refused():  # honest limit
    result = _cell("IL", "back:\nLD Start\nJMPC back\n").compile()  # program
    assert not result.ok and "forward" in result.problems[0].message  # explained


# ---- project, runtime and exchange ------------------------------------------

def test_address_checks_and_tag_rename():  # tag table rules
    assert check_address("%ix0.3") == "%IX0.3" and check_address("%I1.2") == "%IX1.2"  # normalised
    for bad in ("%IX0", "%QW1.2", "%IX0.8", "Q0.0"):  # bad addresses
        with pytest.raises(ValueError):  # refused
            check_address(bad)  # check
    p = _cell("ST", "Motor := Start AND NOT Stop;")  # project
    with pytest.raises(ValueError):  # address already used
        p.add_tag(Tag("Other", "BOOL", "%IX0.0"))  # duplicate address
    assert p.rename_tag("Start", "Start_PB") == 1 and "Start_PB" in p.pous[0].body  # renamed in code


def test_runtime_forcing_fault_and_stop():  # online functions
    rt = PlcRuntime(_cell("ST", "Motor := Start; Count := Count + 1; IF Count > 50 THEN Count := Count / (Count - Count); END_IF;"))  # faults at count 51
    assert rt.start().ok  # compiles
    rt.force("Start", True)  # force an input
    rt.run_for(100)  # scans
    assert rt.get_output("%QX0.0") is True  # forced value used
    rt.run_for(1000)  # until the fault
    assert rt.state == "fault" and "Division by zero" in rt.fault  # PLC fault, not a crash
    rt2 = PlcRuntime(_cell("ST", "Motor := TRUE;"))  # simple program
    rt2.start()  # run
    rt2.run_for(20)  # scans
    rt2.stop()  # STOP
    assert rt2.get_output("%QX0.0") is False  # outputs off in STOP


def test_tasks_with_different_intervals():  # 10 ms and 50 ms tasks
    p = _cell("ST", "Count := Count + 1;")  # fast program
    p.pous.append(PouSource("Slow", "PROGRAM", "ST", "VAR n : INT; END_VAR", "n := n + 1;"))  # slow program
    p.tasks = [Task("Fast", 10, 1, ["Main"]), Task("Slow", 50, 2, ["Slow"])]  # two tasks
    rt = PlcRuntime(p)  # runtime
    assert rt.start().ok and rt.base_ms == 10  # common tick
    rt.run_for(500)  # half a second
    assert rt.read("Count") == 50 and rt.read("Slow.n") == 10  # each ran at its own rate


def test_plcopen_round_trip_keeps_all_languages():  # export and import
    p = _cell("LD", [{"title": "x", "elements": [{"t": "NO", "tag": "Start"}, {"t": "COIL", "tag": "Motor"}]}])  # LD program
    p.pous.append(PouSource("Il", "PROGRAM", "IL", "VAR a : BOOL; END_VAR", "LD Start\nST a\n"))  # IL program
    p.pous.append(PouSource("Fb", "FUNCTION_BLOCK", "ST", "VAR_INPUT x : INT; END_VAR\nVAR_OUTPUT y : INT; END_VAR", "y := x * 2;"))  # ST FB
    xml = export_plcopen(p)  # export
    assert "http://www.plcopen.org/xml/tc6_0201" in xml and "<ST>" in xml and "<IL>" in xml  # PLCopen namespace with ST and IL bodies
    q = import_plcopen(xml)  # import
    assert [(x.name, x.language, x.kind) for x in q.pous] == [("Main", "LD", "PROGRAM"), ("Il", "IL", "PROGRAM"), ("Fb", "ST", "FUNCTION_BLOCK")]  # same blocks
    assert [t.address for t in q.tags] == [t.address for t in p.tags]  # same tags
    assert q.compile().ok  # still compiles


def test_project_json_save_load(tmp_path):  # file format
    p = _cell("ST", "Motor := Start;")  # project
    p.save(tmp_path / "plc.json")  # save
    q = PlcProject.load(tmp_path / "plc.json")  # load
    assert q.to_dict() == p.to_dict()  # identical


def _matiec() -> Path | None:  # find iec2c for the integration test
    found = find_iec2c()  # PATH or AXIOM_MATIEC
    if found:  # installed
        return found  # use it
    local = Path(os.environ.get("AXIOM_MATIEC_BUILD", "/home/user/build/matiec")) / "iec2c"  # cloud build folder
    return local if local.exists() else None  # or nothing


def test_matiec_compiles_every_language(tmp_path):  # real MatIEC (skipped when not installed)
    exe = _matiec()  # compiler
    if exe is None:  # not installed
        pytest.skip("MatIEC (iec2c) not installed")  # reported as skipped
    from axiom.workspaces.factory_cell import build_fc1_plc  # FC-1 uses all five languages
    res = compile_with_matiec(build_fc1_plc(), tmp_path / "c", exe)  # compile
    assert res.ok, res.errors  # no errors
    assert "POUS.c" in res.files and "Res0.c" in res.files  # C output
