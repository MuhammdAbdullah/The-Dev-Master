"""3D picking in the CAD workspace: clicks in the viewport, highlight, status bar, picked features, hide/show, measure."""  # module purpose

import json  # saved files
import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # events
from PySide6.QtGui import QMouseEvent  # events
from PySide6.QtWidgets import QApplication  # event delivery
from PySide6.QtTest import QTest  # simulated mouse

from axiom.engines import features as ftr  # features
from axiom.workspaces import cad_features_ui as fui  # dialogs
from tests.test_cad_features_ui import page, plate  # noqa: F401  shared fixture: a CAD page with a 40 x 30 sketch


def screen(view, p):  # where a part point is on screen (same projection as the drawing)
    centre, cx, cy, scale = view._view_frame()  # the frame paintEvent uses
    x, y, _d = view._project(tuple(p[i] - centre[i] for i in range(3)), cx, cy, scale)  # project
    return QPoint(round(x), round(y))  # pixel


def click(view, p, ctrl=False):  # left click at a part point
    QTest.mouseClick(view, Qt.LeftButton, Qt.ControlModifier if ctrl else Qt.NoModifier, screen(view, p))  # press and release in place


@pytest.fixture  # a 40 x 30 x 10 plate (x -20..20, y -15..15, z 0..10) in a sized viewport
def plate_view(page):
    plate(page)  # extrude
    page.view.resize(700, 560)  # room to click
    page.view.set_view("View", -30.0, 30.0)  # all of the top, front-left... faces visible
    return page  # the page


def test_click_selects_a_face_with_readout_and_ctrl_adds(plate_view):  # face pick, highlight, status bar
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (0, 0, 10))  # centre of the top
    assert len(v.selection) == 1 and v.selection[0].kind == "face" and v.selection[0].key == "part"  # one face
    topo = p._topos["part"]  # numbering
    f = topo.faces[v.selection[0].index]  # the face
    assert f.normal == pytest.approx((0, 0, 1), abs=1e-9) and f.area == pytest.approx(1200.0)  # the top, 40 x 30
    text = p.pick_status.text()  # status bar
    assert "plane" in text and "1200.000 mm²" in text  # type and area
    marks = v._pick_marks()  # highlight
    assert list(marks.values())[0].name().lower() == v.PICK_SELECT.lower()  # selection colour
    click(v, (0, 0, 10))  # plain click on the same face keeps one pick
    assert len(v.selection) == 1  # replaced, not added
    click(v, (0, -15, 5), ctrl=True)  # Ctrl: add the front face
    assert len(v.selection) == 2 and {round(topo.faces[s.index].area, 6) for s in v.selection} == {1200.0, 400.0}  # 40x30 and 40x10
    assert "2 picked" in p.pick_status.text()  # summary
    click(v, (0, 0, 10), ctrl=True)  # Ctrl on a picked face removes it
    assert len(v.selection) == 1  # one left
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, QPoint(3, 3))  # empty corner
    assert v.selection == [] and p.pick_status.text() == ""  # cleared


def test_click_on_an_edge_selects_the_edge_and_reports_its_length(plate_view):  # edge pick has priority near its line
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (0, -15, 10))  # middle of the top front edge
    assert len(v.selection) == 1 and v.selection[0].kind == "edge"  # an edge, not the face behind it
    e = p._topos["part"].edges[v.selection[0].index]  # edge facts
    assert e.length == pytest.approx(40.0) and e.type == "line"  # the 40 mm edge
    assert "line" in p.pick_status.text() and "40.000 mm" in p.pick_status.text()  # readout
    click(v, (20, 0, 5))  # the face is hit away from edges
    assert v.selection[0].kind == "face"  # face again


def test_hover_highlights_without_selecting(plate_view):  # hover colour
    p, v = plate_view, plate_view.view  # shortcuts
    for pt in ((0, 0, 10), (1, 1, 10)):  # two moves (hover ignores tiny ones)
        QApplication.sendEvent(v, QMouseEvent(QEvent.MouseMove, QPointF(screen(v, pt)), Qt.NoButton, Qt.NoButton, Qt.NoModifier))  # move with no button
    assert v.hover is not None and v.hover.kind == "face" and v.selection == []  # hovered only
    assert "Hover:" in p.pick_status.text()  # status shows it
    assert list(v._pick_marks().values())[0].name().lower() == v.PICK_HOVER.lower()  # hover colour


def test_hidden_faces_are_not_picked(plate_view):  # painter's order: the near face wins
    v = plate_view.view  # viewport
    v.set_view("Bottom", 0.0, -89.0)  # look from below
    click(v, (0, 0, 0))  # the bottom face is the nearest
    topo = plate_view._topos["part"]  # numbering
    assert topo.faces[v.selection[0].index].normal == pytest.approx((0, 0, -1), abs=1e-9)  # bottom, not the top behind it


def test_fillet_of_two_picked_edges_through_the_ribbon_path(plate_view):  # hand check: 2 * (1 - pi/4) * r^2 * L
    p, v = plate_view, plate_view.view  # shortcuts
    v0 = ftr.volume(p.part_shape)  # 12000
    click(v, (20, -15, 5))  # vertical edge, front right
    click(v, (-20, -15, 5), ctrl=True)  # vertical edge, front left
    assert [s.kind for s in v.selection] == ["edge", "edge"]  # two edges
    dlg = fui.FeatureDialog("fillet", [], [], None, picks=p.pick_counts())  # the dialog offers the picks
    assert dlg.widgets["edges"].currentText() == "picked"  # and uses them by default
    assert p.add_feature("fillet", dlg.values())  # build
    f = p.features[-1]  # the new feature
    assert f.p["edges"] == "picked" and len(f.p["picked"]) == 2  # descriptors stored
    assert v0 - ftr.volume(p.part_shape) == pytest.approx(2 * (1 - math.pi / 4) * 2.0 ** 2 * 10.0, rel=1e-6)  # exact
    saved = json.loads(p._part_file().read_text(encoding="utf-8"))["features"][-1]["p"]  # part.json
    assert saved["edges"] == "picked" and saved["picked"][0]["kind"] == "edge"  # saved


def test_picks_survive_editing_an_earlier_dimension(plate_view):  # robust to topology change
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (20, -15, 5))  # vertical edge
    click(v, (-20, -15, 5), ctrl=True)  # another
    assert p.add_feature("fillet", {"size": 2.0, "edges": "picked"})  # fillet them
    assert p.update_feature(0, {"sketch": "Sketch 1", "depth": 16.0, "z0": 0.0})  # the plate gets taller
    assert ftr.volume(p.part_shape) == pytest.approx(40 * 30 * 16 - 2 * (1 - math.pi / 4) * 4 * 16, rel=1e-6)  # same two edges, now 16 long
    # an edit of the fillet itself keeps its stored picks even when nothing is selected now
    v.clear_selection()  # no selection
    assert p.update_feature(len(p.features) - 1, {"size": 3.0, "edges": "picked"})  # new radius
    assert ftr.volume(p.part_shape) == pytest.approx(40 * 30 * 16 - 2 * (1 - math.pi / 4) * 9 * 16, rel=1e-6)  # r = 3


def test_picked_without_a_selection_is_refused_with_a_message(plate_view):  # friendly
    p = plate_view  # page
    assert not p.add_feature("chamfer", {"size": 1.0, "edges": "picked"})  # nothing selected
    assert any("selected" in m for _lvl, m in p.reports)  # said so
    assert len(p.features) == 1  # history unchanged


def test_shell_and_hole_use_picked_faces(plate_view):  # face picks
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (20, 0, 5))  # the +x side
    assert p.add_feature("shell", {"thickness": 2.0, "open": "picked"})  # open towards +x
    assert ftr.volume(p.part_shape) == pytest.approx(40 * 30 * 10 - 38 * 26 * 6, rel=1e-6)  # walls (x open): 12000 - cavity
    click(v, (0, 0, 10))  # hmm: the top of the shell is still a face
    n = len(p.features)  # before
    assert p.add_feature("hole", {"x": 3.0, "y": 4.0, "d": 4.0, "face": "picked"})  # through hole from the top
    assert len(p.features) == n + 1  # added


def test_hide_and_show_bodies_is_display_only(plate_view):  # hide the part
    p, v = plate_view, plate_view.view  # shortcuts
    vol, n = ftr.volume(p.part_shape), len(v.bodies)  # before
    click(v, (0, 0, 10))  # pick something
    assert p.hide_body("part")  # hide
    assert v._body_hidden(0) and v.selection == []  # picks on it are dropped
    assert v.pick_at(screen(v, (0, 0, 10))) is None  # cannot be picked
    assert ftr.volume(p.part_shape) == vol and len(v.bodies) == n  # the part itself is untouched
    assert json.loads(p.ctx.project.path("cad/hidden.json").read_text(encoding="utf-8"))["hidden"] == ["part"]  # remembered
    p.show_all_bodies()  # back
    assert not v._body_hidden(0) and v.pick_at(screen(v, (0, 0, 10))) is not None  # visible and pickable
    assert not p.hide_body("nothing")  # unknown names are refused


def test_hide_a_component_from_its_tree_row(plate_view):  # assembly
    p, v = plate_view, plate_view.view  # shortcuts
    assert p.add_component("Part (features)", x=0, y=0, z=0)  # one component
    assert p.add_component("Part (features)", x=100, y=0, z=0)  # another
    names = [c.name for c in p.assembly.components]  # their names
    assert set(names) <= set(p.body_keys())  # drawn as bodies
    p.hide_body(names[1])  # hide the second
    assert v._body_hidden(p.body_keys().index(names[1]))  # hidden
    p._refresh_tree()  # tree rows
    texts = []  # every tree row

    def walk(item):  # collect
        texts.append(item.text(0))
        for i in range(item.childCount()):
            walk(item.child(i))
    walk(p.tree.topLevelItem(0))  # from the root
    assert sum("[hidden]" in t for t in texts) == 1  # only the hidden component says so


def test_measure_between_two_picks_matches_hand_values(plate_view):  # measure with picks
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (0, 0, 10))  # top
    click(v, (20, 0, 5), ctrl=True)  # +x side
    m = p.measure_tool()  # ribbon path with two picks
    assert [x.kind for x in m] == ["distance", "angle", "distance"]  # between shapes, between normals, between click points
    assert m[0].value == pytest.approx(0.0, abs=1e-9) and m[1].value == pytest.approx(90.0)  # they touch along an edge; right angle
    assert "Angle: 90.000" in p.pick_status.text()  # in the status bar
    v.set_view("Bottom", 0.0, -89.0)  # look from below
    click(v, (0, 0, 0))  # bottom face
    topo = p._topos["part"]  # numbering
    top = next(f for f in topo.faces if f.normal and f.normal[2] > 0.9)  # top
    from axiom.engines.picking import Pick  # record
    v.set_selection([Pick("part", "face", v.selection[0].index, (0, 0, 0)), Pick("part", "face", top.index, (0, 0, 10))])  # bottom and top
    res = p.measure_picks()  # distance and angle
    assert res[0].value == pytest.approx(10.0) and res[1].value == pytest.approx(180.0)  # thickness; opposite normals
    assert res[-1].value == pytest.approx(10.0)  # click points straight above each other


def test_measure_with_fewer_than_two_picks_falls_back_to_components(plate_view):  # old behaviour kept
    p = plate_view  # page
    assert p.measure_tool() is None  # fewer than two components: the old message
    assert p.measure_picks() == []  # and picks say what to do
    assert any("pick two" in m.lower() for _lvl, m in p.reports)  # message


def test_old_part_json_without_picks_still_loads_and_builds(plate_view):  # backward compatibility
    p = plate_view  # page
    p.add_feature("fillet", {"size": 2.0, "edges": "vertical"})  # rule based
    saved = json.loads(p._part_file().read_text(encoding="utf-8"))  # file
    assert "picked" not in saved["features"][-1]["p"]  # nothing added for rule features
    assert ftr.build([ftr.Feature.from_dict(d) for d in saved["features"]]) is not None  # loads
