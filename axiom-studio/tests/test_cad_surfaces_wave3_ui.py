"""Surfaces, wave 3, in the CAD workspace: clicked surface faces drive Delete face and Trim (headless, offscreen Qt, never seen on a real screen)."""  # module purpose

import math

import pytest

pytest.importorskip("OCP")  # the surface engine needs the OpenCASCADE wheel

from axiom.core.project import Project  # noqa: E402
from axiom.core.settings import ApiKeyStore, Settings  # noqa: E402
from axiom.engines import surfaces as srf  # noqa: E402
from axiom.engines.picking import Pick  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402
from axiom.ui.context import AppContext  # noqa: E402
from axiom.ui.main_window import MainWindow  # noqa: E402
from axiom.workspaces import cad_features_ui as fui  # noqa: E402


@pytest.fixture  # a CAD page with a square sketch, a circle sketch and a large square sketch
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))
    win = MainWindow(ctx)
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    p = win.pages["cad"]
    for name, kind, args in (("Sketch 1", "rect", (0, 0, 10, 10)), ("Sketch 2", "circle", (0, 0, 5)), ("Sketch 3", "rect", (-20, -20, 40, 40))):
        s = Sketch(name=name)
        s.add(kind, *args)
        p.sketches.append(s)
    p.reports = []
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))
    return p


def click_face(page, key: str, area: float) -> None:  # select the face of a drawn body whose area matches (what a click in the 3D view does)
    topo = page._topos[key]
    idx = [f.index for f in topo.faces if abs(f.area - area) < 1e-6][0]
    page.view.selection = [Pick(key, "face", idx, None)]


def test_delete_face_by_clicking_a_surface_face(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})  # four walls, 10 x 20 = 200 each
    assert page.surface_choices()["@bodyopt"][0] == "(none)"
    assert len(page._topos["surface 1"].faces) == 4 and page._surface_names == {"surface 1": "Extruded surface 1"}
    page.view.selection = [Pick("surface 1", "face", 2, None)]  # click the third wall
    assert page.pick_counts()["sface"] == 1
    desc = page.picked_descriptors("sface")[0]
    assert desc["body"] == "Extruded surface 1"
    assert page.add_feature("surf_delete", {"source": "Extruded surface 1", "faces_from": "picked", "faces": "top", "fill": "no", "continuity": "G0"})
    body = srf.split_bodies(page.part_shape)[1][0]
    assert srf.area(body) == pytest.approx(3 * 200.0, rel=1e-9)  # three walls left
    stored = page.features[-1].p["picked"]
    assert stored[0]["body"] == "Extruded surface 1"  # the click is stored with its body so a rebuild finds the same wall


def test_delete_picked_without_a_click_is_refused_with_a_message(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})
    page.view.selection = []
    assert not page.add_feature("surf_delete", {"source": "Extruded surface 1", "faces_from": "picked", "faces": "top", "fill": "no", "continuity": "G0"})
    assert "no faces are selected" in page.reports[-1][1]


def test_clicked_surface_face_is_the_trim_tool(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 2", "depth": 20.0, "z0": 0.0})  # tube r = 5, 20 long
    assert page.add_feature("surf_planar", {"sketch": "Sketch 3", "z0": 8.0})  # 40 x 40 plane at z = 8 cuts it
    click_face(page, "surface 2", 1600.0)  # click the plane
    assert page.add_feature("surf_trim", {"source": "Extruded surface 1", "by": "picked", "keep": "above", "tool": ""})
    surfaces = srf.split_bodies(page.part_shape)[1]
    assert len(surfaces) == 2  # the trimmed tube and the plane that cut it
    assert sorted(round(srf.area(s), 3) for s in surfaces) == [round(2 * math.pi * 5 * 12, 3), 1600.0]  # wall from z = 8 to 20
    assert page.features[-1].p["picked"][0]["body"] == "Planar surface 1"


def test_trim_with_a_face_of_the_same_body_is_refused(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})
    page.view.selection = [Pick("surface 1", "face", 0, None)]
    assert not page.add_feature("surf_trim", {"source": "Extruded surface 1", "by": "picked", "keep": "above", "tool": ""})
    assert "another body" in page.reports[-1][1]


def test_dialog_offers_picked_only_when_faces_are_selected(page):
    assert page.add_feature("surf_extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})
    dlg = fui.FeatureDialog("surf_delete", [], [], None, extra=page.surface_choices(), picks={"sface": 0})
    assert [dlg.widgets["faces_from"].itemText(i) for i in range(dlg.widgets["faces_from"].count())] == ["list"]
    dlg = fui.FeatureDialog("surf_delete", [], [], None, extra=page.surface_choices(), picks={"sface": 1})
    assert dlg.widgets["faces_from"].currentText() == "picked"


def test_curvature_comb_legend_and_draft_in_the_viewport(page):
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 10.0, "z0": 0.0})  # solid cylinder r = 5, h = 10
    assert page.view.overlay_lines == [] and page.view.legend == []
    assert page.set_comb(True)
    lengths = [math.dist(*pts) for pts, colour in page.view.overlay_lines if len(pts) == 2]  # the teeth
    assert lengths and max(lengths) == pytest.approx(0.12 * 10.0, rel=2e-2)  # automatic scale: longest tooth is 12 % of the 10 mm part (circle k = 1/5); the box of a meshed part is a little loose
    assert page.view.body_keys == ["part"]  # the solid is still drawn and pickable
    assert page.set_comb(False) and page.view.overlay_lines == []
    assert page.set_analysis("gaussian")
    assert len(page.view.legend) == 7 and page.view.legend[0][0].endswith("most negative") and "Magenta" in page.view.hint
    assert page.set_analysis("draft")
    assert [c for _l, c in page.view.legend] == ["#D72828", "#3CBE50", "#2F6FE0"] and "Draft analysis" in page.view.hint
    assert page.draft_tool() and page.analysis_mode == "off" and page.view.legend == []  # the tool toggles


def test_curvature_comb_and_draft_buttons_are_live(page):
    for name in ("Curvature comb", "Draft analysis"):
        assert page.tool_buttons[name].isEnabled(), name


def test_direct_editing_delete_face_runs_the_surface_delete_on_a_clicked_solid_face(page, monkeypatch):
    from axiom.engines import features as ftr
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})  # 10 x 10 x 20 block, 2000 mm3
    ribbon = [b for name, b in page.all_tool_buttons if name == "Delete face"]
    assert len(ribbon) == 2 and all(b.isEnabled() for b in ribbon)  # Surfaces tab and Direct editing tab: both work now
    assert "Surfaces > Delete face" in ribbon[0].toolTip() or "Surfaces > Delete face" in ribbon[1].toolTip()  # the tooltip says what it really is
    topo = page._topos["part"]
    top = [f.index for f in topo.faces if f.normal and abs(f.normal[2] - 1) < 1e-9][0]
    page.view.selection = [Pick("part", "face", top, None)]
    logged = []
    page.ctx.log = lambda msg, *a, **k: logged.append(msg)
    monkeypatch.setattr(page, "_ask_params", lambda tool: {"source": srf.SOLID, "faces_from": "picked", "faces": "top", "fill": "no", "continuity": "G0"})
    assert page.direct_delete_face(), page.reports
    assert any("Direct editing > Delete face runs the Surfaces Delete face" in m for m in logged)  # honest note
    assert page.features[-1].kind == "surf_delete"
    solids, surfaces = srf.split_bodies(page.part_shape)
    assert not solids and len(surfaces) == 1  # the open box is a shell now
    assert srf.area(surfaces[0]) == pytest.approx(100 + 4 * 10 * 20, rel=1e-9)  # base 100 + four walls 200 each = 900 mm2
    # with the fill, the hole is healed and the part is a solid again
    page.features.pop()
    page._rebuild_part()
    page._redraw()
    top = [f.index for f in page._topos["part"].faces if f.normal and abs(f.normal[2] - 1) < 1e-9][0]  # numbering is rebuilt
    page.view.selection = [Pick("part", "face", top, None)]
    monkeypatch.setattr(page, "_ask_params", lambda tool: {"source": srf.SOLID, "faces_from": "picked", "faces": "top", "fill": "yes", "continuity": "G0"})
    assert page.direct_delete_face(), page.reports
    assert ftr.volume(page.part_shape) == pytest.approx(10 * 10 * 20, rel=1e-9)
