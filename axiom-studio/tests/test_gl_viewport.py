"""GPU viewport: the pure layers (camera maths, smooth normals, edges, ray picking, shader text, colours, draw order) are checked against hand calculations without a GL context. The context tests skip when OpenGL is not available (the offscreen platform has none)."""  # module purpose

from __future__ import annotations  # modern hints

import math
import os
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # headless Qt

from axiom.ui import gl_mesh, gl_shaders  # noqa: E402
from axiom.ui.gl_math import GLCamera, view_rotation  # noqa: E402
from axiom.ui.gl_pick import nearest_edge, ray_triangles  # noqa: E402
from axiom.ui.mesh_camera import CameraMixin  # noqa: E402


def cube_tris(s: float = 10.0):  # axis-aligned cube from 0 to s with outward counter-clockwise triangles; face index = order of FACES
    quads = {  # face index -> corner order seen from outside
        0: [(0, 0, 0), (0, s, 0), (s, s, 0), (s, 0, 0)],  # bottom z=0
        1: [(0, 0, s), (s, 0, s), (s, s, s), (0, s, s)],  # top z=s
        2: [(0, 0, 0), (s, 0, 0), (s, 0, s), (0, 0, s)],  # front y=0
        3: [(0, s, 0), (0, s, s), (s, s, s), (s, s, 0)],  # back y=s
        4: [(0, 0, 0), (0, 0, s), (0, s, s), (0, s, 0)],  # left x=0
        5: [(s, 0, 0), (s, s, 0), (s, s, s), (s, 0, s)],  # right x=s
    }
    tris, face = [], []
    for fi, q in quads.items():
        tris += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]
        face += [fi, fi]
    return tris, face


def cube_edges(s: float = 10.0):  # 12 straight edges as polylines (index, points)
    c = [(x, y, z) for x in (0, s) for y in (0, s) for z in (0, s)]
    pairs = [(a, b) for i, a in enumerate(c) for b in c[i + 1:] if sum(1 for k in range(3) if a[k] != b[k]) == 1]
    return [(i, [a, b]) for i, (a, b) in enumerate(pairs)]


def test_camera_matches_software_projection():  # GLCamera.to_screen must equal CameraMixin.project_point for both projections
    rng = np.random.default_rng(1)
    pts = rng.uniform(-8, 8, (20, 3))
    for eye in (None, 60.0):
        cam = GLCamera(-35.0, 25.0, 800, 600, 14.0, eye, 14.0)
        scr = cam.to_screen(pts)
        for p, s in zip(pts, scr):
            x, y, _d = CameraMixin.project_point(tuple(p), -35.0, 25.0, 400.0, 300.0, 14.0, eye)
            assert s[0] == pytest.approx(x, abs=1e-6) and s[1] == pytest.approx(y, abs=1e-6)


def test_pan_shifts_picture_by_pixels():  # pan is a screen-space shift in both projections
    for eye in (None, 50.0):
        a = GLCamera(10.0, 20.0, 640, 480, 9.0, eye, 10.0).to_screen([[1, 2, 3]])[0]
        b = GLCamera(10.0, 20.0, 640, 480, 9.0, eye, 10.0, pan=(30.0, -12.0)).to_screen([[1, 2, 3]])[0]
        assert b[0] - a[0] == pytest.approx(30.0, abs=1e-6) and b[1] - a[1] == pytest.approx(-12.0, abs=1e-6)


def test_depth_is_monotonic_and_inside_clip_range():  # nearer points get smaller ndc depth, all model points land in -1..1
    for eye in (None, 70.0):
        cam = GLCamera(-35.0, 25.0, 800, 600, 10.0, eye, 17.3)
        r = view_rotation(-35.0, 25.0)
        pts = np.random.default_rng(2).uniform(-10, 10, (200, 3))
        pts = pts[np.linalg.norm(pts, axis=1) < 17.3]
        ndc = cam.to_screen(pts)[:, 2]
        assert ndc.min() > -1.0 and ndc.max() < 1.0
        depth = pts @ r[2]
        order = np.argsort(depth)
        assert np.all(np.diff(ndc[order]) > -1e-9)  # farther = larger


def test_ray_roundtrip_and_hit_distance():  # a ray through a projected point passes through that point; the ray hits a plane at the hand-computed distance
    cam = GLCamera(0.0, 0.0, 800, 600, 10.0, 80.0, 20.0)  # looking along +y from y = -80
    p = np.array([3.0, 5.0, -2.0])
    x, y, _ = cam.to_screen([p])[0]
    o, d = cam.ray(x, y)
    assert np.linalg.norm(np.cross(p - o, d)) == pytest.approx(0.0, abs=1e-6)  # point lies on the ray
    tri = np.array([[[-50, 10, -50], [50, 10, -50], [0, 10, 50]]], dtype=float)  # plane y = 10
    ti, t, w = ray_triangles(np.array([0.0, -80.0, 0.0]), np.array([0.0, 1.0, 0.0]), tri)
    assert ti == 0 and t == pytest.approx(90.0) and w.sum() == pytest.approx(1.0)
    assert ray_triangles(np.array([200.0, -80.0, 0.0]), np.array([0.0, 1.0, 0.0]), tri) is None  # outside


def test_cube_keeps_flat_normals_and_has_twelve_feature_edges():  # 90 degree edges are above the crease angle
    tris, _ = cube_tris()
    a = gl_mesh.tri_array(tris)
    n = gl_mesh.smooth_normals(a)
    fn = gl_mesh.face_normals(a)
    assert np.allclose(n, fn[:, None, :], atol=1e-9)  # nothing smoothed
    feat = gl_mesh.feature_edges(a)
    assert len(feat) == 12  # twelve cube edges, no diagonals
    assert fn[0].tolist() == [0, 0, -1] and fn[2].tolist() == [0, 0, 1]  # bottom faces down, top up


def test_sphere_normals_are_radial_and_smooth():  # per-vertex normals of a tessellated sphere point along the radius (within a degree)
    nu, nv, r = 48, 24, 5.0
    pt = lambda i, j: (r * math.sin(math.pi * j / nv) * math.cos(2 * math.pi * i / nu), r * math.sin(math.pi * j / nv) * math.sin(2 * math.pi * i / nu), r * math.cos(math.pi * j / nv))
    tris = []
    for i in range(nu):
        for j in range(nv):
            a, b, c, d = pt(i, j), pt(i + 1, j), pt(i + 1, j + 1), pt(i, j + 1)
            if j > 0:
                tris.append((a, b, c))
            if j < nv - 1:
                tris.append((a, c, d))
    a = gl_mesh.tri_array(tris)
    ok = np.linalg.norm(np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0]), axis=1) > 1e-9
    a = a[ok]
    n = gl_mesh.smooth_normals(a)
    radial = a / np.linalg.norm(a, axis=2, keepdims=True)
    cosang = np.abs((n * radial).sum(axis=2))  # winding of this test mesh may be inward; sign does not matter here
    assert cosang.min() > math.cos(math.radians(1.5))


def test_cylinder_side_smooth_caps_flat():  # side normals are horizontal and radial, cap normals stay vertical
    n, r, h = 32, 4.0, 10.0
    ring = lambda k, z: (r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z)
    tris = []
    for k in range(n):
        a0, a1, b0, b1 = ring(k, 0), ring(k + 1, 0), ring(k, h), ring(k + 1, h)
        tris += [(a0, a1, b1), (a0, b1, b0)]  # side, outward
        tris += [((0, 0, h), b0, b1), ((0, 0, 0), a1, a0)]  # caps
    a = gl_mesh.tri_array(tris)
    n_ = gl_mesh.smooth_normals(a)
    for t, nn in zip(a, n_):
        zs = t[:, 2]
        if np.allclose(zs, h) or np.allclose(zs, 0):  # cap triangle
            assert np.allclose(nn, [[0, 0, 1 if zs[0] > 1 else -1]] * 3, atol=1e-9)
        else:  # side
            assert np.allclose(nn[:, 2], 0, atol=1e-9)
            radial = np.c_[t[:, 0], t[:, 1]] / r
            assert np.allclose(nn[:, :2], radial, atol=0.02)


def test_open_and_junction_edges_are_drawn():  # a single triangle has three open edges
    a = gl_mesh.tri_array([((0, 0, 0), (1, 0, 0), (0, 1, 0))])
    assert len(gl_mesh.feature_edges(a)) == 3
    assert len(gl_mesh.wire_edges(a)) == 3


def test_wire_edges_of_cube_count():  # 12 cube edges + 6 face diagonals = 18 distinct triangle edges
    a = gl_mesh.tri_array(cube_tris()[0])
    assert len(gl_mesh.wire_edges(a)) == 18


def test_vertex_colours_face_and_pick_tints():  # body colour, per-face colour, pick tint over it, body alpha
    tris, face = cube_tris()
    col = gl_mesh.vertex_colours(len(tris), "#FF0000", face, {2: "#00FF00"}, {2: "#0000FF", 5: "#FFFF00"}, alpha=0.5)
    assert col[0].tolist() == pytest.approx([1, 0, 0, 0.5])  # bottom keeps the body colour and alpha
    assert col[4, :3].tolist() == pytest.approx([0, 0, 1])  # front: pick tint wins over the face colour
    assert col[10, :3].tolist() == pytest.approx([1, 1, 0])  # right: tint only
    only_face = gl_mesh.vertex_colours(len(tris), "#FF0000", face, {2: "#00FF00"})
    assert only_face[4, :3].tolist() == pytest.approx([0, 1, 0]) and only_face[4, 3] == pytest.approx(1.0)
    assert gl_mesh.parse_colour("#80FF0000") == pytest.approx((1.0, 0.0, 0.0, 128 / 255))  # Qt argb order


def test_interleave_layout():  # 10 floats per vertex: position, normal, colour; shift is applied
    tris, _ = cube_tris(2.0)
    a = gl_mesh.tri_array(tris)
    data = gl_mesh.interleave(a, gl_mesh.smooth_normals(a), np.ones((len(a), 4)), shift=(-1, -1, -1))
    assert data.shape == (36, 10) and data.dtype == np.float32
    assert data[:, :3].min() == -1 and data[:, :3].max() == 1


def test_draw_order_sorts_glass_far_to_near():  # solids first, translucent bodies far to near, hidden skipped
    opaque, glass = gl_mesh.draw_order([5, 1, 9, 3], [1.0, 0.4, 0.5, 1.0], [False, False, False, True])
    assert opaque == [0] and glass == [2, 1]


def test_nearest_edge_in_pixels():  # distance to a segment in pixels and the position along it
    line = (7, np.array([[0.0, 0.0, 0.1], [10.0, 0.0, 0.3]]))
    hit = nearest_edge([line], 4.0, 3.0, 6.0)
    assert hit[0] == pytest.approx(3.0) and hit[1] == 7 and hit[3] == pytest.approx(0.4) and hit[4] == pytest.approx(0.18)
    assert nearest_edge([line], 4.0, 9.0, 6.0) is None


def test_shader_sources():  # every uniform and attribute is declared and used; ES variant has precision, desktop has a version
    for text in (gl_shaders.shaded_vertex(), gl_shaders.shaded_fragment(), gl_shaders.flat_vertex(), gl_shaders.flat_fragment()):
        assert text.startswith("#version 120") and "void main()" in text and text.count("{") == text.count("}")
    for text in (gl_shaders.shaded_vertex(True), gl_shaders.flat_fragment(True)):
        assert text.startswith("precision highp float;") and "#version" not in text
    sv, sf = gl_shaders.shaded_vertex(), gl_shaders.shaded_fragment()
    for name in gl_shaders.SHADED_ATTRIBUTES + ("u_mvp", "u_off"):
        assert name in sv
    assert "u_light" in sf and "u_fill" in sf
    fv = gl_shaders.flat_vertex()
    for name in gl_shaders.FLAT_UNIFORMS[:2] + ("u_shadow", "u_ground", "a_pos"):
        assert name in fv
    assert "u_colour" in gl_shaders.flat_fragment()
    key, fill = gl_shaders.light_vectors((0.3, -0.5, 0.8))
    assert key == (0.3, -0.5, 0.8) and fill[0] == -0.3 and fill[1] == 0.5


# ---- the widget (no GL context needed for these: bodies, camera and picking are CPU-side) ----------------------

@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _view(qapp):
    from axiom.ui.gl_view import GLView
    v = GLView()
    v.resize(400, 400)
    tris, face = cube_tris()
    pm = SimpleNamespace(topology=None, tri_face=face, edge_lines=cube_edges())
    v.add_body(tris, "#FF8000", key="part", pick=pm)
    v.pick_enabled = True
    v._gl_ok = True  # exercise the GPU-path picking code (maths only, no GL calls)
    return v, pm


def test_widget_interface_matches_software_view(qapp):  # every public name cad.py uses on MeshView exists on GLView
    from axiom.ui.gl_view import GLView
    from axiom.ui.mesh_view import MeshView
    names = ["add_body", "clear", "set_view", "set_hidden", "clear_selection", "set_selection", "pick_at", "pick_mesh", "apply_camera_preset", "set_fov", "set_perspective", "set_light_preset", "selection_changed", "hover_changed", "update", "mapToGlobal", "setContextMenuPolicy"]
    for n in names:
        assert hasattr(GLView, n), n
    v = GLView()
    for attr in ("body_keys", "display", "fov_deg", "hidden_keys", "hover", "light_style", "perspective", "pick_enabled", "ref_overlays", "selection", "show_cube", "show_edges", "show_triad", "zoom", "yaw", "pitch"):
        assert hasattr(v, attr), attr
    assert MeshView.PICK_SELECT == GLView.PICK_SELECT


def test_pick_front_face_and_back_face_by_ray(qapp):  # centre click on the default front view hits the y = 0 face (index 2); looking from behind hits y = 10 (index 3)
    v, _ = _view(qapp)
    v.yaw, v.pitch = 0.0, 0.0
    hit = v.pick_at(__import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(200.0, 200.0))
    assert hit.kind == "face" and hit.index == 2 and hit.key == "part"
    assert hit.point[1] == pytest.approx(0.0, abs=1e-6) and hit.point[0] == pytest.approx(5.0, abs=0.2)  # on the front plane, near the middle
    v.yaw = 180.0
    hit = v.pick_at(__import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(200.0, 200.0))
    assert hit.index == 3 and hit.point[1] == pytest.approx(10.0, abs=1e-6)
    v.set_hidden(["part"])
    assert v.pick_at(__import__("PySide6.QtCore", fromlist=["QPointF"]).QPointF(200.0, 200.0)) is None  # hidden bodies cannot be picked


def test_pick_edge_near_cube_edge_and_perspective(qapp):  # a click on the projected cube edge returns that edge; works in perspective too
    from PySide6.QtCore import QPointF
    v, pm = _view(qapp)
    v.yaw, v.pitch = -35.0, 25.0
    for persp in (False, True):
        v.perspective = persp
        c, centre = v.camera()
        a, b = (10, 0, 0), (10, 0, 10)  # vertical edge between the front and right faces (both visible)
        ei = next(i for i, pts in pm.edge_lines if pts == [a, b] or pts == [b, a])
        mid = np.array([10.0, 0.0, 5.0]) - np.asarray(centre)
        x, y, _ = c.to_screen([mid])[0]
        hit = v.pick_at(QPointF(x + 1.0, y + 1.0))
        assert hit.kind == "edge" and hit.index == ei
        assert hit.point[2] == pytest.approx(5.0, abs=0.5)
        v.pick_mode = "face"
        assert v.pick_at(QPointF(x + 1.0, y + 1.0)).kind == "face"
        v.pick_mode = "any"


def test_view_frame_includes_pan_only_on_gpu_path(qapp):  # picking and overlays use the same frame as the GPU drawing
    v, _ = _view(qapp)
    v.pan = [20.0, -10.0]
    _c, cx, cy, _s = v._view_frame()
    assert (cx, cy) == (220.0, 190.0)
    v._gl_ok = False
    _c, cx, cy, _s = v._view_frame()
    assert (cx, cy) == (200.0, 200.0)


def test_pan_with_middle_drag_and_shift(qapp):  # middle button and Shift+left pan, left orbits, set_view recentres
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    v, _ = _view(qapp)
    v.pick_enabled = False

    def drag(button, mods):
        ev = lambda t, p, b: QMouseEvent(t, QPointF(*p), QPointF(*p), b, b, mods)
        v.mousePressEvent(ev(QEvent.MouseButtonPress, (100, 100), button))
        v.mouseMoveEvent(ev(QEvent.MouseMove, (130, 90), button))
        v.mouseReleaseEvent(ev(QEvent.MouseButtonRelease, (130, 90), button))
    drag(Qt.MiddleButton, Qt.NoModifier)
    assert v.pan == [30.0, -10.0] and v.yaw == -35.0
    drag(Qt.LeftButton, Qt.ShiftModifier)
    assert v.pan == [60.0, -20.0]
    drag(Qt.LeftButton, Qt.NoModifier)
    assert v.yaw == pytest.approx(-35.0 + 15.0) and v.pitch == pytest.approx(25.0 - 5.0) and v.pan == [60.0, -20.0]
    v.set_view("Front", 0.0, 0.0)
    assert v.pan == [0.0, 0.0] and v.zoom == 1.0


def test_appearance_api_and_bounds(qapp):  # per-face colours and alpha are stored; extent matches the cube (centre 5, bounding radius half the diagonal)
    v, _ = _view(qapp)
    v.set_face_colours("part", {1: "#00FF00"})
    v.set_body_alpha("part", 0.4)
    assert v.face_colours["part"] == {1: "#00FF00"} and v.body_alpha["part"] == 0.4
    centre, size, radius = v._extent()
    assert centre.tolist() == [5.0, 5.0, 5.0] and size == 10.0 and radius == pytest.approx(10 * math.sqrt(3) / 2)
    v.set_face_colours("part", {})
    assert "part" not in v.face_colours
    v.clear()
    assert v._extent() is None and v.bodies == []


def test_factory_falls_back_to_software_without_gl(qapp, monkeypatch):  # offscreen has no GL: every mode returns the software view; software forced by the environment
    from axiom.ui import gl_view
    from axiom.ui.mesh_view import MeshView
    if gl_view.gl_available():
        pytest.skip("this machine has OpenGL; fallback not exercised")
    assert isinstance(gl_view.create_view("gl"), MeshView) and isinstance(gl_view.create_view("auto"), MeshView)
    monkeypatch.setenv("AXIOM_VIEWPORT", "software")
    assert gl_view.viewport_mode() == "software" and not gl_view.gl_available()


# ---- needs a real OpenGL context --------------------------------------------------------------------------------

def _gl_or_skip():
    from axiom.ui.gl_view import gl_available
    if not gl_available():
        pytest.skip("no OpenGL context on this machine")


def test_gl_renders_cube_pixels(qapp):  # render a known cube and read pixels back: the centre is the cube colour (shaded, not background), a corner is background
    _gl_or_skip()
    from axiom.ui.gl_view import GLView
    v = GLView()
    v.resize(300, 300)
    v.light_style = False
    tris, face = cube_tris()
    v.add_body(tris, "#FF0000", key="part", pick=SimpleNamespace(topology=None, tri_face=face, edge_lines=cube_edges()))
    v.set_view("Front", 0.0, 0.0)
    v.show()
    qapp.processEvents()
    img = v.grabFramebuffer()
    if not v._gl_ok:
        pytest.skip("OpenGL context exists but the shaders did not start: " + v.gl_error)
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    assert c.red() > 100 and c.green() < 40 and c.blue() < 40  # red, lit
    corner = img.pixelColor(3, 3)
    assert corner.red() < 40  # dark background
    v.set_body_alpha("part", 0.3)
    qapp.processEvents()
    c2 = v.grabFramebuffer().pixelColor(img.width() // 2, img.height() // 2)
    assert c2.red() < c.red()  # see-through: blended with the dark background
    v.set_body_alpha("part", 1.0)
    v.display = "hidden"
    qapp.processEvents()
    c3 = v.grabFramebuffer().pixelColor(img.width() // 2, img.height() // 2)
    assert abs(c3.red() - c3.green()) < 30  # hidden-line fill is neutral, not red


# ---- GPU draw code driven through a recording fake (no driver): catches wrong call order, missing passes and typos ------

def test_closest_point_on_edge_is_exact():  # ray along +y from (5,-10,1) against the vertical segment x=5,y=0,z=-3..3 touches it at z=1, 10 units along
    from axiom.ui.gl_pick import closest_on_segment
    pt, t = closest_on_segment(np.array([5.0, -10.0, 1.0]), np.array([0.0, 1.0, 0.0]), np.array([5.0, 0.0, -3.0]), np.array([5.0, 0.0, 3.0]))
    assert pt.tolist() == pytest.approx([5.0, 0.0, 1.0]) and t == pytest.approx(10.0)


def _recording_view(qapp, display="shaded", light=True, alpha=None):
    from unittest.mock import MagicMock
    from axiom.ui.gl_view import GLView
    v, _ = _view(qapp)
    v.light_style = light
    v.show_edges = True
    v.display = display
    if alpha is not None:
        v.set_body_alpha("part", alpha)
    v._f = MagicMock()
    v._prog_shaded, v._prog_flat = MagicMock(), MagicMock()
    v._prog_shaded.attributeLocation.return_value = 1
    v._prog_flat.attributeLocation.return_value = 0
    GLView._upload = staticmethod(lambda buf, arr: MagicMock(name="buf", arr=arr))  # no GL buffers
    return v


def _draws(v):  # (mode, count) of every glDrawArrays call, in order
    return [(c.args[0], c.args[2]) for c in v._f.glDrawArrays.call_args_list]


def test_draw_scene_shaded_passes(qapp):  # shadow (36 positions), solid cube (36), then its 12 feature edges (24 line vertices) through the flat program
    from axiom.ui.gl_view import GL_LINES, GL_TRIANGLES
    saved = __import__("axiom.ui.gl_view", fromlist=["GLView"]).GLView._upload
    try:
        v = _recording_view(qapp)
        c, centre = v.camera()
        v._draw_scene(c, centre)
        assert _draws(v) == [(GL_TRIANGLES, 36), (GL_TRIANGLES, 36), (GL_LINES, 24)]
        v._f.glClear.assert_called_once()
        v._f.glViewport.assert_called_once_with(0, 0, 400, 400)
        v._f.glDepthMask.assert_any_call(True)
    finally:
        __import__("axiom.ui.gl_view", fromlist=["GLView"]).GLView._upload = saved


def test_draw_scene_transparent_body_blends_without_depth_write(qapp):  # a 40 % body is drawn last with blending on and depth writes off, then restored
    from axiom.ui import gl_view
    saved = gl_view.GLView._upload
    try:
        v = _recording_view(qapp, light=False, alpha=0.4)
        c, centre = v.camera()
        v._draw_scene(c, centre)
        masks = [cl.args[0] for cl in v._f.glDepthMask.call_args_list]
        assert masks == [True, False, True]
        assert any(cl.args[0] == gl_view.GL_BLEND for cl in v._f.glEnable.call_args_list)
        assert _draws(v)[0] == (gl_view.GL_TRIANGLES, 36)  # no ground shadow on the dark style: first draw is the body
        assert v._gpu[0]["alpha"] == pytest.approx(0.4)
    finally:
        gl_view.GLView._upload = saved


def test_draw_scene_wireframe_and_hidden_line(qapp):  # wireframe: only 12 B-rep edges, depth test off; hidden-line: background-coloured fill first, then the edges
    from axiom.ui import gl_view
    saved = gl_view.GLView._upload
    try:
        v = _recording_view(qapp, display="wireframe")
        c, centre = v.camera()
        v._draw_scene(c, centre)
        assert _draws(v) == [(gl_view.GL_LINES, 24)]
        assert any(cl.args[0] == gl_view.GL_DEPTH_TEST for cl in v._f.glDisable.call_args_list)
        v = _recording_view(qapp, display="hidden")
        v._draw_scene(*v.camera())
        assert _draws(v)[-2:] == [(gl_view.GL_TRIANGLES, 36), (gl_view.GL_LINES, 24)]
    finally:
        gl_view.GLView._upload = saved


def test_hidden_body_is_not_drawn_and_marks_recolour(qapp):  # a hidden body produces no draw calls; a picked face rebuilds the colour buffer with the orange tint
    from axiom.ui import gl_view
    from axiom.engines.picking import Pick
    saved = gl_view.GLView._upload
    try:
        v = _recording_view(qapp, light=False)
        v.set_selection([Pick("part", "face", 2)])
        marks = v._pick_marks()
        entry = v._entry(0, marks)
        arr = entry["bufs"]["tri"].arr
        front = arr[12:18, 6:9]  # triangles 4 and 5 (vertices 12..17) are face 2
        assert np.allclose(front[:, 0], 1.0) and np.allclose(front[:, 1], 0x8A / 255, atol=1e-3)
        v.set_hidden(["part"])
        v._f.reset_mock()
        v._draw_scene(*v.camera())
        assert _draws(v) == []
    finally:
        gl_view.GLView._upload = saved
