"""Equations, design tables and the rebuild errors list inside the CAD workspace (headless Qt, hand-calculated volumes)."""  # module purpose

import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from PySide6.QtCore import Qt  # data roles

from axiom.core.project import Project
from axiom.core.settings import ApiKeyStore, Settings
from axiom.engines import features as ftr
from axiom.engines.sketch import Sketch
from axiom.ui.context import AppContext
from axiom.ui.main_window import MainWindow

HOLE = math.pi * 2.0 ** 2 * 10.0  # a 4 mm hole through the 10 mm plate


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):  # plate 40 x 30 x 10 with a 4 mm through hole at the origin
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    p = win.pages["cad"]
    s = Sketch(name="Sketch 1")
    s.add("rect", -20, -15, 40, 30)
    p.sketches.append(s)
    p.reports = []
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))
    assert p.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})
    assert p.add_feature("hole", {"x": 0, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})
    return p


def vol(p):
    return ftr.volume(p.part_shape)


def test_variable_drives_sketch_width_and_depth(page):  # width = 40 -> 60 changes the plate, the stored feature keeps its own numbers
    name = page.features[0].name
    assert page.set_variable("width", "40")
    assert page.set_variable("thick", "width / 4")
    assert page.add_link(name, "sketch.e1.c", "width")
    assert page.add_link(name, "depth", "thick")
    assert vol(page) == pytest.approx(40 * 30 * 10 - HOLE, rel=1e-6)  # 40 x 30 x (40/4)
    assert page.set_variable("width", "80")
    assert vol(page) == pytest.approx(80 * 30 * 20 - math.pi * 4 * 20, rel=1e-6)  # 80 x 30 x 20, the through hole is now 20 long
    assert page.features[0].p["depth"] == 10.0  # stored feature untouched
    assert (page.ctx.project.path("cad/equations.json")).exists()  # saved


def test_bad_variable_is_refused_and_part_unchanged(page):  # cycle, undefined name, link that cannot build
    name = page.features[0].name
    assert page.set_variable("a", "5")
    before = vol(page)
    assert not page.set_variable("a", "a + 1")  # self reference
    assert any("Circular reference" in m for _l, m in page.reports)
    assert not page.set_variable("b", "nothere * 2")
    assert not page.add_link(name, "depth", "a - 5")  # depth 0 does not build: Extrude depth must be greater than zero
    assert any("greater than zero" in m for _l, m in page.reports)
    assert vol(page) == pytest.approx(before) and [v.name for v in page.equations.variables] == ["a"] and page.equations.links == []


def test_variable_in_use_cannot_be_deleted(page):
    assert page.set_variable("w", "40") and page.add_link(page.features[0].name, "sketch.e1.c", "w")
    assert not page.delete_variable("w")
    assert any("used by" in m for _l, m in page.reports)
    assert page.remove_link(page.features[0].name, "sketch.e1.c") and page.delete_variable("w")


def test_design_table_configurations_rebuild_with_their_variables(page):  # Wide = 80 wide, Thin = 40 x 30 x 4
    name = page.features[0].name
    assert page.set_variable("width", "40") and page.set_variable("thick", "10")
    assert page.add_link(name, "sketch.e1.c", "width") and page.add_link(name, "depth", "thick")
    assert page.import_design_table("configuration,width,thick\nWide,80,\nThin,,4\n")
    assert page.configset.names() == ["Default", "Wide", "Thin"]
    assert page.configuration_volume("Wide") == pytest.approx(80 * 30 * 10 - HOLE, rel=1e-6)
    assert page.configuration_volume("Thin") == pytest.approx(40 * 30 * 4 - math.pi * 4 * 4, rel=1e-6)
    assert page.set_active_configuration("Thin")
    assert vol(page) == pytest.approx(40 * 30 * 4 - math.pi * 4 * 4, rel=1e-6)
    assert page.variable_values() == {"width": 40.0, "thick": 4.0}
    assert page.set_active_configuration("Default")
    assert vol(page) == pytest.approx(40 * 30 * 10 - HOLE, rel=1e-6)
    assert not page.import_design_table("configuration,width\nBad,2 zz\n")  # nothing changes
    assert page.configset.names() == ["Default", "Wide", "Thin"]


def test_rebuild_errors_list_names_feature_and_keeps_part_before_it(page):  # break the hole: the plate stays, the error is clickable
    assert page.add_feature("hole", {"x": 10, "y": 5, "d": 2, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})
    bad, after = page.features[1], page.features[2]
    bad.p["d"] = -1.0  # a diameter that cannot build
    assert not page._rebuild_part()
    assert [(i, n) for i, n, _r in page.build_errors] == [(1, bad.name)]
    assert "greater than zero" in page.build_errors[0][2]
    assert page.build_not_built == []  # the later hole does not use the failed one, so it is still built
    assert vol(page) == pytest.approx(40 * 30 * 10 - math.pi * 1.0 * 10, rel=1e-9)  # the plate with the later 2 mm hole (r = 1, through 10 mm)
    lst = page.rebuild_errors_list
    assert lst.count() == 1 and lst.item(0).text().startswith(f"Error in {bad.name}")
    assert page.rebuild_errors_title.text().startswith("Rebuild errors (1)")
    assert not page.rebuild_errors_box.isHidden()
    row = page.go_to_feature(lst.item(0).data(Qt.UserRole))  # click: go to feature
    assert row is not None and page.tree.currentItem() is row and row.data(0, Qt.UserRole) == 1 and row.text(0).endswith("[error]")
    bad.p["d"] = 4.0  # fixed
    assert page._rebuild_part() and page.build_errors == [] and page.rebuild_errors_box.isHidden()
    assert vol(page) == pytest.approx(40 * 30 * 10 - HOLE - math.pi * 1.0 * 10, rel=1e-6)


def test_picks_stored_by_the_workspace_carry_names(page):  # a pick made in the viewport survives a width change that moves the edge
    from axiom.engines import picking as pk
    name = page.features[0].name
    topo = page._topos["part"]
    edge = next(e for e in topo.edges if e.direction and abs(abs(e.direction[2]) - 1) < 1e-9 and e.centre[0] > 19 and e.centre[1] > 14)  # far vertical corner edge
    desc = topo.descriptor("edge", edge.index)
    assert desc.get("name")
    assert page.set_variable("width", "40") and page.add_link(name, "sketch.e1.c", "width")
    assert page.add_feature("fillet", {"edges": "picked", "picked": [desc], "size": 2.0})
    assert page.set_variable("width", "100")  # corner edge moves 60 mm
    quarter = 1 - math.pi / 4
    assert vol(page) == pytest.approx(100 * 30 * 10 - HOLE - quarter * 4 * 10, rel=1e-6)
    assert page.build_errors == []


def test_fx_button_links_a_depth_field_to_an_expression_and_a_variable_change_rebuilds(page, monkeypatch):  # typing width/2 in the depth field of the extrude
    from axiom.workspaces import cad_features_ui as fui
    assert page.set_variable("width", "40")
    shown = {}

    def fake_exec(self):  # the user presses fx on Depth and types width/2
        assert "fxbtn_depth" in {w.objectName() for w in self.findChildren(type(self.fx["depth"]["button"]))}  # the button exists next to the number
        self.set_expression("depth", "width/2")
        shown["label"] = self.fx["depth"]["result"].text()
        shown["values"] = self.values()
        return True
    monkeypatch.setattr(fui.FeatureDialog, "exec", fake_exec)
    assert page.edit_feature(0)
    assert shown["label"] == "= 20 mm" and shown["values"]["depth"] == pytest.approx(20.0)  # the dialog shows the evaluated value
    assert [(ln.feature, ln.param, ln.expr) for ln in page.equations.links] == [(page.features[0].name, "depth", "width/2")]  # the link exists
    assert vol(page) == pytest.approx(40 * 30 * 20 - math.pi * 2.0 ** 2 * 20.0, rel=1e-6)  # 40 x 30 x 20 minus the 4 mm hole through 20 mm
    assert page.set_variable("width", "60")  # change the variable
    assert vol(page) == pytest.approx(40 * 30 * 30 - math.pi * 2.0 ** 2 * 30.0, rel=1e-6)  # depth is now 30
    # editing again and switching fx off removes the link and keeps the typed number
    monkeypatch.setattr(fui.FeatureDialog, "exec", lambda self: self.fx["depth"]["button"].setChecked(False) or True)
    assert page.edit_feature(0)
    assert page.equations.links == [] and vol(page) == pytest.approx(40 * 30 * 30 - math.pi * 2.0 ** 2 * 30.0, rel=1e-6)


def test_fx_field_refuses_wrong_units_and_unknown_names(page, monkeypatch):  # an angle in a depth field, an unknown variable
    from axiom.workspaces import cad_features_ui as fui
    dlg = fui.FeatureDialog("extrude", ["Sketch 1"], [], page, eqs=page.equations)
    dlg.set_expression("depth", "30 deg")
    assert "needs a length" in dlg.fx_errors["depth"] and not dlg.buttons.button(fui.QDialogButtonBox.Ok).isEnabled()
    dlg.set_expression("depth", "nope * 2")
    assert "'nope' is not defined" in dlg.fx_errors["depth"]
    dlg.set_expression("depth", "2 in")
    assert dlg.fx_errors == {} and dlg.values()["depth"] == pytest.approx(50.8) and dlg.buttons.button(fui.QDialogButtonBox.Ok).isEnabled()  # 2 in = 50.8 mm


def test_sketch_dimension_fx_links_the_size_to_a_variable(page):  # circle diameter = width / 4, boss on top of the plate
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view
    v.set_tool("circle")
    v.click_mm(0, 0)
    circ = v.click_mm(5, 0)  # radius 5
    assert circ is not None and circ.kind == "circle"
    name = v.sketch.name
    assert page.add_feature("extrude", {"sketch": name, "depth": 5.0, "z0": 10.0})  # boss 5 mm tall on the 10 mm plate
    boss = page.features[-1].name
    assert page.set_variable("width", "40")
    page.dim_fx.setText("width/4")  # diameter = 10
    v.selected = circ
    page.apply_dimension()
    plate = 40 * 30 * 10 - HOLE
    assert vol(page) == pytest.approx(plate + math.pi * 5.0 ** 2 * 5.0, rel=1e-6)  # r = 5, 5 mm tall
    links = [(ln.feature, ln.param, ln.expr) for ln in page.equations.links]
    assert len(links) == 1 and links[0][0] == boss and links[0][1].startswith("sketch.r") and links[0][2] == "width/4"
    assert page.set_variable("width", "80")  # diameter 20, radius 10
    assert vol(page) == pytest.approx(plate + math.pi * 10.0 ** 2 * 5.0, rel=1e-6)
    page.dim_fx.setText("2 deg")  # a wrong unit is refused and nothing changes
    page.apply_dimension()
    assert any("Dimension fx" in m for _l, m in page.reports) and vol(page) == pytest.approx(plate + math.pi * 10.0 ** 2 * 5.0, rel=1e-6)
