"""Tests of the central shortcut registry, the familiar key sets and their Qt binding (headless, offscreen Qt)."""  # module purpose

import importlib  # load workspace classes

import pytest  # test framework

from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.core.shortcut_sets import ALL_SHORTCUTS, SCOPES  # default sets
from axiom.core.shortcuts import (GLOBAL, ShortcutDef, ShortcutRegistry, chord_parts,  # registry
                                  default_registry, normalize)  # helpers
from axiom.workspaces.registry import WORKSPACES  # rail


# ---------------------------------------------------------------- registry (no Qt)
@pytest.mark.parametrize("typed,expected", [  # spellings people type
    ("p, w", "P, W"), ("v,d", "V, D"), ("shift+ctrl+x", "Ctrl+Shift+X"), ("Ctrl+,", "Ctrl+,"),  # chords and the comma key
    ("pgdn", "PgDown"), ("delete", "Del"), ("f5", "F5"), ("ctrl+shift+left", "Ctrl+Shift+Left"), ("t, a, a", "T, A, A"),  # names
])  # end of cases
def test_normalize(typed, expected):  # one spelling per key
    assert normalize(typed) == expected  # Qt spelling


def test_chord_parts():  # chords split into key presses
    assert chord_parts("P, W") == ["P", "W"]  # two presses
    assert chord_parts("Ctrl+,") == ["Ctrl+,"]  # one press with a comma key


def test_default_sets_have_no_clashes():  # the shipped sets never fight over a key
    reg = default_registry()  # defaults only
    assert reg.clashes() == [], [c.message for c in reg.clashes()]  # no clash or prefix problem


def test_every_rail_workspace_has_a_set():  # each workspace has keys and a description
    reg = default_registry()  # defaults
    for spec in WORKSPACES:  # each rail entry
        assert spec.id in SCOPES, spec.id  # described
        assert reg.for_scope(spec.id) or spec.id == "hub", spec.id  # has actions (the hub only uses global keys)


@pytest.mark.parametrize("action,keys", [  # keys checked against the makers' published lists
    ("pcb.place_wire", ("P, W",)), ("pcb.place_part", ("P, P",)), ("pcb.sch_fit_document", ("V, D",)),  # Altium schematic
    ("pcb.interactive_route", ("Ctrl+W", "P, T")), ("pcb.corner_mode", ("Shift+Space",)), ("pcb.rotate", ("Space",)),  # Altium routing and placing
    ("pcb.mirror_x", ("X",)), ("pcb.mirror_y", ("Y",)), ("pcb.view_3d", ("3",)), ("pcb.run_drc", ("T, D",)),  # Altium PCB
    ("cad.view_front", ("Ctrl+1",)), ("cad.view_iso", ("Ctrl+7",)), ("cad.view_normal", ("Ctrl+8",)),  # SOLIDWORKS views
    ("cad.orientation", ("Space",)), ("cad.zoom_fit", ("F",)), ("cad.force_rebuild", ("Ctrl+Q",)), ("cad.rebuild", ("Ctrl+B",)),  # SOLIDWORKS
    ("cad.shortcut_bar", ("S",)), ("cad.repeat", ("Return",)),  # SOLIDWORKS interface
    ("firmware.step_into", ("F5",)), ("firmware.step_over", ("F6",)), ("firmware.step_return", ("F7",)),  # STM32CubeIDE
    ("firmware.resume", ("F8",)), ("firmware.debug", ("F11",)), ("firmware.build", ("Ctrl+B",)), ("firmware.breakpoint", ("Ctrl+Shift+B",)),  # STM32CubeIDE
    ("plc.no_contact", ("Shift+F2",)), ("plc.nc_contact", ("Shift+F3",)), ("plc.coil", ("Shift+F7",)), ("plc.open_branch", ("Shift+F8",)),  # TIA Portal LAD
    ("plc.download", ("Ctrl+L",)), ("plc.online", ("Ctrl+K",)), ("plc.network", ("Ctrl+R", "Ins")),  # TIA Portal online
    ("sim.run", ("Alt+R", "F5")), ("sim.wire", ("W",)), ("sim.rotate", ("Ctrl+R",)), ("sim.zoom_fit", ("Space",)),  # LTspice 24+
    ("hmi.simulate", ("F5",)), ("hmi.generate", ("F4",)), ("wiring.next_page", ("PgDown",)), ("fluid.simulate", ("F9",)),  # others
])  # end of cases
def test_documented_keys(action, keys):  # the default is exactly the documented key
    assert default_registry().keys(action) == keys  # same keys


def test_handlers_point_at_real_code():  # every handler named in the sets exists (catches typos)
    from axiom.ui import shortcut_adapters  # adapters
    from axiom.ui.main_window import MainWindow  # window actions
    for d in ALL_SHORTCUTS:  # each action
        if not d.method:  # planned
            continue  # nothing to check
        if d.method.startswith("@"):  # window action
            assert hasattr(MainWindow, d.method[1:]), d.id  # exists
        elif d.method.startswith("adapter:"):  # adapter
            assert hasattr(shortcut_adapters, d.method.split(":", 1)[1]), d.id  # exists
        elif d.scope == "cad":  # CAD screen belongs to another branch; checked at run time instead
            continue  # skip
        else:  # page method
            spec = next(w for w in WORKSPACES if w.id == d.scope)  # its workspace
            cls = importlib.import_module(spec.module).Workspace  # its class
            first = d.method.split(".")[0]  # first step
            assert hasattr(cls, first) or "." in d.method, d.id  # method on the class (children exist after build)


def _small_registry() -> ShortcutRegistry:  # two scopes for conflict tests
    return ShortcutRegistry([  # actions
        ShortcutDef("global.save", GLOBAL, "Save", ("Ctrl+S",)),  # global
        ShortcutDef("ws.a", "ws", "A", ("Ctrl+S",)),  # shadows global save
        ShortcutDef("ws.b", "ws", "B", ("P",)),  # single key
        ShortcutDef("ws.c", "ws", "C", ("P, W",)),  # chord starting with P
        ShortcutDef("ws.d", "ws", "D", ("Space",), context="placing"),  # modal
        ShortcutDef("ws.e", "ws", "E", ("Space",), context="board"),  # board tab
        ShortcutDef("ws.f", "ws", "F", ("Q",), context="schematic"),  # schematic tab
        ShortcutDef("ws.g", "ws", "G", ("Q",), context="board"),  # same key on another tab: fine
    ])  # end


def test_conflict_levels():  # clash, prefix and shadow are told apart
    reg = _small_registry()  # registry
    levels = {(c.level, c.keys) for c in reg.conflicts("ws")}  # found problems
    assert ("prefix", "P") in levels  # P blocks the P, W chord
    assert ("shadow", "Ctrl+S") in levels  # workspace key hides the global one
    assert not [c for c in reg.conflicts("ws") if c.keys in ("Space", "Q")]  # modal and other-tab keys do not clash
    reg.set_keys("ws.b", ["Ctrl+S"])  # user makes a real clash
    assert ("clash", "Ctrl+S") in {(c.level, c.keys) for c in reg.conflicts("ws")}  # found


def test_effective_map_and_shadowing():  # workspace keys win over global keys, per tab
    reg = _small_registry()  # registry
    live = reg.effective("ws", "board")  # board tab
    assert live["Ctrl+S"].id == "ws.a"  # workspace wins
    assert live["Space"].id == "ws.e" and live["Q"].id == "ws.g"  # board keys live
    assert "Q" not in {k for k, d in reg.effective("ws", "editor").items() if d.context == "schematic"}  # schematic keys off on other tabs
    assert reg.shadowed_globals("ws", available=lambda d: d.id != "ws.a") == set()  # planned actions do not take global keys


def test_overrides_round_trip(tmp_path):  # user changes are saved and reset cleanly
    reg = default_registry()  # defaults
    reg.set_keys("firmware.build", ["ctrl+alt+b"])  # change one key
    assert reg.keys("firmware.build") == ("Ctrl+Alt+B",)  # normalised
    s = Settings(shortcut_overrides=reg.overrides())  # into settings
    s.save(tmp_path)  # write settings.json
    again = default_registry(Settings.load(tmp_path).shortcut_overrides)  # read back
    assert again.keys("firmware.build") == ("Ctrl+Alt+B",)  # kept
    again.set_keys("firmware.build", ["Ctrl+B"])  # back to the default
    assert again.overrides() == {}  # nothing stored for defaults
    again.set_keys("pcb.place_wire", ["Ctrl+W"])  # change another
    again.reset_scope("pcb")  # reset the workspace
    assert again.keys("pcb.place_wire") == ("P, W",)  # default again


def test_cheat_sheet_html():  # printable page with honest status and the no-affiliation line
    reg = default_registry()  # defaults
    page = reg.cheat_sheet_html("pcb", available=lambda d: d.id == "pcb.run_drc")  # PCB sheet
    assert "Circuit and PCB: keyboard shortcuts" in page  # heading
    assert "<kbd>P</kbd> then <kbd>W</kbd>" in page  # chord shown as presses
    assert "not affiliated" in page  # plain trademark note
    assert "works now" in page and "planned" in page  # honest status
    assert "Everywhere in Axiom Studio" in page  # global keys included


# ---------------------------------------------------------------- Qt binding (offscreen)
@pytest.fixture  # fresh window per test
def window(qtbot, tmp_path, monkeypatch):  # qtbot comes from pytest-qt
    from axiom.core.project import Project  # projects
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "Keys"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no dialog on close
    qtbot.addWidget(win)  # cleanup
    return win  # the window


def test_workspace_keys_shadow_global_keys(window):  # Ctrl+1 means Front view in CAD, workspace 1 elsewhere
    window.open_workspace("pcb")  # PCB first
    assert window.shortcut_manager.live_keys()["Ctrl+1"] == "global.open_hub"  # global meaning
    window.open_workspace("cad")  # CAD
    live = window.shortcut_manager.live_keys()  # live map
    assert live["Ctrl+1"] == "cad.view_front"  # familiar CAD meaning
    assert live["F"] == "cad.zoom_fit" and live["Ctrl+Q"] == "cad.force_rebuild"  # CAD keys bound
    assert "Alt+Left" in [k for k, v in live.items() if v == "global.back"]  # planned CAD key does not take Back away


def test_cad_view_keys_drive_the_view(window):  # Ctrl+7 isometric, F fit (handlers only; CAD screen untouched)
    window.open_workspace("cad")  # CAD
    page = window.pages["cad"]  # page
    assert window.shortcut_manager.trigger("cad.view_iso")  # Ctrl+7
    assert page.view.view_name == "Isometric"  # view changed
    page.view.zoom = 3.0  # zoomed in
    assert window.shortcut_manager.trigger("cad.zoom_fit")  # F
    assert page.view.zoom == 1.0  # fitted
    assert not window.shortcut_manager.trigger("cad.view_normal")  # Normal To is planned: nothing runs


def test_pcb_tabs_switch_key_sets(window):  # schematic keys on the Schematic tab, board keys on the PCB tab
    window.open_workspace("pcb")  # PCB
    page = window.pages["pcb"]  # page
    page.tabs.setCurrentIndex(1)  # PCB tab
    assert page.shortcut_context() == "board"  # board context
    assert window.shortcut_manager.live_keys().get("T, D") == "pcb.run_drc"  # DRC bound on the board
    assert window.shortcut_manager.live_keys().get("F11") == "pcb.properties"  # properties panel
    window.shortcut_manager.trigger("pcb.properties")  # F11
    assert not page.inspector.isVisibleTo(page)  # panel hidden
    page.tabs.setCurrentIndex(0)  # Schematic tab
    assert window.shortcut_manager.live_keys().get("T, D") is None  # board key off on the schematic


def test_firmware_and_plc_keys(window):  # CubeIDE and TIA keys reach real code
    window.open_workspace("firmware")  # firmware
    fw = window.pages["firmware"]  # page
    fw.editor.setPlainText("int a;\nint b;\n")  # two lines
    assert window.shortcut_manager.live_keys()["Ctrl+/"] == "firmware.toggle_comment"  # shadows the help key here
    window.shortcut_manager.trigger("firmware.toggle_comment")  # Ctrl+/
    assert fw.editor.toPlainText().startswith("// int a;")  # commented
    window.shortcut_manager.trigger("firmware.toggle_comment")  # again
    assert fw.editor.toPlainText().startswith("int a;")  # uncommented
    assert window.shortcut_manager.live_keys()["F1"] == "global.help_keys"  # F1 still opens help
    window.open_workspace("plc")  # PLC
    assert window.shortcut_manager.live_keys()["Shift+F2"] == "plc.no_contact"  # TIA key bound


def test_help_overlay_lists_keys_and_closes(window, qtbot):  # F1 overlay
    window.open_workspace("cad")  # CAD
    window.show_shortcut_help()  # F1
    ov = window.help_overlay  # overlay
    assert ov.isVisible() or ov.isVisibleTo(window)  # shown
    assert "Mechanical CAD" in ov.title.text()  # right workspace
    assert window.shortcut_manager.workspace_shortcuts == []  # workspace keys paused while reading
    ov.search.setText("isometric")  # filter
    assert ov.table.rowCount() == 1 and ov.table.item(0, 0).text() == "Ctrl+7"  # one row with the key
    window.show_shortcut_help()  # F1 again closes
    assert not ov.isVisibleTo(window)  # hidden
    assert window.shortcut_manager.workspace_shortcuts  # keys back


def test_settings_editor_changes_and_saves_keys(window, tmp_path):  # edit, clash check, persistence
    from axiom.ui.main_window import SETTINGS_ID  # settings id
    window.open_workspace(SETTINGS_ID)  # settings
    ed = window.pages[SETTINGS_ID].shortcut_editor  # editor
    ed.select_scope("firmware")  # firmware keys
    row = next(i for i in range(ed.table.rowCount()) if ed.table.item(i, 0).data(256) == "firmware.build")  # Build all row (256 = Qt.UserRole)
    ed.table.item(row, 1).setText("Ctrl+Shift+B")  # same key as Toggle breakpoint
    assert any(ed.problems.item(i).text().startswith("CLASH") for i in range(ed.problems.count()))  # clash shown
    assert "firmware.build" in (tmp_path / "settings" / "settings.json").read_text()  # saved at once
    ed.reset_scope()  # back to defaults
    assert window.ctx.shortcuts.keys("firmware.build") == ("Ctrl+B",)  # default again


def test_cheat_sheet_files(window, tmp_path):  # HTML and PDF cheat sheets
    from axiom.ui.shortcuts_ui import write_cheat_sheet  # writer
    html = write_cheat_sheet(window.ctx.shortcuts, "plc", tmp_path / "plc.html")  # HTML
    assert "Shift+F2" in html.read_text(encoding="utf-8")  # contact key listed
    pdf = write_cheat_sheet(window.ctx.shortcuts, "pcb", tmp_path / "pcb.pdf")  # PDF
    assert pdf.read_bytes()[:4] == b"%PDF" and pdf.stat().st_size > 2000  # a real PDF


def test_pcb_editor_keys_are_live(window):  # the schematic and board editors answer the familiar keys
    window.open_workspace("pcb")  # PCB
    page = window.pages["pcb"]  # page
    names = [page.tabs.tabText(i) for i in range(page.tabs.count())]  # tab titles
    page.tabs.setCurrentIndex(names.index("Schematic"))  # schematic editor
    live = window.shortcut_manager.live_keys()  # live map
    assert live.get("P, W") == "pcb.place_wire" and live.get("V, D") == "pcb.sch_fit_document"  # schematic keys
    page.tabs.setCurrentIndex(names.index("PCB"))  # board editor
    live = window.shortcut_manager.live_keys()  # live map
    assert live.get("Ctrl+W") == "pcb.interactive_route" and live.get("3") == "pcb.view_3d"  # board keys
    assert live.get("P, W") is None  # schematic key off on the board


def test_running_tool_keeps_its_keys(window):  # Space while routing goes to the router, not to "rotate selection"
    from PySide6.QtCore import QEvent, Qt  # events
    from PySide6.QtGui import QKeyEvent  # key event
    from PySide6.QtWidgets import QWidget  # plain widget

    class Tool(QWidget):  # a view with a running tool
        def modal_keys(self):  # keys it needs now
            return ["Space", "Shift+Space", "*"]  # routing keys

    view = Tool()  # the view
    for key, mods, taken in ((Qt.Key_Space, Qt.NoModifier, True), (Qt.Key_Space, Qt.ShiftModifier, True), (Qt.Key_Asterisk, Qt.KeypadModifier, True), (Qt.Key_D, Qt.NoModifier, False)):  # cases
        ev = QKeyEvent(QEvent.ShortcutOverride, key, mods)  # Qt asks before firing a shortcut
        ev.ignore()  # start unaccepted
        assert window.shortcut_manager.eventFilter(view, ev) is taken  # tool keys are kept
        assert ev.isAccepted() is taken  # accepted means "deliver to the view"
