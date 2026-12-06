"""Features from different branches working together: picking while the view is in perspective."""  # module purpose

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from PySide6.QtCore import QPoint, Qt  # events
from PySide6.QtTest import QTest  # simulated mouse

from tests.test_cad_features_ui import page, plate  # noqa: F401  shared fixture: a CAD page with a 40 x 30 sketch


def screen(view, p):  # where a part point is on screen, using the view's own eye distance
    centre, cx, cy, scale = view._view_frame()  # frame
    x, y, _d = view._project(tuple(p[i] - centre[i] for i in range(3)), cx, cy, scale, view._frame_eye)  # project like the drawing
    return QPoint(round(x), round(y))  # pixel


@pytest.mark.parametrize("persp", [False, True])  # orthographic and perspective
def test_picking_hits_the_same_face_in_both_projections(page, persp):  # picking follows the projection
    plate(page)  # 40 x 30 x 10
    v = page.view  # viewport
    v.resize(700, 560)  # room
    v.set_view("View", -30.0, 30.0)  # three faces visible
    v.set_perspective(persp)  # projection
    assert (v.camera_distance(100.0) is not None) == persp  # mode applied
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, screen(v, (0, 0, 10)))  # centre of the top face
    assert len(v.selection) == 1 and v.selection[0].kind == "face"  # one face
    face = page._topos["part"].faces[v.selection[0].index]  # its geometry
    assert face.normal == pytest.approx((0, 0, 1), abs=1e-9) and face.area == pytest.approx(1200.0)  # the top
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, screen(v, (0, -15, 5)))  # the front face
    face = page._topos["part"].faces[v.selection[0].index]  # picked
    assert face.normal == pytest.approx((0, -1, 0), abs=1e-9) and face.area == pytest.approx(400.0)  # 40 x 10
