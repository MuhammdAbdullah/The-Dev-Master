"""Appearances: colours for the part and for assembly components, saved with the project."""  # module purpose

import json  # saved file

import pytest  # test framework

pytest.importorskip("OCP")  # features need the kernel

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines.sketch import Sketch  # sketches
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # window
from axiom.workspaces import cad_appearance as ca  # module under test


@pytest.fixture  # a CAD page with a 40 x 30 x 10 plate
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    p = win.pages["cad"]  # page
    s = Sketch(name="Sketch 1")  # sketch
    s.add("rect", -20, -15, 40, 30)  # plate
    p.sketches.append(s)  # drawn
    p.reports = []  # captured reports
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    assert p.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})  # the part
    return p  # page


def colours(page):  # colours of the bodies drawn
    return [b[1].name().upper() for b in page.view.bodies]  # hex strings


def test_default_part_is_grey_and_recolouring_changes_the_picture(page):  # part colour
    assert colours(page) == ["#9AA4B1"]  # default grey
    assert page.set_appearance("part", ca.PRESETS["Brass"])  # brass
    assert colours(page) == [ca.PRESETS["Brass"]]  # drawn brass


def test_colour_is_saved_and_loaded(page):  # persistence
    page.set_appearance("part", "#112233")  # custom
    path = page.ctx.project.path(ca.FILE)  # file
    assert json.loads(path.read_text()) == {"part": "#112233"}  # saved
    assert ca.load(path) == {"part": "#112233"}  # read back
    page._init_appearance()  # as a new session does
    assert page.colour_of("part", "x") == "#112233"  # remembered


def test_bad_colours_are_refused_and_reported(page):  # validation
    for bad in ("red", "#12", "#GGGGGG", "123456", ""):  # not #RRGGBB
        assert not page.set_appearance("part", bad), bad  # refused
    assert page.appearance == {} and len(page.reports) == 5  # nothing changed, each reported
    assert colours(page) == ["#9AA4B1"]  # picture unchanged


def test_damaged_file_means_defaults(tmp_path):  # robust loading
    f = tmp_path / "a.json"  # file
    f.write_text("{not json")  # broken
    assert ca.load(f) == {}  # defaults
    f.write_text(json.dumps({"part": "#ABCDEF", "bad": "nope", "list": [1]}))  # one good entry
    assert ca.load(f) == {"part": "#ABCDEF"}  # only the good one
    assert ca.load(tmp_path / "missing.json") == {}  # no file


def test_components_get_their_own_colours_and_reset_goes_back(page):  # assembly
    assert page.add_component("Part (features)") and page.add_component("Part (features)", x=60)  # two components
    default = colours(page)  # cycle colours
    assert len(default) == 2 and default[0] != default[1]  # distinct
    assert page.set_appearance("Part-2", "#00FF00")  # second one green
    assert colours(page) == [default[0], "#00FF00"]  # only it changed
    page.reset_appearance("Part-2")  # back
    assert colours(page) == default  # cycle colour again


def test_display_manager_lists_targets_with_colours(page):  # left tab
    page.set_appearance("part", "#C9363E")  # red
    rows = [page.appearance_list.item(i).text() for i in range(page.appearance_list.count())]  # rows
    assert rows == ["Part  #C9363E"]  # the part and its colour
    page.appearance_list.setCurrentRow(0)  # select it
    page._reset_selected_appearance()  # button
    assert page.appearance_list.item(0).text() == "Part  default" and colours(page) == ["#9AA4B1"]  # reset


def test_dialog_values_follow_target_and_preset(page, qtbot):  # the form
    dlg = ca.AppearanceDialog(page.appearance_targets(), {"part": "#123456"}, page)  # form
    qtbot.addWidget(dlg)  # cleanup
    assert dlg.values() == ("part", "#123456")  # current colour of the part
    dlg.preset.setCurrentText("Copper")  # preset
    assert dlg.values() == ("part", ca.PRESETS["Copper"])  # applied


def test_nothing_to_colour_is_reported(qtbot, tmp_path, monkeypatch):  # empty project
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "s"))  # settings
    win = MainWindow(AppContext(Project.create(tmp_path / "p", "T"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    p = win.pages["cad"]  # page
    p.reports = []  # captured
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture
    if p.appearance_targets():  # a template chassis exists
        pytest.skip("this project already has something to colour")  # not the case to test
    assert not p.appearance_tool() and "nothing to colour" in p.reports[0][1]  # told why
