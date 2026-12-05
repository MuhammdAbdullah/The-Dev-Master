"""CalculiX (ccx) adapter: writes input decks for linear static and steady heat transfer, runs ccx, reads .frd results.

Unit system: mm, N, s, tonne, MPa, mJ. Thermal values are converted from SI on the way in, so
conductivity in W/(m K) keeps its number, film coefficients are multiplied by 1e-3 and power in W by 1e3.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # square roots
import re  # version text
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from .gmsh import Mesh  # mesh with named faces
from .solver import StudyResult, estimate_fem_memory, run_process, tail  # shared helpers


@dataclass(frozen=True)  # immutable record
class Material:  # linear elastic and thermal properties (SI-style units as users know them)
    name: str  # display name
    youngs_mpa: float  # Young's modulus, MPa
    poisson: float  # Poisson's ratio
    density_kg_m3: float  # density, kg/m³
    yield_mpa: float  # yield (or 0.2 % proof) strength, MPa; 0 when not meaningful
    conductivity_w_mk: float  # thermal conductivity, W/(m K)
    specific_heat_j_kgk: float  # specific heat, J/(kg K)
    expansion_per_k: float = 0.0  # thermal expansion, 1/K
    note: str = ""  # where the numbers come from

    @property  # unit conversion
    def density_t_mm3(self) -> float:  # tonne per mm³ for the mm-N-s system
        return self.density_kg_m3 * 1e-12  # kg/m³ -> t/mm³


MATERIALS: dict[str, Material] = {m.name: m for m in (  # typical handbook values; users should check their supplier data
    Material("Structural steel S235", 210000, 0.30, 7850, 235, 50, 460, 12e-6, "Typical EN 10025 values"),  # mild steel
    Material("Stainless steel 304", 193000, 0.29, 8000, 215, 16, 500, 17e-6, "Typical annealed values"),  # stainless
    Material("Aluminium 6061-T6", 68900, 0.33, 2700, 276, 167, 896, 23.6e-6, "Typical handbook values"),  # aluminium
    Material("Aluminium 6063-T5 (heatsink)", 68900, 0.33, 2700, 145, 209, 900, 23.4e-6, "Typical extrusion values"),  # heatsink alloy
    Material("Copper C110", 117000, 0.34, 8900, 69, 388, 385, 17e-6, "Typical annealed values"),  # copper
    Material("FR-4 (in-plane)", 22000, 0.15, 1850, 0, 0.3, 1100, 14e-6, "Woven glass/epoxy, varies by laminate"),  # PCB laminate
    Material("ABS", 2100, 0.35, 1050, 40, 0.17, 1400, 90e-6, "Moulded ABS; 3D prints are weaker and anisotropic"),  # ABS
    Material("PLA (3D printed, rough)", 3500, 0.36, 1240, 50, 0.13, 1800, 68e-6, "Print direction changes strength a lot"),  # PLA
)}  # end material table


@dataclass  # plain record
class Fixture:  # a support on a named face
    face: str  # face name
    kind: str = "fixed"  # fixed (all directions) or roller_x / roller_y / roller_z (that direction held only)


@dataclass  # plain record
class Load:  # a structural load
    kind: str  # force (total N on a face), pressure (MPa normal to a face) or gravity
    face: str = ""  # face name (not used for gravity)
    vector: tuple[float, float, float] = (0.0, 0.0, -1.0)  # force in N, or gravity direction
    magnitude: float = 0.0  # pressure in MPa or gravity in m/s²


@dataclass  # plain record
class ThermalBC:  # a thermal boundary condition
    kind: str  # temperature (°C), heat (total W into a face) or convection (h in W/(m² K) to ambient °C)
    face: str  # face name
    value: float  # temperature, power or film coefficient
    ambient_c: float = 25.0  # ambient for convection


@dataclass  # plain record
class StaticStudy:  # everything a linear static run needs
    mesh: Mesh  # solid mesh
    material: Material  # one material for the whole part
    fixtures: list[Fixture] = field(default_factory=list)  # supports
    loads: list[Load] = field(default_factory=list)  # loads


@dataclass  # plain record
class ThermalStudy:  # everything a steady heat-transfer run needs
    mesh: Mesh  # solid mesh
    material: Material  # one material
    bcs: list[ThermalBC] = field(default_factory=list)  # boundary conditions
    initial_c: float = 25.0  # starting temperature


STATIC_LIMITS = [  # what a linear static result does not model
    "Linear elastic material: no yielding, plasticity, creep or fatigue.",  # material
    "Small deflections: no buckling or large-rotation effects.",  # geometry
    "Supports are perfectly rigid; real bolts and welds are softer.",  # boundary conditions
    "Stress at sharp re-entrant corners and at supports grows with mesh refinement (singularities); judge stress a little away from them.",  # singularities
    "Loads are static; no impact, vibration or dynamic amplification.",  # loading
]  # end limits

THERMAL_LIMITS = [  # what a steady conduction result does not model
    "Steady state only in CalculiX mode; use Elmer for transients.",  # time
    "Convection uses a fixed film coefficient you entered; the air flow itself is not solved (use CFD for that).",  # convection
    "Radiation and contact resistance between parts are ignored.",  # missing physics
    "Material properties are constant with temperature.",  # material
]  # end limits


CCX_ENV = {"OMP_NUM_THREADS": "1", "CCX_NPROC_EQUATION_SOLVER": "1", "CCX_NPROC_RESULTS": "1", "CCX_NPROC_STIFFNESS": "1"}  # multi-threaded ccx 2.21 gave random wrong stresses in testing, so stay on one thread


def ccx_version(exe: str) -> str:  # "CalculiX 2.21"
    try:  # the program may be broken
        out = run_process([exe, "-v"], Path.cwd(), memory_gb=1, timeout_s=30).output  # ask for the version
        m = re.search(r"Version\s+([\d.]+)", out)  # find the number
        return f"CalculiX {m.group(1)}" if m else "CalculiX"  # label
    except Exception:  # could not run
        return "CalculiX"  # unknown version


def _thermal_type(element_type: str) -> str:  # heat-transfer element for a structural type
    return {"C3D4": "DC3D4", "C3D10": "DC3D10", "C3D8I": "DC3D8", "C3D8": "DC3D8"}[element_type]  # matching type


def _write_mesh(lines: list[str], mesh: Mesh, element_type: str) -> None:  # *NODE and *ELEMENT blocks
    lines.append("*NODE, NSET=Nall")  # node block
    for nid, (x, y, z) in sorted(mesh.nodes.items()):  # each node
        lines.append(f"{nid}, {x:.9g}, {y:.9g}, {z:.9g}")  # id and coordinates
    lines.append(f"*ELEMENT, TYPE={element_type}, ELSET=Eall")  # element block
    for eid, conn in sorted(mesh.elements.items()):  # each element
        ids = [eid, *conn]  # id then nodes
        for start in range(0, len(ids), 16):  # ccx allows at most 16 entries per line
            chunk = ", ".join(str(v) for v in ids[start:start + 16])  # one line of numbers
            lines.append(chunk + ("," if start + 16 < len(ids) else ""))  # trailing comma means "continues"


def _write_nset(lines: list[str], name: str, nodes: set[int]) -> None:  # named node set
    lines.append(f"*NSET, NSET={name}")  # header
    ordered = sorted(nodes)  # stable order
    for start in range(0, len(ordered), 16):  # 16 per line
        lines.append(", ".join(str(n) for n in ordered[start:start + 16]))  # one line


def consistent_nodal_shares(mesh: Mesh, face: str) -> dict[int, float]:  # node -> area share (mm²) for a uniform traction
    shares: dict[int, float] = {}  # result
    for facet in mesh.facets.get(face, []):  # each surface facet
        area = mesh.facet_area(facet)  # its area
        if len(facet) == 6:  # quadratic triangle: corners take nothing, mid-sides one third each
            weights = [(n, 0.0) for n in facet[:3]] + [(n, area / 3.0) for n in facet[3:]]  # exact for uniform load
        elif len(facet) == 3:  # linear triangle
            weights = [(n, area / 3.0) for n in facet]  # one third each
        else:  # bilinear quad
            weights = [(n, area / 4.0) for n in facet[:4]]  # one quarter each
        for n, w in weights:  # accumulate
            shares[n] = shares.get(n, 0.0) + w  # add the share
    return shares  # node shares


def write_static_deck(study: StaticStudy, path: Path) -> Path:  # CalculiX input for a linear static run
    mesh, mat = study.mesh, study.material  # short names
    lines = ["** Axiom Studio linear static study"]  # header comment
    _write_mesh(lines, mesh, mesh.element_type)  # nodes and elements
    for i, fx in enumerate(study.fixtures):  # node sets for supports
        _write_nset(lines, f"FIX{i}", mesh.face_nodes(fx.face))  # set per support
    lines += ["*MATERIAL, NAME=MAT", "*ELASTIC", f"{mat.youngs_mpa}, {mat.poisson}",  # elastic properties
              "*DENSITY", f"{mat.density_t_mm3:.6e}", "*SOLID SECTION, ELSET=Eall, MATERIAL=MAT"]  # density and section
    for i, fx in enumerate(study.fixtures):  # supports
        lines.append("*BOUNDARY")  # constraint block
        if fx.kind == "fixed":  # all three directions
            lines.append(f"FIX{i}, 1, 3")  # DOF 1 to 3
        else:  # roller: one direction
            dof = {"roller_x": 1, "roller_y": 2, "roller_z": 3}[fx.kind]  # which direction
            lines.append(f"FIX{i}, {dof}, {dof}")  # that DOF only
    lines += ["*STEP", "*STATIC"]  # one linear static step
    for load in study.loads:  # each load
        if load.kind == "force":  # total force spread as a uniform traction
            shares = consistent_nodal_shares(mesh, load.face)  # node area shares
            total = sum(shares.values()) or 1.0  # face area
            lines.append("*CLOAD")  # concentrated loads
            for n, share in sorted(shares.items()):  # each node
                for dof, comp in enumerate(load.vector, start=1):  # each component
                    if comp and share:  # skip zeros
                        lines.append(f"{n}, {dof}, {comp * share / total:.9g}")  # node, direction, force
        elif load.kind == "pressure":  # normal pressure on element faces
            lines.append("*DLOAD")  # distributed load
            for eid, fnum, _facet in mesh.faces_on(load.face):  # each loaded element face
                lines.append(f"{eid}, P{fnum}, {load.magnitude:.9g}")  # positive presses into the surface
        elif load.kind == "gravity":  # body load
            g = load.magnitude * 1000.0  # m/s² -> mm/s²
            vx, vy, vz = load.vector  # direction
            lines += ["*DLOAD", f"Eall, GRAV, {g:.9g}, {vx}, {vy}, {vz}"]  # gravity on every element
    lines += ["*NODE FILE", "U", "*EL FILE", "S", "*END STEP"]  # ask for displacement and stress
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")  # save
    return path  # file path


def write_thermal_deck(study: ThermalStudy, path: Path) -> Path:  # CalculiX input for steady heat transfer
    mesh, mat = study.mesh, study.material  # short names
    lines = ["** Axiom Studio steady thermal study"]  # header comment
    _write_mesh(lines, mesh, _thermal_type(mesh.element_type))  # heat-transfer elements
    for i, bc in enumerate(study.bcs):  # node sets
        _write_nset(lines, f"BC{i}", mesh.face_nodes(bc.face))  # set per condition
    lines += ["*MATERIAL, NAME=MAT", "*CONDUCTIVITY", f"{mat.conductivity_w_mk}",  # W/(m K) keeps its number in mm-mJ
              "*SPECIFIC HEAT", f"{mat.specific_heat_j_kgk * 1e6:.6e}", "*DENSITY", f"{mat.density_t_mm3:.6e}",  # mJ/(t K)
              "*SOLID SECTION, ELSET=Eall, MATERIAL=MAT", "*PHYSICAL CONSTANTS, ABSOLUTE ZERO=-273.15",  # section, constants
              "*INITIAL CONDITIONS, TYPE=TEMPERATURE", f"Nall, {study.initial_c}"]  # start temperature
    for i, bc in enumerate(study.bcs):  # fixed temperatures go before the step
        if bc.kind == "temperature":  # fixed temperature
            lines += ["*BOUNDARY", f"BC{i}, 11, 11, {bc.value}"]  # DOF 11 is temperature
    lines += ["*STEP", "*HEAT TRANSFER, STEADY STATE", "1.0, 1.0"]  # one steady step
    for bc in study.bcs:  # heat and convection
        faces = mesh.faces_on(bc.face)  # element faces on the surface
        if bc.kind == "heat":  # total power spread over the face
            area = mesh.face_area(bc.face) or 1.0  # mm²
            flux = bc.value * 1000.0 / area  # W -> mJ/s, per mm²
            lines.append("*DFLUX")  # surface flux
            lines += [f"{eid}, S{fnum}, {flux:.9g}" for eid, fnum, _ in faces]  # each face
        elif bc.kind == "convection":  # film to ambient
            h = bc.value * 1e-3  # W/(m² K) -> mJ/(s mm² K)
            lines.append("*FILM")  # convection
            lines += [f"{eid}, F{fnum}, {bc.ambient_c}, {h:.9g}" for eid, fnum, _ in faces]  # each face
    lines += ["*NODE FILE", "NT", "*END STEP"]  # ask for nodal temperature
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")  # save
    return path  # file path


def read_frd(path: Path) -> dict[str, dict[int, tuple[float, ...]]]:  # result blocks by name: node -> values
    blocks: dict[str, dict[int, tuple[float, ...]]] = {}  # result
    current: dict[int, tuple[float, ...]] | None = None  # block being read
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():  # each line
        if line.startswith(" -4"):  # block header: " -4  DISP        4    1"
            name = line[5:13].strip()  # block name
            current = blocks.setdefault(name, {})  # last step wins when a name repeats
            current.clear()  # keep only the newest step
        elif line.startswith(" -1") and current is not None:  # data line: fixed width
            node = int(line[3:13])  # node id
            values = tuple(float(line[13 + 12 * k:25 + 12 * k]) for k in range((len(line) - 13) // 12))  # 12-char values
            current[node] = values  # store
        elif line.startswith(" -3"):  # end of block
            current = None  # stop collecting
    return blocks  # every block


def von_mises(s: tuple[float, ...]) -> float:  # equivalent stress from SXX SYY SZZ SXY SYZ SZX
    sxx, syy, szz, sxy, syz, szx = s[:6]  # components
    return math.sqrt(0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2) + 3 * (sxy ** 2 + syz ** 2 + szx ** 2))  # formula


def _run_deck(exe: str, deck: Path, memory_gb: float, should_stop=None, on_line=None) -> tuple[Path | None, str, str]:  # run ccx on a deck
    job = deck.with_suffix("")  # ccx takes the name without .inp
    outcome = run_process([exe, "-i", job.name], deck.parent, memory_gb=memory_gb,  # run it
                          env=CCX_ENV,  # single-threaded: see CCX_ENV
                          should_stop=should_stop, on_line=on_line)  # stop and live log
    frd = job.with_suffix(".frd")  # result file
    if outcome.cancelled:  # user pressed Stop
        return None, outcome.output, "Stopped by the user."  # no result
    if outcome.returncode != 0 or not frd.exists() or "ERROR" in outcome.output.upper().replace("NO ERROR", ""):  # failed
        return None, outcome.output, "CalculiX reported an error (see the log)."  # no result
    return frd, outcome.output, ""  # result file


def run_static(exe: str, study: StaticStudy, workdir: Path, memory_gb: float = 10.0,  # full linear static run
               should_stop=None, on_line=None) -> StudyResult:  # stop flag and live log
    engine = ccx_version(exe)  # label
    fidelity = "High" if study.mesh.order == 2 or study.mesh.element_type == "C3D8I" else "Medium"  # linear tets are stiff
    limits = list(STATIC_LIMITS) + ([] if fidelity == "High" else ["Linear tetrahedra are too stiff in bending; use second order."])  # limits
    est = estimate_fem_memory(study.mesh.unknowns(3), memory_gb)  # memory check
    if not est.allowed:  # too big
        return StudyResult(False, engine, fidelity, limits, message="Mesh too large for the memory budget. " + est.note)  # refuse
    workdir.mkdir(parents=True, exist_ok=True)  # make sure the folder exists
    deck = write_static_deck(study, workdir / "static.inp")  # write input
    frd, log, err = _run_deck(exe, deck, memory_gb, should_stop, on_line)  # run
    if frd is None:  # failed
        return StudyResult(False, engine, fidelity, limits, log=tail(log), message=err)  # say why
    blocks = read_frd(frd)  # parse results
    disp = {n: math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) for n, v in blocks.get("DISP", {}).items()}  # magnitude
    vm = {n: von_mises(v) for n, v in blocks.get("STRESS", {}).items()}  # equivalent stress
    max_vm = max(vm.values(), default=0.0)  # peak stress
    values = {"max_displacement_mm": max(disp.values(), default=0.0), "max_von_mises_mpa": max_vm}  # headline numbers
    units = {"max_displacement_mm": "mm", "max_von_mises_mpa": "MPa"}  # units
    if study.material.yield_mpa > 0 and max_vm > 0:  # factor of safety meaningful
        values["min_factor_of_safety"] = study.material.yield_mpa / max_vm  # yield over peak stress
        units["min_factor_of_safety"] = ""  # no unit
    ranked = sorted(vm.values())  # stresses low to high
    p99 = ranked[int(0.99 * (len(ranked) - 1))] if ranked else 0.0  # 99th percentile
    if p99 > 0 and max_vm > 3.0 * p99:  # peak is isolated at a few nodes
        limits.append(f"Peak stress ({max_vm:.0f} MPa) is isolated at a few nodes, over 3x the 99th percentile "  # warning text
                      f"({p99:.0f} MPa): likely a singularity or a poor element. Refine the mesh and re-check.")  # advice
    values["p99_von_mises_mpa"] = p99  # robust stress figure
    units["p99_von_mises_mpa"] = "MPa"  # unit
    values["mass_kg"] = study.mesh.volume() * study.material.density_kg_m3 * 1e-9  # mm³ -> m³ times density
    units["mass_kg"] = "kg"  # unit
    return StudyResult(True, engine, fidelity, limits, values, units, {"displacement": disp, "von_mises": vm},  # success
                       log=tail(log), files=[str(deck), str(frd)], message="Solved.")  # files and message


def run_thermal(exe: str, study: ThermalStudy, workdir: Path, memory_gb: float = 10.0,  # full steady thermal run
                should_stop=None, on_line=None) -> StudyResult:  # stop flag and live log
    engine = ccx_version(exe)  # label
    fidelity = "High" if study.mesh.order == 2 or study.mesh.element_type.startswith("C3D8") else "Medium"  # mesh quality
    est = estimate_fem_memory(study.mesh.unknowns(1), memory_gb)  # one unknown per node
    if not est.allowed:  # too big
        return StudyResult(False, engine, fidelity, list(THERMAL_LIMITS), message="Mesh too large. " + est.note)  # refuse
    workdir.mkdir(parents=True, exist_ok=True)  # make sure the folder exists
    deck = write_thermal_deck(study, workdir / "thermal.inp")  # write input
    frd, log, err = _run_deck(exe, deck, memory_gb, should_stop, on_line)  # run
    if frd is None:  # failed
        return StudyResult(False, engine, fidelity, list(THERMAL_LIMITS), log=tail(log), message=err)  # say why
    temps = {n: v[0] for n, v in read_frd(frd).get("NDTEMP", {}).items()}  # node temperatures
    values = {"max_temperature_c": max(temps.values(), default=0.0), "min_temperature_c": min(temps.values(), default=0.0)}  # extremes
    return StudyResult(True, engine, fidelity, list(THERMAL_LIMITS), values,  # success
                       {"max_temperature_c": "°C", "min_temperature_c": "°C"}, {"temperature": temps},  # units and field
                       log=tail(log), files=[str(deck), str(frd)], message="Solved.")  # files and message
