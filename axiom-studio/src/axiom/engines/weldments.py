"""Weldments: structural members (standard profile library) along lines and 3D paths, mitre and butt trimming at corners, end caps, gusset plates, fillet weld beads and a cut list (CSV and BOM rows). Geometry is exact OpenCASCADE; the profile table and the cut list are plain Python."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # geometry
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from .features import FeatureError, _cast, _cut, _fuse, _s, _unique, volume  # shared OCP helpers

LIMITS = ("Profiles carry the catalogue corner radii (hollow sections Ro = 2 t up to 6 mm wall and 2.5 t above, Ri = Ro - t; angle, channel and I-beam root and toe radii from EN 10056 / DIN 1026 / EN 10365; UPN flanges slope 8 %), "
          "so areas match the printed catalogue areas within 0.5 % (checked for 24 sections); flat bars have sharp edges. The radii are typical catalogue values, a supplier may roll other radii within the standard's tolerance. "
          "The dimensions are the nominal sizes of EN 10219 / EN 10210 (hollow sections), EN 10056 (angles), EN 10279 (UPN), EN 10365 (IPE, HEA) and EN 10058 (flat bar); check them against your supplier's table. "
          "Mitre and butt trims assume the member axes meet at the corner point. The mitre plane goes through the corner of the two outer faces and the corner of the two inner faces in the bend plane, so unequal widths meet flush there (out of the bend plane unequal heights leave a step, as in the shop). "
          "Where three or more members meet, each later member is trimmed by every earlier one (Weldment.priority sets who runs through). Tube ends cut against another tube are coped by the kernel's cut with the outer surface (the cope depth is in the notes); "
          "bent members are circular arcs of the centre line (tangent to the straights; a straight after a bend in a vertical plane may need a roll to match). Fillet beads are drawn as solids on tee and butt joints with a flat contact face, otherwise the weld stays an annotation (metal 0.5 s^2 L); "
          "no weld strength is calculated. Cut-list lengths are the LONG point of the stock bar (the centre-line arc length for a bend); add your saw kerf and machining allowance.")  # honest limits
TOL = 0.05  # mm: two points closer than this are the same point
STEEL_DENSITY = 7850.0  # kg/m^3, weld metal and mild steel
MATERIALS = {"Mild steel S235": 7850.0, "Stainless steel 304": 8000.0, "Aluminium 6061": 2700.0}  # kg/m^3, typical values

Vec = tuple[float, float, float]  # 3D point or direction


# ---- vector helpers -----------------------------------------------------------------
def _sub(a: Vec, b: Vec) -> Vec:  # a - b
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # tuple


def _add(a: Vec, b: Vec) -> Vec:  # a + b
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])  # tuple


def _mul(a: Vec, k: float) -> Vec:  # a * k
    return (a[0] * k, a[1] * k, a[2] * k)  # tuple


def _dot(a: Vec, b: Vec) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # sum


def _cross(a: Vec, b: Vec) -> Vec:  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # tuple


def _norm(a: Vec) -> float:  # length
    return math.sqrt(_dot(a, a))  # root


def _unit(a: Vec) -> Vec:  # unit vector
    n = _norm(a)  # length
    if n < 1e-12:  # zero
        raise FeatureError("Zero-length direction")  # message
    return (a[0] / n, a[1] / n, a[2] / n)  # tuple


# ---- profile library ----------------------------------------------------------------
# family -> {name: dims}; dims in mm.  SHS (b, t), RHS (h, b, t), angle (a, b, t), UPN (h, b, tw, tf), I-beam (h, b, tw, tf), flat bar (b, t), round tube (d, t)
SHS = {f"SHS {b}x{b}x{t:g}": (b, t) for b, t in ((20, 2), (25, 2.5), (30, 3), (40, 3), (40, 4), (50, 3), (50, 5), (60, 4), (80, 4), (80, 6), (100, 5), (100, 6), (120, 6), (150, 8))}  # EN 10219 nominal
RHS = {f"RHS {h}x{b}x{t:g}": (h, b, t) for h, b, t in ((40, 20, 2), (50, 30, 3), (60, 40, 3), (80, 40, 4), (100, 50, 4), (100, 60, 5), (120, 60, 5), (150, 100, 6), (200, 100, 8))}  # EN 10219 nominal
ANGLES = {f"L {a}x{b}x{t:g}": (a, b, t) for a, b, t in ((25, 25, 3), (30, 30, 3), (40, 40, 4), (50, 50, 5), (60, 60, 6), (80, 80, 8), (100, 100, 10), (100, 50, 8), (120, 80, 10))}  # EN 10056 (equal and unequal)
CHANNELS = {"UPN 80": (80, 45, 6, 8), "UPN 100": (100, 50, 6, 8.5), "UPN 120": (120, 55, 7, 9), "UPN 140": (140, 60, 7, 10), "UPN 160": (160, 65, 7.5, 10.5), "UPN 200": (200, 75, 8.5, 11.5)}  # EN 10279 (h, b, tw, tf)
IBEAMS = {"IPE 80": (80, 46, 3.8, 5.2), "IPE 100": (100, 55, 4.1, 5.7), "IPE 120": (120, 64, 4.4, 6.3), "IPE 160": (160, 82, 5.0, 7.4), "IPE 200": (200, 100, 5.6, 8.5), "HEA 100": (96, 100, 5.0, 8.0), "HEA 160": (152, 160, 6.0, 9.0), "HEA 200": (190, 200, 6.5, 10.0)}  # EN 10365 (h, b, tw, tf)
FLATS = {f"FB {b}x{t:g}": (b, t) for b, t in ((20, 3), (30, 5), (40, 5), (40, 6), (50, 6), (50, 10), (60, 8), (80, 10), (100, 10), (120, 12))}  # EN 10058
ROUNDS = {f"CHS {d:g}x{t:g}": (d, t) for d, t in ((21.3, 2.6), (26.9, 2.6), (33.7, 3.2), (42.4, 3.2), (48.3, 3.2), (60.3, 3.6), (76.1, 3.6), (88.9, 4.0), (114.3, 4.5))}  # EN 10219 round hollow sections
FAMILIES = {"Square tube": SHS, "Rectangular tube": RHS, "Angle": ANGLES, "Channel": CHANNELS, "I-beam": IBEAMS, "Flat bar": FLATS, "Round tube": ROUNDS}  # shown in the dialog
PROFILES: dict[str, tuple[str, tuple]] = {name: (fam, dims) for fam, table in FAMILIES.items() for name, dims in table.items()}  # name -> (family, dims)


def profile_names(family: str | None = None) -> list[str]:  # names of one family or all
    return list(FAMILIES[family]) if family else list(PROFILES)  # list


Loop = list  # a polygon [(u, v) or (u, v, r), ...] (r = corner radius at that vertex) or ("circle", cx, cy, r)
TAPER = 0.08  # slope of the UPN flanges (8 %, DIN 1026): the table thickness is measured half way across the section


def _rect(u0: float, v0: float, u1: float, v1: float, r: float = 0.0) -> list[tuple[float, float, float]]:  # counter-clockwise rectangle with rounded corners
    return [(u0, v0, r), (u1, v0, r), (u1, v1, r), (u0, v1, r)]  # corners


def tube_radii(t: float) -> tuple[float, float]:  # outer and inner corner radius of a cold-formed hollow section (EN 10219 catalogue practice: 2 t up to 6 mm, 2.5 t above)
    ro = 2.0 * t if t <= 6.0 else 2.5 * t  # outer
    return ro, ro - t  # inner = outer - wall


ANGLE_RADII = {"L 25x25x3": (3.5, 2.0), "L 30x30x3": (5.0, 2.5), "L 40x40x4": (6.0, 3.0), "L 50x50x5": (7.0, 3.5), "L 60x60x6": (8.0, 4.0), "L 80x80x8": (10.0, 5.0), "L 100x100x10": (12.0, 6.0), "L 100x50x8": (9.0, 4.5), "L 120x80x10": (11.0, 5.5)}  # EN 10056-1 root r1 and toe r2, mm
CHANNEL_RADII = {"UPN 80": (8.0, 4.0), "UPN 100": (8.5, 4.5), "UPN 120": (9.0, 4.5), "UPN 140": (10.0, 5.0), "UPN 160": (10.5, 5.5), "UPN 200": (11.5, 6.0)}  # DIN 1026 root r1 and flange toe r2, mm
IBEAM_RADII = {"IPE 80": 5.0, "IPE 100": 7.0, "IPE 120": 7.0, "IPE 160": 9.0, "IPE 200": 12.0, "HEA 100": 12.0, "HEA 160": 15.0, "HEA 200": 18.0}  # EN 10365 web-flange root radius r, mm


def profile_loops(name: str, justify: str = "center") -> list[Loop]:  # outer loop first, then holes; origin at the centre of the bounding box, then moved by justify
    if name not in PROFILES:  # unknown
        raise FeatureError(f"Unknown profile '{name}'. Choose one from the library ({len(PROFILES)} sections).")  # message
    fam, d = PROFILES[name]  # family and numbers
    if fam == "Square tube":  # b, t
        b, t = d  # size
        ro, ri = tube_radii(t)  # corner radii
        loops = [_rect(-b / 2, -b / 2, b / 2, b / 2, ro), _rect(-b / 2 + t, -b / 2 + t, b / 2 - t, b / 2 - t, ri)]  # outer, inner
    elif fam == "Rectangular tube":  # h, b, t (h along v)
        h, b, t = d  # size
        ro, ri = tube_radii(t)  # corner radii
        loops = [_rect(-b / 2, -h / 2, b / 2, h / 2, ro), _rect(-b / 2 + t, -h / 2 + t, b / 2 - t, h / 2 - t, ri)]  # outer, inner
    elif fam == "Angle":  # a along u, b along v
        a, b, t = d  # legs
        r1, r2 = ANGLE_RADII[name]  # root and toe
        loops = [[(-a / 2, -b / 2, 0.0), (a / 2, -b / 2, 0.0), (a / 2, -b / 2 + t, r2), (-a / 2 + t, -b / 2 + t, r1), (-a / 2 + t, b / 2, r2), (-a / 2, b / 2, 0.0)]]  # L shape
    elif fam == "Channel":  # web on the left, flanges point +u, flange inner faces slope 8 %
        h, b, tw, tf = d  # size
        r1, r2 = CHANNEL_RADII[name]  # root and toe
        x0, x1, y0, y1 = -b / 2, b / 2, -h / 2, h / 2  # extent
        t_root = tf + TAPER * (b / 2 - tw)  # flange thickness at the web face
        t_tip = tf - TAPER * (b / 2)  # at the tip
        loops = [[(x0, y0, 0.0), (x1, y0, 0.0), (x1, y0 + t_tip, r2), (x0 + tw, y0 + t_root, r1), (x0 + tw, y1 - t_root, r1), (x1, y1 - t_tip, r2), (x1, y1, 0.0), (x0, y1, 0.0)]]  # C shape
    elif fam == "I-beam":  # web vertical
        h, b, tw, tf = d  # size
        r = IBEAM_RADII[name]  # root radius
        loops = [[(-b / 2, -h / 2, 0.0), (b / 2, -h / 2, 0.0), (b / 2, -h / 2 + tf, 0.0), (tw / 2, -h / 2 + tf, r), (tw / 2, h / 2 - tf, r), (b / 2, h / 2 - tf, 0.0), (b / 2, h / 2, 0.0), (-b / 2, h / 2, 0.0), (-b / 2, h / 2 - tf, 0.0), (-tw / 2, h / 2 - tf, r), (-tw / 2, -h / 2 + tf, r), (-b / 2, -h / 2 + tf, 0.0)]]  # I shape
    elif fam == "Flat bar":  # width b along u, thickness t along v
        b, t = d  # size
        loops = [_rect(-b / 2, -t / 2, b / 2, t / 2)]  # bar
    else:  # round tube
        dia, t = d  # size
        loops = [("circle", 0.0, 0.0, dia / 2), ("circle", 0.0, 0.0, dia / 2 - t)]  # outer, inner
    lo_u, hi_u, lo_v, hi_v = _extent(loops)  # bounding box
    du = {"left": -lo_u, "right": -hi_u}.get(justify, 0.0)  # axis on the left or right face
    dv = {"top": -hi_v, "bottom": -lo_v}.get(justify, 0.0)  # axis on the top or bottom face
    if justify not in ("center", "top", "bottom", "left", "right"):  # unknown
        raise FeatureError(f"Unknown justification '{justify}' (center, top, bottom, left, right).")  # message
    if du or dv:  # move
        loops = [("circle", lp[1] + du, lp[2] + dv, lp[3]) if lp[0] == "circle" else [(p[0] + du, p[1] + dv) + tuple(p[2:]) for p in lp] for lp in loops]  # shifted
    return loops  # loops


def _corner_data(lp: Loop):  # per vertex: (vertex, tangent point on the way in, tangent point on the way out, arc midpoint, tangent length, turning angle, convex) for a rounded polygon
    n = len(lp)  # vertices
    area2 = sum(lp[i][0] * lp[(i + 1) % n][1] - lp[(i + 1) % n][0] * lp[i][1] for i in range(n))  # twice the signed area
    out = []  # records
    for i, p in enumerate(lp):  # each vertex
        r = p[2] if len(p) > 2 else 0.0  # radius here
        v, prev, nxt = (p[0], p[1]), lp[i - 1], lp[(i + 1) % n]  # vertex and neighbours
        if r <= 0:  # sharp
            out.append((v, v, v, None, 0.0, 0.0, True))  # no arc
            continue  # next
        ax, ay = prev[0] - v[0], prev[1] - v[1]  # towards the previous vertex
        bx, by = nxt[0] - v[0], nxt[1] - v[1]  # towards the next vertex
        la, lb = math.hypot(ax, ay), math.hypot(bx, by)  # edge lengths
        ax, ay, bx, by = ax / la, ay / la, bx / lb, by / lb  # unit vectors
        h = 0.5 * math.acos(max(-1.0, min(1.0, ax * bx + ay * by)))  # half the angle between the two edges
        dt = r / math.tan(h)  # tangent length
        if dt > min(la, lb) + 1e-9:  # the arc does not fit on the edge
            raise FeatureError(f"Corner radius {r:g} mm does not fit on the edges of the profile.")  # message
        wx, wy = ax + bx, ay + by  # bisector
        wn = math.hypot(wx, wy)  # length
        wx, wy = wx / wn, wy / wn  # unit
        cx, cy = v[0] + wx * r / math.sin(h), v[1] + wy * r / math.sin(h)  # arc centre
        cross = (v[0] - prev[0]) * (nxt[1] - v[1]) - (v[1] - prev[1]) * (nxt[0] - v[0])  # turn direction
        out.append((v, (v[0] + ax * dt, v[1] + ay * dt), (v[0] + bx * dt, v[1] + by * dt), (cx - wx * r, cy - wy * r), dt, math.pi - 2 * h, cross * area2 > 0))  # record
    return out  # list


def _extent(loops: list[Loop]) -> tuple[float, float, float, float]:  # u0, u1, v0, v1 of the outer loop (corner arcs lie inside the sharp polygon, so its vertices give the box)
    lp = loops[0]  # outer
    if lp[0] == "circle":  # round
        return (lp[1] - lp[3], lp[1] + lp[3], lp[2] - lp[3], lp[2] + lp[3])  # box
    us, vs = [p[0] for p in lp], [p[1] for p in lp]  # coordinates
    return (min(us), max(us), min(vs), max(vs))  # box


def _loop_area(lp: Loop) -> float:  # positive area of one loop, exact with the corner arcs
    if lp[0] == "circle":  # circle
        return math.pi * lp[3] ** 2  # pi r^2
    pts = [(p[0], p[1]) for p in lp]  # sharp polygon
    s = 0.0  # shoelace
    for (u0, v0), (u1, v1) in zip(pts, pts[1:] + pts[:1]):  # edges
        s += u0 * v1 - u1 * v0  # term
    area = abs(s) / 2  # sharp area
    for p, (_v, _a, _b, _m, _dt, alpha, convex) in zip(lp, _corner_data(lp)):  # corner spandrels
        r = p[2] if len(p) > 2 else 0.0  # radius
        if r > 0:  # rounded
            sp = r * r * (math.tan(alpha / 2) - alpha / 2)  # area between the sharp corner and the arc
            area += -sp if convex else sp  # a rounded outside corner removes it, a filled inside corner adds it
    return area  # area


def _loop_perimeter(lp: Loop) -> float:  # length of one loop, exact with the corner arcs
    if lp[0] == "circle":  # circle
        return 2 * math.pi * lp[3]  # circumference
    pts = [(p[0], p[1]) for p in lp]  # sharp polygon
    total = sum(math.dist(a, b) for a, b in zip(pts, pts[1:] + pts[:1]))  # edges
    for p, (_v, _a, _b, _m, dt, alpha, _c) in zip(lp, _corner_data(lp)):  # corners
        if (p[2] if len(p) > 2 else 0.0) > 0:  # rounded
            total += p[2] * alpha - 2 * dt  # arc replaces the two tangent lengths
    return total  # length


def profile_area(name: str) -> float:  # cross-section area in mm^2 (outer minus holes)
    loops = profile_loops(name)  # loops
    return _loop_area(loops[0]) - sum(_loop_area(h) for h in loops[1:])  # area


def profile_mass_per_m(name: str, density: float = STEEL_DENSITY) -> float:  # kg per metre of this (sharp-cornered) section
    return profile_area(name) * 1e-6 * density  # mm^2 -> m^2 times kg/m^3


def profile_radius(name: str) -> float:  # largest distance from the axis to a corner (used to size mitre extensions)
    lp = profile_loops(name)[0]  # outer
    if lp[0] == "circle":  # round
        return lp[3]  # radius
    return max(math.hypot(p[0], p[1]) for p in lp)  # corner distance (sharp polygon vertex: a safe upper bound)


# ---- records ------------------------------------------------------------------------
@dataclass  # plain record
class Member:  # one straight structural member between two points
    name: str  # shown in the tree
    profile: str  # library name
    p0: Vec  # axis start, world mm
    p1: Vec  # axis end, world mm
    roll: float = 0.0  # degrees about the axis
    justify: str = "center"  # which part of the profile lies on the axis
    material: str = "Mild steel S235"  # key of MATERIALS
    ext0: float = 0.0  # extra length past the start (trim/extend result), mm
    ext1: float = 0.0  # extra length past the end, mm

    @property
    def length(self) -> float:  # axis length between the two points
        return math.dist(self.p0, self.p1)  # mm

    @property
    def axis(self) -> Vec:  # unit direction p0 -> p1
        return _unit(_sub(self.p1, self.p0))  # unit


@dataclass  # plain record
class EndCap:  # flat plate closing the end of a member
    member: str  # member name
    end: int  # 0 = start, 1 = end
    thickness: float  # mm


@dataclass  # plain record
class Gusset:  # triangular plate across the corner of two members
    member_a: str  # first member
    member_b: str  # second member
    leg_a: float  # mm along member a from the corner
    leg_b: float  # mm along member b from the corner
    thickness: float  # mm


@dataclass  # plain record
class Weld:  # fillet weld annotation between two members
    member_a: str  # first member
    member_b: str  # second member
    size: float  # leg length of the fillet, mm
    length: float  # run length, mm
    both_sides: bool = False  # welded on both sides of the joint
    side: str = "all"  # where the drawn bead runs: all (round the contact outline), top, bottom, left or right of the trimmed member

    def metal_volume(self) -> float:  # mm^3 of weld metal: a 90 degree fillet is a right triangle of legs s
        return 0.5 * self.size ** 2 * self.length * (2 if self.both_sides else 1)  # triangle area times length


@dataclass  # plain record
class Bend:  # a curved member: the profile swept along a circular arc of the centre line, joined tangentially to the straight members before and after it
    name: str  # shown in the tree
    profile: str  # library name
    start: Vec  # axis point where the arc starts (world mm)
    tangent: Vec  # unit direction of travel at the start
    turn: Vec  # unit direction of travel at the end (the arc turns from `tangent` towards `turn`)
    radius: float  # centre-line radius, mm
    roll: float = 0.0  # degrees about the axis, as for a Member
    justify: str = "center"  # which part of the profile lies on the axis
    material: str = "Mild steel S235"  # key of MATERIALS

    @property
    def angle(self) -> float:  # turning angle in radians
        return math.acos(max(-1.0, min(1.0, _dot(self.tangent, self.turn))))  # between the two directions

    @property
    def length(self) -> float:  # centre-line arc length, mm
        return self.radius * self.angle  # r * phi

    @property
    def normal(self) -> Vec:  # rotation axis of the arc (right-hand rule turns `tangent` into `turn`)
        return _unit(_cross(self.tangent, self.turn))  # unit

    @property
    def centre(self) -> Vec:  # centre of the arc
        return _add(self.start, _mul(_unit(_cross(self.normal, self.tangent)), self.radius))  # towards the turn

    @property
    def end(self) -> Vec:  # axis point where the arc ends
        return _add(self.start, _add(_mul(self.tangent, self.radius * math.sin(self.angle)), _mul(_unit(_cross(self.normal, self.tangent)), self.radius * (1 - math.cos(self.angle)))))  # start + R sin(phi) t + R (1 - cos phi) n x t


@dataclass  # plain record
class Weldment:  # the saved structure
    members: list[Member] = field(default_factory=list)  # straight members
    caps: list[EndCap] = field(default_factory=list)  # end caps
    gussets: list[Gusset] = field(default_factory=list)  # gusset plates
    welds: list[Weld] = field(default_factory=list)  # weld annotations
    corner: str = "mitre"  # "mitre" or "butt" (first member runs through)
    bends: list[Bend] = field(default_factory=list)  # curved members
    priority: list[str] = field(default_factory=list)  # member names in the order they run through where three or more meet at a point (first = untouched, each later one is trimmed by all earlier ones); members not listed follow in creation order

    def member(self, name: str) -> Member:  # find by name
        for m in self.members:  # search
            if m.name == name:  # found
                return m  # it
        raise FeatureError(f"There is no member called '{name}'.")  # message

    def to_dict(self) -> dict:  # for saving
        return {"corner": self.corner, "members": [asdict(m) for m in self.members], "caps": [asdict(c) for c in self.caps], "gussets": [asdict(g) for g in self.gussets], "welds": [asdict(w) for w in self.welds], "bends": [asdict(b) for b in self.bends], "priority": list(self.priority)}  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "Weldment":  # from saved data
        def vec(v):  # list -> tuple
            return (float(v[0]), float(v[1]), float(v[2]))  # tuple
        members = [Member(**{**m, "p0": vec(m["p0"]), "p1": vec(m["p1"])}) for m in d.get("members", [])]  # members
        bends = [Bend(**{**b, "start": vec(b["start"]), "tangent": vec(b["tangent"]), "turn": vec(b["turn"])}) for b in d.get("bends", [])]  # curved members
        return cls(members, [EndCap(**c) for c in d.get("caps", [])], [Gusset(**g) for g in d.get("gussets", [])], [Weld(**w) for w in d.get("welds", [])], d.get("corner", "mitre"), bends, list(d.get("priority", [])))  # rebuild

    def next_name(self) -> str:  # unused member name
        n = len(self.members) + 1  # candidate
        names = {m.name for m in self.members}  # taken (bends are called Bend1, Bend2, ...)
        while f"Member{n}" in names:  # skip taken
            n += 1  # next
        return f"Member{n}"  # free name


def save(path: Path, wm: Weldment | None) -> None:  # write cad/weldment.json (or delete it for None / empty)
    if wm is None or not (wm.members or wm.bends):  # nothing to keep
        if path.exists():  # remove old file
            path.unlink()  # delete
        return  # done
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps(wm.to_dict(), indent=1), encoding="utf-8")  # file


def load(path: Path) -> Weldment | None:  # read it back, None when there is no file
    if not path.exists():  # none
        return None  # nothing
    return Weldment.from_dict(json.loads(path.read_text(encoding="utf-8")))  # parse


# ---- members from sketches and paths ------------------------------------------------
def members_from_points(wm: Weldment, points: list[Vec], profile: str, roll: float = 0.0, justify: str = "center", material: str = "Mild steel S235", bend_radius: float = 0.0) -> list[Member]:  # one member per segment of a 3D polyline; with bend_radius > 0 every inner corner becomes a circular arc (a Bend) of that centre-line radius, tangent to the two straight members
    if len(points) < 2:  # need a segment
        raise FeatureError("A path needs at least two points.")  # message
    if bend_radius > 0:  # bent path
        return _members_with_bends(wm, points, profile, roll, justify, material, bend_radius)  # arcs at the corners
    out = []  # new members
    for a, b in zip(points, points[1:]):  # each segment
        if math.dist(a, b) < TOL:  # degenerate
            raise FeatureError("A path segment is shorter than 0.05 mm.")  # message
        m = Member(wm.next_name(), profile, tuple(map(float, a)), tuple(map(float, b)), roll, justify, material)  # member
        profile_loops(profile, justify)  # validates the names
        wm.members.append(m)  # keep
        out.append(m)  # remember
    return out  # new members


def _members_with_bends(wm: Weldment, points: list[Vec], profile: str, roll: float, justify: str, material: str, radius: float) -> list[Member]:  # straight members shortened by the tangent length R tan(phi/2) at each corner, with a Bend between them
    profile_loops(profile, justify)  # validates the names
    pts = [tuple(map(float, p)) for p in points]  # clean
    dirs = []  # unit direction of every segment
    for a, b in zip(pts, pts[1:]):  # each segment
        if math.dist(a, b) < TOL:  # degenerate
            raise FeatureError("A path segment is shorter than 0.05 mm.")  # message
        dirs.append(_unit(_sub(b, a)))  # direction
    half = max(abs(v) for v in _extent(profile_loops(profile, justify)))  # largest distance of the section box from the axis
    tangent_len = []  # tangent length at each interior corner
    for i in range(1, len(pts) - 1):  # corners
        phi = math.acos(max(-1.0, min(1.0, _dot(dirs[i - 1], dirs[i]))))  # turning angle
        if phi < math.radians(0.5):  # straight on
            tangent_len.append(0.0)  # no bend needed
            continue  # next
        if phi > math.radians(179.0):  # doubling back
            raise FeatureError("The path turns back on itself at a corner; a bend cannot be drawn there.")  # message
        if radius <= half:  # the inside of the bend would fold over itself
            raise FeatureError(f"The bend radius {radius:g} mm is not larger than the section's reach from its axis ({half:g} mm); use a bigger radius.")  # message
        tangent_len.append(radius * math.tan(phi / 2))  # distance from the corner to the tangent points
    out = []  # new members
    for i, (a, b) in enumerate(zip(pts, pts[1:])):  # each straight run
        t_in = tangent_len[i - 1] if i > 0 else 0.0  # cut back at the start
        t_out = tangent_len[i] if i < len(tangent_len) else 0.0  # cut back at the end
        if math.dist(a, b) - t_in - t_out < TOL:  # nothing left
            raise FeatureError(f"Segment {i + 1} is too short ({math.dist(a, b):.1f} mm) for the bend radius {radius:g} mm at its ends (needs more than {t_in + t_out:.1f} mm).")  # message
        p0, p1 = _add(a, _mul(dirs[i], t_in)), _sub(b, _mul(dirs[i], t_out))  # shortened run
        m = Member(wm.next_name(), profile, p0, p1, roll, justify, material)  # member
        wm.members.append(m)  # keep
        out.append(m)  # remember
        if i < len(tangent_len) and tangent_len[i] > 0:  # a bend follows
            bend = Bend(f"Bend{len(wm.bends) + 1}", profile, p1, dirs[i], dirs[i + 1], float(radius), roll, justify, material)  # arc
            wm.bends.append(bend)  # keep
    return out  # new straight members


def lines_of_sketch(sketch) -> list[tuple[Vec, Vec]]:  # every sketch line and rectangle side as a pair of world points
    plane = sketch.placement()  # frame
    out = []  # segments
    for e in sketch.entities:  # each entity
        if e.kind == "line":  # line
            out.append((plane.to_world(e.a, e.b), plane.to_world(e.c, e.d)))  # segment
        elif e.kind == "rect":  # four sides
            c = [(e.a, e.b), (e.a + e.c, e.b), (e.a + e.c, e.b + e.d), (e.a, e.b + e.d)]  # corners
            out += [(plane.to_world(*p), plane.to_world(*q)) for p, q in zip(c, c[1:] + c[:1])]  # sides
    if not out:  # nothing
        raise FeatureError("The sketch has no lines or rectangles to follow.")  # message
    return out  # segments


def members_from_sketch(wm: Weldment, sketch, profile: str, roll: float = 0.0, justify: str = "center", material: str = "Mild steel S235") -> list[Member]:  # one member per sketch line
    out = []  # new members
    for a, b in lines_of_sketch(sketch):  # each line
        out += members_from_points(wm, [a, b], profile, roll, justify, material)  # member
    return out  # members


# ---- geometry -----------------------------------------------------------------------
def frame(m: Member) -> tuple[Vec, Vec, Vec, Vec]:  # (origin, X, Y, Z) of the member: Z along the axis, Y = the profile's up (world Z projected), then rolled
    z = m.axis  # along the axis
    up = (0.0, 0.0, 1.0) if abs(z[2]) < 0.999 else (0.0, 1.0, 0.0)  # reference up
    x = _unit(_cross(up, z))  # sideways
    y = _cross(z, x)  # up
    if m.roll:  # turn about the axis
        c, s = math.cos(math.radians(m.roll)), math.sin(math.radians(m.roll))  # trig
        x, y = _add(_mul(x, c), _mul(y, s)), _add(_mul(x, -s), _mul(y, c))  # rotated pair
    return (m.p0, x, y, z)  # frame


def _loop_wire(lp: Loop):  # OpenCASCADE wire of one loop in the XY plane
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire  # builders
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt  # geometry
    if lp[0] == "circle":  # round
        edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(lp[1], lp[2], 0), gp_Dir(0, 0, 1)), lp[3])).Edge()  # circle
        return BRepBuilderAPI_MakeWire(edge).Wire()  # wire
    if all((p[2] if len(p) > 2 else 0.0) <= 0 for p in lp):  # all sharp: a polygon
        poly = BRepBuilderAPI_MakePolygon()  # polygon
        for p in lp:  # each corner
            poly.Add(gp_Pnt(p[0], p[1], 0))  # add
        poly.Close()  # close it
        return poly.Wire()  # wire
    from OCP.GC import GC_MakeArcOfCircle  # arc through three points
    data = _corner_data(lp)  # tangent points
    mw = BRepBuilderAPI_MakeWire()  # wire
    n = len(lp)  # corners
    for i in range(n):  # the arc at each corner, then the line to the next corner
        _v, tin, tout, mid, _dt, _al, _cv = data[i]  # corner
        if mid is not None:  # rounded
            arc = GC_MakeArcOfCircle(gp_Pnt(tin[0], tin[1], 0), gp_Pnt(mid[0], mid[1], 0), gp_Pnt(tout[0], tout[1], 0)).Value()  # arc
            mw.Add(BRepBuilderAPI_MakeEdge(arc).Edge())  # add
        nxt = data[(i + 1) % n][1]  # start of the next corner's arc
        if math.dist(tout, nxt) > 1e-9:  # a straight piece
            mw.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(tout[0], tout[1], 0), gp_Pnt(nxt[0], nxt[1], 0)).Edge())  # add
    return mw.Wire()  # wire


def _section_face(loops: list[Loop], outer_only: bool = False):  # planar face with holes in z = 0
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # builder
    maker = BRepBuilderAPI_MakeFace(_loop_wire(loops[0]), True)  # outer boundary
    if not outer_only:  # holes
        for hole in loops[1:]:  # each
            maker.Add(_cast("Wire", _loop_wire(hole).Reversed()))  # inner wire runs the other way
    return maker.Face()  # face


def _prism(face, z0: float, z1: float):  # face extruded from z0 to z1 along +Z
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # builder
    from OCP.gp import gp_Vec  # vector
    moved = _move_z(face, z0)  # start height
    return BRepPrimAPI_MakePrism(moved, gp_Vec(0, 0, z1 - z0)).Shape()  # solid


def _move_z(shape, dz: float):  # copy moved along z
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Trsf, gp_Vec  # geometry
    t = gp_Trsf()  # transform
    t.SetTranslation(gp_Vec(0, 0, dz))  # move
    return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy


def to_world(shape, origin: Vec, x: Vec, z: Vec):  # move a shape built in a local frame (Z along z, X along x) into the world
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetTransformation(gp_Ax3(gp_Pnt(*origin), gp_Dir(*z), gp_Dir(*x)))  # world -> local
    return BRepBuilderAPI_Transform(shape, t.Inverted(), True).Shape()  # local -> world


def member_solid(m: Member, ext0: float | None = None, ext1: float | None = None, envelope: bool = False):  # the straight prism of a member; envelope=True fills the hollow (used as a cutting tool)
    e0 = m.ext0 if ext0 is None else ext0  # start extension
    e1 = m.ext1 if ext1 is None else ext1  # end extension
    if m.length + e0 + e1 < TOL:  # nothing left
        raise FeatureError(f"{m.name}: the member is shorter than 0.05 mm.")  # message
    face = _section_face(profile_loops(m.profile, m.justify), outer_only=envelope)  # section
    solid = _prism(face, -e0, m.length + e1)  # along the axis
    o, x, _y, z = frame(m)  # frame
    return to_world(solid, o, x, z)  # in place


def _halfspace(point: Vec, normal: Vec, size: float):  # a big box occupying the side of the plane the normal points to
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # box
    box = BRepPrimAPI_MakeBox(2 * size, 2 * size, size).Shape()  # z in [0, size]
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Trsf, gp_Vec  # geometry
    t = gp_Trsf()  # transform
    t.SetTranslation(gp_Vec(-size, -size, 0))  # centre it
    box = BRepBuilderAPI_Transform(box, t, True).Shape()  # centred
    n = _unit(normal)  # unit
    ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)  # any perpendicular
    return to_world(box, point, _unit(_cross(ref, n)), n)  # in place


def _vertices(shape) -> list[Vec]:  # distinct vertex positions
    from OCP.BRep import BRep_Tool  # point access
    from OCP.TopAbs import TopAbs_VERTEX  # kind
    out = []  # points
    for v in _unique(shape, TopAbs_VERTEX, "Vertex"):  # each
        p = _s(BRep_Tool, "Pnt")(v)  # point
        out.append((p.X(), p.Y(), p.Z()))  # tuple
    return out  # list


# ---- joints -------------------------------------------------------------------------
@dataclass  # plain record
class Joint:  # how two members meet
    kind: str  # "mitre", "butt" or "tee"
    a: str  # member that is trimmed (or first of a mitre)
    end_a: int  # its end (0 or 1), -1 for an end that touches the middle of the other member
    b: str  # the other member
    end_b: int  # its end, -1 for a member that is touched in the middle
    point: Vec  # where the axes meet
    angle: float  # degrees between the two arms


def _end_point(m: Member, end: int) -> Vec:  # axis end point
    return m.p1 if end else m.p0  # point


def _arm(m: Member, end: int) -> Vec:  # unit vector from this end along the member (away from the joint)
    return _mul(m.axis, -1.0) if end else m.axis  # direction


def find_joints(wm: Weldment) -> list[Joint]:  # corners (end meets end) and tees (end meets the middle of another member)
    out: list[Joint] = []  # joints
    used: set[tuple[str, int]] = set()  # member ends already in a corner
    ms = wm.members  # shorthand
    clusters: list[list[tuple[Member, int]]] = []  # ends at the same point
    for m in ms:  # each member
        for e in (0, 1):  # each end
            p = _end_point(m, e)  # point
            for cl in clusters:  # existing cluster at this point
                if math.dist(_end_point(*cl[0]), p) < TOL:  # same point
                    cl.append((m, e))  # join
                    break  # placed
            else:
                clusters.append([(m, e)])  # new cluster
    for cl in clusters:  # corners
        if len(cl) < 2:  # lone end
            continue  # maybe a tee
        rank = {n: i for i, n in enumerate(wm.priority)}  # explicit order of running through
        cl = sorted(cl, key=lambda me: rank.get(me[0].name, len(rank)))  # listed members first (stable: the rest keep creation order)
        (ma, ea), (mb, eb) = cl[0], cl[1]  # first two
        ang = math.degrees(math.acos(max(-1.0, min(1.0, _dot(_arm(ma, ea), _arm(mb, eb))))))  # angle between the arms
        if len(cl) == 2 and wm.corner == "mitre" and 10.0 < ang < 170.0:  # clean two-member corner
            out.append(Joint("mitre", ma.name, ea, mb.name, eb, _end_point(ma, ea), ang))  # mitre
            used.update({(ma.name, ea), (mb.name, eb)})  # taken
        elif 10.0 < ang < 170.0 or len(cl) > 2:  # butt: every later member is trimmed by ALL the members before it, so no material is counted twice
            for i, (mx, ex) in enumerate(cl[1:], start=1):  # each later member
                for my, ey in cl[:i]:  # every member that runs through before it
                    pair = math.degrees(math.acos(max(-1.0, min(1.0, _dot(_arm(my, ey), _arm(mx, ex))))))  # angle between the two arms
                    if 10.0 < pair < 170.0:  # (members in line or on top of each other need no trim)
                        out.append(Joint("butt", mx.name, ex, my.name, ey, _end_point(my, ey), pair))  # trimmed by this one
                used.add((mx.name, ex))  # taken
    for m in ms:  # tees
        for e in (0, 1):  # each end
            if (m.name, e) in used:  # already part of a corner
                continue  # skip
            p = _end_point(m, e)  # end point
            for other in ms:  # touching the middle of another member?
                if other is m:  # itself
                    continue  # skip
                t = _dot(_sub(p, other.p0), other.axis)  # position along the other axis
                off = _norm(_sub(_sub(p, other.p0), _mul(other.axis, t)))  # distance from its axis
                if off < TOL and TOL < t < other.length - TOL:  # inside its length
                    ang = math.degrees(math.acos(max(-1.0, min(1.0, abs(_dot(m.axis, other.axis))))))  # angle between axes
                    out.append(Joint("tee", m.name, e, other.name, -1, p, ang))  # tee
                    break  # one is enough
    return out  # joints


def _section_points(m: Member) -> list[tuple[float, float]]:  # points of the outer outline of the section in the member's (u, v) frame: sharp corners, and the two tangent points and the middle of every corner arc
    lp = profile_loops(m.profile, m.justify)[0]  # outer loop
    if lp[0] == "circle":  # round
        return [(lp[1] + lp[3] * math.cos(a * math.pi / 12), lp[2] + lp[3] * math.sin(a * math.pi / 12)) for a in range(24)]  # 24 points
    pts = []  # result
    for p, (v, tin, tout, mid, _dt, _al, _cv) in zip(lp, _corner_data(lp)):  # each corner
        pts += [v] if mid is None else [tin, mid, tout]  # sharp or rounded
    return pts  # list


def _side_extents(m: Member, q: Vec) -> tuple[float, float]:  # how far the section reaches from the axis along the unit direction q (square to the axis) and against it, mm
    _o, x, y, _z = frame(m)  # member frame
    qx, qy = _dot(q, x), _dot(q, y)  # q in section coordinates
    vals = [u * qx + v * qy for u, v in _section_points(m)]  # reach of every outline point
    return max(vals), -min(vals)  # along q, against q


def mitre_plane(a: Member, end_a: int, b: Member, end_b: int, point: Vec) -> tuple[Vec, Vec]:  # (point on the plane, unit normal pointing to a's side) of the cut that makes two mitred members meet flush even when their widths differ: the plane goes through the corner where the two OUTER faces meet and the corner where the two INNER faces meet (both in the bend plane)
    ua, ub = _arm(a, end_a), _arm(b, end_b)  # arms away from the joint
    nb = _cross(ua, ub)  # bend plane normal
    if _norm(nb) < 1e-9:  # straight or doubled back: no bend plane
        n = _unit(_sub(ua, ub))  # fall back on the bisector
        return point, n  # plane through the corner
    nb = _unit(nb)  # unit
    pa = _unit(_cross(nb, ua))  # in-plane normal of a
    if _dot(pa, _add(ua, ub)) > 0:  # make it point to the outside of the bend
        pa = _mul(pa, -1.0)  # flip
    pb = _unit(_cross(nb, ub))  # in-plane normal of b
    if _dot(pb, _add(ua, ub)) > 0:  # outside as well
        pb = _mul(pb, -1.0)  # flip
    eo_a, ei_a = _side_extents(a, pa)  # reach of a to the outside and the inside
    eo_b, ei_b = _side_extents(b, pb)  # same for b

    def corner(sa: float, sb: float) -> Vec:  # where the offset line of a (distance sa along pa) meets that of b (sb along pb)
        den = _dot(ub, pa)  # coordinates in the basis (ua, pa)
        s = (sa - sb * _dot(pb, pa)) / den  # position along b
        t = sb * _dot(pb, ua) + s * _dot(ub, ua)  # position along a
        return _add(point, _add(_mul(pa, sa), _mul(ua, t)))  # point
    outer, inner = corner(eo_a, eo_b), corner(-ei_a, -ei_b)  # the two corners
    if math.dist(outer, inner) < 1e-9:  # degenerate
        return point, _unit(_sub(ua, ub))  # bisector
    n = _unit(_cross(nb, _sub(inner, outer)))  # plane normal
    if _dot(n, ua) < 0:  # a must be on the positive side
        n = _mul(n, -1.0)  # flip
    return outer, n  # plane


def trim_extend(wm: Weldment, member: str, end: int, target: str) -> float:  # move one end of a member along its own axis until it reaches the axis of the target member; returns the movement (positive = extended, negative = trimmed), mm
    m, tg = wm.member(member), wm.member(target)  # members
    d1, d2 = m.axis, tg.axis  # directions
    w = _sub(m.p0, tg.p0)  # between start points
    a, b, c = _dot(d1, d1), _dot(d1, d2), _dot(d2, d2)  # line terms
    d, e = _dot(d1, w), _dot(d2, w)  # more terms
    den = a * c - b * b  # zero when parallel
    if abs(den) < 1e-9:  # parallel axes never meet
        raise FeatureError(f"{member} and {target} are parallel, so one cannot be extended to the other.")  # message
    s = (b * e - c * d) / den  # parameter on member (mm from p0)
    t = (a * e - b * d) / den  # parameter on target (mm from tg.p0)
    gap = _norm(_sub(_add(m.p0, _mul(d1, s)), _add(tg.p0, _mul(d2, t))))  # distance between the axes
    if gap > 0.5:  # skew lines
        raise FeatureError(f"The axes of {member} and {target} do not meet (they pass {gap:.2f} mm apart); sketch them in one plane.")  # message
    old = m.length if end else 0.0  # parameter of the current end
    move = s - old  # signed movement along the axis
    if end:  # move the end point
        m.p1 = _add(m.p0, _mul(d1, s))  # new end
    else:  # move the start
        m.p0 = _add(m.p0, _mul(d1, s))  # new start (axis direction stays the same only if s < length)
    if m.length < TOL:  # collapsed
        raise FeatureError(f"{member} would shrink to nothing.")  # message
    return move if end else -move  # positive = longer


# ---- build --------------------------------------------------------------------------
@dataclass  # plain record
class BuiltMember:  # result for one member
    member: Member  # input
    shape: object  # solid after trimming
    volume: float  # mm^3
    length: float  # long-point length along the axis, mm
    short: float  # short-point length, mm
    cut0: float  # cut angle at the start from square, degrees
    cut1: float  # cut angle at the end from square, degrees
    notes: list[str] = field(default_factory=list)  # joint descriptions
    cope0: float = 0.0  # depth of the coped (saddle or angled) end at the start, mm: long point to short point along the axis
    cope1: float = 0.0  # same at the end


@dataclass  # plain record
class BuiltBend:  # result for one curved member
    bend: Bend  # input
    shape: object  # solid
    volume: float  # mm^3
    length: float  # centre-line arc length, mm


@dataclass  # plain record
class BuiltWeldment:  # everything built
    members: dict[str, BuiltMember]  # by name
    caps: list  # (EndCap, shape)
    gussets: list  # (Gusset, shape)
    joints: list[Joint]  # found joints
    shape: object  # all parts fused as a compound (not welded into one solid)
    warnings: list[str] = field(default_factory=list)  # advice
    welds: list = field(default_factory=list)  # BuiltWeld records, one per weld
    bends: list = field(default_factory=list)  # BuiltBend records, one per curved member


def _compound(shapes: list):  # shapes in one compound
    from OCP.BRep import BRep_Builder  # builder
    from OCP.TopoDS import TopoDS_Compound  # compound
    comp = TopoDS_Compound()  # empty
    b = BRep_Builder()  # builder
    b.MakeCompound(comp)  # init
    for s in shapes:  # add each
        b.Add(comp, s)  # add
    return comp  # compound


def _axis_extent(shape, m: Member) -> tuple[float, float]:  # lowest and highest vertex position along the member axis, measured from p0
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from .features import _edges  # helper
    pts = [_dot(_sub(v, m.p0), m.axis) for v in _vertices(shape)]  # projections of the corners
    for e in _edges(shape):  # a coped end has its long point in the middle of a curved edge, not at a corner
        c = BRepAdaptor_Curve(e)  # curve
        u0, u1 = c.FirstParameter(), c.LastParameter()  # range
        for k in range(1, 40):  # interior points
            q = c.Value(u0 + (u1 - u0) * k / 40)  # point
            pts.append(_dot(_sub((q.X(), q.Y(), q.Z()), m.p0), m.axis))  # projection
    return (min(pts), max(pts))  # extent


def build(wm: Weldment) -> BuiltWeldment:  # solid for every member with trimming applied, plus caps and gussets
    joints = find_joints(wm)  # corners and tees
    ext = {m.name: [m.ext0, m.ext1] for m in wm.members}  # extension at each end
    reach = {}  # extra length needed so a mitre has material
    for j in joints:  # mitres need the members to run past the corner point
        if j.kind == "mitre":  # corner
            for name, e in ((j.a, j.end_a), (j.b, j.end_b)):  # both members
                m = wm.member(name)  # member
                other = wm.member(j.b if name == j.a else j.a)  # the member it meets
                r = max(profile_radius(m.profile) + _justify_shift(m), profile_radius(other.profile) + _justify_shift(other))  # the wider of the two decides how far the plane is from the corner point
                ext[name][e] = max(ext[name][e], 2.0 * r / max(math.tan(math.radians(j.angle / 2)), 0.05) + 1.0)  # long enough to be cut flat
    shapes: dict[str, object] = {m.name: member_solid(m, ext[m.name][0], ext[m.name][1]) for m in wm.members}  # raw prisms
    notes: dict[str, list[str]] = {m.name: [] for m in wm.members}  # per member
    cut_normal: dict[tuple[str, int], Vec] = {}  # mitre plane normal per end
    cope: dict[tuple[str, int], float] = {}  # cope depth per trimmed end
    warnings: list[str] = []  # advice
    big = max([m.length for m in wm.members] + [100.0]) * 2 + 1000.0  # size of cutting boxes
    for j in joints:  # apply each joint
        a, b = wm.member(j.a), wm.member(j.b)  # members
        if j.kind == "mitre":  # both trimmed by the bisector plane
            plane_pt, n = mitre_plane(a, j.end_a, b, j.end_b, j.point)  # flush plane for the real widths; n points to a's side
            shapes[j.a] = _cut(shapes[j.a], _halfspace(plane_pt, _mul(n, -1.0), big))  # a keeps its own side
            shapes[j.b] = _cut(shapes[j.b], _halfspace(plane_pt, n, big))  # b keeps the other
            cut_normal[(j.a, j.end_a)] = n  # for the cut angle
            cut_normal[(j.b, j.end_b)] = n  # same plane
            notes[j.a].append(f"mitre with {j.b} ({j.angle:.1f} deg between arms)")  # note
            notes[j.b].append(f"mitre with {j.a} ({j.angle:.1f} deg between arms)")  # note
        else:  # butt or tee: a is cut by the outside of b (its hollow does not matter)
            tool = member_solid(b, ext[j.b][0], ext[j.b][1], envelope=True)  # b filled
            shapes[j.a] = _cut(shapes[j.a], tool)  # trimmed
            depth = _cope_depth(shapes[j.a], a, j.end_a, tool)  # saddle or angle depth of the cut end
            cope[(j.a, j.end_a)] = max(cope.get((j.a, j.end_a), 0.0), depth)  # keep the biggest
            notes[j.a].append(f"{'tee' if j.kind == 'tee' else 'butt'} against {j.b}" + (f", end coped {depth:.2f} mm deep (long point to short point)" if depth > 0.01 else ""))  # note
    built: dict[str, BuiltMember] = {}  # results
    for m in wm.members:  # measure each
        shp = shapes[m.name]  # shape
        lo, hi = _axis_extent(shp, m)  # along the axis
        angs = []  # end angles
        for e in (0, 1):  # ends
            n = cut_normal.get((m.name, e))  # mitre plane
            angs.append(0.0 if n is None else math.degrees(math.acos(min(1.0, abs(_dot(n, m.axis))))))  # angle from square
        built[m.name] = BuiltMember(m, shp, volume(shp), hi - lo, 0.0, angs[0], angs[1], notes[m.name], cope.get((m.name, 0), 0.0), cope.get((m.name, 1), 0.0))  # record
        short_lo, short_hi = _short_extent(shp, m)  # shortest edge extent
        built[m.name].short = short_hi - short_lo  # short point length
    caps = []  # end caps
    for c in wm.caps:  # each
        caps.append((c, end_cap_solid(wm, c)))  # plate
        j_ends = {(j.a, j.end_a) for j in joints} | {(j.b, j.end_b) for j in joints if j.end_b >= 0}  # ends that are joined
        if (c.member, c.end) in j_ends:  # a cap on a joint makes no sense
            warnings.append(f"End cap on {c.member} end {c.end + 1}: that end is joined to another member; the cap overlaps it.")  # advice
    gus = [(g, gusset_solid(wm, g, shapes)) for g in wm.gussets]  # gussets
    bends = [BuiltBend(bd, (bs := bend_solid(bd)), volume(bs), bd.length) for bd in wm.bends]  # curved members
    bws = [build_weld(wm, w, shapes, joints) for w in wm.welds]  # weld beads
    for bw in bws:  # beads that could not be drawn
        if bw.shape is None:  # annotation only
            warnings.append(f"Weld {bw.weld.member_a}/{bw.weld.member_b}: {bw.note}.")  # advice
    allshapes = [b.shape for b in built.values()] + [s for _c, s in caps] + [s for _g, s in gus] + [bw.shape for bw in bws if bw.shape is not None] + [bb.shape for bb in bends]  # everything
    return BuiltWeldment(built, caps, gus, joints, _compound(allshapes) if allshapes else None, warnings, bws, bends)  # result


def bend_solid(b: Bend):  # the section swept round the arc: the start section turned about the arc's axis through the centre by the turning angle (exact revolution)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol  # revolve
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt  # geometry
    if b.radius <= 0 or b.angle < 1e-6:  # nonsense
        raise FeatureError(f"{b.name}: a bend needs a radius above zero and a turning angle.")  # message
    probe = Member(b.name, b.profile, b.start, _add(b.start, b.tangent), b.roll, b.justify, b.material)  # a member along the start tangent gives the section frame
    reach = max(abs(v) for v in _extent(profile_loops(b.profile, b.justify)))  # how far the section box reaches from the axis
    if b.radius <= reach:  # the inside would fold over itself
        raise FeatureError(f"{b.name}: the bend radius {b.radius:g} mm is not larger than the section's reach from its axis ({reach:g} mm).")  # message
    o, x, _y, z = frame(probe)  # frame at the start
    face = to_world(_section_face(profile_loops(b.profile, b.justify)), o, x, z)  # section at the start of the arc
    c, n = b.centre, b.normal  # axis of the arc
    return BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(*c), gp_Dir(*n)), b.angle).Shape()  # swept round it


def _cope_depth(shape, m: Member, end: int, tool) -> float:  # axial distance between the long and short point of an end that was cut against another member (a saddle on a round tube, an angled cut), measured on sample points of the cut edges
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from .features import _edges  # helper
    s_vals = []  # axial positions of points on the other member's surface
    for e in _edges(shape):  # each edge
        c = BRepAdaptor_Curve(e)  # curve
        u0, u1 = c.FirstParameter(), c.LastParameter()  # range
        for k in range(41):  # points along it
            pt = c.Value(u0 + (u1 - u0) * k / 40)  # point
            q = (pt.X(), pt.Y(), pt.Z())  # tuple
            if _on_solid(tool, q):  # on the surface it was cut against
                s_vals.append(_dot(_sub(q, m.p0), m.axis))  # axial position
    return (max(s_vals) - min(s_vals)) if s_vals else 0.0  # long minus short


def _justify_shift(m: Member) -> float:  # how far the axis is from the centre of the section box (adds to the corner distance)
    lp = profile_loops(m.profile, m.justify)  # shifted
    u0, u1, v0, v1 = _extent(lp)  # box
    return math.hypot((u0 + u1) / 2, (v0 + v1) / 2)  # centre offset


def _short_extent(shape, m: Member) -> tuple[float, float]:  # the shortest length of the member measured along its axis (the short point of a mitre)
    # take the vertices of the end faces: for a mitre the short point is the vertex closest to the middle
    pts = sorted(_dot(_sub(v, m.p0), m.axis) for v in _vertices(shape))  # positions
    lo, hi = pts[0], pts[-1]  # long points
    # the near-end vertices form a cluster starting at lo, those of the mitre start at lo and rise to the short point
    tol = 1e-6  # numeric
    near = [p for p in pts if p < m.length / 2]  # start half
    far = [p for p in pts if p >= m.length / 2]  # end half
    return (max(near) if near and max(near) - lo > tol else lo, min(far) if far and hi - min(far) > tol else hi)  # short ends


def end_cap_solid(wm: Weldment, c: EndCap):  # plate the outline of the section, thickness t, lying just beyond the member end
    if c.thickness <= 0:  # nonsense
        raise FeatureError("End cap thickness must be greater than zero.")  # message
    m = wm.member(c.member)  # member
    face = _section_face(profile_loops(m.profile, m.justify), outer_only=True)  # full outline
    z0 = m.length + m.ext1 if c.end else -m.ext0 - c.thickness  # start of the plate along the axis
    solid = _prism(face, z0, z0 + c.thickness)  # plate
    o, x, _y, z = frame(m)  # frame
    return to_world(solid, o, x, z)  # in place


def gusset_solid(wm: Weldment, g: Gusset, shapes: dict | None = None):  # triangle plate with its corner at the point where the two members meet, resting on the outside of both
    if g.thickness <= 0 or g.leg_a <= 0 or g.leg_b <= 0:  # nonsense
        raise FeatureError("Gusset legs and thickness must be greater than zero.")  # message
    a, b = wm.member(g.member_a), wm.member(g.member_b)  # members
    corner = None  # shared point
    for ea in (0, 1):  # ends of a
        for eb in (0, 1):  # ends of b
            if math.dist(_end_point(a, ea), _end_point(b, eb)) < TOL:  # same point
                corner, ua, ub = _end_point(a, ea), _arm(a, ea), _arm(b, eb)  # point and arms
    if corner is None:  # no corner
        raise FeatureError(f"{g.member_a} and {g.member_b} do not meet at an end, so there is no corner for a gusset.")  # message
    n = _cross(ua, ub)  # plate normal
    if _norm(n) < 1e-6:  # collinear
        raise FeatureError("The two members are in line; a gusset needs a corner.")  # message
    n = _unit(n)  # unit
    half = 0.0  # how far the members reach out of the corner plane
    for m in (a, b):  # both
        for v in _vertices(member_solid(m)):  # corners of the section
            half = max(half, abs(_dot(_sub(v, corner), n)))  # distance from the plane
    centre = half + g.thickness / 2  # plate centre plane, resting on the outer faces
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.gp import gp_Pnt  # point
    p0 = _add(corner, _mul(n, centre - g.thickness / 2))  # plate underside at the corner
    p1, p2 = _add(p0, _mul(ua, g.leg_a)), _add(p0, _mul(ub, g.leg_b))  # leg ends
    poly = BRepBuilderAPI_MakePolygon()  # triangle
    for p in (p0, p1, p2):  # corners
        poly.Add(gp_Pnt(*p))  # add
    poly.Close()  # close
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()  # flat face
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrude
    from OCP.gp import gp_Vec  # vector
    return BRepPrimAPI_MakePrism(face, gp_Vec(*_mul(n, g.thickness))).Shape()  # plate


def bead_solid(p0: Vec, p1: Vec, dir_a: Vec, dir_b: Vec, size: float):  # fillet weld bead: a triangle with two legs of length `size` along the two plate faces (dir_a, dir_b, both square to the weld line), swept from p0 to p1
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrude
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    if size <= 0:  # nonsense
        raise FeatureError("Weld size must be greater than zero.")  # message
    ua, ub = _unit(dir_a), _unit(dir_b)  # directions
    poly = BRepBuilderAPI_MakePolygon()  # triangle
    for p in (p0, _add(p0, _mul(ua, size)), _add(p0, _mul(ub, size))):  # corner and the two toes
        poly.Add(gp_Pnt(*p))  # add
    poly.Close()  # close
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()  # triangle face
    return BRepPrimAPI_MakePrism(face, gp_Vec(*_sub(p1, p0))).Shape()  # bead


# ---- weld beads drawn as solids --------------------------------------------------------
@dataclass  # plain record
class BuiltWeld:  # one weld that was drawn as a solid
    weld: Weld  # input
    shape: object | None  # bead solid, None when it could only be an annotation
    length: float  # mm of bead actually drawn (centre line of the triangle's corner)
    volume: float  # mm^3 of weld metal (exact volume of the solid)
    mass: float  # kg
    note: str = ""  # why it is only an annotation, or how it was drawn


SIDES = ("all", "top", "bottom", "left", "right")  # which side of the trimmed member a bead runs along (member frame: top = +Y, right = +X)


def _on_solid(solid, p: Vec, tol: float = 1e-3) -> bool:  # point on the boundary of a solid
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # classifier
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_ON  # state
    return BRepClass3d_SolidClassifier(solid, gp_Pnt(*p), tol).State() == TopAbs_ON  # on it?


def _contact_face(shape, other_envelope):  # the planar face of a trimmed member that lies on the outside of the other member (None when there is none)
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.GeomAbs import GeomAbs_Plane  # type
    from .mold import _face_area_centre  # area and centre
    best = None  # (area, face)
    for f in _faces_of(shape):  # each face
        if BRepAdaptor_Surface(f).GetType() != GeomAbs_Plane:  # a curved cut (round tube saddle) is not drawn
            continue  # skip
        area, c = _face_area_centre(f)  # centre
        if _on_solid(other_envelope, c) and (best is None or area > best[0]):  # lies on the other member
            best = (area, f)  # keep the biggest
    return None if best is None else best[1]  # face


def _faces_of(shape) -> list:  # distinct faces
    from .features import _faces  # helper
    return _faces(shape)  # list


def _edge_ends(edge) -> tuple[Vec, Vec]:  # start and end point of a straight edge
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    c = BRepAdaptor_Curve(edge)  # curve
    a, b = c.Value(c.FirstParameter()), c.Value(c.LastParameter())  # points
    return (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())  # tuples


def _weld_legs(arm: Vec, tangent: Vec, outward_in_plane: Vec) -> tuple[Vec, Vec]:  # unit leg directions: along the member wall (away from the joint) and along the other member's face (away from the member)
    wall = _sub(arm, _mul(tangent, _dot(arm, tangent)))  # arm made square to the weld line
    return _unit(wall), _unit(outward_in_plane)  # legs


def build_weld(wm: Weldment, w: Weld, shapes: dict, joints: list[Joint]) -> BuiltWeld:  # draw one fillet weld; never raises for geometry that cannot be drawn: the weld then stays an annotation with a note
    from OCP.BRepAdaptor import BRepAdaptor_CompCurve, BRepAdaptor_Curve  # curves
    from OCP.BRepTools import BRepTools  # outer wire
    from OCP.GeomAbs import GeomAbs_Line  # type

    def annotation(why: str) -> BuiltWeld:  # fallback
        return BuiltWeld(w, None, w.length * (2 if w.both_sides else 1), w.metal_volume(), w.metal_volume() * 1e-9 * STEEL_DENSITY, why)  # counted by formula

    if w.size <= 0:  # nonsense
        raise FeatureError("The weld size must be greater than zero.")  # message
    if w.side not in SIDES:  # unknown
        raise FeatureError(f"Unknown weld side '{w.side}' (choose one of {', '.join(SIDES)}).")  # message
    joint = next((j for j in joints if {j.a, j.b} == {w.member_a, w.member_b} and j.kind in ("tee", "butt", "mitre")), None)  # the joint of the two
    if joint is None:  # the two members do not touch
        return annotation("the two members have no joint (end to end or end to side), so only the weld metal is counted")  # note
    if joint.kind == "mitre":  # V-groove, not a fillet
        return annotation("a mitre joint is welded with a groove weld, a fillet bead cannot be drawn on it; the weld metal is counted by the formula")  # note
    trimmed, other = wm.member(joint.a), wm.member(joint.b)  # a is the member that was cut
    env = member_solid(other, envelope=True)  # the outside of the other member
    face = _contact_face(shapes[joint.a], env)  # where they touch
    if face is None:  # a saddle or a gap
        return annotation("the contact is curved (round tube saddle) or open, a straight bead cannot follow it; the weld metal is counted by the formula")  # note
    outer = BRepTools.OuterWire_s(_cast("Face", face))  # boundary of the contact face
    from .mold import _face_area_centre  # centre
    _area, centre = _face_area_centre(face)  # centre of the contact face
    arm = _arm(trimmed, joint.end_a)  # from the joint into the trimmed member
    _o, fx, fy, _z = frame(trimmed)  # member frame
    if w.side == "all":  # a pipe along the whole outline
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # triangle
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell  # sweep
        from OCP.BRepBuilderAPI import BRepBuilderAPI_RightCorner  # corner style
        from OCP.gp import gp_Pnt  # point
        spine = BRepAdaptor_CompCurve(outer)  # the outline as one curve
        u0 = spine.FirstParameter()  # start
        p0 = spine.Value(u0)  # start point
        t = spine.DN(u0, 1)  # tangent
        t0 = _unit((t.X(), t.Y(), t.Z()))  # unit
        pt = (p0.X(), p0.Y(), p0.Z())  # tuple
        away = _sub(pt, centre)  # from the middle of the face outwards
        out = _sub(away, _mul(t0, _dot(away, t0)))  # square to the weld line, in the plane of the face (both lie in it)
        ua, ub = _weld_legs(arm, t0, out)  # legs
        poly = BRepBuilderAPI_MakePolygon()  # triangle profile
        for q in (pt, _add(pt, _mul(ua, w.size)), _add(pt, _mul(ub, w.size))):  # corner and toes
            poly.Add(gp_Pnt(*q))  # add
        poly.Close()  # close
        prof = poly.Wire()  # triangle outline
        ps = BRepOffsetAPI_MakePipeShell(outer)  # sweep along the outline
        ps.SetTransitionMode(BRepBuilderAPI_RightCorner)  # sharp outlines get mitred corners
        ps.Add(prof)  # profile
        ps.Build()  # run
        if not ps.IsDone() or not ps.MakeSolid():  # failed
            return annotation("the kernel could not sweep a bead round this outline; the weld metal is counted by the formula")  # note
        bead = ps.Shape()  # the bead
        vol = abs(volume(bead))  # exact
        if vol < 1e-6:  # empty
            return annotation("the swept bead is empty; the weld metal is counted by the formula")  # note
        length = _loop_perimeter(profile_loops(trimmed.profile, trimmed.justify)[0])  # outline of the member
        note = "swept all round the contact outline"  # how
    else:  # straight edges on one side
        want = {"top": fy, "bottom": _mul(fy, -1.0), "right": fx, "left": _mul(fx, -1.0)}[w.side]  # outward direction of the side
        pieces, length = [], 0.0  # beads and run length
        for e in _edges_of(outer):  # each edge
            if BRepAdaptor_Curve(e).GetType() != GeomAbs_Line:  # corner arc
                continue  # skipped
            a, b = _edge_ends(e)  # ends
            t0 = _unit(_sub(b, a))  # direction
            mid = _mul(_add(a, b), 0.5)  # middle
            away = _sub(mid, centre)  # outward from the face middle
            out = _sub(away, _mul(t0, _dot(away, t0)))  # square to the edge
            if _norm(out) < 1e-9 or _dot(_unit(out), want) < 0.9:  # not this side
                continue  # skip
            ua, ub = _weld_legs(arm, t0, out)  # legs
            run = math.dist(a, b)  # edge length
            use = min(run, w.length) if w.length and w.length > 0 else run  # requested length
            s0 = (run - use) / 2  # centred on the edge
            q0, q1 = _add(a, _mul(t0, s0)), _add(a, _mul(t0, s0 + use))  # bead ends
            pieces.append(bead_solid(q0, q1, ua, ub, w.size))  # prism
            length += use  # total
        if not pieces:  # no straight edge there
            return annotation(f"no straight contact edge on the {w.side} side; the weld metal is counted by the formula")  # note
        bead = _compound(pieces) if len(pieces) > 1 else pieces[0]  # shape
        vol = sum(volume(p) for p in pieces)  # exact
        note = f"straight bead on the {w.side} side"  # how
    if w.both_sides:  # the far side of a thin member is a second pass: counted, not drawn
        note += "; the second side is counted in the volume but not drawn"  # honest
        vol_total, length_total = vol * 2, length * 2  # both passes
    else:  # one side
        vol_total, length_total = vol, length  # one pass
    return BuiltWeld(w, bead, length_total, vol_total, vol_total * 1e-9 * STEEL_DENSITY, note)  # result


def _edges_of(shape) -> list:  # distinct edges
    from .features import _edges  # helper
    return _edges(shape)  # list


# ---- cut list -----------------------------------------------------------------------
@dataclass  # plain record
class CutRow:  # one line of the cut list
    item: int  # item number
    profile: str  # library name
    material: str  # material name
    length: float  # long-point length, mm
    quantity: int  # pieces
    cut0: float  # start cut angle from square, degrees
    cut1: float  # end cut angle from square, degrees
    mass_each: float  # kg
    names: list[str] = field(default_factory=list)  # members grouped here
    bent: str = ""  # "R100 x 90 deg" for a curved member (length is then the centre-line arc length)

    @property
    def total_length(self) -> float:  # mm of stock
        return self.length * self.quantity  # product

    @property
    def total_mass(self) -> float:  # kg
        return self.mass_each * self.quantity  # product


def cut_list(wm: Weldment, built: BuiltWeldment | None = None) -> list[CutRow]:  # group identical members: same profile, material, length (0.1 mm) and end cuts
    built = built or build(wm)  # shapes
    groups: dict[tuple, CutRow] = {}  # key -> row
    for bm in built.members.values():  # each member
        m = bm.member  # input
        key = (m.profile, m.material, round(bm.length, 1), round(min(bm.cut0, bm.cut1), 1), round(max(bm.cut0, bm.cut1), 1))  # grouping key
        mass = bm.volume * 1e-9 * MATERIALS.get(m.material, STEEL_DENSITY)  # kg
        row = groups.setdefault(key, CutRow(0, m.profile, m.material, round(bm.length, 1), 0, key[3], key[4], mass))  # row
        row.quantity += 1  # one more
        row.names.append(m.name)  # remember
    for bb in built.bends:  # curved members: one row per radius and angle
        bd = bb.bend  # input
        tag = f"R{bd.radius:g} x {math.degrees(bd.angle):.1f} deg"  # shown in the list
        key = (bd.profile, bd.material, round(bb.length, 1), "bent", tag)  # grouping key
        mass = bb.volume * 1e-9 * MATERIALS.get(bd.material, STEEL_DENSITY)  # kg
        row = groups.setdefault(key, CutRow(0, bd.profile, bd.material, round(bb.length, 1), 0, 0.0, 0.0, mass, [], tag))  # row
        row.quantity += 1  # one more
        row.names.append(bd.name)  # remember
    rows = sorted(groups.values(), key=lambda r: (r.profile, -r.length))  # by profile then longest first
    for i, r in enumerate(rows, start=1):  # item numbers
        r.item = i  # number
    return rows  # rows


def cut_list_csv(rows: list[CutRow], welds: list[Weld] | None = None, built_welds: list | None = None) -> str:  # CSV text with a totals line and the weld summary
    out = ["Item,Profile,Material,Length mm,Quantity,Cut angle 1 deg,Cut angle 2 deg,Mass each kg,Total length mm,Total mass kg,Members"]  # header
    for r in rows:  # each line
        out.append(f'{r.item},"{r.profile}","{r.material}",{r.length:.1f},{r.quantity},{r.cut0:.1f},{r.cut1:.1f},{r.mass_each:.3f},{r.total_length:.1f},{r.total_mass:.3f},"{" ".join(r.names)}{" bent " + r.bent + ", centre-line length" if r.bent else ""}"')  # one row
    out.append(f",TOTAL,,,{sum(r.quantity for r in rows)},,,,{sum(r.total_length for r in rows):.1f},{sum(r.total_mass for r in rows):.3f},")  # totals
    if welds:  # weld summary
        s = weld_summary(welds, built_welds)  # numbers
        out.append(f',"Fillet welds ({s["count"]})",,"{s["length"]:.1f}",,,,,,{s["mass"]:.4f},"weld length mm; weld metal {s["volume"]:.0f} mm3, kg at 7850 kg/m3"')  # line
        for b in built_welds or []:  # one line per weld
            out.append(f',"Weld {b.weld.member_a} / {b.weld.member_b} {b.weld.size:g} mm",,"{b.length:.1f}",,,,,,{b.mass:.4f},"{b.volume:.0f} mm3; {"drawn" if b.shape is not None else "annotation"}"')  # weld row
    return "\n".join(out) + "\n"  # text


def weld_summary(welds: list[Weld], built: list | None = None) -> dict:  # count, total run length (mm), weld metal volume (mm^3) and mass (kg); with built beads the drawn solids are measured, otherwise the 0.5 s^2 L formula is used
    if built:  # exact beads
        vol = sum(b.volume for b in built)  # mm^3
        length = sum(b.length for b in built)  # mm
        drawn = sum(1 for b in built if b.shape is not None)  # beads that exist as solids
        return {"count": len(built), "length": length, "volume": vol, "mass": vol * 1e-9 * STEEL_DENSITY, "drawn": drawn}  # numbers
    vol = sum(w.metal_volume() for w in welds)  # mm^3
    length = sum(w.length * (2 if w.both_sides else 1) for w in welds)  # mm of bead
    return {"count": len(welds), "length": length, "volume": vol, "mass": vol * 1e-9 * STEEL_DENSITY, "drawn": 0}  # numbers


def write_cut_list(path: Path, wm: Weldment, built: BuiltWeldment | None = None) -> list[CutRow]:  # write the CSV file; returns the rows
    rows = cut_list(wm, built)  # rows
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(cut_list_csv(rows, wm.welds, (built or build(wm)).welds), encoding="utf-8")  # file
    return rows  # rows


def bom_rows(rows: list[CutRow], first_item: int = 1, welds: dict | None = None):  # rows for the BOM table (drawing_bom.BomRow); welds = weld_summary() dict adds one line with the weld length and metal mass
    from .drawing_bom import BomRow  # BOM record
    out = []  # rows
    for i, r in enumerate(rows, start=first_item):  # number from first_item
        out.append(BomRow(i, f"{r.profile} {r.material}, L {r.length:.1f} mm" + (f", bent {r.bent}" if r.bent else ""), r.quantity, "weldment", list(r.names)))  # one line per cut length
    if welds and welds["count"]:  # weld metal
        out.append(BomRow(first_item + len(rows), f"Fillet welds: {welds['length']:.0f} mm of bead, {welds['volume']:.0f} mm3 = {welds['mass'] * 1000:.1f} g weld metal", 1, "weldment", []))  # one line
    return out  # rows


def bom_rows_from_file(path: Path, first_item: int = 1) -> list:  # BOM rows from the saved weldment, [] when there is none or OpenCASCADE is missing
    try:  # a broken file must not stop the BOM
        wm = load(path)  # saved structure
        if not wm:  # nothing saved
            return []  # none
        built = build(wm)  # solids
        return bom_rows(cut_list(wm, built), first_item, weld_summary(wm.welds, built.welds) if wm.welds else None)  # rows
    except Exception:  # unreadable or no kernel
        return []  # none
