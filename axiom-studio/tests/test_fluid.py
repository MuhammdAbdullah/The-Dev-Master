"""Tests for fluid power: brief parsing, sizing, solvers, Hopsan files and the workspace (tested without a Windows GUI)."""  # module purpose

import math  # numbers
from pathlib import Path  # paths

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.engines import fluid, hopsan, press  # under test
from axiom.engines import wiring as wr  # wiring

HOPSAN_MODELS = Path(__file__).resolve().parents[2] / "Hopsan" / "Models"  # Hopsan's own models, if checked out


def test_parse_brief():  # plain language -> numbers
    b = fluid.parse_brief("50 t press, 300 mm stroke, 8 s cycle, two-hand start")  # the acceptance brief
    assert b.force_kn == pytest.approx(490.3, rel=1e-3) and b.stroke_mm == 300 and b.cycle_s == 8 and b.two_hand  # read
    b2 = fluid.parse_brief("press 200 kN, stroke of 150 mm, cycle time 6 s, 250 bar, hold 1 s")  # other wording
    assert (b2.force_kn, b2.stroke_mm, b2.cycle_s, b2.pressure_bar, b2.hold_s) == (200, 150, 6, 250, 1)  # read
    assert fluid.parse_brief("pneumatic pusher 500 N").medium == "pneumatic"  # air


def test_sizing_formulas():  # each number follows its shown formula
    s = fluid.size_hydraulic_press(fluid.parse_brief("50 t press, 300 mm stroke, 8 s cycle"))  # size it
    assert s.bore_mm in fluid.ISO_BORES and s.rod_mm in fluid.ISO_RODS and s.rod_mm < s.bore_mm  # standard sizes
    assert s.a1_m2 * s.force_pressure_bar * 1e5 * 0.95 == pytest.approx(490332.5, rel=1e-3)  # F = p A eta
    assert s.force_pressure_bar < s.relief_bar  # force reachable below the relief
    assert s.motor_kw >= s.relief_bar * 1e5 * s.pump_lpm / 60000 / 0.85 / 1000  # motor covers p Q / eta
    assert s.advance_s + s.return_s + 0.5 + 0.6 <= 8 * 1.05  # cycle met on paper
    assert "Not a safety" in s.limits  # limits stated


def test_quick_solver_reaches_force_and_cycle():  # Low-fidelity solver meets the brief
    s = fluid.size_hydraulic_press(fluid.parse_brief("50 t press, 300 mm stroke, 8 s cycle"))  # size it
    r = fluid.simulate_press(s)  # one cycle
    assert r.summary["force_ok"] == 1.0 and r.summary["cycle_ok"] == 1.0  # both met
    assert max(r.series["p_pump"]) <= s.relief_bar * 1.1  # relief valve limits pressure
    assert max(r.series["x"]) == pytest.approx(s.brief.stroke_mm - 10, abs=5)  # stops on the workpiece
    assert r.fidelity == "Low" and "Hopsan" in r.limits  # honest label


def test_quick_solver_external_valve_command():  # a PLC can drive the valve
    s = fluid.size_hydraulic_press(fluid.parse_brief("10 t press, 100 mm stroke, 5 s cycle"))  # small press
    r = fluid.simulate_press(s, valve_cmd=lambda t, st: 1 if t < 1.0 else 0, t_end=1.5)  # advance 1 s then hold
    assert r.series["x"][-1] > 10  # it moved


def test_pneumatic():  # air cylinder sizing and simulation
    s = fluid.size_pneumatic(500, 200, 6)  # 500 N
    assert s.bore_mm == 40 and s.air_nl_per_cycle > 0  # 40 mm bore
    r = fluid.simulate_pneumatic(s)  # extend and retract
    assert 0.02 < r.summary["extend_s"] < 2 and not math.isnan(r.summary["retract_s"])  # plausible times


def test_hopsan_model_round_trip(tmp_path):  # .hmf write and read
    m = press.hopsan_model(fluid.size_hydraulic_press(fluid.parse_brief("50 t press, 300 mm stroke, 8 s cycle")))  # model
    assert m.check() == []  # C and Q alternate
    path = hopsan.write_hmf(m, tmp_path / "p.hmf")  # write
    back = hopsan.read_hmf(path)  # read
    assert set(back.components) == set(m.components) and len(back.connections) == len(m.connections)  # same model
    assert float(back.components["Cylinder"].params["A_1"]) == pytest.approx(m.components["Cylinder"].params["A_1"] and float(m.components["Cylinder"].params["A_1"]))  # parameters kept


def test_hopsan_results_csv(tmp_path):  # hopsancli rows CSV
    p = tmp_path / "r.csv"  # file
    p.write_text("Time,,s,0,0.5,1\nCylinder#P1#Pressure,,Pa,1e5,2e6,3e6\nSys$Ram#P2#Position,,m,0,0.1,0.2\n")  # sample
    r = hopsan.parse_results_csv(p)  # parse
    assert r.time == [0, 0.5, 1] and r.get("Cylinder", "P1", "Pressure")[-1] == 3e6 and r.units["Ram#P2#Position"] == "m"  # values


@pytest.mark.skipif(not (HOPSAN_MODELS / "43valve_animation.hmf").exists(), reason="Hopsan models not checked out")  # needs the engine source
def test_reads_hopsan_example():  # a file saved by Hopsan itself
    m = hopsan.read_hmf(HOPSAN_MODELS / "43valve_animation.hmf")  # parse
    assert any(c.typename == "Hydraulic43Valve" for c in m.components.values()) and m.connections  # read


@pytest.mark.skipif(not hopsan.find_hopsancli(), reason="hopsancli not installed")  # engine integration
def test_hopsan_runs_press(tmp_path):  # real Hopsan run
    m = press.hopsan_model(fluid.size_hydraulic_press(fluid.parse_brief("10 t press, 100 mm stroke, 5 s cycle")))  # model
    r = hopsan.run(hopsan.find_hopsancli(), hopsan.write_hmf(m, tmp_path / "p.hmf"), tmp_path / "out")  # run
    assert r.time  # results


def test_fluid_workspace(qtbot, tmp_path, monkeypatch):  # brief to wiring in the workspace
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.workspaces.fluid_power import Workspace  # under test
    from axiom.workspaces.registry import by_id  # spec
    p = Project.create(tmp_path / "proj", "Press")  # project
    ws = Workspace(by_id("fluid"), AppContext(p, Settings(), ApiKeyStore(use_keyring=False)))  # build it
    qtbot.addWidget(ws)  # cleanup
    assert not (p.folder / press.FLUID_FILE).exists()  # opening writes nothing
    ws.brief_edit.setPlainText("20 t press, 200 mm stroke, 6 s cycle, two-hand start")  # new brief
    s = ws.size_from_brief(save=True)  # size it
    assert s.brief.force_kn == pytest.approx(196.1, rel=1e-3) and ws.steps.rowCount() == len(s.steps)  # shown
    r = ws.run_quick()  # simulate
    assert r.summary["force_ok"] == 1.0 and "Low" in ws.sim_text.text()  # result with fidelity
    assert any(run.engine == r.engine for run in p.model.runs.values())  # run kept
    w = ws.send_wiring()  # wiring to Electrical
    assert any(d.tag == "-Y1" for d in w.devices.values())  # solenoids drawn
    assert p.model.signal_by_name("PRESS_ADV_Y1") and any(l.target == "plc:%Q0.0" for l in p.model.links.values())  # shared signals and PLC links
    assert wr.load_project_wiring(p).plc_io_list()  # saved for the Electrical and PLC workspaces
    assert ws.save_hmf().exists()  # Hopsan model saved
    ws.run_pneumatic()  # pneumatics tab
    assert "Bore" in ws.p_text.text()  # result shown
