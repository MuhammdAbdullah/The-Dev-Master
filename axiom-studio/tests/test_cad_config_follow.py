"""Assembly components and drawings follow configurations of the part (exact volumes, hand-calculated)."""  # module purpose

import json  # old files
import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from axiom.core.project import Project
from axiom.core.settings import ApiKeyStore, Settings
from axiom.engines import assembly as asm
from axiom.engines import cad
from axiom.engines import configurations as cfgs
from axiom.engines import features as ftr
from axiom.engines.sketch import Sketch
from axiom.ui.context import AppContext
from axiom.ui.main_window import MainWindow

PLATE = 40 * 30 * 10  # mm^3, before the hole
BASE = PLATE - math.pi * 2.0 ** 2 * 10.0  # 4 mm hole through 10 mm: 11874.336
THICK = 40 * 30 * 20 - math.pi * 2.0 ** 2 * 20.0  # depth 20 mm: 23748.673
NOHOLE = float(PLATE)  # hole suppressed


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):  # plate 40 x 30 x 10 with a 4 mm through hole, configurations Thick and No hole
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
    p._win = win
    assert p.add_configuration("Thick", {p.features[0].name: {"depth": 20.0}})
    assert p.add_configuration("No hole", suppressed={p.features[1].name: True})
    return p


def tree_labels(page) -> list[str]:  # every row of the feature tree
    page._refresh_tree()
    out, stack = [], [page.tree.topLevelItem(i) for i in range(page.tree.topLevelItemCount())]
    while stack:
        it = stack.pop()
        out.append(it.text(0))
        stack += [it.child(k) for k in range(it.childCount())]
    return out


def test_each_component_can_use_its_own_configuration(page):  # two copies of the part: Default and Thick
    assert page.add_component("Part (features)") and page.add_component("Part (features)", x=100)
    assert page.component_volume("Part-1") == pytest.approx(BASE, rel=1e-6) and page.component_volume("Part-2") == pytest.approx(BASE, rel=1e-6)
    assert page.set_component_configuration("Part-2", "Thick")
    assert page.component_volume("Part-1") == pytest.approx(BASE, rel=1e-6)  # untouched
    assert page.component_volume("Part-2") == pytest.approx(THICK, rel=1e-6)  # 23748.673
    assert page.configset.active == "Default"  # the part itself did not switch
    saved = asm.load_assembly(page.ctx.project.path("cad/assembly.json"))  # persisted
    assert [c.config for c in saved.components] == ["", "Thick"]
    assert not page.set_component_configuration("Part-2", "Nope") and page.assembly.find("Part-2").config == "Thick"  # refused, unchanged
    assert any("Part-2" in t and "[configuration: Thick]" in t for t in tree_labels(page))  # shown in the tree


def test_global_assembly_switch_moves_every_component_and_keeps_or_clears_overrides(page):  # No hole for all, then Thick kept on one
    assert page.add_component("Part (features)") and page.add_component("Part (features)", x=100)
    assert page.set_assembly_configuration("No hole")
    assert page.component_volume("Part-1") == pytest.approx(NOHOLE) and page.component_volume("Part-2") == pytest.approx(NOHOLE)  # 12000 each
    assert page.set_component_configuration("Part-2", "Thick")
    assert page.set_assembly_configuration("Default", reset_components=False)  # global switch that keeps the override
    assert page.component_volume("Part-1") == pytest.approx(BASE, rel=1e-6) and page.component_volume("Part-2") == pytest.approx(THICK, rel=1e-6)
    assert page.set_assembly_configuration("No hole")  # reset: everybody follows
    assert [c.config for c in page.assembly.components] == ["", ""] and page.assembly.config == "No hole"
    assert asm.load_assembly(page.ctx.project.path("cad/assembly.json")).config == "No hole"  # persisted
    assert page.component_volume("Part-2") == pytest.approx(NOHOLE)


def test_component_follows_a_change_of_the_configuration_and_its_deletion(page):  # deepen the thick variant; delete it
    assert page.add_component("Part (features)")
    assert page.set_component_configuration("Part-1", "Thick")
    assert page.update_configuration("Thick", cfgs.Configuration("Thick", {page.features[0].name: {"depth": 30.0}}, {}))  # 30 mm
    assert page.component_volume("Part-1") == pytest.approx(40 * 30 * 30 - math.pi * 4.0 * 30.0, rel=1e-6)  # 36000 - 376.99
    assert page.delete_configuration("Thick")
    assert page.assembly.find("Part-1").config == "" and page.component_volume("Part-1") == pytest.approx(BASE, rel=1e-6)  # follows the part again


def test_other_sources_have_no_configurations(page):  # a fastener is not the feature part
    assert page.add_fastener("screw", "M3", 10.0)
    name = page.assembly.components[-1].name
    assert not page.set_component_configuration(name, "Thick")
    assert any("no configurations" in m for _l, m in page.reports)


def test_old_assembly_files_without_configuration_still_load(tmp_path):  # saved before this change
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"components": [{"name": "A-1", "source": "part", "x": 1.0}], "mates": []}), encoding="utf-8")
    a = asm.load_assembly(p)
    assert a.config == "" and a.components[0].config == "" and a.effective_config(a.components[0]) == ""


def test_drawing_shows_the_chosen_configuration_while_the_part_stays_in_another(page):  # drawing of Thick, part Default
    assert page.set_drawing_configuration("Thick")
    assert page.drawing_options()["config"] == "Thick"
    shape = cad.occt_read_step(page.ctx.project.path(cfgs.step_file("Thick")))
    assert ftr.volume(shape) == pytest.approx(THICK, rel=1e-4)  # STEP of the thick variant
    assert ftr.volume(cad.occt_read_step(page.ctx.project.path("cad/part.step"))) == pytest.approx(BASE, rel=1e-4)  # active part unchanged
    win = page._win
    win.open_workspace("docs")
    docs = win.pages["docs"]
    assert ftr.volume(docs._cad_part_shape()) == pytest.approx(THICK, rel=1e-4)  # the documents page reads the drawing's configuration
    assert page.update_configuration("Thick", cfgs.Configuration("Thick", {page.features[0].name: {"depth": 30.0}}, {}))  # edit the variant
    assert ftr.volume(docs._cad_part_shape()) == pytest.approx(40 * 30 * 30 - math.pi * 4.0 * 30.0, rel=1e-4)  # the drawing follows the edit
    assert page.set_drawing_configuration("")  # back to following the part
    assert "config" not in page.drawing_options() and ftr.volume(docs._cad_part_shape()) == pytest.approx(BASE, rel=1e-4)
    assert not page.set_drawing_configuration("Nope")


def test_deleting_the_configuration_a_drawing_shows_makes_it_follow_the_part(page):
    assert page.set_drawing_configuration("No hole")
    assert page.delete_configuration("No hole")
    assert "config" not in page.drawing_options()
