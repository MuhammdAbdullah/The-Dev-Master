"""Simple shaded 3D viewport for STL meshes (orbit with the mouse, wheel to zoom, F to fit). Phase 2 hosts FreeCAD's own 3D view."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # rotation maths

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF  # drawing
from PySide6.QtWidgets import QWidget  # base widget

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
        self.light_style = False  # True: soft grey CAD background with a ground shadow
        self.show_triad = False  # True: x/y/z axes in the bottom-left corner
        self.show_cube = False  # True: clickable view cube in the top-right corner
        self.show_edges = False  # True: dark edge lines on feature edges of the shaded model
        self._cube_hit: list[tuple[str, QPolygonF]] = []  # view cube faces drawn last time (for clicks)
        self._press: QPointF | None = None  # where the mouse went down (a click is a press with no drag)
        self._edge_cache: dict[int, tuple[int, list[tuple[bool, bool, bool]]]] = {}  # per body: triangle count and crease flags
        self.view_name = ""  # name of the standard view shown bottom-left (cleared when the user orbits)
        self.display = "shaded"  # "shaded" or "wireframe"
        self.ref_overlays: list[dict] = []  # reference planes, axes and points drawn over the model (see ui/refgeom_draw.py)
        self.hint = "Drag to orbit · wheel to zoom · F to fit"  # help line
        self.setFocusPolicy(Qt.StrongFocus)  # receive key presses (F)
        self._init_picking()  # face and edge picking (off until enabled)

    def clear(self) -> None:  # remove all bodies
        self.bodies.clear()  # empty
        self._np_cache.clear()  # numpy copies of the meshes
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
        cx, cy = self.width() / 2, self.height() / 2  # screen centre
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
        for body_no, (tris, colour, off) in enumerate(self.bodies):  # each body
            if self._body_hidden(body_no):  # hidden
                continue  # skip
            creases = self.crease_flags(tris) if self.show_edges else None  # sharp edges of this body
            for ti, t in enumerate(tris):  # each triangle
                v = [tuple(t[k][i] + off[i] - centre[i] for i in range(3)) for k in range(3)]  # centred vertices
                ax, ay, az = (v[1][i] - v[0][i] for i in range(3))  # edge 1
                bx, by, bz = (v[2][i] - v[0][i] for i in range(3))  # edge 2
                n = (ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx)  # normal
                length = math.sqrt(sum(c * c for c in n)) or 1.0  # normal length
                shade = 0.35 + 0.65 * abs(sum(n[i] * light[i] for i in range(3)) / length)  # flat shading, two-sided
                s = [self._project(p, cx, cy, scale, eye) for p in v]  # projected corners
                faces.append((body_no, sum(p[2] for p in s) / 3, QPolygonF([QPointF(p[0], p[1]) for p in s]), self._tint(marks, body_no, ti, colour).darker(int(100 / max(shade, 0.05))), creases[ti] if creases else None))  # keep face
        body_depth = {}  # mean depth of each body
        for f in faces:  # each face
            body_depth.setdefault(f[0], []).append(f[1])  # collect depths
        body_depth = {k: sum(v) / len(v) for k, v in body_depth.items()}  # average per body
        faces.sort(key=lambda f: (-body_depth[f[0]], -f[1]))  # far bodies first, then far faces (big faces of one body no longer cover a body in front of it)
        faces = [f[1:] for f in faces]  # drop the body number
        painter.setRenderHint(QPainter.Antialiasing, False)  # faster
        edge_pen = QPen(QColor("#1B1F27"), 1.1)  # feature edge lines
        for _depth, poly, colour, crease in faces:  # draw back to front
            if self.display == "wireframe":  # edges only
                painter.setPen(colour.darker(130))  # edge colour
                painter.setBrush(Qt.NoBrush)  # no fill
            else:  # shaded
                painter.setPen(colour)  # edge in the same colour (no gaps)
                painter.setBrush(colour)  # fill
            painter.drawPolygon(poly)  # draw
            if crease and self.display != "wireframe":  # outline the sharp edges of this face (later, nearer faces cover hidden ones)
                painter.setPen(edge_pen)  # dark line
                for k in range(3):  # each edge
                    if crease[k]:  # sharp
                        painter.drawLine(poly[k], poly[(k + 1) % 3])  # edge
        self._paint_pick_edges(painter, centre, cx, cy, scale)  # picked and hovered edges (only where not behind a face) and vertices
        self._paint_box(painter)  # selection rectangle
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
            painter.drawText(poly.boundingRect(), Qt.AlignCenter, name.upper())  # name
            self._cube_hit.append((name, poly))  # clickable
        painter.setBrush(Qt.NoBrush)  # reset

    def mousePressEvent(self, event) -> None:  # start orbit, or a selection rectangle
        self._press = event.position()  # a click is a press and release in the same place
        mods = event.modifiers()  # keys held
        if event.button() == Qt.LeftButton and self.pick_enabled and (self.box_mode or mods & (Qt.ControlModifier | Qt.ShiftModifier)):  # rectangle instead of orbit
            self._box = [event.position(), event.position(), bool(mods & Qt.ShiftModifier)]  # start; Shift adds
            self._drag = None  # no orbit
            return  # done
        self._drag = event.position()  # remember start

    def mouseMoveEvent(self, event) -> None:  # orbit
        if self._box is not None:  # dragging a rectangle
            self._box[1] = event.position()  # new corner
            self.update()  # repaint
            return  # no hover, no orbit
        if self._drag is None and self.pick_enabled:  # not orbiting: hover highlight
            self._hover_move(event.position())  # update it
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

    def mouseReleaseEvent(self, event) -> None:  # end orbit, or click on the view cube
        self._drag = None  # stop
        box, self._box = self._box, None  # a rectangle being dragged ends here
        if box is not None and (event.position() - box[0]).manhattanLength() >= 4:  # a real drag: select what is inside
            self.box_select(QRectF(box[0], event.position()).normalized(), add=box[2])  # Shift adds
            self._press = None  # not a click
            return  # done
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
            self.update()  # repaint
        else:  # other keys
            super().keyPressEvent(event)  # default

    # ---- picking: click faces, edges and vertices (kept apart from the drawing code above) ---------------
    selection_changed = Signal()  # the set of picked faces, edges and vertices changed
    hover_changed = Signal()  # the item under the mouse changed

    PICK_SELECT = "#FF8A1F"  # picked face and edge colour
    PICK_HOVER = "#4DA3FF"  # hovered face and edge colour
    EDGE_PX = 6.0  # an edge is hit when the mouse is this close (pixels)
    VERTEX_PX = 8.0  # a vertex snaps when the mouse is this close (pixels)

    def _init_picking(self) -> None:  # state for picking
        self.body_keys: list[str | None] = []  # name of each body (parallel to bodies)
        self._body_pick: list = []  # engines.picking.PickMesh per body, or None
        self.hidden_keys: set[str] = set()  # bodies that are not drawn or picked
        self.pick_enabled = False  # True: hover and click select faces and edges
        self.pick_mode = "any"  # "any" (vertex, edge, face), "face", "edge" or "vertex"
        self.box_mode = False  # True: a plain drag draws a selection rectangle instead of orbiting
        self.selection: list = []  # picked items (engines.picking.Pick)
        self.hover = None  # item under the mouse
        self.last_click_ray = None  # (origin, direction) of the last click in model coordinates, for ray-face tests
        self._frame_eye = None  # eye distance of the last frame (None = orthographic)
        self._hover_pos: QPointF | None = None  # where the hover was last computed
        self._box: list | None = None  # [start, end, add] of a rectangle being dragged
        self._index = None  # (signature, PickIndex)
        self._index_numpy: bool | None = None  # None = use numpy when installed (tests force False)
        self._bounds_sig = None  # (signature, centre, size) of the bodies
        self._np_cache: dict[int, tuple[int, object]] = {}  # per mesh: triangle count and numpy array
        self.setMouseTracking(True)  # hover without a button pressed

    def _np_tris(self, tris):  # (N, 3, 3) float array of a mesh, kept while the mesh list is unchanged
        import numpy as np  # only called on the numpy path
        c = self._np_cache.get(id(tris))  # cached
        if c is None or c[0] != len(tris):  # new or changed
            c = (len(tris), np.asarray(tris, dtype=float).reshape(-1, 3, 3))  # convert once
            self._np_cache[id(tris)] = c  # keep
        return c[1]  # array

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

    def _paint_pick_edges(self, painter: QPainter, centre, cx: float, cy: float, scale: float) -> None:  # thick lines over picked and hovered edges and dots on vertices; the parts of an edge that lie behind a face are not drawn
        items = [(p, QColor(self.PICK_HOVER)) for p in ([self.hover] if self.hover is not None else []) if p.kind in ("edge", "vertex")] + [(p, QColor(self.PICK_SELECT)) for p in self.selection if p.kind in ("edge", "vertex")]  # hover first
        if not items:  # nothing to draw
            return  # done
        painter.setRenderHint(QPainter.Antialiasing, True)  # smooth lines
        for p, col in items:  # each item
            if p.kind == "vertex":  # a dot
                spot = self.vertex_screen(p)  # where it is
                if spot is not None and spot[2]:  # visible
                    painter.setPen(QPen(QColor("#1B1F27"), 1.2))  # outline
                    painter.setBrush(col)  # fill
                    painter.drawEllipse(QPointF(spot[0], spot[1]), 5.0, 5.0)  # dot
                    painter.setBrush(Qt.NoBrush)  # reset
                continue  # next
            painter.setPen(QPen(col, 3.2))  # thick
            for run in self.edge_runs(p):  # visible stretches
                painter.drawPolyline([QPointF(x, y) for x, y in run])  # draw
        painter.setRenderHint(QPainter.Antialiasing, False)  # back to fast drawing

    def _paint_box(self, painter: QPainter) -> None:  # rubber band of a box selection
        if self._box is None or (self._box[1] - self._box[0]).manhattanLength() < 4:  # not dragging yet
            return  # nothing
        r = QRectF(self._box[0], self._box[1]).normalized()  # rectangle
        painter.setPen(QPen(QColor(self.PICK_HOVER), 1, Qt.DashLine))  # dashed outline
        painter.setBrush(QColor(77, 163, 255, 40))  # light fill
        painter.drawRect(r)  # draw
        painter.setBrush(Qt.NoBrush)  # reset

    def _view_frame(self):  # (centre, cx, cy, scale) exactly as paintEvent computes them, or None when empty (picking must use the same frame as drawing)
        sig = tuple((id(t), len(t), off) for t, _c, off in self.bodies)  # which meshes
        if self._bounds_sig is None or self._bounds_sig[0] != sig:  # new meshes: measure them
            pts = [tuple(v[i] + off[i] for i in range(3)) for tris, _c, off in self.bodies for t in tris for v in t]  # every vertex
            if not pts:  # nothing loaded
                self._bounds_sig = (sig, None, 1.0)  # remember
            else:  # measure
                lo = [min(p[i] for p in pts) for i in range(3)]  # bounding box low
                hi = [max(p[i] for p in pts) for i in range(3)]  # bounding box high
                self._bounds_sig = (sig, [(lo[i] + hi[i]) / 2 for i in range(3)], max(hi[i] - lo[i] for i in range(3)) or 1.0)  # centre and largest extent
        _s, centre, size = self._bounds_sig  # cached
        if centre is None:  # nothing loaded
            return None  # no frame
        self._frame_eye = self.camera_distance(size)  # same eye distance as the drawing
        return centre, self.width() / 2, self.height() / 2, 0.8 * min(self.width(), self.height()) / size * self.zoom  # centre, screen centre, scale

    def pick_index(self):  # the PickIndex of the current view state (rebuilt only when the view, the meshes or the hidden set changed)
        from .mesh_pickindex import PickIndex  # hit testing
        frame = self._view_frame()  # same frame as the drawing
        if frame is None:  # empty
            return None  # nothing
        sig = (self.yaw, self.pitch, self.zoom, self.width(), self.height(), self._frame_eye, self._index_numpy, tuple((id(t), len(t), off) for t, _c, off in self.bodies), tuple(id(p) for p in self._body_pick), frozenset(self.hidden_keys), tuple(self.body_keys))  # everything the projection depends on
        if self._index is None or self._index[0] != sig:  # stale
            self._index = (sig, PickIndex(self, frame, self._index_numpy))  # rebuild
        return self._index[1]  # index

    def pick_at(self, pos: QPointF):  # the nearest vertex, edge or face under a screen position (engines.picking.Pick) or None; hidden bodies and bodies without pick data are ignored, edges and vertices behind a nearer face are not hit
        from ..engines.picking import Pick  # record
        idx = self.pick_index()  # projected scene
        if idx is None:  # empty
            return None  # nothing
        px, py = pos.x(), pos.y()  # click
        if self.pick_mode in ("any", "vertex"):  # corner points snap first
            for _dist, depth, slot, vi, point, (sx, sy) in idx.vertex_candidates(px, py, self.VERTEX_PX)[:6]:  # nearest few
                if idx.visible(sx, sy, depth):  # not behind a face
                    return Pick(self.body_keys[idx.body_pos[slot]], "vertex", vi, point)  # snapped
        if self.pick_mode in ("any", "edge"):  # edges
            for _dist, depth, slot, ei, point, (sx, sy) in idx.edge_candidates(px, py, self.EDGE_PX)[:12]:  # nearest few
                if idx.visible(sx, sy, depth):  # not behind a face
                    return Pick(self.body_keys[idx.body_pos[slot]], "edge", ei, point)  # edge wins close to its line
        if self.pick_mode in ("any", "face"):  # faces
            hit = idx.nearest_face(px, py)  # nearest surface
            if hit is not None:  # something is there
                depth, n, l0, l1, l2 = hit  # details
                slot, ti = idx.locate(n)  # body and triangle
                if idx.pickable[slot]:  # a body that takes picks (a pickless body in front just blocks the click)
                    bi = idx.body_pos[slot]  # body number
                    t = self.bodies[bi][0][ti]  # triangle
                    point = tuple(l0 * t[0][i] + l1 * t[1][i] + l2 * t[2][i] for i in range(3))  # click point in body coordinates
                    return Pick(self.body_keys[bi], "face", self._body_pick[bi].tri_face[ti], point)  # face
        return None  # nothing

    def pick_face_reference(self, pos: QPointF):  # the plain loop that projects every triangle for each query (the code this replaced): (depth, body number, triangle number) of the nearest triangle, or None. Kept for tests that check the index gives the same answer and measure the speed-up
        frame = self._view_frame()  # same frame as the drawing
        if frame is None:  # empty
            return None  # nothing
        centre, cx, cy, scale = frame  # unpack
        px, py = pos.x(), pos.y()  # click
        best = None  # (depth, body, triangle)
        for bi, (tris, _c, off) in enumerate(self.bodies):  # each body
            if self._body_hidden(bi):  # hidden
                continue  # skip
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
                if best is None or depth < best[0]:  # nearer than before
                    best = (depth, bi, ti)  # keep
        return best  # result

    # ---- highlights that respect hidden lines ---------------------------------------------
    def vertex_screen(self, p):  # (x, y, visible) of a picked vertex on screen, or None when its body is gone
        idx = self.pick_index()  # projected scene
        if idx is None or p.key not in self.body_keys:  # nothing
            return None  # no spot
        bi = self.body_keys.index(p.key)  # body number
        for v in idx.verts:  # each projected vertex
            if idx.body_pos[v[0]] == bi and v[1] == p.index:  # the one
                return v[2], v[3], self.display == "wireframe" or idx.visible(v[2], v[3], v[4])  # screen position and visibility
        return None  # not found

    def edge_runs(self, p) -> list:  # the visible stretches of a picked edge as lists of screen points (x, y); a stretch behind a face is left out. In wireframe display nothing hides anything
        idx = self.pick_index()  # projected scene
        if idx is None or p.key not in self.body_keys:  # nothing
            return []  # no lines
        bi = self.body_keys.index(p.key)  # body number
        if bi not in idx.body_pos or not idx.pickable[idx.body_pos.index(bi)]:  # hidden body
            return []  # nothing to show
        slot = idx.body_pos.index(bi)  # its slot
        runs: list = []  # result
        cur: list = []  # run being built
        for s in idx.segs:  # each projected segment
            if s[0] != slot or s[1] != p.index:  # another edge
                continue  # skip
            ax, ay, ad, bx, by, bd = s[2:8]  # ends
            n = max(1, min(60, int(math.hypot(bx - ax, by - ay) / 4)))  # pieces of about 4 pixels
            for k in range(n):  # each piece
                t0, t1, tm = k / n, (k + 1) / n, (k + 0.5) / n  # ends and middle
                vis = self.display == "wireframe" or idx.visible(ax + tm * (bx - ax), ay + tm * (by - ay), ad + tm * (bd - ad))  # middle in front of the surface?
                if vis:  # draw it
                    if not cur:  # start a run
                        cur.append((ax + t0 * (bx - ax), ay + t0 * (by - ay)))  # first point
                    cur.append((ax + t1 * (bx - ax), ay + t1 * (by - ay)))  # end of this piece
                elif cur:  # hidden: close the run
                    runs.append(cur)  # keep
                    cur = []  # next
        if cur:  # last run
            runs.append(cur)  # keep
        return [r for r in runs if len(r) >= 2]  # drawable

    # ---- rays and box selection ------------------------------------------------------------
    def pick_ray(self, pos: QPointF):  # (origin, direction) in model coordinates of the line of sight through a screen position (origin is in front of the model; direction is a unit vector going into the screen)
        frame = self._view_frame()  # same frame as the drawing
        if frame is None:  # empty
            return None  # nothing
        centre, cx, cy, scale = frame  # unpack
        u, w = (pos.x() - cx) / scale, (cy - pos.y()) / scale  # screen position in model units
        eye = self._frame_eye  # distance or None
        extent = 4.0 * (max(self.width(), self.height()) / scale)  # larger than the model
        if eye is None:  # orthographic: parallel rays
            o_v, d_v = (u, -extent, w), (0.0, 1.0, 0.0)  # start in front of the model, look along +depth
        else:  # perspective: rays leave the eye at depth -eye
            o_v = (0.0, -eye, 0.0)  # eye
            d = (u, eye, w)  # through the point at depth 0
            ln = math.sqrt(sum(c * c for c in d))  # length
            d_v = tuple(c / ln for c in d)  # unit
        y, pi = math.radians(self.yaw), math.radians(self.pitch)  # angles

        def back(v):  # view coordinates (x1, depth, up) -> model (centred)
            y1 = v[1] * math.cos(pi) + v[2] * math.sin(pi)  # undo the tilt
            z = -v[1] * math.sin(pi) + v[2] * math.cos(pi)  # up
            return (v[0] * math.cos(y) + y1 * math.sin(y), -v[0] * math.sin(y) + y1 * math.cos(y), z)  # undo the turn
        o, d = back(o_v), back(d_v)  # to model orientation
        return tuple(o[i] + centre[i] for i in range(3)), d  # origin back in model coordinates

    def box_select(self, rect: QRectF, add: bool = False) -> int:  # select faces and edges (and vertices in vertex mode) whose projected centre lies inside the rectangle; Shift adds to the selection. Hidden bodies and bodies without pick data are skipped. Faces behind other faces are selected too (no hidden-surface test for centres)
        from ..engines.picking import Pick  # record
        frame = self._view_frame()  # same frame as the drawing
        if frame is None:  # empty
            return 0  # nothing
        centre, cx, cy, scale = frame  # unpack
        found: list = []  # new picks

        def inside(p, off):  # is a body-coordinate point inside the box on screen?
            x, y, _d = self._project(tuple(p[i] + off[i] - centre[i] for i in range(3)), cx, cy, scale, self._frame_eye)  # screen
            return rect.contains(QPointF(x, y))  # test
        for bi, (_t, _c, off) in enumerate(self.bodies):  # each body
            pick = self._body_pick[bi] if bi < len(self._body_pick) else None  # its map
            key = self.body_keys[bi] if bi < len(self.body_keys) else None  # its name
            topo = getattr(pick, "topology", None)  # numbered shape
            if pick is None or key is None or self._body_hidden(bi) or topo is None:  # not selectable
                continue  # skip
            if self.pick_mode in ("any", "face"):  # faces
                found += [Pick(key, "face", f.index, tuple(f.centre)) for f in topo.faces if inside(f.centre, off)]  # centre inside
            if self.pick_mode in ("any", "edge"):  # edges
                found += [Pick(key, "edge", e.index, tuple(e.centre)) for e in topo.edges if inside(e.centre, off)]  # centre inside
            if self.pick_mode == "vertex":  # corner points
                found += [Pick(key, "vertex", vi, tuple(q)) for vi, q in getattr(pick, "vertices", []) if inside(q, off)]  # inside
        keep = list(self.selection) if add else []  # Shift keeps what was picked
        have = {p.ident for p in keep}  # already there
        keep += [p for p in found if p.ident not in have]  # new ones
        self.selection = keep  # store
        self.selection_changed.emit()  # tell listeners
        self.update()  # repaint
        return len(found)  # how many were inside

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
        self.last_click_ray = self.pick_ray(event.position())  # line of sight, for placing holes by ray-face intersection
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
