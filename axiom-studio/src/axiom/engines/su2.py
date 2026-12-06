"""SU2 adapter (second CFD engine): incompressible duct flow on a Gmsh mesh, read from SU2's history.csv.

OpenFOAM is the main CFD engine. SU2 is offered as a cross-check for simple ducts.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import csv  # history file
from dataclasses import dataclass  # simple record
from pathlib import Path  # file paths

from .solver import StudyResult, run_process, tail  # shared helpers

SU2_LIMITS = [  # what the SU2 result does not model
    "Laminar, incompressible, isothermal duct flow only in this study type.",  # physics
    "Structured hexahedral mesh from Gmsh (straight box duct only); check the result with a finer mesh.",  # mesh
]  # end limits


@dataclass  # plain record
class DuctStudy:  # straight rectangular duct, inlet at x = 0
    size_mm: tuple[float, float, float]  # length, width, height
    velocity_m_s: float = 0.5  # inlet speed
    mesh_size_mm: float = 5.0  # Gmsh target size
    iterations: int = 2000  # maximum iterations


def duct_geo(st: DuctStudy) -> str:  # Gmsh script with SU2 marker names: structured hexahedra
    """Hex cells extruded along the duct. Tetrahedra gave pressure drops 3 to 12 times too high at
    practical sizes (SU2's finite volumes on coarse tets), so the duct is meshed with hexes instead."""  # why hexes
    lx, ly, lz = (v / 1000 for v in st.size_mm)  # size in metres
    h = st.mesh_size_mm / 1000  # target cell size in metres
    ny, nz = max(10, round(ly / h)), max(10, round(lz / h))  # at least 10 cells across, so the velocity profile is resolved
    nx = max(20, round(lx / max(h, min(ly, lz) / ny * 2.5)))  # cells along the flow (stretched up to 2.5:1, the flow changes slowly that way)
    return "\n".join([  # script lines
        f"Point(1) = {{0, 0, 0}}; Point(2) = {{0, {ly}, 0}}; Point(3) = {{0, {ly}, {lz}}}; Point(4) = {{0, 0, {lz}}};",  # inlet corners
        "Line(1) = {1, 2}; Line(2) = {2, 3}; Line(3) = {3, 4}; Line(4) = {4, 1};",  # inlet edges
        "Curve Loop(1) = {1, 2, 3, 4}; Plane Surface(1) = {1};",  # inlet face
        f"Transfinite Curve{{1, 3}} = {ny + 1}; Transfinite Curve{{2, 4}} = {nz + 1};",  # cells across
        "Transfinite Surface{1}; Recombine Surface{1};",  # quads on the inlet
        f"out[] = Extrude {{{lx}, 0, 0}} {{ Surface{{1}}; Layers{{{nx}}}; Recombine; }};",  # hexes along the duct
        'Physical Surface("inlet") = {1}; Physical Surface("outlet") = {out[0]};',  # ends
        'Physical Surface("wall") = {out[2], out[3], out[4], out[5]}; Physical Volume("fluid") = {out[1]};',  # sides and fluid
    ]) + "\n"  # Gmsh ignores a last line without a newline (gave a mesh with no cells)


def write_config(st: DuctStudy, path: Path, mesh_name: str = "duct.su2") -> Path:  # SU2 configuration file
    lines = [  # key = value pairs
        "SOLVER= INC_NAVIER_STOKES", "KIND_TURB_MODEL= NONE", "MATH_PROBLEM= DIRECT",  # laminar incompressible
        "INC_DENSITY_MODEL= CONSTANT", "INC_ENERGY_EQUATION= NO", "INC_DENSITY_INIT= 1.2", f"INC_VELOCITY_INIT= ( {st.velocity_m_s}, 0.0, 0.0 )",  # isothermal air
        "INC_NONDIM= DIMENSIONAL",  # solve in SI units, so every output (history, restart) is in Pa and m/s
        "INC_INLET_DAMPING= 0.1", "INC_OUTLET_DAMPING= 0.1", "REF_LENGTH= 1.0", "REF_AREA= 1.0",  # as in SU2's own laminar test cases
        "VISCOSITY_MODEL= CONSTANT_VISCOSITY", "MU_CONSTANT= 1.8e-05",  # air viscosity
        "INC_INLET_TYPE= VELOCITY_INLET", f"MARKER_INLET= ( inlet, 293.15, {st.velocity_m_s}, 1.0, 0.0, 0.0 )",  # inlet
        "INC_OUTLET_TYPE= PRESSURE_OUTLET", "MARKER_OUTLET= ( outlet, 0.0 )", "MARKER_HEATFLUX= ( wall, 0.0 )",  # outlet and walls
        "MARKER_ANALYZE= ( inlet, outlet )", "MARKER_ANALYZE_AVERAGE= AREA", "MARKER_MONITORING= ( wall )",  # monitored surfaces
        "NUM_METHOD_GRAD= GREEN_GAUSS", "CFL_NUMBER= 100", "TIME_DISCRE_FLOW= EULER_IMPLICIT", "CONV_NUM_METHOD_FLOW= FDS", "MUSCL_FLOW= YES",  # numerics
        "LINEAR_SOLVER= FGMRES", "LINEAR_SOLVER_PREC= ILU", "LINEAR_SOLVER_ITER= 10", "LINEAR_SOLVER_ERROR= 1E-6",  # linear solver
        f"ITER= {st.iterations}", "CONV_FIELD= SURFACE_PRESSURE_DROP",  # stop when the pressure drop settles (absolute residuals start tiny at low speed and stopped the run after 5 iterations)
        "CONV_STARTITER= 100", "CONV_CAUCHY_ELEMS= 100", "CONV_CAUCHY_EPS= 1E-6",  # at least 100 iterations, then 100 iterations without change
        f"MESH_FILENAME= {mesh_name}", "MESH_FORMAT= SU2", "TABULAR_FORMAT= CSV", "OUTPUT_FILES= (RESTART_ASCII, PARAVIEW, SURFACE_PARAVIEW)",  # files
        "SCREEN_OUTPUT= (INNER_ITER, RMS_PRESSURE, RMS_VELOCITY-X)",  # console columns
        "HISTORY_OUTPUT= (ITER, RMS_RES, FLOW_COEFF)", "CONV_FILENAME= history",  # history columns
    ]  # end lines
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")  # save
    return path  # file path


def read_history(path: Path) -> list[dict[str, float]]:  # rows of history.csv
    rows = []  # result
    with open(path, newline="", encoding="utf-8") as fh:  # open
        for row in csv.DictReader(fh):  # each row
            clean = {}  # numeric values
            for k, v in row.items():  # each column
                try:  # skip non-numbers
                    clean[k.strip().strip('"')] = float(v)  # store
                except (TypeError, ValueError):  # text
                    pass  # ignore
            rows.append(clean)  # keep
    return rows  # table


def run(gmsh_exe: str, su2_exe: str, st: DuctStudy, workdir: Path, memory_gb: float = 10.0, should_stop=None, on_line=None) -> StudyResult:  # full run
    workdir.mkdir(parents=True, exist_ok=True)  # folder
    geo = workdir / "duct.geo"  # mesh script
    geo.write_text(duct_geo(st), encoding="utf-8")  # save
    g = run_process([gmsh_exe, str(geo), "-3", "-format", "su2", "-o", str(workdir / "duct.su2")], workdir, memory_gb=4)  # mesh
    if g.returncode != 0:  # failed
        return StudyResult(False, "SU2", "Medium", list(SU2_LIMITS), log=tail(g.output), message="Gmsh could not mesh the duct.")  # say so
    cfg = write_config(st, workdir / "duct.cfg")  # config
    out = run_process([su2_exe, cfg.name], workdir, memory_gb=memory_gb, should_stop=should_stop, on_line=on_line)  # solve
    hist = workdir / "history.csv"  # history
    if out.cancelled or out.returncode != 0 or not hist.exists():  # failed
        return StudyResult(False, "SU2", "Medium", list(SU2_LIMITS), log=tail(out.output), message="SU2 failed (see the log).")  # say so
    rows = read_history(hist)  # table
    last = rows[-1] if rows else {}  # final row
    dp = -next((v for k, v in last.items() if "Pressure_Drop" in k or "PRESSURE_DROP" in k.upper()), 0.0)  # SU2 reports outlet minus inlet; Axiom shows inlet minus outlet (positive)
    resid = next((v for k, v in last.items() if "rms[P]" in k), 0.0)  # pressure residual (log10)
    return StudyResult(True, "SU2", "Medium", list(SU2_LIMITS), {"pressure_drop_pa": dp, "log10_pressure_residual": resid},  # success
                       {"pressure_drop_pa": "Pa", "log10_pressure_residual": ""}, log=tail(out.output), files=[str(cfg), str(hist)], message="Solved.")  # files
