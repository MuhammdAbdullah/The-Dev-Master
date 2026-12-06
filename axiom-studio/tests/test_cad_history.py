"""Version history of the CAD part: snapshots and diff."""

import datetime

import pytest

from axiom.engines import part_history as ph
from axiom.engines.features import Feature


def F(name, kind="extrude", sup=False, **p):
    return Feature(kind, name, p, sup)


def test_diff_added_removed_changed():
    old = [F("E1", depth=10.0, z0=0.0), F("H1", "hole", d=4.0), F("Fil", "fillet", size=2.0)]
    new = [F("E1", depth=20.0, z0=0.0), F("H1", "hole", True, d=4.0), F("Ch", "chamfer", size=1.0)]
    d = ph.diff(old, new)
    assert "- removed Fil (fillet)" in d
    assert "+ added Ch (chamfer)" in d
    assert "~ E1: depth 10 -> 20" in d
    assert "~ H1: suppressed" in d
    assert ph.diff(old, old) == ["No differences in the feature list."]


def test_diff_sketch_and_order_and_new_param():
    a = [F("A", sketch={"x": 1}), F("B", d=1.0)]
    b = [F("B", d=1.0, extra=2.0), F("A", sketch={"x": 2})]
    d = ph.diff(a, b)
    assert "~ A: sketch changed" in d and "~ B: extra added = 2" in d
    assert any(l.startswith("~ order of features changed") for l in d)


def test_snapshots_dedupe_sort_and_trim(tmp_path):
    folder = tmp_path / "history"
    t = datetime.datetime(2026, 12, 6, 10, 0, 0)
    f1 = [F("E1", depth=10.0)]
    assert ph.snapshot(folder, f1, "first", t)
    assert ph.snapshot(folder, f1, "same", t + datetime.timedelta(seconds=1)) is None  # identical
    assert ph.snapshot(folder, [F("E1", depth=12.0)], "second", t + datetime.timedelta(seconds=2))
    (folder / "part_bad.json").write_text("{nope")  # damaged files are skipped
    v = ph.list_versions(folder)
    assert [x.label for x in v] == ["second", "first"]
    assert v[1].features[0].p["depth"] == 10.0
    assert "first" in v[1].title and "2026-12-06 10:00:00" in v[1].title


def test_workspace_saves_versions_and_dialog(qtbot, tmp_path, monkeypatch):
    pytest.importorskip("OCP")
    from axiom.core.project import Project
    from axiom.core.settings import ApiKeyStore, Settings
    from axiom.engines.sketch import Sketch
    from axiom.ui.context import AppContext
    from axiom.ui.main_window import MainWindow
    from axiom.workspaces.cad_history_ui import HistoryDialog
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "T"), Settings(), ApiKeyStore(use_keyring=False)))
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    p = win.pages["cad"]
    s = Sketch(name="Sketch 1")
    s.add("rect", -20, -15, 40, 30)
    p.sketches.append(s)
    assert p.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})
    assert p.add_feature("hole", {"x": 0, "y": 0, "d": 4, "depth": 0.0, "type": "plain", "cbore_d": 8, "cbore_depth": 3, "csink_d": 8})
    assert len(p.part_versions()) == 2
    assert p.set_suppressed(1, True)
    assert len(p.part_versions()) == 3
    dlg = HistoryDialog(p.part_versions(), p.features)
    qtbot.addWidget(dlg)
    dlg.a.setCurrentIndex(3)  # oldest: one feature
    dlg.b.setCurrentIndex(0)  # current
    text = dlg.text.toPlainText()
    assert text == "+ added Hole 1 (hole)"
    dlg.a.setCurrentIndex(2)  # before the suppress
    assert "~ Hole 1: suppressed" in dlg.text.toPlainText()
    dlg.a.setCurrentIndex(0)
    assert dlg.text.toPlainText() == "No differences in the feature list."
