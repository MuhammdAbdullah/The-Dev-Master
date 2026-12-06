"""Configurations: variants of one part, checked by volume."""

import pytest

pytest.importorskip("OCP")

from axiom.core.project import Project
from axiom.core.settings import ApiKeyStore, Settings
from axiom.engines import configurations as cfg
from axiom.engines import features as ftr
from axiom.engines.sketch import Sketch
from axiom.ui.context import AppContext
from axiom.ui.main_window import MainWindow

PLATE = 40 * 30 * 10  # mm^3


def hole_volume(d, depth):
    import math
    return math.pi * (d / 2) ** 2 * depth


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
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


def test_apply_does_not_change_base():
    base = [ftr.Feature("extrude", "E1", {"depth": 10.0, "z0": 0.0, "sketch": {"a": 1}})]
    out = cfg.apply(base, cfg.Configuration("Thick", {"E1": {"depth": 20}}, {}))
    assert out[0].p["depth"] == 20.0 and base[0].p["depth"] == 10.0
    assert cfg.apply(base, None) is base


def test_volumes_of_each_variant(page):
    extrude, hole = page.features[0].name, page.features[1].name
    base_v = PLATE - hole_volume(4, 10)
    assert vol(page) == pytest.approx(base_v, rel=1e-4)
    assert page.add_configuration("Thick", {extrude: {"depth": 20.0}})
    assert page.add_configuration("Big hole", {hole: {"d": 8.0}})
    assert page.add_configuration("No hole", suppressed={hole: True})
    expected = {"Thick": 40 * 30 * 20 - hole_volume(4, 20), "Big hole": PLATE - hole_volume(8, 10), "No hole": PLATE, "Default": base_v}
    for name, v in expected.items():  # computed without switching
        assert page.configuration_volume(name) == pytest.approx(v, rel=1e-4), name
    for name, v in expected.items():  # switching rebuilds the real part
        assert page.set_active_configuration(name)
        assert vol(page) == pytest.approx(v, rel=1e-4), name
    assert page.features[0].p["depth"] == 10.0 and not page.features[1].suppressed  # base untouched


def test_saved_and_reloaded(page, tmp_path):
    page.add_configuration("Thick", {page.features[0].name: {"depth": 20.0}})
    page.set_active_configuration("Thick")
    cs = cfg.load(tmp_path / "proj" / "cad" / "configurations.json")
    assert cs.active == "Thick" and cs.find("Thick").params[page.features[0].name]["depth"] == 20.0
    page._init_configurations()  # reload as on project open
    assert page.active_config().name == "Thick"
    assert page._rebuild_part() and vol(page) == pytest.approx(40 * 30 * 20 - hole_volume(4, 20), rel=1e-4)


def test_bad_variant_is_refused_and_shape_kept(page):
    before = vol(page)
    page.add_configuration("Broken", {page.features[0].name: {"depth": 0.0}})
    ok = page.set_active_configuration("Broken")
    assert not ok and page.configset.active == "Default"
    assert vol(page) == pytest.approx(before, rel=1e-4)
    assert any(level == "Error" for level, _ in page.reports)


def test_names_and_delete(page):
    assert not page.add_configuration("Default") and not page.add_configuration("  ")
    assert page.add_configuration("A") and not page.add_configuration("A")
    page.set_active_configuration("A")
    assert page.delete_configuration("A") and page.configset.active == "Default"
    assert not page.delete_configuration("Default")


def test_dialog_records_only_differences(page, qtbot):
    from axiom.workspaces.cad_configurations import ConfigDialog
    page.add_configuration("V")
    dlg = ConfigDialog(page.features, page.configset.find("V"))
    qtbot.addWidget(dlg)
    r = next(i for i, (f, k) in enumerate(dlg.rows) if f == page.features[0].name and k == "depth")
    dlg.table.item(r, 2).setText("25")
    out = dlg.result_config()
    assert out.params == {page.features[0].name: {"depth": 25.0}} and out.suppressed == {}
    assert page.update_configuration("V", out)
    assert page.configuration_volume("V") == pytest.approx(40 * 30 * 25 - hole_volume(4, 25), rel=1e-4)
