"""Checks found by running the CAD workspace on a real Windows screen: every ribbon button is wired, texts are honest, panels scroll instead of squashing, theme arrows exist. Headless."""  # module purpose

import math  # areas

import pytest  # test framework
from PySide6.QtWidgets import QMenu, QPushButton, QScrollArea, QToolButton  # widgets

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.ui import theme  # style sheets
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # main window
from axiom.ui.mesh_refine import refine  # triangle splitting
from axiom.workspaces import cad  # the workspace module


@pytest.fixture  # a CAD page
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "QA project"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # Mechanical CAD
    return win.pages["cad"]  # its page


def test_every_ribbon_method_exists_and_is_callable():  # a typo in the table would be a button that does nothing
    for tab, tools in cad.RIBBON.items():  # each tab
        for label, _icon, method, _note in tools:  # each tool
            if method is not None:  # a working tool
                assert callable(getattr(cad.Workspace, method, None)), f"{tab} / {label}: method {method} is missing"  # wired


def test_ribbon_buttons_have_tooltips_and_planned_ones_say_so(page):  # no silent or mislabelled buttons
    for label, btn in page.all_tool_buttons:  # every button, duplicates included
        assert btn.toolTip().strip(), f"{label}: empty tooltip"  # explained
        if btn.isEnabled():  # works today
            assert "planned" not in btn.text().lower() and "planned" not in btn.toolTip().lower(), f"{label}: enabled but says planned"  # honest
        else:  # not built
            assert "Planned" in btn.text() and btn.toolTip().startswith("Planned"), f"{label}: disabled without the Planned tag"  # honest
        assert int(btn.focusPolicy()) != 0, f"{label}: not reachable with the keyboard"  # Tab key works


def test_view_toolbar_buttons_work_and_are_explained(page):  # section and hide used to be greyed out as planned
    tips = {b.toolTip(): b for b in page.findChildren(QToolButton) if b.toolTip()}  # every button by tip
    for tip in ("Section view (cut the part at a plane)", "Hide and show bodies"):  # the two that were planned
        assert tip in tips and tips[tip].isEnabled(), tip  # now live
    for tip, b in tips.items():  # view toolbar buttons only (task pane tabs of planned panes say so on purpose)
        if b.isEnabled() and tip.endswith(")") and "planned" in tip.lower() and not tip.startswith("Roadmap"):  # "(see Roadmap)" style stale text
            raise AssertionError(tip)  # enabled but says planned


def test_hide_menu_lists_bodies_and_show_all(page):  # the hide button menu is filled when it opens
    menu = QMenu()  # empty menu
    page.view.clear()  # no bodies
    page._fill_hide_menu(menu)  # list them
    assert [a.text() for a in menu.actions()] == ["No bodies yet"]  # honest empty state
    page.view.add_body([((0, 0, 0), (1, 0, 0), (0, 1, 0))], key="part")  # a drawn body
    page._fill_hide_menu(menu)  # now one
    assert any(a.text() == "Hide 'part'" for a in menu.actions())  # can hide it
    page.hide_body("part")  # hide it
    page._fill_hide_menu(menu)  # again
    assert any(a.text() == "Show 'part'" for a in menu.actions()) and any(a.text() == "Show all bodies" for a in menu.actions())  # can bring it back


def test_appearances_pane_is_real_not_planned(page):  # Appearances works today
    pane = page.task_stack.widget(3)  # the Appearances pane
    assert pane.findChild(QPushButton) is not None  # a working button
    assert "planned" not in " ".join(w.text() for w in pane.findChildren(type(page.mass_label))).lower()  # no stale text


def test_tall_panels_scroll_and_ribbon_rows_scroll(page):  # squashed rows and squeezed buttons seen at 900 px high and 1100 px wide
    assert isinstance(page.left_stack.widget(1), QScrollArea)  # properties page
    assert isinstance(page.left_stack.widget(4), QScrollArea)  # sketch page
    for i in range(page.ribbon_pages.count()):  # each ribbon tab
        assert isinstance(page.ribbon_pages.widget(i), cad.RibbonScroll)  # scrolls sideways when narrow


def test_ribbon_buttons_keep_their_full_labels_when_narrow(page, qtbot):  # no "Ex...de" elision
    win = page.window()  # the main window
    win.resize(1100, 800)  # narrow window
    win.show()  # real layout
    qtbot.wait(100)  # layout
    for label, btn in page.all_tool_buttons[:21]:  # the Features row
        assert btn.width() >= btn.sizeHint().width() - 1, f"{label} is squeezed to {btn.width()} px (needs {btn.sizeHint().width()})"  # full text fits


def test_rail_leaves_no_old_buttons_behind(page):  # a stale label painted over the new ones
    rail = page.window().rail  # the strip
    rail.set_active("pcb")  # change workspace
    rail.set_active("cad")  # and back
    shown = [b for b in rail.findChildren(QToolButton) if not b.isHidden()]  # visible buttons
    assert len(shown) == len(rail.buttons)  # only the current ones


@pytest.mark.parametrize("name", ["dark", "light"])  # both themes
def test_stylesheet_draws_spin_and_combo_arrows(name):  # blank buttons were seen on real Qt
    css = theme.stylesheet(name)  # style sheet
    assert "QSpinBox::up-arrow" in css and "QComboBox::down-arrow" in css  # rules exist
    for end in ("up", "down"):  # both arrows
        path = css.split(f"_{end}.png")[0].rsplit("url(", 1)[1] + f"_{end}.png"  # file named in the sheet
        with open(path, "rb") as fh:  # picture
            data = fh.read()  # bytes
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and int.from_bytes(data[16:20], "big") == 9 and int.from_bytes(data[20:24], "big") == 5  # a 9 x 5 PNG
    assert "min-height" in css  # spin boxes cannot be squashed to a sliver


def _area(t) -> float:  # triangle area
    u = [t[1][i] - t[0][i] for i in range(3)]  # edge 1
    v = [t[2][i] - t[0][i] for i in range(3)]  # edge 2
    c = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])  # cross product
    return 0.5 * math.sqrt(sum(x * x for x in c))  # half its length


def test_refine_splits_long_triangles_without_changing_area_or_edges():  # the renderer sorts by triangle centre
    big = ((0.0, 0.0, 0.0), (40.0, 0.0, 0.0), (0.0, 30.0, 0.0))  # right triangle, area 600
    out = refine([big], [(True, False, True)], 8.0)  # split to edges <= 8
    assert sum(_area(t) for _i, t, _f in out) == pytest.approx(600.0, rel=1e-9)  # nothing lost
    assert len(out) > 4 and all(i == 0 for i, _t, _f in out)  # many pieces, all from triangle 0
    for _i, t, _f in out:  # no long edge left
        assert max(math.dist(t[k], t[(k + 1) % 3]) for k in range(3)) <= 8.0 + 1e-9  # short
    short = refine([((0, 0, 0), (1, 0, 0), (0, 1, 0))], None, 8.0)  # already small
    assert len(short) == 1 and short[0][2] is None  # untouched
