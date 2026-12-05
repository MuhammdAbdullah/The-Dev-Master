"""OpenFOAM adapter: steady incompressible air flow through a box (cabinet or duct) with inlet and outlet vents.

Case pipeline: blockMesh (structured box) -> topoSet + createPatch (cut vents out of the walls) -> simpleFoam.
Laminar or k-omega SST is picked from the inlet Reynolds number. Lengths in the UI are mm; the case is in metres.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # square roots
import re  # log parsing
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from .solver import MAX_CFD_CELLS, StudyResult, estimate_cfd_memory, run_process, tail  # shared helpers

AIR_NU = 1.5e-5  # kinematic viscosity of air at about 20 °C, m²/s
AIR_RHO = 1.2  # density of air, kg/m³

CFD_LIMITS = [  # what this CFD result does not model
    "Steady, incompressible, isothermal air flow: no buoyancy or heat transfer in this study type.",  # physics
    "Inside parts (boards, heatsinks) are not in the box unless modelled; the result is for the empty enclosure.",  # geometry
    "Turbulence model (k-omega SST) and wall functions are approximations; separated flow is less certain.",  # turbulence
    "Structured box mesh: vents snap to the nearest cells, so vent areas can differ slightly from the drawing.",  # mesh
]  # end limits


@dataclass  # plain record
class Vent:  # a rectangular opening on one face of the box
    face: str  # xmin, xmax, ymin, ymax, zmin or zmax
    lo: tuple[float, float] = (0.0, 0.0)  # lower corner in the face's two in-plane axes, mm (0,0 = whole face)
    hi: tuple[float, float] = (0.0, 0.0)  # upper corner, mm (equal to lo = whole face)


@dataclass  # plain record
class BoxFlowStudy:  # cabinet or duct air flow
    size_mm: tuple[float, float, float]  # box length, width, height
    cells: tuple[int, int, int]  # cells per axis
    inlet: Vent  # where air comes in
    outlet: Vent  # where air leaves
    inlet_velocity_m_s: float = 1.0  # mean inlet speed (normal to the vent)
    iterations: int = 500  # maximum solver iterations
    turbulence: str = "auto"  # auto, laminar or kOmegaSST

    @property  # computed
    def cell_count(self) -> int:  # total cells
        return self.cells[0] * self.cells[1] * self.cells[2]  # product


_AXES = {"x": 0, "y": 1, "z": 2}  # axis index


def _in_plane(face: str) -> tuple[int, int]:  # the two axes lying in a face
    normal = _AXES[face[0]]  # axis across the face
    return tuple(a for a in range(3) if a != normal)  # type: ignore[return-value]  # the other two


def vent_area_mm2(study: BoxFlowStudy, vent: Vent) -> float:  # opening area
    a, b = _in_plane(vent.face)  # in-plane axes
    if vent.lo == vent.hi:  # whole face
        return study.size_mm[a] * study.size_mm[b]  # full area
    return abs(vent.hi[0] - vent.lo[0]) * abs(vent.hi[1] - vent.lo[1])  # rectangle


def reynolds(study: BoxFlowStudy) -> float:  # inlet Reynolds number from its hydraulic diameter
    a, b = _in_plane(study.inlet.face)  # in-plane axes
    if study.inlet.lo == study.inlet.hi:  # whole face
        w, h = study.size_mm[a], study.size_mm[b]  # sides
    else:  # rectangle
        w, h = abs(study.inlet.hi[0] - study.inlet.lo[0]), abs(study.inlet.hi[1] - study.inlet.lo[1])  # sides
    dh = 2 * w * h / (w + h) / 1000.0  # hydraulic diameter, m
    return study.inlet_velocity_m_s * dh / AIR_NU  # Re


def pick_model(study: BoxFlowStudy) -> str:  # laminar or kOmegaSST
    if study.turbulence != "auto":  # user choice
        return study.turbulence  # keep it
    return "laminar" if reynolds(study) < 2300 else "kOmegaSST"  # transition rule of thumb for ducts


def _header(cls: str, obj: str, location: str = "") -> str:  # FoamFile header
    loc = f'    location "{location}";\n' if location else ""  # optional location
    return ("FoamFile\n{\n    version 2.0;\n    format ascii;\n" f"    class {cls};\n{loc}    object {obj};\n}}\n\n")  # header


def _vent_box(study: BoxFlowStudy, vent: Vent) -> str:  # topoSet box (metres) around a vent
    lo = [-1e-3, -1e-3, -1e-3]  # start slightly outside the domain (mm)
    hi = [s + 1e-3 for s in study.size_mm]  # end slightly outside (mm)
    normal = _AXES[vent.face[0]]  # axis across the face
    pos = 0.0 if vent.face.endswith("min") else study.size_mm[normal]  # plane position
    lo[normal], hi[normal] = pos - 1e-3, pos + 1e-3  # thin slab at the face
    if vent.lo != vent.hi:  # partial vent
        a, b = _in_plane(vent.face)  # in-plane axes
        lo[a], hi[a] = min(vent.lo[0], vent.hi[0]), max(vent.lo[0], vent.hi[0])  # first axis range
        lo[b], hi[b] = min(vent.lo[1], vent.hi[1]), max(vent.lo[1], vent.hi[1])  # second axis range
    f = lambda v: " ".join(f"{x / 1000.0:.9g}" for x in v)  # mm -> m text  # noqa: E731
    return f"({f(lo)}) ({f(hi)})"  # box text


def write_case(study: BoxFlowStudy, case: Path) -> Path:  # every OpenFOAM dictionary the pipeline needs
    for sub in ("0", "constant", "system"):  # standard folders
        (case / sub).mkdir(parents=True, exist_ok=True)  # create
    lx, ly, lz = study.size_mm  # box size
    nx, ny, nz = study.cells  # divisions
    model = pick_model(study)  # flow regime
    (case / "system" / "blockMeshDict").write_text(_header("dictionary", "blockMeshDict") + f"""convertToMeters 0.001;  // drawing is in mm
vertices ( (0 0 0) ({lx} 0 0) ({lx} {ly} 0) (0 {ly} 0) (0 0 {lz}) ({lx} 0 {lz}) ({lx} {ly} {lz}) (0 {ly} {lz}) );  // box corners
blocks ( hex (0 1 2 3 4 5 6 7) ({nx} {ny} {nz}) simpleGrading (1 1 1) );  // one uniform block
edges ();  // straight edges
boundary ( walls {{ type wall; faces ( (0 4 7 3) (1 2 6 5) (0 1 5 4) (3 7 6 2) (0 3 2 1) (4 5 6 7) ); }} );  // every face starts as wall
mergePatchPairs ();  // nothing to merge
""", encoding="utf-8")  # one structured block, all faces start as wall
    (case / "system" / "topoSetDict").write_text(_header("dictionary", "topoSetDict") + f"""actions  // face selections
(  // list start
    {{ name inletFaces; type faceSet; action new; source patchToFace; patch walls; }}  // all wall faces
    {{ name inletFaces; type faceSet; action subset; source boxToFace; box {_vent_box(study, study.inlet)}; }}  // keep those in the inlet vent
    {{ name outletFaces; type faceSet; action new; source patchToFace; patch walls; }}  // all wall faces
    {{ name outletFaces; type faceSet; action subset; source boxToFace; box {_vent_box(study, study.outlet)}; }}  // keep those in the outlet vent
);  // list end
""", encoding="utf-8")  # select wall faces inside each vent rectangle
    (case / "system" / "createPatchDict").write_text(_header("dictionary", "createPatchDict") + """pointSync false;
patches
(
    { name inlet; patchInfo { type patch; } constructFrom set; set inletFaces; }
    { name outlet; patchInfo { type patch; } constructFrom set; set outletFaces; }
);
""", encoding="utf-8")  # turn the selected faces into inlet and outlet patches
    (case / "system" / "controlDict").write_text(_header("dictionary", "controlDict") + f"""application simpleFoam;  // steady incompressible solver
startFrom startTime; startTime 0; stopAt endTime; endTime {study.iterations}; deltaT 1;  // one iteration per step
writeControl timeStep; writeInterval {study.iterations}; purgeWrite 1; writeFormat ascii; writePrecision 8;  // readable output
runTimeModifiable false;  // settings fixed during the run
""", encoding="utf-8")  # run length; results are read from the written fields afterwards
    (case / "system" / "fvSchemes").write_text(_header("dictionary", "fvSchemes") + """ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; grad(U) cellLimited Gauss linear 1; }
divSchemes { default none; div(phi,U) bounded Gauss linearUpwind grad(U); div(phi,k) bounded Gauss upwind;
             div(phi,omega) bounded Gauss upwind; div((nuEff*dev2(T(grad(U))))) Gauss linear; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
wallDist { method meshWave; }
""", encoding="utf-8")  # robust second-order schemes for steady flow
    (case / "system" / "fvSolution").write_text(_header("dictionary", "fvSolution") + """solvers
{
    p { solver GAMG; smoother GaussSeidel; tolerance 1e-7; relTol 0.05; }
    "(U|k|omega)" { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
}
SIMPLE { nNonOrthogonalCorrectors 0; consistent yes; residualControl { p 1e-4; U 1e-5; "(k|omega)" 1e-5; } }
relaxationFactors { equations { U 0.9; ".*" 0.9; } }
""", encoding="utf-8")  # SIMPLEC with residual stop
    (case / "constant" / "transportProperties").write_text(_header("dictionary", "transportProperties") +  # fluid
                                                         f"transportModel Newtonian;\nnu {AIR_NU};\n", encoding="utf-8")  # air
    ras = "simulationType laminar;\n" if model == "laminar" else "simulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs off; }\n"  # model
    (case / "constant" / "turbulenceProperties").write_text(_header("dictionary", "turbulenceProperties") + ras, encoding="utf-8")  # model file
    normal = _AXES[study.inlet.face[0]]  # inlet axis
    sign = 1.0 if study.inlet.face.endswith("min") else -1.0  # air flows into the box
    vel = [0.0, 0.0, 0.0]  # inlet vector
    vel[normal] = sign * study.inlet_velocity_m_s  # normal inflow
    u_text = f"({vel[0]} {vel[1]} {vel[2]})"  # vector text
    _field(case, "U", "volVectorField", "[0 1 -1 0 0 0 0]", "uniform (0 0 0)", {  # velocity
        "inlet": f"type fixedValue; value uniform {u_text};",  # given inflow
        "outlet": "type pressureInletOutletVelocity; value uniform (0 0 0);",  # free outflow
        "walls": "type noSlip;"})  # walls
    _field(case, "p", "volScalarField", "[0 2 -2 0 0 0 0]", "uniform 0", {  # kinematic pressure
        "inlet": "type zeroGradient;", "outlet": "type fixedValue; value uniform 0;", "walls": "type zeroGradient;"})  # gauge 0 at outlet
    if model != "laminar":  # turbulence fields
        a, b = _in_plane(study.inlet.face)  # vent sides for length scale
        side = min(study.size_mm[a], study.size_mm[b]) if study.inlet.lo == study.inlet.hi else min(  # whole face
            abs(study.inlet.hi[0] - study.inlet.lo[0]), abs(study.inlet.hi[1] - study.inlet.lo[1]))  # partial vent
        k = 1.5 * (0.05 * study.inlet_velocity_m_s) ** 2  # 5 % turbulence intensity
        omega = math.sqrt(k) / (0.09 ** 0.25 * 0.07 * side / 1000.0)  # mixing-length estimate
        _field(case, "k", "volScalarField", "[0 2 -2 0 0 0 0]", f"uniform {k:.6g}", {  # turbulent energy
            "inlet": f"type fixedValue; value uniform {k:.6g};", "outlet": f"type inletOutlet; inletValue uniform {k:.6g}; value uniform {k:.6g};",  # in/out
            "walls": f"type kqRWallFunction; value uniform {k:.6g};"})  # wall function
        _field(case, "omega", "volScalarField", "[0 0 -1 0 0 0 0]", f"uniform {omega:.6g}", {  # turbulent frequency
            "inlet": f"type fixedValue; value uniform {omega:.6g};", "outlet": f"type inletOutlet; inletValue uniform {omega:.6g}; value uniform {omega:.6g};",  # in/out
            "walls": f"type omegaWallFunction; value uniform {omega:.6g};"})  # wall function
        _field(case, "nut", "volScalarField", "[0 2 -1 0 0 0 0]", "uniform 0", {  # eddy viscosity
            "inlet": "type calculated; value uniform 0;", "outlet": "type calculated; value uniform 0;",  # calculated
            "walls": "type nutkWallFunction; value uniform 0;"})  # wall function
    return case  # case folder


def _field(case: Path, name: str, cls: str, dims: str, internal: str, patches: dict[str, str]) -> None:  # write one 0/ file
    body = "\n".join(f"    {p} {{ {bc} }}" for p, bc in patches.items())  # patch entries
    (case / "0" / name).write_text(_header(cls, name, "0") + f"dimensions {dims};\ninternalField {internal};\n"  # header and values
                                   f"boundaryField\n{{\n{body}\n}}\n", encoding="utf-8")  # boundaries


_RESID = re.compile(r"Solving for (\w+), Initial residual = ([\d.eE+-]+)")  # residual line
def parse_log(text: str) -> dict[str, list[float]]:  # residual history per field
    history: dict[str, list[float]] = {}  # field -> residual per iteration
    seen: set[str] = set()  # fields already logged in this iteration
    for line in text.splitlines():  # each log line
        if line.startswith("Time = "):  # new iteration
            seen.clear()  # first residual per field counts
        m = _RESID.search(line)  # residual?
        if m and m.group(1) not in seen:  # first solve of this field in this iteration
            seen.add(m.group(1))  # mark it
            history.setdefault(m.group(1), []).append(float(m.group(2)))  # store
    return history  # residuals


def _list_body(path: Path) -> str:  # text inside the main list of an OpenFOAM ascii file
    text = path.read_text(encoding="utf-8", errors="replace")  # whole file
    text = text[text.find("}") + 1:] if text.lstrip().startswith("FoamFile") or "FoamFile" in text[:400] else text  # skip the header
    m = re.search(r"\n(\d+)\s*\n?\(", text)  # count then opening bracket
    return text[m.end():] if m else ""  # list body


def _floats_list(body: str, count: int | None = None) -> list[float]:  # plain scalar list
    end = body.find("\n)")  # closing bracket line
    return [float(v) for v in body[:end].split()][:count]  # numbers


def _field_list(path: Path, vector: bool) -> list:  # internalField values of a volume field
    text = path.read_text(encoding="utf-8", errors="replace")  # whole file
    kind = "vector" if vector else "scalar"  # list type
    m = re.search(r"internalField\s+nonuniform\s+List<" + kind + r">\s*\n?(\d+)\s*\n?\(", text)  # list header
    if not m:  # uniform (not solved)
        return []  # nothing
    body = text[m.end():]  # after the bracket
    body = body[: body.find("\n)")]  # up to the closing bracket
    if vector:  # vectors
        return [tuple(float(x) for x in t) for t in re.findall(r"\(([-\d.eE+]+) ([-\d.eE+]+) ([-\d.eE+]+)\)", body)]  # (x y z)
    return [float(v) for v in body.split()]  # scalars


def _boundary(case: Path) -> dict[str, tuple[int, int]]:  # patch -> (startFace, nFaces)
    text = (case / "constant" / "polyMesh" / "boundary").read_text(encoding="utf-8", errors="replace")  # file
    out = {}  # result
    for name, body in re.findall(r"(\w+)\s*\{([^}]*)\}", text):  # each patch block
        n = re.search(r"nFaces\s+(\d+)", body)  # face count
        s0 = re.search(r"startFace\s+(\d+)", body)  # first face
        if n and s0:  # a patch entry
            out[name] = (int(s0.group(1)), int(n.group(1)))  # store
    return out  # patches


def _latest_time(case: Path) -> Path | None:  # newest written time folder (not 0)
    times = [p for p in case.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+)?", p.name) and p.name != "0"]  # time folders
    return max(times, key=lambda p: float(p.name)) if times else None  # newest


def read_patch_results(case: Path) -> dict[str, float]:  # inlet pressure, outlet flow and peak speed from the final fields
    t = _latest_time(case)  # final time folder
    if t is None:  # nothing written
        return {}  # no results
    mesh = case / "constant" / "polyMesh"  # mesh folder
    pts = [tuple(float(x) for x in v) for v in re.findall(r"\(([-\d.eE+]+) ([-\d.eE+]+) ([-\d.eE+]+)\)", _list_body(mesh / "points"))]  # points
    faces_body = _list_body(mesh / "faces")  # faces text
    faces = [tuple(int(x) for x in f.split()) for f in re.findall(r"\d+\(([\d ]+)\)", faces_body)]  # point ids per face
    owner = [int(v) for v in _floats_list(_list_body(mesh / "owner"))]  # owner cell per face
    patches = _boundary(case)  # patch ranges
    p = _field_list(t / "p", vector=False)  # cell pressures
    u = _field_list(t / "U", vector=True)  # cell velocities
    out: dict[str, float] = {}  # result

    def area(face: tuple[int, ...]) -> float:  # polygon area (fan of triangles)
        a = pts[face[0]]  # first point
        total = [0.0, 0.0, 0.0]  # summed cross products
        for i in range(1, len(face) - 1):  # each triangle
            b, c = pts[face[i]], pts[face[i + 1]]  # next two points
            u1 = (b[0] - a[0], b[1] - a[1], b[2] - a[2])  # edge 1
            u2 = (c[0] - a[0], c[1] - a[1], c[2] - a[2])  # edge 2
            total[0] += u1[1] * u2[2] - u1[2] * u2[1]  # cross x
            total[1] += u1[2] * u2[0] - u1[0] * u2[2]  # cross y
            total[2] += u1[0] * u2[1] - u1[1] * u2[0]  # cross z
        return 0.5 * math.sqrt(sum(v * v for v in total))  # half the length

    if "inlet" in patches and p:  # inlet pressure (zeroGradient, so the face value equals the cell value)
        start, n = patches["inlet"]  # range
        areas = [area(faces[f]) for f in range(start, start + n)]  # face areas
        out["p_inlet"] = sum(a * p[owner[f]] for a, f in zip(areas, range(start, start + n))) / (sum(areas) or 1.0)  # area average
        out["inlet_area_m2"] = sum(areas)  # snapped vent area
    phi_text = (t / "phi").read_text(encoding="utf-8", errors="replace") if (t / "phi").exists() else ""  # face fluxes
    m = re.search(r"outlet\s*\{[^}]*?value\s+nonuniform\s+List<scalar>\s*\n?(\d+)\s*\n?\(([^)]*)\)", phi_text)  # outlet values
    if m:  # found
        out["q"] = sum(float(v) for v in m.group(2).split())  # total outflow, m³/s
    if u:  # velocities
        out["umax"] = max(math.sqrt(a * a + b * b + c * c) for a, b, c in u)  # peak cell speed
    return out  # results


def read_mid_plane_speed(study: BoxFlowStudy, case: Path) -> dict[int, float]:  # |U| on the middle z layer, keyed i + nx*j
    times = sorted((p for p in case.iterdir() if p.is_dir() and re.fullmatch(r"\d+(\.\d+)?", p.name) and p.name != "0"),  # time folders
                   key=lambda p: float(p.name))  # newest last
    if not times:  # nothing written
        return {}  # no plot
    text = (times[-1] / "U").read_text(encoding="utf-8", errors="replace")  # final velocity
    m = re.search(r"internalField\s+nonuniform\s+List<vector>\s*\n?(\d+)\s*\n?\(", text)  # list header
    if not m:  # uniform field (did not run)
        return {}  # no plot
    body = text[m.end():]  # after the opening bracket
    vecs = re.findall(r"\(([-\d.eE+]+) ([-\d.eE+]+) ([-\d.eE+]+)\)", body[: body.find("\n)")])  # every vector
    nx, ny, nz = study.cells  # divisions
    k = nz // 2  # middle layer
    out: dict[int, float] = {}  # result
    for j in range(ny):  # rows
        for i in range(nx):  # columns
            idx = i + nx * (j + ny * k)  # blockMesh cell order: x fastest, then y, then z
            if idx < len(vecs):  # inside the list
                ux, uy, uz = (float(v) for v in vecs[idx])  # components
                out[i + nx * j] = math.sqrt(ux * ux + uy * uy + uz * uz)  # speed
    return out  # plot data


def foam_environment(exe: str) -> dict[str, str]:  # variables OpenFOAM needs to find its etc/ folder
    import os  # environment
    if os.environ.get("WM_PROJECT_DIR"):  # already set up (sourced bashrc or Windows launcher)
        return {}  # nothing to add
    here = Path(exe).resolve().parent  # bin folder
    candidates = [here.parent, here.parent.parent, Path("/usr/share/openfoam"), *Path("/usr/lib/openfoam").glob("*")]  # likely roots
    for root in candidates:  # first match wins
        if (root / "etc" / "controlDict").exists():  # an OpenFOAM installation root
            return {"WM_PROJECT_DIR": str(root), "FOAM_ETC": str(root / "etc")}  # point OpenFOAM at it
    return {}  # leave it to OpenFOAM


def run_box_flow(tools: dict[str, str], study: BoxFlowStudy, case: Path, memory_gb: float = 10.0,  # full pipeline
                 should_stop=None, on_line=None, version: str = "OpenFOAM") -> StudyResult:  # tools: name -> exe path
    model = pick_model(study)  # flow regime
    limits = list(CFD_LIMITS)  # limits
    if model == "laminar":  # laminar run
        limits[2] = f"Laminar model chosen (inlet Re about {reynolds(study):.0f}); if the real flow is turbulent, results differ."  # say so
    fidelity = "Medium" if study.cell_count >= 200_000 else "Low"  # coarse meshes are only indicative
    est = estimate_cfd_memory(study.cell_count, model != "laminar", memory_gb)  # memory check
    if study.cell_count > MAX_CFD_CELLS or not est.allowed:  # too big
        return StudyResult(False, version, fidelity, limits, message=f"Over the {MAX_CFD_CELLS:,}-cell limit for the 16 GB budget. " + est.note)  # refuse
    write_case(study, case)  # dictionaries
    log_all = ""  # combined log
    env = foam_environment(tools.get("simpleFoam") or tools.get("blockMesh") or "")  # installation variables
    for step in (["blockMesh"], ["topoSet"], ["createPatch", "-overwrite"], ["simpleFoam"]):  # pipeline
        exe = tools.get(step[0])  # program path
        if not exe:  # missing
            return StudyResult(False, version, fidelity, limits, message=f"{step[0]} not found; install OpenFOAM or set its path in Settings.")  # say so
        out = run_process([exe, *step[1:]], case, memory_gb=memory_gb, env=env, should_stop=should_stop, on_line=on_line)  # run
        log_all += out.output  # keep the log
        (case / f"log.{step[0]}").write_text(out.output, encoding="utf-8")  # save each log
        if out.cancelled:  # user stop
            return StudyResult(False, version, fidelity, limits, log=tail(log_all), message="Stopped by the user.")  # say so
        if out.returncode != 0 or "FOAM FATAL" in out.output:  # failed
            return StudyResult(False, version, fidelity, limits, log=tail(log_all), message=f"{step[0]} failed (see the log).")  # say so
    history = parse_log(log_all)  # residuals
    last = read_patch_results(case)  # values from the final fields
    if "p_inlet" not in last:  # nothing readable
        return StudyResult(False, version, fidelity, limits, history=history, log=tail(log_all), message="simpleFoam ran but no results were reported.")  # say so
    final_res = max((h[-1] for h in history.values() if h), default=1.0)  # worst last residual
    converged = final_res < 1e-3  # loose engineering threshold
    if not converged:  # not converged
        limits.append(f"Residuals did not fall below 1e-3 (worst {final_res:.1e}); raise iterations or refine the mesh.")  # warn
    values = {"pressure_drop_pa": last["p_inlet"] * AIR_RHO,  # outlet gauge is 0; kinematic -> Pa
              "flow_rate_m3_h": abs(last.get("q", 0.0)) * 3600.0,  # m³/s -> m³/h
              "max_speed_m_s": last.get("umax", 0.0), "worst_final_residual": final_res}  # speed and residual
    units = {"pressure_drop_pa": "Pa", "flow_rate_m3_h": "m³/h", "max_speed_m_s": "m/s", "worst_final_residual": ""}  # units
    return StudyResult(True, f"{version} simpleFoam ({model})", fidelity, limits, values, units,  # success
                       {"speed_mid_plane": read_mid_plane_speed(study, case)}, history=history, log=tail(log_all),  # plot data
                       files=[str(case)], message="Converged." if converged else "Finished, not fully converged.")  # message
