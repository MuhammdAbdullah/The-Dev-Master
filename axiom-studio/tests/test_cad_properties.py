"""Custom properties: saved with the project, shown in the Documents BOM."""

import json

import pytest

pytest.importorskip("OCP")

from axiom.core.project import Project
from axiom.core.settings import ApiKeyStore, Settings
from axiom.ui.context import AppContext
from axiom.ui.main_window import MainWindow
from axiom.workspaces import cad_properties as cp


@pytest.fixture
def win(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    w = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))
    w.confirm_close = False
    qtbot.addWidget(w)
    w.open_workspace("cad")
    return w


def test_set_save_reload(win, tmp_path):
    page = win.pages["cad"]
    assert page.set_property("part", "Part number", "RB-100")
    assert page.set_property("part", "Cost", "12.5")
    assert not page.set_property("part", "  ", "x")
    saved = json.loads((tmp_path / "proj" / "cad" / "properties.json").read_text())
    assert saved == {"part": {"Part number": "RB-100", "Cost": "12.5"}}
    assert cp.load(tmp_path / "proj" / "cad" / "properties.json")["part"]["Cost"] == "12.5"
    assert page.remove_property("part", "Cost") and not page.remove_property("part", "Cost")
    assert page.get_properties("part") == {"Part number": "RB-100"}


def test_pane_table_edit_saves(win):
    page = win.pages["cad"]
    page._show_task_pane(4)
    page.prop_target.setCurrentText("Part")
    assert [page.prop_table.item(r, 0).text() for r in range(4)] == list(cp.DEFAULT_NAMES)
    page.prop_table.item(1, 1).setText("Acme")  # Vendor
    assert page.get_properties("part") == {"Vendor": "Acme"}
    page.set_property("part", "Colour code", "RAL5005")
    assert page.prop_table.rowCount() == 5


def test_properties_reach_bom(win):
    page = win.pages["cad"]
    page.set_property("part", "Part number", "RB-100")
    page.set_property("part", "Description", "Base plate")
    page.set_property("part", "Vendor", "Acme")
    page.set_property("part", "Cost", "4.2")
    win.open_workspace("docs")
    doc = win.pages["docs"]
    doc.refresh()
    line = next(l for l in doc.lines if l.mpn == "RB-100")
    assert line.manufacturer == "Acme" and line.source == "Mechanical" and "Base plate" in line.value and "4.2" in line.value
    assert "RB-100" in __import__("axiom.engines.manufacturing", fromlist=["x"]).bom_csv(doc.lines)


def test_damaged_file_is_ignored(tmp_path):
    f = tmp_path / "p.json"
    f.write_text("{not json")
    assert cp.load(f) == {}
    f.write_text("[1]")
    assert cp.load(f) == {}
