"""Analysis studies without Qt: what a study holds, how it is saved, how it runs on the engines, and convergence checks.

The Analysis workspace is a view over these records, so everything here is testable headless.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import hashlib  # change detection for linked CAD files
import json  # saved studies
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # file paths
from typing import Callable  # callback types

from . import calculix, elmer, gmsh, handcalc, openfoam  # engines
from .solver import StudyResult, convergence_change, convergence_verdict  # shared helpers

STUDY_KINDS = ("static", "thermal", "cfd")  # structural, heat, air flow
KIND_TITLES = {"static": "Static (stress)", "thermal": "Thermal", "cfd": "Air flow (CFD)"}  # names shown to the user


@dataclass  # plain record
class Study:  # one analysis study (study tree root)
    name: str  # display name
    kind: str = "static"  # static, thermal or cfd
    geometry: str = "box"  # box or step
    size_mm: tuple[float, float, float] = (100.0, 10.0, 10.0)  # box size (also the CFD domain)
    step_file: str = ""  # project-relative STEP file when geometry is step
    step_hash: str = ""  # hash of the STEP file when last solved (out-of-date check)
    material: str = "Structural steel S235"  # material name from calculix.MATERIALS
    fixtures: list[dict] = field(default_factory=list)  # [{"face": "xmin", "kind": "fixed"}]
    loads: list[dict] = field(default_factory=list)  # [{"kind": "force", "face": "xmax", "vector": [0,0,-100], "magnitude": 0}]
    thermal_bcs: list[dict] = field(default_factory=list)  # [{"kind": "heat", "face": "zmin", "value": 5, "ambient_c": 25}]
    transient: bool = False  # thermal: time-dependent (Elmer)
    time_step_s: float = 5.0  # thermal transient step
    steps: int = 60  # thermal transient step count
    mesh_size_mm: float = 3.0  # target element size
    mesh_order: int = 2  # 1 linear, 2 quadratic
    mesher: str = "auto"  # auto (Gmsh if found), gmsh, netgen or builtin
    cfd_cells: tuple[int, int, int] = (30, 20, 40)  # CFD cells per axis
    inlet: dict = field(default_factory=lambda: {"face": "xmin", "lo": [0, 0], "hi": [0, 0]})  # inlet vent
    outlet: dict = field(default_factory=lambda: {"face": "xmax", "lo": [0, 0], "hi": [0, 0]})  # outlet vent
    inlet_velocity_m_s: float = 1.0  # CFD inlet speed
    iterations: int = 500  # CFD iterations
    last_values: dict = field(default_factory=dict)  # headline numbers from the last run
    last_units: dict = field(default_factory=dict)  # unit of each headline number
    last_engine: str = ""  # engine label of the last run
    last_limits: list[str] = field(default_factory=list)  # limits of the last run
    convergence: list[float] = field(default_factory=list)  # key value per mesh level
    convergence_note: str = ""  # plain verdict

    def to_dict(self) -> dict:  # JSON-ready
        return asdict(self)  # every field

    @classmethod  # alternative constructor
    def from_dict(cls, d: dict) -> "Study":  # rebuild from JSON
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}  # ignore unknown keys
        for key in ("size_mm", "cfd_cells"):  # tuples come back as lists
            if key in known:  # present
                known[key] = tuple(known[key])  # convert
        return cls(**known)  # record


def default_study(kind: str, index: int = 1) -> Study:  # a ready-to-run example for each kind
    if kind == "thermal":  # heatsink-like block with a heat source underneath
        return Study(f"Thermal {index}", "thermal", size_mm=(60.0, 40.0, 10.0), material="Aluminium 6063-T5 (heatsink)",  # block
                     thermal_bcs=[{"kind": "heat", "face": "zmin", "value": 5.0, "ambient_c": 25.0},  # 5 W from below
                                  {"kind": "convection", "face": "zmax", "value": 10.0, "ambient_c": 25.0}],  # still air on top
                     mesh_size_mm=4.0)  # coarse is fine for conduction
    if kind == "cfd":  # cabinet with a low inlet and a high outlet
        return Study(f"Air flow {index}", "cfd", size_mm=(300.0, 200.0, 400.0),  # cabinet
                     inlet={"face": "xmin", "lo": [50, 50], "hi": [150, 150]},  # y-z rectangle low on the left side
                     outlet={"face": "zmax", "lo": [200, 50], "hi": [280, 150]},  # x-y rectangle on the roof
                     cfd_cells=(30, 20, 40), inlet_velocity_m_s=1.0, iterations=500)  # mesh and flow
    return Study(f"Static {index}", "static", fixtures=[{"face": "xmin", "kind": "fixed"}],  # cantilever bar
                 loads=[{"kind": "force", "face": "xmax", "vector": [0.0, 0.0, -100.0], "magnitude": 0.0}])  # 100 N down


def save_studies(studies: list[Study], path: Path) -> Path:  # analysis/studies.json in the project
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps([s.to_dict() for s in studies], indent=2), encoding="utf-8")  # save
    return path  # file path


def load_studies(path: Path) -> list[Study]:  # read saved studies
    if not path.exists():  # none yet
        return []  # empty
    return [Study.from_dict(d) for d in json.loads(path.read_text(encoding="utf-8"))]  # records


def file_hash(path: Path) -> str:  # short content hash
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16] if path.exists() else ""  # 16 hex digits


def is_out_of_date(study: Study, project_root: Path) -> bool:  # linked CAD changed since the last solve
    if study.geometry != "step" or not study.step_file or not study.last_values:  # only solved STEP studies
        return False  # nothing to compare
    return file_hash(project_root / study.step_file) != study.step_hash  # changed?


@dataclass  # plain record
class EngineSet:  # paths of the engines a study may use (None = not installed)
    gmsh: str | None = None  # mesher
    ccx: str | None = None  # CalculiX
    elmer: str | None = None  # ElmerSolver
    foam: dict[str, str] = field(default_factory=dict)  # OpenFOAM tools by name


def build_mesh(study: Study, engines: EngineSet, workdir: Path, size: float | None = None) -> gmsh.Mesh:  # mesh for FEM studies
    size = size or study.mesh_size_mm  # target size
    mesher = study.mesher  # requested mesher
    if mesher == "auto":  # choose
        mesher = "gmsh" if engines.gmsh else "builtin"  # Gmsh when installed
    if study.geometry == "step":  # imported part
        if not engines.gmsh:  # Gmsh needed for CAD import
            raise RuntimeError("Meshing a STEP part needs Gmsh; install it or set its path in Settings.")  # say so
        return gmsh.mesh_with_gmsh(engines.gmsh, gmsh.step_geo(Path(study.step_file)), size, workdir, study.mesh_order,  # mesh it
                                   "netgen" if mesher == "netgen" else "delaunay")  # algorithm
    if mesher == "builtin":  # no external mesher
        return gmsh.box_mesh(*study.size_mm, size)  # structured hexes
    return gmsh.mesh_with_gmsh(engines.gmsh, gmsh.box_geo(*study.size_mm), size, workdir, study.mesh_order,  # Gmsh box
                               "netgen" if mesher == "netgen" else "delaunay")  # algorithm


def hand_check(study: Study) -> dict[str, float]:  # closed-form numbers to compare with the solver (box studies only)
    if study.geometry != "box":  # no hand calculation for arbitrary parts
        return {}  # nothing
    lx, ly, lz = study.size_mm  # size
    mat = calculix.MATERIALS[study.material]  # material
    if study.kind == "static":  # cantilever fixed at xmin, load at xmax
        fixed = [f["face"] for f in study.fixtures]  # supports
        forces = [ld for ld in study.loads if ld["kind"] == "force" and ld["face"] == "xmax"]  # end loads
        if fixed == ["xmin"] and len(forces) == 1 and len(study.loads) == 1:  # the textbook case
            fz = abs(forces[0]["vector"][2])  # vertical component
            if fz and not forces[0]["vector"][0] and not forces[0]["vector"][1]:  # pure vertical load
                return handcalc.cantilever_end_load(lx, ly, lz, fz, mat.youngs_mpa)  # beam theory
    if study.kind == "thermal":  # heat through the thickness then convection off the top
        heat = [b for b in study.thermal_bcs if b["kind"] == "heat"]  # sources
        conv = [b for b in study.thermal_bcs if b["kind"] == "convection"]  # sinks
        if len(heat) == 1 and len(conv) == 1 and {heat[0]["face"], conv[0]["face"]} == {"zmin", "zmax"}:  # through-thickness case
            p = heat[0]["value"]  # watts
            rise = handcalc.conduction_rise(p, lz, lx * ly, mat.conductivity_w_mk) + handcalc.convection_rise(p, lx * ly, conv[0]["value"])  # series
            return {"max_temperature_c": conv[0]["ambient_c"] + rise}  # hottest face
    straight = (study.inlet["face"] == "xmin" and study.outlet["face"] == "xmax"  # inlet and outlet on opposite ends
                and study.inlet["lo"] == study.inlet["hi"] and study.outlet["lo"] == study.outlet["hi"])  # whole faces
    if study.kind == "cfd" and straight:  # straight duct
        return {k: v for k, v in handcalc.duct_pressure_drop(lx, ly, lz, study.inlet_velocity_m_s).items() if k == "pressure_drop_pa"}  # Darcy
    return {}  # no hand check for this set-up


def key_value(study: Study, result: StudyResult) -> float | None:  # the number used for mesh convergence
    v = result.values  # values
    if study.kind == "static":  # displacement converges reliably; peak stress may not (singularities)
        return v.get("p99_von_mises_mpa") or v.get("max_displacement_mm")  # robust stress first
    if study.kind == "thermal":  # temperature
        return v.get("max_temperature_c")  # peak temperature
    return v.get("pressure_drop_pa")  # CFD


def run_study(study: Study, engines: EngineSet, workdir: Path, memory_gb: float = 10.0,  # run one study once
              should_stop: Callable[[], bool] | None = None, on_line: Callable[[str], None] | None = None,  # stop and live log
              size_scale: float = 1.0, project_root: Path | None = None) -> StudyResult:  # mesh refinement factor
    workdir.mkdir(parents=True, exist_ok=True)  # folder
    if study.kind == "cfd":  # air flow
        if not engines.foam.get("simpleFoam"):  # not installed
            return StudyResult(False, "OpenFOAM", "Low", list(openfoam.CFD_LIMITS), message="OpenFOAM not found; install it or set its path in Settings.")  # say so
        cells = tuple(max(2, round(c * size_scale)) for c in study.cfd_cells)  # refined cell counts
        flow = openfoam.BoxFlowStudy(study.size_mm, cells,  # type: ignore[arg-type]  # domain
                                     openfoam.Vent(study.inlet["face"], tuple(study.inlet["lo"]), tuple(study.inlet["hi"])),  # inlet
                                     openfoam.Vent(study.outlet["face"], tuple(study.outlet["lo"]), tuple(study.outlet["hi"])),  # outlet
                                     study.inlet_velocity_m_s, study.iterations)  # speed and iterations
        res = openfoam.run_box_flow(engines.foam, flow, workdir / "case", memory_gb, should_stop, on_line)  # run
        res.grid = (cells[0], cells[1])  # mid-plane speed sits on an x-y grid
        return res  # result
    try:  # meshing can fail
        if study.geometry == "step" and project_root is not None:  # make the STEP path absolute
            study = Study.from_dict({**study.to_dict(), "step_file": str(project_root / study.step_file)})  # copy with full path
        mesh = build_mesh(study, engines, workdir / "mesh", study.mesh_size_mm / size_scale)  # mesh
    except Exception as exc:  # Gmsh error or missing tool
        return StudyResult(False, "Gmsh", "Low", [], message=str(exc)[:500])  # say why
    if on_line:  # tell the user
        on_line(f"Mesh: {len(mesh.nodes):,} nodes, {len(mesh.elements):,} elements ({mesh.element_type}, {mesh.source})")  # mesh size
    mat = calculix.MATERIALS[study.material]  # material
    if study.kind == "static":  # stress
        if not engines.ccx:  # not installed
            return StudyResult(False, "CalculiX", "Low", list(calculix.STATIC_LIMITS), message="CalculiX not found; install it or set its path in Settings.")  # say so
        st = calculix.StaticStudy(mesh, mat, [calculix.Fixture(**f) for f in study.fixtures],  # supports
                                  [calculix.Load(d["kind"], d.get("face", ""), tuple(d.get("vector", (0, 0, -1))), d.get("magnitude", 0.0)) for d in study.loads])  # loads
        return _with_points(calculix.run_static(engines.ccx, st, workdir / "ccx", memory_gb, should_stop, on_line), mesh)  # run
    bcs = [calculix.ThermalBC(b["kind"], b["face"], b["value"], b.get("ambient_c", 25.0)) for b in study.thermal_bcs]  # thermal conditions
    if engines.elmer and (study.transient or not engines.ccx):  # Elmer for transients (or when it is the only solver)
        es = elmer.ElmerThermalStudy(mesh, mat, bcs, 25.0, study.transient, study.time_step_s, study.steps)  # Elmer study
        return _with_points(elmer.run_thermal(engines.elmer, es, workdir / "elmer", memory_gb, should_stop, on_line), mesh)  # run
    if study.transient:  # transient asked but Elmer missing
        return StudyResult(False, "Elmer", "Low", list(elmer.TRANSIENT_LIMITS), message="Transient thermal needs Elmer; install it or untick Transient to use CalculiX (steady).")  # say so
    if not engines.ccx:  # nothing to solve with
        return StudyResult(False, "CalculiX", "Low", list(calculix.THERMAL_LIMITS), message="No thermal solver found (Elmer or CalculiX).")  # say so
    return _with_points(calculix.run_thermal(engines.ccx, calculix.ThermalStudy(mesh, mat, bcs), workdir / "ccx_thermal", memory_gb, should_stop, on_line), mesh)  # run


def _with_points(result: StudyResult, mesh: gmsh.Mesh) -> StudyResult:  # attach node positions for the result plot
    result.points = dict(mesh.nodes)  # copy of the positions
    return result  # same result


def run_convergence(study: Study, engines: EngineSet, workdir: Path, levels: int = 3, memory_gb: float = 10.0,  # mesh study
                    should_stop=None, on_line=None, project_root: Path | None = None) -> tuple[list[float], str, StudyResult | None]:  # values, verdict, finest result
    values: list[float] = []  # key value per level
    last: StudyResult | None = None  # finest successful result
    for level in range(levels):  # coarse to fine
        scale = 1.5 ** level  # refinement factor
        if on_line:  # progress
            on_line(f"Convergence level {level + 1} of {levels} (refinement x{scale:.2f})")  # say which
        res = run_study(study, engines, workdir / f"level{level + 1}", memory_gb, should_stop, on_line, scale, project_root)  # solve
        if not res.ok:  # stop at the first failure
            return values, f"Level {level + 1} failed: {res.message}", last  # say so
        val = key_value(study, res)  # key number
        if val is None:  # nothing to compare
            break  # stop
        values.append(val)  # keep
        last = res  # finest so far
    verdict = convergence_verdict(values)  # plain words
    change = convergence_change(values)  # percent
    del change  # verdict already includes it
    return values, verdict, last  # outcome
