"""On-canvas measuring and annotations for any 2D drawing view (schematic, PCB, electrical sheets and panels, fluid circuits).

A transparent layer sits over the view. It lets clicks through until a tool is chosen:
- Measure: click points; it shows each distance, dX, dY and angle, and the total. Three or more points also give the
  closed area and perimeter. Esc clears, Enter or double-click ends.
- Note: click to drop a sticky note. Cloud: drag a revision cloud round an area (optionally with a note).
Notes and clouds are saved in the project's annotations.json, so they come back next time and print with the drawing.
Scene units are millimetres unless the view sets measure_scale / measure_unit.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # annotations file
import math  # distances and angles
import time  # creation times
import uuid  # note ids
from pathlib import Path  # files

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer  # geometry, events, timer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen  # drawing
from PySide6.QtWidgets import QGraphicsView, QInputDialog, QWidget  # widgets

ANNOTATIONS_FILE = "annotations.json"  # in the project folder
NOTE_BG, NOTE_FG, CLOUD = "#FFF3A6", "#3A3000", "#D0342C"  # sticky note and revision cloud colours (generic, not any vendor's)
MEASURE = "#0A84FF"  # measure line colour


def polygon_area(pts: list[tuple[float, float]]) -> float:  # shoelace area of a closed polygon
    n = len(pts)  # corners
    return abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))) / 2 if n >= 3 else 0.0  # area


def measure_text(pts: list[tuple[float, float]], scale: float = 1.0, unit: str = "mm") -> list[str]:  # readout lines for a chain of points
    lines = []  # result
    total = 0.0  # chain length
    for i, (a, b) in enumerate(zip(pts, pts[1:]), 1):  # each leg
        dx, dy = (b[0] - a[0]) * scale, (b[1] - a[1]) * scale  # offsets (screen y grows downwards)
        d = math.hypot(dx, dy)  # length
        ang = math.degrees(math.atan2(-dy, dx)) + 0.0  # angle from +X, anticlockwise positive like a drawing
        ang = 0.0 if abs(ang) < 5e-10 else ang  # no "-0.0"
        up = 0.0 if abs(dy) < 5e-10 else -dy  # drawing dY (up is positive); exact zero so no "-0.000"
        dx = 0.0 if abs(dx) < 5e-10 else dx  # same for dX
        total += d  # add
        lines.append(f"Leg {i}: {d:.3f} {unit}   dX {dx:.3f}   dY {up:.3f}   angle {ang:.1f}°")  # one line
    if len(pts) > 2:  # a chain
        lines.append(f"Total length: {total:.3f} {unit}")  # sum
        area = polygon_area(pts) * scale * scale  # closed area
        perim = total + math.hypot((pts[0][0] - pts[-1][0]) * scale, (pts[0][1] - pts[-1][1]) * scale)  # closed perimeter
        lines.append(f"Closed area: {area:.3f} {unit}²   perimeter {perim:.3f} {unit}")  # area
    return lines  # readout


class AnnotationStore:  # notes and clouds of one project, by drawing key ("pcb/Schematic", "wiring/Sheet" ...)
    def __init__(self, folder: Path) -> None:  # project folder
        self.path = Path(folder) / ANNOTATIONS_FILE  # file
        self.data: dict[str, list[dict]] = {}  # key -> items
        if self.path.exists():  # saved before
            try:  # damaged files are ignored
                self.data = json.loads(self.path.read_text(encoding="utf-8"))  # load
            except ValueError:  # bad JSON
                self.data = {}  # start empty

    def items(self, key: str) -> list[dict]:  # notes and clouds of one drawing
        return self.data.setdefault(key, [])  # list (created when missing)

    def add(self, key: str, item: dict) -> dict:  # new note or cloud
        item = {"id": uuid.uuid4().hex[:8], "created": time.strftime("%Y-%m-%d %H:%M"), **item}  # with id and time
        self.items(key).append(item)  # keep
        self.save()  # write
        return item  # stored item

    def remove(self, key: str, item_id: str) -> None:  # delete one
        self.data[key] = [i for i in self.items(key) if i["id"] != item_id]  # without it
        self.save()  # write

    def save(self) -> None:  # write the file
        self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")  # JSON


def paint_annotations(p: QPainter, items: list[dict], to_px, px_per_unit: float = 1.0) -> None:  # draw notes and clouds with a point-mapping function (screen or PDF)
    font = QFont("Arial")  # readable font
    font.setPixelSize(max(9, int(11 * min(px_per_unit, 1.6))))  # size follows the zoom a little
    p.setFont(font)  # use it
    for it in items:  # each annotation
        if it.get("kind") == "cloud":  # revision cloud
            a, b = to_px(it["x"], it["y"]), to_px(it["x"] + it["w"], it["y"] + it["h"])  # corners
            r = QRectF(a, b).normalized()  # rectangle
            p.setPen(QPen(QColor(CLOUD), 1.6))  # red line
            p.setBrush(Qt.NoBrush)  # hollow
            p.drawPath(_cloud_path(r))  # scalloped outline
            if it.get("text"):  # tagged cloud
                p.setPen(QColor(CLOUD))  # red text
                p.drawText(QPointF(r.left(), r.top() - 4), it["text"])  # label above
        else:  # sticky note
            at = to_px(it["x"], it["y"])  # corner
            fm = p.fontMetrics()  # text size
            lines = str(it.get("text", "")).splitlines() or [""]  # lines
            w = max(fm.horizontalAdvance(ln) for ln in lines) + 10  # width
            h = fm.height() * len(lines) + 8  # height
            box = QRectF(at.x(), at.y(), w, h)  # note box
            p.setPen(QPen(QColor("#B39B00"), 1))  # outline
            p.setBrush(QBrush(QColor(NOTE_BG)))  # yellow
            p.drawRect(box)  # box
            p.setPen(QColor(NOTE_FG))  # text colour
            for i, ln in enumerate(lines):  # each line
                p.drawText(QPointF(box.left() + 5, box.top() + 4 + fm.ascent() + i * fm.height()), ln)  # text


def _cloud_path(r: QRectF) -> QPainterPath:  # revision cloud: small arcs round a rectangle
    path = QPainterPath()  # outline
    step = max(8.0, min(r.width(), r.height()) / 6)  # arc size
    pts = []  # points round the rectangle
    for side in ((r.topLeft(), r.topRight()), (r.topRight(), r.bottomRight()), (r.bottomRight(), r.bottomLeft()), (r.bottomLeft(), r.topLeft())):  # clockwise sides
        a, b = side  # ends
        n = max(1, int(math.hypot(b.x() - a.x(), b.y() - a.y()) / step))  # arcs on this side
        for i in range(n):  # each arc start
            pts.append(QPointF(a.x() + (b.x() - a.x()) * i / n, a.y() + (b.y() - a.y()) * i / n))  # point
    if not pts:  # empty rectangle
        return path  # nothing
    path.moveTo(pts[0])  # start
    centre = r.center()  # bulge outwards from the middle
    for a, b in zip(pts, pts[1:] + pts[:1]):  # each arc
        mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)  # chord middle
        out = QPointF(mid.x() - centre.x(), mid.y() - centre.y())  # outward direction
        ln = math.hypot(out.x(), out.y()) or 1.0  # length
        bulge = step * 0.45  # arc height
        path.quadTo(QPointF(mid.x() + out.x() / ln * bulge, mid.y() + out.y() / ln * bulge), b)  # arc
    return path  # cloud


class CanvasOverlay(QWidget):  # transparent layer over a QGraphicsView for measuring and annotations
    """mode: "" (clicks go to the drawing), "measure", "note" or "cloud"."""  # class purpose

    def __init__(self, view: QGraphicsView, store: AnnotationStore | None, key: str) -> None:  # attach to a view
        super().__init__(view)  # child of the view frame (not the viewport, which scrolls its children)
        self.view, self.store, self.key = view, store, key  # what it covers
        self.mode = ""  # no tool
        self.points: list[tuple[float, float]] = []  # measure points (scene units)
        self.finished = False  # measure chain ended
        self.cursor_pt: tuple[float, float] | None = None  # rubber-band end
        self._drag: tuple[float, float] | None = None  # cloud drag start
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)  # clicks pass through until a tool runs
        self.setAttribute(Qt.WA_NoSystemBackground, True)  # see-through
        self.setMouseTracking(True)  # rubber band follows
        self.setFocusPolicy(Qt.StrongFocus)  # Esc and Enter
        self._last = None  # last view state (zoom and scroll), to repaint when it changes
        self._timer = QTimer(self)  # watches the view for zoom and scroll
        self._timer.setInterval(120)  # ms
        self._timer.timeout.connect(self._watch)  # check
        self._timer.start()  # run
        view.viewport().installEventFilter(self)  # follow resizes
        self._fit()  # cover the viewport
        self.show()  # visible (draws notes)
        self.raise_()  # on top

    # ---- geometry --------------------------------------------------------------------
    def _fit(self) -> None:  # cover exactly the viewport
        self.setGeometry(self.view.viewport().geometry())  # same rectangle

    def eventFilter(self, obj: QObject, ev: QEvent) -> bool:  # viewport resized
        if ev.type() == QEvent.Resize:  # size changed
            self._fit()  # follow
        return False  # never swallow

    def _watch(self) -> None:  # repaint when the view zooms or scrolls
        t = self.view.transform()  # zoom
        state = (t.m11(), t.m22(), t.dx(), t.dy(), self.view.horizontalScrollBar().value(), self.view.verticalScrollBar().value())  # view state
        if state != self._last:  # changed
            self._last = state  # remember
            self.update()  # repaint

    def to_px(self, x: float, y: float) -> QPointF:  # scene point -> overlay pixel
        return QPointF(self.view.mapFromScene(QPointF(x, y)))  # same origin as the viewport

    def to_scene(self, pos: QPointF) -> tuple[float, float]:  # overlay pixel -> scene point
        s = self.view.mapToScene(pos.toPoint())  # scene
        return (s.x(), s.y())  # tuple

    @property  # computed
    def scale_unit(self) -> tuple[float, str]:  # scene units -> display units
        return float(getattr(self.view, "measure_scale", 1.0)), str(getattr(self.view, "measure_unit", "mm"))  # mm unless the view says otherwise

    # ---- tools ---------------------------------------------------------------------------
    def set_mode(self, mode: str) -> None:  # choose a tool ("" ends it)
        self.mode = mode  # remember
        self.points, self.finished, self.cursor_pt, self._drag = [], False, None, None  # fresh
        self.setAttribute(Qt.WA_TransparentForMouseEvents, not mode)  # catch clicks only while a tool runs
        self.setCursor(Qt.CrossCursor if mode else Qt.ArrowCursor)  # cross while measuring
        if mode:  # tool on
            self.setFocus()  # keys
        self.update()  # repaint

    def add_point(self, x: float, y: float) -> None:  # measure: one more point (scene units)
        if self.finished:  # a new chain
            self.points, self.finished = [], False  # restart
        self.points.append((x, y))  # keep
        self.update()  # repaint

    def readout(self) -> list[str]:  # measure text for the current chain
        s, u = self.scale_unit  # units
        return measure_text(self.points, s, u)  # lines

    def add_note(self, x: float, y: float, text: str) -> dict | None:  # sticky note at a scene point
        if self.store is None or not text:  # nowhere to keep it
            return None  # nothing
        item = self.store.add(self.key, {"kind": "note", "x": x, "y": y, "text": text})  # stored
        self.update()  # repaint
        return item  # note

    def add_cloud(self, x0: float, y0: float, x1: float, y1: float, text: str = "") -> dict | None:  # revision cloud round a scene rectangle
        if self.store is None:  # nowhere to keep it
            return None  # nothing
        item = self.store.add(self.key, {"kind": "cloud", "x": min(x0, x1), "y": min(y0, y1), "w": abs(x1 - x0), "h": abs(y1 - y0), "text": text})  # stored
        self.update()  # repaint
        return item  # cloud

    def annotations(self) -> list[dict]:  # notes and clouds of this drawing
        return self.store.items(self.key) if self.store else []  # list

    def clear_annotations(self) -> int:  # remove every note and cloud on this drawing
        n = len(self.annotations())  # how many
        if self.store is not None:  # has a file
            self.store.data[self.key] = []  # none
            self.store.save()  # write
        self.update()  # repaint
        return n  # removed

    # ---- events ---------------------------------------------------------------------------
    def mousePressEvent(self, ev) -> None:  # tool click
        pt = self.to_scene(ev.position())  # scene point
        if ev.button() == Qt.RightButton:  # right click ends the tool
            self.set_mode("")  # off
            return  # done
        if self.mode == "measure":  # measuring
            self.add_point(*pt)  # one more point
        elif self.mode == "note":  # note
            text, ok = QInputDialog.getMultiLineText(self, "Note", "Note text:")  # ask
            if ok and text.strip():  # given
                self.add_note(pt[0], pt[1], text.strip())  # store
        elif self.mode == "cloud":  # cloud drag starts
            self._drag = pt  # remember

    def mouseMoveEvent(self, ev) -> None:  # rubber band
        self.cursor_pt = self.to_scene(ev.position())  # pointer
        self.update()  # repaint

    def mouseReleaseEvent(self, ev) -> None:  # cloud drag ends
        if self.mode == "cloud" and self._drag is not None:  # finishing a cloud
            end = self.to_scene(ev.position())  # other corner
            if abs(end[0] - self._drag[0]) > 0.5 and abs(end[1] - self._drag[1]) > 0.5:  # a real area
                text, ok = QInputDialog.getText(self, "Revision cloud", "Tag (optional):")  # ask
                self.add_cloud(self._drag[0], self._drag[1], end[0], end[1], text.strip() if ok else "")  # store
            self._drag = None  # done

    def mouseDoubleClickEvent(self, _ev) -> None:  # end the measure chain
        self.finished = True  # done
        self.update()  # repaint

    def keyPressEvent(self, ev) -> None:  # Esc clears, Enter ends
        if ev.key() == Qt.Key_Escape:  # clear and stop
            self.set_mode("")  # off
        elif ev.key() in (Qt.Key_Return, Qt.Key_Enter):  # end the chain
            self.finished = True  # done
            self.update()  # repaint
        else:  # anything else goes to the view
            super().keyPressEvent(ev)  # default

    def paintEvent(self, _ev) -> None:  # notes, clouds and the measure chain
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        paint_annotations(p, self.annotations(), self.to_px, self.view.transform().m11() / 4)  # notes and clouds
        pts = list(self.points)  # measure points
        if self.mode == "measure" and self.cursor_pt and pts and not self.finished:  # rubber band to the pointer
            pts = pts + [self.cursor_pt]  # live leg
        if pts:  # something measured
            p.setPen(QPen(QColor(MEASURE), 1.5, Qt.DashLine))  # dashed blue
            px = [self.to_px(*q) for q in pts]  # pixels
            for a, b in zip(px, px[1:]):  # legs
                p.drawLine(a, b)  # leg
            p.setBrush(QBrush(QColor(MEASURE)))  # dots
            for q in px:  # each point
                p.drawEllipse(q, 3, 3)  # dot
            s, u = self.scale_unit  # units
            lines = measure_text(pts, s, u)  # readout
            if lines:  # something to say
                font = QFont("Consolas")  # monospace
                font.setPixelSize(12)  # readable
                p.setFont(font)  # use
                fm = p.fontMetrics()  # sizes
                w = max(fm.horizontalAdvance(ln) for ln in lines) + 12  # box width
                h = fm.height() * len(lines) + 8  # box height
                box = QRectF(8, 8, w, h)  # top-left corner of the view
                p.setPen(QPen(QColor(MEASURE), 1))  # outline
                p.setBrush(QBrush(QColor(255, 255, 255, 230)))  # white
                p.drawRect(box)  # box
                p.setPen(QColor("#0B2545"))  # dark text
                for i, ln in enumerate(lines):  # each line
                    p.drawText(QPointF(14, 12 + fm.ascent() + i * fm.height()), ln)  # text
        p.end()  # done


def views_of(page) -> list[tuple[str, QGraphicsView]]:  # 2D drawing views a workspace offers for measuring, notes and printing
    if hasattr(page, "print_pages"):  # the workspace lists them
        return [(t, v) for t, v in page.print_pages() if isinstance(v, QGraphicsView)]  # its views
    return [(v.objectName() or f"View {i + 1}", v) for i, v in enumerate(page.findChildren(QGraphicsView))]  # every view it has


def overlay_for(page, ctx) -> CanvasOverlay | None:  # the overlay of the drawing the user sees now (created on first use)
    views = [(t, v) for t, v in views_of(page) if v.isVisible()] or views_of(page)  # shown views first
    if not views:  # no 2D drawing here (3D views have their own tools)
        return None  # nothing
    title, view = views[0]  # the visible one
    ov = getattr(view, "_axiom_overlay", None)  # made before?
    if ov is None:  # first time
        store = getattr(ctx, "_axiom_annotations", None)  # one store per project
        if store is None or Path(store.path).parent != Path(ctx.project.folder):  # none or another project
            store = AnnotationStore(ctx.project.folder)  # load
            ctx._axiom_annotations = store  # share
        ov = CanvasOverlay(view, store, f"{page.spec.id}/{title}")  # attach
        view._axiom_overlay = ov  # remember
    return ov  # overlay
