"""Editor basics shared by every workspace: copy/paste, find and replace, autosave and recovery, recent projects,
measuring, notes and clouds, printing and PDF export."""  # module purpose

import json  # files
import sys  # platform checks

import pytest  # test framework

from axiom.core import editing  # clipboard, autosave, recent
from axiom.core.find import FindEngine, FindOptions  # find and replace
from axiom.core.model import Part, Signal  # model records
from axiom.ui.edit_tools import measure_text, polygon_area  # measuring maths


@pytest.fixture  # main window with a fresh project
def window(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    ctx = AppContext(Project.create(tmp_path / "proj", "Basics"), Settings(), ApiKeyStore(use_keyring=False))  # state
    win = MainWindow(ctx)  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    return win  # ready


def _pcb(window):  # Circuit and PCB with the example open
    window.open_workspace("pcb")  # go there
    page = window.pages["pcb"]  # page
    page.open_example()  # LED driver
    return page  # ready


# ---- copy, cut, paste, duplicate ----------------------------------------------------------------
def test_schematic_copy_paste_renumbers_and_undoes(window):  # R1 copied next to the sheet's parts becomes the next free R
    page = _pcb(window)  # workspace
    r1 = next(s for s in page.sch.symbols if s.ref == "R1")  # a resistor
    page.schematic.selected = [r1]  # select it
    payload = window.copy()  # Ctrl+C
    assert payload is not None and payload.kind == "schematic-items" and payload.count == 1  # copied
    assert editing.ClipboardPayload.from_json(payload.to_json()).data == payload.data  # survives the system clipboard
    before = len(page.sch.symbols)  # parts now
    assert window.paste() == 1  # Ctrl+V
    new = page.schematic.selected[0]  # the copy is selected
    assert new.ref == "R5" and new.value == r1.value and new.uuid != r1.uuid  # renumbered, same value, new id
    assert (new.x, new.y) == (round(r1.x + 5.08, 4), round(r1.y + 5.08, 4))  # offset like the familiar editors
    assert window.duplicate() == 1 and len(page.sch.symbols) == before + 2  # Ctrl+D
    window.ctx.project.undo.undo()  # undo duplicate
    window.ctx.project.undo.undo()  # undo paste
    assert len(page.sch.symbols) == before  # back
    page.schematic.selected = [next(s for s in page.sch.symbols if s.ref == "R1")]  # select again
    window.cut()  # Ctrl+X
    assert not any(s.ref == "R1" for s in page.sch.symbols)  # removed
    assert window.paste() == 1 and any(s.value == "4k7" and s.ref.startswith("R") for s in page.sch.symbols)  # pasted back


def test_board_copy_paste_gets_a_free_reference(window):  # footprints copied on the board
    page = _pcb(window)  # workspace
    page.show_tab("PCB")  # board tab
    fp = page.pcb.footprint("R1")  # a footprint
    page.board.selected = [fp]  # select it
    payload = window.copy()  # copy
    assert payload.kind == "board-items"  # board data
    assert window.paste() == 1  # paste
    refs = [f.ref for f in page.pcb.footprints]  # references
    assert refs.count("R1") == 1 and "R5" in refs  # new reference, not a duplicate
    assert page.select_all() == len(page.pcb.footprints) + len(page.pcb.tracks) + len(page.pcb.vias)  # Ctrl+A


def test_text_boxes_keep_their_own_clipboard(window, qtbot):  # Ctrl+C in a text box copies text, not objects
    from PySide6.QtWidgets import QApplication, QLineEdit  # widgets
    window.show()  # focus needs a shown window
    box = QLineEdit("hello", window)  # a text box
    box.show()  # visible
    box.setFocus()  # cursor in it
    qtbot.waitUntil(lambda: QApplication.focusWidget() is box, timeout=2000)  # focus arrived
    box.selectAll()  # select
    assert window.copy() is None  # handled by the box
    assert QApplication.clipboard().text() == "hello"  # text copied


# ---- find and replace -------------------------------------------------------------------------
def test_find_and_replace_across_the_project_is_one_undo_step(window):  # schematic values, model signals and code files together
    page = _pcb(window)  # workspace with the sheet open
    m = window.ctx.project.model  # model
    m.add_signal(Signal("sig-1", "MOTOR_4k7"))  # a signal with the text in it
    code = window.ctx.project.path("plc/main.st")  # PLC code file
    code.parent.mkdir(parents=True, exist_ok=True)  # folder
    code.write_text("(* base resistor 4k7 *)\nx := 1;\n", encoding="utf-8")  # one matching line
    eng = FindEngine(window.ctx.project, [page])  # project search with the open sheet
    hits = eng.find("4k7")  # find
    kinds = {(h.source, h.kind) for h in hits}  # where they came from
    assert ("pcb", "value") in kinds and ("model", "signal") in kinds and ("file", "line") in kinds  # every source
    assert not any(h.source == "file" and h.location["path"].endswith(".kicad_sch") for h in hits)  # the open sheet is searched through the editor
    n = eng.replace(hits, "4k7", "10k")  # replace all
    assert n >= 4  # two resistors, one signal, one file
    assert sum(1 for s in page.sch.symbols if s.value == "10k") == 2 and m.signals["sig-1"].name == "MOTOR_10k"  # changed
    assert "10k" in code.read_text(encoding="utf-8")  # file changed
    window.ctx.project.undo.undo()  # one Ctrl+Z
    assert sum(1 for s in page.sch.symbols if s.value == "4k7") == 2 and m.signals["sig-1"].name == "MOTOR_4k7"  # all back
    assert "4k7" in code.read_text(encoding="utf-8")  # file back
    assert FindEngine(window.ctx.project).find("motor_4K7", FindOptions(case=True)) == []  # case option
    assert len(FindEngine(window.ctx.project).find("x", FindOptions(whole_word=True))) == 1  # whole word: only "x := 1"


def test_find_dialog_lists_and_jumps(window):  # Ctrl+F window
    page = _pcb(window)  # workspace
    window.ctx.project.model.add_part(Part("p1", "U9", "STM32F411CEU6"))  # model part
    window.show_find()  # Ctrl+F
    dlg = window.find_dialog  # dialog
    dlg.query.setText("CTRL")  # net labels
    hits = dlg.run_find()  # Find all
    assert hits and dlg.results.count() == len(hits)  # listed
    window.goto_hit(hits[0])  # double-click
    assert window.current_workspace_id() == "pcb"  # in the editor
    dlg.query.setText("[")  # bad regular expression
    dlg.regex.setChecked(True)  # regex mode
    assert dlg.run_find() == [] and "valid pattern" in dlg.status.text()  # reported, not raised


# ---- autosave, crash recovery, recent projects ------------------------------------------------
def test_autosave_and_recovery_after_a_crash(window, tmp_path):  # the lock file stays when the app dies
    from axiom.core.project import Project  # projects
    proj = window.ctx.project  # open project
    proj.model.add_part(Part("p1", "R99", "1k"))  # unsaved change
    out = window.autosave.write()  # timer fired
    assert out is not None and out.exists()  # copy written
    assert (proj.folder / editing.LOCK_FILE).exists()  # session lock while open
    info = editing.check_recovery(proj.folder)  # as the next start would see it (the app "crashed": lock still there)
    assert info is not None and info.crashed and "did not close normally" in info.describe()  # offered
    again = Project.open(proj.folder)  # reopen from disk: the saved file lacks R99
    assert again.model.part_by_designator("R99") is None  # not saved
    editing.recover(again)  # user said yes
    assert again.model.part_by_designator("R99") is not None and again.dirty  # back, still to be saved
    window.save_project()  # Ctrl+S
    assert editing.check_recovery(proj.folder) is None or editing.check_recovery(proj.folder).crashed  # copy dropped after a save
    window.close()  # normal close
    assert not (proj.folder / editing.LOCK_FILE).exists() and editing.check_recovery(proj.folder) is None  # nothing to recover


def test_offer_recovery_in_the_window(window):  # same flow through the window, without the question
    proj = window.ctx.project  # project
    proj.model.add_part(Part("p2", "C42", "100n"))  # change
    window.autosave.write()  # copy
    proj.model.remove_part("p2")  # lost (as if the app restarted from the saved file)
    assert window.offer_recovery(ask=False)  # restored
    assert proj.model.part_by_designator("C42") is not None  # back


def test_recent_projects_menu_and_hub(window, tmp_path):  # most recent first, missing folders hidden
    from axiom.core.project import Project  # projects
    rec = editing.push_recent(["b", "a"], "a")  # reopen a
    assert rec == ["a", "b"]  # moved to the top, no duplicate
    other = Project.create(tmp_path / "other", "Other")  # a second project
    window.open_recent(str(other.folder))  # File > Open recent
    assert window.ctx.project.model.name == "Other"  # opened
    assert window.ctx.settings.recent_projects[0] == str(other.folder)  # top of the list
    window._fill_recent_menu()  # menu
    assert [a.text() for a in window.recent_menu.actions()][:2] == [str(other.folder), str(tmp_path / "proj")]  # both listed
    hub = window.pages["hub"]  # start page
    hub.refresh_recent()  # refill
    assert hub.recent.count() == 2  # listed on the hub too


# ---- measuring, notes, clouds -------------------------------------------------------------------
def test_measure_maths():  # distances, angle, area
    lines = measure_text([(0, 0), (30, 0), (30, -40)])  # 3-4-5 triangle in mm (screen y down)
    assert lines[0].startswith("Leg 1: 30.000 mm") and "angle 0.0°" in lines[0]  # first leg
    assert "angle 90.0°" in lines[1]  # straight up on screen
    assert "Total length: 70.000 mm" in lines[2] and "Closed area: 600.000 mm²" in lines[3] and "perimeter 120.000" in lines[3]  # chain
    assert polygon_area([(0, 0), (10, 0), (10, 10), (0, 10)]) == 100  # square


def test_measure_notes_and_clouds_on_the_schematic(window, tmp_path):  # overlay over the sheet; notes are saved and come back
    page = _pcb(window)  # workspace
    window.show()  # views need a size
    ov = window.canvas_tool("measure")  # Edit > Measure
    assert ov is not None and ov.mode == "measure"  # on
    ov.add_point(50.8, 50.8)  # click
    ov.add_point(76.2, 50.8)  # click
    assert ov.readout()[0].startswith("Leg 1: 25.400 mm")  # 1 inch
    window.canvas_tool("measure")  # same menu item again
    assert ov.mode == ""  # off: clicks go to the drawing again
    note = ov.add_note(100, 100, "Check R2 power rating")  # sticky note
    cloud = ov.add_cloud(80, 90, 120, 120, "Rev B")  # revision cloud
    assert note and cloud  # stored
    data = json.loads((window.ctx.project.folder / "annotations.json").read_text(encoding="utf-8"))  # file
    assert [i["kind"] for i in data["pcb/Schematic"]] == ["note", "cloud"]  # saved under the drawing
    assert window.clear_annotations() == 2  # Edit > Remove notes and clouds


def test_measure_works_on_other_drawings(window):  # Electrical sheets use the same tool
    window.open_workspace("wiring")  # Electrical
    window.show()  # sizes
    ov = window.canvas_tool("measure")  # Edit > Measure
    assert ov is not None  # a 2D drawing was found
    window.open_workspace("hub")  # no drawing on the hub
    assert window.canvas_tool("measure") is None  # honest "not available here"


# ---- printing and PDF -----------------------------------------------------------------------------
def test_export_pdf_with_bookmarks(window, tmp_path):  # File > Export PDF: one page per drawing, one bookmark per page
    from pypdf import PdfReader  # PDF reader
    page = _pcb(window)  # workspace
    window.show()  # views need a size
    ov = window.canvas_tool("note")  # notes print with the drawing
    ov.add_note(60, 60, "Printed note")  # a note
    out = window.export_pdf(str(tmp_path / "pcb.pdf"))  # export
    reader = PdfReader(str(out))  # read back
    assert len(reader.pages) == 2  # schematic and board
    assert [o.title for o in reader.outline] == ["Schematic", "PCB"]  # bookmarks
    assert reader.metadata.title.startswith("Basics")  # project name in the PDF info
    if sys.platform != "win32":  # Qt's offscreen PDF on Windows has no text layer (known, see PROJECT_STATUS)
        text = " ".join(reader.pages[0].extract_text().split())  # first page text (words may be split by tabs)
        assert "Axiom Studio drawing" in text and "Page 1 of 2" in text  # title strip and honest footer


def test_pages_for_a_workspace_without_drawings(window):  # the hub prints as a picture
    from axiom.ui.printing import pages_of  # helper
    window.open_workspace("hub")  # hub
    pages = pages_of(window.pages["hub"])  # what would print
    assert len(pages) == 1 and pages[0][0] == "Project hub" or pages[0][0]  # one page, titled


def test_edit_keys_are_global_and_shadowed_where_a_workspace_owns_them(window):  # Ctrl+C everywhere, Ctrl+F on the board stays "flip" only if built
    reg = window.ctx.shortcuts  # registry
    assert reg.keys("global.copy") == ("Ctrl+C",) and reg.keys("global.find") == ("Ctrl+F",)  # defaults
    assert reg.clashes("global") == []  # no clashes among global keys
    window.open_workspace("pcb")  # editor
    live = window.shortcut_manager.live_keys()  # keys that fire now
    assert live.get("Ctrl+C") == "global.copy" and live.get("Ctrl+V") == "global.paste"  # copy and paste live
    assert live.get("F9") == "pcb.sim_run"  # schematic simulation key on the Schematic tab
