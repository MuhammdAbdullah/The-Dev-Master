"""Perspective projection, field of view and camera / light presets of the CAD viewport."""  # module purpose

import math  # hand calculations

import pytest  # test framework

from axiom.ui.mesh_camera import CAMERA_PRESETS, CameraMixin  # projection maths
from axiom.ui.mesh_view import MeshView  # viewport

P = CameraMixin.project_point  # shorthand


def test_orthographic_front_view_hand_values():
    x, y, d = P((10, 5, 20), 0, 0, 100, 100, 2.0)  # looking along +y
    assert (x, y, d) == pytest.approx((120.0, 60.0, 5.0))  # 100+10*2, 100-20*2, depth = y


def test_perspective_hand_values():
    dist = 100.0  # eye 100 units in front of the centre
    x, y, d = P((10, 20, 20), 0, 0, 0, 0, 1.0, dist)  # 20 units behind the centre plane
    f = 100 / (100 + 20)  # divide
    assert x == pytest.approx(10 * f) and y == pytest.approx(-20 * f)  # shrunk by the divide
    nx, ny, nd = P((10, -20, 20), 0, 0, 0, 0, 1.0, dist)  # 20 units nearer
    assert nx == pytest.approx(10 * 100 / 80) and nd < d  # magnified and nearer
    assert P((0, 0, 0), 0, 0, 5, 7, 1.0, dist)[:2] == pytest.approx((5, 7))  # centre stays put


def test_perspective_with_rotation():
    # yaw 90: model +x axis points away from the camera; a point at x=50 is 50 deep
    x, y, d = P((50, 0, 10), 90, 0, 0, 0, 1.0, 150.0)
    assert x == pytest.approx(0, abs=1e-9) and y == pytest.approx(-10 * 150 / 200)
    assert d == pytest.approx(math.sqrt(10**2 + 200**2) - 150)


def test_depth_order_matches_distance_from_eye():
    near = P((0, -30, 0), 0, 0, 0, 0, 1.0, 100.0)[2]
    far = P((0, 30, 0), 0, 0, 0, 0, 1.0, 100.0)[2]
    assert near < far < P((0, 60, 0), 0, 0, 0, 0, 1.0, 100.0)[2]


def test_camera_distance_and_fov(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    assert v.camera_distance(100) is None  # orthographic
    v.set_perspective(True)
    v.set_fov(60)
    assert v.camera_distance(100) == pytest.approx(max(50 / math.tan(math.radians(30)), 1.2 * 50 * math.sqrt(3)))
    v.set_fov(10)  # narrow lens: farther away
    assert v.camera_distance(100) > 400
    v.set_fov(500)  # clamped
    assert v.fov_deg == 120.0
    v.set_fov(1)
    assert v.fov_deg == 10.0


def test_presets(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    v.apply_camera_preset("Isometric")
    assert (v.yaw, v.pitch) == CAMERA_PRESETS["Isometric"]
    # isometric: the three axes project to equal lengths
    lens = [math.hypot(*[a - b for a, b in zip(v._project(ax, 0, 0, 1)[:2], (0, 0))]) for ax in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    assert lens == pytest.approx([lens[0]] * 3, abs=1e-3)
    v.apply_camera_preset("Dimetric")
    lens = [math.hypot(*v._project(ax, 0, 0, 1)[:2]) for ax in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    assert len({round(x, 2) for x in lens}) >= 2  # not isometric
    v.set_light_preset("Top")
    assert v.light_dir == (0.0, 0.0, 1.0) and v.light_name == "Top"


def test_render_perspective_changes_image_and_light_changes_shading(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    v.resize(300, 300)
    s = 10.0
    a = [((-s, -s, -s), (s, -s, -s), (s, -s, s)), ((-s, -s, -s), (s, -s, s), (-s, -s, s))]  # front face
    b = [tuple((x, y + 3 * s, z) for x, y, z in t) for t in a]  # a second plate behind
    v.add_body(a, "#FF0000")
    v.add_body(b, "#00FF00")
    v.set_view("Front", 0, 0)
    ortho = v.grab().toImage()
    v.set_perspective(True)
    persp = v.grab().toImage()
    assert ortho != persp
    # the near red plate stays on top of the far green one; centre pixel is red in both
    for img in (ortho, persp):
        c = img.pixelColor(150, 150)
        assert c.red() > c.green()
    v.set_perspective(False)
    v.set_light_preset("Top")
    assert v.grab().toImage() != ortho  # shading differs when the light moves


def test_toolbar_buttons_work(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("OCP")
    from axiom.core.project import Project
    from axiom.core.settings import ApiKeyStore, Settings
    from axiom.ui.context import AppContext
    from axiom.ui.main_window import MainWindow
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    page = win.pages["cad"]
    from PySide6.QtWidgets import QToolButton
    btns = {b.toolTip(): b for b in page.findChildren(QToolButton)}
    persp = btns["Perspective projection (off = orthographic)"]
    assert persp.isEnabled() and persp.isCheckable()
    persp.click()
    assert page.view.perspective
    cam = next(b for t, b in btns.items() if t.startswith("Camera presets"))
    assert cam.isEnabled() and "Isometric" in [a.text() for a in cam.menu().actions()]
    next(a for a in cam.menu().actions() if a.text() == "Isometric").trigger()
    assert page.view.view_name == "Isometric"
