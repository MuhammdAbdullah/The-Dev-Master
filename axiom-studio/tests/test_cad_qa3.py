"""Second QA pass on the CAD workspace (real window, real mouse, HiDPI, keyboard, depth buffer). Headless checks of what was fixed."""  # module purpose

import math  # hand calculations

import pytest  # test framework
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # geometry and events
from PySide6.QtGui import QColor, QKeyEvent, QWheelEvent  # colours and events
from PySide6.QtTest import QTest  # synthetic mouse and keys
from PySide6.QtWidgets import QApplication  # event loop

from axiom.ui.mesh_view import MeshView  # 3D view


def pinwheel(w: float = 0.12, h: float = 1.0):  # three flat bars round a triangle: each bar rises from 0 to h along its length, so at every corner the end of one bar lies over the start of the next (a cyclic overlap: no triangle order is right)
    corners = [(math.cos(a), math.sin(a)) for a in (math.radians(90), math.radians(210), math.radians(330))]  # triangle corners, radius 1
    tris = []  # triangles
    for k in range(3):  # bar k runs from corner k to corner k + 1, a little beyond both ends
        (x0, y0), (x1, y1) = corners[k], corners[(k + 1) % 3]  # ends
        dx, dy = x1 - x0, y1 - y0  # direction
        length = math.hypot(dx, dy)  # length
        ux, uy, nx, ny = dx / length, dy / length, -dy / length, dx / length  # unit along and across
        ext = 0.18  # overshoot so neighbours cross
        a = (x0 - ux * ext, y0 - uy * ext, -h * ext / length)  # start (low)
        b = (x1 + ux * ext, y1 + uy * ext, h * (1 + ext / length))  # end (high)
        q = [(a[0] + nx * w, a[1] + ny * w, a[2]), (a[0] - nx * w, a[1] - ny * w, a[2]), (b[0] - nx * w, b[1] - ny * w, b[2]), (b[0] + nx * w, b[1] + ny * w, b[2])]  # quad
        tris += [(q[0], q[1], q[2]), (q[0], q[2], q[3])]  # two triangles
    return tris, corners  # mesh and corner positions


def make_view(qtbot, tris, size=(480, 480), use_z=True):  # a shown viewport with one body, parallel projection, looking down
    v = MeshView()  # viewport
    qtbot.addWidget(v)  # cleanup
    v.resize(*size)  # size
    v.add_body(tris, "#4A90D9")  # one body
    v.use_zbuffer = use_z  # depth test or painter's sort
    v.set_perspective(False)  # parallel projection: depth is plain height
    v.set_view("Top", 0.0, 89.9)  # looking down
    v.show()  # paint
    QApplication.processEvents()  # layout
    return v  # view


def screen_of(v, x: float, y: float, z: float = 0.0):  # pixel of a model point, using the view's own projection
    centre, cx, cy, scale = v._view_frame()  # centre, screen centre, scale
    p = v._project((x - centre[0], y - centre[1], z - centre[2]), cx, cy, scale, None)  # screen
    return int(round(p[0])), int(round(p[1]))  # pixel


def corner_results(qtbot, use_z: bool) -> list[bool]:  # per corner: is the nearer bar (the one that ends there) the one drawn?
    tris, corners = pinwheel()  # mesh
    v = make_view(qtbot, tris, use_z=use_z)  # render
    img = v.grab().toImage()  # picture
    ok = []  # one result per corner
    for k in range(3):  # corner k+1: end of bar k (high) over start of bar k+1 (low)
        (ax, ay), (bx, by) = corners[k], corners[(k + 1) % 3]  # bar k ends
        sample = img.pixelColor(*screen_of(v, (ax + bx) / 2, (ay + by) / 2, 0.5))  # colour of bar k far from the crossings
        at_corner = img.pixelColor(*screen_of(v, bx, by, 1.0))  # what is drawn at the crossing
        ok.append(at_corner.rgb() == sample.rgb())  # bar k is nearer, so its colour must show
    return ok  # results


def test_zbuffer_resolves_a_cyclic_overlap(qtbot):  # no whole-triangle order is right here; a per-pixel depth test is (the painter's path only copes because it splits triangles)
    assert all(corner_results(qtbot, True))  # depth buffer: all three corners right
    assert all(corner_results(qtbot, False))  # the split painter's path is also right here: the fallback must not be worse


def test_zbuffer_matches_painter_on_a_simple_box(qtbot):  # same picture away from edges, so the fallback is a safe swap
    tris = []  # a unit cube
    for (a, b, c, d) in [((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)), ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)),
                         ((0, 1, 0), (1, 1, 0), (1, 1, 1), (0, 1, 1)), ((0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1)), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))]:  # six faces
        tris += [(a, b, c), (a, c, d)]  # two triangles each
    imgs = {}  # flag -> image
    for use_z in (False, True):  # both paths
        v = MeshView()  # viewport
        qtbot.addWidget(v)  # cleanup
        v.resize(300, 300)  # size
        v.add_body(tris, "#4A90D9")  # cube
        v.use_zbuffer = use_z  # path
        v.show()  # paint
        QApplication.processEvents()  # layout
        imgs[use_z] = v.grab().toImage()  # picture
    bad = 0  # samples that differ clearly
    for y in range(0, 300, 3):  # sample a grid
        for x in range(0, 300, 3):
            a, b = QColor(imgs[False].pixel(x, y)), QColor(imgs[True].pixel(x, y))  # colours
            if abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue()) > 30:  # different
                bad += 1  # count
    assert bad <= 100, bad  # only edge pixels may differ: at most 1 percent of the 100 x 100 samples


def test_zbuffer_is_skipped_for_big_meshes_and_when_off(qtbot):  # the Python loop must not run on huge meshes
    v = MeshView()  # viewport
    qtbot.addWidget(v)  # cleanup
    tris, _c = pinwheel()  # six triangles
    v.add_body(tris, "#4A90D9")  # body
    assert v.zbuffer_wanted()  # small and shaded
    v.use_zbuffer = False  # off
    assert not v.zbuffer_wanted()  # painter's path
    v.use_zbuffer = True  # on again
    v.display = "wireframe"  # edges only
    assert not v.zbuffer_wanted()  # wireframe keeps the line drawing
    v.display = "shaded"  # back
    from axiom.ui import zbuffer  # limit
    v.add_body(tris * (zbuffer.MAX_TRIS // 6 + 1), "#4A90D9")  # over the limit
    assert not v.zbuffer_wanted()  # too many triangles


def wheel(w, pos: QPoint, dy: int) -> None:  # synthetic mouse wheel
    QApplication.sendEvent(w, QWheelEvent(QPointF(pos), QPointF(w.mapToGlobal(pos)), QPoint(0, 0), QPoint(0, dy), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))  # event


def drag(w, p0: QPoint, p1: QPoint, button=Qt.LeftButton, steps: int = 6) -> None:  # press, move, release
    QTest.mousePress(w, button, Qt.NoModifier, p0)  # down
    for i in range(1, steps + 1):  # moves
        QTest.mouseMove(w, QPoint(p0.x() + (p1.x() - p0.x()) * i // steps, p0.y() + (p1.y() - p0.y()) * i // steps))  # step
    QTest.mouseRelease(w, button, Qt.NoModifier, p1)  # up


def test_mouse_orbit_pan_zoom_and_right_button(qtbot):  # real events: left drag orbits 0.5 degree per pixel, middle drag pans, wheel zooms, right button leaves the camera alone
    tris, _c = pinwheel()  # mesh
    v = make_view(qtbot, tris, (400, 300))  # view
    v.set_view("", 10.0, 30.0)  # a tilt that the 89 degree limit does not touch
    yaw, pitch = v.yaw, v.pitch  # start
    drag(v, QPoint(200, 150), QPoint(240, 170))  # 40 px right, 20 px down
    assert v.yaw - yaw == pytest.approx(20.0) and v.pitch - pitch == pytest.approx(10.0)  # 0.5 degree per pixel (pitch may clamp at 89)
    yaw, pitch = v.yaw, v.pitch  # after orbit
    drag(v, QPoint(200, 150), QPoint(230, 140), Qt.MiddleButton)  # pan
    assert (v.pan.x(), v.pan.y()) == (30.0, -10.0)  # the model slid with the mouse
    assert (v.yaw, v.pitch) == (yaw, pitch)  # and did not orbit
    z = v.zoom  # zoom before
    wheel(v, QPoint(200, 150), 120)  # one notch in
    assert v.zoom == pytest.approx(z * 1.15)  # 15 percent
    drag(v, QPoint(200, 150), QPoint(260, 190), Qt.RightButton)  # right drag belongs to the gesture wheel
    assert (v.yaw, v.pitch) == (yaw, pitch)  # camera unchanged
    v.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_F, Qt.NoModifier))  # F = fit
    assert v.zoom == 1.0 and v.pan.x() == 0 and v.pan.y() == 0  # fitted and centred


def test_right_click_on_empty_space_keeps_the_selection(qtbot):  # a right click used to count as a pick and cleared the selection
    tris, _c = pinwheel()  # mesh
    v = make_view(qtbot, tris, (400, 300))  # view
    v.pick_enabled = True  # picking on
    marker = object()  # stands for a picked face
    v.selection = [marker]  # selected
    QTest.mouseClick(v, Qt.RightButton, Qt.NoModifier, QPoint(5, 5))  # right click on empty background
    assert v.selection == [marker]  # still selected
