"""Simulation advisor: rule-based pre-fill of a static study from a CAD part, face matching, and a real run on the part (Gmsh + CalculiX, skipped when they are not installed)."""  # module purpose

import math  # hand calculations

import pytest  # tests

pytest.importorskip("OCP")  # the kernel is optional

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder  # primitives
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry

from axiom.engines import calculix, studies  # solver adapter and study records
from axiom.engines import gmsh as gm  # mesher
from axiom.engines import sim_advisor as adv  # engine under test
from axiom.engines.discovery import find_engine  # engine paths
from axiom.engines.picking import Topology  # numbered faces


def box(x, y, z, at=(0, 0, 0)):  # box from a corner
    return BRepPrimAPI_MakeBox(gp_Pnt(*at), x, y, z).Shape()  # solid


def drilled_plate():  # 60 x 40 x 6 plate with two 6 mm bolt holes along z
    s = box(60, 40, 6)  # plate
    for x in (10.0, 50.0):  # two holes
        s = BRepAlgoAPI_Cut(s, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, 20, -1), gp_Dir(0, 0, 1)), 3.0, 8.0).Shape()).Shape()  # drill
    return s  # part


def face_of(topo, normal, which="min"):  # index of the planar face with an outward normal
    return [f.index for f in topo.faces if f.normal and f.normal == pytest.approx(normal, abs=1e-9)][0]  # first match


def test_beam_rule_fixes_one_end_loads_the_other_and_takes_the_material():  # 100 x 10 x 10 steel bar along x
    bar = box(100, 10, 10)  # bar
    p = adv.propose_static(bar, "Steel", force_n=100.0)  # proposal
    topo = Topology(bar)  # numbering
    assert p.rule == "beam" and p.complete and p.beam_axis == "x" and p.load_axis == "z"  # recognised
    assert [f.face for f in p.fixtures] == [face_of(topo, (-1, 0, 0))]  # the x = 0 end is fixed
    assert p.loads[0].face == face_of(topo, (1, 0, 0)) and p.loads[0].vector == (0.0, 0.0, -100.0)  # the free end pushed down by 100 N
    assert p.material == "Structural steel S235" and p.limits and "placeholder" in " ".join(p.limits).lower()  # material and limits
    assert any("Thinnest wall about 10.00 mm" in h for h in p.hints)  # thickness estimate in the hints
    assert 1.0 <= p.mesh_size_mm <= 5.0  # at least two elements through 10 mm, not absurdly fine
    assert any("tetrahedra" in h and "unknowns" in h for h in p.hints)  # size and memory estimate
    vertical = adv.propose_static(box(10, 10, 100), "Steel")  # standing bar
    assert vertical.beam_axis == "z" and vertical.load_axis == "x"  # load across a vertical bar


def test_other_rules_and_user_picks():  # bolted plate, base block, picks, nothing
    plate = drilled_plate()  # two holes
    p = adv.propose_static(plate, "Aluminium 6061")  # proposal
    topo = Topology(plate)  # numbering
    assert p.rule == "bolted" and len(p.fixtures) == 2 and all(topo.faces[f.face].type == "cylinder" for f in p.fixtures)  # holes fixed
    assert [ld.kind for ld in p.loads] == ["force", "gravity"] and p.loads[1].magnitude == 9.81  # push and weight
    assert p.material == "Aluminium 6061-T6"  # mapped
    block = box(40, 40, 20)  # squat block: not a beam, no holes
    b = adv.propose_static(block, "ABS")  # proposal
    bt = Topology(block)  # numbering
    assert b.rule == "base" and b.fixtures[0].face == face_of(bt, (0, 0, -1)) and b.loads[0].face == face_of(bt, (0, 0, 1)) and b.loads[0].vector == (0.0, 0.0, -100.0)  # bottom fixed, top pushed
    top, front = face_of(bt, (0, 0, 1)), face_of(bt, (0, -1, 0))  # picks
    c = adv.propose_static(block, "Steel", picks={"fixed": [front], "load": [top]}, force_n=50.0)  # user choice
    assert c.rule == "picks" and c.fixtures[0].face == front and c.loads[0].vector == (0.0, 0.0, -50.0)  # pushes into the part
    sphere_like = BRepPrimAPI_MakeCylinder(5.0, 5.0).Shape()  # round puck: no rule fits
    assert adv.propose_static(sphere_like, "Steel").rule in ("base", "none")  # honest fallback
    assert adv.material_for("PETG")[0] == "PLA (3D printed, rough)" and "stand in" in adv.material_for("PETG")[1]  # stand-in is said out loud
    assert adv.material_for("Unobtainium")[0] == "Structural steel S235" and "not in the Analysis table" in adv.material_for("Unobtainium")[1]  # unknown


def test_proposal_becomes_an_analysis_study_that_saves_and_loads(tmp_path):  # pre-filled study
    p = adv.propose_static(box(100, 10, 10), "Steel")  # beam
    st = adv.to_study(p, "cad/part.step", "Bar")  # study
    assert st.geometry == "step" and st.step_file == "cad/part.step" and st.kind == "static" and st.material == "Structural steel S235"  # linked to the CAD file
    assert st.fixtures == [{"face": f"face_{p.fixtures[0].face + 1}", "kind": "fixed"}] and st.loads[0]["vector"] == [0.0, 0.0, -100.0]  # names Gmsh gives faces
    studies.save_studies([st], tmp_path / "studies.json")  # persist
    again = studies.load_studies(tmp_path / "studies.json")[0]  # read back
    assert again.fixtures == st.fixtures and again.loads == st.loads and again.mesh_size_mm == st.mesh_size_mm  # unchanged
    calculix.Fixture(**again.fixtures[0])  # the engine accepts the record as stored


def test_faces_are_matched_to_mesh_surfaces_by_geometry():  # built-in box mesh names faces xmin..zmax
    bar = box(100, 10, 10)  # same bar
    topo = Topology(bar)  # numbering
    mesh = gm.box_mesh(100, 10, 10, 5.0)  # named like the box mesher
    fm = adv.resolve_face_names(mesh, topo)  # match
    assert fm[face_of(topo, (-1, 0, 0))] == "xmin" and fm[face_of(topo, (1, 0, 0))] == "xmax" and fm[face_of(topo, (0, 0, 1))] == "zmax"  # by area and position
    assert len(fm) == 6  # every face found


def test_beam_formula_numbers_by_hand():  # delta = P L^3 / (3 E I), I = b h^3 / 12
    p = adv.propose_static(box(100, 10, 10), "Steel")  # beam
    h = adv.beam_hand_check(box(100, 10, 10), p, 100.0, 210000.0)  # numbers
    assert h["inertia_mm4"] == pytest.approx(10 * 10 ** 3 / 12, rel=1e-9) and h["length_mm"] == pytest.approx(100.0)  # section
    assert h["tip_deflection_mm"] == pytest.approx(100.0 * 100.0 ** 3 / (3 * 210000.0 * 10 * 10 ** 3 / 12), rel=1e-6)  # about 0.1905 mm
    assert h["tip_deflection_mm"] == pytest.approx(0.190476, rel=1e-5)  # the number
    flat = adv.propose_static(box(100, 20, 5), "Steel")  # flat bar: bends about its weak axis when loaded along z
    hf = adv.beam_hand_check(box(100, 20, 5), flat, 100.0, 210000.0)  # numbers
    assert hf["inertia_mm4"] == pytest.approx(20 * 5 ** 3 / 12, rel=1e-9)  # thickness is along the load


def test_run_is_skipped_with_a_clear_message_without_the_engines(tmp_path):  # no Gmsh or no CalculiX
    p = adv.propose_static(box(100, 10, 10), "Steel")  # proposal
    r = adv.run_cad_static(box(100, 10, 10), p, studies.EngineSet(None, "ccx"), tmp_path)  # no Gmsh
    assert not r.result.ok and "Gmsh was not found" in r.result.message and r.mesh is None  # says so
    r2 = adv.run_cad_static(box(100, 10, 10), p, studies.EngineSet("gmsh", None), tmp_path)  # no solver
    assert not r2.result.ok and "CalculiX was not found" in r2.result.message  # says so
    r3 = adv.run_cad_static(box(100, 10, 10), adv.Proposal("none"), studies.EngineSet("gmsh", "ccx"), tmp_path)  # nothing to solve
    assert not r3.result.ok and "at least one support and one load" in r3.result.message  # says so


# ---- the real solver (skipped when Gmsh or CalculiX is missing) ------------------------------------
GMSH, CCX = find_engine("gmsh"), find_engine("ccx")  # installed engines
needs_fem = pytest.mark.skipif(not (GMSH and CCX), reason="Gmsh and CalculiX are not installed")  # skip marker


@needs_fem
def test_cantilever_from_the_real_step_matches_beam_theory(tmp_path):  # 100 x 10 x 10 steel bar, 100 N at the tip
    bar = box(100, 10, 10)  # part
    p = adv.propose_static(bar, "Steel", force_n=100.0)  # proposal
    p.mesh_size_mm = 2.5  # fine enough for 4 elements across 10 mm
    run = adv.run_cad_static(bar, p, studies.EngineSet(GMSH, CCX), tmp_path / "run")  # mesh the STEP and solve
    assert run.result.ok, run.result.message  # solved
    assert "CalculiX" in run.result.engine and run.mesh.element_type == "C3D10"  # quadratic tets from Gmsh
    assert run.hand["tip_deflection_mm"] == pytest.approx(0.190476, rel=1e-5)  # formula
    assert 0.97 <= run.hand["ratio_fea_to_hand"] <= 1.03, run.hand  # FEA agrees with beam theory (shear adds ~1 %, the clamped end face subtracts a few %)
    assert run.result.values["mass_kg"] == pytest.approx(100 * 10 * 10 * 7850 * 1e-9, rel=0.01)  # volume x density
    assert any("estimates" in s for s in run.result.limits)  # limits travel with the result
    assert all(adv.face_name(f.face) == run.face_map[f.face] for f in p.fixtures)  # Gmsh's face tags equal CAD index + 1


@needs_fem
def test_bolted_plate_runs_on_the_real_part(tmp_path):  # holes fixed, force on the big face, self weight
    plate = drilled_plate()  # part
    p = adv.propose_static(plate, "Aluminium 6061", force_n=200.0)  # proposal
    run = adv.run_cad_static(plate, p, studies.EngineSet(GMSH, CCX), tmp_path / "run")  # solve
    assert run.result.ok, run.result.message  # solved
    vol = 60 * 40 * 6 - 2 * math.pi * 9 * 6  # plate minus two holes, mm^3
    assert run.result.values["mass_kg"] == pytest.approx(vol * 2700 * 1e-9, rel=0.02)  # mesh volume x density
    assert 0 < run.result.values["max_displacement_mm"] < 1.0  # a stiff plate under 200 N moves a tiny amount
