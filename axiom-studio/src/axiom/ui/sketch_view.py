"""2D sketch canvas: grid, lines, rectangles and circles, snapping to the grid and to end points, sizes shown on every entity."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QColor, QPainter, QPen  # drawing
from PySide6.QtWidgets import QWidget  # base widget

from ..engines.sketch import Entity, Sketch  # sketch model

TOOL_NAMES = {"select": "Select", "line": "Line", "rect": "Rectangle", "circle": "Circle"}  # tool labels


class SketchView(QWidget):  # the sketch editor canvas
    """Click to place points: Line chains until Esc or right-click; Rectangle and Circle take two clicks. Delete removes the selected entity."""  # class purpose

    changed = Signal()  # an entity was added, removed or resized
    selection_changed = Signal()  # the selected entity changed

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

    # ---- coordinates -------------------------------------------------------------------
    def to_screen(self, x: float, y: float) -> QPointF:  # mm -> pixels (origin in the middle, y up)
        return QPointF(self.width() / 2 + x * self.scale, self.height() / 2 - y * self.scale)  # point

    def to_mm(self, p: QPointF) -> tuple[float, float]:  # pixels -> mm
        return ((p.x() - self.width() / 2) / self.scale, (self.height() / 2 - p.y()) / self.scale)  # point

    def snap(self, x: float, y: float) -> tuple[float, float]:  # snap to end points first, then to the 1 mm grid
        reach = 8 / self.scale  # 8 pixels in mm
        for e in self.sketch.entities:  # end points and centres
            pts = [(e.a, e.b), (e.c, e.d)] if e.kind == "line" else [(e.a, e.b)]  # snap targets
            for px, py in pts:  # each target
                if math.hypot(px - x, py - y) <= reach:  # close enough
                    return px, py  # coincident
        if self._start and math.hypot(self._start[0] - x, self._start[1] - y) <= reach:  # back to the chain start
            return self._start  # same point
        return round(x), round(y)  # grid

    # ---- tools (also used by tests) ----------------------------------------------------
    def set_tool(self, tool: str) -> None:  # change tool
        self.tool = tool  # store
        self._start = None  # forget a half-finished entity
        self.update()  # repaint

    def click_mm(self, x: float, y: float) -> Entity | None:  # one click at a position in mm; returns an entity when one is finished
        x, y = self.snap(x, y)  # snapped point
        made = None  # nothing yet
        if self.tool == "select":  # pick
            self.selected = self.pick(x, y)  # nearest entity
            self.selection_changed.emit()  # tell the panel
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
        if made:  # something new
            self.selected = made  # select it so its size can be typed
            self.changed.emit()  # tell the workspace
            self.selection_changed.emit()  # and the panel
        self.update()  # repaint
        return made  # entity or None

    def finish_chain(self) -> None:  # Esc or right-click ends a line chain
        self._start = None  # forget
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
        for e in self.sketch.entities:  # each entity
            colour = QColor("#E07B00") if e is self.selected else QColor("#1F5FD1")  # selected orange, others blue
            p.setPen(QPen(colour, 2))  # entity pen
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
            elif self.tool == "circle":  # rubber band circle
                r = math.hypot(mx - sx, my - sy) * self.scale  # radius in pixels
                p.drawEllipse(self.to_screen(sx, sy), r, r)  # preview
        p.setPen(QColor("#2B2F36"))  # text
        p.drawText(10, 18, f"{self.sketch.name} on {self.sketch.plane} · tool: {TOOL_NAMES.get(self.tool, self.tool)}")  # what is being edited
        hint = "Click to place points · Esc or right-click ends a line chain · Delete removes · wheel zooms"  # help
        p.drawText(self.width() - p.fontMetrics().horizontalAdvance(hint) - 10, self.height() - 10, hint)  # bottom-right
        p.drawText(10, self.height() - 10, f"x {self._mouse[0]:.1f}  y {self._mouse[1]:.1f} mm")  # cursor position

    def _draw_entity(self, p: QPainter, e: Entity) -> None:  # one shape
        if e.kind == "line":  # line with end points
            a, b = self.to_screen(e.a, e.b), self.to_screen(e.c, e.d)  # ends
            p.drawLine(a, b)  # line
            for q in (a, b):  # end points
                p.drawEllipse(q, 2.5, 2.5)  # dot
        elif e.kind == "rect":  # rectangle
            p.drawRect(QRectF(self.to_screen(e.a, e.b), self.to_screen(e.a + e.c, e.b + e.d)).normalized())  # box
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
        elif e.kind == "rect":  # width under, height beside
            r = QRectF(self.to_screen(e.a, e.b), self.to_screen(e.a + e.c, e.b + e.d)).normalized()  # box
            p.drawText(QPointF(r.center().x() - 14, r.bottom() + 16), f"{abs(e.c):.2f}")  # width
            p.drawText(QPointF(r.right() + 6, r.center().y()), f"{abs(e.d):.2f}")  # height
        else:  # diameter
            c = self.to_screen(e.a, e.b)  # centre
            p.drawText(QPointF(c.x() + e.c * self.scale * 0.72 + 4, c.y() - e.c * self.scale * 0.72 - 4), f"Ø{2 * e.c:.2f}")  # diameter
        p.restore()  # pen back

    # ---- mouse and keys ----------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # clicks
        if event.button() == Qt.RightButton:  # end a chain
            self.finish_chain()  # stop
            return  # done
        self.click_mm(*self.to_mm(event.position()))  # place a point

    def mouseMoveEvent(self, event) -> None:  # preview
        self._mouse = self.snap(*self.to_mm(event.position()))  # snapped mouse
        self.update()  # repaint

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
        x0, x1 = sorted((e.a, e.a + e.c))  # x range
        y0, y1 = sorted((e.b, e.b + e.d))  # y range
        sides = [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]  # edges
        return min(_seg(x, y, *s) for s in sides)  # nearest side
    return _seg(x, y, e.a, e.b, e.c, e.d)  # line


def _seg(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:  # point to segment distance
    dx, dy = bx - ax, by - ay  # direction
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy or 1.0)))  # projection
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))  # distance
