"""Mouse-gesture wheel: sector maths and right-drag behaviour in the CAD viewport."""

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from axiom.ui.gesture_wheel import GestureWheel, sector_at
from axiom.ui.mesh_view import MeshView


def test_sector_maths_eight():
    assert sector_at(0, -50, 8) == 0  # up
    assert sector_at(50, 0, 8) == 2  # right
    assert sector_at(0, 50, 8) == 4  # down
    assert sector_at(-50, 0, 8) == 6  # left
    assert sector_at(40, -40, 8) == 1  # up-right
    assert sector_at(-40, -40, 8) == 7  # up-left
    assert sector_at(5, 5, 8) == -1  # dead zone


def test_sector_maths_four():
    assert [sector_at(*d, 4) for d in ((0, -60), (60, 0), (0, 60), (-60, 0))] == [0, 1, 2, 3]
    assert sector_at(30, -45, 4) == 0 and sector_at(45, -30, 4) == 1  # edge at 45 degrees


def test_command_count_is_checked(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    with pytest.raises(ValueError):
        GestureWheel(v, [("a", lambda: None)] * 3)
    with pytest.raises(ValueError):
        GestureWheel(v, [("a", lambda: None)] * 9)


def _drag(v, start, end):
    QTest.mousePress(v, Qt.RightButton, Qt.NoModifier, start)
    QTest.mouseMove(v, QPoint((start.x() + end.x()) // 2, (start.y() + end.y()) // 2))
    QTest.mouseMove(v, end)


def test_right_drag_runs_the_sector_command(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    v.resize(400, 300)
    v.show()
    hits = []
    cmds = [(n, (lambda n=n: hits.append(n))) for n in ("up", "right", "down", "left")]
    w = GestureWheel(v, cmds)
    start = QPoint(200, 150)
    _drag(v, start, QPoint(200 + 60, 150))  # to the right
    assert w.active and w.overlay.isVisible() and w.overlay.hot == 1
    QTest.mouseRelease(v, Qt.RightButton, Qt.NoModifier, QPoint(260, 150))
    assert hits == ["right"] and not w.overlay.isVisible()
    assert v._drag is None  # no stray orbit afterwards


def test_release_in_dead_zone_cancels_and_click_passes(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    v.show()
    hits = []
    w = GestureWheel(v, [(n, (lambda n=n: hits.append(n))) for n in "abcd"])
    _drag(v, QPoint(200, 150), QPoint(260, 150))
    QTest.mouseMove(v, QPoint(203, 152))  # back to the centre
    QTest.mouseRelease(v, Qt.RightButton, Qt.NoModifier, QPoint(203, 152))
    assert hits == [] and not w.active
    QTest.mouseClick(v, Qt.RightButton, Qt.NoModifier, QPoint(100, 100))  # plain click: no wheel
    assert not w.active and hits == []


def test_workspace_has_wheel(qtbot, tmp_path, monkeypatch):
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
    assert 4 <= len(page.gesture_commands) <= 8
    dict(page.gesture_commands)["Isometric"]()
    assert page.view.view_name == "Isometric"
    dict(page.gesture_commands)["Perspective"]()
    assert page.view.perspective
