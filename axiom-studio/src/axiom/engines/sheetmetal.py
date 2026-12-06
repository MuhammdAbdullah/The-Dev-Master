"""Sheet metal on OpenCASCADE (OCP): a base flange from a sketch outline with a thickness; edge flanges and hems (several per edge on split edge ranges, and flanges on flanges), jogs (two opposite bends), a sketched bend across the plate, holes and slots in flange faces, corner relief proposed where flanges meet, bend allowance with a K-factor, a flat pattern (area, blank size, DXF with bend lines, direction and angle text and a bend table) and a flat-pattern check that reports blank length per bend. The solid is true geometry: a bend is an exact annular sector with inside radius R and thickness T. The flat pattern uses BA = angle * (R + K*T)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from .features import FeatureError, _cut, _fuse, _s, volume  # shared OpenCASCADE helpers and error type

LIMITS = ("K-factors, minimum bend radii, minimum flange lengths and minimum reliefs are typical textbook values, not values for your material, tool and process: get yours from the sheet-metal shop or a test bend. "
          "The 3D solid is exact geometry; the flat pattern uses the K-factor, so the two agree on volume only when K = 0.5 (otherwise each bend differs by angle*T^2*(K-0.5)*width; 'Flat check' prints both volumes and this difference). "
          "Flanges are picked by rule (front, back, left, right, edge N) or by clicking a straight edge of the base plate. A jog or a flange on a flange continues the same width range. "
          "A sketched bend needs a straight line that crosses the plate between two edges perpendicular to it (a rectangular bend zone), no hole in the bend zone, and only one sketched bend per part. "
          "No lofted bend, forming tools, springback or tolerance stack-up.")  # honest limits
EPS = 1e-9  # tolerance
SIDES = ("front", "back", "left", "right")  # edge rules
SIDE_NORMAL = {"front": (0.0, -1.0), "back": (0.0, 1.0), "left": (-1.0, 0.0), "right": (1.0, 0.0)}  # outward direction each rule looks for
BIG = 1.0e4  # half size of the cutting boxes that split the plate at a sketched bend, mm


@dataclass(frozen=True)  # fixed record
class Material:  # typical sheet material
    density: float  # kg/m^3
    k_factor: float  # typical K for air bending
    min_radius: float  # minimum inside bend radius as a multiple of the thickness
    min_flange_t: float = 2.0  # minimum straight flange length = this x thickness + inside radius
    relief_t: float = 1.0  # minimum corner relief width = this x thickness


MATERIALS: dict[str, Material] = {  # typical values only
    "Mild steel": Material(7850.0, 0.44, 1.0, 2.0, 1.0),  # steel
    "Stainless steel 304": Material(8000.0, 0.45, 1.0, 2.5, 1.0),  # stainless
    "Aluminium 5052-H32": Material(2680.0, 0.40, 1.0, 2.0, 1.0),  # soft aluminium
    "Aluminium 6061-T6": Material(2700.0, 0.45, 3.0, 3.0, 1.5),  # hard aluminium, cracks on tight bends
    "Copper (soft)": Material(8960.0, 0.35, 0.5, 1.5, 0.8),  # copper
}


# ---- formulas (hand-checkable) ------------------------------------------------------
def bend_allowance(angle_deg: float, radius: float, k: float, t: float) -> float:  # arc length of the neutral line, mm
    return math.radians(angle_deg) * (radius + k * t)  # BA = angle * (R + K*T)


def bend_deduction(angle_deg: float, radius: float, k: float, t: float) -> float | None:  # BD = 2 * outside setback - BA (undefined at 180 deg)
    if angle_deg >= 179.99:  # tan(90) is infinite: use the allowance
        return None  # no deduction
    return 2.0 * (radius + t) * math.tan(math.radians(angle_deg) / 2.0) - bend_allowance(angle_deg, radius, k, t)  # flat length is outside lengths minus this


def jog_incline(t: float, radius: float, angle_deg: float, height: float) -> float:  # straight length of the sloping part between the two bends, tangent to tangent
    a = math.radians(angle_deg)  # angle
    rho = radius + t / 2.0  # radius of the middle of the sheet
    s = (height - 2.0 * rho * (1.0 - math.cos(a))) / math.sin(a)  # H = 2*rho*(1-cos a) + s*sin a
    if s < -1e-9:  # the two arcs alone already rise more than the height
        raise FeatureError(f"Jog height {height:g} mm is too small for a {angle_deg:g} deg jog with inside radius {radius:g} mm and thickness {t:g} mm: the two bends alone rise {2 * rho * (1 - math.cos(a)):.3f} mm. Raise the height or lower the angle or radius.")  # clear error
    return max(s, 0.0)  # length


@dataclass  # plain record
class Flange:  # an edge flange, hem or jog
    side: str  # front, back, left, right or "edge N" (ignored when parent > 0)
    length: float  # straight length after the last bend, mm
    angle: float  # bend angle in degrees (hem = 180; a jog uses it for both bends)
    radius: float  # inside bend radius, mm
    direction: str = "up"  # up or down from the plate (for a jog: the way the first bend goes)
    hem: bool = False  # drawn and listed as a hem
    u0: float | None = None  # start of the flange along its edge, mm from the edge start (None = from the start)
    u1: float | None = None  # end along the edge (None = to the end of the edge)
    parent: int = 0  # number (1-based) of the flange this one continues from; 0 = on a plate edge
    kind: str = "flange"  # "flange" or "jog"
    height: float = 0.0  # jog: offset height of the second flat part, mm
    lead: float = 0.0  # flat part between the plate edge (or parent) and the first bend, mm
    holes: list = field(default_factory=list)  # round cut-outs [(u, v, d)]: u from the start of the last straight part, v from the start of the flange range, mm
    slots: list = field(default_factory=list)  # slots [(u, v, d, length)]: length along the edge direction


@dataclass  # plain record
class SketchedBend:  # a straight bend line across the base plate
    p0: tuple  # line start (x, y)
    p1: tuple  # line end (x, y)
    angle: float  # bend angle, 0 to 180 deg
    radius: float  # inside radius, mm
    direction: str = "up"  # the moving side folds up (towards +z) or down
    fixed: str = "left"  # which side of p0 -> p1 stays flat: left or right


@dataclass  # plain record
class SheetMetal:  # the whole sheet metal part
    profile: list = field(default_factory=list)  # outline of the base flange [(x, y), ...] on the plate
    holes: list = field(default_factory=list)  # round cut-outs in the plate [(x, y, diameter), ...]
    thickness: float = 1.5  # mm
    material: str = "Mild steel"  # key of MATERIALS
    k_factor: float = 0.44  # bend K-factor
    min_radius: float = 1.5  # smallest allowed inside bend radius, mm
    relief: float = 0.0  # corner relief: gap between flange ends where flanges meet, mm (0 = none)
    flanges: list = field(default_factory=list)  # list[Flange]
    name: str = "Sheet metal 1"  # shown in the tree
    sketched: list = field(default_factory=list)  # list[SketchedBend] (at most one)

    def to_dict(self) -> dict:  # for saving
        return asdict(self)  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "SheetMetal":  # from saved data
        d = dict(d)  # copy
        flanges = []  # records
        for f in d.get("flanges", []):  # each flange (older files lack the newer fields)
            f = dict(f)  # copy
            f["holes"] = [tuple(h) for h in f.get("holes", [])]  # circles
            f["slots"] = [tuple(s) for s in f.get("slots", [])]  # slots
            flanges.append(Flange(**f))  # record
        d["flanges"] = flanges  # keep
        d["sketched"] = [SketchedBend(**{**b, "p0": tuple(b["p0"]), "p1": tuple(b["p1"])}) for b in d.get("sketched", [])]  # bend lines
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


def min_relief(sm: SheetMetal) -> float:  # smallest corner relief gap for the material, mm
    mat = MATERIALS.get(sm.material)  # table row
    return (mat.relief_t if mat else 1.0) * sm.thickness  # factor x thickness


def propose_relief(sm: SheetMetal) -> float:  # relief the program suggests where flanges meet: the material minimum, rounded up to 0.5 mm
    return math.ceil(min_relief(sm) * 2.0 - 1e-9) / 2.0  # steps of half a millimetre


def min_flange_length(sm: SheetMetal, radius: float) -> float:  # smallest straight flange length for the material and radius, mm
    mat = MATERIALS.get(sm.material)  # table row
    return (mat.min_flange_t if mat else 2.0) * sm.thickness + radius  # factor x T + R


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
    if 0 < sm.relief and sm.relief + 1e-9 < min_relief(sm):  # too narrow for the material
        raise FeatureError(f"Corner relief {sm.relief:g} mm is below the minimum for {sm.material} at {sm.thickness:g} mm ({min_relief(sm):g} mm). Use at least {propose_relief(sm):g} mm.")  # clear error
    for h in sm.holes:  # each round cut-out
        if h[2] <= 0:  # no size
            raise FeatureError("A hole diameter must be greater than zero.")  # clear error
    for i, f in enumerate(sm.flanges, 1):  # each flange
        warnings += check_flange(sm, f, i)  # raises on error
    if len(sm.sketched) > 1:  # one only
        raise FeatureError("Only one sketched bend per part is supported.")  # clear error
    for sb in sm.sketched:  # each bend line
        check_sketched(sm, sb)  # raises on error
    _plan(sm)  # placement errors
    if sm.sketched:  # the bend zone must fit the plate
        _sk_geometry(sm, sm.sketched[0])  # raises on error
    return warnings  # advice


def _check_bend(sm: SheetMetal, who: str, angle: float, radius: float) -> None:  # angle and radius rules shared by flanges and sketched bends
    if not 0.0 < angle <= 180.0:  # range
        raise FeatureError(f"{who}: bend angle {angle:g} deg must be above 0 and at most 180.")  # clear error
    if radius <= 0:  # needs a radius
        raise FeatureError(f"{who}: the inside bend radius must be greater than zero.")  # clear error
    if radius + 1e-9 < sm.min_radius:  # too tight for the material
        raise FeatureError(f"{who}: inside radius {radius:g} mm is below the minimum bend radius {sm.min_radius:g} mm for {sm.material} at {sm.thickness:g} mm (it may crack). Increase the radius or check the material values.")  # clear error


def check_sketched(sm: SheetMetal, sb: SketchedBend) -> None:  # validation for a sketched bend
    _check_bend(sm, "Sketched bend", sb.angle, sb.radius)  # angle and radius
    if sb.direction not in ("up", "down"):  # two sides only
        raise FeatureError("Sketched bend: direction must be 'up' or 'down'.")  # clear error
    if sb.fixed not in ("left", "right"):  # two sides only
        raise FeatureError("Sketched bend: the fixed side must be 'left' or 'right' of the line.")  # clear error
    if math.hypot(sb.p1[0] - sb.p0[0], sb.p1[1] - sb.p0[1]) < EPS:  # a point is not a line
        raise FeatureError("Sketched bend: the bend line has no length.")  # clear error


def check_flange(sm: SheetMetal, f: Flange, number: int = 0) -> list[str]:  # validation messages for one flange
    who = f"Flange {number}" if number else "Flange"  # label
    warnings: list[str] = []  # advice
    if f.parent:  # continues another flange
        if not 0 < f.parent < (number or 10 ** 9):  # must come earlier
            raise FeatureError(f"{who}: it continues flange {f.parent}, which must be an earlier flange.")  # clear error
    elif f.side not in SIDES and not f.side.startswith("edge "):  # unknown rule
        raise FeatureError(f"{who}: edge '{f.side}' is not one of {', '.join(SIDES)} or 'edge N'.")  # clear error
    if f.kind not in ("flange", "jog"):  # two kinds
        raise FeatureError(f"{who}: kind must be 'flange' or 'jog'.")  # clear error
    _check_bend(sm, who, f.angle, f.radius)  # angle and radius
    if f.length + 1e-9 < 2 * sm.thickness:  # the press brake die needs something to grip
        raise FeatureError(f"{who}: flange length {f.length:g} mm is shorter than 2 x thickness ({2 * sm.thickness:g} mm); it cannot be formed. Lengthen the flange.")  # clear error
    if f.length + 1e-9 < min_flange_length(sm, f.radius):  # material table
        raise FeatureError(f"{who}: flange length {f.length:g} mm is shorter than the minimum {min_flange_length(sm, f.radius):g} mm for {sm.material} (factor x thickness + inside radius). Lengthen the flange.")  # clear error
    if f.direction not in ("up", "down"):  # two sides only
        raise FeatureError(f"{who}: direction must be 'up' or 'down'.")  # clear error
    if f.hem and (f.angle != 180.0 or f.kind != "flange"):  # a hem folds back flat
        raise FeatureError(f"{who}: a hem folds through 180 deg.")  # clear error
    if f.lead < 0:  # nonsense
        raise FeatureError(f"{who}: the flat lead cannot be negative.")  # clear error
    if f.kind == "jog":  # two opposite bends
        if f.angle > 90.0:  # a sloping part beyond 90 deg doubles back
            raise FeatureError(f"{who}: a jog angle is at most 90 deg.")  # clear error
        if f.height <= 0:  # no offset
            raise FeatureError(f"{who}: the jog height must be greater than zero.")  # clear error
        s = jog_incline(sm.thickness, f.radius, f.angle, f.height)  # raises when the height is too small
        if s < 2 * sm.thickness - 1e-9:  # a short sloping part is hard to form
            warnings.append(f"{who}: the sloping part of the jog is only {s:.2f} mm (under 2 x thickness); check it with your bend shop.")  # advice
    for h in f.holes:  # round cut-outs
        if h[2] <= 0:  # no size
            raise FeatureError(f"{who}: a hole diameter must be greater than zero.")  # clear error
        if h[0] - h[2] / 2 < 2 * sm.thickness - 1e-9:  # close to the bend
            warnings.append(f"{who}: hole at {h[0]:g} mm from the bend is closer than 2 x thickness to it; it may distort when bent.")  # advice
    for s_ in f.slots:  # slots
        if s_[2] <= 0 or s_[3] < s_[2]:  # need a width and a length of at least the width
            raise FeatureError(f"{who}: a slot needs a width above zero and a length of at least its width.")  # clear error
    return warnings  # advice


# ---- picking an edge by rule or by click ---------------------------------------------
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


def edge_from_pick(sm: SheetMetal, edge, tol: float = 1e-3) -> tuple[str, float | None, float | None]:  # a clicked straight edge of the plate -> ("edge N", u0, u1); u0 and u1 are None when the pick spans the whole outline edge
    if edge.type != "line" or edge.direction is None:  # curved
        raise FeatureError("Pick a straight edge of the base plate; a curved edge cannot carry an edge flange.")  # clear error
    if abs(edge.direction[2]) > 1e-3:  # runs across the thickness
        raise FeatureError("That edge runs across the thickness of the plate. Pick an edge along the top or bottom face of the base plate.")  # clear error
    cx, cy, cz = edge.centre  # centre of the picked edge
    if min(abs(cz), abs(cz - sm.thickness)) > tol:  # not on the plate faces
        raise FeatureError("That edge is not on the base plate (it belongs to a flange or bend). Pick an edge of the plate itself, or use 'continue flange N'.")  # clear error
    poly, n = sm.profile, len(sm.profile)  # outline
    for i in range(n):  # each outline edge
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]  # ends
        ln = math.hypot(x1 - x0, y1 - y0)  # length
        if ln < EPS:  # degenerate
            continue  # skip
        tx, ty = (x1 - x0) / ln, (y1 - y0) / ln  # along
        if abs(edge.direction[0] * ty - edge.direction[1] * tx) > 1e-3:  # not parallel
            continue  # next
        off = abs((cx - x0) * ty - (cy - y0) * tx)  # distance of the pick from the line
        along = (cx - x0) * tx + (cy - y0) * ty  # position of its centre along the edge
        if off > tol or along - edge.length / 2 < -tol or along + edge.length / 2 > ln + tol:  # not on this edge
            continue  # next
        if edge.length >= ln - tol:  # whole edge
            return f"edge {i + 1}", None, None  # full
        return f"edge {i + 1}", round(along - edge.length / 2, 4), round(along + edge.length / 2, 4)  # a part of it
    raise FeatureError("That edge is not on the outline of the base plate. Pick an edge along the outside of the plate.")  # clear error


# ---- placing the flanges -------------------------------------------------------------
def segments(sm: SheetMetal, f: Flange) -> list[tuple]:  # the path of a flange: ("bend", angle, radius, sign) and ("straight", length); the last straight part carries the holes
    sgn = 1 if f.direction == "up" else -1  # up bends towards +z
    out: list[tuple] = []  # path
    if f.lead > 0:  # flat part first
        out.append(("straight", f.lead))  # lead
    if f.kind == "jog":  # two opposite bends and a sloping part
        out += [("bend", f.angle, f.radius, sgn), ("straight", jog_incline(sm.thickness, f.radius, f.angle, f.height)), ("bend", f.angle, f.radius, -sgn)]  # S shape
    else:  # one bend
        out.append(("bend", f.angle, f.radius, sgn))  # bend
    out.append(("straight", f.length))  # the leg
    return out  # path


def _finish(sm: SheetMetal, it: dict) -> None:  # path, flat length and hole checks of one placed flange
    f, num = it["flange"], it["num"]  # flange
    segs = segments(sm, f)  # path
    it["segs"] = segs  # keep
    flat, leg0 = 0.0, 0.0  # flat length and where the leg starts
    for k, s in enumerate(segs):  # each part
        if s[0] == "bend":  # bend
            flat += bend_allowance(s[1], s[2], sm.k_factor, sm.thickness)  # arc
        else:  # straight
            if k == len(segs) - 1:  # the leg
                leg0 = flat  # starts here
            flat += s[1]  # length
    it["total"], it["leg0"] = flat, leg0  # keep
    for u, v, d in f.holes:  # round cut-outs must lie inside the leg
        if u - d / 2 < -1e-7 or u + d / 2 > f.length + 1e-7 or v - d / 2 < -1e-7 or v + d / 2 > it["width"] + 1e-7:  # outside
            raise FeatureError(f"Flange {num}: the hole (u {u:g}, v {v:g}, diameter {d:g}) is not inside the {f.length:g} x {it['width']:g} mm flat leg.")  # clear error
    for u, v, d, ln in f.slots:  # slots
        if u - d / 2 < -1e-7 or u + d / 2 > f.length + 1e-7 or v - ln / 2 < -1e-7 or v + ln / 2 > it["width"] + 1e-7:  # outside
            raise FeatureError(f"Flange {num}: the slot (u {u:g}, v {v:g}, width {d:g}, length {ln:g}) is not inside the {f.length:g} x {it['width']:g} mm flat leg.")  # clear error


def _plan(sm: SheetMetal) -> list[dict]:  # every flange placed: flat origin, direction, width, path; checks overlaps, corners and holes
    poly, n = sm.profile, len(sm.profile)  # outline
    mr = min_relief(sm)  # smallest relief
    tops = []  # flanges on plate edges
    for num, f in enumerate(sm.flanges, 1):  # each flange
        if f.parent:  # chain: later
            continue  # skip
        i = _edge_index(sm, f.side)  # edge
        (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % n]  # ends
        ln = math.hypot(x1 - x0, y1 - y0)  # edge length
        tx, ty = (x1 - x0) / ln, (y1 - y0) / ln  # along the edge
        a = 0.0 if f.u0 is None else float(f.u0)  # range start
        b = ln if f.u1 is None else float(f.u1)  # range end
        if a < -EPS or b > ln + 1e-7 or b - a <= EPS:  # outside the edge
            raise FeatureError(f"Flange {num}: the range {a:g} to {b:g} mm does not fit the {ln:g} mm long edge {i + 1}.")  # clear error
        tops.append({"num": num, "f": f, "edge": i, "a": a, "b": min(b, ln), "ia": 0.0, "ib": 0.0, "ln": ln, "p": (x0, y0), "t": (tx, ty), "n": (ty, -tx)})  # record
    meets: list[str] = []  # places where flange ends touch
    by_edge: dict[int, list] = {}  # flanges per edge
    for d in tops:  # group
        by_edge.setdefault(d["edge"], []).append(d)  # add
    for i, lst in by_edge.items():  # several flanges on one edge
        lst.sort(key=lambda d: d["a"])  # along the edge
        for p, q in zip(lst, lst[1:]):  # neighbours
            gap = q["a"] - p["b"]  # space between them
            if gap < -1e-7:  # overlap
                raise FeatureError(f"Flanges {p['num']} and {q['num']} overlap on edge {i + 1} ({q['a']:g} is before {p['b']:g} mm). Use separate ranges.")  # clear error
            if gap < 1e-7:  # touching
                meets.append(f"Flanges {p['num']} and {q['num']} touch on edge {i + 1}")  # needs relief
                p["ib"] = max(p["ib"], sm.relief / 2.0)  # keep apart
                q["ia"] = max(q["ia"], sm.relief / 2.0)  # keep apart
            elif gap + 1e-7 < mr:  # a gap too narrow to be a relief
                raise FeatureError(f"Flanges {p['num']} and {q['num']} are only {gap:g} mm apart on edge {i + 1}; the minimum gap for {sm.material} at {sm.thickness:g} mm is {mr:g} mm (corner relief).")  # clear error
    for d in tops:  # corners between neighbouring edges
        if d["b"] >= d["ln"] - 1e-7:  # reaches the end corner
            for e in by_edge.get((d["edge"] + 1) % n, []):  # flanges on the next edge
                if e is not d and e["a"] < 1e-7:  # reaches the same corner
                    meets.append(f"Flanges {d['num']} and {e['num']} meet at a corner")  # needs relief
                    d["ib"] = max(d["ib"], sm.relief)  # keep apart
                    e["ia"] = max(e["ia"], sm.relief)  # keep apart
    if meets and sm.relief <= EPS:  # no relief yet
        raise FeatureError(f"{meets[0]}. Add a corner relief of at least {mr:g} mm (proposed {propose_relief(sm):g} mm): it keeps their ends apart so the part can be bent and the 3D solid stays valid.")  # clear error
    items: dict[int, dict] = {}  # placed flanges by number
    for d in tops:  # top level
        w = d["b"] - d["ib"] - (d["a"] + d["ia"])  # usable width
        if w <= EPS:  # nothing left
            raise FeatureError(f"The corner relief ({sm.relief:g} mm) leaves no width on flange {d['num']}.")  # clear error
        (tx, ty), (nx, ny), (px, py) = d["t"], d["n"], d["p"]  # frame
        s0 = d["a"] + d["ia"]  # start along the edge
        items[d["num"]] = {"num": d["num"], "flange": d["f"], "parent": 0, "edge": d["edge"], "O": (px + tx * s0, py + ty * s0), "n": (nx, ny), "t": (tx, ty), "width": w, "y0": 0.0, "x0": 0.0}  # placement
        _finish(sm, items[d["num"]])  # path and checks
    for num, f in enumerate(sm.flanges, 1):  # chains in order
        if not f.parent:  # already placed
            continue  # skip
        par = items.get(f.parent)  # the flange it continues
        if par is None:  # missing
            raise FeatureError(f"Flange {num} continues flange {f.parent}, which is not placed.")  # clear error
        ca = 0.0 if f.u0 is None else float(f.u0)  # start across the parent's width
        cb = par["width"] if f.u1 is None else float(f.u1)  # end
        if ca < -EPS or cb > par["width"] + 1e-7 or cb - ca <= EPS:  # outside the parent
            raise FeatureError(f"Flange {num}: the range {ca:g} to {cb:g} mm does not fit the {par['width']:g} mm wide flange {f.parent}.")  # clear error
        items[num] = {"num": num, "flange": f, "parent": f.parent, "edge": None, "O": (par["O"][0] + par["t"][0] * ca, par["O"][1] + par["t"][1] * ca), "n": par["n"], "t": par["t"], "width": min(cb, par["width"]) - ca, "y0": ca, "x0": par["x0"] + par["total"]}  # placement
        _finish(sm, items[num])  # path and checks
    return [items[k] for k in sorted(items)]  # in flange order


# ---- sketched bend geometry ------------------------------------------------------------
def _clip(poly: list, f) -> list:  # part of a polygon where the linear function f(p) >= 0 (Sutherland-Hodgman)
    out = []  # result
    for i, p in enumerate(poly):  # each edge
        q = poly[(i + 1) % len(poly)]  # next point
        fp, fq = f(p), f(q)  # values
        if fp >= 0:  # inside
            out.append(p)  # keep
        if (fp >= 0) != (fq >= 0):  # crosses
            s = fp / (fp - fq)  # where
            out.append((p[0] + s * (q[0] - p[0]), p[1] + s * (q[1] - p[1])))  # crossing point
    return out  # clipped


def _sk_geometry(sm: SheetMetal, sb: SketchedBend) -> dict:  # the bend zone of a sketched bend, with the checks (no OpenCASCADE needed)
    (x0, y0), (x1, y1) = sb.p0, sb.p1  # line
    ln = math.hypot(x1 - x0, y1 - y0)  # length
    ux, uy = (x1 - x0) / ln, (y1 - y0) / ln  # along the line
    lx, ly = -uy, ux  # left of the direction
    mx, my = (-lx, -ly) if sb.fixed == "left" else (lx, ly)  # towards the moving side
    ya = (-my, mx)  # local y axis
    ba = bend_allowance(sb.angle, sb.radius, sm.k_factor, sm.thickness)  # width of the bend zone in the flat pattern

    def d_of(p):  # signed distance from the line towards the moving side
        return (p[0] - x0) * mx + (p[1] - y0) * my  # dot
    zone = _clip(_clip(list(sm.profile), lambda p: d_of(p) + ba / 2.0), lambda p: ba / 2.0 - d_of(p))  # plate inside the strip
    if len(zone) < 3 or abs(polygon_area(zone)) < EPS:  # misses the plate
        raise FeatureError("Sketched bend: the bend line does not cross the base plate.")  # clear error
    ys = [(p[0] - x0) * ya[0] + (p[1] - y0) * ya[1] for p in zone]  # positions along the line
    ymin, ymax = min(ys), max(ys)  # extent
    if abs(abs(polygon_area(zone)) - (ymax - ymin) * ba) > 1e-6 * max(1.0, (ymax - ymin) * ba):  # not a full rectangle
        raise FeatureError("Sketched bend: the bend zone is not rectangular. The bend line must cross the plate between two edges that are perpendicular to it, with no corner or notch inside the bend zone.")  # clear error
    fixed_a = abs(polygon_area(_clip(list(sm.profile), lambda p: -ba / 2.0 - d_of(p))))  # plate area staying flat
    moving_a = abs(polygon_area(_clip(list(sm.profile), lambda p: d_of(p) - ba / 2.0)))  # plate area that moves
    if fixed_a < EPS or moving_a < EPS:  # nothing to fold
        raise FeatureError("Sketched bend: the bend line leaves no plate on one side of the bend zone.")  # clear error
    for hx, hy, hd in sm.holes:  # a hole in the bend zone would be stretched
        if abs(d_of((hx, hy))) < ba / 2.0 + hd / 2.0:  # overlaps the zone
            raise FeatureError("Sketched bend: a hole of the plate lies in the bend zone. Move the hole or the bend line.")  # clear error
    return {"p": (x0, y0), "m": (mx, my), "ya": ya, "ba": ba, "ymin": ymin, "ymax": ymax, "d_of": d_of, "sign": 1 if sb.direction == "up" else -1}  # numbers


def _sk_side(sm: SheetMetal, geo: dict, it: dict) -> str:  # "fixed" or "moving" for a flange placed on a plate edge
    if it["parent"]:  # chain
        return ""  # follows the parent
    a = geo["d_of"](it["O"])  # start of the range
    b = geo["d_of"]((it["O"][0] + it["t"][0] * it["width"], it["O"][1] + it["t"][1] * it["width"]))  # end of the range
    half = geo["ba"] / 2.0 - 1e-7  # the zone
    if min(a, b) >= half:  # beyond the zone on the moving side
        return "moving"  # folds with the plate
    if max(a, b) <= -half:  # on the fixed side
        return "fixed"  # stays
    raise FeatureError(f"Flange {it['num']} crosses the bend zone of the sketched bend. Shorten it with a range or move the bend line.")  # clear error


# ---- 3D solid ---------------------------------------------------------------------------
def _xf(shape, trsf):  # moved copy
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    return BRepBuilderAPI_Transform(shape, trsf, True).Shape()  # copy


def _poly_face(pts, z: float = 0.0):  # planar face from 3D or 2D points
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.gp import gp_Pnt  # point
    mp = BRepBuilderAPI_MakePolygon()  # wire
    for p in pts:  # corners
        mp.Add(gp_Pnt(p[0], p[1], p[2] if len(p) > 2 else z))  # add
    mp.Close()  # close it
    return BRepBuilderAPI_MakeFace(mp.Wire(), True).Face()  # plane face


def _slot_tool(cx: float, cy: float, d: float, ln: float, z0: float, h: float):  # a slot cutter along y centred at (cx, cy): two cylinders and a box
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder  # solids
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    half = (ln - d) / 2.0  # distance of the end centres from the middle
    tool = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy + half, z0), gp_Dir(0, 0, 1)), d / 2.0, h).Shape()  # one end
    if half > 1e-9:  # a real slot
        tool = _fuse(tool, BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy - half, z0), gp_Dir(0, 0, 1)), d / 2.0, h).Shape())  # other end
        tool = _fuse(tool, BRepPrimAPI_MakeBox(gp_Pnt(cx - d / 2.0, cy - half, z0), d, 2 * half, h).Shape())  # between
    return tool  # shape


def _hole_tool(cx: float, cy: float, d: float, z0: float, h: float):  # round cutter along z
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # solid
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(cx, cy, z0), gp_Dir(0, 0, 1)), d / 2.0, h).Shape()  # cylinder


def _plate(sm: SheetMetal):  # base flange: the outline extruded by the thickness, with its holes
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # solid
    from OCP.gp import gp_Vec  # vector
    solid = BRepPrimAPI_MakePrism(_poly_face(sm.profile), gp_Vec(0, 0, sm.thickness)).Shape()  # plate
    for x, y, d in sm.holes:  # round cut-outs
        solid = _cut(solid, _hole_tool(x, y, d, -1.0, sm.thickness + 2.0))  # drill
    return solid  # shape


def _flange_local(sm: SheetMetal, f: Flange, y0: float, w: float):  # the bends and straight parts of one flange in its own frame (x outward from the end face at x = 0, y along the edge from y0, z up); returns the solid and the transform from the frame at the end of the leg to this frame
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeRevol  # solids
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry
    t = sm.thickness  # sheet
    frame = gp_Trsf()  # frame of the current part (identity at the start)
    segs = segments(sm, f)  # path
    solid = None  # union of the parts
    for k, s in enumerate(segs):  # each part in turn
        step = gp_Trsf()  # from the next part's frame to this part's frame
        if s[0] == "bend":  # annular sector
            _, ang, r, sgn = s  # numbers
            end = _poly_face([(0, y0, 0), (0, y0 + w, 0), (0, y0 + w, t), (0, y0, t)])  # end face of the previous part
            axis = gp_Ax1(gp_Pnt(0, 0, t + r), gp_Dir(0, -1, 0)) if sgn > 0 else gp_Ax1(gp_Pnt(0, 0, -r), gp_Dir(0, 1, 0))  # centre of the bend: above the inside face when turning up, below when turning down
            part = BRepPrimAPI_MakeRevol(end, axis, math.radians(ang)).Shape()  # exact annular sector
            step.SetRotation(axis, math.radians(ang))  # the next part is turned the same way
        else:  # straight part
            part = BRepPrimAPI_MakeBox(gp_Pnt(0, y0, 0), s[1], w, t).Shape()  # strip
            if k == len(segs) - 1:  # the leg carries the holes
                for u, v, d in f.holes:  # round cut-outs
                    part = _cut(part, _hole_tool(u, y0 + v, d, -1.0, t + 2.0))  # drill
                for u, v, d, ln in f.slots:  # slots
                    part = _cut(part, _slot_tool(u, y0 + v, d, ln, -1.0, t + 2.0))  # cut
            step.SetTranslation(gp_Vec(s[1], 0, 0))  # the next part starts at the far end
        part = _xf(part, frame)  # into the flange frame
        solid = part if solid is None else _fuse(solid, part)  # join
        frame = frame.Multiplied(step)  # next frame
    return solid, frame  # solid and the end frame


def _flange_tree(sm: SheetMetal, it: dict, children: dict):  # a flange with all flanges that continue from it, in its own frame
    solid, end = _flange_local(sm, it["flange"], it["y0"], it["width"])  # this flange
    for c in children.get(it["num"], []):  # flanges on this flange
        solid = _fuse(solid, _xf(_flange_tree(sm, c, children), end))  # at the end of the leg
    return solid  # shape


def _sk_trsfs(sm: SheetMetal, sb: SketchedBend, geo: dict):  # frame of the bend and the motion of the moving side
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry
    mx, my = geo["m"]  # towards the moving side
    ba, t, r = geo["ba"], sm.thickness, sb.radius  # sizes
    rot = gp_Trsf()  # turn x onto the moving direction
    rot.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.atan2(my, mx))  # angle
    mov = gp_Trsf()  # to the start of the bend zone
    mov.SetTranslation(gp_Vec(geo["p"][0] - mx * ba / 2.0, geo["p"][1] - my * ba / 2.0, 0.0))  # origin
    f0 = mov.Multiplied(rot)  # local -> world
    axis = gp_Ax1(gp_Pnt(0, 0, t + r), gp_Dir(0, -1, 0)) if geo["sign"] > 0 else gp_Ax1(gp_Pnt(0, 0, -r), gp_Dir(0, 1, 0))  # bend centre
    e = gp_Trsf()  # the bend
    e.SetRotation(axis, math.radians(sb.angle))  # turn
    back = gp_Trsf()  # the moving part loses the zone width (its flat length was counted in the bend allowance)
    back.SetTranslation(gp_Vec(-ba, 0, 0))  # shift
    tmove = f0.Multiplied(e).Multiplied(back).Multiplied(f0.Inverted())  # world -> world
    return f0, axis, tmove  # numbers


def _fold_plate(sm: SheetMetal, sb: SketchedBend, geo: dict):  # the plate with its sketched bend: fixed part, exact bend, moving part
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # intersection
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeRevol  # solids
    from OCP.gp import gp_Pnt  # point
    t, ba = sm.thickness, geo["ba"]  # sizes
    f0, axis, tmove = _sk_trsfs(sm, sb, geo)  # transforms
    plate = _plate(sm)  # flat plate with holes
    fixed_box = _xf(BRepPrimAPI_MakeBox(gp_Pnt(-BIG, -BIG, -1.0), BIG, 2 * BIG, t + 2.0).Shape(), f0)  # half space on the fixed side
    moving_box = _xf(BRepPrimAPI_MakeBox(gp_Pnt(ba, -BIG, -1.0), BIG, 2 * BIG, t + 2.0).Shape(), f0)  # half space on the moving side
    fixed = BRepAlgoAPI_Common(plate, fixed_box).Shape()  # plate that stays
    moving = _xf(BRepAlgoAPI_Common(plate, moving_box).Shape(), tmove)  # plate that folds
    end = _poly_face([(0, geo["ymin"], 0), (0, geo["ymax"], 0), (0, geo["ymax"], t), (0, geo["ymin"], t)])  # end of the fixed part
    bend = _xf(BRepPrimAPI_MakeRevol(end, axis, math.radians(sb.angle)).Shape(), f0)  # exact annular sector
    return _fuse(_fuse(fixed, bend), moving), tmove  # joined


def build(sm: SheetMetal):  # the 3D solid; raises FeatureError with a reason
    validate(sm)  # message first
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry
    plan = _plan(sm)  # where the flanges are
    geo = tmove = None  # sketched bend
    if sm.sketched:  # fold the plate
        geo = _sk_geometry(sm, sm.sketched[0])  # zone
        shape, tmove = _fold_plate(sm, sm.sketched[0], geo)  # plate with the bend
    else:  # flat plate
        shape = _plate(sm)  # base flange
    children: dict[int, list] = {}  # chains
    for it in plan:  # group by parent
        children.setdefault(it["parent"], []).append(it)  # add
    for it in children.get(0, []):  # each flange on a plate edge
        local = _flange_tree(sm, it, children)  # with the flanges on it
        nx, ny = it["n"]  # outward direction
        rot = gp_Trsf()  # turn x onto the outward normal
        rot.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.atan2(ny, nx))  # angle
        mov = gp_Trsf()  # then move to the start of the range
        mov.SetTranslation(gp_Vec(it["O"][0], it["O"][1], 0.0))  # position
        local = _xf(local, mov.Multiplied(rot))  # placed
        if geo is not None and _sk_side(sm, geo, it) == "moving":  # sits on the folding part
            local = _xf(local, tmove)  # folds with it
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
    holes: list  # [(x, y, d), ...] round cut-outs of the plate and of the flanges
    bend_lines: list  # [(x0, y0, x1, y1), ...] centre line of each bend
    bends: list  # one dict per bend: number, angle, radius, direction, allowance, deduction, flat leg length
    area_mm2: float  # flat area with the holes removed
    bbox: tuple  # xmin, ymin, xmax, ymax
    thickness: float  # mm
    notes: list = field(default_factory=list)  # advice
    face: object = field(default=None, repr=False)  # unfolded OpenCASCADE face (for the 3D flat view)
    slots: list = field(default_factory=list)  # [(cx, cy, d, length, axis angle deg), ...]
    k_factor: float = 0.0  # K used
    material: str = ""  # material name

    @property
    def volume_mm3(self) -> float:  # flat area x thickness
        return self.area_mm2 * self.thickness  # volume

    @property
    def width(self) -> float:  # blank size in x
        return self.bbox[2] - self.bbox[0]  # mm

    @property
    def height(self) -> float:  # blank size in y
        return self.bbox[3] - self.bbox[1]  # mm


def _slot_area(d: float, ln: float) -> float:  # stadium area
    return math.pi * d * d / 4.0 + d * max(ln - d, 0.0)  # two half circles and a rectangle


def flat_pattern(sm: SheetMetal) -> FlatPattern:  # unfold: plate plus, for each flange, a strip of its bend allowances and straight parts
    warnings = validate(sm)  # message first
    from OCP.BRepGProp import BRepGProp  # area
    from OCP.GProp import GProp_GProps  # container
    plan = _plan(sm)  # where the flanges are
    polys = [list(sm.profile)]  # flat polygons to unite: the plate first
    bends, bend_lines = [], []  # results
    holes = [tuple(h) for h in sm.holes]  # plate holes, then flange holes
    slots: list = []  # slots
    for it in plan:  # each flange becomes a strip beyond its edge (a chain continues the strip)
        f, (px, py), (nx, ny), (tx, ty), w = it["flange"], it["O"], it["n"], it["t"], it["width"]  # frame
        x = it["x0"]  # flat distance from the plate edge
        for s in it["segs"]:  # each part
            if s[0] == "bend":  # bend
                ba = bend_allowance(s[1], s[2], sm.k_factor, sm.thickness)  # arc length
                mid = x + ba / 2.0  # bend centre line
                bend_lines.append((px + nx * mid, py + ny * mid, px + tx * w + nx * mid, py + ty * w + ny * mid))  # line
                bends.append({"flange": it["num"], "side": f.side if not f.parent else f"flange {f.parent}", "kind": "jog" if f.kind == "jog" else "flange", "angle": s[1], "radius": s[2], "direction": "up" if s[3] > 0 else "down", "allowance": ba, "deduction": bend_deduction(s[1], s[2], sm.k_factor, sm.thickness), "leg": f.length, "flat_strip": it["total"], "width": w, "hem": f.hem, "position": mid})  # numbers
                x += ba  # advance
            else:  # straight
                x += s[1]  # advance
        end = it["x0"] + it["total"]  # far end of this flange
        polys.append([(px + nx * it["x0"], py + ny * it["x0"]), (px + tx * w + nx * it["x0"], py + ty * w + ny * it["x0"]), (px + tx * w + nx * end, py + ty * w + ny * end), (px + nx * end, py + ny * end)])  # strip rectangle
        phi = math.degrees(math.atan2(ty, tx))  # direction of the edge
        for u, v, d in f.holes:  # round cut-outs unfold: u along the strip beyond the last bend, v along the edge
            lx = it["x0"] + it["leg0"] + u  # flat distance
            holes.append((px + tx * v + nx * lx, py + ty * v + ny * lx, d))  # position
        for u, v, d, ln in f.slots:  # slots
            lx = it["x0"] + it["leg0"] + u  # flat distance
            slots.append((px + tx * v + nx * lx, py + ty * v + ny * lx, d, ln, phi))  # position
    if sm.sketched:  # one bend line across the plate: the blank stays as drawn
        sb = sm.sketched[0]  # bend
        geo = _sk_geometry(sm, sb)  # zone
        (x0, y0), (mx, my), ya = geo["p"], geo["m"], geo["ya"]  # frame
        bend_lines.append((x0 + ya[0] * geo["ymin"], y0 + ya[1] * geo["ymin"], x0 + ya[0] * geo["ymax"], y0 + ya[1] * geo["ymax"]))  # centre line
        bends.append({"flange": 0, "side": "sketched", "kind": "sketched", "angle": sb.angle, "radius": sb.radius, "direction": sb.direction, "allowance": geo["ba"], "deduction": bend_deduction(sb.angle, sb.radius, sm.k_factor, sm.thickness), "leg": 0.0, "flat_strip": geo["ba"], "width": geo["ymax"] - geo["ymin"], "hem": False, "position": 0.0})  # numbers
    for n_, b in enumerate(bends, 1):  # number the bends in the order of the table
        b["number"] = n_  # B1, B2, ...
    shape = None  # union of the faces
    for poly in polys:  # each polygon
        face = _poly_face(poly)  # face
        shape = face if shape is None else _fuse(shape, face)  # union
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merge touching faces and collinear edges
    un = ShapeUpgrade_UnifySameDomain(shape, True, True, True)  # settings
    un.Build()  # run
    shape = un.Shape()  # merged
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(shape, props)  # area
    area = props.Mass() - sum(math.pi * d * d / 4.0 for _x, _y, d in holes) - sum(_slot_area(s[2], s[3]) for s in slots)  # holes are not metal
    outline = _outline_lines(shape)  # cut lines
    xs = [p for seg in outline for p in (seg[0], seg[2])]  # x values
    ys = [p for seg in outline for p in (seg[1], seg[3])]  # y values
    notes = list(warnings)  # advice
    if not outline:  # no edges found
        notes.append("Outline could not be read from the unfolded face.")  # say so
    return FlatPattern(outline, holes, bend_lines, bends, area, (min(xs), min(ys), max(xs), max(ys)) if xs else (0, 0, 0, 0), sm.thickness, notes, shape, slots, sm.k_factor, sm.material)  # result


def _outline_lines(shape) -> list:  # straight segments of the outer boundary of the unfolded face
    from OCP.BRep import BRep_Tool  # points
    from OCP.TopExp import TopExp  # walkers
    from OCP.TopoDS import TopoDS  # casts
    from .features import _edges, _faces  # helpers
    segs = []  # lines
    face_edges = [_edges(f) for f in _faces(shape)]  # edges of each face
    for e in _edges(shape):  # each distinct edge
        if sum(any(e.IsSame(x) for x in fe) for fe in face_edges) > 1:  # seam between two faces of the unfolded sheet: not a cut line
            continue  # skip
        a, b = TopoDS.Vertex_s(TopExp.FirstVertex_s(e)) if hasattr(TopoDS, "Vertex_s") else TopoDS.Vertex(TopExp.FirstVertex_s(e)), TopoDS.Vertex_s(TopExp.LastVertex_s(e)) if hasattr(TopoDS, "Vertex_s") else TopoDS.Vertex(TopExp.LastVertex_s(e))  # end vertices
        pa, pb = _s(BRep_Tool, "Pnt")(a), _s(BRep_Tool, "Pnt")(b)  # points
        segs.append((pa.X(), pa.Y(), pb.X(), pb.Y()))  # segment
    return _merge_collinear(segs)  # lines


def flat_solid(sm: SheetMetal):  # the unfolded sheet as a thin solid (for the viewport)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # solid
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry
    fp = flat_pattern(sm)  # unfold
    solid = BRepPrimAPI_MakePrism(fp.face, gp_Vec(0, 0, sm.thickness)).Shape()  # sheet
    for x, y, d in fp.holes:  # round cut-outs
        solid = _cut(solid, _hole_tool(x, y, d, -1.0, sm.thickness + 2.0))  # drill
    for cx, cy, d, ln, phi in fp.slots:  # slots
        rot = gp_Trsf()  # turn the slot (made along y) onto its direction
        rot.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), math.radians(phi) - math.pi / 2.0)  # angle
        mov = gp_Trsf()  # to its place
        mov.SetTranslation(gp_Vec(cx, cy, 0.0))  # position
        solid = _cut(solid, _xf(_slot_tool(0.0, 0.0, d, ln, -1.0, sm.thickness + 2.0), mov.Multiplied(rot)))  # cut
    return solid  # shape


def flat_summary(sm: SheetMetal) -> dict:  # key numbers for the status line and tests
    fp = flat_pattern(sm)  # unfold
    return {"flat_area_mm2": fp.area_mm2, "flat_volume_mm3": fp.volume_mm3, "blank_width": fp.width, "blank_height": fp.height, "bends": fp.bends, "mass_kg": fp.volume_mm3 * 1e-9 * MATERIALS[sm.material].density if sm.material in MATERIALS else 0.0}  # numbers


# ---- flat pattern check -----------------------------------------------------------------
def flat_check(sm: SheetMetal, with_solid: bool = True) -> dict:  # blank length per bend and in total, and the flat-versus-solid volume difference with its theory value
    fp = flat_pattern(sm)  # unfold
    t, k = sm.thickness, sm.k_factor  # sheet
    rows = []  # one row per bend
    for b in fp.bends:  # each bend
        rows.append({"number": b["number"], "kind": b["kind"], "where": b["side"], "direction": b["direction"], "angle": b["angle"], "radius": b["radius"], "blank_length": b["allowance"], "deduction": b["deduction"], "width": b["width"], "predicted_volume_gap": math.radians(b["angle"]) * t * t * (k - 0.5) * b["width"]})  # numbers
    flanges = []  # flat length of each flange path
    for f_num in sorted({b["flange"] for b in fp.bends if b["flange"]}):  # flanges with bends
        bs = [b for b in fp.bends if b["flange"] == f_num]  # its bends
        flanges.append({"flange": f_num, "bends": len(bs), "bend_blank_length": sum(b["allowance"] for b in bs), "flat_length": bs[0]["flat_strip"]})  # numbers
    total_bend = sum(r["blank_length"] for r in rows)  # sum of the allowances
    rep = {"k_factor": k, "thickness": t, "bends": rows, "flanges": flanges, "total_bend_blank_length": total_bend, "blank_width": fp.width, "blank_height": fp.height, "flat_area_mm2": fp.area_mm2, "flat_volume_mm3": fp.volume_mm3, "predicted_volume_gap_mm3": sum(r["predicted_volume_gap"] for r in rows), "solid_volume_mm3": None, "volume_gap_mm3": None, "ok": True}  # report
    if with_solid:  # compare with the exact solid
        sv = volume(build(sm))  # solid volume
        rep["solid_volume_mm3"] = sv  # keep
        rep["volume_gap_mm3"] = fp.volume_mm3 - sv  # flat minus solid
        rep["ok"] = abs(rep["volume_gap_mm3"] - rep["predicted_volume_gap_mm3"]) <= 1e-5 * max(1.0, sv)  # the gap is explained by K alone
    return rep  # report


def format_flat_check(rep: dict) -> str:  # the report as lines of text
    lines = [f"Flat pattern check (K = {rep['k_factor']:g}, thickness {rep['thickness']:g} mm). Blank length per bend = bend allowance BA = angle x (R + K x T)."]  # heading
    for r in rep["bends"]:  # each bend
        bd = "n/a" if r["deduction"] is None else f"{r['deduction']:.3f}"  # deduction
        lines.append(f"  B{r['number']} {r['kind']} on {r['where']}: {r['direction'].upper()} {r['angle']:g} deg, R{r['radius']:g}, width {r['width']:.2f} mm, blank length BA {r['blank_length']:.3f} mm, BD {bd} mm")  # row
    for f in rep["flanges"]:  # each flange path
        lines.append(f"  Flange {f['flange']}: {f['bends']} bend(s), bends use {f['bend_blank_length']:.3f} mm of blank, flat strip beyond its edge {f['flat_length']:.3f} mm")  # row
    lines.append(f"  Total blank length in bends {rep['total_bend_blank_length']:.3f} mm; blank {rep['blank_width']:.2f} x {rep['blank_height']:.2f} mm, flat area {rep['flat_area_mm2']:.1f} mm2.")  # totals
    if rep["solid_volume_mm3"] is not None:  # compared
        lines.append(f"  Volume: flat {rep['flat_volume_mm3']:.2f} mm3, 3D solid {rep['solid_volume_mm3']:.2f} mm3, flat minus solid {rep['volume_gap_mm3']:.3f} mm3; theory for K = {rep['k_factor']:g} is {rep['predicted_volume_gap_mm3']:.3f} mm3 (sum of angle x T^2 x (K - 0.5) x width). {'They agree.' if rep['ok'] else 'They DISAGREE: check the part.'}")  # comparison
    return "\n".join(lines)  # text


# ---- DXF -------------------------------------------------------------------------------------
def write_dxf(fp: FlatPattern, path: Path) -> Path:  # ASCII DXF (R12): OUTLINE lines, holes and slots on layer CUT, bend centre lines on layer BEND, bend labels on BENDTEXT, a bend table on TABLE; millimetres
    def pair(code: int, value) -> str:  # one group code and value
        return f"{code}\n{value}\n"  # two lines

    def line(layer: str, x0: float, y0: float, x1: float, y1: float) -> str:  # LINE entity
        return pair(0, "LINE") + pair(8, layer) + pair(10, f"{x0:.4f}") + pair(20, f"{y0:.4f}") + pair(30, "0.0") + pair(11, f"{x1:.4f}") + pair(21, f"{y1:.4f}") + pair(31, "0.0")  # line

    def text(layer: str, x: float, y: float, h: float, s: str) -> str:  # TEXT entity
        return pair(0, "TEXT") + pair(8, layer) + pair(10, f"{x:.4f}") + pair(20, f"{y:.4f}") + pair(30, "0.0") + pair(40, f"{h:.2f}") + pair(1, s)  # text
    out = [pair(0, "SECTION") + pair(2, "HEADER") + pair(9, "$ACADVER") + pair(1, "AC1009") + pair(9, "$INSUNITS") + pair(70, 4) + pair(0, "ENDSEC")]  # header (4 = millimetres)
    layers = [("CUT", 7), ("BEND", 1), ("BENDTEXT", 3), ("TABLE", 5)]  # name, colour
    out.append(pair(0, "SECTION") + pair(2, "TABLES") + pair(0, "TABLE") + pair(2, "LAYER") + pair(70, len(layers))  # layers
               + "".join(pair(0, "LAYER") + pair(2, n) + pair(70, 0) + pair(62, c) + pair(6, "CONTINUOUS") for n, c in layers) + pair(0, "ENDTAB") + pair(0, "ENDSEC"))  # layer table
    ent = [pair(0, "SECTION") + pair(2, "ENTITIES")]  # entities
    for x0, y0, x1, y1 in fp.outline:  # cut outline
        ent.append(line("CUT", x0, y0, x1, y1))  # line
    for x, y, d in fp.holes:  # round cut-outs
        ent.append(pair(0, "CIRCLE") + pair(8, "CUT") + pair(10, f"{x:.4f}") + pair(20, f"{y:.4f}") + pair(30, "0.0") + pair(40, f"{d / 2:.4f}"))  # circle
    for cx, cy, d, ln, phi in fp.slots:  # slots: two lines and two half circles
        a = math.radians(phi)  # axis direction
        ax, ay, px, py = math.cos(a), math.sin(a), -math.sin(a), math.cos(a)  # along and across
        half, r = (ln - d) / 2.0, d / 2.0  # end centre distance, end radius
        for s in (1.0, -1.0):  # both long sides
            ent.append(line("CUT", cx - ax * half + px * r * s, cy - ay * half + py * r * s, cx + ax * half + px * r * s, cy + ay * half + py * r * s))  # side
        for end, a0 in ((1.0, phi - 90.0), (-1.0, phi + 90.0)):  # both rounded ends
            ent.append(pair(0, "ARC") + pair(8, "CUT") + pair(10, f"{cx + ax * half * end:.4f}") + pair(20, f"{cy + ay * half * end:.4f}") + pair(30, "0.0") + pair(40, f"{r:.4f}") + pair(50, f"{a0:.4f}") + pair(51, f"{a0 + 180.0:.4f}"))  # arc
    for i, (x0, y0, x1, y1) in enumerate(fp.bend_lines):  # bend centre lines with a label
        ent.append(line("BEND", x0, y0, x1, y1))  # line
        b = fp.bends[i] if i < len(fp.bends) else None  # its record
        if b is not None:  # direction and angle text beside the line
            ent.append(text("BENDTEXT", (x0 + x1) / 2.0 + 1.0, (y0 + y1) / 2.0 + 1.0, 2.5, f"B{b['number']} {b['direction'].upper()} {b['angle']:g} deg R{b['radius']:g}"))  # label
    if fp.bends:  # bend table to the right of the blank
        tx, ty = fp.bbox[2] + 10.0, fp.bbox[3]  # top left of the table
        ent.append(text("TABLE", tx, ty, 3.0, f"BEND TABLE  K={fp.k_factor:g}  T={fp.thickness:g}  {fp.material}"))  # heading
        ent.append(text("TABLE", tx, ty - 5.0, 2.5, "UP = flange rises on the top face side (viewed from the top face); BA = bend allowance (blank length in the bend)"))  # convention
        for i, b in enumerate(fp.bends):  # each bend
            bd = "n/a" if b["deduction"] is None else f"{b['deduction']:.3f}"  # deduction
            ent.append(text("TABLE", tx, ty - 10.0 - 5.0 * i, 2.5, f"B{b['number']}  {b['direction'].upper()}  {b['angle']:g} deg  R{b['radius']:g}  width {b['width']:.2f}  BA {b['allowance']:.3f}  BD {bd}"))  # row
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
            cur = {"type": val} if val in ("LINE", "CIRCLE", "ARC", "TEXT") else None  # next
        elif cur is not None and in_ent:  # data of the entity
            cur[code] = val if code in (1, 8) else float(val)  # text or layer, else number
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
    path.write_text(json.dumps({"version": 2, "sheetmetal": sm.to_dict()}, indent=2), encoding="utf-8")  # save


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
