"""2D sketch canvas: grid, lines, rectangles, circles, arcs, splines, ellipses, polygons and slots; snapping; sizes on every entity; entities coloured by how well they are defined (green fully defined, blue under-defined, magenta over-defined, red conflicting); drag an entity or end point and the solver moves the rest."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QColor, QPainter, QPen  # drawing
from PySide6.QtWidgets import QWidget  # base widget

from ..engines import sketch_geom as geom  # arcs and splines
from ..engines.sketch import Entity, Sketch  # sketch model

TOOL_NAMES = {"select": "Select", "line": "Line", "rect": "Rectangle", "circle": "Circle", "arc3": "Arc (3 points)", "arc": "Arc (centre, ends)", "spline": "Spline", "trim": "Trim", "extend": "Extend", "offset": "Offset", "mirror": "Mirror entities",
              "ellipse": "Ellipse", "polygon": "Polygon", "slot": "Slot", "centerline": "Centre line", "fillet": "Sketch fillet", "chamfer": "Sketch chamfer"}  # tool labels
RELATION_CLICKS = {"horizontal": 1, "vertical": 1, "coincident": 2, "equal": 2, "parallel": 2, "perpendicular": 2, "tangent": 2, "fixed": 1, "midpoint": 2, "concentric": 2, "collinear": 2, "symmetric": 3, "pointon": 2}  # entities each relation needs
DIM_CLICKS = {"distance": 2, "hdist": 2, "vdist": 2, "angle": 2}  # dimensions that take two clicks (length, radius and diameter use the Size field)
for _k in RELATION_CLICKS:  # relation tools are named rel_<kind>
    TOOL_NAMES["rel_" + _k] = "Relation: " + _k
for _k in DIM_CLICKS:  # dimension tools are named dim_<kind>
    TOOL_NAMES["dim_" + _k] = "Dimension: " + _k
POINT_TOOLS = {"arc3": 3, "arc": 3, "ellipse": 3, "slot": 3}  # tools that collect a fixed number of points
POINT_ARGS = {"coincident": (1, 1), "midpoint": (1, 0), "symmetric": (1, 1, 0), "pointon": (1, 0), "distance": (1, 1), "hdist": (1, 1), "vdist": (1, 1), "tangent": (1, 1)}  # for each clicked entity: 1 = which point, 0 = which side
STATE_COLOURS = {"fully": "#1E8E3E", "under": "#1F5FD1", "over": "#B5179E", "conflict": "#D7263D"}  # entity colour by definition state
STATE_TEXT = {"fully": "fully defined", "under": "under-defined", "over": "over-defined", "conflict": "conflicting"}  # words for the header


class SketchView(QWidget):  # the sketch editor canvas
    """Click to place points: Line chains until Esc or right-click; Rectangle and Circle take two clicks. Delete removes the selected entity."""  # class purpose

    changed = Signal()  # an entity was added, removed or resized
    selection_changed = Signal()  # the selected entity changed
    message = Signal(str)  # a hint or an error for the status line

    def __init__(self) -> None:  # build the canvas
        super().__init__()  # Qt widget setup
        self.setMinimumSize(320, 240)  # usable size
        self.setMouseTracking(True)  # preview follows the mouse
        self.setFocusPolicy(Qt.StrongFocus)  # keys (Esc, Delete)
        self.sketch = Sketch()  # current sketch
        self.tool = "select"  # active tool
        self.scale = 3.0  # pixels per millimetre
        self.selected: Entity | None = None  # picked entity
        self._start: tuple[float, float] | None = None  # first click of the current tool
        self._mouse: tuple[float, float] = (0.0, 0.0)  # mouse in mm
        self._pts: list[tuple[float, float]] = []  # points collected by arc and spline tools
        self._picked: list[tuple[Entity, tuple[float, float]]] = []  # entities picked for offset, mirror and relations (with the click)
        self._analysed = None  # sketch the analysis belongs to
        self.analysis = None  # last SolveResult (degrees of freedom and per-entity state), None when the sketch is empty
        self.polygon_sides = 6  # sides of the polygon tool
        self.corner_size = 5.0  # fillet radius or chamfer distance (mm)
        self.dimension_value: float | None = None  # value the two-click dimensions use; None takes the current measurement
        self._drag: tuple[Entity, str | None, tuple[float, float]] | None = None  # entity, grabbed point (None = whole entity) and last mouse position while dragging

    # ---- coordinates -------------------------------------------------------------------
    def to_screen(self, x: float, y: float) -> QPointF:  # mm -> pixels (origin in the middle, y up)
        return QPointF(self.width() / 2 + x * self.scale, self.height() / 2 - y * self.scale)  # point

    def to_mm(self, p: QPointF) -> tuple[float, float]:  # pixels -> mm
        return ((p.x() - self.width() / 2) / self.scale, (self.height() / 2 - p.y()) / self.scale)  # point

    def snap(self, x: float, y: float) -> tuple[float, float]:  # snap to end points first, then to the 1 mm grid
        reach = 8 / self.scale  # 8 pixels in mm
        for e in self.sketch.entities:  # end points and centres
            pts = [(e.a, e.b), (e.c, e.d)] if e.kind == "line" else list(geom.edge_ends(e)) + [(e.a, e.b)] if e.kind == "arc" else list(geom.edge_ends(e)) if e.kind == "spline" else [(e.a, e.b)]  # snap targets
            for px, py in pts:  # each target
                if math.hypot(px - x, py - y) <= reach:  # close enough
                    return px, py  # coincident
        if self._start and math.hypot(self._start[0] - x, self._start[1] - y) <= reach:  # back to the chain start
            return self._start  # same point
        return round(x), round(y)  # grid

    # ---- tools (also used by tests) ----------------------------------------------------
    def refresh_analysis(self) -> None:  # re-solve and classify every entity (colours and the degrees-of-freedom count)
        self._analysed = self.sketch  # which sketch the analysis belongs to
        try:  # relations may refer to deleted entities in odd files
            self.analysis = self.sketch.solve() if self.sketch.entities else None  # run
        except ValueError:  # unusable relations
            self.analysis = None  # nothing to show

    def set_tool(self, tool: str) -> None:  # change tool
        self.tool = tool  # store
        self._start = None  # forget a half-finished entity
        self._pts = []  # and collected points
        self._picked = []  # and picked entities
        self.update()  # repaint

    def click_mm(self, x: float, y: float) -> Entity | None:  # one click at a position in mm; returns an entity when one is finished
        x, y = self.snap(x, y)  # snapped point
        made = None  # nothing yet
        if self.tool == "select":  # pick
            self.selected = self.pick(x, y)  # nearest entity
            self.selection_changed.emit()  # tell the panel
        elif self.tool in POINT_TOOLS or self.tool == "spline":  # arcs and splines collect points
            made = self._collect_point(x, y)  # maybe finished
        elif self.tool in ("trim", "extend", "offset", "mirror", "fillet", "chamfer") or self.tool.startswith(("rel_", "dim_")):  # edit tools pick entities
            made = self._edit_click(x, y)  # act
        elif self._start is None:  # first click
            self._start = (x, y)  # remember
        elif self.tool == "line":  # second click: add a line and keep chaining
            if (x, y) != self._start:  # not zero length
                made = self.sketch.add("line", *self._start, x, y)  # line
            self._start = (x, y)  # chain on
        elif self.tool == "rect":  # opposite corner
            w, h = x - self._start[0], y - self._start[1]  # size
            if w and h:  # not flat
                made = self.sketch.add("rect", *self._start, w, h)  # rectangle
            self._start = None  # done
        elif self.tool == "circle":  # radius point
            r = math.hypot(x - self._start[0], y - self._start[1])  # radius
            if r > 0:  # not a point
                made = self.sketch.add("circle", *self._start, r)  # circle
            self._start = None  # done
        elif self.tool == "polygon":  # centre then a corner
            r = math.hypot(x - self._start[0], y - self._start[1])  # corner radius
            if r > 0:  # not a point
                try:  # may be refused
                    made = self.sketch.add_polygon(*self._start, r, self.polygon_sides, math.degrees(math.atan2(y - self._start[1], x - self._start[0])))[0]  # polygon
                except ValueError as exc:  # plain message
                    self.message.emit(str(exc))  # tell the user
            self._start = None  # done
        elif self.tool == "centerline":  # a construction line
            if (x, y) != self._start:  # not zero length
                made = self.sketch.add_centerline(*self._start, x, y)  # centre line
            self._start = None  # done
        if made:  # something new
            self.refresh_analysis()  # colours
            self.selected = made  # select it so its size can be typed
            self.changed.emit()  # tell the workspace
            self.selection_changed.emit()  # and the panel
        self.refresh_analysis()  # colours and the degrees-of-freedom count
        self.update()  # repaint
        return made  # entity or None

    def finish_chain(self) -> None:  # Esc or right-click ends a line chain or a spline
        if self.tool == "spline" and len(self._pts) >= 2:  # a spline with enough points is kept
            made = self.sketch.add_spline(self._pts)  # create
            self.selected = made  # select it
            self.changed.emit()  # tell the workspace
            self.selection_changed.emit()  # and the panel
        self._start = None  # forget
        self._pts = []  # forget points
        self.update()  # repaint

    def _collect_point(self, x: float, y: float):  # arc and spline clicks
        self._pts.append((x, y))  # keep the point
        if self.tool == "spline":  # ends with Esc or right-click
            return None  # keep collecting
        if len(self._pts) < 3:  # more points to come
            return None  # wait
        p = self._pts  # three points
        self._pts = []  # reset
        try:  # build
            if self.tool == "arc3":  # start, a point on the arc, end
                return self.sketch.add_arc_3pt(p[0], p[1], p[2])  # arc
            if self.tool == "ellipse":  # centre, end of the first axis, a point giving the other radius
                rx = math.hypot(p[1][0] - p[0][0], p[1][1] - p[0][1])  # first semi-axis
                rot = math.degrees(math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0]))  # its direction
                ux, uy = (p[1][0] - p[0][0]) / (rx or 1.0), (p[1][1] - p[0][1]) / (rx or 1.0)  # unit direction
                ry = abs(-(p[2][0] - p[0][0]) * uy + (p[2][1] - p[0][1]) * ux)  # distance of the third point from the first axis
                return self.sketch.add_ellipse(p[0][0], p[0][1], rx, ry, rot)  # ellipse
            if self.tool == "slot":  # two centres, a point giving the width
                ux, uy = p[1][0] - p[0][0], p[1][1] - p[0][1]  # centre line
                n = math.hypot(ux, uy) or 1.0  # length
                half = abs(-(p[2][0] - p[0][0]) * uy / n + (p[2][1] - p[0][1]) * ux / n)  # distance of the third point from the centre line
                return self.sketch.add_slot(p[0], p[1], 2 * half)[0]  # slot
            return self.sketch.add_arc_centre(p[0], p[1], p[2])  # centre, start, end direction
        except ValueError as exc:  # collinear or zero radius
            self.message.emit(str(exc))  # tell the user
            return None  # nothing made

    def _edit_click(self, x: float, y: float):  # trim, extend, offset, mirror and relation clicks
        ent = self.pick(x, y)  # entity under the click
        try:  # tools raise ValueError with a plain message
            if self.tool in ("trim", "extend"):  # act at once
                if ent is None:  # nothing there
                    return None  # ignore
                msg = self.sketch.trim(ent, x, y) if self.tool == "trim" else self.sketch.extend(ent, x, y)  # run
                self.selected = None  # the entity may be gone
                self.message.emit(msg)  # report
                self.changed.emit()  # tell the workspace
                self.selection_changed.emit()  # and the panel
            elif self.tool in ("fillet", "chamfer"):  # two lines that meet
                if ent is None or ent.kind != "line":  # lines only
                    self.message.emit("Click a line")  # hint
                    return None  # wait
                self._picked.append((ent, (x, y)))  # keep
                if len(self._picked) < 2:  # more to pick
                    self.message.emit("Now click the second line of the corner")  # hint
                    return None  # wait
                a, b = self._picked[0][0], self._picked[1][0]  # the two lines
                self._picked = []  # reset
                made = self.sketch.fillet(a, b, self.corner_size) if self.tool == "fillet" else self.sketch.chamfer(a, b, self.corner_size)  # round or cut
                self.selected = made  # select it
                self.message.emit(f"{TOOL_NAMES[self.tool]}: {self.corner_size:g} mm")  # report
                self.changed.emit()  # tell the workspace
                self.selection_changed.emit()  # and the panel
                return made  # new entity
            elif self.tool == "offset":  # entity, then a click on the side and distance
                if not self._picked:  # first click
                    if ent is not None:  # remember it
                        self._picked = [(ent, (x, y))]  # keep
                    return None  # wait
                src = self._picked[0][0]  # entity to offset
                dist = _distance(src, x, y)  # distance of the click from it
                self._picked = []  # reset
                if dist > 0:  # not on the entity
                    made = self.sketch.offset(src, dist, (x, y))  # copy
                    self.selected = made  # select it
                    self.changed.emit()  # tell the workspace
                    self.selection_changed.emit()  # and the panel
                    return made  # new entity
            elif self.tool == "mirror":  # entity, then the mirror line
                if not self._picked:  # first click
                    if ent is not None:  # remember it
                        self._picked = [(ent, (x, y))]  # keep
                        self.message.emit("Now click the mirror line (a line, or the x or y axis)")  # hint
                    return None  # wait
                src = self._picked[0][0]  # entity to mirror
                reach = 6 / self.scale  # click tolerance
                axis = ent if ent is not None and ent.kind == "line" and ent is not src else "y" if abs(x) <= reach else "x" if abs(y) <= reach else None  # axis
                if axis is None:  # nothing usable
                    self.message.emit("Click a line or the x or y axis as the mirror line")  # hint
                    return None  # wait
                self._picked = []  # reset
                made = self.sketch.mirror([src], axis)  # mirrored copies
                if made:  # something new
                    self.selected = made[-1]  # select it
                    self.changed.emit()  # tell the workspace
                    self.selection_changed.emit()  # and the panel
                    return made[-1]  # new entity
            else:  # relation and dimension tools
                if ent is None:  # nothing there
                    return None  # ignore
                is_dim = self.tool.startswith("dim_")  # a two-click dimension
                kind = self.tool[4:]  # relation or dimension name
                need = DIM_CLICKS[kind] if is_dim else RELATION_CLICKS[kind]  # clicks needed
                self._picked.append((ent, (x, y)))  # keep
                if len(self._picked) < need:  # more to pick
                    self.message.emit(f"{kind}: pick the next entity ({len(self._picked) + 1} of {need})")  # hint
                    return None  # wait
                ents = [p[0] for p in self._picked]  # entities
                clicks = [p[1] for p in self._picked]  # where
                self._picked = []  # reset
                pts = tuple(_part_for(kind, i, e, c, ents) for i, (e, c) in enumerate(zip(ents, clicks)))  # which points or sides
                if is_dim:  # driving dimension: the typed value, or what is drawn now
                    res = self._add_two_click_dimension(kind, ents, pts)  # add
                else:  # relation
                    if kind == "tangent" and not all(pts):  # not end points: plain line/circle tangency
                        pts = ()  # no parts
                    res = self.sketch.add_relation(kind, *ents, pts=pts)  # add and solve
                self.refresh_analysis()  # colours
                self.message.emit(f"{kind} added. {res.message}")  # report
                self.changed.emit()  # tell the workspace
        except ValueError as exc:  # plain-language failure
            self._picked = []  # reset
            self.message.emit(str(exc))  # tell the user
        return None  # nothing new

    def _add_two_click_dimension(self, kind: str, ents: list, pts: tuple):  # distance, hdist, vdist or angle from two clicks
        from ..engines import sketch_solver as solver  # measuring helpers
        parts = list(pts) + [""] * (2 - len(pts))  # parts
        value = self.dimension_value  # typed value
        if value is None or value <= 0:  # take the drawn value
            if kind == "angle":  # degrees between the two lines
                value = abs(math.degrees(solver._angle_between(solver._line(ents[0], parts[0]), solver._line(ents[1], parts[1]))))  # measured
            else:  # lengths
                p, q = solver._point(ents[0], parts[0]), solver._point(ents[1], parts[1])  # the points
                value = {"distance": math.hypot(q[0] - p[0], q[1] - p[1]), "hdist": abs(q[0] - p[0]), "vdist": abs(q[1] - p[1])}[kind]  # measured
        return self.sketch.add_dimension(kind, ents[0], max(value, 1e-6), ents[1], pts=tuple(parts))  # driving dimension

    # ---- dragging (also used by tests) ---------------------------------------------------
    def begin_drag(self, x: float, y: float) -> Entity | None:  # grab the entity under a point: an end point when near one, else the whole entity
        ent = self.pick(x, y)  # entity
        if ent is None:  # nothing
            return None  # no drag
        reach = 8 / self.scale  # mm
        part = _grab_point(ent, x, y, reach)  # end point or None
        self._drag = (ent, part, (x, y))  # remember
        self.selected = ent  # select it
        self.selection_changed.emit()  # tell the panel
        return ent  # grabbed

    def drag_to(self, x: float, y: float) -> bool:  # move the grabbed entity; the solver moves everything joined to it
        if self._drag is None:  # nothing grabbed
            return False  # no
        ent, part, last = self._drag  # state
        if part is not None:  # an end point follows the mouse
            res = self.sketch.drag(ent, part, x, y)  # solve
        else:  # whole entity shifts by the mouse movement
            res = self.sketch.drag(ent, None, 0.0, 0.0, x - last[0], y - last[1])  # solve
        self._drag = (ent, part, (x, y))  # new reference
        self.refresh_analysis()  # colours
        self.update()  # repaint
        return res.ok  # moved

    def end_drag(self) -> None:  # mouse released
        if self._drag is not None:  # was dragging
            self._drag = None  # done
            self.refresh_analysis()  # colours
            self.changed.emit()  # save
            self.update()  # repaint

    def toggle_construction(self) -> None:  # selected entity becomes construction geometry or a real outline again
        if self.selected is not None:  # something picked
            self.selected.construction = not self.selected.construction  # flip
            self.changed.emit()  # save
            self.update()  # repaint

    def pick(self, x: float, y: float) -> Entity | None:  # entity nearest to a point (within 6 px)
        best, best_d = None, 6 / self.scale  # search radius in mm
        for e in self.sketch.entities:  # each entity
            d = _distance(e, x, y)  # distance to it
            if d < best_d:  # nearer
                best, best_d = e, d  # keep
        return best  # found or None

    def delete_selected(self) -> None:  # Delete key
        if self.selected:  # something picked
            self.sketch.remove(self.selected)  # remove it
            self.refresh_analysis()  # colours
            self.selected = None  # nothing picked
            self.changed.emit()  # tell the workspace
            self.selection_changed.emit()  # and the panel
            self.update()  # repaint

    # ---- drawing -----------------------------------------------------------------------
    def paintEvent(self, _event) -> None:  # draw grid, entities, sizes and the preview
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing, True)  # smooth
        p.fillRect(self.rect(), QColor("#FBFCFD"))  # sketch paper
        step = 10 if self.scale >= 2 else 50  # grid step in mm
        x0, y1 = self.to_mm(QPointF(0, 0))  # top-left in mm
        x1, y0 = self.to_mm(QPointF(self.width(), self.height()))  # bottom-right in mm
        p.setPen(QPen(QColor("#E3E7EC"), 1))  # light grid
        for gx in range(int(math.floor(x0 / step)) * step, int(x1) + step, step):  # vertical lines
            s = self.to_screen(gx, 0)  # screen x
            p.drawLine(QPointF(s.x(), 0), QPointF(s.x(), self.height()))  # line
        for gy in range(int(math.floor(y0 / step)) * step, int(y1) + step, step):  # horizontal lines
            s = self.to_screen(0, gy)  # screen y
            p.drawLine(QPointF(0, s.y()), QPointF(self.width(), s.y()))  # line
        o = self.to_screen(0, 0)  # origin
        p.setPen(QPen(QColor("#D7263D"), 1.2))  # x axis red
        p.drawLine(QPointF(0, o.y()), QPointF(self.width(), o.y()))  # x axis
        p.setPen(QPen(QColor("#2E9E44"), 1.2))  # y axis green
        p.drawLine(QPointF(o.x(), 0), QPointF(o.x(), self.height()))  # y axis
        if self._analysed is not self.sketch:  # another sketch was opened since
            self.refresh_analysis()  # classify it
        states = self.analysis.entity_state if self.analysis is not None else {}  # definition state per entity id
        for e in self.sketch.entities:  # each entity
            colour = QColor("#E07B00") if e is self.selected else QColor(STATE_COLOURS.get(states.get(e.id, "under"), "#1F5FD1"))  # selected orange, others by state
            pen = QPen(colour, 2)  # entity pen
            if e.construction:  # construction geometry is dashed and thin
                pen = QPen(colour, 1.2, Qt.DashDotLine)  # dashed
            p.setPen(pen)  # use it
            p.setBrush(Qt.NoBrush)  # outlines only
            self._draw_entity(p, e)  # shape
            self._draw_size(p, e)  # its dimension
        p.setPen(QPen(QColor("#1F5FD1"), 1, Qt.DashLine))  # preview pen
        if self._start is not None:  # half-finished entity follows the mouse
            mx, my = self._mouse  # mouse
            sx, sy = self._start  # first point
            if self.tool == "line":  # rubber band line
                p.drawLine(self.to_screen(sx, sy), self.to_screen(mx, my))  # preview
            elif self.tool == "rect":  # rubber band rectangle
                p.drawRect(QRectF(self.to_screen(sx, sy), self.to_screen(mx, my)))  # preview
            elif self.tool in ("circle", "polygon"):  # rubber band circle
                r = math.hypot(mx - sx, my - sy) * self.scale  # radius in pixels
                p.drawEllipse(self.to_screen(sx, sy), r, r)  # preview
            elif self.tool == "centerline":  # rubber band line
                p.drawLine(self.to_screen(sx, sy), self.to_screen(mx, my))  # preview
        if self._pts:  # points collected for an arc or a spline
            pts = self._pts + [self._mouse]  # plus the mouse
            if self.tool == "spline" and len(pts) >= 2:  # curve through them
                smp = geom.spline_samples(pts)  # curve
                for i in range(len(smp) - 1):  # segments
                    p.drawLine(self.to_screen(*smp[i]), self.to_screen(*smp[i + 1]))  # preview
            for q in self._pts:  # clicked points
                p.drawEllipse(self.to_screen(*q), 3, 3)  # dot
            if self.tool == "arc3" and len(pts) == 3:  # arc through three points
                try:  # may be collinear
                    cx, cy, r, a1, a2 = geom.arc_from_three_points(*pts)  # circle
                    rad = r * self.scale  # pixels
                    c = self.to_screen(cx, cy)  # centre
                    p.drawArc(QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), int(round(a1 * 16)), int(round(((a2 - a1) % 360) * 16)))  # preview
                except ValueError:  # straight line
                    pass  # nothing to draw
        p.setPen(QColor("#2B2F36"))  # text
        p.drawText(10, 18, f"{self.sketch.name} on {self.sketch.plane} · tool: {TOOL_NAMES.get(self.tool, self.tool)}")  # what is being edited
        if self.analysis is not None:  # definition state of the whole sketch
            st = self.analysis.status  # overall state
            p.setPen(QColor(STATE_COLOURS[st]))  # state colour
            p.drawText(10, 36, f"{STATE_TEXT[st].capitalize()} · {self.analysis.dof} degree(s) of freedom left")  # words and count
            p.setPen(QColor("#2B2F36"))  # text again
        hint = {"ellipse": "Ellipse: click the centre, the end of the first axis, then a point giving the second radius", "polygon": f"Polygon ({self.polygon_sides} sides): click the centre, then a corner", "slot": "Slot: click both end centres, then a point giving the width", "centerline": "Centre line: click two points (construction geometry)", "fillet": f"Sketch fillet r {self.corner_size:g} mm: click the two lines of a corner", "chamfer": f"Sketch chamfer {self.corner_size:g} mm: click the two lines of a corner", "arc3": "Arc: click start, a point on the arc, then the end", "arc": "Arc: click centre, start point, then a point on the end ray (anticlockwise)", "spline": "Spline: click fit points · Esc or right-click finishes", "trim": "Trim: click the part to remove", "extend": "Extend: click near the end to lengthen", "offset": "Offset: click an entity, then click where the copy should go", "mirror": "Mirror: click an entity, then the mirror line or axis"}.get(self.tool, "Click to place points · Esc or right-click ends a line chain · Delete removes · wheel zooms")  # help
        p.drawText(self.width() - p.fontMetrics().horizontalAdvance(hint) - 10, self.height() - 10, hint)  # bottom-right
        p.drawText(10, self.height() - 10, f"x {self._mouse[0]:.1f}  y {self._mouse[1]:.1f} mm")  # cursor position

    def _draw_entity(self, p: QPainter, e: Entity) -> None:  # one shape
        if e.kind == "line":  # line with end points
            a, b = self.to_screen(e.a, e.b), self.to_screen(e.c, e.d)  # ends
            p.drawLine(a, b)  # line
            for q in (a, b):  # end points
                p.drawEllipse(q, 2.5, 2.5)  # dot
        elif e.kind == "rect" and e.rotatable:  # turned rectangle
            cs = [self.to_screen(*q) for q in geom.rect_corners(e)]  # corners
            for i in range(4):  # sides
                p.drawLine(cs[i], cs[(i + 1) % 4])  # side
        elif e.kind == "rect":  # rectangle
            p.drawRect(QRectF(self.to_screen(e.a, e.b), self.to_screen(e.a + e.c, e.b + e.d)).normalized())  # box
        elif e.kind == "arc":  # arc with centre mark
            c = self.to_screen(e.a, e.b)  # centre
            rad = e.c * self.scale  # radius in pixels
            p.drawArc(QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), int(round(e.d * 16)), int(round(geom.arc_sweep(e) * 16)))  # arc (Qt angles run anticlockwise on screen)
            for q in geom.edge_ends(e):  # end points
                p.drawEllipse(self.to_screen(*q), 2.5, 2.5)  # dot
            p.drawLine(QPointF(c.x() - 3, c.y()), QPointF(c.x() + 3, c.y()))  # centre mark
            p.drawLine(QPointF(c.x(), c.y() - 3), QPointF(c.x(), c.y() + 3))  # centre mark
        elif e.kind == "ellipse":  # closed curve with a centre mark
            poly = geom.ellipse_polygon(e)  # outline
            for i in range(len(poly)):  # segments
                p.drawLine(self.to_screen(*poly[i]), self.to_screen(*poly[(i + 1) % len(poly)]))  # piece
            c = self.to_screen(e.a, e.b)  # centre
            p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))  # centre mark
            p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))  # centre mark
        elif e.kind == "spline":  # smooth curve with its fit points
            smp = geom.spline_samples(e.pts)  # curve
            for i in range(len(smp) - 1):  # segments
                p.drawLine(self.to_screen(*smp[i]), self.to_screen(*smp[i + 1]))  # piece
            for q in e.pts:  # fit points
                p.drawEllipse(self.to_screen(*q), 2.5, 2.5)  # dot
        else:  # circle with centre mark
            c = self.to_screen(e.a, e.b)  # centre
            p.drawEllipse(c, e.c * self.scale, e.c * self.scale)  # circle
            p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))  # centre mark
            p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))  # centre mark

    def _draw_size(self, p: QPainter, e: Entity) -> None:  # dimension text next to an entity
        p.save()  # keep pen
        p.setPen(QColor("#4B5563"))  # grey text
        if e.kind == "line":  # length at the middle
            m = self.to_screen((e.a + e.c) / 2, (e.b + e.d) / 2)  # middle
            p.drawText(QPointF(m.x() + 6, m.y() - 6), f"{e.length():.2f}")  # length
        elif e.kind == "rect" and e.rotatable:  # turned rectangle: size on the middle of the first two sides
            cs = geom.rect_corners(e)  # corners
            m1, m2 = self.to_screen((cs[0][0] + cs[1][0]) / 2, (cs[0][1] + cs[1][1]) / 2), self.to_screen((cs[1][0] + cs[2][0]) / 2, (cs[1][1] + cs[2][1]) / 2)  # side middles
            p.drawText(QPointF(m1.x() + 4, m1.y() + 14), f"{abs(e.c):.2f}")  # width
            p.drawText(QPointF(m2.x() + 6, m2.y()), f"{abs(e.d):.2f}  ({e.e:.1f}°)")  # height and angle
        elif e.kind == "rect":  # width under, height beside
            r = QRectF(self.to_screen(e.a, e.b), self.to_screen(e.a + e.c, e.b + e.d)).normalized()  # box
            p.drawText(QPointF(r.center().x() - 14, r.bottom() + 16), f"{abs(e.c):.2f}")  # width
            p.drawText(QPointF(r.right() + 6, r.center().y()), f"{abs(e.d):.2f}")  # height
        elif e.kind == "arc":  # radius
            c = self.to_screen(e.a, e.b)  # centre
            p.drawText(QPointF(c.x() + 6, c.y() - 6), f"R{e.c:.2f}")  # radius
        elif e.kind == "ellipse":  # both radii
            c = self.to_screen(e.a, e.b)  # centre
            p.drawText(QPointF(c.x() + 6, c.y() - 6), f"{e.c:.2f} x {e.d:.2f}")  # semi-axes
        elif e.kind == "spline":  # no size
            pass  # nothing
        else:  # diameter
            c = self.to_screen(e.a, e.b)  # centre
            p.drawText(QPointF(c.x() + e.c * self.scale * 0.72 + 4, c.y() - e.c * self.scale * 0.72 - 4), f"Ø{2 * e.c:.2f}")  # diameter
        p.restore()  # pen back

    # ---- mouse and keys ----------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # clicks
        if event.button() == Qt.RightButton:  # end a chain
            self.finish_chain()  # stop
            return  # done
        pos = self.to_mm(event.position())  # where
        if self.tool == "select" and self.begin_drag(*pos) is not None:  # grabbed something: dragging starts
            self.update()  # repaint
            return  # done
        self.click_mm(*pos)  # place a point

    def mouseMoveEvent(self, event) -> None:  # preview
        if self._drag is not None:  # dragging an entity
            self.drag_to(*self.to_mm(event.position()))  # solver moves the rest
            self._mouse = self.to_mm(event.position())  # cursor
            return  # done
        self._mouse = self.snap(*self.to_mm(event.position()))  # snapped mouse
        self.update()  # repaint

    def mouseReleaseEvent(self, event) -> None:  # end of a drag
        self.end_drag()  # save

    def wheelEvent(self, event) -> None:  # zoom
        self.scale = max(0.3, min(40.0, self.scale * (1.15 if event.angleDelta().y() > 0 else 1 / 1.15)))  # within limits
        self.update()  # repaint

    def keyPressEvent(self, event) -> None:  # Esc and Delete
        if event.key() == Qt.Key_Escape:  # end chain or tool
            if self._start is None:  # nothing pending
                self.set_tool("select")  # back to select
            self.finish_chain()  # stop the chain
        elif event.key() == Qt.Key_Delete:  # delete
            self.delete_selected()  # remove
        else:  # other keys
            super().keyPressEvent(event)  # default


def _distance(e: Entity, x: float, y: float) -> float:  # distance from a point to an entity's outline
    if e.kind == "circle":  # circle outline
        return abs(math.hypot(x - e.a, y - e.b) - e.c)  # radial gap
    if e.kind == "rect":  # four sides
        cs = geom.rect_corners(e)  # corners (turned when rotatable)
        return min(_seg(x, y, *cs[i], *cs[(i + 1) % 4]) for i in range(4))  # nearest side
    if e.kind == "arc":  # radial gap within the sweep, else the nearer end
        ang = (math.degrees(math.atan2(y - e.b, x - e.a)) - e.d) % 360  # angle from the start
        if ang <= geom.arc_sweep(e):  # inside the sweep
            return abs(math.hypot(x - e.a, y - e.b) - e.c)  # radial gap
        return min(math.hypot(x - px, y - py) for px, py in geom.edge_ends(e))  # nearer end
    if e.kind == "ellipse":  # nearest chord of the outline
        poly = geom.ellipse_polygon(e)  # outline
        return min(_seg(x, y, *poly[i], *poly[(i + 1) % len(poly)]) for i in range(len(poly)))  # nearest
    if e.kind == "spline":  # nearest piece of the curve
        smp = geom.spline_samples(e.pts)  # curve
        return min(_seg(x, y, *smp[i], *smp[i + 1]) for i in range(len(smp) - 1))  # nearest
    return _seg(x, y, e.a, e.b, e.c, e.d)  # line


def _named_points(e: Entity) -> dict:  # the points a relation can name on an entity
    if e.kind == "line":  # line
        return {"start": (e.a, e.b), "end": (e.c, e.d), "mid": ((e.a + e.c) / 2, (e.b + e.d) / 2)}  # ends and middle
    if e.kind == "arc":  # arc
        return {"start": geom.arc_point(e, e.d), "end": geom.arc_point(e, e.e), "centre": (e.a, e.b)}  # ends and centre
    if e.kind == "rect":  # rectangle
        cs = geom.rect_corners(e)  # corners
        return {"c0": cs[0], "c1": cs[1], "c2": cs[2], "c3": cs[3], "centre": ((cs[0][0] + cs[2][0]) / 2, (cs[0][1] + cs[2][1]) / 2)}  # corners and middle
    if e.kind == "spline":  # spline
        return {"start": tuple(e.pts[0]), "end": tuple(e.pts[-1])}  # ends
    return {"centre": (e.a, e.b)}  # circle, ellipse


def _nearest_point_name(e: Entity, click: tuple[float, float]) -> str:  # which point of an entity a click was nearest
    cands = _named_points(e)  # name -> point
    return min(cands, key=lambda k: math.hypot(cands[k][0] - click[0], cands[k][1] - click[1]))  # nearest


def _nearest_side_name(e: Entity, click: tuple[float, float]) -> str:  # which side of a rectangle a click was nearest ("" for a line)
    if e.kind != "rect":  # lines have no sides
        return ""  # none
    cs = geom.rect_corners(e)  # corners (turned when rotatable)
    sides = {name: (*cs[i], *cs[(i + 1) % 4]) for i, name in enumerate(("bottom", "right", "top", "left"))}  # sides
    return min(sides, key=lambda k: _seg(click[0], click[1], *sides[k]))  # nearest


def _part_for(kind: str, index: int, e: Entity, click: tuple[float, float], ents: list) -> str:  # point or side name the click means for this relation
    args = POINT_ARGS.get(kind)  # which clicks are points
    if args is None:  # relations on whole entities (rectangles still need a side)
        return _nearest_side_name(e, click)  # side or ""
    if kind == "tangent":  # end-point tangency only when both clicks are near an end of a line, arc or spline
        if all(x.kind in ("line", "arc", "spline") for x in ents):  # curves
            name = _nearest_point_name(e, click)  # nearest point
            pt = _named_points(e)[name]  # where it is
            return name if name in ("start", "end") and math.hypot(pt[0] - click[0], pt[1] - click[1]) < 2.0 else ""  # near an end
        return ""  # plain tangent
    return _nearest_point_name(e, click) if args[index] else _nearest_side_name(e, click)  # point or side


def _grab_point(e: Entity, x: float, y: float, reach: float) -> str | None:  # the end point of an entity near (x, y), or None to drag the whole entity
    pts = _named_points(e)  # candidates
    pts.pop("mid", None)  # the middle is not draggable alone
    if e.kind in ("circle", "ellipse"):  # centre drags the whole entity
        return None  # whole
    name = min(pts, key=lambda k: math.hypot(pts[k][0] - x, pts[k][1] - y))  # nearest
    if math.hypot(pts[name][0] - x, pts[name][1] - y) <= reach and not (e.kind in ("arc", "rect") and name in ("centre",)):  # close to an end point
        return name  # that point
    return None  # whole entity


def _seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:  # point to segment distance
    dx, dy = bx - ax, by - ay  # direction
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1.0)))  # projection
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))  # distance
