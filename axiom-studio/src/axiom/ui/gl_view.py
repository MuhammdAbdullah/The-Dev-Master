"""GPU 3D viewport (QOpenGLWidget) with the same public interface as MeshView: real depth buffering, smooth per-vertex shading with a crease angle, edge lines, per-body transparency, hidden-line and wireframe styles, per-face colours, ground shadow, picking by ray cast. All the maths (camera, normals, edges, ray picking, shader text) lives in gl_math / gl_mesh / gl_pick / gl_shaders and is tested without a GL context; this file only talks to OpenGL.

Fallback: if OpenGL cannot start (no driver, shader error), the widget paints with MeshView's software code instead and emits gl_failed, so the workspace keeps working. Use create_view() to choose between the two views."""  # module purpose

from __future__ import annotations  # modern hints

import os  # environment switch

import numpy as np  # arrays
from PySide6.QtCore import QPointF, Qt, Signal  # geometry and signals
from PySide6.QtGui import QColor, QLinearGradient, QMatrix4x4, QPainter, QSurfaceFormat, QVector3D, QVector4D  # drawing and GL helpers

from axiom.ui import gl_mesh, gl_shaders  # pure layers
from axiom.ui.gl_math import GLCamera  # camera maths
from axiom.ui.gl_pick import closest_on_segment, nearest_edge, ray_triangles  # picking maths
from axiom.ui.mesh_camera import CameraMixin  # perspective, FOV and presets
from axiom.ui.mesh_view import CUBE_VIEWS, MeshView  # software view: constants and shared code

try:  # the GL widget class is missing in some minimal installs
    from PySide6.QtGui import QOpenGLContext  # context probe
    from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram  # GPU objects
    from PySide6.QtOpenGLWidgets import QOpenGLWidget  # the widget
    HAVE_GL_CLASSES = True  # importable
except ImportError:  # pragma: no cover - depends on the install
    from PySide6.QtWidgets import QWidget as QOpenGLWidget  # stand-in so the module still imports
    HAVE_GL_CLASSES = False  # GLView will not be offered

GL_TRIANGLES, GL_LINES, GL_FLOAT = 0x0004, 0x0001, 0x1406  # GL enums used
GL_DEPTH_TEST, GL_BLEND, GL_STENCIL_TEST, GL_CULL_FACE, GL_SCISSOR_TEST, GL_POLYGON_OFFSET_FILL = 0x0B71, 0x0BE2, 0x0B90, 0x0B44, 0x0C11, 0x8037  # capabilities
GL_COLOR_BUFFER_BIT, GL_DEPTH_BUFFER_BIT, GL_STENCIL_BUFFER_BIT = 0x4000, 0x0100, 0x0400  # clear bits
GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA, GL_LEQUAL, GL_LESS, GL_NOTEQUAL, GL_KEEP, GL_REPLACE = 0x0302, 0x0303, 0x0203, 0x0201, 0x0205, 0x1E00, 0x1E01  # state values
STRIDE = gl_mesh.FLOATS_PER_VERTEX * 4  # bytes per shaded vertex
EDGE_LIGHT, EDGE_DARK = "#1B1F27", "#C8D0DC"  # line colour on light and dark backgrounds
HIDDEN_FILL_LIGHT, HIDDEN_FILL_DARK = "#EEF2F8", "#0B0D11"  # hidden-line fill = background


def gl_available() -> bool:  # can this machine create an OpenGL context? (False on the offscreen platform, over some remote desktops and without drivers)
    if os.environ.get("AXIOM_VIEWPORT", "").lower() == "software" or not HAVE_GL_CLASSES:  # forced off or missing
        return False  # no GL
    try:  # probe with a throw-away context
        ctx = QOpenGLContext()  # context
        return bool(ctx.create())  # driver answers
    except Exception:  # any driver trouble
        return False  # no GL


def viewport_mode() -> str:  # "software", "gl" or "auto": environment AXIOM_VIEWPORT wins, then the saved setting cad/viewport, default software (the GPU view has not yet been run on a real screen)
    mode = os.environ.get("AXIOM_VIEWPORT", "").lower()  # environment
    if not mode:  # fall back to the saved setting
        try:  # settings may be unavailable
            from PySide6.QtCore import QSettings  # settings store
            mode = str(QSettings("Axiom", "AxiomStudio").value("cad/viewport", "software")).lower()  # saved
        except Exception:  # no settings
            mode = "software"  # default
    return mode if mode in ("software", "gl", "auto") else "software"  # sanitised


def create_view(mode: str | None = None):  # the viewport widget for the CAD workspace: GLView when requested and available, else MeshView
    mode = mode or viewport_mode()  # setting
    if mode in ("gl", "auto") and gl_available():  # GPU view possible
        return GLView()  # GPU
    return MeshView()  # software


class GLView(CameraMixin, QOpenGLWidget):  # GPU-rendered view
    """Same attributes and methods as MeshView (bodies, yaw, pitch, zoom, display, show_edges, selection, hover, hidden_keys, pick_at ...) plus pan, per-body alpha, per-face colours and the hidden-line style."""  # class purpose

    selection_changed = Signal()  # the set of picked faces and edges changed
    hover_changed = Signal()  # the face or edge under the mouse changed
    gl_failed = Signal(str)  # OpenGL could not start; the view now paints in software

    PICK_SELECT, PICK_HOVER, EDGE_PX = MeshView.PICK_SELECT, MeshView.PICK_HOVER, MeshView.EDGE_PX  # same pick look

    def __init__(self) -> None:  # build the view
        super().__init__()  # Qt widget setup
        fmt = QSurfaceFormat()  # ask for depth, stencil and multisampling
        fmt.setDepthBufferSize(24)  # real depth buffering
        fmt.setStencilBufferSize(8)  # one-layer ground shadow
        fmt.setSamples(4)  # smooth edges
        self.setFormat(fmt)  # apply
        self.setMinimumSize(320, 240)  # usable size
        self.bodies: list = []  # (triangles, QColor, offset), like MeshView
        self.yaw, self.pitch, self.zoom = -35.0, 25.0, 1.0  # view angles and zoom
        self.pan = [0.0, 0.0]  # screen shift in pixels (middle-drag or Shift-drag)
        self._drag: QPointF | None = None  # drag start
        self._drag_mode = ""  # "orbit" or "pan"
        self._press: QPointF | None = None  # click detection
        self.light_style = False  # soft grey background with a ground shadow
        self.show_triad = False  # axes in the corner
        self.show_cube = False  # view cube
        self.show_edges = False  # edge lines on the shaded model
        self._cube_hit: list = []  # cube faces from the last paint
        self.view_name = ""  # standard view label
        self.display = "shaded"  # "shaded", "wireframe" or "hidden" (hidden-line)
        self.ref_overlays: list[dict] = []  # reference geometry drawn over the model
        self.hint = "Drag to orbit · middle-drag or Shift-drag to pan · wheel to zoom · F to fit"  # help line
        self.crease_deg = gl_mesh.CREASE_DEG  # shading crease angle
        self.body_alpha: dict = {}  # key -> opacity 0..1
        self.face_colours: dict = {}  # key -> {face index: colour}
        self._appearance_version = 0  # bumps when colours or alpha change
        self._meshes: dict[int, gl_mesh.BodyMesh] = {}  # CPU data per body number
        self._bounds = None  # cached (centre, size, radius)
        self._gpu: dict[int, dict] = {}  # GPU buffers per body number
        self._gpu_trash: list = []  # buffers waiting for a current context to be freed
        self._gl_ok = False  # True once shaders compiled
        self.gl_error = ""  # why GL is off
        self._prog_shaded = self._prog_flat = None  # GL programs
        self._f = None  # QOpenGLFunctions
        self.setFocusPolicy(Qt.StrongFocus)  # keys
        self._init_picking()  # selection state (borrowed from MeshView)

    # ---- shared with the software view (plain functions, same state names) -----------------
    _init_picking = MeshView._init_picking  # selection, hover, hidden keys
    set_hidden = MeshView.set_hidden  # hide bodies by key
    _body_hidden = MeshView._body_hidden  # hidden test
    clear_selection = MeshView.clear_selection  # drop picks
    set_selection = MeshView.set_selection  # replace picks
    pick_mesh = MeshView.pick_mesh  # PickMesh of a body
    _pick_marks = MeshView._pick_marks  # picked / hovered faces
    _paint_pick_edges = MeshView._paint_pick_edges  # thick lines on picked edges
    _paint_cube = MeshView._paint_cube  # view cube
    _hover_move = MeshView._hover_move  # hover update
    _click_pick = MeshView._click_pick  # click selection
    crease_flags = MeshView.crease_flags  # kept for API parity
    _software_paint = MeshView.paintEvent  # fallback painter
    _software_pick = MeshView.pick_at  # fallback picking

    def _project(self, p, cx, cy, scale, dist=None):  # 3D -> screen, same maths as the software view (so overlays line up)
        return self.project_point(p, self.yaw, self.pitch, cx, cy, scale, dist)  # see CameraMixin

    # ---- body management --------------------------------------------------------------------
    def clear(self) -> None:  # remove all bodies
        self.bodies.clear()  # empty
        self.body_keys.clear()  # names
        self._body_pick.clear()  # pick data
        self._invalidate()  # caches
        self.update()  # repaint

    def add_body(self, tris, colour: str = "#F5A524", offset=(0, 0, 0), key: str | None = None, pick=None, alpha: float | None = None) -> None:  # add a mesh; alpha (0..1) makes this body see-through
        self.bodies.append((tris, QColor(colour), offset))  # keep it
        self.body_keys.append(key)  # its name
        self._body_pick.append(pick)  # its face and edge map
        if alpha is not None and key is not None:  # transparency
            self.body_alpha[key] = float(alpha)  # store
        self._bounds = None  # extent changed
        self.update()  # repaint

    def set_body_alpha(self, key: str, alpha: float) -> None:  # opacity of one body (1 = solid)
        self.body_alpha[key] = max(0.0, min(1.0, float(alpha)))  # clamp
        self._appearance_version += 1  # colours rebuild
        self.update()  # repaint

    def set_face_colours(self, key: str, colours: dict) -> None:  # {face index: colour} for one body (face indices of engines.picking); {} resets the body
        if colours:  # set
            self.face_colours[key] = dict(colours)  # copy
        else:  # reset
            self.face_colours.pop(key, None)  # drop
        self._appearance_version += 1  # colours rebuild
        self.update()  # repaint

    def _invalidate(self) -> None:  # forget CPU and GPU caches
        self._meshes.clear()  # CPU data
        self._bounds = None  # extent
        self._gpu_trash.extend(e["bufs"] for e in self._gpu.values())  # free later with a context
        self._gpu.clear()  # entries

    def _mesh(self, bi: int) -> gl_mesh.BodyMesh:  # CPU mesh of body number bi
        m = self._meshes.get(bi)  # cached
        if m is None or len(m.tris) != len(self.bodies[bi][0]):  # new or changed
            pick = self._body_pick[bi] if bi < len(self._body_pick) else None  # edge map
            m = self._meshes[bi] = gl_mesh.build_body_mesh(self.bodies[bi][0], pick, self.crease_deg)  # build
            self._bounds = None  # extent may change
        return m  # mesh

    def set_crease_angle(self, degrees: float) -> None:  # shading crease angle; larger = smoother
        self.crease_deg = max(1.0, min(89.0, float(degrees)))  # clamp
        self._invalidate()  # rebuild normals
        self.update()  # repaint

    # ---- camera ----------------------------------------------------------------------------------
    def _extent(self):  # (centre array, size, radius) of all bodies including hidden ones (like the software view)
        if self._bounds is None:  # recompute
            lo, hi = None, None  # corners
            for bi in range(len(self.bodies)):  # each body
                t = self._mesh(bi).tris  # triangles
                if not len(t):  # empty
                    continue  # skip
                off = np.asarray(self.bodies[bi][2], dtype=float)  # offset
                blo, bhi = t.reshape(-1, 3).min(axis=0) + off, t.reshape(-1, 3).max(axis=0) + off  # body box
                lo = blo if lo is None else np.minimum(lo, blo)  # merge
                hi = bhi if hi is None else np.maximum(hi, bhi)  # merge
            if lo is None:  # nothing
                self._bounds = ()  # empty marker
            else:  # box
                size = float(np.max(hi - lo)) or 1.0  # largest extent
                self._bounds = ((lo + hi) / 2, size, float(np.linalg.norm(hi - lo)) / 2 or 1.0)  # centre, size, bounding radius
        return self._bounds or None  # None when empty

    def camera(self):  # (GLCamera, centre) for the current frame, or None when empty
        ext = self._extent()  # extent
        if ext is None:  # empty
            return None  # no camera
        centre, size, radius = ext  # unpack
        scale = 0.8 * min(self.width(), self.height()) / size * self.zoom  # same fit as the software view
        eye = self.camera_distance(size)  # None = orthographic
        if eye is not None:  # keep every point in front of the eye even with a bigger bounding sphere
            eye = max(eye, 1.05 * radius)  # eye outside the sphere
        self._frame_eye = eye  # shared with picking and highlights
        return GLCamera(self.yaw, self.pitch, max(self.width(), 1), max(self.height(), 1), scale, eye, radius, (self.pan[0], self.pan[1])), centre  # camera and centre

    def _view_frame(self):  # (centre, cx, cy, scale) as MeshView._project users expect; includes the pan while the GPU path is active
        cam = self.camera()  # camera
        if cam is None:  # empty
            return None  # no frame
        c, centre = cam  # unpack
        px, py = (self.pan if self._gl_ok else (0.0, 0.0))  # pan only when GL draws
        return list(centre), self.width() / 2 + px, self.height() / 2 + py, c.scale  # frame

    def set_view(self, name: str, yaw: float, pitch: float) -> None:  # jump to a standard view (also refits)
        self.yaw, self.pitch, self.view_name, self.zoom = yaw, pitch, name, 1.0  # angles, label and fit
        self.pan = [0.0, 0.0]  # centred
        self.update()  # repaint

    def fit(self) -> None:  # zoom to fit and recentre
        self.zoom, self.pan = 1.0, [0.0, 0.0]  # reset
        self.update()  # repaint

    # ---- OpenGL ------------------------------------------------------------------------------------
    def initializeGL(self) -> None:  # context is current: compile programs
        try:  # any failure drops to the software painter
            ctx = self.context()  # the context
            self._f = ctx.functions()  # QOpenGLFunctions
            gles = ctx.isOpenGLES()  # ES or desktop
            self._prog_shaded = self._compile(gl_shaders.shaded_vertex(gles), gl_shaders.shaded_fragment(gles))  # lit program
            self._prog_flat = self._compile(gl_shaders.flat_vertex(gles), gl_shaders.flat_fragment(gles))  # flat program
            self._gl_ok = True  # ready
        except Exception as exc:  # shader or driver error
            self._gl_ok, self.gl_error = False, str(exc)  # remember
            self.gl_failed.emit(self.gl_error)  # tell the workspace

    def _compile(self, vs: str, fs: str):  # link one program or raise with the log
        prog = QOpenGLShaderProgram(self)  # program
        if not prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vs):  # vertex
            raise RuntimeError("vertex shader: " + prog.log())  # log
        if not prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, fs):  # fragment
            raise RuntimeError("fragment shader: " + prog.log())  # log
        if not prog.link():  # link
            raise RuntimeError("link: " + prog.log())  # log
        return prog  # ready

    def paintGL(self) -> None:  # draw a frame
        self._free_trash()  # release old buffers
        if not self._gl_ok:  # software fallback
            self._software_paint(None)  # MeshView's painter
            return  # done
        try:  # a GL error mid-frame also falls back
            self._paint_gl()  # GPU frame
        except Exception as exc:  # pragma: no cover - needs a driver
            self._gl_ok, self.gl_error = False, str(exc)  # switch off
            self.gl_failed.emit(self.gl_error)  # tell the workspace
            self._software_paint(None)  # draw something

    def _free_trash(self) -> None:  # destroy buffers of removed bodies (context is current here)
        for bufs in self._gpu_trash:  # each group
            for b in bufs.values():  # each buffer
                if b is not None:  # created
                    b.destroy()  # free
        self._gpu_trash.clear()  # done

    def _background(self, painter: QPainter) -> None:  # gradient or dark fill
        if self.light_style:  # CAD-style soft grey gradient
            grad = QLinearGradient(0, 0, 0, self.height())  # top to bottom
            grad.setColorAt(0.0, QColor("#CFDBEA"))  # top
            grad.setColorAt(1.0, QColor("#F7F9FC"))  # bottom
            painter.fillRect(self.rect(), grad)  # fill
        else:  # dark canvas
            painter.fillRect(self.rect(), QColor("#0B0D11"))  # fill

    def _paint_gl(self) -> None:  # one frame: background, scene on the GPU, overlays
        painter = QPainter(self)  # Qt painter on the widget's framebuffer
        self._background(painter)  # background first
        cam = self.camera()  # camera
        if cam is None:  # empty
            painter.setPen(QColor("#2B2F36") if self.light_style else QColor("#A9B1BF"))  # muted text
            painter.drawText(self.rect(), Qt.AlignCenter, "No model yet")  # empty state
            painter.end()  # done
            return  # nothing else
        c, centre = cam  # unpack
        painter.beginNativePainting()  # hand the framebuffer to raw GL
        try:  # always give it back
            self._draw_scene(c, centre)  # GPU drawing
        finally:  # restore Qt's state
            painter.endNativePainting()  # back to the painter
        text = QColor("#2B2F36") if self.light_style else QColor("#A9B1BF")  # readable on the background
        cx, cy = self.width() / 2 + self.pan[0], self.height() / 2 + self.pan[1]  # screen centre including pan
        self._paint_pick_edges(painter, list(centre), cx, cy, c.scale)  # picked edges on top
        from .refgeom_draw import paint_refs  # reference geometry
        painter.setRenderHint(QPainter.Antialiasing, True)  # smooth overlay lines
        paint_refs(self, painter, list(centre), cx, cy, c.scale)  # planes, axes, points
        if self.show_triad:  # axes in the corner
            from PySide6.QtGui import QPen  # pen
            ox, oy = 42, self.height() - 52  # origin
            for axis, col, label in (((1, 0, 0), "#D7263D", "x"), ((0, 1, 0), "#2E9E44", "y"), ((0, 0, 1), "#1F5FD1", "z")):  # three axes
                px, py, _d = self._project(axis, ox, oy, 26)  # tip
                painter.setPen(QPen(QColor(col), 2))  # axis colour
                painter.drawLine(QPointF(ox, oy), QPointF(px, py))  # line
                painter.drawText(QPointF(px + 3, py + 3), label)  # name
        if self.show_cube:  # view cube
            self._paint_cube(painter)  # corner
        painter.setPen(text)  # text colour
        if self.view_name:  # view label
            painter.drawText(14, self.height() - 12, f"*{self.view_name}")  # like a CAD view label
        painter.drawText(self.width() - painter.fontMetrics().horizontalAdvance(self.hint) - 10, self.height() - 12, self.hint)  # help line
        painter.end()  # finish

    def _entry(self, bi: int, marks: dict) -> dict:  # GPU buffers of body bi, rebuilt when the mesh, colours or picks changed
        mesh = self._mesh(bi)  # CPU data
        key = self.body_keys[bi] if bi < len(self.body_keys) else None  # name
        mine = {f: c for (b, f), c in marks.items() if b == bi}  # picked / hovered faces of this body
        sig = (len(mesh.tris), self._appearance_version, tuple(sorted((f, c.name()) for f, c in mine.items())), self.crease_deg)  # what the colours depend on
        e = self._gpu.get(bi)  # existing
        if e is not None and e["sig"] == sig:  # up to date
            return e  # reuse
        qc = self.bodies[bi][1]  # body colour
        alpha = qc.alphaF() * self.body_alpha.get(key, 1.0)  # opacity
        cols = gl_mesh.vertex_colours(len(mesh.tris), qc, mesh.tri_face or None, self.face_colours.get(key), {f: c for f, c in mine.items()}, alpha)  # per-triangle colours
        data = gl_mesh.interleave(mesh.tris, mesh.normals, cols)  # packed vertices
        if e is None:  # first time
            e = {"bufs": {"tri": None, "feature": None, "wire": None}, "n": 0, "nf": 0, "nw": 0, "sig": None, "alpha": alpha}  # new entry
            self._gpu[bi] = e  # keep
        e["bufs"]["tri"] = self._upload(e["bufs"]["tri"], data)  # triangles
        e["n"], e["sig"], e["alpha"] = len(data), sig, alpha  # remember
        if e["bufs"]["feature"] is None or e.get("mesh") is not mesh:  # edge buffers only once per mesh
            f = gl_mesh.segments_buffer(mesh.feature)  # feature lines
            w = gl_mesh.segments_buffer(mesh.wire)  # wire lines
            e["bufs"]["feature"], e["nf"] = self._upload(e["bufs"]["feature"], f), len(f)  # upload
            e["bufs"]["wire"], e["nw"] = self._upload(e["bufs"]["wire"], w), len(w)  # upload
            e["mesh"] = mesh  # remember which mesh they belong to
        return e  # entry

    @staticmethod
    def _upload(buf, arr: np.ndarray):  # (re)fill a vertex buffer
        if buf is None:  # create
            buf = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)  # buffer
            buf.create()  # GL name
        buf.bind()  # select
        raw = np.ascontiguousarray(arr).tobytes()  # bytes
        buf.allocate(raw, len(raw))  # upload
        buf.release()  # unselect
        return buf  # buffer

    def _set_common(self, prog, c: GLCamera, off) -> None:  # matrix and body offset uniforms
        prog.setUniformValue("u_mvp", QMatrix4x4([float(v) for v in c.mvp().reshape(-1)]))  # row-major list
        prog.setUniformValue("u_off", QVector3D(float(off[0]), float(off[1]), float(off[2])))  # body offset minus model centre

    def _draw_buffer(self, prog, buf, count: int, mode: int, lit: bool) -> None:  # bind attributes and draw
        buf.bind()  # select
        loc = prog.attributeLocation("a_pos")  # position
        prog.enableAttributeArray(loc)  # on
        prog.setAttributeBuffer(loc, GL_FLOAT, 0, 3, STRIDE if lit else 12)  # x y z
        extra = []  # other enabled attributes
        if lit:  # normals and colours
            ln, lc = prog.attributeLocation("a_nrm"), prog.attributeLocation("a_col")  # locations
            prog.enableAttributeArray(ln)  # on
            prog.setAttributeBuffer(ln, GL_FLOAT, 12, 3, STRIDE)  # normal
            prog.enableAttributeArray(lc)  # on
            prog.setAttributeBuffer(lc, GL_FLOAT, 24, 4, STRIDE)  # colour
            extra = [ln, lc]  # remember
        self._f.glDrawArrays(mode, 0, count)  # go
        for a in [loc] + extra:  # tidy
            prog.disableAttributeArray(a)  # off
        buf.release()  # unselect

    def _draw_scene(self, c: GLCamera, centre) -> None:  # all GPU drawing for one frame
        f = self._f  # functions
        dpr = self.devicePixelRatioF()  # high-DPI factor
        f.glViewport(0, 0, int(self.width() * dpr), int(self.height() * dpr))  # physical pixels
        for cap in (GL_SCISSOR_TEST, GL_CULL_FACE, GL_BLEND, GL_STENCIL_TEST, GL_POLYGON_OFFSET_FILL):  # known state
            f.glDisable(cap)  # off
        f.glEnable(GL_DEPTH_TEST)  # real depth buffering
        f.glDepthFunc(GL_LEQUAL)  # edges on faces pass
        f.glDepthMask(True)  # write depth
        f.glClear(GL_DEPTH_BUFFER_BIT | GL_STENCIL_BUFFER_BIT)  # depth only; the painter drew the background
        marks = self._pick_marks()  # picked and hovered faces
        n = len(self.bodies)  # bodies
        entries = {bi: self._entry(bi, marks) for bi in range(n) if not self._body_hidden(bi)}  # GPU data of visible bodies
        offs = {bi: np.asarray(self.bodies[bi][2], dtype=float) - np.asarray(centre) for bi in entries}  # body offset in centred coordinates
        size = self._extent()[1]  # model size
        ctr = np.asarray(centre)  # centre
        r = gl_math_rot(self.yaw, self.pitch)  # rotation for depth sorting
        depths = [float((r[2] @ (offs[bi] + self._mesh(bi).tris.reshape(-1, 3).mean(axis=0))) if bi in entries and len(self._mesh(bi).tris) else 0.0) for bi in range(n)]  # view depth of each body
        alphas = [entries[bi]["alpha"] if bi in entries else 1.0 for bi in range(n)]  # opacity
        opaque, glass = gl_mesh.draw_order(depths, alphas, [bi not in entries for bi in range(n)])  # two passes
        light, fill = gl_shaders.light_vectors(self.light_dir)  # light directions
        dark_bg = not self.light_style  # background tone
        edge_col = QColor(EDGE_DARK if dark_bg else EDGE_LIGHT)  # line colour
        fill_col = QColor(HIDDEN_FILL_DARK if dark_bg else HIDDEN_FILL_LIGHT)  # hidden-line fill
        flat, shaded = self._prog_flat, self._prog_shaded  # programs

        if self.light_style and self.display != "wireframe":  # ground shadow: footprint of the model, drawn once through the stencil
            ground = float(-ctr[2] + self._lowest_z() - 0.08 * size)  # plane under the model (centred coordinates)
            flat.bind()  # program
            flat.setUniformValue("u_colour", QVector4D(0.0, 0.0, 0.0, 0.18))  # translucent black
            flat.setUniformValue("u_shadow", 1.0)  # squash onto the plane
            flat.setUniformValue("u_ground", QVector3D(0.04 * size, 0.04 * size, ground))  # light shift and height
            f.glDisable(GL_DEPTH_TEST)  # the model is drawn over it
            f.glEnable(GL_BLEND)  # alpha
            f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)  # normal blending
            f.glEnable(GL_STENCIL_TEST)  # one layer
            f.glStencilFunc(GL_NOTEQUAL, 1, 0xFF)  # skip pixels already shaded
            f.glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE)  # mark them
            for bi in entries:  # visible bodies cast
                self._set_common(flat, c, offs[bi])  # matrices
                self._draw_pos_only(flat, entries[bi])  # footprint
            f.glDisable(GL_STENCIL_TEST)  # off
            f.glDisable(GL_BLEND)  # off
            f.glEnable(GL_DEPTH_TEST)  # on again
            flat.setUniformValue("u_shadow", 0.0)  # normal drawing
            flat.release()  # unbind

        if self.display == "wireframe":  # edges only, no depth test
            f.glDisable(GL_DEPTH_TEST)  # see through
            flat.bind()  # program
            flat.setUniformValue("u_shadow", 0.0)  # normal
            for bi in entries:  # each body
                col = self.bodies[bi][1].darker(130)  # body colour, darker
                flat.setUniformValue("u_colour", QVector4D(col.redF(), col.greenF(), col.blueF(), 1.0))  # colour
                self._set_common(flat, c, offs[bi])  # matrices
                self._draw_buffer(flat, entries[bi]["bufs"]["wire"], entries[bi]["nw"], GL_LINES, False)  # lines
            flat.release()  # unbind
            return  # done

        if self.display == "hidden":  # hidden-line: fill with the background colour so near faces hide far edges
            flat.bind()  # program
            flat.setUniformValue("u_shadow", 0.0)  # normal
            flat.setUniformValue("u_colour", QVector4D(fill_col.redF(), fill_col.greenF(), fill_col.blueF(), 1.0))  # background
            f.glEnable(GL_POLYGON_OFFSET_FILL)  # push fills back so lines win
            f.glPolygonOffset(1.0, 1.0)  # offset
            for bi in entries:  # each body
                self._set_common(flat, c, offs[bi])  # matrices
                self._draw_pos_only(flat, entries[bi])  # fill
            f.glDisable(GL_POLYGON_OFFSET_FILL)  # off
            self._draw_edges(flat, c, entries, offs, edge_col, "feature")  # visible edges only
            flat.release()  # unbind
            return  # done

        shaded.bind()  # lit program
        shaded.setUniformValue("u_light", QVector3D(*light))  # key light
        shaded.setUniformValue("u_fill", QVector3D(*fill))  # fill light
        f.glEnable(GL_POLYGON_OFFSET_FILL)  # faces slightly behind their edge lines
        f.glPolygonOffset(1.0, 1.0)  # offset
        for bi in opaque:  # solid bodies
            self._set_common(shaded, c, offs[bi])  # matrices
            self._draw_buffer(shaded, entries[bi]["bufs"]["tri"], entries[bi]["n"], GL_TRIANGLES, True)  # triangles
        f.glDisable(GL_POLYGON_OFFSET_FILL)  # off
        shaded.release()  # unbind
        flat.bind()  # flat program
        flat.setUniformValue("u_shadow", 0.0)  # normal
        if self.show_edges:  # lines on the solid bodies
            self._draw_edges(flat, c, {bi: entries[bi] for bi in opaque}, offs, edge_col, "feature")  # feature edges
        flat.release()  # unbind
        if glass:  # see-through bodies last, far to near, without writing depth
            f.glEnable(GL_BLEND)  # alpha
            f.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)  # normal blending
            f.glDepthMask(False)  # do not hide what is behind
            shaded.bind()  # lit program
            f.glEnable(GL_POLYGON_OFFSET_FILL)  # offset
            f.glPolygonOffset(1.0, 1.0)  # offset
            for bi in glass:  # far to near
                self._set_common(shaded, c, offs[bi])  # matrices
                self._draw_buffer(shaded, entries[bi]["bufs"]["tri"], entries[bi]["n"], GL_TRIANGLES, True)  # triangles
            f.glDisable(GL_POLYGON_OFFSET_FILL)  # off
            shaded.release()  # unbind
            if self.show_edges:  # their edges too
                flat.bind()  # flat program
                flat.setUniformValue("u_shadow", 0.0)  # normal
                self._draw_edges(flat, c, {bi: entries[bi] for bi in glass}, offs, edge_col, "feature")  # lines
                flat.release()  # unbind
            f.glDepthMask(True)  # restore
            f.glDisable(GL_BLEND)  # restore

    def _draw_edges(self, flat, c, entries: dict, offs: dict, col: QColor, which: str) -> None:  # lines of the given kind for these bodies (flat program is bound)
        flat.setUniformValue("u_colour", QVector4D(col.redF(), col.greenF(), col.blueF(), 1.0))  # line colour
        self._f.glLineWidth(1.0)  # thin lines (wide lines are not portable)
        count_key = "nf" if which == "feature" else "nw"  # which count
        for bi, e in entries.items():  # each body
            if e[count_key]:  # has lines
                self._set_common(flat, c, offs[bi])  # matrices
                self._draw_buffer(flat, e["bufs"][which], e[count_key], GL_LINES, False)  # lines

    def _draw_pos_only(self, prog, e: dict) -> None:  # position attribute of the interleaved buffer, stride 40
        buf = e["bufs"]["tri"]  # buffer
        buf.bind()  # select
        loc = prog.attributeLocation("a_pos")  # position
        prog.enableAttributeArray(loc)  # on
        prog.setAttributeBuffer(loc, GL_FLOAT, 0, 3, STRIDE)  # x y z with the lit stride
        self._f.glDrawArrays(GL_TRIANGLES, 0, e["n"])  # go
        prog.disableAttributeArray(loc)  # off
        buf.release()  # unselect

    def _lowest_z(self) -> float:  # lowest model z over all bodies
        lows = [float(self._mesh(bi).tris[:, :, 2].min() + self.bodies[bi][2][2]) for bi in range(len(self.bodies)) if len(self._mesh(bi).tris)]  # per body
        return min(lows) if lows else 0.0  # lowest

    # ---- picking ----------------------------------------------------------------------------------------
    def pick_at(self, pos: QPointF):  # nearest face or edge under a screen position (engines.picking.Pick) or None; ray cast on the CPU mesh
        if not self._gl_ok:  # software fallback
            return self._software_pick(pos)  # slower painter-style picking
        from ..engines.picking import Pick  # record
        cam = self.camera()  # camera
        if cam is None:  # empty
            return None  # nothing
        c, centre = cam  # unpack
        c.pan = (self.pan[0], self.pan[1])  # include the pan
        origin, direction = c.ray(pos.x(), pos.y())  # click ray in centred coordinates
        best_face = None  # (t, Pick)
        best_edge = None  # (pixel distance, t, Pick)
        tol = 0.01 * max(self.width(), self.height()) / max(c.scale, 1e-9) + 1e-3  # an edge lies on its faces: depth slack in model units
        ctr = np.asarray(centre)  # centre
        for bi in range(len(self.bodies)):  # each body
            pick = self._body_pick[bi] if bi < len(self._body_pick) else None  # its map
            if pick is None or self._body_hidden(bi) or self.body_keys[bi] is None:  # not pickable
                continue  # skip
            key = self.body_keys[bi]  # name
            shift = np.asarray(self.bodies[bi][2], dtype=float) - ctr  # body -> centred
            if self.pick_mode in ("any", "face"):  # faces
                mesh = self._mesh(bi)  # CPU mesh
                hit = ray_triangles(origin, direction, mesh.tris + shift)  # nearest triangle
                if hit is not None and hit[0] < len(pick.tri_face) and (best_face is None or hit[1] < best_face[0]):  # nearer than before
                    ti, t, w = hit  # unpack
                    pt = tuple(float(v) for v in (w[:, None] * mesh.tris[ti]).sum(axis=0))  # click point in body coordinates
                    best_face = (t, Pick(key, "face", pick.tri_face[ti], pt))  # keep
            if self.pick_mode in ("any", "edge"):  # edges
                lines = [(ei, np.asarray(pts, dtype=float)) for ei, pts in pick.edge_lines]  # polylines (body coordinates)
                scr = [(ei, c.to_screen(p + shift)) for ei, p in lines]  # to pixels
                hit = nearest_edge(scr, pos.x(), pos.y(), self.EDGE_PX)  # closest
                if hit is not None and (best_edge is None or hit[0] < best_edge[0]):  # closer than before
                    dist, ei, k, u, _d = hit  # unpack
                    p = dict(lines)[ei]  # polyline
                    pt, t_edge = closest_on_segment(origin, direction, p[k] + shift, p[k + 1] + shift)  # 3D point on the edge nearest the click ray (screen fractions are not world fractions in perspective)
                    pt = pt - shift  # back to body coordinates
                    best_edge = (dist, t_edge, Pick(key, "edge", ei, tuple(float(v) for v in pt)))  # keep
        if best_edge is not None and (best_face is None or self.pick_mode == "edge" or best_edge[1] <= best_face[0] + tol):  # an edge not hidden behind a nearer face
            return best_edge[2]  # edge wins close to its line
        return best_face[1] if best_face else None  # else the face

    # ---- mouse and keys -------------------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # start orbit or pan
        if event.button() not in (Qt.LeftButton, Qt.MiddleButton):  # right button belongs to the menu and gesture wheel
            return  # ignore
        self._drag = event.position()  # remember start
        self._press = event.position()  # click detection
        pan = event.button() == Qt.MiddleButton or bool(event.modifiers() & Qt.ShiftModifier)  # middle drag or Shift drag pans
        self._drag_mode = "pan" if pan else "orbit"  # mode

    def mouseMoveEvent(self, event) -> None:  # orbit, pan or hover
        if self._drag is None and self.pick_enabled:  # no button: hover highlight
            self._hover_move(event.position())  # update
        if self._drag is not None:  # dragging
            d = event.position() - self._drag  # movement
            if self._drag_mode == "pan":  # shift the picture
                self.pan[0] += d.x()  # right
                self.pan[1] += d.y()  # down
            else:  # orbit
                self.yaw += d.x() * 0.5  # turn
                self.pitch = max(-89.0, min(89.0, self.pitch + d.y() * 0.5))  # tilt within limits
                self.view_name = ""  # no longer a standard view
            self._drag = event.position()  # new start
            self.update()  # repaint

    def mouseReleaseEvent(self, event) -> None:  # end drag, or click on the cube / a face
        self._drag = None  # stop
        click = self._press is not None and (event.position() - self._press).manhattanLength() < 4 and event.button() == Qt.LeftButton  # a click, not a drag
        if click and self.show_cube:  # cube first
            for name, poly in reversed(self._cube_hit):  # nearest face first
                if poly.containsPoint(event.position(), Qt.OddEvenFill):  # hit
                    self.set_view(name, *CUBE_VIEWS[name])  # look at that face
                    break  # one face
            else:  # not on the cube
                if self.pick_enabled:  # selection
                    self._click_pick(event)  # select what is under the mouse
        elif click and self.pick_enabled:  # selection
            self._click_pick(event)  # select what is under the mouse
        self._press = None  # done

    def wheelEvent(self, event) -> None:  # zoom
        self.zoom *= 1.15 if event.angleDelta().y() > 0 else 1 / 1.15  # in or out
        self.update()  # repaint

    def keyPressEvent(self, event) -> None:  # F fits
        if event.key() == Qt.Key_F:  # F
            self.fit()  # fit
        else:  # other keys
            super().keyPressEvent(event)  # default

    def render_image(self):  # QImage of the current frame (GPU path when active); for tests and screenshots
        return self.grabFramebuffer()  # needs a visible, initialised widget


def gl_math_rot(yaw: float, pitch: float):  # view rotation (kept as a function for the sorter above)
    from axiom.ui.gl_math import view_rotation  # pure maths
    return view_rotation(yaw, pitch)  # 3x3
