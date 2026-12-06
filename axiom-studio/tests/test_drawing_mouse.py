"""Real mouse events on the Documents sheet view (drawings3): QTest presses, moves and releases on the preview label drag a view and pick references; pixel positions are converted to sheet mm here with the picture's own geometry (not with the workspace's converter), so the pixel path is what is tested."""

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from axiom.engines.sketch import Sketch


@pytest.fixture
def docs(qtbot, tmp_path, monkeypatch):
    from axiom.core.project import Project
    from axiom.core.settings import ApiKeyStore, Settings
    from axiom.ui.context import AppContext
    from axiom.ui.main_window import MainWindow
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))
    win = MainWindow(ctx)
    win.confirm_close = False
    qtbot.addWidget(win)
    win.resize(1500, 1000)
    win.show()
    win.open_workspace("cad")
    page = win.pages["cad"]
    s = Sketch(name="Sketch 1")
    s.add("rect", 0, 0, 60, 40)
    page.sketches.append(s)
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})
    assert page.add_feature("hole", {"x": 10.0, "y": 10.0, "d": 4.0})
    page.ctx.report = lambda *a, **k: None
    assert page.drawing_set_info(material="S235")  # a stored drawing definition makes the sheet associative (pickable, draggable)
    win.open_workspace("docs")
    d = win.pages["docs"]
    d.ctx.report = lambda *a, **k: None
    d.refresh()
    names = [d.sheet_pick.itemText(i) for i in range(d.sheet_pick.count())]
    d.sheet_pick.setCurrentIndex(names.index("CAD part (exact geometry)"))
    d.tabs.setCurrentIndex(2)  # the Drawings tab
    qtbot.wait(50)
    d._render_sheet()
    d._page = page
    return d


def px_of(docs, x_mm, y_mm):  # sheet mm -> label pixel, from the picture's own size and position in the label (origin of the sheet is lower left)
    pm, sheet = docs.preview.pixmap(), docs.current_sheet
    ox, oy = (docs.preview.width() - pm.width()) / 2, (docs.preview.height() - pm.height()) / 2
    return QPoint(round(ox + x_mm / sheet.width * pm.width()), round(oy + (sheet.height - y_mm) / sheet.height * pm.height()))


def mm_of(docs, p):  # label pixel -> sheet mm (the inverse)
    pm, sheet = docs.preview.pixmap(), docs.current_sheet
    ox, oy = (docs.preview.width() - pm.width()) / 2, (docs.preview.height() - pm.height()) / 2
    return (p.x() - ox) / pm.width() * sheet.width, sheet.height - (p.y() - oy) / pm.height() * sheet.height


def test_drag_a_view_with_real_mouse_events(docs):
    docs.draw_tool.setCurrentText("Move views")
    res = docs.drawing_result
    assert res is not None and res.sheet is docs.current_sheet and docs.preview.pixmap().width() >= 600
    bb = res.layout["top"]["bbox"]
    p0 = px_of(docs, (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
    p1 = QPoint(p0.x() + 60, p0.y() - 25)  # 60 px right, 25 px up on the screen
    QTest.mousePress(docs.preview, Qt.LeftButton, Qt.NoModifier, p0)
    assert docs.drag_state is not None and docs.drag_state["view"] == "top"
    QTest.mouseMove(docs.preview, p1)
    QTest.mouseRelease(docs.preview, Qt.LeftButton, Qt.NoModifier, p1)
    assert docs.drag_state is None
    nb = docs.drawing_result.layout["top"]["bbox"]
    (x0, y0), (x1, y1) = mm_of(docs, p0), mm_of(docs, p1)
    assert (nb[0] - bb[0], nb[1] - bb[1]) == pytest.approx((x1 - x0, y1 - y0), abs=0.01)  # the view moved by what the mouse moved, in sheet mm
    assert nb[0] - bb[0] > 5 and nb[1] - bb[1] > 2  # right and up, as dragged
    assert docs._page.drawing_options()["def"]["views"][1].get("pos")  # stored in the drawing definition


def test_click_without_a_drag_moves_nothing_and_a_right_click_does_nothing(docs):
    docs.draw_tool.setCurrentText("Move views")
    bb = docs.drawing_result.layout["top"]["bbox"]
    p = px_of(docs, (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
    QTest.mouseClick(docs.preview, Qt.LeftButton, Qt.NoModifier, p)
    assert docs.drawing_result.layout["top"]["bbox"] == pytest.approx(bb)
    QTest.mousePress(docs.preview, Qt.RightButton, Qt.NoModifier, p)
    assert docs.drag_state is None
    QTest.mouseRelease(docs.preview, Qt.RightButton, Qt.NoModifier, p)


def test_click_on_a_hole_rim_places_a_diameter_dimension(docs):
    docs.draw_tool.setCurrentText("Diameter")
    lay = docs.drawing_result.layout["top"]
    hx, hy = lay["to3"]((10, 10, 20))
    r_sheet = 2.0 * lay["scale"]  # hole radius 2 mm on the sheet
    p = px_of(docs, hx + r_sheet, hy)  # on the rim
    n_before = len(docs._page.drawing_options()["def"]["dims"])
    QTest.mouseClick(docs.preview, Qt.LeftButton, Qt.NoModifier, p)
    dims = docs._page.drawing_options()["def"]["dims"]
    assert len(dims) == n_before + 1 and dims[-1]["type"] == "diameter" and dims[-1]["refs"][0]["r"] == pytest.approx(2.0)
    assert "Ø4" in [e[3] for e in docs.current_sheet.entities if e[0] == "text"]


def test_clicks_outside_any_view_or_off_the_picture_do_nothing(docs):
    docs.draw_tool.setCurrentText("Diameter")
    n = len(docs._page.drawing_options().get("def", {}).get("dims", []))
    sheet = docs.current_sheet
    QTest.mouseClick(docs.preview, Qt.LeftButton, Qt.NoModifier, px_of(docs, 5, sheet.height - 5))  # empty corner inside the frame area, no view there
    QTest.mouseClick(docs.preview, Qt.LeftButton, Qt.NoModifier, QPoint(1, 1))  # outside the picture
    assert len(docs._page.drawing_options().get("def", {}).get("dims", [])) == n
    assert docs.pick_state["refs"] == []


def test_linear_dimension_from_two_real_clicks_on_corners(docs):
    docs.draw_tool.setCurrentText("Linear")
    docs.draw_text.setText("h")
    lay = docs.drawing_result.layout["front"]
    pts = [(lay["to3"](p)[0] + dx, lay["to3"](p)[1] + 1.0) for p, dx in (((0, 0, 0), 1.0), ((60, 0, 0), -1.0))]  # 1 mm inside the view's box (a click on its very edge is outside it), well within the snap distance
    n = len(docs._page.drawing_options()["def"]["dims"])
    for sx, sy in pts:
        QTest.mouseClick(docs.preview, Qt.LeftButton, Qt.NoModifier, px_of(docs, sx, sy))
    dims = docs._page.drawing_options()["def"]["dims"]
    assert len(dims) == n + 1 and dims[-1]["type"] == "linear" and dims[-1]["orient"] == "h"
    assert sorted(r["p"][0] for r in dims[-1]["refs"]) == pytest.approx([0.0, 60.0])  # the two bottom corners of the block
    assert "60" in [e[3] for e in docs.current_sheet.entities if e[0] == "text"]
