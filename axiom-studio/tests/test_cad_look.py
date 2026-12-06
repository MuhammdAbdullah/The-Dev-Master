"""Viewport look: edge lines, view cube and the grouped light ribbon."""  # module purpose

import os  # headless Qt

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no screen needed

import pytest  # test framework

pytest.importorskip("PySide6")  # needs Qt

from PySide6.QtCore import QPointF, Qt  # events
from PySide6.QtTest import QTest  # clicks
from PySide6.QtWidgets import QApplication  # app

from axiom.ui.mesh_view import CUBE_VIEWS, MeshView  # viewport

QApplication.instance() or QApplication([])  # one app

CUBE = [((0, 0, 0), (1, 0, 0), (1, 1, 0)), ((0, 0, 0), (1, 1, 0), (0, 1, 0)), ((0, 0, 1), (1, 1, 1), (1, 0, 1)), ((0, 0, 1), (0, 1, 1), (1, 1, 1)),  # bottom, top
        ((0, 0, 0), (1, 0, 1), (1, 0, 0)), ((0, 0, 0), (0, 0, 1), (1, 0, 1)), ((0, 1, 0), (1, 1, 0), (1, 1, 1)), ((0, 1, 0), (1, 1, 1), (0, 1, 1)),  # front, back
        ((0, 0, 0), (0, 1, 0), (0, 1, 1)), ((0, 0, 0), (0, 1, 1), (0, 0, 1)), ((1, 0, 0), (1, 1, 1), (1, 1, 0)), ((1, 0, 0), (1, 0, 1), (1, 1, 1))]  # left, right


def test_box_edges_are_creases_but_face_diagonals_are_not():  # 12 triangles of a box
    v = MeshView()  # viewport
    flags = v.crease_flags(CUBE)  # per triangle
    assert sum(f.count(True) for f in flags) == 12 * 2  # each of the 12 box edges is seen by two triangles; the 6 diagonals are smooth


def test_flat_open_sheet_draws_its_outline():  # open edges count as edges
    v = MeshView()  # viewport
    sheet = [((0, 0, 0), (1, 0, 0), (1, 1, 0)), ((0, 0, 0), (1, 1, 0), (0, 1, 0))]  # square from two triangles
    assert sum(f.count(True) for f in v.crease_flags(sheet)) == 4  # four boundary edges, the diagonal is shared and flat


def test_view_cube_click_selects_that_face():  # click a face of the cube
    v = MeshView()  # viewport
    v.resize(500, 400)  # size
    v.show_cube = True  # on
    v.add_body(CUBE)  # something to draw
    v.set_view("Trimetric", -30.0, 22.0)  # start somewhere else
    v.grab()  # paint once so the cube faces are known
    assert v._cube_hit  # cube drawn
    name, poly = v._cube_hit[-1]  # nearest face
    centre = poly.boundingRect().center().toPoint()  # its middle
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, centre)  # click it
    assert v.view_name == name and (v.yaw, v.pitch) == CUBE_VIEWS[name]  # looking at that face


def test_dragging_does_not_click_the_cube():  # orbit stays orbit
    v = MeshView()  # viewport
    v.resize(500, 400)  # size
    v.show_cube = True  # on
    v.add_body(CUBE)  # body
    v.grab()  # paint
    start = v._cube_hit[-1][1].boundingRect().center().toPoint()  # on the cube
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, start)  # down
    QTest.mouseMove(v, start + QPointF(30, 5).toPoint())  # drag
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, start + QPointF(30, 5).toPoint())  # up
    assert v.view_name == ""  # still a free view


def test_painting_with_edges_works():  # smoke test of the whole paint path
    v = MeshView()  # viewport
    v.resize(400, 300)  # size
    v.light_style = v.show_edges = v.show_cube = v.show_triad = True  # all CAD looks
    v.add_body(CUBE)  # body
    assert not v.grab().isNull()  # painted


# ---- feature tree icons (needs the CAD workspace) ----------------------------------------------------------
def _walk(item):  # every row of a tree
    yield item
    for i in range(item.childCount()):
        yield from _walk(item.child(i))


def test_every_tree_row_has_an_icon_and_suppressed_ones_are_grey(qtbot, tmp_path, monkeypatch):  # the feature tree looks like a feature manager
    pytest.importorskip("OCP")  # features need the kernel
    from axiom.core.project import Project
    from axiom.core.settings import ApiKeyStore, Settings
    from axiom.engines.sketch import Sketch
    from axiom.ui.context import AppContext
    from axiom.ui.main_window import MainWindow
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "s"))  # private settings
    win = MainWindow(AppContext(Project.create(tmp_path / "p", "T"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    page = win.pages["cad"]  # page
    s = Sketch(name="Sketch 1")  # a sketch
    s.add("rect", -20, -15, 40, 30)  # plate
    page.sketches.append(s)  # drawn
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})  # base
    assert page.add_feature("fillet", {"size": 2, "edges": "vertical"})  # rounded corners
    rows = [i for top in range(page.tree.topLevelItemCount()) for i in _walk(page.tree.topLevelItem(top))]  # every row
    assert rows and all(not r.icon(0).isNull() for r in rows), [r.text(0) for r in rows if r.icon(0).isNull()]  # icon everywhere
    page.set_suppressed(1, True)  # suppress the fillet
    fillet_row = next(r for r in (i for top in range(page.tree.topLevelItemCount()) for i in _walk(page.tree.topLevelItem(top))) if r.text(0).startswith("Fillet"))  # its row
    live_row = next(r for r in (i for top in range(page.tree.topLevelItemCount()) for i in _walk(page.tree.topLevelItem(top))) if r.text(0).startswith("Extrude"))  # a live row
    grey, blue = fillet_row.icon(0).pixmap(18, 18).toImage(), live_row.icon(0).pixmap(18, 18).toImage()  # pictures
    assert grey != blue  # different colour
