"""Elmer FEM adapter for steady and transient heat transfer.

Writes an Elmer mesh folder (mesh.header/nodes/elements/boundary) straight from Axiom's mesh, a .sif case file,
runs ElmerSolver and reads the SaveScalars table (max/min temperature per step).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # version text
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from .calculix import Material, ThermalBC  # shared material and boundary records
from .gmsh import Mesh  # mesh with named faces
from .solver import StudyResult, estimate_fem_memory, run_process, tail  # shared helpers

ELMER_TYPES = {"C3D4": 504, "C3D10": 510, "C3D8I": 808, "C3D8": 808}  # Elmer volume element codes
ELMER_FACE_TYPES = {3: 303, 6: 306, 4: 404}  # Elmer boundary element codes by node count

TRANSIENT_LIMITS = [  # what an Elmer heat result does not model
    "Conduction with fixed convection coefficients; the air flow itself is not solved (use CFD for that).",  # convection
    "Radiation and contact resistance between parts are ignored.",  # missing physics
    "Material properties are constant with temperature.",  # material
    "Time-step size affects transient accuracy; halve it and compare if the curve matters.",  # time stepping
]  # end limits


@dataclass  # plain record
class ElmerThermalStudy:  # steady or transient heat transfer
    mesh: Mesh  # solid mesh (mm)
    material: Material  # one material
    bcs: list[ThermalBC] = field(default_factory=list)  # boundary conditions
    initial_c: float = 25.0  # starting temperature
    transient: bool = False  # False = steady state
    time_step_s: float = 1.0  # step size for transients
    steps: int = 100  # number of steps for transients


def write_mesh(mesh: Mesh, folder: Path, face_names: list[str]) -> Path:  # Elmer mesh files; boundaries numbered by face_names
    folder.mkdir(parents=True, exist_ok=True)  # make sure the folder exists
    vtype = ELMER_TYPES[mesh.element_type]  # volume code
    with open(folder / "mesh.nodes", "w", encoding="utf-8") as f:  # node file: id partition x y z
        for nid, (x, y, z) in sorted(mesh.nodes.items()):  # each node
            f.write(f"{nid} -1 {x:.9g} {y:.9g} {z:.9g}\n")  # one line
    with open(folder / "mesh.elements", "w", encoding="utf-8") as f:  # element file: id body type nodes
        for eid, conn in sorted(mesh.elements.items()):  # each element
            f.write(f"{eid} 1 {vtype} " + " ".join(str(n) for n in conn) + "\n")  # one line
    bcount = 0  # boundary element counter
    types: dict[int, int] = {vtype: len(mesh.elements)}  # element type counts for the header
    with open(folder / "mesh.boundary", "w", encoding="utf-8") as f:  # boundary file: id tag parent1 parent2 type nodes
        for tag, name in enumerate(face_names, start=1):  # each named face gets a boundary number
            for eid, _fnum, facet in mesh.faces_on(name):  # each facet with its parent element
                bcount += 1  # next id
                btype = ELMER_FACE_TYPES[len(facet)]  # code
                types[btype] = types.get(btype, 0) + 1  # count it
                f.write(f"{bcount} {tag} {eid} 0 {btype} " + " ".join(str(n) for n in facet) + "\n")  # one line
    with open(folder / "mesh.header", "w", encoding="utf-8") as f:  # header file
        f.write(f"{len(mesh.nodes)} {len(mesh.elements)} {bcount}\n{len(types)}\n")  # counts
        for code, count in types.items():  # each element type
            f.write(f"{code} {count}\n")  # one line
    return folder  # mesh folder


def write_sif(study: ElmerThermalStudy, face_names: list[str], path: Path) -> Path:  # Elmer case file in SI units
    m = study.material  # short name
    sim_type = "Transient" if study.transient else "Steady state"  # simulation type
    lines = ["Header", '  Mesh DB "." "mesh"', "End", "",  # mesh folder
             "Simulation", "  Max Output Level = 4", "  Coordinate System = Cartesian 3D",  # basics
             "  Coordinate Scaling = 0.001", f"  Simulation Type = {sim_type}",  # mm -> m
             "  Steady State Max Iterations = 1", "  Output Intervals = 1"]  # one linear solve
    if study.transient:  # time stepping
        lines += ["  Timestepping Method = BDF", "  BDF Order = 2",  # second-order backward differences
                  f"  Timestep Sizes = {study.time_step_s}", f"  Timestep Intervals = {study.steps}"]  # step and count
    lines += ['  Post File = "case.vtu"', "End", "",  # ParaView-format result file
              "Constants", "  Stefan Boltzmann = 5.670374419e-08", "End", "",  # constants
              "Body 1", "  Equation = 1", "  Material = 1", "  Initial Condition = 1", "End", "",  # one body
              "Equation 1", "  Active Solvers(2) = 1 2", "End", "",  # heat solver plus scalars
              "Material 1", f"  Density = {m.density_kg_m3}", f"  Heat Conductivity = {m.conductivity_w_mk}",  # properties
              f"  Heat Capacity = {m.specific_heat_j_kgk}", "End", "",  # heat capacity
              "Initial Condition 1", f"  Temperature = {study.initial_c + 273.15}", "End", "",  # start temperature in K
              "Solver 1", '  Equation = "Heat Equation"', '  Variable = "Temperature"', '  Procedure = "HeatSolve" "HeatSolver"',  # heat solver
              '  Linear System Solver = "Iterative"', '  Linear System Iterative Method = "BiCGStab"',  # Krylov solver
              "  Linear System Max Iterations = 2000", "  Linear System Convergence Tolerance = 1.0e-10",  # tolerance
              '  Linear System Preconditioning = "ILU0"', "  Stabilize = True", "End", "",  # preconditioner
              "Solver 2", '  Exec Solver = "After Timestep"', '  Equation = "SaveScalars"',  # max/min table
              '  Procedure = "SaveData" "SaveScalars"', '  Filename = "scalars.dat"',  # output file
              '  Variable 1 = "Temperature"', '  Operator 1 = "max"', '  Variable 2 = "Temperature"', '  Operator 2 = "min"',  # values
              "End", ""]  # end solver
    for tag, name in enumerate(face_names, start=1):  # one boundary condition per named face
        bcs = [bc for bc in study.bcs if bc.face == name]  # conditions on this face
        lines += [f"Boundary Condition {tag}", f"  Target Boundaries(1) = {tag}", f'  Name = "{name}"']  # header
        for bc in bcs:  # each condition
            if bc.kind == "temperature":  # fixed temperature
                lines.append(f"  Temperature = {bc.value + 273.15}")  # kelvin
            elif bc.kind == "heat":  # total power over the face
                area_m2 = study.mesh.face_area(name) * 1e-6  # mm² -> m²
                lines.append(f"  Heat Flux = {bc.value / area_m2 if area_m2 else 0.0:.9g}")  # W/m²
            elif bc.kind == "convection":  # film to ambient
                lines += [f"  Heat Transfer Coefficient = {bc.value}", f"  External Temperature = {bc.ambient_c + 273.15}"]  # h and ambient
        lines += ["End", ""]  # end boundary
    path.write_text("\n".join(lines), encoding="utf-8")  # save
    (path.parent / "ELMERSOLVER_STARTINFO").write_text(path.name + "\n1\n", encoding="utf-8")  # tells ElmerSolver which case
    return path  # file path


def read_scalars(path: Path) -> list[tuple[float, float]]:  # (max K, min K) for each saved step
    rows = []  # result
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():  # each row
        nums = [float(v) for v in line.split()]  # numbers
        if len(nums) >= 2:  # max and min (time may come first in some versions)
            rows.append((nums[-2], nums[-1]))  # last two columns are our two operators
    return rows  # table


def elmer_version(exe: str) -> str:  # "Elmer 9.0"
    try:  # the program may be broken
        out = run_process([exe, "-v"], Path.cwd(), memory_gb=1, timeout_s=30).output  # ask for the version
        m = re.search(r"Version:\s*([\d.]+)", out)  # find the number
        return f"Elmer {m.group(1)}" if m else "Elmer"  # label
    except Exception:  # could not run
        return "Elmer"  # unknown version


def run_thermal(exe: str, study: ElmerThermalStudy, workdir: Path, memory_gb: float = 10.0,  # full Elmer run
                should_stop=None, on_line=None) -> StudyResult:  # stop flag and live log
    engine = elmer_version(exe)  # label
    limits = list(TRANSIENT_LIMITS)  # limits
    est = estimate_fem_memory(study.mesh.unknowns(1), memory_gb)  # memory check
    if not est.allowed:  # too big
        return StudyResult(False, engine, "Medium", limits, message="Mesh too large. " + est.note)  # refuse
    names = sorted({bc.face for bc in study.bcs} | set(study.mesh.facets))  # every named face becomes a boundary
    write_mesh(study.mesh, workdir / "mesh", names)  # mesh folder
    sif = write_sif(study, names, workdir / "case.sif")  # case file
    outcome = run_process([exe, sif.name], workdir, memory_gb=memory_gb, should_stop=should_stop, on_line=on_line)  # run
    scalars = workdir / "scalars.dat"  # table
    if outcome.cancelled or outcome.returncode != 0 or not scalars.exists():  # failed
        msg = "Stopped by the user." if outcome.cancelled else "ElmerSolver reported an error (see the log)."  # why
        return StudyResult(False, engine, "Medium", limits, log=tail(outcome.output), message=msg)  # say so
    rows = read_scalars(scalars)  # per-step table
    tmax = [r[0] - 273.15 for r in rows]  # °C
    tmin = [r[1] - 273.15 for r in rows]  # °C
    fidelity = "High" if study.mesh.order == 2 else "Medium"  # mesh order
    return StudyResult(True, engine, fidelity, limits,  # success
                       {"max_temperature_c": tmax[-1], "min_temperature_c": tmin[-1]},  # final values
                       {"max_temperature_c": "°C", "min_temperature_c": "°C"},  # units
                       history={"max_temperature_c": tmax}, log=tail(outcome.output),  # curve over time
                       files=[str(sif), str(workdir / "case.vtu")], message="Solved.")  # files
