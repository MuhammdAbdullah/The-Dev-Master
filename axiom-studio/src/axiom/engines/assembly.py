"""Assemblies on OpenCASCADE: components (a part or a STEP file) with a placement, position mates, interference and clearance checks. Pure geometry, no UI."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field  # records
from itertools import combinations  # pairs
from pathlib import Path  # files

from .features import FeatureError, bbox, volume  # shared helpers

LIMITS = ("All mates, position mates (rest on, beside, centre; turned into point-on-plane mates from the bounding box at the start of the solve) and geometric mates (coincident, concentric, parallel, perpendicular, angle, distance, width, lock, hinge, slider) alike, are solved together in listed order by damped least squares from the current placement: the result is the solution nearest the start. Alternate solutions (flipped face, reversed axis) are found by assembly_alt.alternates, not by the plain solve; a bad start can still end in a conflict report. "
          "Interference is a volume overlap of the exact solids; clearance is the smallest distance between them.")  # honest limits
TOUCH_MM3 = 1e-3  # overlaps below this volume count as touching, not interfering

MATE_KINDS = {  # user-facing name -> what it does (b moves, a stays)
    "rest_on": "B rests on top of A (B's bottom at A's top plus the gap)",
    "under": "B hangs under A (B's top at A's bottom minus the gap)",
    "beside_x": "B beside A along x (B's start at A's end plus the gap)",
    "beside_y": "B beside A along y (B's start at A's end plus the gap)",
    "centre_xy": "B centred on A in x and y",
    "flush_bottom": "B's bottom level with A's bottom",
}


@dataclass  # plain record
class Component:  # one part in the assembly
    name: str  # unique name shown in the tree
    source: str  # "part" (the feature part), "chassis" (the RB-1 chassis STEP) or a STEP file path relative to the project
    x: float = 0.0  # position, mm
    y: float = 0.0  # position, mm
    z: float = 0.0  # position, mm
    rx: float = 0.0  # rotation about x, degrees (applied first)
    ry: float = 0.0  # rotation about y, degrees
    rz: float = 0.0  # rotation about z, degrees (applied last)
    fixed: bool = False  # held in place by the solver (when none is flagged, the first component is held)
    mirror_of: str = ""  # name of the component this one mirrors ("" = ordinary component)
    mirror_plane: str = ""  # "xy", "yz" or "xz" (world plane the copy is mirrored in)
    mirror_offset: float = 0.0  # plane position along its normal, mm
    group: str = ""  # name of the pattern that generated this component
    lightweight: bool = False  # draw as a bounding box until resolved (large assemblies)


@dataclass  # plain record
class Mate:  # one position relationship; solved in order, b moves
    kind: str  # key of MATE_KINDS
    a: str  # fixed component
    b: str  # component that moves
    gap: float = 0.0  # distance, mm
    ref_a: dict | None = None  # geometry picked on a: {"kind":"face"|"edge","desc":pick descriptor} or {"kind":"datum",...} or {"kind":"rule","rule":...}
    ref_b: dict | None = None  # geometry picked on b
    value: float = 0.0  # distance mm, angle degrees, or the joint value of a hinge (degrees) or slider (mm)
    flip: bool = False  # plane mates: faces face the same way instead of opposite
    lo: float | None = None  # lower limit of a joint value
    hi: float | None = None  # upper limit of a joint value
    name: str = ""  # joints are addressed by name (gear and rack links use it)
    ratio: float = 1.0  # gear and rack-pinion: driven value = ratio * driver value
    link_a: str = ""  # gear and rack-pinion: driver joint name
    link_b: str = ""  # gear and rack-pinion: driven joint name
    state: dict | None = None  # reference data stored when the mate was first solved (lock pose, joint zero)
    suppressed: bool = False  # kept in the list but not solved
    sense: int = 0  # axis pairs (concentric, hinge-like): 0 = nearest sense, +1 = axes point the same way, -1 = opposite (the "flipped" solution)
    ref_a2: dict | None = None  # width mate: second face on a (the other wall of the slot)
    ref_b2: dict | None = None  # width mate: second face on b (the other face of the tab)


@dataclass  # plain record
class Overlap:  # two components that occupy the same space
    a: str  # first component
    b: str  # second component
    volume_mm3: float  # shared volume


@dataclass  # plain record
class Clearance:  # smallest gap between two components
    a: str  # first component
    b: str  # second component
    distance_mm: float  # 0 when touching or overlapping
    point_a: tuple[float, float, float]  # closest point on a
    point_b: tuple[float, float, float]  # closest point on b


@dataclass  # plain record
class ExplodeStep:  # one move of an exploded view
    name: str  # label
    components: list[str]  # what moves
    direction: tuple[float, float, float]  # any length, normalised when used
    distance: float  # mm


@dataclass  # plain record
class Pattern:  # a linear or circular pattern of one component
    name: str  # label
    kind: str  # "linear" or "circular"
    seed: str  # component that is repeated
    count: int  # instances including the seed
    vector: tuple[float, float, float] = (0.0, 0.0, 0.0)  # linear: spacing between instances, mm
    centre: tuple[float, float, float] = (0.0, 0.0, 0.0)  # circular: a point on the axis
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)  # circular: axis direction
    angle: float = 360.0  # circular: total angle, degrees (360 = full circle, spaced evenly)


@dataclass  # plain record
class Assembly:  # components and mates
    components: list[Component] = field(default_factory=list)  # in insertion order; the first is fixed in place by the mates
    mates: list[Mate] = field(default_factory=list)  # solved in order
    explode_steps: list[ExplodeStep] = field(default_factory=list)  # ordered explode steps
    patterns: list[Pattern] = field(default_factory=list)  # component patterns

    def find(self, name: str) -> Component:  # component by name
        for c in self.components:  # each
            if c.name == name:  # match
                return c  # found
        raise FeatureError(f"Component '{name}' not found")  # clear error

    def unique_name(self, base: str) -> str:  # "Plate-1", "Plate-2", ...
        used, n = {c.name for c in self.components}, 1  # taken names
        while f"{base}-{n}" in used:  # taken
            n += 1  # next
        return f"{base}-{n}"  # free


def place(shape, c: Component):  # the shape rotated about x, y, z (in that order) and moved to the component's position
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry
    out = shape  # start
    for angle, axis in ((c.rx, gp_Dir(1, 0, 0)), (c.ry, gp_Dir(0, 1, 0)), (c.rz, gp_Dir(0, 0, 1))):  # each rotation about the origin
        if abs(angle) > 1e-12:  # turned
            t = gp_Trsf()  # transform
            t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), axis), math.radians(angle))  # turn
            out = BRepBuilderAPI_Transform(out, t, True).Shape()  # copy
    if abs(c.x) + abs(c.y) + abs(c.z) > 1e-12:  # moved
        t = gp_Trsf()  # transform
        t.SetTranslation(gp_Vec(c.x, c.y, c.z))  # move
        out = BRepBuilderAPI_Transform(out, t, True).Shape()  # copy
    return out  # placed shape


def solve(asm: Assembly, local: dict):  # apply the mates in listed order; local maps component name -> its shape before placement. Returns a SolveReport (degrees of freedom, redundant mates)
    from . import assembly_mates as am  # geometric solver
    return am.solve_all(asm, local)  # position mates, then geometric mates, then patterns


def solve_position_mate(asm: Assembly, m: Mate, local: dict) -> None:  # one legacy position mate: b moves, a stays
    a, b = asm.find(m.a), asm.find(m.b)  # components
    if a is b:  # nonsense
        raise FeatureError("A mate needs two different components")  # clear error
    ax0, ay0, az0, ax1, ay1, az1 = bbox(place(local[a.name], a))  # where a is
    bx0, by0, bz0, bx1, by1, bz1 = bbox(place(local[b.name], b))  # where b is now
    if m.kind == "rest_on":  # on top
        b.z += (az1 + m.gap) - bz0  # bottom of b to top of a
    elif m.kind == "under":  # underneath
        b.z += (az0 - m.gap) - bz1  # top of b to bottom of a
    elif m.kind == "beside_x":  # next to it along x
        b.x += (ax1 + m.gap) - bx0  # start of b to end of a
    elif m.kind == "beside_y":  # next to it along y
        b.y += (ay1 + m.gap) - by0  # start of b to end of a
    elif m.kind == "centre_xy":  # centred
        b.x += (ax0 + ax1) / 2 - (bx0 + bx1) / 2  # centre x
        b.y += (ay0 + ay1) / 2 - (by0 + by1) / 2  # centre y
    elif m.kind == "flush_bottom":  # same bottom
        b.z += az0 - bz0  # bottoms level


def mirror_shape(shape, plane: str, offset: float):  # a mirror image of a solid in a world plane ("xy", "yz" or "xz") at a position along its normal
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    normals = {"xy": (0, 0, 1), "yz": (1, 0, 0), "xz": (0, 1, 0)}  # plane normals
    if plane not in normals:  # unknown
        raise FeatureError(f"Mirror plane must be xy, yz or xz, not '{plane}'")  # clear error
    n = normals[plane]  # normal
    t = gp_Trsf()  # transform
    t.SetMirror(gp_Ax2(gp_Pnt(n[0] * offset, n[1] * offset, n[2] * offset), gp_Dir(*n)))  # reflect
    return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy


def placed_shapes(asm: Assembly, local: dict) -> dict:  # name -> shape in its place
    out = {c.name: place(local[c.name], c) for c in asm.components if not c.mirror_of}  # ordinary components
    for c in asm.components:  # mirrored copies follow their seed
        if c.mirror_of:  # a mirror image
            if c.mirror_of not in out:  # seed missing
                raise FeatureError(f"{c.name} mirrors '{c.mirror_of}', which is not an ordinary component of this assembly")  # clear error
            out[c.name] = mirror_shape(out[c.mirror_of], c.mirror_plane, c.mirror_offset)  # reflect
    return {c.name: out[c.name] for c in asm.components}  # keep the component order


def interference(placed: dict) -> list[Overlap]:  # every pair whose solids overlap
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # intersection
    out = []  # result
    for (na, sa), (nb, sb) in combinations(placed.items(), 2):  # each pair
        ax0, ay0, az0, ax1, ay1, az1 = bbox(sa)  # extents
        bx0, by0, bz0, bx1, by1, bz1 = bbox(sb)  # extents
        if ax1 < bx0 or bx1 < ax0 or ay1 < by0 or by1 < ay0 or az1 < bz0 or bz1 < az0:  # boxes apart: cannot overlap
            continue  # skip the slow test
        common = BRepAlgoAPI_Common(sa, sb).Shape()  # shared solid
        v = 0.0 if common.IsNull() else volume(common)  # its volume
        if v > TOUCH_MM3:  # more than touching
            out.append(Overlap(na, nb, v))  # record it
    return out  # overlaps


def clearance(placed: dict, a: str, b: str) -> Clearance:  # smallest distance between two components
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # distance tool
    if a not in placed or b not in placed or a == b:  # bad pair
        raise FeatureError("Pick two different components")  # clear error
    d = BRepExtrema_DistShapeShape(placed[a], placed[b])  # measure
    if not d.IsDone():  # failed
        raise FeatureError("The CAD kernel could not measure the distance")  # clear error
    p, q = d.PointOnShape1(1), d.PointOnShape2(1)  # closest points
    return Clearance(a, b, d.Value(), (p.X(), p.Y(), p.Z()), (q.X(), q.Y(), q.Z()))  # result


def save_assembly(path: Path, asm: Assembly) -> None:  # write cad/assembly.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps({"components": [asdict(c) for c in asm.components], "mates": [asdict(m) for m in asm.mates], "explode_steps": [asdict(e) for e in asm.explode_steps], "patterns": [asdict(p) for p in asm.patterns]}, indent=2), encoding="utf-8")  # save


def load_assembly(path: Path) -> Assembly:  # read cad/assembly.json
    if not path.exists():  # nothing saved
        return Assembly()  # empty
    data = json.loads(path.read_text(encoding="utf-8"))  # parse
    steps = [ExplodeStep(e["name"], list(e["components"]), tuple(e["direction"]), float(e["distance"])) for e in data.get("explode_steps", [])]  # explode steps
    pats = [Pattern(**{**p, **{k: tuple(p[k]) for k in ("vector", "centre", "axis") if k in p}}) for p in data.get("patterns", [])]  # patterns (tuples again)
    return Assembly([Component(**c) for c in data.get("components", [])], [Mate(**m) for m in data.get("mates", [])], steps, pats)  # records
