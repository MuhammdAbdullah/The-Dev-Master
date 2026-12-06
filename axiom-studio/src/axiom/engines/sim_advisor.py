"""Simulation advisor: from a CAD part propose a static study (supports, loads, material, mesh size), write it as an Analysis study, and run it on the real part by meshing its STEP with Gmsh and solving with CalculiX. No Qt.

Everything proposed is a starting point the engineer must review: the rules guess supports and loads from the shape, the force is a placeholder, and the results are estimates, not a certification.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records
from pathlib import Path  # files

from . import calculix, evaluate, studies  # solver adapter, section/thickness tools, study records
from . import gmsh as gm  # mesher
from .cad import occt_write_step  # STEP export
from .features import FeatureError, bbox, volume  # shared helpers
from .picking import Topology  # numbered faces
from .solver import StudyResult, estimate_fem_memory  # shared results

LIMITS = [  # shown with every proposal and result
    "The supports, loads and mesh size are rule-based guesses from the shape (or your picks). Check every one against the real mounting and load case before trusting a number.",  # guesses
    "The default force is a placeholder (100 N), not a design load.",  # placeholder
    "Faces are matched to the mesh by geometry; a bolt is modelled as a rigid fixed surface, which is stiffer than any real fastener.",  # supports
    "Linear elastic, small deflection, one material for the whole part, no contact, no yielding and no fatigue. Results are engineering estimates, not a safety or standards certification.",  # model
]  # end limits

DEFAULT_FORCE_N = 100.0  # placeholder load
MATERIAL_MAP = {  # CAD material name -> (Analysis material name, note)
    "PLA": ("PLA (3D printed, rough)", ""),  # same plastic
    "ABS": ("ABS", ""),  # same plastic
    "PETG": ("PLA (3D printed, rough)", "PETG is not in the Analysis material table; PLA values stand in (PETG is usually a little softer and tougher). Edit the study material if you know better."),  # stand-in
    "Aluminium 6061": ("Aluminium 6061-T6", ""),  # alloy
    "Steel": ("Structural steel S235", ""),  # mild steel
    "FR-4": ("FR-4 (in-plane)", "FR-4 is orthotropic; the table gives the in-plane stiffness only."),  # laminate
}  # end map

Vec = tuple[float, float, float]  # 3D vector


def material_for(cad_material: str) -> tuple[str, str]:  # (Analysis material name, note) for a CAD material name
    if cad_material in MATERIAL_MAP:  # known
        return MATERIAL_MAP[cad_material]  # mapped
    if cad_material in calculix.MATERIALS:  # already an Analysis name
        return cad_material, ""  # as is
    return "Structural steel S235", f"Material '{cad_material}' is not in the Analysis table; steel S235 is used. Change it in the study."  # fallback


@dataclass  # plain record
class FixedFace:  # one support
    face: int  # 0-based face index in the part's numbering
    kind: str = "fixed"  # fixed or roller_x / roller_y / roller_z
    why: str = ""  # reason, shown to the user


@dataclass  # plain record
class LoadFace:  # one load
    kind: str  # force, pressure or gravity
    face: int = -1  # 0-based face index (not for gravity)
    vector: Vec = (0.0, 0.0, -1.0)  # force in N, or gravity direction
    magnitude: float = 0.0  # pressure in MPa or gravity in m/s^2
    why: str = ""  # reason, shown to the user


@dataclass  # plain record
class Proposal:  # a pre-filled static study
    rule: str  # which rule produced it: picks, beam, bolted, base or none
    fixtures: list[FixedFace] = field(default_factory=list)  # supports
    loads: list[LoadFace] = field(default_factory=list)  # loads
    material: str = "Structural steel S235"  # Analysis material name
    material_note: str = ""  # note about the mapping
    mesh_size_mm: float = 3.0  # suggested element size
    mesh_order: int = 2  # quadratic tetrahedra
    hints: list[str] = field(default_factory=list)  # meshing and set-up hints
    beam_axis: str = ""  # x, y or z when the part is a beam (rule beam)
    load_axis: str = ""  # axis the beam load acts along (rule beam)
    limits: list[str] = field(default_factory=lambda: list(LIMITS))  # honest limits

    @property  # computed
    def complete(self) -> bool:  # there is at least one support and one load
        return bool(self.fixtures) and bool(self.loads)  # both


def _axis_vec(axis: str, sign: float = 1.0) -> Vec:  # unit vector of an axis
    v = [0.0, 0.0, 0.0]  # zero
    v[("x", "y", "z").index(axis)] = sign  # set
    return (v[0], v[1], v[2])  # tuple


def _dot(a: Vec, b: Vec) -> float:  # dot product
    return sum(x * y for x, y in zip(a, b))  # sum


def propose_static(shape, cad_material: str = "Steel", picks: dict | None = None, force_n: float = DEFAULT_FORCE_N, topo: Topology | None = None) -> Proposal:  # rule-based supports and loads
    topo = topo or Topology(shape)  # numbering
    mat, note = material_for(cad_material)  # material
    p = Proposal("none", material=mat, material_note=note)  # result
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    size = (x1 - x0, y1 - y0, z1 - z0)  # edge lengths
    lo = (x0, y0, z0)  # minimum corner
    if picks and (picks.get("fixed") or picks.get("load")):  # the user chose faces
        p.rule = "picks"  # source
        for i in picks.get("fixed", []):  # supports
            p.fixtures.append(FixedFace(i, "fixed", "picked by you"))  # keep
        for i in picks.get("load", []):  # loads
            f = topo.faces[i]  # the face
            direction = tuple(-c for c in f.normal) if f.normal else (0.0, 0.0, -1.0)  # push into the part
            p.loads.append(LoadFace("force", i, tuple(c * force_n for c in direction), 0.0, "picked by you; pushes into the part with the placeholder force"))  # keep
    else:  # guess
        _rule_beam(topo, size, lo, force_n, p) or _rule_bolted(topo, shape, size, force_n, p) or _rule_base(topo, size, force_n, p)  # first rule that fits wins
    if p.rule == "none":  # nothing fitted
        p.hints.append("No support or load could be guessed from the shape. Pick the faces to fix and to load (or open Analysis and set them by hand).")  # advice
    p.mesh_size_mm = _mesh_size(shape, topo, p)  # size and hints
    return p  # proposal


def _end_faces(topo: Topology, axis: str, lo: Vec, size: Vec) -> tuple[int | None, int | None]:  # planar faces at the two ends of the long axis (start, end), largest area each
    k = "xyz".index(axis)  # axis number
    tol = 1e-6 + 1e-6 * max(size)  # position tolerance
    best: dict[int, tuple[float, int]] = {}  # end -> (area, face)
    for f in topo.faces:  # each face
        if f.type != "plane" or f.normal is None or abs(abs(f.normal[k]) - 1.0) > 1e-6:  # square to the axis only
            continue  # skip
        end = 0 if abs(f.centre[k] - lo[k]) < tol else (1 if abs(f.centre[k] - (lo[k] + size[k])) < tol else -1)  # which end
        if end >= 0 and (end not in best or f.area > best[end][0]):  # biggest wins
            best[end] = (f.area, f.index)  # keep
    return (best[0][1] if 0 in best else None, best[1][1] if 1 in best else None)  # faces


def _rule_beam(topo: Topology, size: Vec, lo: Vec, force_n: float, p: Proposal) -> bool:  # a bar at least 3x longer than wide: fixed at one end, loaded across the other
    axis = "xyz"[size.index(max(size))]  # long axis
    others = [s for i, s in enumerate(size) if "xyz"[i] != axis]  # the other two sizes
    if max(size) < 3.0 * max(others) or min(others) <= 0:  # not slender
        return False  # rule does not apply
    start, end = _end_faces(topo, axis, lo, size)  # end faces
    if start is None or end is None:  # ends are not simple flat faces
        return False  # rule does not apply
    load_axis = "z" if axis != "z" else "x"  # across the bar: down (or along x for a vertical bar)
    p.rule, p.beam_axis, p.load_axis = "beam", axis, load_axis  # remember
    p.fixtures.append(FixedFace(start, "fixed", f"Slender bar along {axis}: fixed at its {axis}-min end (cantilever)"))  # support
    p.loads.append(LoadFace("force", end, _axis_vec(load_axis, -force_n), 0.0, f"Placeholder {force_n:g} N across the free end ({load_axis} negative)"))  # load
    p.hints.append("Beam rule: the tip deflection can be compared with P L^3 / (3 E I); the full-face fixed end is stiffer than a beam model, so expect the solver to read a few percent lower.")  # hand check
    return True  # applied


def _rule_bolted(topo: Topology, shape, size: Vec, force_n: float, p: Proposal) -> bool:  # two or more parallel round holes: fix them, add self weight
    cyl = [f for f in topo.faces if f.type == "cylinder" and f.axis is not None]  # round faces
    if len(cyl) < 2:  # not enough
        return False  # rule does not apply
    ref = cyl[0].axis  # first axis
    holes = [f for f in cyl if abs(abs(_dot(f.axis, ref)) - 1.0) < 1e-6]  # parallel to it
    if len(holes) < 2:  # not a hole pattern
        return False  # rule does not apply
    p.rule = "bolted"  # rule
    for f in holes:  # each hole wall
        p.fixtures.append(FixedFace(f.index, "fixed", f"Hole wall (radius {f.radius:.2f} mm) treated as a rigid bolt"))  # support
    ax = "xyz"[max(range(3), key=lambda i: abs(ref[i]))]  # hole axis name
    others = [f for f in topo.faces if f.type == "plane" and f.normal is not None and abs(abs(f.normal["xyz".index(ax)]) - 1.0) < 1e-6]  # faces square to the holes
    if others:  # a face to load
        f = max(others, key=lambda f: (f.area, f.normal["xyz".index(ax)]))  # biggest, and the one facing the positive side on a tie
        d = tuple(-c for c in f.normal)  # push into the part
        p.loads.append(LoadFace("force", f.index, tuple(c * force_n for c in d), 0.0, f"Placeholder {force_n:g} N pressing on the largest face square to the holes"))  # load
    p.loads.append(LoadFace("gravity", -1, (0.0, 0.0, -1.0), 9.81, "Self weight"))  # weight
    return True  # applied


def _rule_base(topo: Topology, size: Vec, force_n: float, p: Proposal) -> bool:  # a part standing on a flat base: fix the lowest big face, push down on the highest
    down = [f for f in topo.faces if f.type == "plane" and f.normal is not None and f.normal[2] < -0.999]  # faces looking down
    up = [f for f in topo.faces if f.type == "plane" and f.normal is not None and f.normal[2] > 0.999]  # faces looking up
    if not down or not up:  # no base or no top
        return False  # rule does not apply
    base = max(down, key=lambda f: f.area)  # biggest bottom
    top = max(up, key=lambda f: f.area)  # biggest top
    p.rule = "base"  # rule
    p.fixtures.append(FixedFace(base.index, "fixed", "Largest downward-facing flat face treated as the mounting face"))  # support
    p.loads.append(LoadFace("force", top.index, (0.0, 0.0, -force_n), 0.0, f"Placeholder {force_n:g} N pressing down on the largest upward-facing flat face"))  # load
    return True  # applied


def _mesh_size(shape, topo: Topology, p: Proposal) -> float:  # element size from the thinnest wall and the part size, with hints
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    diag = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) or 1.0  # part size
    size = diag / 25.0  # coarse start
    try:  # the wall estimate may fail on odd shapes
        t = evaluate.thickness_analysis(shape, 0.3 * diag / 50.0 if diag > 100 else 0.2, 1500).min_mm  # thinnest wall
        p.hints.append(f"Thinnest wall about {t:.2f} mm (ray estimate): use at least 3 quadratic elements through it, so an element size of {t / 3.0:.2f} mm or less there.")  # advice
        size = min(size, t / 2.0)  # at least 2 elements through the wall (tet10)
    except FeatureError:  # no wall found
        p.hints.append("The wall thickness could not be estimated; check the mesh by refining it once (Analysis > mesh convergence).")  # advice
    radii = [f.radius for f in topo.faces if f.type == "cylinder" and f.radius]  # holes and bosses
    if radii:  # small round features
        size = min(size, 2.0 * math.pi * min(radii) / 8.0)  # at least 8 elements round the smallest hole
        p.hints.append(f"Smallest round feature has radius {min(radii):.2f} mm: about 8 elements round it needs {2.0 * math.pi * min(radii) / 8.0:.2f} mm.")  # advice
    size = max(size, diag / 120.0)  # keep the mesh solvable
    vol = volume(shape)  # mm^3
    tets = vol / (0.1179 * size ** 3)  # regular tetrahedron of edge h has volume 0.1179 h^3
    est = estimate_fem_memory(int(3 * 1.5 * tets), 10.0)  # quadratic tets: roughly 1.5 nodes per element
    p.hints.append(f"Suggested element size {size:.2f} mm: about {tets:,.0f} tetrahedra. {est.note}" + ("" if est.allowed else " This is too big for the memory budget: use a larger element size."))  # estimate
    p.hints.append("Use quadratic elements (second order); linear tetrahedra are too stiff in bending.")  # order
    return round(size, 3)  # mm


# ---- to an Analysis study --------------------------------------------------------------------
def face_name(index: int) -> str:  # the name Gmsh gives a face of a STEP import (tag = position in the part's numbering + 1)
    return f"face_{index + 1}"  # face_<tag>


def to_study(p: Proposal, step_file: str, name: str = "CAD part static") -> studies.Study:  # a pre-filled Analysis study
    st = studies.default_study("static")  # start from the example
    st.name, st.geometry, st.step_file = name, "step", step_file  # linked CAD
    st.material, st.mesh_size_mm, st.mesh_order = p.material, p.mesh_size_mm, p.mesh_order  # material and mesh
    st.fixtures = [{"face": face_name(f.face), "kind": f.kind} for f in p.fixtures]  # supports
    st.loads = [{"kind": ld.kind, "face": face_name(ld.face) if ld.face >= 0 else "", "vector": list(ld.vector), "magnitude": ld.magnitude} for ld in p.loads]  # loads
    st.last_values, st.last_units, st.last_limits = {}, {}, []  # no results yet
    return st  # study


def resolve_face_names(mesh: gm.Mesh, topo: Topology) -> dict[int, str]:  # part face index -> mesh face name, matched by area and position (not by the numbering)
    groups = {}  # name -> (area, centre)
    for nm, facets in mesh.facets.items():  # each named surface
        area, cx, cy, cz = 0.0, 0.0, 0.0, 0.0  # sums
        for facet in facets:  # each triangle
            a = mesh.facet_area(facet)  # its area
            pts = [mesh.nodes[n] for n in mesh.corners(facet)]  # corners
            area += a  # total
            cx += a * sum(q[0] for q in pts) / len(pts)  # area-weighted centre
            cy += a * sum(q[1] for q in pts) / len(pts)  # area-weighted centre
            cz += a * sum(q[2] for q in pts) / len(pts)  # area-weighted centre
        if area > 0:  # real
            groups[nm] = (area, (cx / area, cy / area, cz / area))  # keep
    out: dict[int, str] = {}  # result
    for f in topo.faces:  # each part face
        best, best_d = None, math.inf  # nearest
        for nm, (area, c) in groups.items():  # each mesh surface
            if abs(area - f.area) > 0.05 * f.area + 1e-6:  # area must agree within 5 % (the mesh is flat-faceted)
                continue  # not it
            d = math.dist(c, f.centre)  # centre distance
            if d < best_d:  # nearer
                best, best_d = nm, d  # keep
        if best is not None and best_d < 0.05 * topo.diagonal:  # close enough
            out[f.index] = best  # match
    return out  # map


# ---- running on the real part ----------------------------------------------------------------
@dataclass  # plain record
class CadRun:  # outcome of a study on a real CAD part
    result: StudyResult  # solver outcome (ok False with a message when skipped)
    mesh: gm.Mesh | None = None  # mesh used
    face_map: dict[int, str] = field(default_factory=dict)  # part face -> mesh face name
    hand: dict[str, float] = field(default_factory=dict)  # closed-form numbers when the part is a beam
    notes: list[str] = field(default_factory=list)  # plain-language remarks
    limits: list[str] = field(default_factory=lambda: list(LIMITS))  # honest limits


def beam_hand_check(shape, p: Proposal, force_n: float, youngs_mpa: float) -> dict[str, float]:  # tip deflection delta = P L^3 / (3 E I) from the exact section at mid-length
    if p.rule != "beam":  # only the beam rule has a closed form
        return {}  # nothing
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    k = "xyz".index(p.beam_axis)  # beam axis number
    lo, hi = (x0, y0, z0)[k], (x1, y1, z1)[k]  # ends
    length = hi - lo  # L
    sec = evaluate.section_properties(shape, p.beam_axis, (lo + hi) / 2.0)  # section at mid-length (prismatic bar assumed)
    inertia = sec.iu if sec.v_axis == p.load_axis else sec.iv  # I about the axis square to the load: integral of (load-direction coordinate)^2 dA
    delta = force_n * length ** 3 / (3.0 * youngs_mpa * inertia)  # Euler-Bernoulli tip deflection
    return {"length_mm": length, "inertia_mm4": inertia, "tip_deflection_mm": delta}  # numbers


def run_cad_static(shape, p: Proposal, engines: studies.EngineSet, workdir: Path, memory_gb: float = 10.0, should_stop=None, on_line=None) -> CadRun:  # mesh the part's STEP with Gmsh and solve with CalculiX
    if not engines.gmsh:  # no mesher
        return CadRun(StudyResult(False, "Gmsh", "Low", [], message="Skipped: Gmsh was not found, so the STEP part cannot be meshed. Install it or set its path in Settings."))  # clear message
    if not engines.ccx:  # no solver
        return CadRun(StudyResult(False, "CalculiX", "Low", list(calculix.STATIC_LIMITS), message="Skipped: CalculiX was not found. Install it or set its path in Settings."))  # clear message
    if not p.complete:  # nothing to solve
        return CadRun(StudyResult(False, "CalculiX", "Low", [], message="Skipped: the study needs at least one support and one load."))  # clear message
    workdir.mkdir(parents=True, exist_ok=True)  # folder
    step = workdir / "part.step"  # exported part
    occt_write_step(shape, step)  # STEP for Gmsh
    topo = Topology(shape)  # numbering
    st = to_study(p, str(step))  # study record with absolute path
    try:  # meshing can fail
        mesh = studies.build_mesh(st, engines, workdir / "mesh", p.mesh_size_mm)  # Gmsh
    except Exception as exc:  # Gmsh error
        return CadRun(StudyResult(False, "Gmsh", "Low", [], message=f"Meshing failed: {str(exc)[:400]}"))  # clear message
    if on_line:  # tell the user
        on_line(f"Mesh: {len(mesh.nodes):,} nodes, {len(mesh.elements):,} elements ({mesh.element_type}, {mesh.source})")  # size
    fmap = resolve_face_names(mesh, topo)  # match faces by geometry
    run = CadRun(StudyResult(False, "CalculiX", "Low"), mesh, fmap)  # outcome so far
    wanted = [f.face for f in p.fixtures] + [ld.face for ld in p.loads if ld.face >= 0]  # faces the study uses
    missing = [i + 1 for i in wanted if i not in fmap]  # not matched
    if missing:  # cannot continue safely
        run.result = StudyResult(False, "Gmsh", "Low", [], message=f"Could not match face(s) {missing} of the part to the mesh surfaces; no study was run (a wrong support would give a wrong result).")  # refuse
        return run  # stop
    if any(fmap[i] != face_name(i) for i in wanted):  # numbering differs from the simple rule
        run.notes.append("Gmsh numbered the faces differently from the CAD numbering; faces were matched by area and position instead.")  # remark
    mat = calculix.MATERIALS[p.material]  # material
    ss = calculix.StaticStudy(mesh, mat, [calculix.Fixture(fmap[f.face], f.kind) for f in p.fixtures],  # supports
                              [calculix.Load(ld.kind, fmap[ld.face] if ld.face >= 0 else "", ld.vector, ld.magnitude) for ld in p.loads])  # loads
    run.result = calculix.run_static(engines.ccx, ss, workdir / "ccx", memory_gb, should_stop, on_line)  # solve
    run.result.limits = list(run.result.limits) + list(LIMITS)  # add ours
    if run.result.ok and p.rule == "beam":  # compare with the formula
        force = sum(ld.vector[("x", "y", "z").index(p.load_axis)] for ld in p.loads if ld.kind == "force")  # load along the load axis
        run.hand = beam_hand_check(shape, p, abs(force), mat.youngs_mpa)  # closed form
        if run.hand:  # compared
            fea = run.result.values["max_displacement_mm"]  # solver tip
            run.hand["fea_tip_mm"] = fea  # keep both
            run.hand["ratio_fea_to_hand"] = fea / run.hand["tip_deflection_mm"]  # agreement
    if p.material_note:  # mapping remark
        run.notes.append(p.material_note)  # keep
    return run  # outcome
