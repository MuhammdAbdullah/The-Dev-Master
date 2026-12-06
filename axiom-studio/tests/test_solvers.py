"""Golden-result tests that run the real external solvers (openEMS, Elmer, FastHenry2, SU2, Xyce, KiCad, FreeCAD, ROS 2 + Gazebo, Hopsan).

Each test is skipped when its tool is not installed, and the skip reason names the tool. CI installs them all
(see .github/workflows/axiom-solvers.yml). Every number is checked against a hand calculation, a closed-form
formula or a second engine, with the tolerance written next to the assertion and the reason for it.
"""  # module purpose

import os  # environment for ROS 2
import shutil  # find programs on PATH
import signal  # stop the ROS 2 launch
import subprocess  # run engines and helper scripts
import sys  # this Python (may have openEMS)
import time  # wait for Gazebo
from pathlib import Path  # file paths

import pytest  # test framework

from axiom.engines import calculix, elmer, fasthenry, gmsh, handcalc, hopsan, kicad, openems, su2  # adapters under test
from axiom.engines import transmission_line as tl  # closed-form SI formulas
from axiom.engines.discovery import find_engine  # engine lookup used by the app itself
from axiom.engines.spice import Analysis, SpiceEngine, find_xyce  # SPICE engines

FIX = Path(__file__).parent / "fixtures"  # test files
OPENEMS_PY = os.environ.get("AXIOM_OPENEMS_PYTHON") or sys.executable  # Python that has the openEMS module
HAVE_OPENEMS = openems.has_openems(OPENEMS_PY)  # openEMS importable
ELMER = find_engine("elmer")  # ElmerSolver
FASTHENRY = find_engine("fasthenry")  # FastHenry2
SU2 = find_engine("su2")  # SU2_CFD
GMSH = find_engine("gmsh")  # Gmsh (SU2 meshes)
XYCE = find_xyce()  # Xyce
NGSPICE = find_engine("ngspice")  # ngspice program (second engine for Xyce checks)
KICAD = kicad.KiCadCli()  # kicad-cli runner
FREECAD = find_engine("freecad")  # FreeCADCmd
HOPSAN = hopsan.find_hopsancli()  # hopsancli
ROS = all(shutil.which(n) for n in ("ros2", "colcon", "gz"))  # ROS 2, colcon and Gazebo on PATH

ALU = calculix.MATERIALS["Aluminium 6063-T5 (heatsink)"]  # heatsink alloy used by the thermal checks
BOARD = tl.Stackup(height_mm=0.2, er=4.3, copper_mm=0.0, loss_tangent=0.0)  # thin lossless FR-4 layer (zero thickness matches the PEC sheet in openEMS)


# ---- openEMS (FDTD field solver) ---------------------------------------------------------------------------
@pytest.mark.skipif(not HAVE_OPENEMS, reason="openEMS Python module not installed")  # real engine only
def test_openems_microstrip_matches_hammerstad(tmp_path):  # 50 ohm line on 0.2 mm FR-4
    hand = tl.trace_impedance(0.38, BOARD).z0  # Hammerstad-Jensen: 50.7 ohm
    res = openems.run(OPENEMS_PY, openems.LineModel(0.38, 20, BOARD), tmp_path, memory_gb=4)  # real FDTD run (about 10 s)
    assert res.ok, res.message + res.log[-1500:]  # solved
    assert res.values["z0_ohm"] == pytest.approx(hand, rel=0.05)  # within 5 %: FDTD edge resolution and Hammerstad's own ~1 % error
    assert res.values["worst_return_loss_db"] > 25  # a matched through line reflects little
    assert res.values["insertion_loss_at_fmax_db"] < 0.5  # lossless line passes almost everything


@pytest.mark.skipif(not HAVE_OPENEMS, reason="openEMS Python module not installed")  # real engine only
def test_openems_crosstalk_falls_with_spacing(tmp_path):  # coupled pair, two gaps
    near = openems.run(OPENEMS_PY, openems.LineModel(0.38, 20, BOARD, victim_gap_mm=0.2), tmp_path / "near", memory_gb=4)  # gap = 1 h
    far = openems.run(OPENEMS_PY, openems.LineModel(0.38, 20, BOARD, victim_gap_mm=0.6), tmp_path / "far", memory_gb=4)  # gap = 3 h
    assert near.ok and far.ok, near.message + far.message  # both solved
    assert far.values["worst_next_db"] < near.values["worst_next_db"] - 6  # wider spacing cuts near-end coupling (rule of thumb: about 1/(1+(s/h)²))
    assert far.values["worst_fext_db"] < near.values["worst_fext_db"] - 6  # and far-end coupling
    assert near.values["z0_ohm"] == pytest.approx(far.values["z0_ohm"], rel=0.05)  # the aggressor's own impedance barely changes


# ---- Elmer (heat transfer) ---------------------------------------------------------------------------------
@pytest.mark.skipif(not ELMER, reason="ElmerSolver not installed")  # real engine only
def test_elmer_steady_matches_series_resistance(tmp_path):  # 2 W into a block cooled on top
    mesh = gmsh.box_mesh(60, 40, 10, 5)  # 60 x 40 x 10 mm block
    bcs = [calculix.ThermalBC("heat", "zmin", 2.0), calculix.ThermalBC("convection", "zmax", 25.0, 25.0)]  # 2 W in, h = 25 W/m²K to 25 °C
    res = elmer.run_thermal(ELMER, elmer.ElmerThermalStudy(mesh, ALU, bcs), tmp_path)  # real run
    hand = 25.0 + handcalc.conduction_rise(2.0, 10, 2400, ALU.conductivity_w_mk) + handcalc.convection_rise(2.0, 2400, 25.0)  # series thermal resistance
    assert res.ok, res.message + res.log[-1500:]  # solved
    assert res.values["max_temperature_c"] == pytest.approx(hand, rel=0.002)  # within 0.2 % (1D problem, exact up to round-off)


@pytest.mark.skipif(not ELMER, reason="ElmerSolver not installed")  # real engine only
def test_elmer_transient_matches_lumped_capacitance(tmp_path):  # same block warming up over 20 minutes
    import math  # exponential
    mesh = gmsh.box_mesh(60, 40, 10, 5)  # block
    bcs = [calculix.ThermalBC("heat", "zmin", 2.0), calculix.ThermalBC("convection", "zmax", 25.0, 25.0)]  # same loads
    st = elmer.ElmerThermalStudy(mesh, ALU, bcs, initial_c=25.0, transient=True, time_step_s=20, steps=60)  # 60 steps of 20 s
    res = elmer.run_thermal(ELMER, st, tmp_path)  # real run
    assert res.ok, res.message + res.log[-1500:]  # solved
    ha = 25.0 * 2400e-6  # film conductance h·A, W/K
    tau = ALU.density_kg_m3 * ALU.specific_heat_j_kgk * 24e-6 / ha  # lumped time constant (Biot number ≈ 0.001, so lumping is valid)
    curve = res.history["max_temperature_c"]  # one value per step
    assert len(curve) == 60  # every step saved
    for i in (0, 9, 29, 59):  # early, middle and late points
        lumped = 25.0 + 2.0 / ha * (1 - math.exp(-20 * (i + 1) / tau))  # T(t) = T∞ + P/hA (1 - e^(-t/τ))
        assert curve[i] == pytest.approx(lumped, abs=0.2)  # within 0.2 K (the hottest point sits a little above the lumped mean)


# ---- FastHenry2 (inductance) -------------------------------------------------------------------------------
@pytest.mark.skipif(not FASTHENRY, reason="FastHenry2 not installed")  # real engine only
def test_fasthenry_trace_matches_closed_form(tmp_path):  # straight 20 mm trace at 1 kHz
    trace = fasthenry.TracePath([(0, 0, 0), (20, 0, 0)], 0.3, 0.035)  # 0.3 mm wide, 1 oz copper
    res = fasthenry.run(FASTHENRY, trace, tmp_path, f_hz=1e3)  # real run (low frequency: no skin effect)
    hand = fasthenry.quick_inductance(trace)  # Ruehli partial self-inductance and DC resistance
    assert res.ok, res.message + res.log[-1500:]  # solved
    assert res.values["inductance_nh"] == pytest.approx(hand.values["inductance_nh"], rel=0.02)  # within 2 %
    assert res.values["resistance_mohm"] == pytest.approx(hand.values["resistance_mohm"], rel=0.01)  # R = L / (σ·w·t) within 1 %


# ---- SU2 (second CFD engine) -------------------------------------------------------------------------------
@pytest.mark.skipif(not (SU2 and GMSH), reason="SU2_CFD or Gmsh not installed")  # real engine only
def test_su2_laminar_duct_matches_shah_london(tmp_path):  # 10 x 10 mm duct, 300 mm long, air at 0.2 m/s (Re = 133)
    st = su2.DuctStudy((300, 10, 10), velocity_m_s=0.2, mesh_size_mm=0.7, iterations=3000)  # 14 x 14 cells across, 168 along
    res = su2.run(GMSH, SU2, st, tmp_path, memory_gb=4)  # real run (a few minutes)
    hand = handcalc.duct_pressure_drop(300, 10, 10, 0.2)  # fully developed and developing-flow values
    assert res.ok, res.message + res.log[-1500:]  # solved
    dp = res.values["pressure_drop_pa"]  # inlet minus outlet, Pa
    assert dp > 0  # pressure falls along the flow
    assert 0.9 * hand["pressure_drop_pa"] < dp < 1.1 * hand["developing_pressure_drop_pa"]  # between fully developed (0.307 Pa) and developing (0.344 Pa) within 10 %
    assert res.values["log10_pressure_residual"] < -8  # converged


# ---- Xyce (second SPICE engine) ----------------------------------------------------------------------------
RC = "* RC low-pass, tau = 1 ms, fc = 159.15 Hz\nV1 in 0 PULSE(0 1 0 1n 1n 1 2) AC 1\nR1 in out 1k\nC1 out 0 1u\n.end\n"  # test circuit
DIVIDER = "* divider\nV1 in 0 DC 10\nR1 in out 3k\nR2 out 0 1k\n.end\n"  # 2.5 V at out


@pytest.mark.skipif(not XYCE, reason="Xyce not installed")  # real engine only
def test_xyce_matches_hand_calculation():  # operating point, step response and -3 dB point
    import math  # exponentials
    eng = SpiceEngine("xyce")  # Xyce backend
    op = eng.simulate(DIVIDER, [Analysis.op()])  # operating point
    assert op.kinds() == ["op"] and op.plot("op").voltage("out")[0] == pytest.approx(2.5, rel=1e-6)  # 10 V × 1k / 4k
    res = eng.simulate(RC, [Analysis.ac(1, 1e5, 20), Analysis.tran(5e-3, 1e-5)])  # two analyses in one call (Xyce runs one per netlist; Axiom splits them)
    assert res.kinds() == ["ac", "tran"]  # both came back
    tran = res.plot("tran")  # step response
    i = min(range(len(tran.x)), key=lambda k: abs(tran.x[k] - 1e-3))  # sample nearest t = tau
    assert tran.voltage("out")[i] == pytest.approx(1 - math.exp(-tran.x[i] / 1e-3), abs=2e-3)  # 63.2 % at one time constant
    ac = res.plot("ac")  # frequency response
    j = min(range(len(ac.x)), key=lambda k: abs(ac.x[k] - 158.5))  # sample nearest fc
    assert abs(ac.voltage("out")[j]) == pytest.approx(1 / math.sqrt(1 + (ac.x[j] / 159.155) ** 2), rel=1e-4)  # first-order magnitude
    assert "Xyce saves node voltages" in res.limits  # honest note about missing device currents


@pytest.mark.skipif(not (XYCE and NGSPICE), reason="Xyce or ngspice not installed")  # both engines
def test_xyce_and_ngspice_agree_on_switching_circuit():  # RB-1 motor PWM loop: voltage switch (SW) translated to Xyce's VSWITCH
    from axiom.workspaces.circuit_sim import EXAMPLES  # the example the app ships
    net = EXAMPLES["Motor driver current loop (RB-1)"]  # PWM into a winding with a flyback diode
    a = SpiceEngine("xyce").simulate(net).plot("tran")  # Xyce
    b = SpiceEngine("ngspice-cli").simulate(net).plot("tran")  # ngspice
    def late_mean(p):  # average switch-node voltage over the last millisecond (steady PWM: about duty × battery)
        pts = [(t, v) for t, v in zip(p.x, p.voltage("sw")) if t > 4e-3]  # samples after 4 ms
        area = sum((t2 - t1) * (v1 + v2) / 2 for (t1, v1), (t2, v2) in zip(pts, pts[1:]))  # trapezoid integral (engines use different time steps)
        return area / (pts[-1][0] - pts[0][0])  # time-weighted mean
    assert late_mean(a) == pytest.approx(late_mean(b), rel=0.05)  # within 5 % (different switch smoothing and time steps)


# ---- KiCad 9 (kicad-cli) -----------------------------------------------------------------------------------
needs_kicad = pytest.mark.skipif(not KICAD.available, reason="kicad-cli not installed")  # real engine only


@needs_kicad  # real KiCad
def test_kicad_erc_finds_the_known_faults(tmp_path):  # the fixture has unconnected pins and a dangling label on purpose
    rows = kicad.parse_check_report(KICAD.erc(FIX / "led.kicad_sch", tmp_path / "erc.json"))  # real ERC
    text = " | ".join(t for _, t in rows)  # all messages
    assert ("error", "Pin not connected Symbol R2 Pin 1 [Passive, Line]") in rows  # R2 is left floating
    assert "LED_STATUS" in text  # the label that goes nowhere


@needs_kicad  # real KiCad
def test_kicad_new_project_is_clean_and_board_exports(tmp_path):  # Axiom's own new project passes ERC and DRC; fabrication outputs work
    files = kicad.new_kicad_project(tmp_path / "p", "rb1")  # empty project
    assert kicad.parse_check_report(KICAD.erc(files["sch"], tmp_path / "erc.json")) == []  # no ERC findings
    assert kicad.parse_check_report(KICAD.drc(files["pcb"], tmp_path / "drc.json")) == []  # no DRC findings
    gbr = KICAD.gerbers(FIX / "buggy.kicad_pcb", tmp_path / "gbr")  # Gerbers and drill
    names = {p.name for p in gbr.iterdir()}  # files written
    assert {"buggy-F_Cu.gtl", "buggy-B_Cu.gbl", "buggy-Edge_Cuts.gm1", "buggy.drl"} <= names  # copper, outline and drill
    step = KICAD.step(FIX / "buggy.kicad_pcb", tmp_path / "board.step")  # 3D board
    assert step.read_text(encoding="latin-1")[:12] == "ISO-10303-21"  # a STEP file
    xml = KICAD.netlist(FIX / "led.kicad_sch", tmp_path / "led.xml").read_text(encoding="utf-8")  # netlist
    assert "<export" in xml and "R1" in xml  # KiCad XML netlist with the parts


# ---- FreeCAD ------------------------------------------------------------------------------------------------
needs_freecad = pytest.mark.skipif(not FREECAD, reason="FreeCADCmd not installed")  # real engine only


@needs_freecad  # real FreeCAD
def test_freecad_chassis_matches_hand_volume(tmp_path):  # parametric RB-1 chassis built inside FreeCADCmd
    from axiom.engines import cad  # CAD engine
    p = cad.ChassisParams()  # defaults
    res = cad.build_chassis(p, tmp_path)  # FreeCAD is preferred when installed
    hole = 3.14159265 * (p.hole_d / 2) ** 2 * p.thickness  # one hole
    expected = p.length * p.width * p.thickness - 2 * p.wheel_cut_length * p.wheel_cut_depth * p.thickness - 4 * hole  # plate minus cuts
    assert res.mass.engine.startswith("FreeCAD")  # really FreeCAD, not the OpenCASCADE fallback
    assert res.mass.volume_mm3 == pytest.approx(expected, rel=1e-6)  # exact B-rep volume
    assert Path(res.fcstd).stat().st_size > 1000  # parametric document saved


@needs_freecad  # real FreeCAD
def test_freecad_panel_step_and_factory_macro(tmp_path):  # the two "send to FreeCAD" paths
    from axiom.engines import panel as pn  # panel layout
    from axiom.engines import press  # press wiring
    from axiom.workspaces.factory_cell import build_fc1_scene  # FC-1 scene
    w = press.press_wiring(press.from_brief("50 t press, 300 mm stroke, 8 s cycle"))  # wiring
    panel = pn.Panel()  # default cabinet
    panel.auto_layout(w)  # place devices
    run = panel.export_step(FREECAD, tmp_path / "panel.step", tmp_path)  # STEP through FreeCADCmd
    assert run.returncode == 0 and (tmp_path / "panel.step").read_text(encoding="latin-1")[:12] == "ISO-10303-21", run.stderr[-1500:]  # written
    scene = build_fc1_scene()  # factory cell
    macro = tmp_path / "cell.py"  # macro file
    macro.write_text(scene.freecad_macro() + f"\nprint('AXIOM_OBJECTS', len(doc.Objects))\n", encoding="utf-8")  # macro plus a count
    out = subprocess.run([FREECAD, str(macro)], capture_output=True, text=True, timeout=300)  # run it
    assert out.returncode == 0, out.stderr[-1500:]  # ran
    count = int(out.stdout.split("AXIOM_OBJECTS")[1].split()[0])  # objects made
    assert count == scene.freecad_macro().count("Part::Box")  # one solid per scene part


# ---- ROS 2 + Gazebo Harmonic --------------------------------------------------------------------------------
@pytest.mark.skipif(not ROS, reason="ROS 2, colcon or Gazebo (gz) not on PATH")  # real engines only
def test_ros2_package_builds_and_robot_drives_in_gazebo(tmp_path):  # export, colcon build, headless launch, drive
    from axiom.core.project import Project  # projects
    from axiom.robotics import urdf  # robot tools
    from axiom.workspaces.templates import load_robot_buggy  # RB-1 data
    proj = Project.create(tmp_path / "proj", "RB-1")  # project
    load_robot_buggy(proj)  # template robot
    ws = tmp_path / "ws"  # colcon workspace
    urdf.export_ros2_package(proj.model, ws / "src")  # generated package
    env = dict(os.environ, ROS_DOMAIN_ID=str(40 + os.getpid() % 50))  # private DDS domain
    build = subprocess.run(["colcon", "build", "--cmake-args", "-DBUILD_TESTING=OFF"], cwd=ws, capture_output=True, text=True, timeout=600, env=env)  # build
    assert build.returncode == 0, build.stdout[-2000:] + build.stderr[-2000:]  # built
    setup = f"source {ws / 'install' / 'setup.bash'}"  # overlay
    launch = subprocess.Popen(["bash", "-c", f"{setup} && exec ros2 launch rb1_description gazebo.launch.py gz_flags:='-r -s'"],  # headless Gazebo
                              cwd=ws, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)  # own process group
    try:  # always stop Gazebo
        time.sleep(10)  # let the server start
        drive = subprocess.run(["bash", "-c", f"{setup} && python3 {Path(__file__).with_name('ros_drive_check.py')} 0.2 5"],  # 0.2 m/s for 5 s
                               cwd=ws, env=env, capture_output=True, text=True, timeout=180)  # ROS 2's own Python
    finally:  # stop everything
        os.killpg(launch.pid, signal.SIGINT)  # ros2 launch passes SIGINT to its nodes
        try:  # give it time
            launch.wait(timeout=20)  # clean exit
        except subprocess.TimeoutExpired:  # stuck
            os.killpg(launch.pid, signal.SIGKILL)  # force
    line = [l for l in drive.stdout.splitlines() if l.startswith("MOVED")]  # result line
    assert line, drive.stdout[-1500:] + drive.stderr[-1500:]  # odometry arrived
    dx, dy = (float(v) for v in line[0].split()[1:])  # distance moved
    assert dx == pytest.approx(1.0, rel=0.15)  # 0.2 m/s × 5 s = 1 m, within 15 % (start-up and the last commands)
    assert abs(dy) < 0.05  # drove straight: both wheels and the track width in the URDF are right


# ---- Hopsan (fluid power) ------------------------------------------------------------------------------------
@pytest.mark.skipif(not HOPSAN, reason="hopsancli not installed")  # real engine only
def test_hopsan_press_reaches_stroke_and_relief_holds(tmp_path):  # 10 t press model built by Axiom
    from axiom.engines import fluid, press  # sizing and model builder
    sizing = fluid.size_hydraulic_press(fluid.parse_brief("10 t press, 100 mm stroke, 5 s cycle"))  # sizing
    res = hopsan.run(HOPSAN, hopsan.write_hmf(press.hopsan_model(sizing), tmp_path / "p.hmf"), tmp_path / "out")  # real run
    assert res.time and res.time[-1] > 1.0, res.log[-1500:]  # simulated
    pos = res.series.get("Ram#P2#Position")  # ram travel (P2; Hopsan's P1 position is the negative of it)
    assert pos is not None, sorted(res.series)[:40]  # variable present
    peaks = {k: (round(min(v), 4), round(max(v), 4)) for k, v in res.series.items() if k.endswith(("#Position", "#Pressure"))}  # min/max of every position and pressure, for the failure message
    assert max(pos) == pytest.approx(0.1, rel=0.05), peaks  # the ram reaches the 100 mm stroke end
    pres = res.series.get("Pump#P2#Pressure")  # pump outlet pressure (the multiport line volume logs no single-port value)
    assert pres is not None, sorted(res.series)  # variable present
    assert max(pres) < sizing.relief_bar * 1e5 * 1.15, peaks  # relief valve caps the pressure (15 % for its override)


# ---- openEMS Python choice ------------------------------------------------------------------------------------
def test_openems_python_prefers_setting_then_bundled_wsl(tmp_path, monkeypatch):  # which interpreter runs the openEMS script
    monkeypatch.setenv("AXIOM_ENGINES_DIR", str(tmp_path / "engines"))  # empty bundle folder
    assert openems.default_python("C:/py/python.exe") == "C:/py/python.exe"  # the Settings value always wins
    assert openems.default_python(None) == sys.executable  # nothing bundled: this Python
    wsl = tmp_path / "engines" / "wsl" / "bin" / "python3.cmd"  # installer's WSL wrapper
    wsl.parent.mkdir(parents=True)  # folders
    wsl.write_text("@echo off\n", encoding="utf-8")  # stand-in file
    assert openems.default_python("") == str(wsl)  # bundled WSL Python is used when the setting is empty
