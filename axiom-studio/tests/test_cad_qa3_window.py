"""Second QA pass, window level: menus, dialogs and keyboard, the Drawing ribbon tools, Documents and the sheet layout. Headless."""  # module purpose

import math  # hand calculations

import pytest  # test framework
from PySide6.QtCore import QPoint, Qt  # geometry and keys
from PySide6.QtTest import QTest  # synthetic mouse and keys
from PySide6.QtWidgets import QApplication, QWidget  # event loop and widgets

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines.sketch import Sketch  # sketches
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # main window


def build_window(qtbot, tmp_path, monkeypatch, part: bool):  # a MainWindow on the CAD page, optionally with a 40 x 30 x 10 plate with a hole
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "QA3 project"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # Mechanical CAD
    page = win.pages["cad"]  # its page
    if part:  # plate with a hole
        pytest.importorskip("OCP")  # needs the OpenCASCADE wheel
        s = Sketch(name="Sketch 1")  # outline
        s.add("rect", -20, -15, 40, 30)  # 40 x 30
        page.sketches.append(s)  # drawn
        assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})  # plate
        assert page.add_feature("hole", {"x": 10, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})  # hole
    return win, page  # both


def test_relations_menu_does_not_block_and_can_be_driven(qtbot, tmp_path, monkeypatch):  # QMenu.exec held the event loop, so scripts and tests hung on the Relations button
    win, page = build_window(qtbot, tmp_path, monkeypatch, False)  # window
    win.show()  # real widgets
    page.tool_relation()  # returns at once (a blocking exec would hang this test)
    menu = page.relation_menu()  # the same menu object
    assert menu.isVisible()  # it is up
    names = [a.text() for a in menu.actions()]  # entries
    assert names[:3] == ["Horizontal", "Vertical", "Coincident"] and len(names) == 8  # the solver's eight relations
    menu.actions()[1].trigger()  # choose Vertical like a click would
    assert page.sketch_view.tool == "rel_vertical"  # the sketch tool is armed
    menu.close()  # done


def test_sketch_canvas_real_mouse_draws_a_snapped_closed_loop(qtbot, tmp_path, monkeypatch):  # QTest clicks on the canvas: grid snap, then snap to the first end point
    win, page = build_window(qtbot, tmp_path, monkeypatch, False)  # window
    win.show()  # real widgets
    page.tool_line()  # line tool opens the sketch
    sv = page.sketch_view  # canvas
    qtbot.waitExposed(sv)  # it is on screen

    def pos(x, y):  # pixel of a point in mm
        p = sv.to_screen(x, y)  # screen position
        return QPoint(round(p.x()), round(p.y()))  # integer pixel

    for x, y in [(-10, -5), (10, -5), (10, 8), (-10, 8), (-10, -5)]:  # a rectangle with five clicks, the last on the first point
        QTest.mouseMove(sv, pos(x, y) + QPoint(1, 0))  # hover one pixel to the side (inside the 1 mm grid cell)
        QTest.mouseClick(sv, Qt.LeftButton, Qt.NoModifier, pos(x, y) + QPoint(1, 0))  # click
    lines = [(e.a, e.b, e.c, e.d) for e in sv.sketch.entities if e.kind == "line"]  # drawn lines
    assert lines == [(-10, -5, 10, -5), (10, -5, 10, 8), (10, 8, -10, 8), (-10, 8, -10, -5)]  # exact grid points: 20 x 13 mm
    QTest.mouseClick(sv, Qt.RightButton, Qt.NoModifier, QPoint(5, 5))  # right click ends the chain
    assert sv._start is None  # nothing pending


def test_drawing_tools_show_the_sheet_and_set_a_status_line(qtbot, tmp_path, monkeypatch):  # the Drawing ribbon tools used to save options and show nothing
    win, page = build_window(qtbot, tmp_path, monkeypatch, True)  # window with a part
    win.show()  # real widgets
    page._ask_text = lambda title, prompt, default: "z, 5"  # the prompt answer
    assert page.drawing_section_tool()  # ribbon Drawing > Section
    assert "section view at z = 5" in page.status.text()  # status line on the CAD page says what happened
    docs = win.pages["docs"]  # Documents page, created by the switch
    assert win.nav.current.workspace == "docs"  # we are looking at it
    assert docs.sheet_pick.currentText() == "CAD part (exact geometry)" and docs.tabs.currentIndex() == 2  # the CAD sheet on the Drawings tab
    assert any(e[0] == "text" and "SECTION A-A" in str(e[3]) for e in docs.current_sheet.entities)  # and it contains the section view just asked for
    win.open_workspace("cad")  # back
    page._ask_text = lambda title, prompt, default: "ANSI B"  # sheet format answer
    assert page.drawing_ansi_tool()  # ribbon Drawing > Sheet format
    assert (docs.current_sheet.width, docs.current_sheet.height) == (431.8, 279.4)  # the sheet is now ANSI B


def test_drawing_tool_without_a_part_says_so_instead_of_switching(qtbot, tmp_path, monkeypatch):  # nothing to draw yet: say it, keep the option
    win, page = build_window(qtbot, tmp_path, monkeypatch, False)  # window without a part
    reports = []  # what was reported
    page.ctx.report = lambda level, msg, ws="": reports.append(msg)  # capture
    page._ask_text = lambda title, prompt, default: "z, 5"  # answer
    assert page.drawing_section_tool()  # option saved
    assert win.nav.current.workspace == "cad"  # stayed on the CAD page
    assert reports and "build a CAD feature part" in reports[-1]  # told why
    assert "build a feature part" in page.status.text()  # status line too


def test_documents_list_has_tooltips_room_and_a_current_footnote(qtbot, tmp_path, monkeypatch):  # names were elided and the footnote named a tool the drawings no longer need
    win, page = build_window(qtbot, tmp_path, monkeypatch, False)  # window
    win.open_workspace("docs")  # Documents
    docs = win.pages["docs"]  # page
    assert "TechDraw" not in docs.limits.text()  # stale text gone
    assert "hidden-line projection" in docs.limits.text()  # says what the CAD sheet does
    assert docs.tree.minimumWidth() >= 300  # room for "Fabrication pack (Gerber X2 + drill): not made"
    for i in range(docs.tree.topLevelItemCount()):  # every output row
        item = docs.tree.topLevelItem(i)  # row
        title = item.text(0).split(":")[0][2:]  # name without the state mark
        assert item.toolTip(0).startswith(title), item.text(0)  # tooltip carries the full name


def test_gdt_frames_stay_clear_of_the_detail_view(tmp_path):  # on ANSI A the frame stack was drawn over the detail circle
    pytest.importorskip("OCP")  # needs the OpenCASCADE wheel
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # a plain block
    from OCP.gp import gp_Pnt  # corner
    from axiom.engines import drawing_views as dv  # drawing builder
    box = BRepPrimAPI_MakeBox(gp_Pnt(-20, -15, 0), 40, 30, 10).Shape()  # 40 x 30 x 10 plate
    frames = [{"symbol": "position", "tolerance": 0.1, "datums": ["A", "B"], "diameter": True}, {"symbol": "flatness", "tolerance": 0.05}]  # two frames
    sheet = dv.build_drawing("QA3", "CAD part", box, "MFG-001", "ANSI A", None, [{"axis": "z", "at": 5.0}], [{"view": "Front", "u": 10.0, "v": 0.0, "radius": 6.0, "zoom": 4.0}], frames, None, True)  # sheet
    tag = next(e for e in sheet.entities if e[0] == "text" and e[3] == "GD&T (annotation only)")  # the caption above the stack
    x0, y0 = tag[1], tag[2] - 2 * 10.0  # lower-left of the stack (two frames, 10 mm pitch)
    x1, y1 = x0 + 68.0, tag[2]  # upper-right of the block that was reserved
    big = [e for e in sheet.entities if e[0] == "circle" and e[3] >= 15]  # the detail boundary
    assert big, "no detail circle on the sheet"  # it is there
    for _k, cx, cy, r in big:  # every big circle
        nx, ny = min(max(cx, x0), x1), min(max(cy, y0), y1)  # nearest point of the block to the centre
        assert math.hypot(cx - nx, cy - ny) > r, "frames overlap the detail circle"  # clear
    assert x0 >= 12.7 and x1 <= sheet.width - 12.7 and y1 <= sheet.height - 12.7  # inside the border


def test_free_spot_hand_case():  # blocks and rectangles worked by hand
    from axiom.engines import drawing_views as dv  # drawing builder
    from axiom.engines.manufacturing import Sheet  # sheet
    sheet = Sheet("t", "n", 100.0, 100.0)  # 100 x 100 sheet
    assert dv.free_spot(sheet, [(0, 0, 30, 30)], (35, 35), 20, 10, 10, 20) == (35, 35)  # preferred spot free: unchanged
    x, y = dv.free_spot(sheet, [(40, 20, 50, 50)], (50, 40), 20, 10, 10, 20)  # blocked: moves
    assert (x, y) != (50, 40) and (x + 20 <= 40 or y >= 70)  # clear of the rectangle (left of it or above it)


def test_reference_dialog_shows_only_the_inputs_of_the_method(qtbot):  # the form was 600 px tall for every method
    from axiom.workspaces.cad_refplanes import RefDialog  # dialog
    d = RefDialog("plane", ["Top plane", "Front plane"])  # plane dialog
    qtbot.addWidget(d)  # cleanup
    d.show()  # real widgets
    assert d.val.isVisible() and d.base.isVisible() and not d.about.isVisible() and not d.nums[0].isVisible()  # offset: base plane and distance only
    d.how.setCurrentText("Through three points")  # three points
    assert not d.base.isVisible() and all(b.isVisible() for b in d.nums)  # nine coordinates
    assert d.sizeHint().height() <= 520  # fits a 768 px screen at 125 percent
    d.how.setCurrentText("On a face of the part")  # face rule
    assert d.rule.isVisible() and not d.nums[0].isVisible()  # only the rule
    p = RefDialog("axis", ["Top plane"])  # axis dialog
    qtbot.addWidget(p)  # cleanup
    p.show()  # real widgets
    assert sum(b.isVisible() for b in p.nums) == 6  # two points


def all_dialogs():  # every CAD dialog, built with sample data: (name, factory)
    from axiom.workspaces import cad_appearance as ap, cad_features_ui as fui, cad_refplanes as rp, cad_sheetmetal as sm  # dialog modules
    out = [(f"feature:{t}", lambda t=t: fui.FeatureDialog(t, ["Sketch 1", "Sketch 2"], ["Hole 1"])) for t in fui.SPECS]  # feature dialogs
    out += [("section", lambda: fui.SectionDialog({"x": (-20, 20), "y": (-15, 15), "z": (0, 10)}))]  # section
    out += [(f"ref:{i}", lambda i=i: rp.RefDialog(i, ["Top plane", "Front plane"])) for i in ("plane", "axis", "point")]  # references
    out += [("appearance", lambda: ap.AppearanceDialog({"Body": "body"}, {"body": "#aabbcc"}))]  # colours
    out += [(f"sheetmetal:{t}", lambda t=t: sm.SMDialog(t, ["Sketch 1"])) for t in sm.SM_SPECS]  # sheet metal
    return out  # list


@pytest.mark.parametrize("name,make", all_dialogs(), ids=[n for n, _m in all_dialogs()])
def test_dialog_keyboard_enter_accepts_escape_cancels_tab_goes_down_the_form(qtbot, name, make):  # keyboard use of every CAD dialog
    d = make()  # dialog
    qtbot.addWidget(d)  # cleanup
    d.show()  # real widgets
    qtbot.waitExposed(d)  # on screen
    d.activateWindow()  # focus goes to the first input once the window is active
    qtbot.waitUntil(lambda: d.focusWidget() is not None, timeout=2000)  # wait for it
    first = d.focusWidget()  # where the cursor starts (the dialog's own focus child: no window activation needed offscreen)
    assert first is not None and d.isAncestorOf(first), "no input has the focus when the dialog opens"  # keyboard user can type at once
    seen, ys = [first], [first.mapTo(d, QPoint(0, 0)).y()]  # tab order so far
    for _ in range(40):  # walk the chain once round
        QTest.keyClick(d, Qt.Key_Tab)  # next
        w = d.focusWidget()  # now
        if w is None or w is first:  # round again
            break  # done
        seen.append(w)  # keep
        ys.append(w.mapTo(d, QPoint(0, 0)).y())  # its height
    assert all(a <= b + 2 for a, b in zip(ys, ys[1:])), f"{name}: Tab jumps back up the form {ys}"  # top to bottom
    inputs = [w for w in d.findChildren(QWidget) if w.isVisible() and w.isEnabled() and w.focusPolicy() & Qt.TabFocus and not w.objectName().startswith("qt_")]  # focusable widgets
    assert all(w in seen or w.parent() in seen for w in inputs), f"{name}: a widget cannot be reached with Tab"  # nothing skipped
    QTest.keyClick(d, Qt.Key_Return)  # Enter
    assert d.result() == 1 and not d.isVisible(), f"{name}: Enter does not accept"  # OK
    e = make()  # again
    qtbot.addWidget(e)  # cleanup
    e.show()  # visible
    QTest.keyClick(e, Qt.Key_Escape)  # Escape
    assert not e.isVisible() and e.result() == 0, f"{name}: Escape does not cancel"  # cancelled
