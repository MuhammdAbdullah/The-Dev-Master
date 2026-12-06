"""Axiom's own 2D sketch model and extrude: lines, rectangles and circles on a plane, closed profiles found automatically, extruded to a triangle mesh with exact area and volume for straight edges."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
from . import sketch_geom as _geom  # arcs, splines, loops, trim, extend, offset, mirror
import math  # geometry
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

CIRCLE_SEGMENTS = 64  # circles become 64-sided polygons in the mesh (area error about 0.16 %)
SNAP_MM = _geom.SNAP_MM  # end points closer than this are treated as the same point
LIMITS = "Axiom sketch extrude: new body only (no cut or merge with other bodies yet), circles meshed as 64-gons, arcs and splines meshed as chords (exact in the OpenCASCADE features), relations solved by Axiom's own small solver (lines, circles, arcs only)."  # honest limits


@dataclass  # plain record
class Entity:  # one sketch entity
    kind: str  # "line", "rect", "circle", "arc" or "spline"
    a: float  # line x1 / rect x / circle centre x
    b: float  # line y1 / rect y / circle centre y
    c: float  # line x2 / rect width / circle radius
    d: float = 0.0  # line y2 / rect height / unused
    id: int = 0  # number within the sketch
    e: float = 0.0  # arc end angle (degrees); an arc is centre (a, b), radius c, start angle d, end angle e, anticlockwise
    pts: list = field(default_factory=list)  # spline fit points [[x, y], ...]

    def label(self) -> str:  # short description with its size
        if self.kind == "line":  # line
            return f"Line {self.id}: {self.length():.2f} mm"  # length
        if self.kind == "rect":  # rectangle
            return f"Rectangle {self.id}: {abs(self.c):.2f} x {abs(self.d):.2f} mm"  # size
        if self.kind == "arc":  # arc
            return f"Arc {self.id}: R{self.c:.2f} mm, {_geom.arc_sweep(self):.1f} deg"  # radius and sweep
        if self.kind == "spline":  # spline
            return f"Spline {self.id}: {len(self.pts)} fit points"  # points
        return f"Circle {self.id}: Ø{2 * self.c:.2f} mm"  # diameter

    def length(self) -> float:  # line length
        return math.hypot(self.c - self.a, self.d - self.b)  # distance


@dataclass  # plain record
class Sketch:  # entities on one plane
    name: str = "Sketch 1"  # shown in the feature tree
    plane: str = "Top plane"  # sketch plane name: Top plane (default), Front plane, Right plane or a user plane
    entities: list[Entity] = field(default_factory=list)  # what is drawn
    next_id: int = 1  # next entity number
    relations: list = field(default_factory=list)  # relations and driving dimensions, see sketch_solver
    plane_def: dict | None = None  # frame of a user plane (origin, x, normal); None for the default planes and for files saved before planes existed

    def add(self, kind: str, a: float, b: float, c: float, d: float = 0.0, e: float = 0.0) -> Entity:  # add an entity
        ent = Entity(kind, a, b, c, d, self.next_id, e)  # new entity
        self.next_id += 1  # count
        self.entities.append(ent)  # keep it
        return ent  # it

    def remove(self, ent: Entity) -> None:  # delete an entity
        self.entities = [e for e in self.entities if e is not ent]  # drop it
        self.relations = [r for r in self.relations if ent.id not in r["ents"]]  # and relations that used it

    def add_arc(self, cx: float, cy: float, r: float, start_deg: float, end_deg: float) -> Entity:  # arc from centre, radius and angles (anticlockwise)
        if r <= 0:  # nonsense
            raise ValueError("The arc radius must be greater than zero")  # clear error
        return self.add("arc", cx, cy, r, start_deg % 360, end_deg % 360)  # arc

    def add_arc_3pt(self, p1, p2, p3) -> Entity:  # arc through three points (start, a point on it, end)
        cx, cy, r, a1, a2 = _geom.arc_from_three_points(p1, p2, p3)  # circle
        return self.add("arc", cx, cy, r, a1, a2)  # arc

    def add_arc_centre(self, centre, p_start, p_end) -> Entity:  # arc from its centre, start point and a point on the end ray (anticlockwise)
        return self.add("arc", *_geom.arc_from_centre_ends(centre[0], centre[1], p_start, p_end))  # arc

    def add_spline(self, pts: list) -> Entity:  # fit-point spline through at least two points
        if len(pts) < 2:  # too few
            raise ValueError("A spline needs at least two points")  # clear error
        ent = self.add("spline", 0.0, 0.0, 0.0)  # container
        ent.pts = [[float(x), float(y)] for x, y in pts]  # fit points
        return ent  # spline

    def by_id(self, ent_id: int) -> Entity:  # entity by number
        for e in self.entities:  # search
            if e.id == ent_id:  # found
                return e  # it
        raise KeyError(f"No entity {ent_id} in {self.name}")  # clear error

    def trim(self, ent: Entity, x: float, y: float) -> str:  # trim at a click
        return _geom.trim(self, ent, x, y)  # delegate

    def extend(self, ent: Entity, x: float, y: float) -> str:  # extend the end nearest a click
        return _geom.extend(self, ent, x, y)  # delegate

    def offset(self, ent: Entity, distance: float, toward=None) -> Entity:  # offset copy
        return _geom.offset_entity(self, ent, distance, toward)  # delegate

    def mirror(self, ents: list, axis) -> list:  # mirrored copies
        return _geom.mirror_entities(self, ents, axis)  # delegate

    # ---- relations and driving dimensions (solved by sketch_solver) --------------------
    def add_relation(self, kind: str, *ents: Entity, pts: tuple = (), **extra):  # add a relation and solve; undone and an error raised when it cannot hold
        from . import sketch_solver as _solver  # solver
        rel = {"kind": kind, "ents": [e.id for e in ents], "pts": list(pts), **extra}  # record
        old = [(e, {n: getattr(e, n) for n in ("a", "b", "c", "d", "e")}) for e in self.entities]  # drawing before
        self.relations.append(rel)  # keep it
        try:  # solve
            res = _solver.solve(self)  # run
        except ValueError:  # refused
            self.relations.remove(rel)  # undo
            raise  # report
        if not res.ok:  # conflict
            self.relations.remove(rel)  # undo
            for e, vals in old:  # restore numbers
                for n, v in vals.items():  # each
                    setattr(e, n, v)  # put back
            raise ValueError(res.message)  # report
        return res  # result

    def add_dimension(self, kind: str, ent: Entity, value: float):  # driving dimension: length, radius or diameter
        if value <= 0:  # nonsense
            raise ValueError("A dimension must be greater than zero")  # clear error
        return self.add_relation(kind, ent, value=float(value))  # relation with a value

    def solve(self):  # re-solve all relations (for example after editing a dimension value)
        from . import sketch_solver as _solver  # solver
        return _solver.solve(self)  # run

    def set_size(self, ent: Entity, value: float, which: str = "") -> None:  # smart dimension: drive an entity's size
        if value <= 0:  # sizes must be positive
            raise ValueError("A dimension must be greater than zero")  # clear error
        if ent.kind == "line":  # keep the start point and the direction
            length = ent.length() or 1.0  # current length
            ux, uy = (ent.c - ent.a) / length, (ent.d - ent.b) / length  # direction
            ent.c, ent.d = ent.a + ux * value, ent.b + uy * value  # new end point
        elif ent.kind == "rect":  # width or height
            if which == "height":  # height
                ent.d = math.copysign(value, ent.d or 1.0)  # keep the drag direction
            else:  # width
                ent.c = math.copysign(value, ent.c or 1.0)  # keep the drag direction
        else:  # circle: value is the diameter
            ent.c = value / 2  # radius

    def profiles(self) -> list[list[tuple[float, float]]]:  # closed outlines that can be extruded
        out = []  # polygons
        for e in self.entities:  # rectangles and circles are closed by themselves
            if e.kind == "rect":  # rectangle
                x0, x1 = sorted((e.a, e.a + e.c))  # x range
                y0, y1 = sorted((e.b, e.b + e.d))  # y range
                out.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])  # anticlockwise
            elif e.kind == "circle":  # circle
                out.append([(e.a + e.c * math.cos(2 * math.pi * k / CIRCLE_SEGMENTS), e.b + e.c * math.sin(2 * math.pi * k / CIRCLE_SEGMENTS)) for k in range(CIRCLE_SEGMENTS)])  # polygon
        out += [_geom.loop_polygon(lp) for lp in _geom.edge_loops(self.entities)]  # loops of lines, arcs and splines
        out = [p for p in out if len(p) >= 3 and abs(polygon_area(p)) > 1e-9]  # drop degenerate loops
        return [p if polygon_area(p) > 0 else p[::-1] for p in out]  # all anticlockwise

    def nested_profiles(self) -> list[tuple[list, list]]:  # [(outline, [holes])] by even-odd nesting: a loop inside one loop is a hole, a loop inside that hole is material again
        polys = self.profiles()  # anticlockwise outlines
        depth, parent = nest_polygons(polys)  # how deep each one sits
        return [(polys[i], [polys[j] for j in range(len(polys)) if parent[j] == i and depth[j] % 2 == 1]) for i in range(len(polys)) if depth[i] % 2 == 0]  # material loops with their direct holes

    def to_dict(self) -> dict:  # for saving
        d = {"name": self.name, "plane": self.plane, "next_id": self.next_id, "entities": [asdict(e) for e in self.entities], "relations": self.relations}  # plain data
        if self.plane_def:  # only user planes carry a frame
            d["plane_def"] = self.plane_def  # keep it so features are self-contained
        return d  # data

    def placement(self):  # the RefPlane this sketch sits on (old files: Top)
        from .refgeom import resolve_plane  # reference geometry
        return resolve_plane(self.plane, self.plane_def)  # frame

    def place_on(self, plane) -> None:  # put the sketch on a RefPlane (default or user)
        from .refgeom import STANDARD  # default planes
        self.plane = plane.name  # name
        self.plane_def = None if STANDARD.get(plane.name) is not None and STANDARD[plane.name].to_dict() == plane.to_dict() else plane.to_dict()  # default planes need no frame

    @classmethod  # alternate constructor
    def from_dict(cls, data: dict) -> "Sketch":  # from saved data
        return cls(data["name"], data.get("plane", "Top plane"), [Entity(**e) for e in data["entities"]], data.get("next_id", 1), relations=list(data.get("relations", [])), plane_def=data.get("plane_def"))  # rebuild


def _same(p: tuple[float, float], q: tuple[float, float]) -> bool:  # two points coincide
    return math.hypot(p[0] - q[0], p[1] - q[1]) <= SNAP_MM  # within snap distance


def _point_in_poly(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:  # ray casting
    x, y = pt  # point
    inside = False  # parity
    for i in range(len(poly)):  # each edge
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]  # its ends
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):  # edge crosses the ray to the right
            inside = not inside  # flip
    return inside  # result


def nest_polygons(polys: list) -> tuple[list[int], list]:  # (depth, immediate parent) of each closed loop: depth = how many other loops contain it
    n = len(polys)  # count
    areas = [abs(polygon_area(p)) for p in polys]  # sizes
    contains = [[False] * n for _ in range(n)]  # contains[i][j]: loop i holds loop j
    for i in range(n):  # candidate container
        for j in range(n):  # candidate inner loop
            if i == j or areas[j] >= areas[i]:  # a container is bigger
                continue  # skip
            votes = sum(_point_in_poly(q, polys[i]) for q in polys[j])  # corners of j inside i
            contains[i][j] = votes * 2 > len(polys[j])  # most of its corners
    depth = [sum(contains[i][j] for i in range(n)) for j in range(n)]  # containers of j
    parent = [None] * n  # immediate container: the smallest one
    for j in range(n):  # each loop
        holders = [i for i in range(n) if contains[i][j]]  # all containers
        if holders:  # nested
            parent[j] = min(holders, key=lambda i: areas[i])  # smallest holds it directly
    return depth, parent  # result


def _closed_line_loops(lines: list[Entity]) -> list[list[tuple[float, float]]]:  # chains of lines that close on themselves
    unused = list(lines)  # lines not yet in a loop
    loops = []  # results
    while unused:  # start a chain
        first = unused.pop(0)  # first line
        chain = [(first.a, first.b), (first.c, first.d)]  # points so far
        grown = True  # keep growing
        while grown and not (len(chain) > 3 and _same(chain[0], chain[-1])):  # until closed or stuck
            grown = False  # assume stuck
            for ln in unused:  # find a line touching the chain end
                if _same((ln.a, ln.b), chain[-1]):  # starts at the end
                    chain.append((ln.c, ln.d))  # extend
                elif _same((ln.c, ln.d), chain[-1]):  # ends at the end (drawn backwards)
                    chain.append((ln.a, ln.b))  # extend
                else:  # not touching
                    continue  # next
                unused.remove(ln)  # used now
                grown = True  # keep going
                break  # restart search
        if len(chain) > 3 and _same(chain[0], chain[-1]):  # closed
            loops.append(chain[:-1])  # drop the repeated start
    return loops  # closed loops


def polygon_area(poly: list[tuple[float, float]]) -> float:  # signed area (positive when anticlockwise)
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))  # shoelace formula


def _seg_cross(a, b, c, d) -> bool:  # segments ab and cd cross at an interior point
    def o(p, q, r):  # orientation
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])  # cross product
    return o(a, b, c) * o(a, b, d) < -1e-12 and o(c, d, a) * o(c, d, b) < -1e-12  # strict crossing


def _bridge_holes(outer: list, holes: list) -> list:  # join clockwise holes to an anticlockwise outline by zero-width bridges so one ear-clipping pass triangulates the face
    poly = list(outer)  # growing polygon
    for hole in sorted(holes, key=lambda h: -max(x for x, _y in h)):  # right-most hole first
        m = max(range(len(hole)), key=lambda i: hole[i][0])  # its right-most corner
        rings = [poly] + [h for h in holes if h is not hole]  # edges a bridge must not cross
        for k in sorted(range(len(poly)), key=lambda k: math.hypot(poly[k][0] - hole[m][0], poly[k][1] - hole[m][1])):  # nearest outline corner that sees the hole
            if not any(_seg_cross(poly[k], hole[m], r[i], r[(i + 1) % len(r)]) for r in rings for i in range(len(r))):  # free line of sight
                ring = hole[m:] + hole[:m]  # start at the bridge corner
                poly = poly[:k + 1] + ring + [ring[0], poly[k]] + poly[k + 1:]  # out along the bridge, round the hole, back
                break  # next hole
    return poly  # one polygon


def _triangulate(poly: list[tuple[float, float]]) -> list[tuple[int, int, int]]:  # ear clipping for a simple anticlockwise polygon
    idx = list(range(len(poly)))  # remaining corners
    tris = []  # result
    guard = 0  # stop on bad input
    while len(idx) > 3 and guard < 10000:  # until one triangle is left
        guard += 1  # count
        for k in range(len(idx)):  # try each corner
            i0, i1, i2 = idx[k - 1], idx[k], idx[(k + 1) % len(idx)]  # corner and neighbours
            a, b, c = poly[i0], poly[i1], poly[i2]  # points
            if (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]) <= 0:  # reflex corner
                continue  # not an ear
            if any(_inside(poly[j], a, b, c) for j in idx if j not in (i0, i1, i2)):  # another corner inside
                continue  # not an ear
            tris.append((i0, i1, i2))  # clip the ear
            idx.pop(k)  # remove the corner
            break  # restart
    if len(idx) == 3:  # last triangle
        tris.append(tuple(idx))  # add it
    return tris  # triangles


def _inside(p, a, b, c) -> bool:  # point inside triangle abc or on its edges (a corner touching the ear's edge blocks it)
    def side(p1, p2, p3):  # orientation
        return (p1[0] - p3[0]) * (p2[1] - p3[1]) - (p2[0] - p3[0]) * (p1[1] - p3[1])  # cross product
    d1, d2, d3 = side(p, a, b), side(p, b, c), side(p, c, a)  # three sides
    if p in (a, b, c):  # same point as a corner (repeated vertex)
        return False  # does not block
    return (d1 >= 0 and d2 >= 0 and d3 >= 0) or (d1 <= 0 and d2 <= 0 and d3 <= 0)  # inside or on an edge


@dataclass  # plain record
class ExtrudeResult:  # one extruded body
    triangles: list  # mesh for the 3D view
    volume_mm3: float  # exact for straight edges
    profiles: int  # how many closed outlines were used
    limits: str = LIMITS  # honest limits


def extrude(sketch: Sketch, depth_mm: float, base_z: float = 0.0) -> ExtrudeResult:  # boss-extrude every closed profile upwards
    if depth_mm <= 0:  # must go somewhere
        raise ValueError("Extrude depth must be greater than zero")  # clear error
    nested = sketch.nested_profiles()  # outlines with their holes (even-odd)
    profs = [o for o, _h in nested]  # material outlines
    if not profs:  # nothing closed
        raise ValueError("The sketch has no closed outline. Draw a rectangle, a circle or lines that end where they started.")  # clear error
    tris = []  # mesh
    volume = 0.0  # total
    z0, z1 = base_z, base_z + depth_mm  # bottom and top
    for outer, holes in nested:  # each outline with its holes
        cw_holes = [h[::-1] for h in holes]  # clockwise
        volume += (polygon_area(outer) - sum(polygon_area(h) for h in holes)) * depth_mm  # prism volume less the holes
        merged = _bridge_holes(outer, cw_holes)  # one polygon for the caps
        for i0, i1, i2 in _triangulate(merged):  # caps
            tris.append(((*merged[i0], z1), (*merged[i1], z1), (*merged[i2], z1)))  # top cap
            tris.append(((*merged[i0], z0), (*merged[i2], z0), (*merged[i1], z0)))  # bottom cap (reversed)
        for ring in [outer] + cw_holes:  # side walls (hole walls face the hole)
            for i in range(len(ring)):  # each edge
                p, q = ring[i], ring[(i + 1) % len(ring)]  # edge
                tris.append(((*p, z0), (*q, z0), (*q, z1)))  # wall triangle 1
                tris.append(((*p, z0), (*q, z1), (*p, z1)))  # wall triangle 2
    return ExtrudeResult(tris, volume, len(profs))  # result


def save_sketches(path: Path, sketches: list[Sketch], extrudes: list[dict]) -> None:  # write cad/sketches.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps({"sketches": [s.to_dict() for s in sketches], "extrudes": extrudes}, indent=2), encoding="utf-8")  # save


def load_sketches(path: Path) -> tuple[list[Sketch], list[dict]]:  # read cad/sketches.json
    if not path.exists():  # nothing saved
        return [], []  # empty
    data = json.loads(path.read_text(encoding="utf-8"))  # parse
    return [Sketch.from_dict(s) for s in data.get("sketches", [])], data.get("extrudes", [])  # records
