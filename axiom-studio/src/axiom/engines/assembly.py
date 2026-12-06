"""Assemblies on OpenCASCADE: components (a part or a STEP file) with a placement, position mates, interference and clearance checks. Pure geometry, no UI."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field  # records
from itertools import combinations  # pairs
from pathlib import Path  # files

from .features import FeatureError, bbox, volume  # shared helpers

LIMITS = "Position mates only (rest on, beside, centre): no angle or concentric constraints, no solver for loops of mates. Interference is a volume overlap of the exact solids; clearance is the smallest distance between them. Surface components (shells and faces with no volume) are left out of volume and interference and are included in clearance."  # honest limits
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


@dataclass  # plain record
class Mate:  # one position relationship; solved in order, b moves
    kind: str  # key of MATE_KINDS
    a: str  # fixed component
    b: str  # component that moves
    gap: float = 0.0  # distance, mm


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
class Assembly:  # components and mates
    components: list[Component] = field(default_factory=list)  # in insertion order; the first is fixed in place by the mates
    mates: list[Mate] = field(default_factory=list)  # solved in order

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


def solve(asm: Assembly, local: dict) -> None:  # apply the mates in order by moving each mate's b; local maps component name -> its shape before placement
    for m in asm.mates:  # each mate
        if m.kind not in MATE_KINDS:  # unknown
            raise FeatureError(f"Unknown mate '{m.kind}'")  # clear error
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


def placed_shapes(asm: Assembly, local: dict) -> dict:  # name -> shape in its place
    return {c.name: place(local[c.name], c) for c in asm.components}  # placed


def is_surface(shape) -> bool:  # True for a component that has no solid (faces and shells only)
    from .surfaces import split_bodies  # body split
    return not split_bodies(shape)[0]  # no solids


def solid_volume(placed: dict) -> float:  # total volume in mm^3 of the solid components; surface components have no volume and add nothing
    from .surfaces import split_bodies  # body split
    return sum(volume(s) for shape in placed.values() for s in split_bodies(shape)[0])  # solids only


def surface_area(placed: dict) -> float:  # total area in mm^2 of the surface components (shells and faces without a solid)
    from .surfaces import area  # area
    return sum(area(shape) for shape in placed.values() if is_surface(shape))  # surface components only


def interference(placed: dict) -> list[Overlap]:  # every pair whose solids overlap (surface components have no volume and are skipped)
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # intersection
    out = []  # result
    for (na, sa), (nb, sb) in combinations(placed.items(), 2):  # each pair
        if is_surface(sa) or is_surface(sb):  # no volume to overlap
            continue  # skip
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
    path.write_text(json.dumps({"components": [asdict(c) for c in asm.components], "mates": [asdict(m) for m in asm.mates]}, indent=2), encoding="utf-8")  # save


def load_assembly(path: Path) -> Assembly:  # read cad/assembly.json
    if not path.exists():  # nothing saved
        return Assembly()  # empty
    data = json.loads(path.read_text(encoding="utf-8"))  # parse
    return Assembly([Component(**c) for c in data.get("components", [])], [Mate(**m) for m in data.get("mates", [])])  # records
