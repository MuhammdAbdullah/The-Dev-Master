"""Assemblies: components placed by mates (coincident, concentric, distance, angle, parallel, perpendicular, gear, rotary drive), solved by Axiom's own least-squares mate solver on real OpenCASCADE geometry. Also the exploded-view steps, interference check, assembly BOM and STEP export."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from . import cad_geom as g  # vectors, rotations and OCP helpers

LIMITS = ("Axiom mate solver (least squares, OpenCASCADE geometry): rigid parts only, no flexible sub-assemblies, "  # honest limits, part 1
          "no limit mates or cam/slot mates yet; gear mates couple rotation only (no tooth contact); "  # part 2
          "interference uses exact boolean volumes but ignores modelled threads (threads are not modelled).")  # part 3

ASSEMBLY_FILE = "cad/assembly.axiom.json"  # where the project's assembly is saved
MATE_KINDS = ["coincident", "concentric", "distance", "angle", "parallel", "perpendicular", "gear", "rotation"]  # every mate the solver knows
GROUND = "(ground)"  # name used for the fixed world in a mate reference
LENGTH_SCALE = 50.0  # mm weight given to direction errors so they compare with distance errors
TOLERANCE = 1e-6  # residual below which a mate counts as satisfied (mm, or mm-equivalent for directions)


# ---- data ------------------------------------------------------------------------------------
@dataclass  # plain record
class Component:  # one part placed in the assembly
    name: str  # unique instance name, for example "Standoff 2"
    source: dict  # how to make its shape: {"kind": "box"|"cylinder"|"step"|"fastener", ...}
    placement: g.Placement = field(default_factory=g.Placement)  # where it is
    fixed: bool = False  # fixed parts never move (the first part is usually fixed)
    part_no: str = ""  # part number for the BOM
    description: str = ""  # BOM description
    material: str = ""  # BOM material
    colour: str = "#C9CED6"  # colour in the 3D view
    hidden: bool = False  # hidden in the 3D view

    def to_json(self) -> dict:  # saved form
        data = asdict(self)  # plain fields
        data["placement"] = self.placement.to_json()  # placement in readable form
        return data  # dictionary

    @staticmethod  # build from saved form
    def from_json(data: dict) -> "Component":  # inverse of to_json
        data = dict(data)  # copy
        data["placement"] = g.Placement.from_json(data.get("placement", {}))  # placement
        return Component(**data)  # record


@dataclass  # plain record
class Ref:  # a geometric reference on a component (or the ground), in the component's own coordinates
    component: str  # component name, or GROUND
    name: str  # for example "Face 3 (plane)", "Axis of Face 5", "Top plane"
    kind: str  # "plane", "axis" or "point"
    origin: g.Vec  # a point on it (mm, local)
    direction: g.Vec = (0.0, 0.0, 1.0)  # plane normal or axis direction (local, unit)
    radius: float = 0.0  # cylinder radius for axes taken from round faces


@dataclass  # plain record
class Mate:  # one mate between two references
    kind: str  # one of MATE_KINDS
    a: Ref  # first reference
    b: Ref  # second reference
    value: float = 0.0  # distance in mm, angle in degrees, gear ratio, or drive angle in degrees
    aligned: bool | None = None  # direction sense: None = mate default (planes opposed, axes aligned)
    name: str = ""  # shown in the mate list
    suppressed: bool = False  # switched off
    state: dict = field(default_factory=dict)  # solver memory (gear start angles and unwrapped angles)

    def default_aligned(self) -> bool:  # touching faces point at each other; axes point the same way
        if self.aligned is not None:  # user choice wins
            return self.aligned  # as chosen
        return not (self.a.kind == "plane" and self.b.kind == "plane" and self.kind in ("coincident", "distance"))  # opposed for planes


@dataclass  # plain record
class ExplodeStep:  # one step of the exploded view
    name: str  # "Explode step 1"
    components: list[str]  # which parts move
    direction: g.Vec  # world direction (unit)
    distance: float  # how far (mm)


@dataclass  # plain record
class SolveReport:  # what the solver found
    ok: bool  # every mate satisfied
    iterations: int  # solver iterations used
    residual: float  # largest remaining mate error
    free_dof: int  # degrees of freedom left in the whole assembly
    status: dict[str, str]  # component -> "fixed", "fully defined" or "under defined (n DOF)"
    mate_errors: dict[str, float]  # mate name -> its remaining error
    conflicts: list[str]  # mates that could not be satisfied (over-defined or impossible)
    limits: str = LIMITS  # honest limits

    def summary(self) -> str:  # one line for the status bar
        if self.conflicts:  # over-defined
            return f"Over defined: {', '.join(self.conflicts)} not satisfied"  # which ones
        if self.free_dof:  # still free
            return f"Under defined: {self.free_dof} degrees of freedom left"  # how many
        return "Fully defined"  # done


# ---- shapes and references -------------------------------------------------------------------
_SHAPE_CACHE: dict[str, object] = {}  # source JSON -> OpenCASCADE shape (shapes are expensive to rebuild)


def component_shape(comp: Component, project_root: Path | None = None):  # the component's shape in its own coordinates
    key = json.dumps(comp.source, sort_keys=True) + str(project_root or "")  # cache key
    if key in _SHAPE_CACHE:  # built before
        return _SHAPE_CACHE[key]  # reuse
    src = comp.source  # shorthand
    kind = src.get("kind")  # what to build
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder  # primitives
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    if kind == "box":  # block with its origin at the lower corner unless centred
        x, y, z = src["size"]  # sizes
        corner = (-x / 2, -y / 2, 0.0) if src.get("centred", True) else (0.0, 0.0, 0.0)  # centred in x, y by default
        shape = BRepPrimAPI_MakeBox(gp_Pnt(*corner), x, y, z).Shape()  # block
        for cx, cy, cz, dx, dy, dz in src.get("cuts", []):  # optional rectangular cut-outs (corner and size)
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean cut
            shape = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeBox(gp_Pnt(cx, cy, cz), dx, dy, dz).Shape()).Shape()  # cut it
        for hx, hy, hd in src.get("holes", []):  # optional through holes along z
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean cut
            drill = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(hx, hy, -1), gp_Dir(0, 0, 1)), hd / 2, z + 2).Shape()  # drill
            shape = BRepAlgoAPI_Cut(shape, drill).Shape()  # cut
    elif kind == "cylinder":  # round part along +z from the origin
        shape = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), src["radius"], src["height"]).Shape()  # cylinder
        if src.get("bore"):  # optional bore
            from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean cut
            bore = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -1), gp_Dir(0, 0, 1)), src["bore"] / 2, src["height"] + 2).Shape()  # bore
            shape = BRepAlgoAPI_Cut(shape, bore).Shape()  # cut
    elif kind == "fastener":  # library fastener
        from . import cad_fasteners  # fastener library
        shape = cad_fasteners.make_shape(src["type"], src["size"], src.get("length", 0.0))  # real solid
    elif kind == "step":  # any STEP file in the project
        from .cad import occt_read_step  # STEP reader
        path = Path(src["path"])  # file
        if not path.is_absolute() and project_root:  # project-relative
            path = Path(project_root) / path  # full path
        shape = occt_read_step(path)  # read
    else:  # unknown
        raise ValueError(f"Unknown component source: {kind}")  # clear error
    _SHAPE_CACHE[key] = shape  # remember
    return shape  # shape


def references(comp_name: str, shape) -> list[Ref]:  # every plane, axis and point a mate can use on this shape (local coordinates)
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface type
    from OCP.BRepGProp import BRepGProp  # face centre
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane  # surface kinds
    from OCP.GProp import GProp_GProps  # properties
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED  # face walking and orientation
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.TopoDS import TopoDS  # casts
    refs = [Ref(comp_name, "Origin", "point", (0.0, 0.0, 0.0)),  # origin point
            Ref(comp_name, "Top plane", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),  # XY
            Ref(comp_name, "Front plane", "plane", (0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),  # XZ
            Ref(comp_name, "Right plane", "plane", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)),  # YZ
            Ref(comp_name, "Z axis", "axis", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))]  # main axis
    exp = TopExp_Explorer(shape, TopAbs_FACE)  # every face
    n = 0  # face counter
    seen_axes: list[tuple[g.Vec, g.Vec]] = []  # avoid listing the same axis twice (holes split into two half faces)
    while exp.More():  # each face
        n += 1  # count
        face = g.static(TopoDS, "Face")(exp.Current())  # cast
        surf = BRepAdaptor_Surface(face)  # its surface
        props = GProp_GProps()  # area properties
        g.static(BRepGProp, "SurfaceProperties")(face, props)  # centre of the face
        c = props.CentreOfMass()  # centre
        centre = (c.X(), c.Y(), c.Z())  # as a tuple
        kind = surf.GetType()  # surface kind
        if kind == GeomAbs_Plane:  # flat face
            ax = surf.Plane().Axis().Direction()  # normal of the plane
            normal = (ax.X(), ax.Y(), ax.Z())  # tuple
            if face.Orientation() == TopAbs_REVERSED:  # material on the other side
                normal = g.mul(normal, -1.0)  # outward normal
            refs.append(Ref(comp_name, f"Face {n} (plane)", "plane", centre, g.unit(normal)))  # plane reference
        elif kind in (GeomAbs_Cylinder, GeomAbs_Cone):  # round face: its axis
            cyl = surf.Cylinder() if kind == GeomAbs_Cylinder else surf.Cone()  # surface
            loc, d = cyl.Axis().Location(), cyl.Axis().Direction()  # axis
            p0, dv = (loc.X(), loc.Y(), loc.Z()), (d.X(), d.Y(), d.Z())  # tuples
            foot = g.add(p0, g.mul(dv, g.dot(g.sub(centre, p0), dv)))  # point on the axis level with the face centre
            if any(g.norm(g.cross(dv, d2)) < 1e-9 and g.norm(g.cross(g.sub(foot, p2), dv)) < 1e-6 for p2, d2 in seen_axes):  # same axis as before
                exp.Next()  # skip
                continue  # next face
            seen_axes.append((foot, dv))  # remember
            radius = cyl.Radius() if kind == GeomAbs_Cylinder else cyl.RefRadius()  # size of the round face
            refs.append(Ref(comp_name, f"Axis of face {n} (Ø{2 * radius:.2f})", "axis", foot, g.unit(dv), radius))  # axis reference
        exp.Next()  # next face
    return refs  # every reference


def ground_refs() -> list[Ref]:  # references on the fixed world
    return [Ref(GROUND, "Top plane", "plane", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), Ref(GROUND, "Front plane", "plane", (0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),  # planes
            Ref(GROUND, "Right plane", "plane", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)), Ref(GROUND, "Origin", "point", (0.0, 0.0, 0.0)),  # plane and origin
            Ref(GROUND, "Z axis", "axis", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))]  # axis


# ---- the assembly ----------------------------------------------------------------------------
@dataclass  # plain record
class Assembly:  # components, mates and exploded-view steps
    name: str = "Assembly"  # shown in the tree
    components: list[Component] = field(default_factory=list)  # parts
    mates: list[Mate] = field(default_factory=list)  # mates
    explode_steps: list[ExplodeStep] = field(default_factory=list)  # exploded view
    project_root: Path | None = None  # for project-relative STEP files

    # ---- editing ----
    def component(self, name: str) -> Component:  # find a component by name
        for c in self.components:  # each part
            if c.name == name:  # match
                return c  # found
        raise KeyError(name)  # missing

    def unique_name(self, base: str) -> str:  # "Standoff" -> "Standoff 3"
        names = {c.name for c in self.components}  # taken names
        n = 1  # counter
        while f"{base} {n}" in names:  # taken
            n += 1  # next
        return f"{base} {n}"  # free name

    def add(self, comp: Component) -> Component:  # insert a component (the first one is fixed, like the familiar tool)
        if not self.components and not comp.fixed:  # first part
            comp.fixed = True  # fixed to the origin
        self.components.append(comp)  # keep it
        return comp  # it

    def remove(self, name: str) -> None:  # delete a component and its mates
        self.components = [c for c in self.components if c.name != name]  # drop the part
        self.mates = [m for m in self.mates if name not in (m.a.component, m.b.component)]  # drop its mates
        for st in self.explode_steps:  # drop it from explode steps
            st.components = [c for c in st.components if c != name]  # filtered

    def refs(self, comp_name: str) -> list[Ref]:  # references on one component (or the ground)
        if comp_name == GROUND:  # the world
            return ground_refs()  # fixed references
        return references(comp_name, self.shape(comp_name))  # from its geometry

    def ref(self, comp_name: str, ref_name: str) -> Ref:  # one reference by names
        for r in self.refs(comp_name):  # each reference
            if r.name == ref_name:  # match
                return r  # found
        raise KeyError(f"{comp_name}: {ref_name}")  # missing

    def add_mate(self, kind: str, a: Ref, b: Ref, value: float = 0.0, aligned: bool | None = None, name: str = "") -> Mate:  # add a mate
        if kind not in MATE_KINDS:  # unknown kind
            raise ValueError(f"Unknown mate {kind}; choose from {', '.join(MATE_KINDS)}")  # clear error
        _check_refs(kind, a, b)  # right kinds of reference
        mate = Mate(kind, a, b, value, aligned, name or f"{kind.capitalize()} {len(self.mates) + 1}")  # record
        self.mates.append(mate)  # keep it
        return mate  # it

    def shape(self, comp_name: str):  # local shape of a component
        return component_shape(self.component(comp_name), self.project_root)  # cached build

    def placed_shape(self, comp: Component, placement: g.Placement | None = None):  # shape in world coordinates
        return g.occt_transform(component_shape(comp, self.project_root), placement or comp.placement)  # moved copy

    # ---- solving ----
    def solve(self, max_iterations: int = 60) -> SolveReport:  # move free components until every mate holds
        return solve(self, max_iterations)  # see solve() below

    # ---- exploded view ----
    def exploded_placements(self, factor: float = 1.0) -> dict[str, g.Placement]:  # placement of each part with steps played up to factor (0..1)
        out = {c.name: g.Placement(c.placement.rotation, c.placement.translation) for c in self.components}  # start assembled
        n = len(self.explode_steps)  # step count
        for i, step in enumerate(self.explode_steps):  # play steps in order
            amount = max(0.0, min(1.0, factor * n - i)) if n else 0.0  # how much of this step is done
            for name in step.components:  # each moving part
                if name in out:  # still in the assembly
                    p = out[name]  # current placement
                    out[name] = g.Placement(p.rotation, g.add(p.translation, g.mul(g.unit(step.direction), step.distance * amount)))  # moved
        return out  # placements

    def auto_explode(self, distance: float = 40.0) -> None:  # one step per non-fixed part, outward from the assembly centre (like auto-explode)
        self.explode_steps = []  # start again
        centre = self.centre()  # middle of the assembly
        for comp in self.components:  # each part
            if comp.fixed:  # the base stays put
                continue  # skip
            if comp.source.get("kind") == "fastener":  # screws and nuts come out along their own axis
                up = tuple(round(v, 9) + 0.0 for v in comp.placement.direction((0.0, 0.0, 1.0)))  # fastener axis in the world (rounded so -1e-16 shows as 0)
                screw = comp.source.get("type") in ("shcs", "hex_bolt", "csk")  # screws come out furthest, spacers and nuts just clear their seat
                self.explode_steps.append(ExplodeStep(f"Explode step {len(self.explode_steps) + 1}", [comp.name], up, distance * (2.5 if screw else 0.5)))  # stacked order: base, spacers, parts, screws
                continue  # next part
            lo, hi = g.occt_bbox(self.placed_shape(comp))  # where it is
            mid = g.mul(g.add(lo, hi), 0.5)  # its centre
            d = g.sub(mid, centre)  # outward
            axis = max(range(3), key=lambda k: abs(d[k]))  # strongest axis, so parts slide along x, y or z like a hand-made explode
            if abs(d[axis]) < 1e-6:  # at the centre
                axis, sign = 2, 1.0  # lift straight up
            else:  # off centre
                sign = math.copysign(1.0, d[axis])  # outward sense
            direction = tuple(sign if k == axis else 0.0 for k in range(3))  # unit axis direction
            self.explode_steps.append(ExplodeStep(f"Explode step {len(self.explode_steps) + 1}", [comp.name], direction, distance))  # one step

    def centre(self) -> g.Vec:  # middle of the assembly's bounding box
        lo, hi = self.bbox()  # box
        return g.mul(g.add(lo, hi), 0.5)  # centre

    def bbox(self, placements: dict[str, g.Placement] | None = None) -> tuple[g.Vec, g.Vec]:  # box round every visible part
        los, his = [], []  # corners
        for comp in self.components:  # each part
            lo, hi = g.occt_bbox(self.placed_shape(comp, (placements or {}).get(comp.name)))  # its box
            los.append(lo)  # keep
            his.append(hi)  # keep
        if not los:  # empty assembly
            return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)  # nothing
        return tuple(min(p[k] for p in los) for k in range(3)), tuple(max(p[k] for p in his) for k in range(3))  # type: ignore[return-value]  # overall box

    # ---- checks and outputs ----
    def interference(self, min_volume: float = 1e-3) -> list[tuple[str, str, float, str]]:  # pairs of parts that overlap: names, overlap volume (mm^3), note
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # boolean common
        placed = [(c.name, self.placed_shape(c)) for c in self.components]  # world shapes
        boxes = {n: g.occt_bbox(s) for n, s in placed}  # boxes for a quick pre-check
        found = []  # result
        for i, (na, sa) in enumerate(placed):  # each pair once
            for nb, sb in placed[i + 1:]:  # later parts
                (alo, ahi), (blo, bhi) = boxes[na], boxes[nb]  # boxes
                if any(ahi[k] < blo[k] - 1e-6 or bhi[k] < alo[k] - 1e-6 for k in range(3)):  # boxes apart: no clash possible
                    continue  # skip the boolean
                vol = g.occt_volume(BRepAlgoAPI_Common(sa, sb).Shape())  # exact overlap volume
                if vol > min_volume:  # real overlap (touching faces give zero)
                    found.append((na, nb, vol, _clash_note(self.component(na), self.component(nb))))  # report it
        return found  # clashes

    def bom(self) -> list[dict]:  # assembly BOM: identical parts grouped, item numbers in insertion order
        rows: dict[str, dict] = {}  # key -> row
        for comp in self.components:  # each part
            key = comp.part_no or comp.name.rstrip("0123456789 ")  # same part number = same line
            if key not in rows:  # first of its kind
                rows[key] = {"item": len(rows) + 1, "part_no": comp.part_no or key, "description": comp.description or key, "material": comp.material, "qty": 0, "components": []}  # new line
            rows[key]["qty"] += 1  # count it
            rows[key]["components"].append(comp.name)  # which instances
        return list(rows.values())  # in order

    def export_step(self, path: Path, factor: float = 0.0) -> Path:  # whole assembly (optionally exploded) as one STEP file of real solids
        from .cad import occt_write_step  # STEP writer
        places = self.exploded_placements(factor)  # where each part is
        shapes = [self.placed_shape(c, places[c.name]) for c in self.components]  # moved solids
        occt_write_step(g.occt_compound(shapes), Path(path))  # write
        return Path(path)  # file

    def meshes(self, placements: dict[str, g.Placement] | None = None, deflection: float = 0.3) -> list[tuple[str, list, str]]:  # (name, triangles, colour) for the 3D view
        out = []  # result
        for comp in self.components:  # each part
            if comp.hidden:  # hidden parts are not drawn
                continue  # skip
            tris = g.occt_triangles(component_shape(comp, self.project_root), deflection)  # local mesh
            p = (placements or {}).get(comp.name, comp.placement)  # placement
            out.append((comp.name, [tuple(p.point(v) for v in t) for t in tris], comp.colour))  # moved triangles
        return out  # meshes

    # ---- files ----
    def to_json(self) -> dict:  # saved form
        return {"schema": 1, "name": self.name, "components": [c.to_json() for c in self.components],  # parts
                "mates": [_mate_json(m) for m in self.mates], "explode_steps": [asdict(s) for s in self.explode_steps], "limits": LIMITS}  # mates and steps

    def save(self, path: Path) -> Path:  # write the assembly file
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        path.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")  # write JSON
        return path  # file

    @staticmethod  # read a saved assembly
    def load(path: Path, project_root: Path | None = None) -> "Assembly":  # inverse of save
        data = json.loads(Path(path).read_text(encoding="utf-8"))  # parse
        asm = Assembly(data.get("name", "Assembly"), project_root=project_root)  # empty
        asm.components = [Component.from_json(c) for c in data.get("components", [])]  # parts
        asm.mates = [_mate_from_json(m) for m in data.get("mates", [])]  # mates
        asm.explode_steps = [ExplodeStep(s["name"], list(s["components"]), tuple(s["direction"]), float(s["distance"])) for s in data.get("explode_steps", [])]  # type: ignore[arg-type]  # steps
        return asm  # assembly


def _clash_note(a: Component, b: Component) -> str:  # explain an overlap: a screw in a tapped part is expected, because threads are not modelled
    kinds = {c.source.get("type") for c in (a, b) if c.source.get("kind") == "fastener"}  # fastener types involved
    if kinds & {"shcs", "hex_bolt", "csk"} and kinds & {"standoff", "nut"}:  # screw into a nut or standoff
        return "Expected: screw thread engaging a tapped part (threads are not modelled)"  # not a real clash
    return "Clash"  # real interference


def _mate_json(m: Mate) -> dict:  # saved form of a mate
    data = asdict(m)  # everything
    data["state"] = {k: v for k, v in m.state.items() if k in ("zero_a", "zero_b", "last_a", "last_b")}  # only plain numbers
    return data  # dictionary


def _mate_from_json(d: dict) -> Mate:  # inverse of _mate_json
    ra, rb = (Ref(r["component"], r["name"], r["kind"], tuple(r["origin"]), tuple(r["direction"]), r.get("radius", 0.0)) for r in (d["a"], d["b"]))  # type: ignore[arg-type]  # references
    return Mate(d["kind"], ra, rb, d.get("value", 0.0), d.get("aligned"), d.get("name", ""), d.get("suppressed", False), d.get("state", {}))  # record


def _check_refs(kind: str, a: Ref, b: Ref) -> None:  # refuse mates that make no sense, with a plain reason
    pair = {a.kind, b.kind}  # reference kinds
    if a.component == b.component:  # same part
        raise ValueError("A mate needs references on two different parts")  # clear error
    if kind in ("concentric", "gear") and pair != {"axis"}:  # axes only
        raise ValueError(f"{kind.capitalize()} needs two axes (pick round faces)")  # clear error
    if kind == "rotation" and b.kind != "axis":  # drive about an axis
        raise ValueError("Rotation drive needs an axis on the driven part")  # clear error
    if kind in ("angle", "parallel", "perpendicular") and "point" in pair:  # directions only
        raise ValueError(f"{kind.capitalize()} needs planes or axes, not points")  # clear error


# ---- the solver ------------------------------------------------------------------------------
def _world(ref: Ref, places: dict[str, g.Placement]) -> tuple[g.Vec, g.Vec]:  # reference origin and direction in world coordinates
    if ref.component == GROUND:  # the world
        return ref.origin, ref.direction  # unchanged
    p = places[ref.component]  # its placement
    return p.point(ref.origin), p.direction(ref.direction)  # moved


def _raw_turn(mate: Mate, which: str, places: dict[str, g.Placement]) -> float:  # angle of one side about its own axis, in -pi..pi, measured against a reference direction
    ref = mate.a if which == "a" else mate.b  # reference on this side
    _, axis = _world(ref, places)  # axis now (world)
    if mate.kind == "rotation" and which == "b":  # drive: measure b against a direction carried by part a
        other = mate.a  # the part it turns relative to
        w = g.any_perpendicular(other.direction)  # a fixed direction across a's axis (a's own coordinates)
        w = places[other.component].direction(w) if other.component != GROUND else w  # carried with part a
    else:  # gear sides (and the drive's own side a) are measured against the world
        w = g.any_perpendicular(axis)  # a world direction across the axis
    if ref.component == GROUND:  # the ground never turns
        return 0.0  # zero
    v = places[ref.component].direction(g.any_perpendicular(ref.direction))  # a direction across the axis carried by the part
    w = g.unit(g.sub(w, g.mul(axis, g.dot(w, axis))))  # reference direction flattened onto the turning plane
    v = g.unit(g.sub(v, g.mul(axis, g.dot(v, axis))))  # part direction flattened onto the turning plane
    return math.atan2(g.dot(g.cross(w, v), axis), g.dot(w, v))  # signed angle


def _turn_angle(mate: Mate, which: str, places: dict[str, g.Placement]) -> float:  # how far a side has turned since the mate was made (radians, unwrapped)
    raw = _raw_turn(mate, which, places) - mate.state.get(f"zero_{which}", 0.0)  # angle from the start
    last = mate.state.get(f"last_{which}", 0.0)  # angle at the last accepted solve
    return raw + 2 * math.pi * round((last - raw) / (2 * math.pi))  # unwrapped to the turn nearest the last angle


def _remember_home(mate: Mate, places: dict[str, g.Placement]) -> None:  # store where gear and rotation mates start counting from
    if "zero_a" in mate.state:  # already set
        return  # keep it
    if mate.kind == "rotation":  # a drive counts from the solved, aligned position, so line the axes up first
        mate.state["zero_a"] = mate.state["zero_b"] = 0.0  # absolute angle (0 = part's own reference direction lines up with part a's)
    else:  # gears count from where the parts are now
        for which in ("a", "b"):  # both sides
            mate.state[f"zero_{which}"] = _raw_turn(mate, which, places)  # starting angle
    mate.state["last_a"] = mate.state["last_b"] = 0.0  # no turns yet


def mate_residual(mate: Mate, places: dict[str, g.Placement]) -> list[float]:  # errors that are zero when the mate holds
    pa, da = _world(mate.a, places)  # first reference in world space
    pb, db = _world(mate.b, places)  # second reference in world space
    s = 1.0 if mate.default_aligned() else -1.0  # +1: same direction, -1: opposed
    L = LENGTH_SCALE  # weight for direction errors
    kinds = (mate.a.kind, mate.b.kind)  # reference kinds
    k = mate.kind  # mate kind
    if k in ("coincident", "distance"):  # touching or offset
        offset = mate.value if k == "distance" else 0.0  # gap in mm
        if kinds == ("plane", "plane"):  # face to face
            return [*g.mul(g.sub(db, g.mul(da, s)), L), g.dot(g.sub(pb, pa), da) - offset]  # normals lined up, gap along the normal
        if "plane" in kinds and "point" in kinds:  # point on a plane
            (pp, dp), q = ((pa, da), pb) if kinds[0] == "plane" else ((pb, db), pa)  # which is which
            return [g.dot(g.sub(q, pp), dp) - offset]  # height above the plane
        if kinds == ("point", "point"):  # point to point
            if k == "distance":  # at a distance
                return [g.norm(g.sub(pb, pa)) - offset]  # separation
            return list(g.sub(pb, pa))  # same point
        if kinds == ("axis", "axis"):  # collinear (coincident) or parallel at a distance
            if k == "distance":  # parallel axes at a distance
                return [*g.mul(g.cross(da, db), L), g.norm(g.cross(g.sub(pb, pa), da)) - offset]  # parallel, separation
            return [*g.mul(g.sub(db, g.mul(da, s)), L), *g.cross(g.sub(pb, pa), da)]  # same line
        if "axis" in kinds and "point" in kinds:  # point on an axis
            (pp, dp), q = ((pa, da), pb) if kinds[0] == "axis" else ((pb, db), pa)  # which is which
            return list(g.cross(g.sub(q, pp), dp)) if k == "coincident" else [g.norm(g.cross(g.sub(q, pp), dp)) - offset]  # on the line or at a distance
        if "axis" in kinds and "plane" in kinds:  # axis lying in a plane (coincident) or parallel at a distance
            (pp, dp), (qa, qd) = ((pa, da), (pb, db)) if kinds[0] == "plane" else ((pb, db), (pa, da))  # which is which
            return [g.dot(qd, dp) * L, g.dot(g.sub(qa, pp), dp) - offset]  # parallel to the plane, at the offset
    if k == "concentric":  # same axis line
        return [*g.mul(g.sub(db, g.mul(da, s)), L), *g.cross(g.sub(pb, pa), da)]  # parallel and on the line
    if k == "parallel":  # same direction
        return list(g.mul(g.sub(db, g.mul(da, s)), L))  # directions equal (or opposed)
    if k == "perpendicular":  # at right angles
        return [g.dot(da, db) * L]  # zero dot product
    if k == "angle":  # at an angle (degrees)
        return [(g.dot(da, db) - math.cos(math.radians(mate.value))) * L]  # cosine of the angle
    if k == "gear":  # b turns ratio times a, the other way round (external gears) unless aligned
        ta, tb = _turn_angle(mate, "a", places), _turn_angle(mate, "b", places)  # turns since the mate was made
        sense = 1.0 if mate.aligned else -1.0  # external gears reverse
        return [(tb - sense * mate.value * ta) * L]  # coupled turns
    if k == "rotation":  # drive: b turned value degrees about its axis relative to a
        tb = _turn_angle(mate, "b", places)  # turn of b measured against part a
        return [(tb - math.radians(mate.value)) * L]  # required turn
    raise ValueError(f"Mate {mate.name}: unsupported references {kinds} for {k}")  # clear error


def _residuals(asm: Assembly, places: dict[str, g.Placement]) -> list[float]:  # every mate error in one list
    out: list[float] = []  # result
    for m in asm.mates:  # each mate
        if not m.suppressed:  # active
            out += mate_residual(m, places)  # its errors
    return out  # errors


def _apply(base: dict[str, g.Placement], free: list[str], x: list[float]) -> dict[str, g.Placement]:  # placements after a small move x (6 numbers per free part)
    out = dict(base)  # unchanged parts
    for i, name in enumerate(free):  # each free part
        dt, dw = x[6 * i:6 * i + 3], x[6 * i + 3:6 * i + 6]  # move and turn
        p = base[name]  # start
        rot = g.mat_mul(g.rot_from_vector(tuple(v / LENGTH_SCALE for v in dw)), p.rotation)  # type: ignore[arg-type]  # turn about the world axes (scaled so turns and moves balance)
        out[name] = g.Placement(rot, g.add(p.translation, tuple(dt)))  # type: ignore[arg-type]  # moved
    return out  # placements


def _jacobian(asm: Assembly, base: dict[str, g.Placement], free: list[str], r0: list[float], h: float = 1e-6) -> list[list[float]]:  # numeric derivatives of every error by every unknown
    n = 6 * len(free)  # unknowns
    cols = []  # one column per unknown
    for j in range(n):  # each unknown
        x = [0.0] * n  # zero move
        x[j] = h  # nudge one
        r = _residuals(asm, _apply(base, free, x))  # errors after the nudge
        cols.append([(ri - r0i) / h for ri, r0i in zip(r, r0)])  # slope
    return [list(row) for row in zip(*cols)] if cols else []  # rows = errors, columns = unknowns


def _solve_linear(a: list[list[float]], b: list[float]) -> list[float]:  # Gaussian elimination with partial pivoting (small dense systems)
    n = len(b)  # size
    m = [row[:] + [b[i]] for i, row in enumerate(a)]  # augmented matrix
    for col in range(n):  # each column
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))  # best pivot row
        if abs(m[piv][col]) < 1e-14:  # singular direction (damping normally prevents this)
            continue  # leave it
        m[col], m[piv] = m[piv], m[col]  # swap rows
        for r in range(col + 1, n):  # rows below
            f = m[r][col] / m[col][col]  # factor
            if f:  # skip zeros
                for c in range(col, n + 1):  # eliminate
                    m[r][c] -= f * m[col][c]  # subtract
    x = [0.0] * n  # result
    for r in range(n - 1, -1, -1):  # back substitution
        if abs(m[r][r]) < 1e-14:  # singular
            continue  # leave zero
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]  # solve
    return x  # unknowns


def _rank(rows: list[list[float]], tol: float = 1e-6) -> int:  # numeric rank by elimination
    m = [r[:] for r in rows]  # copy
    if not m:  # no rows
        return 0  # zero
    ncol = len(m[0])  # columns
    scale = max((abs(v) for r in m for v in r), default=1.0) or 1.0  # largest entry
    rank, row = 0, 0  # counters
    for col in range(ncol):  # each column
        piv = max(range(row, len(m)), key=lambda r: abs(m[r][col]), default=None)  # best pivot
        if piv is None or abs(m[piv][col]) < tol * scale:  # nothing left in this column
            continue  # free direction
        m[row], m[piv] = m[piv], m[row]  # swap
        for r in range(row + 1, len(m)):  # eliminate below
            f = m[r][col] / m[row][col]  # factor
            for c in range(col, ncol):  # each column
                m[r][c] -= f * m[row][c]  # subtract
        rank += 1  # one more independent row
        row += 1  # next row
        if row == len(m):  # out of rows
            break  # done
    return rank  # rank


def solve(asm: Assembly, max_iterations: int = 60) -> SolveReport:  # two passes: line parts up first, then add the turn-counting mates
    turning = [m for m in asm.mates if m.kind in ("gear", "rotation") and not m.suppressed]  # mates that count turns about an axis
    if turning and any("zero_a" not in m.state for m in turning):  # turn angles mean little until the axes line up
        for m in turning:  # switch them off for the first pass
            m.suppressed = True  # off
        try:  # first pass
            _lm(asm, max_iterations)  # positions and axes only
        finally:  # always switch them back on
            for m in turning:  # each one
                m.suppressed = False  # on again
    it = _lm(asm, max_iterations)  # every mate
    free = [c.name for c in asm.components if not c.fixed]  # parts the solver may move
    return _report(asm, {c.name: c.placement for c in asm.components}, free, it)  # what happened


def _lm(asm: Assembly, max_iterations: int) -> int:  # Levenberg-Marquardt over 6 unknowns per free part; returns iterations used
    free = [c.name for c in asm.components if not c.fixed]  # parts the solver may move
    places = {c.name: c.placement for c in asm.components}  # current placements
    for m in asm.mates:  # gear and rotation mates count turns from where they start
        if m.kind in ("gear", "rotation") and not m.suppressed:  # active turn-counting mates
            _remember_home(m, places)  # remember home
    lam = 1e-3  # damping
    r = _residuals(asm, places)  # errors now
    cost = sum(v * v for v in r)  # squared error
    it = 0  # iterations used
    for it in range(1, max_iterations + 1):  # iterate
        if not r or max(abs(v) for v in r) < TOLERANCE * 1e-2 or not free:  # converged or nothing to move
            break  # done
        J = _jacobian(asm, places, free, r)  # slopes
        n = 6 * len(free)  # unknowns
        jtj = [[sum(J[k][i] * J[k][j] for k in range(len(r))) for j in range(n)] for i in range(n)]  # J^T J
        jtr = [sum(J[k][i] * r[k] for k in range(len(r))) for i in range(n)]  # J^T r
        improved = False  # step accepted?
        for _ in range(12):  # adjust damping until the error falls
            a = [[jtj[i][j] + (lam * (jtj[i][i] + 1e-9) if i == j else 0.0) for j in range(n)] for i in range(n)]  # damped normal equations
            dx = _solve_linear(a, [-v for v in jtr])  # step
            trial = _apply(places, free, dx)  # moved placements
            r_new = _residuals(asm, trial)  # new errors
            c_new = sum(v * v for v in r_new)  # new squared error
            if c_new < cost:  # better
                places, r, cost = trial, r_new, c_new  # accept
                lam = max(lam / 3, 1e-12)  # trust the model more
                improved = True  # accepted
                break  # next iteration
            lam *= 4  # trust the model less
        if not improved:  # stuck: the mates cannot all hold
            break  # stop
    for comp in asm.components:  # write back
        comp.placement = places[comp.name]  # solved placement
    for m in asm.mates:  # remember the turn reached, so the next solve unwraps from here
        if m.kind in ("gear", "rotation"):  # turn-counting mates
            for which in ("a", "b"):  # both sides
                if "zero_a" in m.state:  # only mates that took part
                    m.state[f"last_{which}"] = _turn_angle(m, which, places)  # unwrapped angle
    return it  # iterations used


def _report(asm: Assembly, places: dict[str, g.Placement], free: list[str], iterations: int) -> SolveReport:  # degrees of freedom and mate errors
    errors = {m.name: max((abs(v) for v in mate_residual(m, places)), default=0.0) for m in asm.mates if not m.suppressed}  # error per mate
    conflicts = [n for n, e in errors.items() if e > TOLERANCE * 1e3]  # mates clearly not met
    r = _residuals(asm, places)  # all errors
    status: dict[str, str] = {}  # per part
    total_free = 0  # whole assembly
    if free:  # something can move
        J = _jacobian(asm, places, free, r) if r else []  # slopes at the solution
        total_free = 6 * len(free) - _rank(J)  # unconstrained directions
        for i, name in enumerate(free):  # each free part on its own
            cols = [[row[6 * i + k] for k in range(6)] for row in J]  # its six columns
            left = 6 - _rank(cols)  # directions no mate controls for this part
            status[name] = "fully defined" if left == 0 else f"under defined ({left} DOF)"  # familiar wording
    for comp in asm.components:  # fixed parts
        if comp.fixed:  # fixed
            status[comp.name] = "fixed"  # stays put
    worst = max(errors.values(), default=0.0)  # largest error
    return SolveReport(not conflicts, iterations, worst, total_free, status, errors, conflicts)  # report


# ---- a ready-made assembly: RB-1 chassis, standoffs, board, screws, motors and wheels ----------------
def rb1_demo(params=None) -> Assembly:  # the buggy's mechanical assembly, built only from mates (used by the template and the tests)
    from . import cad_fasteners as fl  # fastener library
    from .cad import ChassisParams, board_holes  # chassis numbers
    p = params or ChassisParams()  # default chassis
    asm = Assembly("RB-1 assembly")  # empty assembly
    holes = board_holes(p)  # PCB holes in the plate
    notches = [[p.axle_x - p.wheel_cut_length / 2, y0, -1.0, p.wheel_cut_length, p.wheel_cut_depth, p.thickness + 2] for y0 in (p.width / 2 - p.wheel_cut_depth, -p.width / 2)]  # wheel notches, as in the chassis part
    chassis = asm.add(Component("Chassis 1", {"kind": "box", "size": [p.length, p.width, p.thickness], "holes": [[x, y, p.hole_d] for x, y in holes], "cuts": notches},  # plate with holes and notches
                                part_no="RB1-CH-001", description="Chassis plate", material=p.material, colour="#F5A524"))  # BOM data
    board_w, board_h = p.board_hole_pitch_x + 10, p.board_hole_pitch_y + 10  # board 5 mm bigger than the hole pattern on each side
    pcb = asm.add(Component("PCB 1", {"kind": "box", "size": [board_w, board_h, 1.6], "holes": [[x, y, 3.2] for x, y in holes]},  # board with holes
                            g.Placement(translation=(5.0, 3.0, 30.0)), part_no="RB1-PCB-001", description="Main board", material="FR-4", colour="#2E7D32"))  # starts off to one side
    plate_top = Ref(chassis.name, "Top plane", "plane", (0.0, 0.0, p.thickness), (0.0, 0.0, 1.0))  # top face of the plate
    for i, (hx, hy) in enumerate(holes):  # four corners
        so = asm.add(Component(asm.unique_name("Standoff"), {"kind": "fastener", "type": "standoff", "size": "M3", "length": 8.0},  # 8 mm hex standoff
                               g.Placement(translation=(hx + 7, hy - 4, 20.0 + 3 * i)), part_no="STANDOFF-M3x8", description="Hex standoff M3 x 8 F-F", material="Brass", colour="#D4B04C"))  # loose
        hole_axis = Ref(chassis.name, f"Hole {i + 1} axis", "axis", (hx, hy, 0.0), (0.0, 0.0, 1.0), p.hole_d / 2)  # chassis hole
        asm.add_mate("concentric", hole_axis, Ref(so.name, "Axis", "axis", (0, 0, 0), (0, 0, 1)), name=f"Standoff {i + 1} on hole")  # on the hole
        asm.add_mate("coincident", plate_top, Ref(so.name, "Bottom face", "plane", (0, 0, 0), (0, 0, -1)), name=f"Standoff {i + 1} on plate")  # sitting on the plate
        if i == 0:  # board on the first standoff's top
            asm.add_mate("coincident", Ref(so.name, "Top face", "plane", (0, 0, 8.0), (0, 0, 1)), Ref(pcb.name, "Bottom face", "plane", (0, 0, 0), (0, 0, -1)), name="Board on standoffs")  # stacked
        bolt = fl.make_component(asm, "shcs", "M3", 6.0)  # M3 x 6 socket head screw from the library
        bolt.placement = g.Placement(translation=(hx - 6, hy + 5, 45.0 + 2 * i))  # loose
        asm.add_mate("concentric", Ref(pcb.name, f"Hole {i + 1} axis", "axis", (hx, hy, 0.0), (0, 0, 1), 1.6), Ref(bolt.name, "Axis", "axis", (0, 0, 0), (0, 0, 1)), name=f"Screw {i + 1} in board")  # in the hole
        asm.add_mate("coincident", Ref(pcb.name, "Top face", "plane", (0, 0, 1.6), (0, 0, 1)), Ref(bolt.name, "Head underside", "plane", (0, 0, 0), (0, 0, -1)), name=f"Screw {i + 1} head down")  # head on the board
    asm.add_mate("parallel", Ref(chassis.name, "Front plane", "plane", (0, 0, 0), (0, 1, 0)), Ref(pcb.name, "Front plane", "plane", (0, 0, 0), (0, 1, 0)), name="Board square to chassis")  # not rotated
    asm.add_mate("concentric", Ref(chassis.name, "Hole 1 axis", "axis", (holes[0][0], holes[0][1], 0), (0, 0, 1), 1.6), Ref(pcb.name, "Hole 1 axis", "axis", (holes[0][0], holes[0][1], 0), (0, 0, 1), 1.6), name="Board hole 1 over chassis hole 1")  # board located
    for side in (-1, 1):  # left and right drive
        y_face = side * (p.width / 2 - p.wheel_cut_depth)  # inner edge of the wheel notch
        motor = asm.add(Component(asm.unique_name("Gear motor"), {"kind": "cylinder", "radius": 6.0, "height": 25.0},  # N20-size motor body
                                  g.Placement(translation=(p.axle_x, side * 20.0, 12.0)), part_no="N20-100RPM", description="N20 gear motor (body only)", material="Steel", colour="#8A9099"))  # loose
        wheel = asm.add(Component(asm.unique_name("Wheel"), {"kind": "cylinder", "radius": 21.5, "height": 8.0, "bore": 3.0},  # 43 mm wheel (placeholder size)
                                  g.Placement(translation=(p.axle_x + 3, side * 60.0, 25.0)), part_no="WHEEL-43", description="Wheel Ø43 x 8 (placeholder)", material="TPU", colour="#30343A"))  # loose
        axle = Ref(GROUND, f"Axle {side}", "axis", (p.axle_x, 0.0, -6.0), (0.0, float(side), 0.0))  # axle line under the plate, pointing outward
        asm.add_mate("concentric", axle, Ref(motor.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), name=f"{motor.name} on axle")  # motor on the axle
        asm.add_mate("distance", Ref(GROUND, "Front plane", "plane", (0, 0, 0), (0, float(side), 0)), Ref(motor.name, "Back face", "plane", (0, 0, 0), (0, 0, -1)), abs(y_face) - 25.0, aligned=False, name=f"{motor.name} inset")  # motor face inside the notch
        asm.add_mate("concentric", axle, Ref(wheel.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), name=f"{wheel.name} on axle")  # wheel on the axle
        asm.add_mate("distance", Ref(GROUND, "Front plane", "plane", (0, 0, 0), (0, float(side), 0)), Ref(wheel.name, "Inner face", "plane", (0, 0, 0), (0, 0, -1)), abs(y_face) + 2.0, aligned=False, name=f"{wheel.name} gap")  # 2 mm gap from the notch edge
        asm.add_mate("rotation", Ref(GROUND, "Axle", "axis", (p.axle_x, 0.0, -6.0), (0.0, float(side), 0.0)), Ref(wheel.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), 0.0, name=f"{wheel.name} drive")  # wheel turn (motion study drives it)
        asm.add_mate("rotation", Ref(GROUND, "Axle", "axis", (p.axle_x, 0.0, -6.0), (0.0, float(side), 0.0)), Ref(motor.name, "Z axis", "axis", (0, 0, 0), (0, 0, 1)), 0.0, name=f"{motor.name} body still")  # motor body does not spin
    return asm  # assembly
