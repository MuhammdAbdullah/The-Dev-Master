"""Shared canvas behaviour for the schematic and board editors: grid, snapping, zoom and pan like the familiar PCB tool."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags, signals
from PySide6.QtGui import QColor, QPainter, QPen  # drawing
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView  # canvas

from ..engines.eda import geom  # snapping


class EditorView(QGraphicsView):  # base canvas (scene units are millimetres)
    """Wheel scrolls, Ctrl+wheel zooms at the pointer, right-drag pans, left button is for the active tool."""  # class purpose

    cursor_moved = Signal(float, float)  # pointer position in mm (for the status bar)
    message = Signal(str)  # one-line hints for the status bar
    changed = Signal(str)  # an edit was committed (name of the change)
    selection_changed = Signal(list)  # selected document items

    background = "#000000"  # canvas colour (subclasses set their own)
    grid_colour = "#202020"  # grid dot colour

    def __init__(self) -> None:  # build the canvas
        super().__init__()  # Qt view setup
        self.setScene(QGraphicsScene(self))  # empty scene
        self.scene().setSceneRect(QRectF(-200, -200, 700, 600))  # room to scroll around
        self.setRenderHint(QPainter.Antialiasing)  # smooth lines
        self.setMouseTracking(True)  # get moves without a button held (ghost previews)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)  # zoom where the pointer is
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)  # grid redraws cleanly
        self.setFocusPolicy(Qt.StrongFocus)  # receive keys
        self.grid = 1.27  # snap grid in mm
        self.show_grid = True  # draw the grid
        self._pan_from: QPointF | None = None  # right-drag start
        self._panned = False  # right button moved (so no context menu)
        self.scale(4, 4)  # start at a readable zoom (4 px per mm)

    # ---- coordinates ---------------------------------------------------------------
    def snap(self, p: QPointF) -> tuple[float, float]:  # scene point -> snapped mm tuple
        return geom.snap_pt((p.x(), p.y()), self.grid)  # nearest grid point

    def scene_pos(self, event) -> QPointF:  # mouse event -> scene point
        return self.mapToScene(event.position().toPoint())  # convert

    # ---- view ----------------------------------------------------------------------
    def zoom(self, factor: float) -> None:  # zoom at the pointer
        self.scale(factor, factor)  # scale the view

    def fit(self, rect: QRectF | None = None) -> None:  # fit a rectangle (or everything) in the window
        rect = rect or self.scene().itemsBoundingRect()  # what to show
        if not rect.isEmpty():  # something there
            self.fitInView(rect.adjusted(-5, -5, 5, 5), Qt.KeepAspectRatio)  # zoom to it

    def centre_on_mm(self, x: float, y: float, zoom_in: bool = True) -> None:  # jump to a place (used by the Messages panel)
        if zoom_in:  # show it large
            self.fitInView(QRectF(x - 12, y - 8, 24, 16), Qt.KeepAspectRatio)  # zoom to the area
        self.centerOn(x, y)  # centre it

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:  # canvas colour and grid dots
        painter.fillRect(rect, QColor(self.background))  # canvas
        if not self.show_grid:  # grid off
            return  # done
        step = self.grid * 2  # visible grid (every second snap point, like the familiar tool's coarse grid)
        px = step * self.transform().m11()  # grid step in pixels
        while px < 8:  # too dense to see
            step *= 5  # coarser
            px = step * self.transform().m11()  # pixels again
        painter.setPen(QPen(QColor(self.grid_colour), 0))  # one-pixel dots
        x = int(rect.left() / step) * step  # first column
        lines = []  # grid lines
        while x < rect.right():  # each column
            lines.append((x, rect.top(), x, rect.bottom()))  # vertical
            x += step  # next
        y = int(rect.top() / step) * step  # first row
        while y < rect.bottom():  # each row
            lines.append((rect.left(), y, rect.right(), y))  # horizontal
            y += step  # next
        for x0, y0, x1, y1 in lines:  # draw them
            painter.drawLine(QPointF(x0, y0), QPointF(x1, y1))  # one line

    # ---- mouse ---------------------------------------------------------------------
    def wheelEvent(self, event) -> None:  # wheel scrolls, Shift+wheel scrolls sideways, Ctrl+wheel zooms
        if event.modifiers() & Qt.ControlModifier:  # zoom
            self.zoom(1.2 if event.angleDelta().y() > 0 else 1 / 1.2)  # in or out
        elif event.modifiers() & Qt.ShiftModifier:  # sideways
            bar = self.horizontalScrollBar()  # horizontal bar
            bar.setValue(bar.value() - event.angleDelta().y())  # move it
        else:  # up and down
            bar = self.verticalScrollBar()  # vertical bar
            bar.setValue(bar.value() - event.angleDelta().y())  # move it

    def mousePressEvent(self, event) -> None:  # right button pans; others go to the tool
        if event.button() == Qt.RightButton:  # pan start
            self._pan_from = event.position()  # remember
            self._panned = False  # not moved yet
            event.accept()  # handled
            return  # done
        self.tool_press(self.scene_pos(event), event)  # active tool

    def mouseMoveEvent(self, event) -> None:  # pan or tool preview
        if self._pan_from is not None:  # panning
            d = event.position() - self._pan_from  # movement
            if abs(d.x()) + abs(d.y()) > 2:  # a real drag
                self._panned = True  # remember
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))  # sideways
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))  # up/down
            self._pan_from = event.position()  # new start
            return  # done
        p = self.scene_pos(event)  # scene point
        self.cursor_moved.emit(p.x(), p.y())  # status bar
        self.tool_move(p, event)  # active tool

    def mouseReleaseEvent(self, event) -> None:  # end pan or tool drag
        if event.button() == Qt.RightButton:  # pan end
            self._pan_from = None  # stop
            if not self._panned:  # a click, not a drag: finish the current tool step (familiar behaviour)
                self.tool_cancel_step()  # e.g. end the wire
            return  # done
        self.tool_release(self.scene_pos(event), event)  # active tool

    def mouseDoubleClickEvent(self, event) -> None:  # double click
        self.tool_double(self.scene_pos(event), event)  # active tool

    # ---- tool hooks (subclasses override) --------------------------------------------
    def tool_press(self, p: QPointF, event) -> None:  # left/middle press
        pass  # nothing by default

    def tool_move(self, p: QPointF, event) -> None:  # pointer moved
        pass  # nothing by default

    def tool_release(self, p: QPointF, event) -> None:  # button released
        pass  # nothing by default

    def tool_double(self, p: QPointF, event) -> None:  # double click
        pass  # nothing by default

    def tool_cancel_step(self) -> None:  # right click without drag
        pass  # nothing by default
