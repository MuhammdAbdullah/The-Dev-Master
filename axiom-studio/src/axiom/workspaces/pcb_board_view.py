"""PCB editor canvas: place and move footprints, interactive routing with clearance, vias, board outline, copper pours and layers."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # distances

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer  # geometry, flags, timers
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF  # drawing
from PySide6.QtWidgets import QGraphicsItem  # scene item
from shapely.geometry import Point, Polygon  # hit tests

from ..engines.eda import geom, router  # point helpers and the router
from ..engines.eda.board import Board, Footprint, Track, Via, Zone  # document items
from ..engines.eda.library import footprint_from_node  # footprint drawing
from .pcb_view_base import EditorView  # shared canvas

LAYER_COLOURS = {  # familiar PCB colours on black
    "F.Cu": "#FF0000", "In1.Cu": "#C2C200", "In2.Cu": "#00C060", "In3.Cu": "#C080FF", "In4.Cu": "#FF8000", "B.Cu": "#3B6BFF",
    "F.SilkS": "#FFFF00", "B.SilkS": "#A0A000", "Edge.Cuts": "#FF00FF", "F.CrtYd": "#808080", "B.CrtYd": "#606060", "Multi": "#C0C0C0",
}  # end colours
LAYER_TITLES = {"F.Cu": "Top Layer", "In1.Cu": "Mid Layer 1", "In2.Cu": "Mid Layer 2", "In3.Cu": "Mid Layer 3", "In4.Cu": "Mid Layer 4", "B.Cu": "Bottom Layer", "F.SilkS": "Top Overlay", "B.SilkS": "Bottom Overlay", "Edge.Cuts": "Board outline", "Multi": "Multi-Layer"}  # familiar layer names
CONFLICT_MODES = ("walkaround", "stop", "ignore")  # routing conflict resolution (push is planned)
WIDTHS = (0.15, 0.2, 0.25, 0.4, 0.6, 1.0)  # favourite track widths (mm)


def _qpoly(shape) -> list[QPolygonF]:  # shapely polygon(s) -> Qt polygons (outer rings)
    geoms = [shape] if isinstance(shape, Polygon) else list(getattr(shape, "geoms", []))  # list
    return [QPolygonF([QPointF(x, y) for x, y in g.exterior.coords]) for g in geoms if isinstance(g, Polygon) and not g.is_empty]  # rings


class BoardItem(QGraphicsItem):  # paints the whole board in one pass (fast for hundreds of items)
    """Board area, pours, tracks, pads, vias, silkscreen, outline, ratsnest and the routing preview."""  # class purpose

    def __init__(self, view: "BoardView") -> None:  # build
        super().__init__()  # Qt item setup
        self.view = view  # owner

    def boundingRect(self) -> QRectF:  # everything on the board, plus parts waiting beside it
        x0, y0, x1, y1 = self.view.board.bounds()  # outline
        for f in self.view.board.footprints:  # parts may sit outside the board
            x0, y0, x1, y1 = min(x0, f.x - 10), min(y0, f.y - 10), max(x1, f.x + 10), max(y1, f.y + 10)  # grow
        return QRectF(x0 - 5, y0 - 5, x1 - x0 + 10, y1 - y0 + 10)  # padded

    def paint(self, p: QPainter, _opt, _w=None) -> None:  # draw everything
        v, b = self.view, self.view.board  # short names
        shape = b.outline()  # board shape
        if shape is not None:  # board area is black, outside is grey like the familiar tool
            path = QPainterPath()  # board path
            for poly in _qpoly(shape):  # outer ring
                path.addPolygon(poly)  # add it
            for ring in shape.interiors if isinstance(shape, Polygon) else []:  # cut-outs
                path.addPolygon(QPolygonF([QPointF(x, y) for x, y in ring.coords]))  # add the hole
            p.fillPath(path, QColor("#000000"))  # black board
        order = [l for l in b.copper if l != v.layer] + [v.layer]  # current layer drawn last (on top)
        if b.copper[-1] in order and v.layer != b.copper[-1]:  # bottom layer under everything else
            order.remove(b.copper[-1])  # take it out
            order.insert(0, b.copper[-1])  # draw it first
        for layer in order:  # each copper layer
            if layer not in v.visible:  # hidden layer
                continue  # skip
            dim = v.single_layer and layer != v.layer  # single-layer mode greys other layers
            col = QColor("#3A3A3A" if dim else LAYER_COLOURS.get(layer, "#C0C0C0"))  # layer colour
            for z in b.zones:  # pours
                if z.layer != layer:  # other layer
                    continue  # skip
                fill = QColor(col)  # copy
                fill.setAlpha(110)  # see-through pour
                for poly in z.fill:  # filled areas
                    p.setPen(Qt.NoPen)  # no outline
                    p.setBrush(fill)  # fill
                    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in poly]))  # area
                sel = any(s is z for s in v.selected)  # selected
                p.setBrush(Qt.NoBrush)  # outline only
                p.setPen(QPen(QColor("#FFFFFF") if sel else col, 0.15, Qt.DashLine))  # boundary
                p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in z.outline]))  # boundary
            for t in b.tracks:  # tracks
                if t.layer != layer:  # other layer
                    continue  # skip
                hl = any(s is t for s in v.selected) or (v.highlight_net and t.net == v.highlight_net)  # highlighted
                p.setPen(QPen(QColor("#FFFFFF") if hl else col, t.width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))  # track pen
                p.drawLine(QPointF(*t.a), QPointF(*t.b))  # track
            for f in b.footprints:  # SMD pads on this layer
                for pad in f.pads:  # each pad
                    if pad.kind == "smd" and layer in pad.layers:  # SMD on this layer
                        hl = any(s is f for s in v.selected) or (v.highlight_net and pad.net == v.highlight_net)  # highlighted
                        p.setPen(Qt.NoPen)  # no outline
                        p.setBrush(QColor("#FFFFFF") if hl else col)  # pad colour
                        for poly in _qpoly(b.pad_shape(f, pad)):  # pad shape
                            p.drawPolygon(poly)  # draw it
        multi = QColor(LAYER_COLOURS["Multi"])  # through-hole colour
        for f in b.footprints:  # through-hole pads on every layer
            for pad in f.pads:  # each pad
                if pad.kind in ("thru_hole", "np_thru_hole"):  # drilled
                    hl = any(s is f for s in v.selected) or (v.highlight_net and pad.net == v.highlight_net)  # highlighted
                    p.setPen(Qt.NoPen)  # no outline
                    if pad.kind == "thru_hole":  # plated pad
                        p.setBrush(QColor("#FFFFFF") if hl else multi)  # silver
                        for poly in _qpoly(b.pad_shape(f, pad)):  # shape
                            p.drawPolygon(poly)  # draw
                    x, y = f.pad_xy(pad)  # centre
                    p.setBrush(QColor("#2B2B2B"))  # hole
                    p.drawEllipse(QPointF(x, y), pad.drill / 2, pad.drill / 2)  # drill
        for via in b.vias:  # vias
            hl = any(s is via for s in v.selected) or (v.highlight_net and via.net == v.highlight_net)  # highlighted
            p.setPen(Qt.NoPen)  # no outline
            p.setBrush(QColor("#FFFFFF") if hl else QColor("#C8A848"))  # via copper (gold-ish so it stands out)
            p.drawEllipse(QPointF(*via.at), via.size / 2, via.size / 2)  # ring
            p.setBrush(QColor("#2B2B2B"))  # hole
            p.drawEllipse(QPointF(*via.at), via.drill / 2, via.drill / 2)  # hole
        font = QFont("Arial")  # silkscreen text
        font.setPixelSize(1)  # 1 mm text
        p.setFont(font)  # use it
        for f in b.footprints:  # silkscreen and designators
            silk = "F.SilkS" if f.layer == "F.Cu" else "B.SilkS"  # overlay layer
            if silk not in v.visible:  # hidden overlay
                continue  # skip
            sel = any(s is f for s in v.selected)  # selected
            col = QColor("#FFFFFF") if sel else QColor(LAYER_COLOURS[silk])  # colour
            p.setPen(QPen(col, 0.12))  # silk pen
            for layer, a, c in v.footprint_lines(f):  # library drawing
                if layer.endswith("SilkS") or layer.endswith("CrtYd") and sel:  # silkscreen, and the courtyard when selected
                    pa, pc = geom.rotate(*a, f.rot), geom.rotate(*c, f.rot)  # turn with the part
                    p.drawLine(QPointF(f.x + pa[0], f.y + pa[1]), QPointF(f.x + pc[0], f.y + pc[1]))  # line
            if sel or not any(l[0].endswith("SilkS") for l in v.footprint_lines(f)):  # no silk drawing: show the body box
                p.setPen(QPen(col, 0.08, Qt.DashLine))  # dashed
                p.setBrush(Qt.NoBrush)  # outline only
                p.drawPolygon(_qpoly(f.courtyard())[0])  # courtyard
            p.setPen(col)  # text colour
            x0, y0, x1, y1 = f.courtyard().bounds  # extents
            p.drawText(QPointF(x0, y0 - 0.3), f.ref)  # designator above the part
        if "Edge.Cuts" in v.visible:  # outline
            p.setPen(QPen(QColor(LAYER_COLOURS["Edge.Cuts"]), 0.15))  # pen
            for e in b.edges:  # each line
                p.drawLine(QPointF(*e.a), QPointF(*e.b))  # line
        if v.show_ratsnest:  # missing connections
            p.setPen(QPen(QColor("#D0D0D0"), 0))  # hairline
            for net, a, c in v.ratsnest:  # each line
                if v.highlight_net and net == v.highlight_net:  # highlighted
                    p.setPen(QPen(QColor("#FFFFFF"), 0.1))  # thicker
                p.drawLine(QPointF(*a), QPointF(*c))  # line
                p.setPen(QPen(QColor("#D0D0D0"), 0))  # back to hairline
        if v.preview:  # routing preview
            col = QColor(LAYER_COLOURS.get(v.layer, "#FFFFFF"))  # layer colour
            col.setAlpha(200)  # a bit see-through
            bad = v.preview_bad  # collides
            p.setPen(QPen(QColor("#FFFFFF") if not bad else QColor("#FF4040"), v.width + 0.05, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))  # outline
            for a, c in zip(v.preview, v.preview[1:]):  # legs
                p.drawLine(QPointF(*a), QPointF(*c))  # outline
            p.setPen(QPen(col, v.width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))  # track colour
            for a, c in zip(v.preview, v.preview[1:]):  # legs
                p.drawLine(QPointF(*a), QPointF(*c))  # track
        if v.poly_pts:  # pour or outline being drawn
            p.setPen(QPen(QColor("#FFFFFF"), 0.1, Qt.DashLine))  # dashed
            pts = v.poly_pts + [v.cursor]  # corners plus the pointer
            for a, c in zip(pts, pts[1:]):  # legs
                p.drawLine(QPointF(*a), QPointF(*c))  # line
        if v.drc_markers:  # DRC results
            p.setPen(QPen(QColor("#00FF00"), 0.15))  # green markers like the familiar tool
            p.setBrush(Qt.NoBrush)  # outline only
            for x, y in v.drc_markers:  # each marker
                p.drawEllipse(QPointF(x, y), 0.8, 0.8)  # circle
        if v.measure:  # measuring
            a, c = v.measure  # two points
            p.setPen(QPen(QColor("#FFFFFF"), 0.08))  # pen
            p.drawLine(QPointF(*a), QPointF(*c))  # line
            p.drawText(QPointF((a[0] + c[0]) / 2, (a[1] + c[1]) / 2 - 0.5), f"{math.dist(a, c):.3f} mm")  # length


class BoardView(EditorView):  # the PCB canvas
    """Tools: select/move, interactive route, via, board outline, pour, measure. Familiar modal keys while routing and moving."""  # class purpose

    background = "#3C3C3C"  # grey outside the board, black inside (drawn by BoardItem)
    grid_colour = "#4A4A4A"  # faint grid

    def __init__(self, board: Board) -> None:  # build
        super().__init__()  # canvas setup
        self.board = board  # document
        self.grid = 0.25  # placement grid (mm)
        self.tool = "select"  # current tool
        self.layer = "F.Cu"  # current layer (bottom tabs)
        self.visible = set(board.copper) | {"F.SilkS", "B.SilkS", "Edge.Cuts"}  # visible layers
        self.single_layer = False  # Shift+S mode
        self.show_ratsnest = True  # draw missing connections
        self.ratsnest: list = []  # cached ratsnest lines
        self.selected: list = []  # selected items
        self.highlight_net: str | None = None  # net shown in white
        self.preview: list[tuple[float, float]] = []  # routing preview points
        self.preview_bad = False  # preview breaks clearance
        self.route_net = ""  # net being routed
        self.route_pts: list[tuple[float, float]] = []  # committed points of the current route
        self.route_tracks: list[Track] = []  # tracks committed in this route (Backspace removes them)
        self.width = board.rules.track_width  # routing width
        self.conflict = "walkaround"  # conflict mode (Shift+R cycles)
        self.diagonal_first = False  # corner direction (Space toggles)
        self.poly_pts: list[tuple[float, float]] = []  # pour or outline corners
        self.pour_net = "GND"  # default pour net
        self.drc_markers: list[tuple[float, float]] = []  # DRC result places
        self.measure: tuple | None = None  # measure line
        self.cursor = (0.0, 0.0)  # snapped pointer
        self._drag_from: tuple[float, float] | None = None  # drag start
        self._drag_moved = False  # moved while dragging
        self._before = None  # snapshot before an edit
        self.on_commit = None  # callback(name, before, after) set by the workspace
        self._fp_lines: dict[int, list] = {}  # footprint drawing cache
        self.item = BoardItem(self)  # painter item
        self.scene().addItem(self.item)  # show it
        self._route_timer = QTimer(self)  # walkaround search runs when the pointer rests
        self._route_timer.setSingleShot(True)  # once
        self._route_timer.setInterval(120)  # ms
        self._route_timer.timeout.connect(self._walkaround_preview)  # search
        self.refresh()  # first drawing

    @property  # read-only view of the parts on the board
    def items_by_ref(self) -> dict:  # reference -> footprint (kept for older callers and tests)
        return {fp.ref: fp for fp in self.board.footprints}  # one entry per placed part

    # ---- drawing ------------------------------------------------------------------------
    def refresh(self) -> None:  # recompute ratsnest and repaint
        self.ratsnest = self.board.ratsnest() if self.show_ratsnest else []  # missing connections
        self.item.prepareGeometryChange()  # size may change
        self.item.update()  # repaint
        self.scene().setSceneRect(self.item.boundingRect().adjusted(-100, -100, 100, 100))  # room to scroll

    def footprint_lines(self, fp: Footprint) -> list:  # drawing lines of a footprint (local coordinates), cached
        key = id(fp.raw)  # same raw node, same drawing
        if key not in self._fp_lines:  # not cached
            self._fp_lines[key] = footprint_from_node(fp.raw, fp.lib_id).lines  # parse once
        return self._fp_lines[key]  # lines

    # ---- transactions ------------------------------------------------------------------------
    def begin(self) -> None:  # remember the state before an edit
        if self._before is None:  # not inside an edit
            self._before = self.board.snapshot()  # snapshot

    def commit(self, name: str) -> None:  # one undo step, save, repaint
        before = self._before if self._before is not None else self.board.snapshot()  # state before
        self._before = None  # closed
        after = self.board.snapshot()  # state after
        if self.on_commit:  # workspace wired undo and saving
            self.on_commit(name, before, after)  # record
        self.refresh()  # repaint
        self.changed.emit(name)  # tell listeners

    # ---- layers --------------------------------------------------------------------------
    def set_layer(self, layer: str) -> None:  # bottom tabs or * key
        self.layer = layer  # current layer
        self.visible.add(layer)  # make sure it shows
        self.refresh()  # repaint
        self.message.emit(f"Current layer: {LAYER_TITLES.get(layer, layer)}")  # status

    def next_signal_layer(self) -> None:  # * key (outside routing): next copper layer
        cu = self.board.copper  # stack
        self.set_layer(cu[(cu.index(self.layer) + 1) % len(cu)] if self.layer in cu else cu[0])  # next

    def toggle_single_layer(self) -> None:  # Shift+S
        self.single_layer = not self.single_layer  # flip
        self.refresh()  # repaint

    # ---- tools ----------------------------------------------------------------------------
    def set_tool(self, tool: str) -> None:  # switch tool
        if self.tool == "route" and tool != "route":  # leaving routing
            self.end_route()  # finish
        self.tool = tool  # remember
        self.poly_pts = []  # no polygon in progress
        self.measure = None  # no measure
        hints = {"select": "Select: click a part, drag to move (Space rotates, L flips side), Delete removes. Alt+click shows a net.", "route": f"Route: click a pad to start. Conflict mode {self.conflict} (Shift+R), width {self.width} mm (Shift+W), * changes layer with a via, Backspace unwinds, Esc ends.", "via": "Via: click to place a via (joins the net under it).", "outline": "Board shape: drag a rectangle to redefine the outline.", "pour": f"Pour: click corners, double-click or right-click to finish. Net {self.pour_net}, layer {LAYER_TITLES.get(self.layer)}.", "measure": "Measure: click two points."}  # hints
        self.message.emit(hints.get(tool, ""))  # status
        self.refresh()  # repaint
        self.setFocus()  # take keys

    def start_route(self) -> None:  # Ctrl+W
        self.set_tool("route")  # routing tool

    # ---- routing ---------------------------------------------------------------------------
    def _route_start(self, p: tuple[float, float]) -> bool:  # first click of a route
        hit = self._copper_at(p)  # pad, track or via under the pointer
        if hit is None:  # nothing to start from
            self.message.emit("Start a route on a pad, track or via")  # explain
            return False  # not started
        net, start, layer = hit  # what was hit
        if layer and layer != self.layer:  # SMD pad on the other side: switch layer like the familiar tool
            self.set_layer(layer)  # use its layer
        self.route_net = net  # net being routed
        self.highlight_net = net or None  # show the net
        self.route_pts = [start]  # start point
        self.route_tracks = []  # nothing committed yet
        self.preview = [start]  # preview
        self.message.emit(f"Routing {net or 'no net'} on {LAYER_TITLES.get(self.layer)} ({self.conflict})")  # status
        return True  # started

    def _copper_at(self, p: tuple[float, float]):  # (net, snap point, layer or None) of copper under a point
        pt = Point(p)  # point
        for f in self.board.footprints:  # pads first: snap to the pad centre
            for pad in f.pads:  # each pad
                if pad.kind != "np_thru_hole" and self.board.pad_shape(f, pad).buffer(0.05).contains(pt):  # under the pointer
                    layer = None if pad.kind == "thru_hole" else next((l for l in pad.layers if l.endswith(".Cu")), None)  # SMD side
                    return pad.net, f.pad_xy(pad), layer  # found
        for v in self.board.vias:  # vias
            if math.dist(p, v.at) <= v.size / 2:  # inside
                return v.net, v.at, None  # found
        for t in self.board.tracks:  # tracks on the current layer
            if t.layer == self.layer and geom.dist_point_segment(p, t.a, t.b) <= t.width / 2:  # on it
                return t.net, _closest(p, t.a, t.b), t.layer  # found (start on the track)
        return None  # nothing

    def _route_target(self, p: tuple[float, float]) -> tuple[float, float]:  # snap the routing end to a same-net pad centre under the pointer
        hit = self._copper_at(p)  # copper there
        if hit and hit[0] == self.route_net and hit[0]:  # own net
            return hit[1]  # its centre
        return geom.snap_pt(p, 0.05)  # fine grid

    def _update_preview(self) -> None:  # straight 45-degree preview to the pointer
        if not self.route_pts:  # not routing
            self.preview = []  # nothing
            return  # done
        a = self.route_pts[-1]  # last committed point
        b = self._route_target(self.cursor)  # target
        pts = geom.path_45(a, b, self.diagonal_first)  # two legs
        self.preview_bad = False  # assume clear
        if self.conflict != "ignore":  # check the clearance
            k = router.first_collision(self.board, self.route_net, pts, self.layer, self.width)  # first bad leg
            if k is not None:  # collides
                if self.conflict == "stop":  # stop at the obstacle: keep the clear legs only
                    pts = pts[: k + 1]  # clear part
                else:  # walkaround: search when the pointer rests
                    self.preview_bad = True  # show it red until the search finishes
                    self._route_timer.start()  # search soon
        self.preview = pts  # show it
        self.item.update()  # repaint

    def _walkaround_preview(self) -> None:  # search a path around obstacles to the pointer
        if self.tool != "route" or not self.route_pts:  # stopped routing
            return  # nothing
        res = router.route(self.board, self.route_net, self.route_pts[-1], self._route_target(self.cursor), self.layer, self.width, margin=4.0, max_cells=60_000)  # small fast search
        if res.ok and all(t.layer == self.layer for t in res.tracks):  # found on this layer
            self.preview = [self.route_pts[-1]] + [t.b for t in res.tracks]  # path
            self.preview_bad = False  # clear
        self.item.update()  # repaint

    def _route_click(self, p: tuple[float, float]) -> None:  # commit the preview up to here
        if self._route_timer.isActive():  # a search is waiting: run it now
            self._route_timer.stop()  # stop the timer
            self._walkaround_preview()  # search
        pts = self.preview if len(self.preview) >= 2 else []  # legs to commit
        if self.preview_bad and self.conflict == "walkaround":  # could not get around
            self.message.emit("No clear path here; move the pointer or press Shift+R for Ignore obstacles")  # explain
            return  # keep routing
        if not pts:  # nothing to commit
            return  # done
        self.begin()  # undo step
        for a, b in zip(pts, pts[1:]):  # each leg
            if not geom.same(a, b):  # skip zero length
                t = Track(a, b, self.width, self.layer, self.route_net)  # new track
                self.board.tracks.append(t)  # add it
                self.route_tracks.append(t)  # remember for Backspace
        self.route_pts.append(pts[-1])  # new start
        end_hit = self._copper_at(pts[-1])  # what we landed on
        landed = end_hit is not None and end_hit[0] == self.route_net and self.route_net and len(self.route_pts) > 1 and not geom.same(pts[-1], self.route_pts[0])  # reached own-net copper
        self.commit(f"Route {self.route_net}")  # record
        if landed and self.board.item_net_at(pts[-1], self.layer) == self.route_net and any(geom.same(pts[-1], fp.pad_xy(pd)) for fp in self.board.footprints for pd in fp.pads if pd.net == self.route_net):  # finished on a pad
            self.end_route()  # done with this connection
            self.message.emit("Connection routed")  # status
        else:  # keep going
            self._update_preview()  # new preview

    def add_via_and_switch(self, change_layer: bool = True) -> None:  # * (or 2) while routing: via at the last point
        if self.tool != "route" or not self.route_pts:  # not routing
            if change_layer:  # outside routing * just changes layer
                self.next_signal_layer()  # next layer
            return  # done
        if len(self.preview) >= 2:  # commit what is shown first
            self._route_click(self.preview[-1])  # commit legs
            if not self.route_pts:  # route ended on a pad
                return  # done
        at = self.route_pts[-1]  # via position
        self.begin()  # undo step
        self.board.vias.append(Via(at, self.board.rules.via_size, self.board.rules.via_drill, self.route_net, (self.board.copper[0], self.board.copper[-1])))  # through via
        if change_layer:  # next layer
            cu = self.board.copper  # stack
            self.layer = cu[(cu.index(self.layer) + 1) % len(cu)] if len(cu) > 1 else self.layer  # switch
        self.commit("Add via")  # record
        self.message.emit(f"Via added; now routing on {LAYER_TITLES.get(self.layer)}")  # status

    def unwind(self) -> None:  # Backspace while routing: remove the last committed segment
        if self.tool == "route" and self.route_tracks:  # something to remove
            self.begin()  # undo step
            t = self.route_tracks.pop()  # last track
            if t in self.board.tracks:  # still there
                self.board.tracks.remove(t)  # remove it
            if len(self.route_pts) > 1:  # move the start back
                self.route_pts.pop()  # previous point
            self.commit("Unwind")  # record
            self._update_preview()  # redraw

    def end_route(self) -> None:  # Esc: stop routing this connection (committed tracks stay)
        self.route_pts, self.route_tracks, self.preview = [], [], []  # reset
        self.highlight_net = None  # clear highlight
        self.item.update()  # repaint

    def cycle_conflict(self) -> None:  # Shift+R
        self.conflict = CONFLICT_MODES[(CONFLICT_MODES.index(self.conflict) + 1) % len(CONFLICT_MODES)]  # next mode
        self.message.emit(f"Conflict mode: {self.conflict} (push and shove is planned)")  # status
        self._update_preview()  # redraw

    def cycle_width(self) -> None:  # Shift+W
        self.width = WIDTHS[(WIDTHS.index(self.width) + 1) % len(WIDTHS)] if self.width in WIDTHS else WIDTHS[2]  # next width
        self.message.emit(f"Track width {self.width} mm")  # status
        self._update_preview()  # redraw

    def auto_route(self, nets: list[str] | None = None, layers: list[str] | None = None) -> tuple[int, int]:  # route ratsnest lines automatically (familiar "ActiveRoute selected" idea, simple version)
        self.begin()  # one undo step
        done = failed = 0  # counters
        for net, a, b in list(self.board.ratsnest()):  # each missing connection
            if nets and net not in nets:  # not asked for
                continue  # skip
            res = router.route(self.board, net, a, b, self.layer, self.width, layers or list(self.board.copper))  # search
            if res.ok:  # found
                self.board.tracks += res.tracks  # add tracks
                self.board.vias += res.vias  # add vias
                done += 1  # count
            else:  # blocked
                failed += 1  # count
        self.commit(f"Auto-route {done} connection(s)")  # record
        self.message.emit(f"Auto-routed {done} connection(s); {failed} could not be routed with the current rules")  # status
        return done, failed  # counts

    # ---- mouse ------------------------------------------------------------------------------
    def tool_press(self, p: QPointF, event=None) -> None:  # left click
        raw = (p.x(), p.y())  # unsnapped point
        self.cursor = self.snap(p)  # snapped point
        if self.tool == "route":  # routing
            if not self.route_pts:  # first click
                self._route_start(raw)  # start
                self._update_preview()  # preview
            else:  # next click
                self.cursor = raw  # route ends use the fine grid in _route_target
                self._update_preview()  # make sure the preview is current
                self._route_click(raw)  # commit
            return  # done
        if self.tool == "via":  # place a via
            self.begin()  # undo step
            net = self.board.item_net_at(self.cursor, self.layer) or ""  # net under it
            self.board.vias.append(Via(self.cursor, self.board.rules.via_size, self.board.rules.via_drill, net, (self.board.copper[0], self.board.copper[-1])))  # via
            self.commit("Place via")  # record
            return  # done
        if self.tool in ("pour",):  # pour corners
            self.poly_pts.append(self.cursor)  # add a corner
            self.item.update()  # repaint
            return  # done
        if self.tool == "outline":  # drag a rectangle
            self._drag_from = self.cursor  # start
            return  # done
        if self.tool == "measure":  # two clicks
            if self.measure is None or len(self.measure) == 2 and self._drag_from is None:  # first point
                self.measure = (self.cursor, self.cursor)  # start
                self._drag_from = self.cursor  # waiting for the second point
            else:  # second point
                self._drag_from = None  # done
                self.message.emit(f"Distance {math.dist(*self.measure):.3f} mm")  # status
            return  # done
        alt = bool(event and event.modifiers() & Qt.AltModifier)  # Alt held
        hit = self.hit(raw)  # select tool
        if alt:  # net highlight
            net = None  # net to show
            if isinstance(hit, (Track, Via)):  # copper item
                net = hit.net  # its net
            else:  # pad?
                c = self._copper_at(raw)  # copper under the pointer
                net = c[0] if c else None  # its net
            self.highlight_net = net or None  # remember
            self.item.update()  # repaint
            self.message.emit(f"Net {net}" if net else "No net here")  # status
            return  # done
        shift = bool(event and event.modifiers() & Qt.ShiftModifier)  # add to selection
        if hit is None:  # empty space
            if not shift:  # replace
                self.selected = []  # clear
        elif not any(s is hit for s in self.selected):  # new item
            self.selected = (self.selected + [hit]) if shift else [hit]  # select it
        self.selection_changed.emit(list(self.selected))  # tell the panel
        if hit is not None:  # start a drag
            self._drag_from = self.cursor  # start
            self._drag_moved = False  # not moved
            self.begin()  # undo step for the move
        self.item.update()  # repaint

    def tool_move(self, p: QPointF, event=None) -> None:  # pointer moved
        self.cursor = self.snap(p)  # snapped point
        if self.tool == "route":  # routing preview
            self.cursor = (p.x(), p.y())  # routing uses the fine grid itself
            self._update_preview()  # update
            return  # done
        if self.tool == "pour":  # polygon preview
            self.item.update()  # repaint
            return  # done
        if self.tool == "measure" and self._drag_from is not None:  # measuring
            self.measure = (self._drag_from, self.cursor)  # line to the pointer
            self.item.update()  # repaint
            return  # done
        if self.tool == "outline" and self._drag_from is not None:  # outline preview
            x0, y0 = self._drag_from  # start
            x1, y1 = self.cursor  # end
            self.poly_pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]  # rectangle
            self.item.update()  # repaint
            return  # done
        dragging = self._drag_from is not None and self.selected and (event is None or event.buttons() & Qt.LeftButton)  # moving the selection
        if self.tool == "select" and dragging:  # move selected items
            dx, dy = self.cursor[0] - self._drag_from[0], self.cursor[1] - self._drag_from[1]  # snapped offset
            if dx or dy:  # moved
                self.move_items(self.selected, dx, dy)  # move
                self._drag_from = self.cursor  # new start
                self._drag_moved = True  # moved
                self.refresh()  # repaint

    def tool_release(self, p: QPointF, event=None) -> None:  # button released
        if self.tool == "outline" and self._drag_from is not None:  # finish the outline
            x0, y0 = self._drag_from  # start
            x1, y1 = self.snap(p)  # end
            self._drag_from = None  # done
            self.poly_pts = []  # preview gone
            if abs(x1 - x0) > 1 and abs(y1 - y0) > 1:  # a real rectangle
                self.begin()  # undo step
                self.board.set_rect_outline(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))  # new outline
                self.commit("Redefine board shape")  # record
            return  # done
        if self.tool == "select" and self._drag_from is not None:  # finish a move
            self._drag_from = None  # done
            if self._drag_moved:  # really moved
                self.commit("Move")  # record
            else:  # just a click
                self._before = None  # nothing changed
            self._drag_moved = False  # reset

    def tool_double(self, p: QPointF, event=None) -> None:  # double click
        if self.tool == "pour":  # finish the pour
            self.finish_pour()  # commit

    def tool_cancel_step(self) -> None:  # right click
        if self.tool == "route" and self.route_pts:  # routing
            self.end_route()  # stop this connection
        elif self.tool == "pour" and len(self.poly_pts) >= 3:  # pour
            self.finish_pour()  # commit
        elif self.tool != "select":  # other tool
            self.set_tool("select")  # leave it

    def modal_keys(self) -> list[str]:  # keys the running tool needs now; the shortcut manager lets these through to this view
        if self.tool == "route":  # routing
            return ["Space", "Shift+Space", "Backspace", "*", "+", "2", "Shift+R", "Shift+W", "Tab", "Esc"]  # routing keys
        moving = self.tool == "select" and self._drag_from is not None and self.selected  # dragging parts
        if moving or (self.tool == "select" and self.selected):  # parts picked
            return ["Space", "Shift+Space", "L", "Delete", "Esc"]  # rotate, flip, delete, cancel
        if self.tool != "select":  # via, outline, pour or measure tool
            return ["Esc"]  # leave the tool
        return []  # idle: every key goes to the shared shortcut list

    def keyPressEvent(self, event) -> None:  # modal keys while routing or moving (the shortcut registry owns the rest)
        key, mods = event.key(), event.modifiers()  # key and modifiers
        moving = self.tool == "select" and self._drag_from is not None and self.selected  # dragging parts
        if self.tool == "route":  # routing keys
            if key == Qt.Key_Space and mods & Qt.ShiftModifier:  # corner mode
                self.diagonal_first = not self.diagonal_first  # flip
                self._update_preview()  # redraw
            elif key == Qt.Key_Space:  # corner direction
                self.diagonal_first = not self.diagonal_first  # flip
                self._update_preview()  # redraw
            elif key == Qt.Key_Backspace:  # unwind
                self.unwind()  # remove last segment
            elif key in (Qt.Key_Asterisk, Qt.Key_Plus):  # via and next layer
                self.add_via_and_switch(True)  # via
            elif key == Qt.Key_2:  # via, same layer
                self.add_via_and_switch(False)  # via
            elif key == Qt.Key_R and mods & Qt.ShiftModifier:  # conflict mode
                self.cycle_conflict()  # next
            elif key == Qt.Key_W and mods & Qt.ShiftModifier:  # width
                self.cycle_width()  # next
            elif key == Qt.Key_Tab:  # routing properties
                self.selection_changed.emit(["route"])  # panel shows width and mode
            elif key == Qt.Key_Escape:  # end
                if self.route_pts:  # this connection
                    self.end_route()  # stop
                else:  # no route in progress
                    self.set_tool("select")  # leave the tool
            else:  # other keys
                super().keyPressEvent(event)  # default
            return  # handled
        if (moving or (self.tool == "select" and self.selected)) and key == Qt.Key_Space:  # rotate
            self.rotate_selection(90 if not mods & Qt.ShiftModifier else -90)  # turn
        elif (moving or (self.tool == "select" and self.selected)) and key == Qt.Key_L:  # other side
            self.flip_selection()  # flip
        elif key == Qt.Key_Delete and self.tool == "select":  # delete
            self.delete_selection()  # remove
        elif key == Qt.Key_Escape:  # cancel
            if self.tool != "select":  # leave the tool
                self.set_tool("select")  # back to select
            else:  # clear
                self.selected, self.highlight_net, self.drc_markers = [], None, []  # nothing selected
                self.selection_changed.emit([])  # tell the panel
                self.item.update()  # repaint
        else:  # anything else
            super().keyPressEvent(event)  # default

    # ---- editing helpers ---------------------------------------------------------------------
    def hit(self, p: tuple[float, float]):  # item under the pointer: vias, tracks, then parts, then pours
        for v in reversed(self.board.vias):  # vias
            if math.dist(p, v.at) <= v.size / 2:  # inside
                return v  # found
        for t in reversed(self.board.tracks):  # tracks, current layer first
            if t.layer == self.layer and geom.dist_point_segment(p, t.a, t.b) <= t.width / 2 + 0.05:  # on it
                return t  # found
        for f in reversed(self.board.footprints):  # parts
            if f.courtyard().buffer(0.1).contains(Point(p)):  # inside its body
                return f  # found
        for t in reversed(self.board.tracks):  # tracks on other layers
            if geom.dist_point_segment(p, t.a, t.b) <= t.width / 2 + 0.05:  # on it
                return t  # found
        for z in self.board.zones:  # pours on the current layer
            if z.layer == self.layer and len(z.outline) >= 3 and Polygon(z.outline).contains(Point(p)):  # inside
                return z  # found
        return None  # nothing

    def move_items(self, items: list, dx: float, dy: float) -> None:  # move parts, tracks, vias and pours
        for it in items:  # each item
            if isinstance(it, Footprint):  # part
                if not it.locked:  # locked parts stay
                    it.x, it.y = round(it.x + dx, 4), round(it.y + dy, 4)  # move
            elif isinstance(it, Track):  # track
                it.a, it.b = (it.a[0] + dx, it.a[1] + dy), (it.b[0] + dx, it.b[1] + dy)  # move both ends
            elif isinstance(it, Via):  # via
                it.at = (it.at[0] + dx, it.at[1] + dy)  # move
            elif isinstance(it, Zone):  # pour
                it.outline = [(x + dx, y + dy) for x, y in it.outline]  # move the boundary
                it.fill = []  # needs a refill

    def rotate_selection(self, deg: float = 90) -> None:  # Space
        parts = [s for s in self.selected if isinstance(s, Footprint)]  # parts only
        if not parts:  # nothing to turn
            return  # done
        self.begin()  # undo step
        for f in parts:  # each part
            self.board.rotate(f, deg)  # turn it
        if self._drag_from is None:  # not inside a drag
            self.commit("Rotate")  # record
        else:  # the drag records it
            self._drag_moved = True  # counts as a change
            self.refresh()  # repaint

    def flip_selection(self) -> None:  # L: other side of the board
        parts = [s for s in self.selected if isinstance(s, Footprint)]  # parts only
        if not parts:  # nothing to flip
            return  # done
        self.begin()  # undo step
        for f in parts:  # each part
            self.board.flip(f)  # flip it
        self._fp_lines.clear()  # drawings changed
        if self._drag_from is None:  # not inside a drag
            self.commit("Flip to other side")  # record
        else:  # the drag records it
            self._drag_moved = True  # counts as a change
            self.refresh()  # repaint

    def delete_selection(self) -> None:  # Delete
        if not self.selected:  # nothing
            return  # done
        self.begin()  # undo step
        for it in self.selected:  # each item
            for lst in (self.board.footprints, self.board.tracks, self.board.vias, self.board.zones):  # every list
                if any(x is it for x in lst):  # in this list
                    lst.remove(it)  # remove
        self.selected = []  # clear
        self.commit("Delete")  # record
        self.selection_changed.emit([])  # tell the panel

    def finish_pour(self) -> None:  # turn the drawn corners into a pour and fill it
        pts = [p for i, p in enumerate(self.poly_pts) if i == 0 or not geom.same(p, self.poly_pts[i - 1])]  # drop repeats
        self.poly_pts = []  # reset
        if len(pts) < 3:  # not a polygon
            return  # nothing
        hit = self._copper_at(pts[0])  # net under the first corner wins
        net = hit[0] if hit and hit[0] else self.pour_net  # pour net
        self.begin()  # undo step
        self.board.zones.append(Zone(net, self.layer, pts))  # new pour
        self.board.fill_zones()  # fill it
        self.commit(f"Pour {net}")  # record
        self.set_tool("select")  # done

    def pour_board(self, net: str = "GND", layer: str | None = None) -> Zone:  # pour the whole board outline on a layer (one click helper)
        x0, y0, x1, y1 = self.board.bounds()  # extents
        self.begin()  # undo step
        z = Zone(net, layer or self.layer, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)])  # pour
        self.board.zones.append(z)  # add it
        self.board.fill_zones()  # fill
        self.commit(f"Pour {net} on {LAYER_TITLES.get(z.layer, z.layer)}")  # record
        return z  # new pour

    def repour(self) -> None:  # Tools > Polygon pours > Repour all
        self.begin()  # undo step
        self.board.fill_zones()  # fill again
        self.commit("Repour")  # record

    def select_ref(self, ref: str) -> bool:  # cross-probe
        f = self.board.footprint(ref)  # find it
        if f is None:  # not on the board
            return False  # nothing
        self.selected = [f]  # select
        self.selection_changed.emit([f])  # tell the panel
        self.centre_on_mm(f.x, f.y)  # show it
        self.item.update()  # repaint
        return True  # found

    def fit_board(self) -> None:  # V, F
        x0, y0, x1, y1 = self.board.bounds()  # outline
        self.fit(QRectF(x0, y0, x1 - x0, y1 - y0))  # zoom to it

    # ---- test helpers (same code paths as the mouse) ---------------------------------------------
    def click(self, x: float, y: float) -> None:  # simulate a left click
        self.tool_move(QPointF(x, y))  # move there
        self.tool_press(QPointF(x, y))  # press
        self.tool_release(QPointF(x, y))  # release

    def drag(self, x0: float, y0: float, x1: float, y1: float) -> None:  # simulate a left drag
        self.tool_press(QPointF(x0, y0))  # press
        self.tool_move(QPointF(x1, y1))  # move
        self.tool_release(QPointF(x1, y1))  # release


def _closest(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:  # closest point on a segment (start a route on a track)
    dx, dy = b[0] - a[0], b[1] - a[1]  # direction
    l2 = dx * dx + dy * dy  # squared length
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))  # position along it
    return (round(a[0] + t * dx, 4), round(a[1] + t * dy, 4))  # point
