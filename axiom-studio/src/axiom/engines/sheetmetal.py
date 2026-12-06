"""Sheet metal on OpenCASCADE (OCP): a base flange from a sketch outline with a thickness, edge flanges and hems that bend up or down, corner relief, bend allowance with a K-factor, and a flat pattern (area, flat length, DXF outline). The solid is true geometry: a bend is an exact annular sector with inside radius R and thickness T. The flat pattern uses BA = angle * (R + K*T)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from .features import FeatureError, _cut, _fuse, _mirror, _s, volume  # shared OpenCASCADE helpers and error type

LIMITS = ("K-factors and minimum bend radii are typical textbook values, not values for your material, tool and process: get yours from the sheet-metal shop or a test bend. "
          "The 3D solid is exact geometry; the flat pattern uses the K-factor, so the two agree on volume only when K = 0.5 (otherwise they differ by theta*T^2*(K-0.5) per unit width of bend). "
          "Flanges are picked by rule (front, back, left, right or an edge number), not by clicking. Bends are straight, perpendicular to their edge; no jog, sketched bend, lofted bend or forming tools yet. No springback or tolerance stack-up.")  # honest limits
EPS = 1e-9  # tolerance
SIDES = ("front", "back", "left", "right")  # edge rules
SIDE_NORMAL = {"front": (0.0, -1.0), "back": (0.0, 1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}  # outward direction each rule looks for


@dataclass(frozen=True)  # fixed record
class Material:  # typical sheet material
    density: float  # kg/m^3
    k_factor: float  # typical K for air bending
    min_radius: float  # minimum inside bend radius as a multiple of the thickness


MATERIALS: dict[str, Material] = {  # typical values only
    "Mild steel": Material(7850.0, 0.44, 1.0),  # steel
    "Stainless steel 304": Material(8000.0, 0.45, 1.0),  # stainless
    "Aluminium 5052-H32": Material(2680.0, 0.40, 1.0),  # soft aluminium
    "Aluminium 6061-T6": Material(2700.0, 0.45, 3.0),  # hard aluminium, cracks on tight bends
    "Copper (soft)": Material(8960.0, 0.35, 0.5),  # copper
}


# ---- formulas (hand-checkable) ------------------------------------------------------
def bend_allowance(angle_deg: float, radius: float, k: float, t: float) -> float:  # arc length of the neutral line, mm
    return math.radians(angle_deg) * (radius + k * t)  # BA = angle * (R + K*T)


def bend_deduction(angle_deg: float, radius: float, k: float, t: float) -> float:  # BD = 2 * outside setback - BA
    return 2.0 * (radius + t) * math.tan(math.radians(angle_deg) / 2.0) - bend_allowance(angle_deg, radius, k, t)  # flat length is outside lengths minus this


@dataclass  # plain record
class Flange:  # an edge flange or hem
    side: str  # front, back, left, right or "edge N"
    length: float  # straight length after the bend, mm
    angle: float  # bend angle in degrees (hem = 180)
    radius: float  # inside bend radius, mm
    direction: str = "up"  # up or down from the plate
    hem: bool = False  # drawn and listed as a hem


@dataclass  # plain record
class SheetMetal:  # the whole sheet metal part
    profile: list = field(default_factory=list)  # outline of the base flange [(x, y), ...] on the plate
    holes: list = field(default_factory=list)  # round cut-outs in the plate [(x, y, diameter), ...]
    thickness: float = 1.5  # mm
    material: str = "Mild steel"  # key of MATERIALS
    k_factor: float = 0.44  # bend K-factor
    min_radius: float = 1.5  # smallest allowed inside bend radius, mm
    relief: float = 0.0  # corner relief: how far flange ends stay away from a neighbouring flange, mm (0 = none)
    flanges: list = field(default_factory=list)  # list[Flange]
    name: str = "Sheet metal 1"  # shown in the tree

    def to_dict(self) -> dict:  # for saving
        d = asdict(self)  # plain data
        return d  # dict

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "SheetMetal":  # from saved data
        d = dict(d)  # copy
        d["flanges"] = [Flange(**f) for f in d.get("flanges", [])]  # records
        d["profile"] = [tuple(p) for p in d.get("profile", [])]  # points
        d["holes"] = [tuple(h) for h in d.get("holes", [])]  # circles
        return cls(**d)  # rebuild

    @classmethod  # alternate constructor
    def new(cls, profile, thickness: float, material: str = "Mild steel", k_factor: float | None = None, min_radius: float | None = None, holes=(), name: str = "Sheet metal 1") -> "SheetMetal":  # base flange with checks
        if material not in MATERIALS:  # unknown
            raise FeatureError(f"Unknown sheet material '{material}'. Choose one of: {', '.join(MATERIALS)}.")  # clear error
        mat = MATERIALS[material]  # typical values
        sm = cls(profile=[tuple(map(float, p)) for p in profile], thickness=float(thickness), material=material, k_factor=mat.k_factor if k_factor is None else float(k_factor),  # fields
                 min_radius=mat.min_radius * float(thickness) if min_radius is None else float(min_radius), name=name)  # defaults from the material
        sm.holes = [tuple(map(float, h)) for h in holes]  # circles
        validate(sm)  # raises FeatureError
        sm.profile = _anticlockwise(sm.profile)  # outward normals need this
        return sm  # ready


def polygon_area(poly) -> float:  # signed area, positive anticlockwise
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))  # shoelace


def _anticlockwise(poly) -> list:  # same outline, anticlockwise
    return list(poly) if polygon_area(poly) > 0 else list(poly)[::-1]  # reverse if clockwise


def validate(sm: SheetMetal) -> list[str]:  # raise FeatureError on a bad part; return non-fatal warnings
    warnings: list[str] = []  # advice
    if sm.thickness <= 0:  # must exist
        raise FeatureError("Sheet thickness must be greater than zero.")  # clear error
    if len(sm.profile) < 3 or abs(polygon_area(sm.profile)) < EPS:  # not an area
        raise FeatureError("The base flange needs a closed outline with an area (rectangle or a loop of lines).")  # clear error
    if not 0.0 <= sm.k_factor <= 1.0:  # K lies between the inside face and the outside face
        raise FeatureError(f"K-factor {sm.k_factor:g} must be between 0 and 1 (typical 0.3 to 0.5).")  # clear error
    if not 0.25 <= sm.k_factor <= 0.5:  # unusual
        warnings.append(f"K-factor {sm.k_factor:g} is outside the usual 0.25 to 0.5 range; check it with your bend shop.")  # advice
    if sm.min_radius < 0:  # nonsense
        raise FeatureError("Minimum bend radius cannot be negative.")  # clear error
    if sm.relief < 0:  # nonsense
        raise FeatureError("Corner relief cannot be negative.")  # clear error
    for h in sm.holes:  # each round cut-out
        if h[2] <= 0:  # no size
            raise FeatureError("A hole diameter must be greater than zero.")  # clear error
    for i, f in enumerate(sm.flanges, 1):  # each flange
        warnings += check_flange(sm, f, i)  # raises on error
    return warnings  # advice


def check_flange(sm: SheetMetal, f: Flange, number: int = 0) -> list[str]:  # validation messages for one flange
    who = f"Flange {number}" if number else "Flange"  # label
    if f.side not in SIDES and not f.side.startswith("edge "):  # unknown rule
        raise FeatureError(f"{who}: edge '{f.side}' is not one of {', '.join(SIDES)} or 'edge N'.")  # clear error
    if not 0.0 < f.angle <= 180.0:  # range
        raise FeatureError(f"{who}: bend angle {f.angle:g} deg must be above 0 and at most 180.")  # clear error
    if f.radius <= 0:  # needs a radius
        raise FeatureError(f"{who}: the inside bend radius must be greater than zero.")  # clear error
    if f.radius + 1e-9 < sm.min_radius:  # too tight for the material
        raise FeatureError(f"{who}: inside radius {f.radius:g} mm is below the minimum bend radius {sm.min_radius:g} mm for {sm.material} at {sm.thickness:g} mm (it may crack). Increase the radius or check the material values.")  # clear error
    if f.length + 1e-9 < 2 * sm.thickness:  # the press brake die needs something to grip
        raise FeatureError(f"{who}: flange length {f.length:g} mm is shorter than 2 x thickness ({2 * sm.thickness:g} mm); it cannot be formed. Lengthen the flange.")  # clear error
    if f.direction not in ("up", "down"):  # two sides only
        raise FeatureError(f"{who}: direction must be 'up' or 'down'.")  # clear error
    if f.hem and f.angle != 180.0:  # a hem folds back flat
        raise FeatureError(f"{who}: a hem folds through 180 deg.")  # clear error
    return []  # nothing to warn


# ---- picking an edge by rule ---------------------------------------------------------
def _edge_index(sm: SheetMetal, side: str) -> int:  # polygon edge i runs from profile[i] to profile[i+1]
    poly, n = sm.profile, len(sm.profile)  # outline
    if side.startswith("edge "):  # by number (1-based)
        try:  # parse
            i = int(side.split()[1]) - 1  # index
        except ValueError:  # bad text
            raise FeatureError(f"'{side}' is not an edge number.")  # clear error
        if not 0 <= i < n:  # out of range
            raise FeatureError(f"The outline has {n} edges; there is no '{side}'.")  # clear error
        return i  # index
    want = SIDE_NORMAL[side]  # direction to look for
    best, best_score = -1, -2.0  # winner
    for i in range(n):  # each edge
        x0, y0 = poly[i]  # start
        x1, y1 = poly[(i + 1) % n]  # end
        ln = math.hypot(x1 - x0, y1 - y0)  # length
        if ln < EPS:  # degenerate
            continue  # skip
        nx, ny = (y1 - y0) / ln, -(x1 - x0) / ln  # outward normal of an anticlockwise outline
        score = nx * want[0] + ny * want[1] + 1e-6 * ln  # alignment, longest wins a tie
        if score > best_score:  # better
            best, best_score = i, score  # keep
    if best < 0 or best_score < 0.5:  # nothing faces that way
        raise FeatureError(f"No edge of the outline faces '{side}'. Pick another side or use 'edge N'.")  # clear error
    return best  # index


def _plan(sm: SheetMetal) -> list[dict]:  # every flange placed on the outline: origin, direction, trimmed width
    poly, n = sm.profile, len(sm.profile)  # outline
    chosen = [(f, _edge_index(sm, f.side)) for f in sm.flanges]  # edge per flange
    used = [i for _f, i in chosen]  # edges with a flange
    if len(set(used)) != len(used):  # two flanges on one edge
        raise FeatureError("Two flanges are on the same edge. Each edge can carry one flange.")  # clear error
    out = []  # placed flanges
    for f, i in chosen:  # each flange
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]  # edge
        ln = math.hypot(x1 - x0, y1 - y0)  # edge length
        tx, ty = (x1 - x0) / ln, (y1 - y0) / ln  # along the edge
        nx, ny = ty, -tx  # outward
        inset_a = inset_b = 0.0  # corner relief at each end
        if (i - 1) % n in used:  # neighbour before has a flange: meets at the start corner
            inset_a = sm.relief  # keep away
        if (i + 1) % n in used:  # neighbour after
            inset_b = sm.relief  # keep away
        if (inset_a or inset_b or (i - 1) % n in used or (i + 1) % n in used) and sm.relief <= 0 and ((i - 1) % n in used or (i + 1) % n in used):  # flanges meet in a corner
            raise FeatureError("Two flanges meet at a corner. Add a corner relief (it keeps their ends apart so the part can be bent and the 3D solid stays valid).")  # clear error
        width = ln - inset_a - inset_b  # usable width
        if width <= EPS:  # nothing left
            raise FeatureError(f"The corner relief ({sm.relief:g} mm) leaves no width on the {f.side} flange.")  # clear error
        out.append({"flange": f, "edge": i, "p0": (x0 + tx * inset_a, y0 + ty * inset_a), "n": (nx, ny), "t": (tx, ty), "width": width, "inset": (inset_a, inset_b)})  # placement
    return out  # plan


# ---- 3D solid ---------------------------------------------------------------------------
def _plate(sm: SheetMetal):  # base flange: the outline extruded by the thickness, with its holes
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism  # solids
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec  # geometry
    mp = BRepBuilderAPI_MakePolygon()  # wire
    for x, y in sm.profile:  # corners
        mp.Add(gp_Pnt(x, y, 0.0))  # add
    mp.Close()  # close it
    face = BRepBuilderAPI_MakeFace(mp.Wire(), True).Face()  # plane face
    solid = BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, sm.thickness)).Shape()  # plate
    for x, y, d in sm.holes:  # round cut-outs
        cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, -1.0), gp_Dir(0, 0, 1)), d / 2.0, sm.thickness + 2.0).Shape()  # cutter
        solid = _cut(solid, cyl)  # drill
    return solid  # shape


def _flange_solid(sm: SheetMetal, f: Flange, width: float):  # one bend and its straight leg, local frame: x outward, y along the edge, z up, plate end face at x = 0
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform  # builders
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeRevol  # solids
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    t, r, ang = sm.thickness, f.radius, math.radians(f.angle)  # sizes
    mp = BRepBuilderAPI_MakePolygon()  # end face of the plate in the plane x = 0
    for p in ((0, 0, 0), (0, width, 0), (0, width, t), (0, 0, t)):  # corners
        mp.Add(gp_Pnt(*p))  # add
    mp.Close()  # close
    end = BRepBuilderAPI_MakeFace(mp.Wire(), True).Face()  # face
    axis = gp_Ax1(gp_Pnt(0, 0, t + r), gp_Dir(0, -1, 0))  # bend axis: above the inside face, turning the plate end towards +x and up
    bend = BRepPrimAPI_MakeRevol(end, axis, ang).Shape()  # exact annular sector
    leg = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), f.length, width, t).Shape()  # straight leg before it is turned
    tr = gp_Trsf()  # turn it with the bend
    tr.SetRotation(axis, ang)  # same rotation
    leg = BRepBuilderAPI_Transform(leg, tr, True).Shape()  # in place
    solid = _fuse(bend, leg)  # bend and leg
    if f.direction == "down":  # mirror through the middle of the plate thickness
        from .features import _mirror as _m  # helper
        solid = _m(solid, "z", t / 2.0)  # flip
    return solid  # shape


def build(sm: SheetMetal):  # the 3D solid; raises FeatureError with a reason
    validate(sm)  # message first
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    shape = _plate(sm)  # base flange
    for place in _plan(sm):  # each flange
        local = _flange_solid(sm, place["flange"], place["width"])  # in its own frame
        nx, ny = place["n"]  # outward direction
        rot = gp_Trsf()  # turn x onto the outward normal
        rot.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.atan2(ny, nx))  # angle
        mov = gp_Trsf()  # then move to the edge start
        from OCP.gp import gp_Vec  # vector
        mov.SetTranslation(gp_Vec(place["p0"][0], place["p0"][1], 0.0))  # position
        local = BRepBuilderAPI_Transform(BRepBuilderAPI_Transform(local, rot, True).Shape(), mov, True).Shape()  # placed
        shape = _fuse(shape, local)  # join
    try:  # merge faces that lie in one plane, for a cleaner solid
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merger
        un = ShapeUpgrade_UnifySameDomain(shape, True, True, True)  # edges, faces, bsplines
        un.Build()  # run
        shape = un.Shape()  # merged
    except Exception:  # keep the plain fuse
        pass  # fine
    return shape  # result


# ---- flat pattern ------------------------------------------------------------------------
@dataclass  # plain record
class FlatPattern:  # the unfolded sheet
    outline: list  # [(x0, y0, x1, y1), ...] cut lines of the outer outline
    holes: list  # [(x, y, d), ...]
    bend_lines: list  # [(x0, y0, x1, y1), ...] centre line of each bend
    bends: list  # one dict per flange: angle, radius, allowance, deduction, flat leg length
    area_mm2: float  # flat area with the holes removed
    bbox: tuple  # xmin, ymin, xmax, ymax
    thickness: float  # mm
    notes: list = field(default_factory=list)  # advice
    face: object = field(default=None, repr=False)  # unfolded OpenCASCADE face (for the 3D flat view)

    @property
    def volume_mm3(self) -> float:  # flat area x thickness
        return self.area_mm2 * self.thickness  # volume

    @property
    def width(self) -> float:  # blank size in x
        return self.bbox[2] - self.bbox[0]  # mm

    @property
    def height(self) -> float:  # blank size in y
        return self.bbox[3] - self.bbox[1]  # mm


def flat_pattern(sm: SheetMetal) -> FlatPattern:  # unfold: plate plus, for each flange, a strip of bend allowance + straight leg
    validate(sm)  # message first
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepGProp import BRepGProp  # area
    from OCP.GProp import GProp_GProps  # container
    from OCP.gp import gp_Pnt  # point
    plan = _plan(sm)  # where the flanges are
    polys = [list(sm.profile)]  # flat polygons to unite: the plate first
    bends, bend_lines = [], []  # results
    for place in plan:  # each flange becomes a strip beyond its edge
        f = place["flange"]  # flange
        ba = bend_allowance(f.angle, f.radius, sm.k_factor, sm.thickness)  # arc length
        strip = ba + f.length  # flat length beyond the edge
        (px, py), (nx, ny), (tx, ty), w = place["p0"], place["n"], place["t"], place["width"]  # frame
        polys.append([(px, py), (px + tx * w, py + ty * w), (px + tx * w + nx * strip, py + ty * w + ny * strip), (px + nx * strip, py + ny * strip)])  # strip rectangle
        mid = ba / 2.0  # bend centre line
        bend_lines.append((px + nx * mid, py + ny * mid, px + tx * w + nx * mid, py + ty * w + ny * mid))  # line
        bends.append({"side": f.side, "angle": f.angle, "radius": f.radius, "allowance": ba, "deduction": bend_deduction(f.angle, f.radius, sm.k_factor, sm.thickness), "leg": f.length, "flat_strip": strip, "width": w, "hem": f.hem})  # numbers
    shape = None  # union of the faces
    for poly in polys:  # each polygon
        mp = BRepBuilderAPI_MakePolygon()  # wire
        for x, y in poly:  # corners
            mp.Add(gp_Pnt(x, y, 0.0))  # add
        mp.Close()  # close
        face = BRepBuilderAPI_MakeFace(mp.Wire(), True).Face()  # face
        shape = face if shape is None else _fuse(shape, face)  # union
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merge touching faces and collinear edges
    un = ShapeUpgrade_UnifySameDomain(shape, True, True, True)  # settings
    un.Build()  # run
    shape = un.Shape()  # merged
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(shape, props)  # area
    area = props.Mass() - sum(math.pi * d * d / 4.0 for _x, _y, d in sm.holes)  # holes are not metal
    outline = _outline_lines(shape)  # cut lines
    xs = [p for seg in outline for p in (seg[0], seg[2])]  # x values
    ys = [p for seg in outline for p in (seg[1], seg[3])]  # y values
    notes = []  # advice
    if not outline:  # no edges found
        notes.append("Outline could not be read from the unfolded face.")  # say so
    return FlatPattern(outline, [tuple(h) for h in sm.holes], bend_lines, bends, area, (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0), sm.thickness, notes, shape)  # result


def _outline_lines(shape) -> list:  # straight segments of the outer boundary of the unfolded face
    from OCP.BRep import BRep_Tool  # points
    from OCP.TopAbs import TopAbs_EDGE  # edges
    from OCP.TopExp import TopExp, TopExp_Explorer  # walkers
    from OCP.TopoDS import TopoDS  # casts
    from .features import _edges, _cast  # helpers
    segs = []  # lines
    from .features import _faces  # helper
    face_edges = [_edges(f) for f in _faces(shape)]  # edges of each face
    for e in _edges(shape):  # each distinct edge
        if sum(any(e.IsSame(x) for x in fe) for fe in face_edges) > 1:  # seam between two faces of the unfolded sheet: not a cut line
            continue  # skip
        a, b = TopoDS.Vertex_s(TopExp.FirstVertex_s(e)) if hasattr(TopoDS, "Vertex_s") else TopoDS.Vertex(TopExp.FirstVertex_s(e)), TopoDS.Vertex_s(TopExp.LastVertex_s(e)) if hasattr(TopoDS, "Vertex_s") else TopoDS.Vertex(TopExp.LastVertex_s(e))  # end vertices
        pa, pb = _s(BRep_Tool, "Pnt")(a), _s(BRep_Tool, "Pnt")(b)  # points
        segs.append((pa.X(), pa.Y(), pb.X(), pb.Y()))  # segment
    return _merge_collinear(segs)  # lines


def flat_solid(sm: SheetMetal):  # the unfolded sheet as a thin solid (for the viewport)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism  # solids
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec  # geometry
    fp = flat_pattern(sm)  # unfold
    solid = BRepPrimAPI_MakePrism(fp.face, gp_Vec(0, 0, sm.thickness)).Shape()  # sheet
    for x, y, d in sm.holes:  # round cut-outs
        solid = _cut(solid, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, -1.0), gp_Dir(0, 0, 1)), d / 2.0, sm.thickness + 2.0).Shape())  # drill
    return solid  # shape


def flat_summary(sm: SheetMetal) -> dict:  # key numbers for the status line and tests
    fp = flat_pattern(sm)  # unfold
    return {"flat_area_mm2": fp.area_mm2, "flat_volume_mm3": fp.volume_mm3, "blank_width": fp.width, "blank_height": fp.height, "bends": fp.bends, "mass_kg": fp.volume_mm3 * 1e-9 * MATERIALS[sm.material].density if sm.material in MATERIALS else 0.0}  # numbers


def write_dxf(fp: FlatPattern, path: Path) -> Path:  # ASCII DXF (R12): OUTLINE lines and holes on layer CUT, bend centre lines on layer BEND; millimetres
    def pair(code: int, value) -> str:  # one group code and value
        return f"{code}\n{value}\n"  # two lines
    out = [pair(0, "SECTION") + pair(2, "HEADER") + pair(9, "$ACADVER") + pair(1, "AC1009") + pair(9, "$INSUNITS") + pair(70, 4) + pair(0, "ENDSEC")]  # header (4 = millimetres)
    out.append(pair(0, "SECTION") + pair(2, "TABLES") + pair(0, "TABLE") + pair(2, "LAYER") + pair(70, 2)  # layers
               + pair(0, "LAYER") + pair(2, "CUT") + pair(70, 0) + pair(62, 7) + pair(6, "CONTINUOUS")  # cut layer
               + pair(0, "LAYER") + pair(2, "BEND") + pair(70, 0) + pair(62, 1) + pair(6, "CONTINUOUS") + pair(0, "ENDTAB") + pair(0, "ENDSEC"))  # bend layer
    ent = [pair(0, "SECTION") + pair(2, "ENTITIES")]  # entities
    for x0, y0, x1, y1 in fp.outline:  # cut outline
        ent.append(pair(0, "LINE") + pair(8, "CUT") + pair(10, f"{x0:.4f}") + pair(20, f"{y0:.4f}") + pair(30, "0.0") + pair(11, f"{x1:.4f}") + pair(21, f"{y1:.4f}") + pair(31, "0.0"))  # line
    for x, y, d in fp.holes:  # round cut-outs
        ent.append(pair(0, "CIRCLE") + pair(8, "CUT") + pair(10, f"{x:.4f}") + pair(20, f"{y:.4f}") + pair(30, "0.0") + pair(40, f"{d / 2:.4f}"))  # circle
    for x0, y0, x1, y1 in fp.bend_lines:  # bend centre lines
        ent.append(pair(0, "LINE") + pair(8, "BEND") + pair(10, f"{x0:.4f}") + pair(20, f"{y0:.4f}") + pair(30, "0.0") + pair(11, f"{x1:.4f}") + pair(21, f"{y1:.4f}") + pair(31, "0.0"))  # line
    ent.append(pair(0, "ENDSEC") + pair(0, "EOF"))  # end
    out.append("".join(ent))  # entities
    path = Path(path)  # file
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text("".join(out), encoding="ascii")  # write
    return path  # where


def read_dxf_entities(path: Path) -> list[dict]:  # tiny reader for the files this module writes (used by the tests and to verify exports)
    lines = Path(path).read_text(encoding="ascii").splitlines()  # text
    pairs = [(int(lines[i].strip()), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]  # (code, value)
    ents, cur, in_ent = [], None, False  # state
    for code, val in pairs:  # each pair
        if code == 0 and val == "SECTION":  # section start
            in_ent = False  # reset
        elif code == 2 and val == "ENTITIES":  # entities begin
            in_ent = True  # on
        elif code == 0 and in_ent:  # new entity or end
            if cur:  # close previous
                ents.append(cur)  # keep
            cur = {"type": val} if val in ("LINE", "CIRCLE") else None  # next
        elif cur is not None and in_ent:  # data of the entity
            cur[code] = val if code in (8,) else float(val)  # layer or number
    if cur:  # last
        ents.append(cur)  # keep
    return ents  # entities


# ---- save and load ---------------------------------------------------------------------------
def save(path: Path, sm: SheetMetal | None) -> None:  # write cad/sheetmetal.json (or remove the file when there is no sheet metal part)
    path = Path(path)  # file
    if sm is None:  # nothing to keep
        path.unlink(missing_ok=True)  # remove
        return  # done
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps({"version": 1, "sheetmetal": sm.to_dict()}, indent=2), encoding="utf-8")  # save


def load(path: Path) -> SheetMetal | None:  # read cad/sheetmetal.json
    path = Path(path)  # file
    if not path.exists():  # none yet
        return None  # no part
    return SheetMetal.from_dict(json.loads(path.read_text(encoding="utf-8"))["sheetmetal"])  # part


def _merge_collinear(segs: list) -> list:  # join touching segments that lie on one line
    segs = [tuple(s) for s in segs]  # copy
    changed = True  # loop until stable
    while changed:  # repeat
        changed = False  # reset
        for i in range(len(segs)):  # each pair
            for j in range(i + 1, len(segs)):  # other
                a, b = segs[i], segs[j]  # segments
                for p, q in ((a[2:], b[:2]), (a[2:], b[2:]), (a[:2], b[:2]), (a[:2], b[2:])):  # shared end point
                    if math.hypot(p[0] - q[0], p[1] - q[1]) > 1e-7:  # not joined here
                        continue  # next
                    pa = a[:2] if p == a[2:] else a[2:]  # far end of a
                    pb = b[2:] if q == b[:2] else b[:2]  # far end of b
                    d1, d2 = (p[0] - pa[0], p[1] - pa[1]), (pb[0] - p[0], pb[1] - p[1])  # directions
                    cross = d1[0] * d2[1] - d1[1] * d2[0]  # parallel when zero
                    if abs(cross) < 1e-7 * (math.hypot(*d1) * math.hypot(*d2) + 1e-12) and d1[0] * d2[0] + d1[1] * d2[1] > 0:  # same line, same way on
                        segs[i] = (*pa, *pb)  # joined
                        del segs[j]  # drop other
                        changed = True  # again
                        break  # restart pair
                if changed:  # restart scan
                    break  # out
            if changed:  # restart scan
                break  # out
    return segs  # merged
