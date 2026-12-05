"""Simple shaded 3D viewport for STL meshes (orbit with the mouse, wheel to zoom, F to fit). Phase 2 hosts FreeCAD's own 3D view."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # rotation maths

from PySide6.QtCore import QPointF, Qt  # geometry and flags
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF  # drawing
from PySide6.QtWidgets import QWidget  # base widget

Tri = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]  # one triangle


class MeshView(QWidget):  # software-rendered shaded view
    """Painter's algorithm with flat shading; fine for parts and small assemblies (tens of thousands of triangles)."""  # class purpose

    def __init__(self) -> None:  # build the view
        super().__init__()  # Qt widget setup
        self.setMinimumSize(320, 240)  # usable size
        self.bodies: list[tuple[list[Tri], QColor, tuple[float, float, float]]] = []  # (triangles, colour, offset)
        self.yaw, self.pitch, self.zoom = -35.0, 25.0, 1.0  # view angles in degrees and zoom
        self._drag: QPointF | None = None  # mouse drag start
        self.light_style = False  # True: soft grey CAD background with a ground shadow
        self.show_triad = False  # True: x/y/z axes in the bottom-left corner
        self.view_name = ""  # name of the standard view shown bottom-left (cleared when the user orbits)
        self.display = "shaded"  # "shaded" or "wireframe"
        self.hint = "Drag to orbit · wheel to zoom · F to fit"  # help line
        self.setFocusPolicy(Qt.StrongFocus)  # receive key presses (F)

    def clear(self) -> None:  # remove all bodies
        self.bodies.clear()  # empty
        self.update()  # repaint

    def add_body(self, tris: list[Tri], colour: str = "#F5A524", offset: tuple[float, float, float] = (0, 0, 0)) -> None:  # add a mesh
        self.bodies.append((tris, QColor(colour), offset))  # keep it
        self.update()  # repaint

    def _project(self, p: tuple[float, float, float], cx: float, cy: float, scale: float) -> tuple[float, float, float]:  # 3D -> screen x, y and depth
        y, pi = math.radians(self.yaw), math.radians(self.pitch)  # angles
        x1 = p[0] * math.cos(y) - p[1] * math.sin(y)  # rotate about z
        y1 = p[0] * math.sin(y) + p[1] * math.cos(y)  # rotate about z
        z1 = p[2]  # height
        y2 = y1 * math.cos(pi) - z1 * math.sin(pi)  # tilt about x
        z2 = y1 * math.sin(pi) + z1 * math.cos(pi)  # tilt about x
        return cx + x1 * scale, cy - z2 * scale, y2  # screen position and depth

    def paintEvent(self, _event) -> None:  # draw everything
        painter = QPainter(self)  # painter
        if self.light_style:  # CAD-style soft grey gradient
            grad = QLinearGradient(0, 0, 0, self.height())  # top to bottom
            grad.setColorAt(0.0, QColor("#FFFFFF"))  # white top
            grad.setColorAt(1.0, QColor("#C9CDD2"))  # grey bottom
            painter.fillRect(self.rect(), grad)  # fill
        else:  # dark canvas in both themes
            painter.fillRect(self.rect(), QColor("#0B0D11"))  # fill
        pts = [tuple(v[i] + off[i] for i in range(3)) for tris, _c, off in self.bodies for t in tris for v in t]  # every vertex
        if not pts:  # nothing loaded
            painter.setPen(QColor("#A9B1BF"))  # muted text
            painter.drawText(self.rect(), Qt.AlignCenter, "No model yet")  # empty state
            return  # done
        lo = [min(p[i] for p in pts) for i in range(3)]  # bounding box low
        hi = [max(p[i] for p in pts) for i in range(3)]  # bounding box high
        centre = [(lo[i] + hi[i]) / 2 for i in range(3)]  # centre
        size = max(hi[i] - lo[i] for i in range(3)) or 1.0  # largest extent
        scale = 0.8 * min(self.width(), self.height()) / size * self.zoom  # fit to view
        cx, cy = self.width() / 2, self.height() / 2  # screen centre
        light = (0.3, -0.5, 0.8)  # light direction
        if self.light_style:  # ground shadow: footprint of the model on a plane just under it
            ground = lo[2] - centre[2] - 0.08 * size  # plane height
            path = QPainterPath()  # union of all footprints
            path.setFillRule(Qt.WindingFill)  # overlaps fill once
            for tris, _c, off in self.bodies:  # each body
                for t in tris:  # each triangle
                    s3 = [self._project((t[k][0] + off[0] - centre[0] + 0.04 * size, t[k][1] + off[1] - centre[1] + 0.04 * size, ground), cx, cy, scale) for k in range(3)]  # projected onto the ground
                    path.addPolygon(QPolygonF([QPointF(p[0], p[1]) for p in s3]))  # add footprint
            painter.setRenderHint(QPainter.Antialiasing, True)  # soft edge
            painter.fillPath(path, QColor(0, 0, 0, 45))  # light shadow
        faces = []  # (depth, polygon, colour)
        for body_no, (tris, colour, off) in enumerate(self.bodies):  # each body
            for t in tris:  # each triangle
                v = [tuple(t[k][i] + off[i] - centre[i] for i in range(3)) for k in range(3)]  # centred vertices
                ax, ay, az = (v[1][i] - v[0][i] for i in range(3))  # edge 1
                bx, by, bz = (v[2][i] - v[0][i] for i in range(3))  # edge 2
                n = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)  # normal
                length = math.sqrt(sum(c * c for c in n)) or 1.0  # normal length
                shade = 0.35 + 0.65 * abs(sum(n[i] * light[i] for i in range(3)) / length)  # flat shading, two-sided
                s = [self._project(p, cx, cy, scale) for p in v]  # projected corners
                faces.append((body_no, sum(p[2] for p in s) / 3, QPolygonF([QPointF(p[0], p[1]) for p in s]), colour.darker(int(100 / max(shade, 0.05)))))  # keep face
        body_depth = {}  # mean depth of each body
        for f in faces:  # each face
            body_depth.setdefault(f[0], []).append(f[1])  # collect depths
        body_depth = {k: sum(v) / len(v) for k, v in body_depth.items()}  # average per body
        faces.sort(key=lambda f: (-body_depth[f[0]], -f[1]))  # far bodies first, then far faces (big faces of one body no longer cover a body in front of it)
        faces = [f[1:] for f in faces]  # drop the body number
        painter.setRenderHint(QPainter.Antialiasing, False)  # faster
        for _depth, poly, colour in faces:  # draw back to front
            if self.display == "wireframe":  # edges only
                painter.setPen(colour.darker(130))  # edge colour
                painter.setBrush(Qt.NoBrush)  # no fill
            else:  # shaded
                painter.setPen(colour)  # edge in the same colour (no gaps)
                painter.setBrush(colour)  # fill
            painter.drawPolygon(poly)  # draw
        text = QColor("#2B2F36") if self.light_style else QColor("#A9B1BF")  # readable on the background
        if self.show_triad:  # axes in the corner
            painter.setRenderHint(QPainter.Antialiasing, True)  # smooth lines
            ox, oy = 42, self.height() - 52  # triad origin
            for axis, col, label in (((1, 0, 0), "#D7263D", "x"), ((0, 1, 0), "#2E9E44", "y"), ((0, 0, 1), "#1F5FD1", "z")):  # three axes
                px, py, _d = self._project(axis, ox, oy, 26)  # axis tip
                painter.setPen(QPen(QColor(col), 2))  # axis colour
                painter.drawLine(QPointF(ox, oy), QPointF(px, py))  # axis line
                painter.drawText(QPointF(px + 3, py + 3), label)  # axis name
        painter.setPen(text)  # text colour
        if self.view_name:  # standard view name
            painter.drawText(14, self.height() - 12, f"*{self.view_name}")  # like a CAD view label
        painter.drawText(self.width() - painter.fontMetrics().horizontalAdvance(self.hint) - 10, self.height() - 12, self.hint)  # help line bottom-right

    def mousePressEvent(self, event) -> None:  # start orbit
        self._drag = event.position()  # remember start

    def mouseMoveEvent(self, event) -> None:  # orbit
        if self._drag is not None:  # dragging
            d = event.position() - self._drag  # movement
            self.yaw += d.x() * 0.5  # turn
            self.pitch = max(-89.0, min(89.0, self.pitch + d.y() * 0.5))  # tilt within limits
            self.view_name = ""  # no longer a standard view
            self._drag = event.position()  # new start
            self.update()  # repaint

    def set_view(self, name: str, yaw: float, pitch: float) -> None:  # jump to a standard view
        self.yaw, self.pitch, self.view_name, self.zoom = yaw, pitch, name, 1.0  # angles, label and fit
        self.update()  # repaint

    def mouseReleaseEvent(self, _event) -> None:  # end orbit
        self._drag = None  # stop

    def wheelEvent(self, event) -> None:  # zoom
        self.zoom *= 1.15 if event.angleDelta().y() > 0 else 1 / 1.15  # in or out
        self.update()  # repaint

    def keyPressEvent(self, event) -> None:  # F zooms to fit (familiar CAD key)
        if event.key() == Qt.Key_F:  # F
            self.zoom = 1.0  # fit
            self.update()  # repaint
        else:  # other keys
            super().keyPressEvent(event)  # default
