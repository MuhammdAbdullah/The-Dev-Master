"""Editable printed circuit board: outline, footprints, tracks, vias, copper pours and design rules, saved as a KiCad .kicad_pcb file.

Copper shapes are handled with Shapely (BSD licence). Ratsnest, the design rules check (DRC), pour filling and the
update from the schematic run here, so the editor works without KiCad. Files are written in the KiCad 7 format
(KiCad 7, 8 and 9 open it). KiCad's own DRC can be run as a second opinion when KiCad is installed.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # snapshots for undo and library copies
import json  # .kicad_pro design rules
import math  # trigonometry
import uuid as uuidlib  # KiCad item ids
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # file paths

from shapely import affinity, contains_xy  # transforms and fast point tests
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box  # shapes
from shapely.ops import unary_union  # merge shapes
from shapely.strtree import STRtree  # spatial index for the DRC

from .. import sexpr  # KiCad S-expression reader and writer
from . import geom  # point helpers
from .library import Library, LibFootprint, default_library, footprint_from_node  # footprints to place

S = sexpr.Sym  # short name for bare words
PCB_FILE_VERSION = 20221018  # KiCad 7 board format (KiCad 8 and 9 open it and upgrade on save)
COPPER = ("F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu")  # copper layer names in stack order (2, 4 or 6 layers use a subset)
LAYER_IDS = {"F.Cu": 0, "In1.Cu": 1, "In2.Cu": 2, "In3.Cu": 3, "In4.Cu": 4, "B.Cu": 31, "B.Adhes": 32, "F.Adhes": 33, "B.Paste": 34, "F.Paste": 35, "B.SilkS": 36, "F.SilkS": 37, "B.Mask": 38, "F.Mask": 39, "Dwgs.User": 40, "Cmts.User": 41, "Eco1.User": 42, "Eco2.User": 43, "Edge.Cuts": 44, "Margin": 45, "B.CrtYd": 46, "F.CrtYd": 47, "B.Fab": 48, "F.Fab": 49}  # KiCad 7 layer numbers
USER_NAMES = {"B.Adhes": "B.Adhesive", "F.Adhes": "F.Adhesive", "B.SilkS": "B.Silkscreen", "F.SilkS": "F.Silkscreen", "Dwgs.User": "User.Drawings", "Cmts.User": "User.Comments", "Eco1.User": "User.Eco1", "Eco2.User": "User.Eco2", "B.CrtYd": "B.Courtyard", "F.CrtYd": "F.Courtyard"}  # KiCad's display names


def new_uuid() -> str:  # fresh KiCad id
    return str(uuidlib.uuid4())  # random UUID


def flip_layer(layer: str) -> str:  # F.Cu <-> B.Cu, F.SilkS <-> B.SilkS ...
    if layer.startswith("F."):  # front
        return "B." + layer[2:]  # back
    if layer.startswith("B."):  # back
        return "F." + layer[2:]  # front
    return layer  # inner and user layers stay


# ---------------------------------------------------------------- rules
@dataclass  # plain record
class Rules:  # board design rules (stored in the .kicad_pro file like KiCad does)
    clearance: float = 0.2  # copper to copper (mm)
    track_width: float = 0.25  # default track width
    min_track_width: float = 0.15  # narrowest allowed track
    via_size: float = 0.8  # default via diameter
    via_drill: float = 0.4  # default via drill
    min_via_annular: float = 0.13  # smallest copper ring around a via hole
    min_hole: float = 0.3  # smallest drill
    edge_clearance: float = 0.3  # copper to board edge
    thermal_gap: float = 0.5  # pour gap around same-net pads
    thermal_spoke: float = 0.5  # pour spoke width


# ---------------------------------------------------------------- items
@dataclass  # plain record
class Pad:  # one placed pad (board coordinates)
    number: str  # pad number
    kind: str  # smd, thru_hole, np_thru_hole
    shape: str  # rect, roundrect, circle, oval
    lx: float  # local x inside the footprint
    ly: float  # local y inside the footprint
    w: float  # width
    h: float  # height
    angle: float  # absolute angle on the board
    drill: float  # drill diameter
    layers: tuple[str, ...]  # layers
    net: str = ""  # net name


@dataclass  # plain record
class Footprint:  # one placed footprint
    lib_id: str  # library id
    ref: str  # reference designator
    value: str  # value
    x: float  # position
    y: float  # position
    rot: float = 0.0  # rotation (degrees, counter-clockwise on screen)
    layer: str = "F.Cu"  # F.Cu (top) or B.Cu (bottom)
    pads: list[Pad] = field(default_factory=list)  # pads with nets
    raw: list = field(default_factory=list)  # KiCad node (graphics, texts and 3D model kept from the library)
    uuid: str = field(default_factory=new_uuid)  # KiCad id
    path: str = ""  # link to the schematic symbol ("/<symbol uuid>")
    locked: bool = False  # cannot be moved
    body: tuple[float, float, float, float] = (-1, -1, 1, 1)  # local courtyard box
    height: float = 1.2  # body height for the 3D view

    def pad_xy(self, pad: Pad) -> tuple[float, float]:  # pad centre on the board
        dx, dy = geom.rotate(pad.lx, pad.ly, self.rot)  # turn with the footprint
        return (round(self.x + dx, 4), round(self.y + dy, 4))  # board position

    def courtyard(self) -> Polygon:  # body outline on the board
        x0, y0, x1, y1 = self.body  # local box
        poly = box(x0, y0, x1, y1)  # rectangle
        poly = affinity.rotate(poly, -self.rot, origin=(0, 0))  # Shapely turns counter-clockwise in y-up maths, so negate for y-down screens
        return affinity.translate(poly, self.x, self.y)  # move into place


@dataclass  # plain record
class Track:  # one straight copper segment
    a: tuple[float, float]  # start
    b: tuple[float, float]  # end
    width: float  # width
    layer: str  # copper layer
    net: str = ""  # net name
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class Via:  # plated hole joining copper layers
    at: tuple[float, float]  # centre
    size: float  # copper diameter
    drill: float  # hole diameter
    net: str = ""  # net name
    layers: tuple[str, str] = ("F.Cu", "B.Cu")  # first and last layer
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class Zone:  # copper pour
    net: str  # net it connects to
    layer: str  # copper layer
    outline: list[tuple[float, float]]  # user-drawn boundary
    clearance: float = 0.3  # gap to other copper
    min_width: float = 0.25  # thinnest copper kept
    priority: int = 0  # higher fills first
    fill: list[list[tuple[float, float]]] = field(default_factory=list)  # filled polygons (computed)
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class EdgeLine:  # one board outline segment (Edge.Cuts)
    a: tuple[float, float]  # start
    b: tuple[float, float]  # end
    uuid: str = field(default_factory=new_uuid)  # KiCad id


@dataclass  # plain record
class DrcItem:  # one DRC result
    severity: str  # error or warning
    rule: str  # short rule name
    message: str  # plain explanation
    at: tuple[float, float] | None = None  # where to look
    nets: tuple[str, ...] = ()  # nets involved


@dataclass  # plain record
class EcoChange:  # one change from "Update PCB from schematic" (like an engineering change order)
    action: str  # add, update, remove, net
    target: str  # reference or net
    detail: str  # what changes


# ---------------------------------------------------------------- the board
class Board:  # one PCB
    """Holds every item of one board and turns it into copper shapes, checks and files."""  # class purpose

    def __init__(self, library: Library | None = None, copper_layers: int = 2) -> None:  # empty board
        self.library = library or default_library()  # footprints come from here
        self.thickness = 1.6  # board thickness (mm)
        self.copper = [l for l in COPPER if l in ("F.Cu", "B.Cu")] if copper_layers == 2 else ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"] if copper_layers == 4 else list(COPPER)  # stack
        self.rules = Rules()  # design rules
        self.nets: list[str] = [""]  # net names, index = KiCad net code (0 = no net)
        self.footprints: list[Footprint] = []  # parts
        self.tracks: list[Track] = []  # copper segments
        self.vias: list[Via] = []  # vias
        self.zones: list[Zone] = []  # pours
        self.edges: list[EdgeLine] = []  # outline
        self.other: list[list] = []  # drawings and texts Axiom does not edit yet, kept as they were
        self.file_version = PCB_FILE_VERSION  # version to write (kept when a newer file is loaded)

    # ---- outline -------------------------------------------------------------
    def set_rect_outline(self, x0: float, y0: float, x1: float, y1: float) -> None:  # replace the outline by a rectangle
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]  # corners
        self.edges = [EdgeLine(pts[i], pts[(i + 1) % 4]) for i in range(4)]  # four sides

    def set_polygon_outline(self, pts: list[tuple[float, float]]) -> None:  # replace the outline by a closed polygon
        self.edges = [EdgeLine(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]  # one line per side

    def outline(self) -> Polygon | None:  # board shape from the Edge.Cuts lines (None if not closed)
        if not self.edges:  # nothing drawn
            return None  # no board
        from shapely.ops import polygonize  # build faces from lines
        faces = list(polygonize([LineString([e.a, e.b]) for e in self.edges]))  # closed loops
        if not faces:  # outline not closed
            return None  # cannot use it
        faces.sort(key=lambda f: f.area, reverse=True)  # largest first
        shape = faces[0]  # board
        for hole in faces[1:]:  # inner loops are cut-outs
            if shape.contains(hole):  # inside the board
                shape = shape.difference(hole)  # cut it out
        return shape  # board shape

    def bounds(self) -> tuple[float, float, float, float]:  # outline extents (or item extents)
        shape = self.outline()  # board shape
        if shape is not None:  # outline known
            return shape.bounds  # its box
        pts = [(f.x, f.y) for f in self.footprints] or [(0, 0), (50, 50)]  # fall back to the parts
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]  # coordinates
        return (min(xs) - 5, min(ys) - 5, max(xs) + 5, max(ys) + 5)  # padded box

    # ---- nets ---------------------------------------------------------------
    def net_code(self, name: str) -> int:  # KiCad net number (adds the net if new)
        if name not in self.nets:  # new net
            self.nets.append(name)  # add it
        return self.nets.index(name)  # its code

    def used_nets(self) -> list[str]:  # every net that some pad, track, via or pour uses
        used = {p.net for f in self.footprints for p in f.pads} | {t.net for t in self.tracks} | {v.net for v in self.vias} | {z.net for z in self.zones}  # names
        return sorted(n for n in used if n)  # real nets in name order

    # ---- footprints -----------------------------------------------------------
    def add_footprint(self, lib_id: str, ref: str, value: str, x: float, y: float, rot: float = 0.0, layer: str = "F.Cu", path: str = "") -> Footprint:  # place a library footprint
        lib = self.library.footprint(lib_id)  # look it up
        if lib is None:  # unknown footprint
            raise KeyError(f"Footprint {lib_id} not found. Install KiCad's libraries or pick a built-in footprint.")  # clear error
        fp = _footprint_from_lib(lib, ref, value, x, y, rot)  # placed footprint
        fp.path = path  # schematic link
        if layer == "B.Cu":  # bottom side
            self.flip(fp)  # move it under the board
        self.footprints.append(fp)  # add it
        return fp  # new footprint

    def footprint(self, ref: str) -> Footprint | None:  # find by reference
        return next((f for f in self.footprints if f.ref == ref), None)  # first match

    def rotate(self, fp: Footprint, deg: float = 90.0) -> None:  # turn a footprint about its origin
        fp.rot = (fp.rot + deg) % 360  # new angle
        for p in fp.pads:  # pads turn with it
            p.angle = (p.angle + deg) % 360  # absolute pad angle

    def flip(self, fp: Footprint) -> None:  # move a footprint to the other side (mirrors top to bottom, like KiCad's default)
        fp.layer = flip_layer(fp.layer)  # other side
        for p in fp.pads:  # pads
            p.ly = -p.ly  # mirror
            p.angle = (-p.angle) % 360  # mirrored angle
            p.layers = tuple(flip_layer(l) for l in p.layers)  # other side layers
        x0, y0, x1, y1 = fp.body  # local box
        fp.body = (x0, -y1, x1, -y0)  # mirrored box
        fp.raw = _flip_node(fp.raw)  # mirror the drawing too

    # ---- copper shapes ---------------------------------------------------------
    def pad_shape(self, fp: Footprint, pad: Pad) -> Polygon:  # pad copper on the board
        x, y = fp.pad_xy(pad)  # centre
        if pad.shape == "circle":  # round pad
            shape = Point(0, 0).buffer(pad.w / 2, 16)  # circle
        elif pad.shape == "oval":  # slot-like pad
            r = min(pad.w, pad.h) / 2  # end radius
            dx, dy = max(0.0, pad.w / 2 - r), max(0.0, pad.h / 2 - r)  # straight part
            shape = LineString([(-dx, -dy), (dx, dy)]).buffer(r, 12) if (dx or dy) else Point(0, 0).buffer(r, 16)  # stadium
        elif pad.shape == "roundrect":  # rounded rectangle (KiCad default corner ratio 0.25)
            r = 0.25 * min(pad.w, pad.h)  # corner radius
            shape = box(-pad.w / 2 + r, -pad.h / 2 + r, pad.w / 2 - r, pad.h / 2 - r).buffer(r, 8)  # rounded box
        else:  # plain rectangle
            shape = box(-pad.w / 2, -pad.h / 2, pad.w / 2, pad.h / 2)  # rectangle
        shape = affinity.rotate(shape, -pad.angle, origin=(0, 0))  # absolute pad angle (y down)
        return affinity.translate(shape, x, y)  # move into place

    def copper_items(self, layer: str) -> list[tuple[object, str, object]]:  # (shape, net, item) for every copper item on a layer
        out = []  # results
        for fp in self.footprints:  # pads
            for pad in fp.pads:  # each pad
                if pad.kind == "np_thru_hole":  # plain hole: no copper
                    continue  # skip
                if layer in pad.layers or "*.Cu" in pad.layers:  # on this layer
                    out.append((self.pad_shape(fp, pad), pad.net, (fp, pad)))  # pad copper
        for t in self.tracks:  # tracks
            if t.layer == layer:  # on this layer
                out.append((LineString([t.a, t.b]).buffer(t.width / 2, 8) if not geom.same(t.a, t.b) else Point(t.a).buffer(t.width / 2, 8), t.net, t))  # track copper
        for v in self.vias:  # vias go through every layer between their ends
            out.append((Point(v.at).buffer(v.size / 2, 16), v.net, v))  # via copper
        for z in self.zones:  # filled pours
            if z.layer == layer:  # on this layer
                for poly in z.fill:  # each filled area
                    if len(poly) >= 3:  # a real polygon
                        out.append((Polygon(poly).buffer(0), z.net, z))  # pour copper
        return out  # every item

    # ---- connectivity -----------------------------------------------------------
    def connected_groups(self, net: str) -> list[list]:  # copper islands of one net (pads, tracks, vias, pours)
        items = []  # (shape, layers, item)
        for fp in self.footprints:  # pads on this net
            for pad in fp.pads:  # each pad
                if pad.net == net and pad.kind != "np_thru_hole":  # on the net
                    layers = set(self.copper) if ("*.Cu" in pad.layers or pad.kind == "thru_hole") else {l for l in pad.layers if l.endswith(".Cu")}  # its copper layers
                    items.append((self.pad_shape(fp, pad), layers, (fp, pad)))  # add it
        for t in self.tracks:  # tracks on this net
            if t.net == net:  # on the net
                items.append((LineString([t.a, t.b]).buffer(t.width / 2, 8) if not geom.same(t.a, t.b) else Point(t.a).buffer(t.width / 2), {t.layer}, t))  # add it
        for v in self.vias:  # vias on this net
            if v.net == net:  # on the net
                items.append((Point(v.at).buffer(v.size / 2, 16), set(self.copper), v))  # add it
        for z in self.zones:  # pours on this net
            if z.net == net:  # on the net
                for poly in z.fill:  # each fill
                    if len(poly) >= 3:  # real
                        items.append((Polygon(poly).buffer(0), {z.layer}, z))  # add it
        parent = list(range(len(items)))  # union-find

        def find(i: int) -> int:  # root
            while parent[i] != i:  # walk up
                parent[i] = parent[parent[i]]  # halve
                i = parent[i]  # next
            return i  # root

        tree = STRtree([s for s, _l, _i in items]) if items else None  # spatial index
        for i, (shape, layers, _item) in enumerate(items):  # each item
            for j in (tree.query(shape) if tree is not None else []):  # nearby items
                j = int(j)  # numpy int
                if j <= i:  # each pair once
                    continue  # skip
                if layers & items[j][1] and shape.intersects(items[j][0]):  # same layer and touching
                    parent[find(i)] = find(j)  # join
        groups: dict[int, list] = {}  # root -> items
        for i, (_s, _l, item) in enumerate(items):  # each item
            groups.setdefault(find(i), []).append(item)  # group it
        return list(groups.values())  # islands

    def ratsnest(self) -> list[tuple[str, tuple[float, float], tuple[float, float]]]:  # missing connections as (net, a, b) lines
        out = []  # lines
        for net in self.used_nets():  # each real net
            groups = [g for g in self.connected_groups(net) if any(isinstance(i, tuple) for i in g)]  # islands that hold pads
            if len(groups) < 2:  # already joined
                continue  # nothing missing
            pts = [[self.footprint_pad_xy(i) for i in g if isinstance(i, tuple)] for g in groups]  # pad points of each island
            done = {0}  # islands joined so far (Prim's minimum spanning tree)
            while len(done) < len(groups):  # until all joined
                best = None  # shortest link
                for a in done:  # joined islands
                    for b in range(len(groups)):  # other islands
                        if b in done:  # already joined
                            continue  # skip
                        for pa in pts[a]:  # each pad
                            for pb in pts[b]:  # each pad
                                d = math.dist(pa, pb)  # distance
                                if best is None or d < best[0]:  # shorter
                                    best = (d, b, pa, pb)  # keep it
                if best is None:  # nothing found
                    break  # stop
                done.add(best[1])  # join it
                out.append((net, best[2], best[3]))  # one ratsnest line
        return out  # lines

    @staticmethod  # no instance needed
    def footprint_pad_xy(item: tuple) -> tuple[float, float]:  # (footprint, pad) -> board position
        fp, pad = item  # unpack
        return fp.pad_xy(pad)  # centre

    def item_net_at(self, p: tuple[float, float], layer: str) -> str | None:  # net of the copper under a point (pads, tracks and vias)
        pt = Point(p)  # the point
        for shape, net, item in self.copper_items(layer):  # each item
            if not isinstance(item, Zone) and shape.buffer(0.05).contains(pt):  # under the pointer
                return net  # found
        return None  # empty copper

    # ---- pours ------------------------------------------------------------------
    def fill_zones(self) -> None:  # compute pour copper for every zone (highest priority first)
        board = self.outline()  # board shape
        for z in sorted(self.zones, key=lambda z: -z.priority):  # in fill order
            if len(z.outline) < 3:  # not a polygon
                z.fill = []  # nothing
                continue  # next
            area = Polygon(z.outline).buffer(0)  # zone boundary
            if board is not None:  # stay inside the board
                area = area.intersection(board.buffer(-self.rules.edge_clearance))  # keep the edge clearance
            keep_out, pads_same = [], []  # other copper with clearance, same-net pads
            for shape, net, item in self.copper_items(z.layer):  # copper on this layer
                if item is z:  # itself
                    continue  # skip
                if isinstance(item, Zone) and item.priority < z.priority:  # lower priority pour fills after this one
                    continue  # skip
                if net and net == z.net:  # same net
                    if isinstance(item, tuple):  # a pad: thermal relief
                        pads_same.append(shape)  # remember it
                    continue  # joined, no gap
                keep_out.append(shape.buffer(max(z.clearance, self.rules.clearance) + 0.005, 16))  # gap around other copper (5 micron margin for curve approximation)
            for fp in self.footprints:  # holes need a gap too
                for pad in fp.pads:  # each pad
                    if pad.drill > 0 and pad.kind == "np_thru_hole":  # plain hole
                        keep_out.append(Point(fp.pad_xy(pad)).buffer(pad.drill / 2 + z.clearance, 16))  # gap around the hole
            fill = area.difference(unary_union(keep_out)) if keep_out else area  # pour minus other copper
            if pads_same:  # thermal reliefs: gap ring plus four spokes
                rings, spokes = [], []  # shapes
                for pad in pads_same:  # each same-net pad
                    gap = pad.buffer(self.rules.thermal_gap, 8)  # pad plus gap
                    rings.append(gap.difference(pad))  # the ring to clear
                    c = pad.centroid  # centre
                    x0, y0, x1, y1 = gap.bounds  # extents
                    sw = self.rules.thermal_spoke / 2  # half spoke width
                    spokes += [box(x0, c.y - sw, x1, c.y + sw), box(c.x - sw, y0, c.x + sw, y1)]  # cross spokes
                fill = fill.difference(unary_union(rings)).union(unary_union(spokes).intersection(unary_union(rings)).intersection(area))  # cut rings, add spokes
            fill = fill.buffer(-z.min_width / 2, 8).buffer(z.min_width / 2, 8)  # remove copper thinner than the minimum width
            polys = [fill] if isinstance(fill, Polygon) else [g for g in getattr(fill, "geoms", []) if isinstance(g, Polygon)]  # list of areas
            same_net = unary_union(pads_same + [s for s, n, i in self.copper_items(z.layer) if n == z.net and not isinstance(i, Zone)]) if z.net else None  # same-net copper
            if same_net is None or same_net.is_empty:  # nothing of this net on this layer: every area is an island
                polys = []  # KiCad's default "remove islands" leaves the pour empty
            else:  # remove islands that touch nothing of this net (KiCad's default)
                polys = [p for p in polys if p.intersects(same_net)]  # keep connected areas
            z.fill = [list(p.exterior.coords)[:-1] for p in _fracture(polys) if p.area > 1e-6]  # store as hole-free outlines like KiCad

    # ---- design rules check ---------------------------------------------------------
    def drc(self) -> list[DrcItem]:  # Axiom's own design rules check
        out: list[DrcItem] = []  # results
        r = self.rules  # short name
        board = self.outline()  # board shape
        if board is None:  # no outline
            out.append(DrcItem("error", "no_outline", "Board outline (Edge.Cuts) is missing or not closed"))  # report
        for t in self.tracks:  # track widths
            if t.width + 1e-6 < r.min_track_width:  # too thin
                out.append(DrcItem("error", "track_width", f"Track width {t.width:.3f} mm is below the minimum {r.min_track_width:.3f} mm", t.a, (t.net,)))  # report
        for v in self.vias:  # via sizes
            if v.drill + 1e-6 < r.min_hole:  # hole too small
                out.append(DrcItem("error", "hole_size", f"Via drill {v.drill:.3f} mm is below the minimum {r.min_hole:.3f} mm", v.at, (v.net,)))  # report
            if (v.size - v.drill) / 2 + 1e-6 < r.min_via_annular:  # ring too thin
                out.append(DrcItem("error", "annular_ring", f"Via ring {(v.size - v.drill) / 2:.3f} mm is below the minimum {r.min_via_annular:.3f} mm", v.at, (v.net,)))  # report
        for layer in self.copper:  # clearance per layer
            items = self.copper_items(layer)  # copper here
            shapes = [s for s, _n, _i in items]  # shapes only
            tree = STRtree(shapes) if shapes else None  # spatial index
            seen = set()  # reported pairs
            for i, (shape, net, item) in enumerate(items):  # each item
                for j in (tree.query(shape.buffer(r.clearance)) if tree is not None else []):  # neighbours within reach
                    j = int(j)  # numpy int
                    if j <= i:  # each pair once
                        continue  # skip
                    other, onet, oitem = items[j]  # the neighbour
                    if net and net == onet:  # same net: no clearance needed
                        continue  # skip
                    if isinstance(item, tuple) and isinstance(oitem, tuple) and item[0] is oitem[0]:  # pads of one footprint
                        if net == "" or onet == "":  # unconnected pads keep the library spacing
                            continue  # skip
                    if isinstance(item, Zone) or isinstance(oitem, Zone):  # pours were cut with their own clearance
                        if shape.intersects(other) and net != onet:  # but they must not touch
                            pass  # fall through to the short check
                        else:  # gap is the zone's business
                            continue  # skip
                    d = shape.distance(other)  # gap
                    key = (id(item) if not isinstance(item, tuple) else id(item[1]), id(oitem) if not isinstance(oitem, tuple) else id(oitem[1]))  # pair id
                    if key in seen:  # reported already
                        continue  # skip
                    if d <= 1e-6:  # touching copper of two nets
                        seen.add(key)  # mark
                        c = shape.intersection(other).centroid if shape.intersects(other) else shape.centroid  # where
                        out.append(DrcItem("error", "short", f"Short circuit on {layer}: {_name(item)} ({net or 'no net'}) touches {_name(oitem)} ({onet or 'no net'})", (round(c.x, 3), round(c.y, 3)), (net, onet)))  # report
                    elif d + 1e-6 < r.clearance:  # too close
                        seen.add(key)  # mark
                        c = shape.centroid  # where
                        out.append(DrcItem("error", "clearance", f"Clearance {d:.3f} mm < {r.clearance:.3f} mm on {layer}: {_name(item)} ({net or 'no net'}) and {_name(oitem)} ({onet or 'no net'})", (round(c.x, 3), round(c.y, 3)), (net, onet)))  # report
            if board is not None:  # edge clearance
                edge = board.boundary  # outline lines
                for shape, net, item in items:  # each item
                    if isinstance(item, Zone):  # pours are cut back already
                        continue  # skip
                    if not board.contains(shape):  # outside or crossing the edge
                        c = shape.centroid  # where
                        out.append(DrcItem("error", "outside_board", f"{_name(item)} on {layer} is outside the board outline", (round(c.x, 3), round(c.y, 3)), (net,)))  # report
                    elif shape.distance(edge) + 1e-6 < r.edge_clearance:  # too close to the edge
                        c = shape.centroid  # where
                        out.append(DrcItem("error", "edge_clearance", f"{_name(item)} on {layer} is {shape.distance(edge):.3f} mm from the board edge (minimum {r.edge_clearance:.3f} mm)", (round(c.x, 3), round(c.y, 3)), (net,)))  # report
        for t in self.tracks:  # track ends that touch nothing
            if geom.same(t.a, t.b):  # zero length
                out.append(DrcItem("warning", "track_dangling", f"Zero-length track at ({t.a[0]:.2f}, {t.a[1]:.2f}) on {t.layer}", t.a, (t.net,)))  # report
                continue  # next
            for end in (t.a, t.b):  # both ends
                pt = Point(end)  # the end
                touching = any((o is not t) and o.layer == t.layer and (geom.dist_point_segment(end, o.a, o.b) <= (o.width + t.width) / 2 - 1e-6) for o in self.tracks)  # another track there
                touching = touching or any(math.dist(end, v.at) <= v.size / 2 for v in self.vias)  # a via there
                touching = touching or any((t.layer in p.layers or "*.Cu" in p.layers) and self.pad_shape(f, p).buffer(t.width / 2).contains(pt) for f in self.footprints for p in f.pads)  # a pad there
                if not touching:  # loose end
                    out.append(DrcItem("warning", "track_dangling", f"Track end at ({end[0]:.2f}, {end[1]:.2f}) on {t.layer} is not connected", end, (t.net,)))  # report
        for net, a, b in self.ratsnest():  # missing connections
            out.append(DrcItem("error", "unrouted", f"Unrouted connection on {net} from ({a[0]:.2f}, {a[1]:.2f}) to ({b[0]:.2f}, {b[1]:.2f})", a, (net,)))  # report
        cy = [(f, f.courtyard()) for f in self.footprints]  # courtyards
        for i, (fa, ca) in enumerate(cy):  # each pair of footprints
            for fb, cb in cy[i + 1:]:  # later ones
                if fa.layer == fb.layer and ca.intersection(cb).area > 0.01:  # overlapping on the same side
                    c = ca.intersection(cb).centroid  # where
                    out.append(DrcItem("warning", "courtyard_overlap", f"Courtyards of {fa.ref} and {fb.ref} overlap", (round(c.x, 3), round(c.y, 3))))  # report
        refs: dict[str, int] = {}  # reference counts
        for f in self.footprints:  # duplicates
            refs[f.ref] = refs.get(f.ref, 0) + 1  # count
        for ref, n in refs.items():  # each reference
            if n > 1:  # used twice
                out.append(DrcItem("error", "duplicate_reference", f"Reference {ref} is used by {n} footprints"))  # report
        return out  # every result

    # ---- update from schematic (forward annotation) --------------------------------------
    def update_from_schematic(self, sch, remove_extra: bool = True, apply: bool = True) -> list[EcoChange]:  # bring parts and nets over from a Schematic
        changes: list[EcoChange] = []  # what changes
        parts = {s.ref: s for s in sch.parts() if s.on_board}  # schematic parts by reference
        netlist = sch.netlist()  # net -> [(ref, pin)]
        pin_net = {(ref, pin): net for net, pins in netlist.items() for ref, pin in pins}  # (ref, pin) -> net
        by_path = {f.path: f for f in self.footprints if f.path}  # footprints linked to symbols
        x0, y0, x1, y1 = self.bounds()  # board extents (new parts go to the right of the board, like a placement room)
        cursor = [x1 + 10.0, y0]  # where the next new part goes
        for ref, sym in parts.items():  # each schematic part
            fp = by_path.get(f"/{sym.uuid}") or self.footprint(ref)  # existing footprint
            if fp is None:  # new part
                if not sym.footprint:  # no footprint chosen
                    changes.append(EcoChange("skip", ref, "has no footprint in the schematic"))  # cannot place
                    continue  # next
                lib = self.library.footprint(sym.footprint)  # look it up
                if lib is None:  # unknown footprint
                    changes.append(EcoChange("skip", ref, f"footprint {sym.footprint} not found in the library"))  # cannot place
                    continue  # next
                changes.append(EcoChange("add", ref, f"{sym.value} ({sym.footprint})"))  # note it
                if apply:  # do it
                    w = lib.body[2] - lib.body[0]  # body width
                    h = lib.body[3] - lib.body[1]  # body height
                    fp = self.add_footprint(sym.footprint, ref, sym.value, round(cursor[0] - lib.body[0], 2), round(cursor[1] - lib.body[1], 2), 0.0, "F.Cu", f"/{sym.uuid}")  # place it
                    cursor[1] += h + 2.0  # next row
                    if cursor[1] > y1 + 40:  # column full
                        cursor = [cursor[0] + max(w, 10) + 4.0, y0]  # next column
            else:  # existing part
                if fp.ref != ref:  # renamed
                    changes.append(EcoChange("update", fp.ref, f"reference -> {ref}"))  # note it
                if fp.value != sym.value:  # new value
                    changes.append(EcoChange("update", ref, f"value {fp.value} -> {sym.value}"))  # note it
                if sym.footprint and fp.lib_id != sym.footprint:  # new footprint
                    changes.append(EcoChange("update", ref, f"footprint {fp.lib_id} -> {sym.footprint}"))  # note it
                if apply:  # do it
                    fp.ref, fp.value, fp.path = ref, sym.value, f"/{sym.uuid}"  # update fields
                    if sym.footprint and fp.lib_id != sym.footprint and self.library.footprint(sym.footprint):  # swap the footprint, keep the place
                        new = _footprint_from_lib(self.library.footprint(sym.footprint), ref, sym.value, fp.x, fp.y, fp.rot)  # new footprint
                        new.uuid, new.path = fp.uuid, fp.path  # keep identity
                        if fp.layer == "B.Cu":  # bottom side
                            self.flip(new)  # flip it too
                        self.footprints[self.footprints.index(fp)] = new  # replace
                        fp = new  # continue with the new one
            if fp is not None and apply:  # assign pad nets
                for pad in fp.pads:  # each pad
                    net = pin_net.get((ref, pad.number), "")  # its net
                    if pad.net != net:  # changed
                        pad.net = net  # assign it
                        if net:  # only real nets are worth listing
                            changes.append(EcoChange("net", f"{ref}.{pad.number}", f"-> {net}"))  # note it
            elif fp is not None:  # preview only: list net changes
                for pad in fp.pads:  # each pad
                    net = pin_net.get((ref, pad.number), "")  # its net
                    if pad.net != net and net:  # changed
                        changes.append(EcoChange("net", f"{ref}.{pad.number}", f"-> {net}"))  # note it
        if remove_extra:  # parts deleted from the schematic
            for fp in list(self.footprints):  # each footprint
                linked = fp.ref in parts or any(f"/{s.uuid}" == fp.path for s in parts.values())  # still in the schematic
                if not linked and not fp.lib_id.startswith("MountingHole"):  # gone (mounting holes are board-only)
                    changes.append(EcoChange("remove", fp.ref, f"not in the schematic any more ({fp.value})"))  # note it
                    if apply:  # do it
                        self.footprints.remove(fp)  # delete it
        if apply:  # rebuild the net list and drop copper of deleted nets from the list of names
            used = {p.net for f in self.footprints for p in f.pads if p.net} | {t.net for t in self.tracks if t.net} | {v.net for v in self.vias if v.net} | {z.net for z in self.zones if z.net}  # nets in use
            self.nets = [""] + sorted(used)  # renumber
        return changes  # list for the ECO dialog

    # ---- snapshots (undo) -------------------------------------------------------------
    def snapshot(self) -> dict:  # copy of every editable list
        return copy.deepcopy({k: getattr(self, k) for k in ("footprints", "tracks", "vias", "zones", "edges", "nets", "other", "copper")} | {"rules": self.rules})  # deep copy

    def restore(self, snap: dict) -> None:  # go back to a snapshot
        for k, v in copy.deepcopy(snap).items():  # each list
            setattr(self, k, v)  # put it back

    # ---- KiCad files -------------------------------------------------------------------
    @classmethod  # alternative constructor
    def load(cls, path: Path, library: Library | None = None) -> "Board":  # read a .kicad_pcb file
        b = cls(library)  # empty board
        tree = sexpr.parse(Path(path).read_text(encoding="utf-8"))  # parse
        if sexpr.head(tree) != "kicad_pcb":  # wrong file
            raise ValueError(f"{Path(path).name} is not a KiCad board")  # clear error
        b.file_version = max(PCB_FILE_VERSION, int(sexpr.value(tree, "version", PCB_FILE_VERSION)))  # keep newer formats newer
        b.nets = [""]  # net table
        codes: dict[int, str] = {0: ""}  # code -> name
        for child in tree[1:]:  # every top-level item
            h = sexpr.head(child)  # keyword
            if h == "general":  # thickness
                b.thickness = float(sexpr.value(child, "thickness", 1.6))  # keep it
            elif h == "layers":  # copper stack
                b.copper = [str(l[1]) for l in child[1:] if isinstance(l, list) and str(l[1]).endswith(".Cu")]  # copper layers in order
                b.copper = sorted(b.copper, key=lambda n: COPPER.index(n) if n in COPPER else 50)  # front, inner, back
            elif h == "net":  # net table entry
                codes[int(child[1])] = str(child[2])  # remember
                if str(child[2]) and str(child[2]) not in b.nets:  # real net
                    b.nets.append(str(child[2]))  # add it
            elif h in ("footprint", "module"):  # part
                b.footprints.append(_read_footprint(child))  # parse it
            elif h == "segment":  # track
                b.tracks.append(Track(_xy(sexpr.find(child, "start")), _xy(sexpr.find(child, "end")), float(sexpr.value(child, "width", 0.25)), str(sexpr.value(child, "layer", "F.Cu")), codes.get(int(sexpr.value(child, "net", 0)), ""), _id(child)))  # keep it
            elif h == "via":  # via
                layers = sexpr.find(child, "layers") or [None, "F.Cu", "B.Cu"]  # span
                b.vias.append(Via(_xy(sexpr.find(child, "at")), float(sexpr.value(child, "size", 0.8)), float(sexpr.value(child, "drill", 0.4)), codes.get(int(sexpr.value(child, "net", 0)), ""), (str(layers[1]), str(layers[-1])), _id(child)))  # keep it
            elif h == "zone":  # pour
                b.zones.append(_read_zone(child, codes))  # parse it
            elif h in ("gr_line", "gr_rect", "gr_poly", "gr_arc", "gr_circle") and str(sexpr.value(child, "layer", "")) == "Edge.Cuts":  # outline
                b.edges += _read_edge(child)  # parse it
            elif h in ("version", "generator", "generator_version", "paper", "setup"):  # written fresh on save
                continue  # skip
            else:  # text, drawings, groups, dimensions ...
                b.other.append(child)  # keep untouched
        pro = Path(path).with_suffix(".kicad_pro")  # project file with the rules
        if pro.exists():  # rules saved
            b.rules = _read_rules(pro, b.rules)  # load them
        return b  # loaded board

    def to_tree(self) -> list:  # whole board as an S-expression
        tree = [S("kicad_pcb"), [S("version"), self.file_version], [S("generator"), S("pcbnew")], [S("general"), [S("thickness"), self.thickness]], [S("paper"), "A4"]]  # header
        layers = [S("layers")]  # layer table
        for name in self.copper:  # copper first
            layers.append([LAYER_IDS[name], name, S("signal")])  # copper layer
        for name, lid in LAYER_IDS.items():  # then the technical layers
            if not name.endswith(".Cu"):  # non-copper
                layers.append([lid, name, S("user"), USER_NAMES[name]] if name in USER_NAMES else [lid, name, S("user")])  # user layer
        tree.append(layers)  # add the table
        tree.append([S("setup"), [S("pad_to_mask_clearance"), 0]])  # minimal setup (KiCad fills defaults)
        used = {p.net for f in self.footprints for p in f.pads} | {t.net for t in self.tracks} | {v.net for v in self.vias} | {z.net for z in self.zones}  # nets in use
        for n in used:  # make sure every used net has a code
            if n:  # real net
                self.net_code(n)  # add if missing
        for code, name in enumerate(self.nets):  # net table
            tree.append([S("net"), code, name])  # entry
        for fp in self.footprints:  # parts
            tree.append(_write_footprint(fp, self))  # node
        for e in self.edges:  # outline
            tree.append([S("gr_line"), [S("start"), *e.a], [S("end"), *e.b], [S("stroke"), [S("width"), 0.1], [S("type"), S("default")]], [S("layer"), "Edge.Cuts"], [S("tstamp"), e.uuid]])  # line
        tree += self.other  # drawings kept as they were
        for t in self.tracks:  # tracks
            tree.append([S("segment"), [S("start"), *t.a], [S("end"), *t.b], [S("width"), t.width], [S("layer"), t.layer], [S("net"), self.net_code(t.net)], [S("tstamp"), t.uuid]])  # segment
        for v in self.vias:  # vias
            tree.append([S("via"), [S("at"), *v.at], [S("size"), v.size], [S("drill"), v.drill], [S("layers"), *v.layers], [S("net"), self.net_code(v.net)], [S("tstamp"), v.uuid]])  # via
        for z in self.zones:  # pours
            tree.append(_write_zone(z, self))  # zone
        return tree  # whole file

    def save(self, path: Path) -> Path:  # write the .kicad_pcb and the rules into the .kicad_pro
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        path.write_text(sexpr.dump(self.to_tree()) + "\n", encoding="utf-8")  # write the board
        _write_rules(path.with_suffix(".kicad_pro"), self.rules)  # write the rules
        return path  # written file


# ---------------------------------------------------------------- helpers
def _name(item) -> str:  # short description of a copper item for messages
    if isinstance(item, tuple):  # pad
        return f"pad {item[0].ref}.{item[1].number}"  # e.g. pad R1.2
    if isinstance(item, Track):  # track
        return "track"  # plain
    if isinstance(item, Via):  # via
        return "via"  # plain
    if isinstance(item, Zone):  # pour
        return "pour"  # plain
    return "item"  # anything else


def _fracture(polys: list[Polygon], depth: int = 0) -> list[Polygon]:  # turn polygons with holes into hole-free pieces (KiCad stores fills without holes)
    out = []  # results
    for p in polys:  # each polygon
        if not p.interiors:  # no holes
            out.append(p)  # keep it
            continue  # next
        _x0, y0, _x1, y1 = p.bounds  # extents
        if depth < 8:  # normal way: thin slits, like KiCad's fracture
            cuts = []  # thin slits from each hole up to the outside
            for ring in p.interiors:  # each hole
                x, y = min(ring.coords, key=lambda c: (c[1], c[0]))  # its top-most point (y down: smallest y)
                cuts.append(box(x - 1e-4, y0 - 1, x + 1e-4, y + 1e-3))  # slit up to the edge, reaching just into the hole
            pieces = p.difference(unary_union(cuts))  # cut the slits
        else:  # slits did not open every hole (rounding): split straight through the first hole instead
            cx = p.interiors[0].centroid.x  # a line through the middle of that hole
            pieces = [p.intersection(box(_x0 - 1, y0 - 1, cx, y1 + 1)), p.intersection(box(cx, y0 - 1, _x1 + 1, y1 + 1))]  # left and right halves (kept apart)
        parts = pieces if isinstance(pieces, list) else [pieces]  # one or two results
        geoms = [g for part in parts for g in ([part] if isinstance(part, Polygon) else list(getattr(part, "geoms", [])))]  # flat list of pieces
        for g in geoms:  # each piece
            if isinstance(g, Polygon) and not g.is_empty:  # real area
                out += _fracture([g], depth + 1) if g.interiors else [g]  # repeat if holes remain
    return out  # hole-free polygons


def _xy(node: list | None) -> tuple[float, float]:  # (start x y) -> (x, y)
    return (float(node[1]), float(node[2])) if node else (0.0, 0.0)  # two numbers


def _id(node: list) -> str:  # tstamp (KiCad 7) or uuid (KiCad 8+)
    return str(sexpr.value(node, "uuid") or sexpr.value(node, "tstamp") or new_uuid())  # whichever is there


def _footprint_from_lib(lib: LibFootprint, ref: str, value: str, x: float, y: float, rot: float) -> Footprint:  # a placed copy of a library footprint
    pads = [Pad(p.number, p.kind, p.shape, p.x, p.y, p.w, p.h, (p.angle + rot) % 360, p.drill, p.layers) for p in lib.pads]  # pads with absolute angles
    raw = copy.deepcopy(lib.raw)  # drawing
    return Footprint(lib.lib_id, ref, value, x, y, rot, "F.Cu", pads, raw, new_uuid(), "", False, lib.body, lib.height_mm)  # placed footprint


def _flip_node(node: list) -> list:  # mirror a footprint's drawing top to bottom and swap its layers
    node = copy.deepcopy(node)  # do not change the original

    def walk(n: list) -> None:  # visit every list
        h = sexpr.head(n)  # keyword
        for i, c in enumerate(n):  # children
            if isinstance(c, list):  # nested list
                ch = sexpr.head(c)  # keyword
                if ch in ("start", "end", "center", "mid", "xy") and len(c) >= 3 and h != "pad":  # drawing points
                    c[2] = -float(c[2])  # mirror y
                elif ch == "at" and h in ("fp_text", "property") and len(c) >= 3:  # text positions
                    c[2] = -float(c[2])  # mirror y
                elif ch == "layer" and len(c) > 1:  # one layer
                    c[1] = flip_layer(str(c[1]))  # other side
                elif ch == "layers":  # several layers
                    for k in range(1, len(c)):  # each one
                        c[k] = flip_layer(str(c[k]))  # other side
                if ch not in ("pad",):  # pads are rebuilt from Pad records on write
                    walk(c)  # go deeper
    walk(node)  # start at the top
    return node  # mirrored drawing


def _read_footprint(node: list) -> Footprint:  # (footprint ...) -> Footprint
    at = sexpr.find(node, "at") or [None, 0, 0]  # position
    rot = float(at[3]) if len(at) > 3 else 0.0  # rotation
    ref = sexpr.prop(node, "Reference") or next((str(t[2]) for t in sexpr.find_all(node, "fp_text") if str(t[1]) == "reference"), "")  # KiCad 8 property or KiCad 7 text
    val = sexpr.prop(node, "Value") or next((str(t[2]) for t in sexpr.find_all(node, "fp_text") if str(t[1]) == "value"), "")  # same for the value
    lib = footprint_from_node(node, str(node[1]))  # pads and outline in local coordinates
    pads = []  # placed pads
    for lp, pn in zip(lib.pads, sexpr.find_all(node, "pad")):  # library view and raw node side by side
        net = sexpr.find(pn, "net")  # (net 3 "NAME")
        pads.append(Pad(lp.number, lp.kind, lp.shape, lp.x, lp.y, lp.w, lp.h, lp.angle, lp.drill, lp.layers, str(net[2]) if net and len(net) > 2 else ""))  # placed pad (file angles are absolute already)
    for lp, pad in zip(lib.pads, pads):  # pad local positions in files are relative to the unrotated footprint
        pad.lx, pad.ly = lp.x, lp.y  # keep them
    fp = Footprint(str(node[1]), ref, val, float(at[1]), float(at[2]), rot, str(sexpr.value(node, "layer", "F.Cu")), pads, node, _id(node), str(sexpr.value(node, "path", "")), S("locked") in node or str(sexpr.value(node, "locked", "no")) == "yes", lib.body, lib.height_mm)  # record
    return fp  # finished


def _write_footprint(fp: Footprint, board: Board) -> list:  # Footprint -> (footprint ...) node in KiCad 7 style
    keep = [c for c in fp.raw[2:] if isinstance(c, list) and sexpr.head(c) not in ("layer", "at", "pad", "tstamp", "uuid", "path", "property", "fp_text", "locked", "placed", "tedit", "version", "generator")]  # drawing kept from the library or the file
    node = [S("footprint"), fp.lib_id]  # head
    if fp.locked:  # locked part
        node.append(S("locked"))  # flag
    node += [[S("layer"), fp.layer], [S("tstamp"), fp.uuid], [S("at"), fp.x, fp.y, fp.rot] if fp.rot else [S("at"), fp.x, fp.y]]  # side, id and place
    if fp.path:  # linked to a schematic symbol
        node.append([S("path"), fp.path])  # link
    silk, fab = ("F.SilkS", "F.Fab") if fp.layer == "F.Cu" else ("B.SilkS", "B.Fab")  # text layers
    texts = {str(t[1]): t for t in sexpr.find_all(fp.raw, "fp_text")}  # KiCad 7 texts
    props = {str(p[1]): p for p in sexpr.find_all(fp.raw, "property")}  # KiCad 8 fields
    for kind, val, layer, dy in (("reference", fp.ref, silk, -1), ("value", fp.value, fab, 1)):  # the two main texts
        src = texts.get(kind) or props.get(kind.capitalize())  # existing text node
        pos = sexpr.find(src, "at") if src else None  # its position
        tx, ty = (float(pos[1]), float(pos[2])) if pos else (0.0, dy * ((fp.body[3] - fp.body[1]) / 2 + 1.0))  # local position
        eff = copy.deepcopy(sexpr.find(src, "effects")) if src and sexpr.find(src, "effects") else [S("effects"), [S("font"), [S("size"), 1, 1], [S("thickness"), 0.15]]]  # text style
        if fp.layer == "B.Cu" and not any(isinstance(c, list) and sexpr.head(c) == "justify" for c in eff):  # bottom text reads mirrored
            eff.append([S("justify"), S("mirror")])  # mirror flag
        node.append([S("fp_text"), S(kind), val, [S("at"), tx, ty, fp.rot] if fp.rot else [S("at"), tx, ty], [S("layer"), layer], eff, [S("tstamp"), new_uuid()]])  # text node
    for c in keep:  # drawing
        c = _strip_ids(copy.deepcopy(c))  # KiCad 7 uses tstamp
        node.append(c)  # add it
    for pad in fp.pads:  # pads rebuilt from records
        pn = [S("pad"), pad.number, S(pad.kind), S(pad.shape), [S("at"), pad.lx, pad.ly, pad.angle] if pad.angle else [S("at"), pad.lx, pad.ly], [S("size"), pad.w, pad.h]]  # head
        if pad.drill:  # drilled
            pn.append([S("drill"), pad.drill])  # hole
        pn.append([S("layers"), *pad.layers])  # layers
        if pad.shape == "roundrect":  # rounded corners
            pn.append([S("roundrect_rratio"), 0.25])  # KiCad default ratio
        if pad.net:  # connected
            pn.append([S("net"), board.net_code(pad.net), pad.net])  # net
        pn.append([S("tstamp"), new_uuid()])  # id
        node.append(pn)  # add it
    return node  # finished


def _strip_ids(node: list) -> list:  # uuid -> tstamp everywhere inside a node (KiCad 7 spelling)
    for i, c in enumerate(node):  # children
        if isinstance(c, list):  # nested
            if sexpr.head(c) == "uuid":  # KiCad 8 id
                node[i] = [S("tstamp"), c[1]]  # KiCad 7 id
            else:  # other list
                _strip_ids(c)  # go deeper
    return node  # same node


def _read_zone(node: list, codes: dict[int, str]) -> Zone:  # (zone ...) -> Zone
    net = codes.get(int(sexpr.value(node, "net", 0)), str(sexpr.value(node, "net_name", "")))  # its net
    layer = str(sexpr.value(node, "layer", "F.Cu"))  # its layer
    poly = sexpr.find(node, "polygon")  # boundary
    pts = [_xy(p) for p in sexpr.find_all(sexpr.find(poly, "pts") or [], "xy")] if poly else []  # boundary points
    cp = sexpr.find(node, "connect_pads")  # clearance lives here
    clearance = float(sexpr.value(cp, "clearance", 0.3)) if cp else 0.3  # gap
    fills = [[_xy(p) for p in sexpr.find_all(sexpr.find(f, "pts") or [], "xy")] for f in sexpr.find_all(node, "filled_polygon")]  # filled areas
    return Zone(net, layer, pts, clearance, float(sexpr.value(node, "min_thickness", 0.25)), int(sexpr.value(node, "priority", 0)), fills, _id(node))  # record


def _write_zone(z: Zone, board: Board) -> list:  # Zone -> (zone ...) node
    node = [S("zone"), [S("net"), board.net_code(z.net)], [S("net_name"), z.net], [S("layer"), z.layer], [S("tstamp"), z.uuid], [S("hatch"), S("edge"), 0.5]]  # head
    if z.priority:  # fill order
        node.append([S("priority"), z.priority])  # priority
    node += [[S("connect_pads"), [S("clearance"), z.clearance]], [S("min_thickness"), z.min_width], [S("filled_areas_thickness"), S("no")], [S("fill"), S("yes"), [S("thermal_gap"), board.rules.thermal_gap], [S("thermal_bridge_width"), board.rules.thermal_spoke]]]  # settings
    node.append([S("polygon"), [S("pts"), *[[S("xy"), round(x, 4), round(y, 4)] for x, y in z.outline]]])  # boundary
    for f in z.fill:  # filled areas
        node.append([S("filled_polygon"), [S("layer"), z.layer], [S("pts"), *[[S("xy"), round(x, 4), round(y, 4)] for x, y in f]]])  # one area
    return node  # finished


def _read_edge(node: list) -> list[EdgeLine]:  # Edge.Cuts drawing -> outline lines
    h = sexpr.head(node)  # kind
    if h == "gr_line":  # straight line
        return [EdgeLine(_xy(sexpr.find(node, "start")), _xy(sexpr.find(node, "end")), _id(node))]  # one line
    if h == "gr_rect":  # rectangle
        (x0, y0), (x1, y1) = _xy(sexpr.find(node, "start")), _xy(sexpr.find(node, "end"))  # corners
        pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]  # four corners
        return [EdgeLine(pts[i], pts[(i + 1) % 4]) for i in range(4)]  # four lines
    if h == "gr_poly":  # polygon
        pts = [_xy(p) for p in sexpr.find_all(sexpr.find(node, "pts") or [], "xy")]  # points
        return [EdgeLine(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]  # closed loop
    if h == "gr_circle":  # round board or hole
        c, e = _xy(sexpr.find(node, "center")), _xy(sexpr.find(node, "end"))  # centre and rim point
        r = math.dist(c, e)  # radius
        pts = [(c[0] + r * math.cos(2 * math.pi * i / 48), c[1] + r * math.sin(2 * math.pi * i / 48)) for i in range(48)]  # 48-sided approximation
        return [EdgeLine(pts[i], pts[(i + 1) % 48]) for i in range(48)]  # closed loop (saved back as lines)
    if h == "gr_arc":  # arc: approximate with short lines
        a, m, b = _xy(sexpr.find(node, "start")), _xy(sexpr.find(node, "mid") or sexpr.find(node, "start")), _xy(sexpr.find(node, "end"))  # three points
        pts = _arc_points(a, m, b)  # points along the arc
        return [EdgeLine(p, q) for p, q in zip(pts, pts[1:])]  # chords
    return []  # unknown


def _arc_points(a, m, b, n: int = 12) -> list[tuple[float, float]]:  # points along a three-point arc
    ax, ay = a  # start
    bx, by = m  # middle
    cx, cy = b  # end
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))  # circle determinant
    if abs(d) < 1e-9:  # straight
        return [a, b]  # a line
    ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / d  # centre x
    uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / d  # centre y
    r = math.dist((ux, uy), a)  # radius
    t0, t1, tm = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, b, m))  # angles
    sweep = (t1 - t0) % (2 * math.pi)  # positive sweep
    if not (0 <= (tm - t0) % (2 * math.pi) <= sweep):  # middle point is on the other way round
        sweep -= 2 * math.pi  # go the other way
    return [(ux + r * math.cos(t0 + sweep * i / n), uy + r * math.sin(t0 + sweep * i / n)) for i in range(n + 1)]  # points


def _read_rules(pro: Path, base: Rules) -> Rules:  # design rules from a .kicad_pro file
    try:  # the file may be odd
        data = json.loads(pro.read_text(encoding="utf-8"))  # parse
    except (OSError, ValueError):  # unreadable
        return base  # keep defaults
    rules = (data.get("board", {}).get("design_settings", {}) or {}).get("rules", {})  # KiCad's rule block
    nc = ((data.get("net_settings", {}) or {}).get("classes") or [{}])[0]  # default net class
    r = copy.copy(base)  # start from the defaults
    r.clearance = float(nc.get("clearance", rules.get("min_clearance", r.clearance)))  # copper gap
    r.track_width = float(nc.get("track_width", r.track_width))  # default width
    r.via_size = float(nc.get("via_diameter", r.via_size))  # via size
    r.via_drill = float(nc.get("via_drill", r.via_drill))  # via drill
    r.min_track_width = float(rules.get("min_track_width", r.min_track_width))  # thinnest track
    r.min_via_annular = float(rules.get("min_via_annular_width", r.min_via_annular))  # thinnest ring
    r.min_hole = float(rules.get("min_through_hole_diameter", r.min_hole))  # smallest hole
    r.edge_clearance = float(rules.get("min_copper_edge_clearance", r.edge_clearance))  # edge gap
    return r  # loaded rules


def _write_rules(pro: Path, r: Rules) -> None:  # store the rules where KiCad keeps them (other project settings are kept)
    try:  # existing project file
        data = json.loads(pro.read_text(encoding="utf-8")) if pro.exists() else {}  # parse
    except ValueError:  # broken file
        data = {}  # start fresh
    data.setdefault("meta", {"filename": pro.name, "version": 1})  # KiCad header
    ds = data.setdefault("board", {}).setdefault("design_settings", {})  # board settings
    ds.setdefault("defaults", {})  # KiCad expects this block
    ds["rules"] = {**ds.get("rules", {}), "min_clearance": r.clearance, "min_track_width": r.min_track_width, "min_via_annular_width": r.min_via_annular, "min_through_hole_diameter": r.min_hole, "min_copper_edge_clearance": r.edge_clearance}  # rule values
    ns = data.setdefault("net_settings", {})  # net classes
    classes = ns.get("classes") or [{"name": "Default"}]  # default class first
    classes[0].update({"name": "Default", "clearance": r.clearance, "track_width": r.track_width, "via_diameter": r.via_size, "via_drill": r.via_drill})  # default class values
    ns["classes"] = classes  # store
    pro.write_text(json.dumps(data, indent=2), encoding="utf-8")  # write it
