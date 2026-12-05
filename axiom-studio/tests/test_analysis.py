"""Tests for the Analysis and SI/EMC engines and workspaces (tested without a Windows GUI, offscreen Qt only).

Solver tests run the real engine when it is installed (CalculiX, Gmsh, OpenFOAM) and are skipped otherwise.
Every solver result is compared with a hand calculation.
"""  # module purpose

import shutil  # find engines on PATH
from pathlib import Path  # file paths

import pytest  # test framework

from axiom.engines import calculix, elmer, fasthenry, gmsh, handcalc, openems, openfoam, studies, su2, touchstone  # engines
from axiom.engines import transmission_line as tl  # SI formulas
from axiom.engines.solver import DISCLAIMER, convergence_verdict, estimate_cfd_memory  # helpers

CCX = shutil.which("ccx")  # CalculiX on PATH
GMSH = shutil.which("gmsh")  # Gmsh on PATH
FOAM = {n: shutil.which(n) for n in ("blockMesh", "topoSet", "createPatch", "simpleFoam")}  # OpenFOAM tools
needs_ccx = pytest.mark.skipif(not CCX, reason="CalculiX (ccx) not installed")  # skip marker
needs_gmsh = pytest.mark.skipif(not GMSH, reason="Gmsh not installed")  # skip marker
needs_foam = pytest.mark.skipif(not all(FOAM.values()), reason="OpenFOAM not installed")  # skip marker
STEEL = calculix.MATERIALS["Structural steel S235"]  # test material


# ---- meshing --------------------------------------------------------------------------------------------
def test_box_mesh_faces_and_volume():  # built-in mesher: named faces, areas and volume
    m = gmsh.box_mesh(100, 10, 20, 5)  # 20 x 2 x 4 hexes
    assert len(m.elements) == 20 * 2 * 4  # element count
    assert m.face_area("xmin") == pytest.approx(200)  # 10 x 20
    assert m.face_area("zmax") == pytest.approx(1000)  # 100 x 10
    assert m.volume() == pytest.approx(20000)  # 100 x 10 x 20
    assert len(m.faces_on("xmax")) == 2 * 4  # every facet maps to an element face


@needs_gmsh  # real Gmsh
def test_gmsh_box_mesh_quadratic(tmp_path):  # tet10 ordering and named faces from Gmsh
    m = gmsh.mesh_with_gmsh(GMSH, gmsh.box_geo(50, 10, 10), 4.0, tmp_path)  # mesh
    assert m.element_type == "C3D10"  # quadratic tets
    assert m.face_area("xmax") == pytest.approx(100, rel=1e-6)  # 10 x 10
    edges = ((0, 1), (1, 2), (2, 0), (0, 3), (1, 3), (2, 3))  # CalculiX mid-side order
    for conn in list(m.elements.values())[:50]:  # sample of elements
        for k, (a, b) in enumerate(edges):  # each edge
            pa, pb, pm = m.nodes[conn[a]], m.nodes[conn[b]], m.nodes[conn[4 + k]]  # points
            assert all(abs((pa[i] + pb[i]) / 2 - pm[i]) < 1e-6 for i in range(3))  # mid-side node in the middle


# ---- CalculiX against hand calculations ----------------------------------------------------------------
@needs_ccx  # real CalculiX
def test_cantilever_matches_beam_theory(tmp_path):  # tip deflection within 3 %
    mesh = gmsh.box_mesh(100, 10, 10, 2.5)  # incompatible-mode hexes
    st = calculix.StaticStudy(mesh, STEEL, [calculix.Fixture("xmin")], [calculix.Load("force", "xmax", (0, 0, -100))])  # set-up
    res = calculix.run_static(CCX, st, tmp_path)  # solve
    hand = handcalc.cantilever_end_load(100, 10, 10, 100, STEEL.youngs_mpa)  # beam theory
    assert res.ok, res.message  # solved
    assert res.values["max_displacement_mm"] == pytest.approx(hand["tip_deflection_mm"], rel=0.03)  # deflection
    assert res.values["max_von_mises_mpa"] == pytest.approx(hand["root_stress_mpa"], rel=0.15)  # stress near the root
    assert res.disclaimer == DISCLAIMER and res.limits  # honest labels always attached


@needs_ccx  # real CalculiX
def test_thermal_matches_series_resistance(tmp_path):  # conduction plus convection
    mat = calculix.MATERIALS["Aluminium 6063-T5 (heatsink)"]  # heatsink alloy
    mesh = gmsh.box_mesh(60, 40, 10, 5)  # block
    bcs = [calculix.ThermalBC("heat", "zmin", 2.0), calculix.ThermalBC("convection", "zmax", 25.0, 25.0)]  # 2 W in, 25 W/m²K out
    res = calculix.run_thermal(CCX, calculix.ThermalStudy(mesh, mat, bcs), tmp_path)  # solve
    hand = 25.0 + handcalc.conduction_rise(2.0, 10, 2400, mat.conductivity_w_mk) + handcalc.convection_rise(2.0, 2400, 25.0)  # series
    assert res.ok, res.message  # solved
    assert res.values["max_temperature_c"] == pytest.approx(hand, rel=0.01)  # within 1 %


def test_frd_reader_and_von_mises(tmp_path):  # fixed-width .frd parsing
    frd = tmp_path / "x.frd"  # sample file
    frd.write_text(" -4  DISP        4    1\n -1         1 1.00000E-01 0.00000E+00-2.00000E-01\n -3\n", encoding="utf-8")  # one node
    blocks = calculix.read_frd(frd)  # parse
    assert blocks["DISP"][1] == (0.1, 0.0, -0.2)  # values
    assert calculix.von_mises((100, 0, 0, 0, 0, 0)) == pytest.approx(100)  # uniaxial
    assert calculix.von_mises((0, 0, 0, 50, 0, 0)) == pytest.approx(50 * 3 ** 0.5)  # pure shear


def test_too_big_mesh_is_refused():  # memory budget check before running
    mesh = gmsh.Mesh(nodes={i: (0.0, 0.0, 0.0) for i in range(1, 600_001)})  # 1.8 M unknowns
    res = calculix.run_static("ccx", calculix.StaticStudy(mesh, STEEL), Path("."))  # never starts the solver
    assert not res.ok and "too large" in res.message  # refused with a reason


# ---- Elmer (files only; ElmerSolver is not in the cloud image) ------------------------------------------
def test_elmer_files(tmp_path):  # mesh folder and case file are written correctly
    mesh = gmsh.box_mesh(20, 10, 5, 5)  # small block
    study = elmer.ElmerThermalStudy(mesh, STEEL, [calculix.ThermalBC("temperature", "xmin", 20), calculix.ThermalBC("heat", "xmax", 1)],  # set-up
                                    transient=True, time_step_s=2, steps=10)  # transient
    names = ["xmin", "xmax"]  # boundaries
    elmer.write_mesh(mesh, tmp_path / "mesh", names)  # mesh
    sif = elmer.write_sif(study, names, tmp_path / "case.sif").read_text()  # case
    header = (tmp_path / "mesh" / "mesh.header").read_text().split()  # counts
    assert header[:3] == [str(len(mesh.nodes)), str(len(mesh.elements)), "4"]  # 2 facets per end face
    assert "Simulation Type = Transient" in sif and "Coordinate Scaling = 0.001" in sif  # transient in metres
    assert "Temperature = 293.15" in sif  # 20 °C in kelvin
    assert "Heat Flux = 20000" in sif  # 1 W over 50 mm² = 20 kW/m²


# ---- OpenFOAM ---------------------------------------------------------------------------------------------
def test_cfd_case_files_and_limits(tmp_path):  # dictionaries and the cell cap
    st = openfoam.BoxFlowStudy((300, 200, 400), (10, 10, 10), openfoam.Vent("xmin", (50, 50), (150, 150)), openfoam.Vent("zmax"), 2.0)  # cabinet
    openfoam.write_case(st, tmp_path)  # write
    assert "boxToFace" in (tmp_path / "system" / "topoSetDict").read_text()  # vents cut from walls
    assert "kOmegaSST" in (tmp_path / "constant" / "turbulenceProperties").read_text()  # Re > 2300 picks turbulence
    big = openfoam.BoxFlowStudy((1, 1, 1), (200, 200, 100), openfoam.Vent("xmin"), openfoam.Vent("xmax"))  # 4 M cells
    res = openfoam.run_box_flow({}, big, tmp_path / "big")  # refused before running
    assert not res.ok and "3,000,000" in res.message  # cap stated
    assert estimate_cfd_memory(3_000_000, True).gigabytes < 10  # cap fits the solver budget


@needs_foam  # real OpenFOAM
def test_duct_flow_conserves_mass(tmp_path):  # laminar duct: outflow equals inflow
    st = openfoam.BoxFlowStudy((200, 50, 50), (30, 8, 8), openfoam.Vent("xmin"), openfoam.Vent("xmax"), 0.3, 300)  # duct
    res = openfoam.run_box_flow(FOAM, st, tmp_path / "case")  # solve
    assert res.ok, res.message + res.log[-500:]  # solved
    assert isinstance(res.history, dict) and res.history.get("p")  # residual history per field
    assert res.field_data["speed_mid_plane"]  # mid-plane speed for the plot
    assert res.values["flow_rate_m3_h"] == pytest.approx(0.3 * 0.05 * 0.05 * 3600, rel=0.01)  # mass conserved
    hand = handcalc.duct_pressure_drop(200, 50, 50, 0.3)["pressure_drop_pa"]  # fully developed flow
    assert hand < res.values["pressure_drop_pa"] < 6 * hand  # higher than fully developed (entrance region), same order


# ---- studies -----------------------------------------------------------------------------------------------
def test_study_round_trip_and_out_of_date(tmp_path):  # save, load and CAD-change detection
    s = studies.default_study("thermal")  # example
    path = studies.save_studies([s], tmp_path / "studies.json")  # save
    assert studies.load_studies(path)[0] == s  # same back
    step = tmp_path / "part.step"  # fake CAD file
    step.write_text("v1")  # first version
    s2 = studies.Study("P", geometry="step", step_file="part.step", last_values={"x": 1.0}, step_hash=studies.file_hash(step))  # solved
    assert not studies.is_out_of_date(s2, tmp_path)  # unchanged
    step.write_text("v2")  # CAD edited
    assert studies.is_out_of_date(s2, tmp_path)  # flagged


def test_convergence_verdict_words():  # plain verdicts
    assert "Not checked" in convergence_verdict([1.0])  # one level
    assert "Converged" in convergence_verdict([100.0, 101.0])  # 1 %
    assert "Not converged" in convergence_verdict([100.0, 120.0])  # 20 %


@needs_ccx  # real CalculiX
def test_study_runs_with_builtin_mesher_and_hand_check(tmp_path):  # dispatch without Gmsh
    s = studies.default_study("static")  # cantilever
    s.mesher = "builtin"  # no Gmsh needed
    res = studies.run_study(s, studies.EngineSet(ccx=CCX), tmp_path)  # solve
    assert res.ok and res.points  # positions attached for the plot
    assert res.values["max_displacement_mm"] == pytest.approx(studies.hand_check(s)["tip_deflection_mm"], rel=0.03)  # beam theory


# ---- signal integrity ---------------------------------------------------------------------------------------
def test_microstrip_and_stripline_impedance():  # against published calculator values
    ms = tl.Stackup("microstrip", 0.2, 4.3, 0.035)  # 1 oz on 0.2 mm FR-4
    assert tl.trace_impedance(0.35, ms).z0 == pytest.approx(50, abs=2.5)  # about 50 ohm
    sl = tl.Stackup("stripline", 0.4, 4.3, 0.035)  # buried
    assert tl.trace_impedance(0.12, sl).z0 == pytest.approx(50, abs=3)  # about 50 ohm
    w = tl.width_for_impedance(50, ms)  # inverse
    assert tl.trace_impedance(w, ms).z0 == pytest.approx(50, abs=0.1)  # round trip
    assert tl.trace_impedance(0.3, ms).delay_ps_per_mm == pytest.approx(6.0, abs=0.3)  # FR-4 outer layer delay


def test_crosstalk_falls_with_spacing():  # wider spacing, less coupling
    ms = tl.Stackup()  # default
    near = tl.near_end_crosstalk(0.3, 0.2, ms, 100, 500).next_saturated  # close
    far = tl.near_end_crosstalk(0.3, 1.0, ms, 100, 500).next_saturated  # apart
    assert 0 < far < near < 0.2  # sensible range and order


def test_eye_mismatch_closes_eye():  # reflections from an unterminated long line shrink the eye
    import dataclasses  # copy with changes
    mask = tl.MASKS["USB 2.0 High Speed (480 Mb/s)"]  # terminated interface
    good = tl.eye_diagram(45, 100, 6.0, mask, 80)  # matched
    bad = tl.eye_diagram(90, 300, 6.0, dataclasses.replace(mask, load_ohm=1e6, source_ohm=10), 80)  # mismatched and open
    assert good.passes  # matched line passes
    assert bad.width_ui < good.width_ui  # mismatch adds jitter
    assert "not the official compliance mask" in good.note  # honest label


def test_touchstone_round_trip(tmp_path):  # write then read an s2p
    sp = touchstone.SParams(2, 50.0, [1e9, 2e9], [[[0.1 + 0j, 0.9 + 0j], [0.9 + 0j, 0.1 + 0j]], [[0.2 + 0j, 0.8 + 0j], [0.8 + 0j, 0.2 + 0j]]])  # data
    back = touchstone.read_touchstone(touchstone.write_touchstone(sp, tmp_path / "x.s2p"))  # round trip
    assert back.freqs == [1e9, 2e9]  # frequencies
    assert abs(back.s[1][1][0] - 0.8) < 1e-9  # S21 at 2 GHz
    assert touchstone.channel_summary(back, 1.5e9)["insertion_loss_db"] == pytest.approx(-20 * __import__("math").log10(0.85), rel=1e-6)  # interpolated


def test_inductance_and_openems_script(tmp_path):  # closed form and generated script
    res = fasthenry.quick_inductance(fasthenry.TracePath([(0, 0, 0), (20, 0, 0)], 0.3, 0.035))  # 20 mm trace
    assert 15 < res.values["inductance_nh"] < 25  # about 1 nH/mm
    fasthenry.write_inp(fasthenry.TracePath([(0, 0, 0), (10, 0, 0)]), (1e6, 1e6), tmp_path / "t.inp")  # FastHenry file
    assert ".external N1 N2" in (tmp_path / "t.inp").read_text()  # port line
    zc = tmp_path / "Zc.mat"  # sample output
    zc.write_text("Impedance matrix for frequency = 1e+06 1 x 1\n  0.0123 +0.0628j\n")  # 10 nH at 1 MHz
    assert fasthenry.read_zc(zc)[0][1].imag == pytest.approx(0.0628)  # parsed
    script = openems.write_script(openems.LineModel(0.35, 30, tl.Stackup(), victim_gap_mm=0.3), tmp_path).read_text()  # script
    compile(script, "line.py", "exec")  # valid Python
    assert "AddMSLPort(4" in script  # victim ports for crosstalk


def test_su2_config(tmp_path):  # second CFD engine config
    cfg = su2.write_config(su2.DuctStudy((200, 50, 50)), tmp_path / "d.cfg").read_text()  # write
    assert "INC_NAVIER_STOKES" in cfg and "MARKER_OUTLET= ( outlet, 0.0 )" in cfg  # incompressible duct


# ---- workspaces (headless Qt) -------------------------------------------------------------------------------
@pytest.fixture  # shared window
def window(qtbot, tmp_path, monkeypatch):  # same set-up as test_ui.py
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    project = Project.create(tmp_path / "proj", "Analysis test")  # new project
    win = MainWindow(AppContext(project, Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no save prompt
    qtbot.addWidget(win)  # cleanup
    return win  # window


def test_analysis_workspace_opens_and_edits_undo(window):  # real workspace page, study edits undo in one step
    window.open_workspace("analysis")  # switch
    page = window.pages["analysis"]  # page
    assert type(page).__module__ == "axiom.workspaces.analysis"  # not the placeholder
    assert DISCLAIMER in [w.text() for w in page.findChildren(__import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel)]  # banner shown
    before = len(page.studies)  # one example study
    page.new_study("thermal")  # add one
    assert len(page.studies) == before + 1 and page.study.kind == "thermal"  # added and active
    window.ctx.project.undo.undo()  # Ctrl Z
    assert len(page.studies) == before  # gone again
    assert page.store_path.exists()  # saved in the project


@needs_ccx  # real CalculiX
def test_analysis_workspace_runs_static(window, qtbot):  # Run button path end to end
    window.open_workspace("analysis")  # switch
    page = window.pages["analysis"]  # page
    page.set_value("mesher", lambda: setattr(page.study, "mesher", "builtin"))  # no Gmsh needed
    page.set_value("mesh size", lambda: setattr(page.study, "mesh_size_mm", 5.0))  # quick
    page.run(False)  # start
    qtbot.waitUntil(lambda: page.worker is None, timeout=120000)  # wait for the signal to arrive
    assert page.study.last_values["max_displacement_mm"] > 0  # result stored
    assert any(r.workspace == "analysis" for r in window.ctx.project.model.runs.values())  # run recorded with engine and limits
    assert page.map.values  # result map has data
    assert page.table.rowCount() >= 3  # table filled with hand checks


def test_si_workspace_quick_checks(window, tmp_path):  # quick checks, eye, undo and S-parameters
    window.open_workspace("si")  # switch
    page = window.pages["si"]  # page
    assert type(page).__module__ == "axiom.workspaces.signal_integrity"  # not the placeholder
    results = page.run_quick()  # compute
    assert len(results) == len(page.nets()) and all("z_ohm" in r for r in results)  # every net checked
    assert any(r.workspace == "si" for r in window.ctx.project.model.runs.values())  # run recorded
    page.net_table.selectRow(0)  # first net
    page._show_selected()  # details and eye
    assert "Impedance" in page.details.text()  # inspector filled
    page.add_net()  # new row
    n = len(page.nets())  # count
    window.ctx.project.undo.undo()  # Ctrl Z
    assert len(page.nets()) == n - 1  # removed again
    sp = touchstone.SParams(2, 50.0, [1e9], [[[0.1 + 0j, 0.9 + 0j], [0.9 + 0j, 0.1 + 0j]]])  # tiny file
    loaded = page.open_touchstone(str(touchstone.write_touchstone(sp, tmp_path / "c.s2p")))  # load
    assert loaded is not None and page.sweep.series  # plotted
    assert page.run_inductance().ok  # closed form when FastHenry is missing
