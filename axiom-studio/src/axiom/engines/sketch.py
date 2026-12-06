"""Axiom's own 2D sketch model and extrude: lines, rectangles and circles on a plane, closed profiles found automatically, extruded to a triangle mesh with exact area and volume for straight edges."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
from . import sketch_geom as _geom  # arcs, splines, loops, trim, extend, offset, mirror
from . import sketch_shapes as _shapes  # ellipse, polygon, slot, fillet, chamfer
from . import sketch_edit as _edit  # move, copy, patterns, convert, offset of chains
from . import sketch_conics as _conics  # parabola and hyperbola as fit curves
from . import sketch_text as _text  # text as outline curves
import math  # geometry
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

CIRCLE_SEGMENTS = 64  # circles become 64-sided polygons in the mesh (area error about 0.16 %)
SNAP_MM = _geom.SNAP_MM  # end points closer than this are treated as the same point
LIMITS = "Axiom sketch extrude: new body only (no cut or merge with other bodies yet), circles meshed as 64-gons, arcs and splines meshed as chords (exact in the OpenCASCADE features), relations solved by Axiom's own small solver (lines, circles, arcs, ellipses, rectangles including turned ones, splines; conics are fit splines), ellipses meshed as 96-gons."  # honest limits


@dataclass  # plain record
class Entity:  # one sketch entity
    kind: str  # "line", "rect", "circle", "arc", "ellipse" or "spline"
    a: float  # line x1 / rect x / circle centre x
    b: float  # line y1 / rect y / circle centre y
    c: float  # line x2 / rect width / circle radius
    d: float = 0.0  # line y2 / rect height / unused
    id: int = 0  # number within the sketch
    e: float = 0.0  # arc end angle (degrees); an arc is centre (a, b), radius c, start angle d, end angle e, anticlockwise. An ellipse is centre (a, b), semi-axis c along the rotation e (degrees), semi-axis d across
    pts: list = field(default_factory=list)  # spline fit points [[x, y], ...]
    construction: bool = False  # construction geometry (centre lines and helpers): drawn dashed, used by relations, never part of a profile
    rotatable: bool = False  # a rectangle that may be turned: its angle in degrees is `e` (turn about the corner a, b); False keeps the axis-aligned rectangle
    meta: dict = field(default_factory=dict)  # extra facts: a conic's definition, or a text entity's string, font and size

    def label(self) -> str:  # short description with its size
        if self.kind == "line":  # line
            return f"Line {self.id}: {self.length():.2f} mm"  # length
        if self.kind == "rect":  # rectangle
            return f"Rectangle {self.id}: {abs(self.c):.2f} x {abs(self.d):.2f} mm"  # size
        if self.kind == "arc":  # arc
            return f"Arc {self.id}: R{self.c:.2f} mm, {_geom.arc_sweep(self):.1f} deg"  # radius and sweep
        if self.kind == "text":  # text
            return f"Text {self.id}: '{self.meta.get('text', '')}' {self.c:g} mm"  # string and size
        if self.kind == "spline" and self.meta.get("conic"):  # parabola or hyperbola
            return f"{self.meta['conic'].capitalize()} {self.id}: {len(self.pts)} fit points, within {self.meta.get('tolerance_mm', 0):.4f} mm"  # conic
        if self.kind == "spline":  # spline
            return f"Spline {self.id}: {len(self.pts)} fit points"  # points
        if self.kind == "ellipse":  # ellipse
            return f"Ellipse {self.id}: {2 * self.c:.2f} x {2 * self.d:.2f} mm"  # axes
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
    last_note: str = field(default="", repr=False, compare=False)  # what the last corner or trim tool dropped or kept (shown to the user)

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

    # ---- conics and text -----------------------------------------------------------------
    def add_parabola(self, focus, vertex, extent: float) -> Entity:  # parabola by focus and vertex (a fit spline, tolerance in last_note)
        return _conics.add_parabola(self, focus, vertex, extent)  # delegate

    def add_parabola_3pt(self, p1, p2, p3) -> Entity:  # parabola through three points (axis square to the chord of the outer two)
        return _conics.add_parabola_3pt(self, p1, p2, p3)  # delegate

    def add_hyperbola(self, centre, vertex, focus, extent: float) -> Entity:  # hyperbola branch from centre, vertex and focus
        return _conics.add_hyperbola(self, centre, vertex, focus, extent)  # delegate

    def add_hyperbola_3pt(self, centre, vertex, point, extent: float | None = None) -> Entity:  # hyperbola branch through the vertex and one more point
        return _conics.add_hyperbola_3pt(self, centre, vertex, point, extent)  # delegate

    def add_text(self, text: str, x: float, y: float, size: float, rotation_deg: float = 0.0, font: str = "Arial", bold: bool = False, italic: bool = False) -> Entity:  # text as outline curves (extrudable, cuttable)
        return _text.add_text(self, text, x, y, size, rotation_deg, font, bold, italic)  # delegate

    def set_text(self, ent: Entity, text: str | None = None, font: str | None = None, size: float | None = None) -> None:  # edit a text entity
        _text.set_text(self, ent, text, font, size)  # delegate

    # ---- editing tools (sketch_edit) -----------------------------------------------------
    def move_entities(self, ents: list, dx: float, dy: float):  # move in place; relations to other entities pull them back
        return _edit.transform_in_place(self, ents, 0.0, 1.0, (0.0, 0.0), (dx, dy))  # delegate

    def rotate_entities(self, ents: list, degrees: float, centre=(0.0, 0.0)):  # turn in place about a centre
        return _edit.transform_in_place(self, ents, degrees, 1.0, centre, (0.0, 0.0))  # delegate

    def scale_entities(self, ents: list, factor: float, centre=(0.0, 0.0)):  # scale in place about a centre (dimensions inside the set scale too)
        return _edit.transform_in_place(self, ents, 0.0, factor, centre, (0.0, 0.0))  # delegate

    def copy_entities(self, ents: list, dx: float, dy: float, rot_deg: float = 0.0, scale: float = 1.0, centre=(0.0, 0.0)) -> list:  # independent copies (with their relations)
        return _edit.copy_entities(self, ents, dx, dy, rot_deg, scale, centre)  # delegate

    def linear_pattern(self, ents: list, count: int, dx: float, dy: float, rows: int = 1, row_dx: float = 0.0, row_dy: float = 0.0) -> list:  # copies in a line or a grid
        return _edit.linear_pattern(self, ents, count, dx, dy, rows, row_dx, row_dy)  # delegate

    def circular_pattern(self, ents: list, count: int, centre, total_angle: float = 360.0) -> list:  # copies about a centre
        return _edit.circular_pattern(self, ents, count, centre, total_angle)  # delegate

    def convert_edges(self, shape, picks=None) -> list:  # project edges of the part onto this sketch's plane (picks: edge indexes or pick descriptors)
        return _edit.convert_edges(self, shape, picks)  # delegate

    def offset_chain(self, ent: Entity, distance: float, toward=None, corners: str = "round") -> list:  # offset a connected chain of lines, arcs and splines (or one spline)
        return _edit.offset_chain(self, ent, distance, toward, corners)  # delegate

    def chain_of(self, ent: Entity) -> list:  # the edges joined end to end with ent (including it)
        return [e for e, _f in _edit.edge_chain(self.entities, ent)[0]] if ent.kind in _geom.EDGE_KINDS else [ent]  # chain

    # ---- relations and driving dimensions (solved by sketch_solver) --------------------
    def add_relation(self, kind: str, *ents: Entity, pts: tuple = (), **extra):  # add a relation and solve; undone and an error raised when it cannot hold
        from . import sketch_solver as _solver  # solver
        rel = {"kind": kind, "ents": [e.id for e in ents], "pts": list(pts), **extra}  # record
        self.relations.append(rel)  # keep it
        try:  # solve (the solver restores the drawing itself when it fails)
            res = _solver.solve(self)  # run
        except ValueError:  # refused
            self.relations.remove(rel)  # undo
            raise  # report
        if not res.ok:  # conflict
            self.relations.remove(rel)  # undo
            raise ValueError(res.message)  # report
        return res  # result

    def add_dimension(self, kind: str, ent: Entity, value: float, *more: Entity, pts: tuple = ()):  # driving dimension: length, radius, diameter, distance, hdist, vdist, angle, major or minor
        if kind in ("hdist", "vdist", "angle"):  # signed: keep the direction the drawing already has
            from . import sketch_solver as _solver  # solver
            parts = list(pts) + [""] * (1 + len(more) - len(pts))  # parts
            if kind == "angle":  # directed angle between two lines
                cur = math.degrees(_solver._angle_between(_solver._line(ent, parts[0]), _solver._line(more[0], parts[1])))  # current angle
            else:  # offset along an axis
                p, q = _solver._point(ent, parts[0]), _solver._point(more[0], parts[1])  # the points
                cur = (q[0] - p[0]) if kind == "hdist" else (q[1] - p[1])  # current signed offset
            value = math.copysign(abs(value), cur if abs(cur) > 1e-9 else 1.0)  # same direction as drawn
        elif value <= 0:  # nonsense
            raise ValueError("A dimension must be greater than zero")  # clear error
        return self.add_relation(kind, ent, *more, pts=pts, value=float(value))  # relation with a value

    # ---- editing the list of relations (what the constraint panel uses) ----------------------
    def relation_rows(self) -> list[dict]:  # one row per relation: index, plain-language text, kind, whether it is a dimension, its value, suppressed
        from . import sketch_solver as _solver  # solver
        rows = []  # result
        for i, r in enumerate(self.relations):  # each relation
            try:  # entities may be gone in odd files
                text = _solver.describe(self, r)  # sentence
            except Exception:  # unreadable
                text = r["kind"]  # fall back
            rows.append({"index": i, "text": text, "kind": r["kind"], "dimension": "value" in r, "value": r.get("value"), "suppressed": bool(r.get("suppressed")), "ents": list(r["ents"])})  # row
        return rows  # list

    def delete_relation(self, index: int) -> None:  # remove one relation or dimension (the drawing stays where it is)
        del self.relations[index]  # drop

    def set_relation_suppressed(self, index: int, suppressed: bool):  # switch one relation off or on; switching on is refused (and undone) when it conflicts with the others
        rel = self.relations[index]  # the relation
        before = bool(rel.get("suppressed"))  # state before
        if suppressed:  # off: always possible
            rel["suppressed"] = True  # mark
            return self.solve()  # re-analyse
        rel.pop("suppressed", None)  # on
        try:  # solve with it
            res = self.solve()  # run
        except ValueError:  # unusable
            rel["suppressed"] = before  # back
            raise  # report
        if not res.ok:  # conflict
            rel["suppressed"] = True  # back off
            raise ValueError(res.message)  # report
        return res  # result

    def set_dimension_value(self, index: int, value: float):  # change the number of a driving dimension and re-solve; refused (and undone) when it cannot hold
        rel = self.relations[index]  # the dimension
        if "value" not in rel:  # not a dimension
            raise ValueError("That relation has no value")  # clear error
        old = rel["value"]  # keep
        rel["value"] = float(value)  # new value
        try:  # solve
            res = self.solve()  # run
        except ValueError:  # unusable
            rel["value"] = old  # back
            raise  # report
        if not res.ok:  # conflict
            rel["value"] = old  # back
            self.solve()  # drawing as it was
            raise ValueError(res.message)  # report
        return res  # result

    def solve(self):  # re-solve all relations (for example after editing a dimension value); also analyses the degrees of freedom
        from . import sketch_solver as _solver  # solver
        return _solver.solve(self)  # run

    def drag(self, ent: Entity, part: str | None, x: float, y: float, dx: float = 0.0, dy: float = 0.0):  # drag a point of an entity to (x, y), or the whole entity by (dx, dy), and let the solver move the rest
        from . import sketch_solver as _solver  # solver
        return _solver.drag(self, ent, part, x, y, dx, dy)  # run

    def solid_entities(self) -> list[Entity]:  # entities that can form profiles (not construction geometry)
        return [e for e in self.entities if not e.construction]  # filter

    # ---- more shapes (sketch_shapes) ----------------------------------------------------
    def add_ellipse(self, cx: float, cy: float, rx: float, ry: float, rotation_deg: float = 0.0) -> Entity:  # ellipse: semi-axis rx along the rotation, ry across
        return _shapes.add_ellipse(self, cx, cy, rx, ry, rotation_deg)  # delegate

    def add_polygon(self, cx: float, cy: float, radius: float, sides: int, rotation_deg: float = 0.0, circumscribed: bool = False) -> list[Entity]:  # regular polygon of lines with equal-side and on-circle relations
        return _shapes.add_polygon(self, cx, cy, radius, sides, rotation_deg, circumscribed)  # delegate

    def add_slot(self, p1, p2, width: float) -> list[Entity]:  # slot: two lines and two end arcs, centre to centre p1-p2
        return _shapes.add_slot(self, p1, p2, width)  # delegate

    def add_rect_lines(self, x: float, y: float, w: float, h: float) -> list[Entity]:  # rectangle as four lines with implicit relations
        return _shapes.add_rect_lines(self, x, y, w, h)  # delegate

    def add_rect_center(self, cx: float, cy: float, w: float, h: float, rotation_deg: float = 0.0) -> Entity:  # rotatable rectangle from its centre
        return _shapes.add_rect_center(self, cx, cy, w, h, rotation_deg)  # delegate

    def add_rect_3pt(self, p1, p2, p3) -> Entity:  # rotatable rectangle from a side and a third point
        return _shapes.add_rect_3pt(self, p1, p2, p3)  # delegate

    def add_centerline(self, x1: float, y1: float, x2: float, y2: float) -> Entity:  # construction line
        return _shapes.add_centerline(self, x1, y1, x2, y2)  # delegate

    def fillet(self, l1: Entity, l2: Entity, radius: float, picks=None) -> Entity:  # round a corner: two lines that meet, or lines, arcs and circles that cross (picks = the clicked points that choose the corner and the kept parts)
        return _shapes.fillet(self, l1, l2, radius, picks)  # delegate

    def chamfer(self, l1: Entity, l2: Entity, d1: float, d2: float | None = None, picks=None) -> Entity:  # cut a corner of two lines, arcs or circles
        return _shapes.chamfer(self, l1, l2, d1, d2, picks)  # delegate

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
        for e in self.solid_entities():  # rectangles, circles and ellipses are closed by themselves
            if e.kind == "ellipse":  # ellipse
                out.append(_geom.ellipse_polygon(e))  # chords
            elif e.kind == "rect":  # rectangle (turned when rotatable)
                out.append(_geom.rect_corners(e))  # corners
            elif e.kind == "text":  # outlines of the glyphs (the mesh extrude fills the counters; the exact features cut them)
                out += _text.text_polygons(e)  # one polygon per glyph part, counters bridged in
            elif e.kind == "circle":  # circle
                out.append([(e.a + e.c * math.cos(2 * math.pi * k / CIRCLE_SEGMENTS), e.b + e.c * math.sin(2 * math.pi * k / CIRCLE_SEGMENTS)) for k in range(CIRCLE_SEGMENTS)])  # polygon
        out += [_geom.loop_polygon(lp) for lp in _geom.edge_loops(self.entities)]  # loops of lines, arcs and splines
        out = [p for p in out if len(p) >= 3 and abs(polygon_area(p)) > 1e-9]  # drop degenerate loops
        return [p if polygon_area(p) > 0 else p[::-1] for p in out]  # all anticlockwise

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
    profs = sketch.profiles()  # closed outlines
    if not profs:  # nothing closed
        raise ValueError("The sketch has no closed outline. Draw a rectangle, a circle or lines that end where they started.")  # clear error
    tris = []  # mesh
    volume = 0.0  # total
    z0, z1 = base_z, base_z + depth_mm  # bottom and top
    for poly in profs:  # each outline
        volume += polygon_area(poly) * depth_mm  # prism volume
        for i0, i1, i2 in _triangulate(poly):  # caps
            tris.append(((*poly[i0], z1), (*poly[i1], z1), (*poly[i2], z1)))  # top cap
            tris.append(((*poly[i0], z0), (*poly[i2], z0), (*poly[i1], z0)))  # bottom cap (reversed)
        for i in range(len(poly)):  # side walls
            p, q = poly[i], poly[(i + 1) % len(poly)]  # edge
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
