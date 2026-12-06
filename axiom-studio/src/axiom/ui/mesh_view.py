"""Simple shaded 3D viewport for STL meshes (orbit with the mouse, wheel to zoom, F to fit). Phase 2 hosts FreeCAD's own 3D view."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # rotation maths

from PySide6.QtCore import QPointF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF  # drawing
from PySide6.QtWidgets import QWidget  # base widget

from axiom.ui.mesh_refine import refine  # split long triangles
from axiom.ui.mesh_camera import CameraMixin  # perspective, FOV and presets

CUBE_VIEWS = {"Front": (0.0, 0.0), "Back": (180.0, 0.0), "Top": (0.0, 89.0), "Bottom": (0.0, -89.0), "Right": (-90.0, 0.0), "Left": (90.0, 0.0)}  # view cube faces -> yaw, pitch
CUBE_FACES = {"Front": ((0, -1, 0), [(-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1)]), "Back": ((0, 1, 0), [(1, 1, -1), (-1, 1, -1), (-1, 1, 1), (1, 1, 1)]),  # cube corners per face
              "Right": ((1, 0, 0), [(1, -1, -1), (1, 1, -1), (1, 1, 1), (1, -1, 1)]), "Left": ((-1, 0, 0), [(-1, 1, -1), (-1, -1, -1), (-1, -1, 1), (-1, 1, 1)]),  # sides
              "Top": ((0, 0, 1), [(-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]), "Bottom": ((0, 0, -1), [(-1, 1, -1), (1, 1, -1), (1, -1, -1), (-1, -1, -1)])}  # top and bottom
CREASE_COS = 0.8  # neighbouring faces whose normals differ by more than about 37 degrees draw an edge line

Tri = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]  # one triangle


class MeshView(CameraMixin, QWidget):  # software-rendered shaded view
    """Painter's algorithm with flat shading; fine for parts and small assemblies (tens of thousands of triangles)."""  # class purpose

    def __init__(self) -> None:  # build the view
        super().__init__()  # Qt widget setup
        self.setMinimumSize(320, 240)  # usable size
        self.bodies: list[tuple[list[Tri], QColor, tuple[float, float, float]]] = []  # (triangles, colour, offset)
        self.yaw, self.pitch, self.zoom = -35.0, 25.0, 1.0  # view angles in degrees and zoom
        self._drag: QPointF | None = None  # mouse drag start
        self._drag_button = Qt.NoButton  # which button started the drag: left orbits, middle pans
        self.pan = QPointF(0, 0)  # screen shift of the model centre in pixels (middle-button drag)
        self.light_style = False  # True: soft grey CAD background with a ground shadow
        self.show_triad = False  # True: x/y/z axes in the bottom-left corner
        self.show_cube = False  # True: clickable view cube in the top-right corner
        self.show_edges = False  # True: dark edge lines on feature edges of the shaded model
        self._cube_hit: list[tuple[str, QPolygonF]] = []  # view cube faces drawn last time (for clicks)
        self._press: QPointF | None = None  # where the mouse went down (a click is a press with no drag)
        self._refine_cache: dict = {}  # split triangles per body
        self._edge_cache: dict[int, tuple[int, list[tuple[bool, bool, bool]]]] = {}  # per body: triangle count and crease flags
        self.view_name = ""  # name of the standard view shown bottom-left (cleared when the user orbits)
        self.display = "shaded"  # "shaded" or "wireframe"
        self.ref_overlays: list[dict] = []  # reference planes, axes and points drawn over the model (see ui/refgeom_draw.py)
        self.hint = "Drag to orbit · middle-drag to pan · wheel to zoom · F to fit"  # help line
        self.setFocusPolicy(Qt.StrongFocus)  # receive key presses (F)
        self._init_picking()  # face and edge picking (off until enabled)

    def clear(self) -> None:  # remove all bodies
        self.bodies.clear()  # empty
        self.body_keys.clear()  # their names
        self._body_pick.clear()  # their pick data
        self.update()  # repaint

    def add_body(self, tris: list[Tri], colour: str = "#F5A524", offset: tuple[float, float, float] = (0, 0, 0), key: str | None = None, pick=None) -> None:  # add a mesh (key names the body for hide/show and picking; pick is an engines.picking.PickMesh whose triangles are tris)
        self.bodies.append((tris, QColor(colour), offset))  # keep it
        self.body_keys.append(key)  # its name
        self._body_pick.append(pick)  # its face and edge map
        self.update()  # repaint

    def crease_flags(self, tris: list[Tri]) -> list[tuple[bool, bool, bool]]:  # per triangle, which of its three edges are feature edges (sharp or open)
        cached = self._edge_cache.get(id(tris))  # same list as last time
        if cached and cached[0] == len(tris):  # unchanged
            return cached[1]  # reuse

        def key(p):  # vertex key that tolerates float noise
            return (round(p[0], 4), round(p[1], 4), round(p[2], 4))  # rounded
        normals = []  # unit normal of each triangle
        edges: dict[tuple, list[int]] = {}  # edge -> triangles using it
        for i, t in enumerate(tris):  # each triangle
            ax, ay, az = (t[1][k] - t[0][k] for k in range(3))  # edge 1
            bx, by, bz = (t[2][k] - t[0][k] for k in range(3))  # edge 2
            n = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)  # normal
            ln = math.sqrt(sum(c * c for c in n)) or 1.0  # length
            normals.append(tuple(c / ln for c in n))  # unit
            for k in range(3):  # three edges
                a, b = key(t[k]), key(t[(k + 1) % 3])  # ends
                edges.setdefault((a, b) if a < b else (b, a), []).append(i)  # register
        out = []  # result
        for i, t in enumerate(tris):  # each triangle
            flags = []  # its three edges
            for k in range(3):  # each edge
                a, b = key(t[k]), key(t[(k + 1) % 3])  # ends
                users = edges[(a, b) if a < b else (b, a)]  # who shares it
                if len(users) != 2:  # open edge or a junction
                    flags.append(True)  # draw it
                else:  # two faces: sharp enough?
                    j = users[0] if users[1] == i else users[1]  # the other
                    flags.append(sum(normals[i][c] * normals[j][c] for c in range(3)) < CREASE_COS)  # crease
            out.append((flags[0], flags[1], flags[2]))  # frozen
        self._edge_cache[id(tris)] = (len(tris), out)  # keep
        return out  # flags

    def _refined(self, tris: list[Tri], creases: list | None, max_len: float):  # triangles to draw: long ones split (cached while the mesh and the size stay the same)
        key = (id(tris), len(tris), round(max_len, 3), creases is not None, tris[0] if tris else 0, tris[len(tris) // 2] if tris else 0, tris[-1] if tris else 0)  # what the result depends on (corners guard against a reused list id)
        hit = self._refine_cache.get(key)  # same as last frame
        if hit is None:  # first time
            hit = refine(tris, creases, max_len)  # split
            if len(self._refine_cache) > 24:  # do not grow without limit
                self._refine_cache.clear()  # start again
            self._refine_cache[key] = hit  # keep
        return hit  # list of (index, corners, flags)

    def _project(self, p: tuple[float, float, float], cx: float, cy: float, scale: float, dist: float | None = None) -> tuple[float, float, float]:  # 3D -> screen x, y and depth (dist: eye distance for perspective, None = orthographic)
        return self.project_point(p, self.yaw, self.pitch, cx, cy, scale, dist)  # see mesh_camera.CameraMixin

    def paintEvent(self, _event) -> None:  # draw everything
        painter = QPainter(self)  # painter
        if self.light_style:  # CAD-style soft grey gradient
            grad = QLinearGradient(0, 0, 0, self.height())  # top to bottom
            grad.setColorAt(0.0, QColor("#CFDBEA"))  # soft blue-grey top, like a CAD viewport
            grad.setColorAt(1.0, QColor("#F7F9FC"))  # near white bottom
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
        cx, cy = self.width() / 2 + self.pan.x(), self.height() / 2 + self.pan.y()  # screen centre of the model (shifted by panning)
        light = self.light_dir  # light direction (see light presets)
        eye = self.camera_distance(size)  # None when orthographic
        self._frame_eye = eye  # picking and highlights project the same way
        if self.light_style:  # ground shadow: footprint of the model on a plane just under it
            ground = lo[2] - centre[2] - 0.08 * size  # plane height
            path = QPainterPath()  # union of all footprints
            path.setFillRule(Qt.WindingFill)  # overlaps fill once
            for bi, (tris, _c, off) in enumerate(self.bodies):  # each body
                if self._body_hidden(bi):  # hidden bodies cast no shadow
                    continue  # skip
                for t in tris:  # each triangle
                    s3 = [self._project((t[k][0] + off[0] - centre[0] + 0.04 * size, t[k][1] + off[1] - centre[1] + 0.04 * size, ground), cx, cy, scale, eye) for k in range(3)]  # projected onto the ground
                    path.addPolygon(QPolygonF([QPointF(p[0], p[1]) for p in s3]))  # add footprint
            painter.setRenderHint(QPainter.Antialiasing, True)  # soft edge
            painter.fillPath(path, QColor(0, 0, 0, 45))  # light shadow
        faces = []  # (depth, polygon, colour)
        marks = self._pick_marks()  # picked and hovered faces
        zdone = self.display == "shaded" and self.paint_zbuffer(painter, centre, cx, cy, scale, eye, size, light, marks)  # per-pixel visibility for meshes small enough; else the painter's sort below
        for body_no, (tris, colour, off) in enumerate([] if zdone else self.bodies):  # each body
            if self._body_hidden(body_no):  # hidden
                continue  # skip
            creases = self.crease_flags(tris) if (self.show_edges or self.display == "wireframe") else None  # sharp edges of this body (the wireframe shows only these)
            for ti, t, crease_t in self._refined(tris, creases, size / 8):  # each triangle, long ones split so the back-to-front sort is right
                v = [tuple(t[k][i] + off[i] - centre[i] for i in range(3)) for k in range(3)]  # centred vertices
                ax, ay, az = (v[1][i] - v[0][i] for i in range(3))  # edge 1
                bx, by, bz = (v[2][i] - v[0][i] for i in range(3))  # edge 2
                n = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)  # normal
                length = math.sqrt(sum(c * c for c in n)) or 1.0  # normal length
                shade = 0.35 + 0.65 * abs(sum(n[i] * light[i] for i in range(3)) / length)  # flat shading, two-sided
                s = [self._project(p, cx, cy, scale, eye) for p in v]  # projected corners
                faces.append((body_no, sum(p[2] for p in s) / 3, QPolygonF([QPointF(p[0], p[1]) for p in s]), self._tint(marks, body_no, ti, colour).darker(int(100 / max(shade, 0.05))), crease_t))  # keep face
        body_depth = {}  # mean depth of each body
        for f in faces:  # each face
            body_depth.setdefault(f[0], []).append(f[1])  # collect depths
        body_depth = {k: sum(v) / len(v) for k, v in body_depth.items()}  # average per body
        faces.sort(key=lambda f: (-body_depth[f[0]], -f[1]))  # far bodies first, then far faces (big faces of one body no longer cover a body in front of it)
        faces = [f[1:] for f in faces]  # drop the body number
        painter.setRenderHint(QPainter.Antialiasing, False)  # faster
        edge_pen = QPen(QColor("#1B1F27"), 1.1)  # feature edge lines
        for _depth, poly, colour, crease in faces:  # draw back to front
            if self.display == "wireframe":  # feature edges only (not every mesh triangle)
                painter.setPen(colour.darker(160))  # edge colour
                for k in range(3):  # each edge
                    if crease and crease[k]:  # sharp or open
                        painter.drawLine(poly[k], poly[(k + 1) % 3])  # edge
                continue  # no fill
            painter.setPen(colour)  # edge in the same colour (no gaps)
            painter.setBrush(colour)  # fill
            painter.drawPolygon(poly)  # draw
            if crease:  # outline the sharp edges of this face (later, nearer faces cover hidden ones)
                painter.setPen(edge_pen)  # dark line
                for k in range(3):  # each edge
                    if crease[k]:  # sharp
                        painter.drawLine(poly[k], poly[(k + 1) % 3])  # edge
        self._paint_pick_edges(painter, centre, cx, cy, scale)  # picked and hovered edges on top
        text = QColor("#2B2F36") if self.light_style else QColor("#A9B1BF")  # readable on the background
        from .refgeom_draw import paint_refs  # reference geometry overlay
        painter.setRenderHint(QPainter.Antialiasing, True)  # smooth overlay lines
        paint_refs(self, painter, centre, cx, cy, scale)  # planes, axes, points
        if self.show_triad:  # axes in the corner
            painter.setRenderHint(QPainter.Antialiasing, True)  # smooth lines
            ox, oy = 42, self.height() - 52  # triad origin
            for axis, col, label in (((1, 0, 0), "#D7263D", "x"), ((0, 1, 0), "#2E9E44", "y"), ((0, 0, 1), "#1F5FD1", "z")):  # three axes
                px, py, _d = self._project(axis, ox, oy, 26)  # axis tip
                painter.setPen(QPen(QColor(col), 2))  # axis colour
                painter.drawLine(QPointF(ox, oy), QPointF(px, py))  # axis line
                painter.drawText(QPointF(px + 3, py + 3), label)  # axis name
        if self.show_cube:  # view cube
            self._paint_cube(painter)  # top-right corner
        painter.setPen(text)  # text colour
        if self.view_name:  # standard view name
            painter.drawText(14, self.height() - 12, f"*{self.view_name}")  # like a CAD view label
        painter.drawText(self.width() - painter.fontMetrics().horizontalAdvance(self.hint) - 10, self.height() - 12, self.hint)  # help line bottom-right

    use_zbuffer = True  # per-pixel depth test for meshes up to zbuffer.MAX_TRIS triangles (needs numpy); False forces the painter's sort

    def zbuffer_wanted(self) -> bool:  # True when this mesh is drawn with the z-buffer
        if not self.use_zbuffer or self.display != "shaded":  # switched off, or wireframe
            return False  # painter's path
        try:  # numpy is optional
            from . import zbuffer  # rasterizer
        except ImportError:  # no numpy
            return False  # painter's path
        n = sum(len(tris) for i, (tris, _c, _o) in enumerate(self.bodies) if not self._body_hidden(i))  # visible triangles
        return 0 < n <= zbuffer.MAX_TRIS  # small enough for the Python loop

    def paint_zbuffer(self, painter: QPainter, centre, cx: float, cy: float, scale: float, eye, size: float, light, marks: dict) -> bool:  # draw the model with a z-buffer; False when it is not used (nothing drawn)
        if not self.zbuffer_wanted():  # painter's path
            return False  # not used
        import numpy as np  # arrays
        from PySide6.QtGui import QImage  # result image
        from . import zbuffer  # rasterizer
        dpr = self.devicePixelRatioF()  # physical pixels per logical pixel
        W, H = max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr))  # image size in device pixels
        tri_x, tri_y, tri_z, cols, segs = [], [], [], [], []  # per triangle results
        lightv = np.array(light, dtype=float)  # light direction
        cache: dict = {}  # (body colour, darker factor) -> rgb
        for body_no, (tris, colour, off) in enumerate(self.bodies):  # each visible body
            if self._body_hidden(body_no) or not tris:  # hidden or empty
                continue  # skip
            v = np.asarray(tris, dtype=float).reshape(-1, 3, 3) + (np.asarray(off, dtype=float) - np.asarray(centre, dtype=float))  # centred corners (N, 3, 3)
            n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])  # normals
            length = np.maximum(np.linalg.norm(n, axis=1), 1e-12)  # lengths
            shade = 0.35 + 0.65 * np.abs(n @ lightv) / length  # flat two-sided shading, as the painter's path
            factor = (100 / np.maximum(shade, 0.05)).astype(int)  # QColor.darker factor
            x, y, z = zbuffer.project(v, self.yaw, self.pitch, cx * dpr, cy * dpr, scale * dpr, eye)  # screen corners (pixels) and depth
            rgb = np.zeros((len(v), 3), dtype=np.uint8)  # colours
            for ti in range(len(v)):  # tint (picked faces) and shading
                base = self._tint(marks, body_no, ti, colour) if marks else colour  # picked or hovered faces are tinted
                key = (base.rgb(), int(factor[ti]))  # cache key
                c = cache.get(key)  # known
                if c is None:  # compute once
                    q = base.darker(int(factor[ti]))  # shaded colour
                    c = cache[key] = (q.red(), q.green(), q.blue())  # keep
                rgb[ti] = c  # store
            tri_x.append(x); tri_y.append(y); tri_z.append(z); cols.append(rgb)  # collect
            if self.show_edges:  # dark lines on sharp edges
                flags = np.asarray(self.crease_flags(tris), dtype=bool).reshape(-1, 3)  # which edges are feature edges
                for k in range(3):  # edge k runs from corner k to corner k + 1
                    sel = flags[:, k]  # triangles with this edge flagged
                    if sel.any():  # some
                        a, b = (k, (k + 1) % 3)  # corners
                        segs.append(np.stack([np.stack([x[sel, a], y[sel, a], z[sel, a]], axis=1), np.stack([x[sel, b], y[sel, b], z[sel, b]], axis=1)], axis=1))  # (M, 2, 3)
        if not tri_x:  # nothing visible
            return True  # drawn: empty
        img = zbuffer.render(W, H, np.concatenate(tri_x), np.concatenate(tri_y), np.concatenate(tri_z), np.concatenate(cols), np.concatenate(segs) if segs else None, edge_bias=0.004 * size, ss=1 if self._drag is not None else zbuffer.SUPERSAMPLE)  # premultiplied RGBA (no supersampling while orbiting: speed first)
        self._zimage = qimg = QImage(img.data, W, H, W * 4, QImage.Format_RGBA8888_Premultiplied)  # wrap (kept alive on self)
        self._zdata = img  # the buffer must outlive the QImage
        qimg.setDevicePixelRatio(dpr)  # logical size
        painter.drawImage(0, 0, qimg)  # draw over the background and shadow
        return True  # done

    def _paint_cube(self, painter: QPainter) -> None:  # small cube that turns with the view; click a face to look at it
        cx, cy, r = self.width() - 62, 62, 24  # centre and half size
        painter.setRenderHint(QPainter.Antialiasing, True)  # smooth
        drawn = []  # (depth, name, polygon)
        for name, (normal, corners) in CUBE_FACES.items():  # six faces
            _x, _y, nd = self._project(normal, 0, 0, 1)  # depth of the face normal
            if nd >= 0:  # facing away
                continue  # hidden
            pts = [self._project(c, cx, cy, r) for c in corners]  # projected corners
            drawn.append((nd, name, QPolygonF([QPointF(p[0], p[1]) for p in pts])))  # keep
        drawn.sort(key=lambda f: -f[0])  # far first
        self._cube_hit = []  # rebuild hit list
        font = painter.font()  # label font
        font.setPointSizeF(7.5)  # small
        painter.setFont(font)  # apply
        for nd, name, poly in drawn:  # draw
            shade = int(232 + 22 * -nd)  # faces turned more towards us are lighter
            painter.setPen(QPen(QColor("#6B7686"), 1))  # outline
            painter.setBrush(QColor(shade, shade, 255))  # light blue-white face
            painter.drawPolygon(poly)  # face
            painter.setPen(QColor("#2B2F36"))  # label
            box = poly.boundingRect()  # room on this face
            fit = font.pointSizeF()  # label size that fits the (foreshortened) face
            while fit > 4.5 and painter.fontMetrics().horizontalAdvance(name.upper()) > box.width() - 3:  # too wide: shrink it
                fit -= 0.5  # smaller
                f2 = painter.font(); f2.setPointSizeF(fit); painter.setFont(f2)  # apply
            if box.width() >= 14 and painter.fontMetrics().horizontalAdvance(name.upper()) <= box.width() - 1:  # skip labels on faces seen nearly edge-on
                painter.drawText(box, Qt.AlignCenter, name.upper())  # name
            painter.setFont(font)  # back to the normal size for the next face
            self._cube_hit.append((name, poly))  # clickable
        painter.setBrush(Qt.NoBrush)  # reset

    def mousePressEvent(self, event) -> None:  # start orbit (left) or pan (middle); the right button belongs to the gesture wheel and the context menu
        if event.button() not in (Qt.LeftButton, Qt.MiddleButton):  # right and others do not orbit or pick
            return  # ignore
        self._drag = event.position()  # remember start
        self._drag_button = event.button()  # which action
        self._press = event.position() if event.button() == Qt.LeftButton else None  # a click is a left press and release in the same place

    def mouseMoveEvent(self, event) -> None:  # orbit
        if self._drag is None and self.pick_enabled:  # not orbiting: hover highlight
            self._hover_move(event.position())  # update it
        if self._drag is not None:  # dragging
            d = event.position() - self._drag  # movement
            if self._drag_button == Qt.MiddleButton:  # pan
                self.pan += d  # slide the model with the mouse
            else:  # orbit
                self.yaw += d.x() * 0.5  # turn
                self.pitch = max(-89.0, min(89.0, self.pitch + d.y() * 0.5))  # tilt within limits
                self.view_name = ""  # no longer a standard view
            self._drag = event.position()  # new start
            self.update()  # repaint

    def set_view(self, name: str, yaw: float, pitch: float) -> None:  # jump to a standard view
        self.yaw, self.pitch, self.view_name, self.zoom = yaw, pitch, name, 1.0  # angles, label and fit
        self.pan = QPointF(0, 0)  # centred again
        self.update()  # repaint

    def mouseReleaseEvent(self, event) -> None:  # end orbit, or click on the view cube
        if event.button() not in (Qt.LeftButton, Qt.MiddleButton):  # right button does nothing here
            return  # ignore
        self._drag = None  # stop
        if event.button() == Qt.MiddleButton:  # a pan ends here
            return  # nothing to pick
        if self.show_cube and self._press is not None and (event.position() - self._press).manhattanLength() < 4:  # a click, not a drag
            for name, poly in reversed(self._cube_hit):  # nearest face first
                if poly.containsPoint(event.position(), Qt.OddEvenFill):  # hit
                    self.set_view(name, *CUBE_VIEWS[name])  # look at that face
                    break  # one face
            else:  # not on the cube
                self._click_pick(event)  # select what is under the mouse
        elif self.pick_enabled and self._press is not None and (event.position() - self._press).manhattanLength() < 4:  # a click, not a drag
            self._click_pick(event)  # select what is under the mouse
        self._press = None  # done

    def wheelEvent(self, event) -> None:  # zoom
        self.zoom *= 1.15 if event.angleDelta().y() > 0 else 1 / 1.15  # in or out
        self.update()  # repaint

    def keyPressEvent(self, event) -> None:  # F zooms to fit (familiar CAD key)
        if event.key() == Qt.Key_F:  # F
            self.zoom = 1.0  # fit
            self.pan = QPointF(0, 0)  # and centred
            self.update()  # repaint
        else:  # other keys
            super().keyPressEvent(event)  # default

    # ---- picking: click faces and edges (kept apart from the drawing code above) ---------------
    selection_changed = Signal()  # the set of picked faces and edges changed
    hover_changed = Signal()  # the face or edge under the mouse changed

    PICK_SELECT = "#FF8A1F"  # picked face and edge colour
    PICK_HOVER = "#4DA3FF"  # hovered face and edge colour
    EDGE_PX = 6.0  # an edge is hit when the mouse is this close (pixels)

    def _init_picking(self) -> None:  # state for picking
        self.body_keys: list[str | None] = []  # name of each body (parallel to bodies)
        self._body_pick: list = []  # engines.picking.PickMesh per body, or None
        self.hidden_keys: set[str] = set()  # bodies that are not drawn or picked
        self.pick_enabled = False  # True: hover and click select faces and edges
        self.pick_mode = "any"  # "any", "face" or "edge"
        self.selection: list = []  # picked items (engines.picking.Pick)
        self.hover = None  # item under the mouse
        self._frame_eye = None  # eye distance of the last frame (None = orthographic)
        self._hover_pos: QPointF | None = None  # where the hover was last computed
        self.setMouseTracking(True)  # hover without a button pressed

    def set_hidden(self, keys) -> None:  # hide these bodies (by key); picks on them are dropped
        self.hidden_keys = set(keys)  # new set
        if any(p.key in self.hidden_keys for p in self.selection):  # hidden picks go away
            self.selection = [p for p in self.selection if p.key not in self.hidden_keys]  # keep visible
            self.selection_changed.emit()  # tell listeners
        self.update()  # repaint

    def _body_hidden(self, body_no: int) -> bool:  # is this body hidden?
        key = self.body_keys[body_no] if body_no < len(self.body_keys) else None  # its name
        return key is not None and key in self.hidden_keys  # hidden

    def clear_selection(self) -> None:  # nothing picked
        if self.selection or self.hover is not None:  # something to clear
            self.selection, self.hover = [], None  # empty
            self.selection_changed.emit()  # tell listeners
            self.update()  # repaint

    def set_selection(self, picks: list) -> None:  # replace the picked set
        self.selection = list(picks)  # new picks
        self.selection_changed.emit()  # tell listeners
        self.update()  # repaint

    def pick_mesh(self, key: str):  # the PickMesh of a body
        for k, m in zip(self.body_keys, self._body_pick):  # each body
            if k == key:  # found
                return m  # mesh
        return None  # unknown

    def _pick_marks(self) -> dict:  # (body number, face index) -> colour for picked and hovered faces
        marks: dict = {}  # result
        if not (self.selection or self.hover):  # nothing to show
            return marks  # empty
        by_key = {k: i for i, k in enumerate(self.body_keys) if k is not None}  # key -> body number
        if self.hover is not None and self.hover.kind == "face" and self.hover.key in by_key:  # hovered face
            marks[(by_key[self.hover.key], self.hover.index)] = QColor(self.PICK_HOVER)  # blue
        for p in self.selection:  # picked faces (drawn over the hover colour)
            if p.kind == "face" and p.key in by_key:  # a face on a known body
                marks[(by_key[p.key], p.index)] = QColor(self.PICK_SELECT)  # orange
        return marks  # colours

    def _tint(self, marks: dict, body_no: int, tri_no: int, colour: QColor) -> QColor:  # colour of one triangle, tinted when its face is picked or hovered
        if not marks:  # common case
            return colour  # unchanged
        pick = self._body_pick[body_no] if body_no < len(self._body_pick) else None  # face map
        if pick is None or tri_no >= len(pick.tri_face):  # no map
            return colour  # unchanged
        return marks.get((body_no, pick.tri_face[tri_no]), colour)  # tinted or as is

    def _paint_pick_edges(self, painter: QPainter, centre, cx: float, cy: float, scale: float) -> None:  # thick lines over picked and hovered edges (always drawn on top, even when hidden behind a face)
        items = [(p, QColor(self.PICK_HOVER)) for p in ([self.hover] if self.hover is not None else []) if p.kind == "edge"] + [(p, QColor(self.PICK_SELECT)) for p in self.selection if p.kind == "edge"]  # hover first
        if not items:  # nothing to draw
            return  # done
        by_key = {k: i for i, k in enumerate(self.body_keys) if k is not None}  # key -> body number
        painter.setRenderHint(QPainter.Antialiasing, True)  # smooth lines
        for p, col in items:  # each edge
            bi = by_key.get(p.key)  # its body
            pick = self._body_pick[bi] if bi is not None else None  # edge map
            if pick is None or self._body_hidden(bi):  # nothing to draw
                continue  # skip
            off = self.bodies[bi][2]  # body offset
            painter.setPen(QPen(col, 3.2))  # thick
            for ei, pts in pick.edge_lines:  # polylines
                if ei != p.index:  # another edge
                    continue  # skip
                s = [self._project(tuple(q[i] + off[i] - centre[i] for i in range(3)), cx, cy, scale, self._frame_eye) for q in pts]  # projected
                for a, b in zip(s, s[1:]):  # segments
                    painter.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))  # draw
        painter.setRenderHint(QPainter.Antialiasing, False)  # back to fast drawing

    def _view_frame(self):  # (centre, cx, cy, scale) exactly as paintEvent computes them, or None when empty (picking must use the same frame as drawing)
        pts = [tuple(v[i] + off[i] for i in range(3)) for tris, _c, off in self.bodies for t in tris for v in t]  # every vertex
        if not pts:  # nothing loaded
            return None  # no frame
        lo = [min(p[i] for p in pts) for i in range(3)]  # bounding box low
        hi = [max(p[i] for p in pts) for i in range(3)]  # bounding box high
        centre = [(lo[i] + hi[i]) / 2 for i in range(3)]  # centre
        size = max(hi[i] - lo[i] for i in range(3)) or 1.0  # largest extent
        self._frame_eye = self.camera_distance(size)  # same eye distance as the drawing
        return centre, self.width() / 2 + self.pan.x(), self.height() / 2 + self.pan.y(), 0.8 * min(self.width(), self.height()) / size * self.zoom  # centre, screen centre, scale

    def pick_at(self, pos: QPointF):  # the nearest face or edge under a screen position (engines.picking.Pick) or None; hidden bodies and bodies without pick data are ignored
        from ..engines.picking import Pick  # record
        frame = self._view_frame()  # same frame as the drawing
        if frame is None:  # empty
            return None  # nothing
        centre, cx, cy, scale = frame  # unpack
        px, py = pos.x(), pos.y()  # click
        best_face = None  # (depth, Pick)
        best_edge = None  # (pixel distance, depth, Pick)
        tol = 0.01 * (max(self.width(), self.height()) / max(scale, 1e-9)) + 1e-3  # depth slack in model units: an edge lies on its faces
        for bi, (tris, _c, off) in enumerate(self.bodies):  # each body
            pick = self._body_pick[bi] if bi < len(self._body_pick) else None  # its map
            if pick is None or self._body_hidden(bi) or self.body_keys[bi] is None:  # not pickable
                continue  # skip
            key = self.body_keys[bi]  # name
            if self.pick_mode in ("any", "face"):  # faces
                for ti, t in enumerate(tris):  # each triangle
                    s = [self._project(tuple(t[k][i] + off[i] - centre[i] for i in range(3)), cx, cy, scale, self._frame_eye) for k in range(3)]  # corners
                    if px < min(q[0] for q in s) or px > max(q[0] for q in s) or py < min(q[1] for q in s) or py > max(q[1] for q in s):  # outside its box
                        continue  # quick reject
                    (x0, y0, d0), (x1, y1, d1), (x2, y2, d2) = s  # corners
                    den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)  # barycentric denominator
                    if abs(den) < 1e-12:  # edge-on triangle
                        continue  # skip
                    l0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / den  # weight 0
                    l1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / den  # weight 1
                    l2 = 1.0 - l0 - l1  # weight 2
                    if min(l0, l1, l2) < -1e-9:  # outside
                        continue  # skip
                    depth = l0 * d0 + l1 * d1 + l2 * d2  # smaller is nearer
                    if best_face is None or depth < best_face[0]:  # nearer than before
                        point = tuple(l0 * t[0][i] + l1 * t[1][i] + l2 * t[2][i] for i in range(3))  # click point in body coordinates
                        best_face = (depth, Pick(key, "face", pick.tri_face[ti], point))  # keep
            if self.pick_mode in ("any", "edge"):  # edges
                for ei, pts in pick.edge_lines:  # polylines
                    s = [self._project(tuple(q[i] + off[i] - centre[i] for i in range(3)), cx, cy, scale, self._frame_eye) for q in pts]  # projected
                    for k in range(len(s) - 1):  # segments
                        ax, ay, ad = s[k]  # start
                        bx, by, bd = s[k + 1]  # end
                        dx, dy = bx - ax, by - ay  # direction
                        ln2 = dx * dx + dy * dy  # squared length
                        u = 0.0 if ln2 < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ln2))  # position along the segment
                        dist = ((ax + u * dx - px) ** 2 + (ay + u * dy - py) ** 2) ** 0.5  # pixels
                        if dist <= self.EDGE_PX and (best_edge is None or dist < best_edge[0]):  # closer than before
                            point = tuple(pts[k][i] + u * (pts[k + 1][i] - pts[k][i]) for i in range(3))  # nearest point on the edge
                            best_edge = (dist, ad + u * (bd - ad), Pick(key, "edge", ei, point))  # keep
        if best_edge is not None and (best_face is None or self.pick_mode == "edge" or best_edge[1] <= best_face[0] + tol):  # an edge that is not hidden behind a nearer face
            return best_edge[2]  # edge wins close to its line
        return best_face[1] if best_face else None  # else the face

    def _hover_move(self, pos: QPointF) -> None:  # mouse moved without a button
        if self._hover_pos is not None and (pos - self._hover_pos).manhattanLength() < 2:  # barely moved
            return  # skip the work
        self._hover_pos = pos  # remember
        hit = self.pick_at(pos)  # what is there
        if (hit.ident if hit else None) != (self.hover.ident if self.hover else None):  # changed
            self.hover = hit  # store
            self.hover_changed.emit()  # tell listeners
            self.update()  # repaint

    def _click_pick(self, event) -> None:  # a click selects; Ctrl adds or removes; a click on nothing clears
        hit = self.pick_at(event.position())  # what is there
        ctrl = bool(event.modifiers() & Qt.ControlModifier)  # multi-select
        if hit is None:  # empty space
            if not ctrl and self.selection:  # clear
                self.selection = []  # none
                self.selection_changed.emit()  # tell listeners
                self.update()  # repaint
            return  # done
        same = [p for p in self.selection if p.ident == hit.ident]  # already picked?
        if ctrl:  # toggle
            self.selection = [p for p in self.selection if p.ident != hit.ident] if same else self.selection + [hit]  # add or remove
        else:  # replace
            self.selection = [hit]  # only this
        self.selection_changed.emit()  # tell listeners
        self.update()  # repaint
