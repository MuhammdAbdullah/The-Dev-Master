"""Mechanical CAD workspace: the Surfaces ribbon tab, translucent surface bodies and the curvature / zebra display, end to end, headless (offscreen Qt, never on a real screen)."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # the surface engine needs the OpenCASCADE wheel

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import features as ftr  # engine
from axiom.engines import surfaces as srf  # surface engine
from axiom.engines.sketch import Sketch  # sketches
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # main window
from axiom.workspaces import cad_features_ui as fui  # dialogs


@pytest.fixture  # a CAD page with a rectangle sketch, a circle sketch and a line sketch
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog on close
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # Mechanical CAD
    p = win.pages["cad"]  # its page
    for name, kind, args in (("Sketch 1", "rect", (0, 0, 10, 10)), ("Sketch 2", "circle", (0, 0, 5)), ("Sketch 3", "line", (0, 0, 10, 0))):  # three sketches
        s = Sketch(name=name)  # new
        s.add(kind, *args)  # entity
        p.sketches.append(s)  # drawn
    p.reports = []  # what the page reported
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))  # capture Problems entries
    return p  # the page


def test_surface_ribbon_buttons_work_and_planned_ones_stay_planned(page):
    for name in ("Extruded surface", "Revolved surface", "Swept surface", "Lofted surface", "Boundary surface", "Ruled surface", "Planar surface", "Offset surface", "Knit", "Trim surface", "Extend surface", "Fill surface", "Delete face", "Thicken", "Curvature", "Zebra stripes"):
        assert page.tool_buttons[name].isEnabled(), name  # works
    assert not page.tool_buttons["Move face"].isEnabled()  # direct editing is still planned


def test_extruded_surface_is_translucent_and_has_no_volume(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})
    solids, surfaces = srf.split_bodies(page.part_shape)
    assert not solids and len(surfaces) == 1
    assert srf.area(surfaces[0]) == pytest.approx(2 * math.pi * 5 * 20, rel=1e-9)  # cylinder wall
    assert [k for k in page.view.body_keys] == ["surface 1"]
    assert page.view.body_style[0][0] < 255  # drawn see-through
    assert "Surface bodies: 1" in page.part_label.text() and "no volume" in page.part_label.text()
    assert page.tree.topLevelItemCount() > 0
    rows = []
    def walk(item):
        rows.append(item.text(0))
        for i in range(item.childCount()):
            walk(item.child(i))
    for i in range(page.tree.topLevelItemCount()):
        walk(page.tree.topLevelItem(i))
    assert any(r.startswith("Extruded surface 1 (20 mm)") for r in rows), rows  # tree shows the key number


def test_knit_to_solid_then_mass_from_the_solid(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})
    assert page.add_feature("surf_planar", {"sketch": "Sketch 2", "z0": 0.0})
    assert page.add_feature("surf_planar", {"sketch": "Sketch 2", "z0": 20.0})
    assert page.add_feature("surf_knit", {"sources": "(all)", "tolerance": 0.01, "solid": "yes"})
    solids, surfaces = srf.split_bodies(page.part_shape)
    assert len(solids) == 1 and not surfaces
    assert ftr.volume(page.part_shape) == pytest.approx(math.pi * 25 * 20, rel=1e-9)  # pi r^2 h
    assert "Part (features): volume 1.57 cm" in page.part_label.text()  # 1570.8 mm3
    assert [k for k in page.view.body_keys] == ["part"]  # now an ordinary solid


def test_thicken_and_the_failure_messages(page):
    assert page.add_feature("surf_planar", {"sketch": "Sketch 1", "z0": 0.0})
    assert page.add_feature("surf_thicken", {"source": "Planar surface 1", "thickness": 3.0, "side": "outward"})
    assert ftr.volume(page.part_shape) == pytest.approx(10 * 10 * 3, rel=1e-9)
    assert not page.add_feature("surf_offset", {"source": "Nothing", "distance": 1.0})  # unknown surface
    assert page.reports and "not found" in page.reports[-1][1]
    assert not page.add_feature("surf_knit", {"sources": "Ghost", "tolerance": 0.01, "solid": "no"})


def test_start_surface_asks_and_guards(page, monkeypatch):
    asked = []
    monkeypatch.setattr(page, "_ask_params", lambda tool: asked.append(tool) or {"sketch": "Sketch 2", "depth": 5.0, "z0": 0.0})
    page.tool_buttons["Extruded surface"].click()
    assert asked == ["surf_extrude"] and len(page.features) == 1
    page.features.clear()  # a part without surfaces
    page.reports.clear()
    assert not page.surf_knit() and "make surfaces first" in page.reports[-1][1]
    assert not page.surf_offset() and "make a surface first" in page.reports[-1][1]


def test_dialog_lists_earlier_surfaces_and_edit_changes_the_number(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})
    choices = page.surface_choices()
    assert choices["@surface"] == ["Extruded surface 1"] and choices["@body"] == ["Extruded surface 1", srf.SOLID]
    dlg = fui.FeatureDialog("surf_offset", [s.name for s in page.sketches], [], None, extra=choices)  # the dialog the Offset button opens
    assert dlg.widgets["source"].itemText(0) == "Extruded surface 1"
    knit_dlg = fui.FeatureDialog("surf_knit", [], [], None, extra=choices)  # a text field and a choice
    assert knit_dlg.values()["sources"] == "(all)" and knit_dlg.values()["solid"] == "no"
    assert page.update_feature(0, {"sketch": "Sketch 2", "depth": 30.0, "z0": 0.0})  # same path as double-click edit
    assert srf.area(srf.split_bodies(page.part_shape)[1][0]) == pytest.approx(2 * math.pi * 5 * 30, rel=1e-9)


def test_surface_features_save_and_reload(page, qtbot):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})
    assert page.add_feature("surf_trim", {"source": "Extruded surface 1", "by": "z plane", "at": 8.0, "keep": "above", "tool": ""})
    saved = ftr.load_features(page._part_file())
    assert [f.kind for f in saved] == ["surf_extrude", "surf_trim"]
    shape = ftr.build(saved)
    assert srf.area(shape) == pytest.approx(2 * math.pi * 5 * 12, rel=1e-9)  # from z = 8 to 20
    assert page.set_suppressed(1, True) and srf.area(page.part_shape) == pytest.approx(2 * math.pi * 5 * 20, rel=1e-9)  # suppressing the trim restores the wall


def test_curvature_display_colours_a_cylinder_and_zebra_toggles(page):
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 10.0, "z0": 0.0})  # solid cylinder, r = 5
    assert not page.set_analysis("banana") and page.analysis_mode == "off"
    assert page.set_analysis("max")
    assert page.view.body_keys == ["analysis"] and page.view.body_style[0][1]  # one body with per-triangle colours
    assert page.analysis_scale == pytest.approx(0.2, rel=1e-6)  # 1/r: top of the scale
    assert "red 0.2" in page.view.hint and "convex positive" in page.view.hint
    page.zebra_tool()
    assert page.analysis_mode == "zebra" and "Zebra" in page.view.hint
    page.zebra_tool()
    assert page.analysis_mode == "off" and page.view.body_keys == ["part"] and "Drag to orbit" in page.view.hint  # back to the plain solid


def test_curvature_without_a_part_is_refused(page):
    assert not page.set_analysis("mean") and "build a part" in page.reports[-1][1]
