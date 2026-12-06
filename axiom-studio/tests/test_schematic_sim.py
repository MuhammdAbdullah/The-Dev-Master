"""Simulate straight from the drawn schematic: netlist from the sheet, real ngspice runs, values and probes on the sheet."""  # module purpose

import math  # comparisons

import pytest  # test framework

from axiom.engines.eda import examples, schsim  # engines under test
from axiom.engines.eda.library import default_library  # parts
from axiom.engines.eda.schematic import NetLabel, Schematic, SchText  # sheet items
from axiom.engines.spice import SpiceEngine  # real engine

needs_ngspice = pytest.mark.skipif(not SpiceEngine.available_backends(), reason="ngspice not installed (CI installs it)")  # real runs only


def _pins(sch, sym):  # pin number -> sheet point
    return {p.number: xy for p, xy in sch.pins_of(sym)}  # map


def _divider(top="10", r1="1k", r2="1k", cap=None, directive=None):  # V1 -> R1 -> OUT -> R2 -> GND, drawn with labels and ports
    sch = Schematic(default_library())  # empty sheet
    v = sch.place("Axiom:V_DC", 25.4, 50.8, value=top)  # source
    a = sch.place("Axiom:R", 50.8, 50.8, value=r1)  # top resistor
    b = sch.place("Axiom:R", 76.2, 50.8, value=r2)  # bottom resistor
    sch.annotate()  # V1, R1, R2
    pv, pa, pb = _pins(sch, v), _pins(sch, a), _pins(sch, b)  # pin points
    sch.labels += [NetLabel("IN", pv["1"]), NetLabel("IN", pa["1"]), NetLabel("OUT", pa["2"]), NetLabel("OUT", pb["1"])]  # nets by label
    for pt in (pv["2"], pb["2"]):  # grounds
        sch.place("power:GND", *pt)  # port on the pin
    if cap:  # optional capacitor from OUT to ground
        c = sch.place("Axiom:C", 101.6, 50.8, value=cap)  # capacitor
        pc = _pins(sch, c)  # its pins
        sch.labels.append(NetLabel("OUT", pc["1"]))  # top to OUT
        sch.place("power:GND", *pc["2"])  # bottom to ground
    sch.annotate()  # numbers
    if directive:  # LTspice-style directive written on the sheet
        sch.texts.append(SchText(directive, (20.0, 120.0)))  # note
    return sch  # sheet


def test_netlist_from_example_is_honest():  # rails, generic models and left-out parts are all reported
    sch = examples.led_driver()  # RB-1 LED driver
    net = schsim.build(sch, "LED")  # netlist
    assert "V_RAIL_n5V n5V 0 DC 5" in net.text  # +5V port with no source got an ideal 5 V supply
    assert ".op" in net.text and ".end" in net.text  # default analysis
    assert "J1" in net.skipped  # connector has no model
    assert any("Generic models" in n for n in net.notes) and any("ideal 5 V supply" in n for n in net.notes)  # said plainly
    assert net.node_of_net["GND"] == "0"  # ground is node 0
    assert ("Q1", "2") in net.pin_currents and net.pin_currents[("Q1", "2")].vector == "i(@q1[ic])"  # collector current readable


def test_ltspice_style_directives_are_translated():  # ".tran 10m" (stop only) is valid in LTspice, not in ngspice
    assert schsim.normalise_directive(".tran 10m") == ".tran 1e-05 10m"  # 1000 points
    assert schsim.normalise_directive(".tran 0 5m 0 1u") == ".tran 5e-06 5m 0 1u"  # automatic step made explicit
    assert schsim.normalise_directive(".ac dec 10 1 1k") == ".ac dec 10 1 1k"  # others unchanged
    assert schsim.rail_voltage("+3V3") == 3.3 and schsim.rail_voltage("-12V") == -12.0 and schsim.rail_voltage("VCC") is None  # rail names


def test_no_ground_is_reported():  # every voltage needs a reference
    sch = Schematic(default_library())  # empty sheet
    sch.place("Axiom:R", 50.8, 50.8, value="1k")  # lonely resistor
    sch.annotate()  # R1
    assert any("No ground" in n for n in schsim.build(sch).notes)  # warned


@needs_ngspice  # real ngspice
def test_divider_operating_point_and_pin_currents():  # 10 V across 1k + 1k: 5 V in the middle, 5 mA through both
    res = schsim.simulate(_divider(), SpiceEngine("auto"))  # run
    v = res.op_voltages()  # net voltages
    assert math.isclose(v["IN"], 10.0, rel_tol=1e-6) and math.isclose(v["OUT"], 5.0, rel_tol=1e-4)  # divider (rshunt 1e12 changes nothing visible)
    assert math.isclose(res.pin_current("R1", "1"), 5e-3, rel_tol=1e-4)  # 5 mA into R1's top pin
    assert math.isclose(res.pin_current("R1", "2"), -5e-3, rel_tol=1e-4)  # and out of its bottom pin
    assert math.isclose(res.pin_current("V1", "1"), -5e-3, rel_tol=1e-4)  # the source pushes current out of its + pin
    assert res.result.fidelity == "High" and "drawn schematic" in res.label()  # ideal parts only, limits stated


@needs_ngspice  # real ngspice
def test_transient_from_sheet_directive():  # RC charge: 1k and 1u, tau 1 ms; after 5 tau the output is within 1 % of the step
    sch = _divider(top="PULSE(0 10 0 1n 1n 1 2)", r2="1meg", cap="1u", directive=".tran 5m")  # nearly no load, 10 V step
    res = schsim.simulate(sch, SpiceEngine("auto"))  # run
    assert res.main_kind() == "tran"  # waveform analysis chosen
    tr = res.probe_net("OUT")  # click on the OUT wire
    assert tr.unit == "V" and tr.x_unit == "s" and max(tr.x) == pytest.approx(5e-3, rel=1e-3)  # time axis
    vth, rth = 10.0 * 1e6 / 1.001e6, 1e3 * 1e6 / 1.001e6  # Thevenin source seen by the capacitor
    assert tr.y[-1] == pytest.approx(vth * (1 - math.exp(-5e-3 / (rth * 1e-6))), rel=0.02)  # analytic RC charge, 2 %
    cur = res.probe_pin("C1")  # click on the capacitor body: its current
    assert cur.unit == "A" and max(cur.y) == pytest.approx(10e-3, rel=0.05)  # 10 V / 1k at the start


@needs_ngspice  # real ngspice
def test_ac_probe_is_complex():  # .ac on the sheet gives a Bode plot of the probed net
    sch = _divider(top="DC 0 AC 1", r2="1meg", cap="100n", directive=".ac dec 10 10 100k")  # RC low-pass, fc about 1.6 kHz
    res = schsim.simulate(sch, SpiceEngine("auto"))  # run
    tr = res.probe_net("OUT")  # probe
    assert res.main_kind() == "ac" and isinstance(tr.y[0], complex)  # complex AC data
    gain_end = abs(tr.y[-1])  # gain at 100 kHz
    assert gain_end == pytest.approx(1 / math.hypot(1, 2 * math.pi * 100e3 * 1e3 * 100e-9), rel=0.05)  # first-order roll-off


@needs_ngspice  # real ngspice
def test_led_driver_switches_with_a_pulse():  # the RB-1 example lights its LED when CTRL1 goes high
    sch = examples.led_driver()  # example
    v = sch.place("Axiom:V_DC", 20.32, 60.96, value="PULSE(0 3.3 0 10u 10u 0.5m 1m)")  # control pulse
    sch.annotate()  # V1
    p = _pins(sch, v)  # its pins
    sch.labels.append(NetLabel("CTRL1", p["1"]))  # drives CTRL1
    sch.place("power:GND", *p["2"])  # minus to ground
    sch.texts.append(SchText(".tran 2m", (20.0, 150.0)))  # directive
    res = schsim.simulate(sch, SpiceEngine("auto"))  # run
    led = res.probe_pin("D1")  # LED current
    assert 4e-3 < max(led.y) < 15e-3  # a few mA through 330 R with the generic LED model
    assert min(led.y) < 1e-6  # off while CTRL1 is low
    assert res.result.fidelity == "Medium"  # generic transistor and LED models lower the fidelity


# ---- workspace -------------------------------------------------------------------------------
@pytest.fixture  # main window on the Circuit and PCB workspace
def window(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    ctx = AppContext(Project.create(tmp_path / "proj", "Sim test"), Settings(), ApiKeyStore(use_keyring=False))  # state
    win = MainWindow(ctx)  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("pcb")  # Circuit and PCB
    return win  # ready


def test_sim_command_is_an_undoable_sheet_note(window):  # Edit simulation command writes the directive on the sheet
    page = window.pages["pcb"]  # workspace
    page.open_example()  # LED driver
    page.set_sim_command(".tran 2m")  # first command
    page.set_sim_command(".ac dec 20 10 1meg")  # replaces it (one analysis note, like LTspice)
    assert page.sim_command() == ".ac dec 20 10 1meg"  # only the new one
    window.ctx.project.undo.undo()  # Ctrl+Z
    assert page.sim_command() == ".tran 2m"  # back
    from axiom.workspaces.pcb_sim import analysis_text  # dialog text builder
    assert analysis_text("Transient", "10m", "1u") == ".tran 10m 0 1u" and analysis_text("DC sweep") == ".dc V1 0 5 0.1"  # dialog fields


@needs_ngspice  # real ngspice
def test_run_writes_values_on_the_sheet_and_probe_plots(window):  # F9, values on nets, click a wire, curve in the pane
    page = window.pages["pcb"]  # workspace
    page.open_example()  # LED driver
    page.set_sim_command(".tran 1m")  # waveform analysis
    page.sim_run(background=False)  # Simulate > Run
    sv = page.schematic  # sheet view
    assert sv.sim_voltages["+5V"] == "5 V"  # rail value written on the sheet
    assert "R2" in sv.sim_currents  # current beside the LED resistor
    assert any(m[2] == "SIM" and "Fidelity" in m[3] for m in page.messages_rows)  # honesty line in Messages
    assert any(r.workspace == "sim" for r in window.ctx.project.model.runs.values())  # run kept in the project
    page.sim_probe()  # probe tool
    assert sv.tool == "probe"  # cursor mode
    net = next(n for n in page.sch.nets() if n.name == "Net-(D1-K)")  # LED 1 cathode net
    wire = next(w for w in page.sch.wires if (int(round(w.a[0] * 1000)), int(round(w.a[1] * 1000))) in net.points)  # one of its wires
    mid = ((wire.a[0] + wire.b[0]) / 2, (wire.a[1] + wire.b[1]) / 2)  # middle of it
    sv.probe_at(*mid)  # click
    assert page.sim_traces and page.sim_traces[-1].label == "V(Net-(D1-K))"  # curve added
    assert not page.sim_pane.isHidden()  # plot pane opened
    q1 = next(s for s in page.sch.symbols if s.ref == "Q1")  # transistor
    sv.probe_at(*_pins(page.sch, q1)["2"], alt=True)  # Alt+click the collector pin
    assert page.sim_traces[-1].label == "I(Q1:2)"  # pin current curve
    page.sim_clear()  # Simulate > Clear results
    assert sv.sim_voltages == {} and page.sim_traces == []  # cleared
