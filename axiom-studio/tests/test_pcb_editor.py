"""Tests of the Circuit and PCB editor: KiCad-format engines, router, pours, DRC and the workspace (offscreen Qt)."""  # module purpose

import json  # pad data from the KiCad helper script
import shutil  # find kicad-cli
import subprocess  # run real KiCad tools when present
import xml.etree.ElementTree as ET  # KiCad XML netlist
from pathlib import Path  # paths

import pytest  # test framework

from axiom.engines.eda import board3d, examples  # 3D and example designs
from axiom.engines.eda.board import Board, Track, _fracture  # board engine
from axiom.engines.eda.library import default_library  # parts
from axiom.engines.eda.schematic import Schematic  # sheet engine

ROOT = Path(__file__).resolve().parents[1]  # axiom-studio folder
SYSTEM_PY = "/usr/bin/python3"  # Linux KiCad installs its pcbnew module for the system Python


@pytest.fixture(scope="module")  # build once, the example is read-only in most tests
def lib():  # shared library
    return default_library()  # built-in parts plus any KiCad libraries found


@pytest.fixture  # fresh example per test
def example(lib):  # (schematic, placed board)
    sch = examples.led_driver(lib)  # the RB-1 LED driver sheet
    return sch, examples.led_driver_board(sch, lib)  # and its board


EXPECTED_NETS = {  # what the example sheet must connect (KiCad net names)
    "+5V": [("C1", "1"), ("J1", "1"), ("R2", "1"), ("R4", "1")],  # supply
    "GND": [("C1", "2"), ("J1", "4"), ("Q1", "3"), ("Q2", "3")],  # ground
    "/CTRL1": [("J1", "2"), ("R1", "1")],  # control 1 (local label, so KiCad adds "/")
    "/CTRL2": [("J1", "3"), ("R3", "1")],  # control 2
    "Net-(Q1-B)": [("Q1", "1"), ("R1", "2")],  # base 1
    "Net-(Q2-B)": [("Q2", "1"), ("R3", "2")],  # base 2
    "Net-(D1-K)": [("D1", "1"), ("Q1", "2")],  # LED 1 cathode
    "Net-(D2-K)": [("D2", "1"), ("Q2", "2")],  # LED 2 cathode
    "Net-(D1-A)": [("D1", "2"), ("R2", "2")],  # LED 1 anode
    "Net-(D2-A)": [("D2", "2"), ("R4", "2")],  # LED 2 anode
}  # end of expected nets


def _sorted(netlist: dict) -> dict:  # compare nets without caring about pin order
    return {name: sorted(pins) for name, pins in netlist.items()}  # sorted copies


# ---- schematic engine -------------------------------------------------------------------
def test_example_schematic_nets_and_clean_erc(example):  # labels, power ports, flags and wires make the right nets
    sch, _board = example  # the sheet
    assert _sorted(sch.netlist()) == _sorted(EXPECTED_NETS)  # every net right, power flags not counted as parts
    assert sch.erc() == []  # no ERC errors or warnings on the finished example


def test_schematic_round_trip_keeps_nets(example, tmp_path, lib):  # save as KiCad, load again, same circuit
    sch, _board = example  # the sheet
    path = sch.save(tmp_path / "ex.kicad_sch")  # write it
    text = path.read_text(encoding="utf-8")  # file text
    assert text.startswith("(kicad_sch") and "(version 20230121)" in text[:40]  # KiCad 7 format, openable in 7, 8 and 9
    again = Schematic.load(path, lib)  # read it back
    assert _sorted(again.netlist()) == _sorted(sch.netlist())  # same nets


def test_power_flag_does_not_name_a_net(lib):  # regression: a PWR_FLAG once joined +5V and GND into one net
    sch = Schematic(lib)  # empty sheet
    sch.place("power:PWR_FLAG", 10.16, 10.16)  # a flag
    sch.place("power:+5V", 10.16, 10.16)  # +5V on the same point
    sch.place("power:PWR_FLAG", 30.48, 10.16)  # another flag
    sch.place("power:GND", 30.48, 10.16)  # GND on that point
    names = {n.name for n in sch.nets()}  # nets found
    assert "PWR_FLAG" not in names and {"+5V", "GND"} <= names  # two separate supply nets


def test_erc_finds_unconnected_pin_and_missing_footprint(lib):  # common mistakes are reported in plain words
    sch = Schematic(lib)  # empty sheet
    sch.place("Axiom:V_DC", 20.32, 20.32, value="5")  # a source with no footprint and no wires
    sch.annotate()  # V1
    rules = {v.rule for v in sch.erc()}  # rules hit
    assert {"pin_not_connected", "no_footprint"} <= rules  # both found


@pytest.mark.skipif(not shutil.which("kicad-cli"), reason="kicad-cli not installed (optional cross-check against real KiCad)")  # needs KiCad
def test_schematic_nets_match_kicad(example, tmp_path):  # KiCad's own netlist export agrees with Axiom's nets
    sch, _board = example  # the sheet
    path = sch.save(tmp_path / "ex.kicad_sch")  # write it
    out = tmp_path / "k.xml"  # KiCad netlist
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(path)], check=True, capture_output=True, timeout=120)  # export
    root = ET.parse(out).getroot()  # XML
    kicad = {n.get("name"): sorted((c.get("ref"), c.get("pin")) for c in n.findall("node")) for n in root.iter("net")}  # KiCad nets
    kicad = {k: v for k, v in kicad.items() if not k.startswith("unconnected")}  # lone pins are not nets here
    assert kicad == _sorted(sch.netlist())  # identical


# ---- board engine -----------------------------------------------------------------------
def test_board_update_from_schematic_assigns_nets(example):  # change order brings parts and pad nets over
    sch, board = example  # documents
    assert sorted(f.ref for f in board.footprints) == ["C1", "D1", "D2", "J1", "Q1", "Q2", "R1", "R2", "R3", "R4"]  # every part
    j1 = board.footprint("J1")  # header
    assert {p.number: p.net for p in j1.pads} == {"1": "+5V", "2": "/CTRL1", "3": "/CTRL2", "4": "GND"}  # pad nets
    assert len(board.ratsnest()) == 14  # connections still to route
    assert board.update_from_schematic(sch, apply=False) == []  # nothing left to change


def test_drc_reports_unrouted_then_clean_after_routing(qtbot, example):  # router gives a board that passes DRC
    from axiom.workspaces.pcb_board_view import BoardView  # board canvas
    _sch, board = example  # documents
    assert {d.rule for d in board.drc()} == {"unrouted"}  # only missing connections before routing
    view = BoardView(board)  # canvas (auto-route lives here so it can be undone)
    qtbot.addWidget(view)  # cleanup
    done, failed = view.auto_route()  # route everything
    assert (done, failed) == (14, 0)  # all connections routed
    assert board.ratsnest() == []  # nothing left
    assert board.drc() == []  # clearance, widths and edges all fine


def test_drc_finds_short_and_clearance(example):  # a track across another net is reported
    _sch, board = example  # documents
    j1 = board.footprint("J1")  # header
    a = j1.pad_xy(j1.pads[0])  # +5V pad centre
    b = j1.pad_xy(j1.pads[3])  # GND pad centre
    board.tracks.append(Track(a, b, 0.25, "F.Cu", "+5V"))  # a +5V track straight through the GND pad
    rules = {d.rule for d in board.drc()}  # rules hit
    assert rules & {"short", "clearance"}  # caught


def test_pour_fills_with_clearance_and_no_holes(qtbot, example):  # GND pour on the bottom connects to the header and keeps clear of other nets
    from axiom.workspaces.pcb_board_view import BoardView  # board canvas
    _sch, board = example  # documents
    view = BoardView(board)  # canvas
    qtbot.addWidget(view)  # cleanup
    zone = view.pour_board("GND", "B.Cu")  # whole-board pour
    assert zone.fill  # copper was poured (J1 pin 4 is a GND through-hole pad)
    from shapely.geometry import Polygon  # geometry
    polys = [Polygon(p) for p in zone.fill]  # fill pieces
    assert all(not p.interiors for p in polys)  # stored without holes, like KiCad
    j1 = board.footprint("J1")  # header
    other = board.pad_shape(j1, j1.pads[0])  # +5V pad
    gap = min(p.distance(other) for p in polys)  # copper gap to it
    assert gap >= zone.clearance - 0.01  # clearance kept


def test_fracture_never_loops():  # holes that slits cannot open fall back to a straight split
    from shapely.geometry import box  # rectangles
    p = box(0, 0, 10, 10).difference(box(2, 2, 4, 4)).difference(box(2, 6, 4, 8)).difference(box(6, 3, 8, 5))  # three holes
    for depth in (0, 8):  # normal path and fallback path
        pieces = _fracture([p], depth)  # fracture
        assert all(not g.interiors for g in pieces)  # no holes left
        assert abs(sum(g.area for g in pieces) - p.area) < 0.01  # almost no copper lost


def test_board_save_load_round_trip(qtbot, example, tmp_path, lib):  # tracks, vias, zones and nets survive the KiCad file
    from axiom.workspaces.pcb_board_view import BoardView  # board canvas
    _sch, board = example  # documents
    view = BoardView(board)  # canvas
    qtbot.addWidget(view)  # cleanup
    view.auto_route()  # tracks
    view.pour_board("GND", "B.Cu")  # zone
    path = board.save(tmp_path / "ex.kicad_pcb")  # write
    again = Board.load(path, lib)  # read back
    assert len(again.tracks) == len(board.tracks) and len(again.vias) == len(board.vias) and len(again.zones) == 1  # same copper
    assert {(f.ref, p.number, p.net) for f in again.footprints for p in f.pads} == {(f.ref, p.number, p.net) for f in board.footprints for p in f.pads}  # same pad nets
    assert again.drc() == []  # still clean


@pytest.mark.skipif(not (Path(SYSTEM_PY).exists() and subprocess.run([SYSTEM_PY, "-c", "import pcbnew"], capture_output=True).returncode == 0), reason="KiCad's pcbnew Python module not installed (optional cross-check)")  # needs KiCad
def test_board_matches_kicad_pcbnew(qtbot, example, tmp_path):  # real KiCad reads the file with the same pad positions and nets
    from axiom.workspaces.pcb_board_view import BoardView  # board canvas
    _sch, board = example  # documents
    view = BoardView(board)  # canvas
    qtbot.addWidget(view)  # cleanup
    view.auto_route()  # tracks
    path = board.save(tmp_path / "ex.kicad_pcb")  # write
    script = ("import pcbnew, json, sys\n"  # KiCad side
              "b = pcbnew.LoadBoard(sys.argv[1])\n"  # load the board
              "print(json.dumps([[f.GetReference(), p.GetNumber(), p.GetNetname(), pcbnew.ToMM(p.GetPosition().x), pcbnew.ToMM(p.GetPosition().y)] for f in b.GetFootprints() for p in f.Pads()]))\n")  # pads
    out = subprocess.run([SYSTEM_PY, "-c", script, str(path)], capture_output=True, text=True, timeout=120, check=True).stdout  # run it
    kicad = {(r, n): (net, round(x, 3), round(y, 3)) for r, n, net, x, y in json.loads(out.strip().splitlines()[-1])}  # KiCad's view
    mine = {(f.ref, p.number): (p.net, round(f.pad_xy(p)[0], 3), round(f.pad_xy(p)[1], 3)) for f in board.footprints for p in f.pads}  # Axiom's view
    assert kicad == mine  # identical


def test_3d_meshes_and_own_step(example, tmp_path):  # 3D view groups and the STEP used when kicad-cli is missing
    _sch, board = example  # documents
    groups = board3d.board_meshes(board)  # (triangles, colour)
    assert groups[0][1] == "#1E6B33" and len(groups) > 10  # board first, then pads and bodies per part
    step = board3d.export_step(board, tmp_path / "board.step")  # own STEP writer
    text = step.read_text(encoding="utf-8", errors="replace")  # file text
    assert text.startswith("ISO-10303-21") and text.count("MANIFOLD_SOLID_BREP") == 1 + len(board.footprints)  # board plus one box per part


def test_spice_netlist_from_example(example):  # simulation link: parts with models go to ngspice
    sch, _board = example  # sheet
    text, skipped = sch.spice("LED driver", ".op")  # netlist
    assert "R1 " in text and "C1 " in text and ".op" in text  # passives included
    assert "J1" in skipped  # a connector has no model, and says so


# ---- workspace ---------------------------------------------------------------------------
@pytest.fixture  # main window with a fresh project
def window(qtbot, tmp_path, monkeypatch):  # qtbot comes from pytest-qt
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings folder
    ctx = AppContext(Project.create(tmp_path / "proj", "PCB test"), Settings(), ApiKeyStore(use_keyring=False))  # shared state
    win = MainWindow(ctx)  # build the window
    win.confirm_close = False  # no save dialog
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("pcb")  # Circuit and PCB
    return win  # ready


def test_workspace_draws_wires_like_a_person(window):  # click tools on the canvas: place, wire, power, then nets and ERC
    page = window.pages["pcb"]  # workspace
    sv = page.schematic  # schematic canvas
    sv.start_place("Axiom:R", "1k")  # pick a resistor
    sv.click(50.8, 50.8)  # drop it
    sv.cancel()  # stop placing
    sv.start_place("Axiom:LED")  # pick an LED
    sv.click(76.2, 50.8)  # drop it
    sv.cancel()  # stop placing
    page.place_wire()  # wire tool (P, W)
    for x, y in [(50.8, 54.61), (50.8, 58.42), (72.39, 58.42), (72.39, 50.8)]:  # R1 pin 2 round to D1 pin 1
        sv.click(x, y)  # corner
    sv.cancel()  # finish the wire
    sv.cancel()  # leave the tool
    sv.start_power("power:+3V3")  # supply port
    sv.click(50.8, 46.99)  # on R1 pin 1
    sv.start_power("power:GND")  # ground port
    sv.click(80.01, 50.8)  # on D1 pin 2
    sv.cancel()  # done
    nets = _sorted(page.sch.netlist())  # what got connected
    assert nets == {"+3V3": [("R1", "1")], "GND": [("D1", "2")], "Net-(D1-K)": [("D1", "1"), ("R1", "2")]}  # as drawn
    assert (window.ctx.project.folder / "pcb").exists()  # saved into the project as KiCad files


def test_workspace_full_flow_and_undo(window):  # example -> update PCB -> route -> DRC -> BOM -> CAD -> simulation, with undo
    page = window.pages["pcb"]  # workspace
    page.open_example()  # File > Open example
    assert page.sch_table.rowCount() == 10  # Navigator lists every part
    undo = window.ctx.project.undo  # shared undo stack
    page.active_route()  # Route > Auto-route (Shift+A)
    assert page.pcb.ratsnest() == [] and page.pcb.tracks  # routed
    assert page.run_drc() == []  # clean
    undo.undo()  # one step back
    assert not page.pcb.tracks and len(page.pcb.ratsnest()) == 14  # routing undone
    undo.redo()  # and forward again
    assert page.pcb.tracks  # back
    bom = page.show_bom()  # Reports > BOM
    assert sum(row["qty"] for row in bom) == 10  # every part counted
    names = {p.name if hasattr(p, "name") else getattr(p, "ref", "") for p in window.ctx.project.model.parts}  # project parts
    assert names  # BOM shared with the rest of the app
    step = page.push_to_cad()  # Tools > Push board to CAD
    assert step is not None and step.exists()  # STEP written into the project
    text = page.simulate()  # Design > Simulate
    assert "R1" in text and window.stack.currentWidget() is window.pages["sim"]  # netlist handed to Circuit simulation


def test_eco_dialog_free_update_and_messages(window):  # Update PCB lists changes in Messages
    page = window.pages["pcb"]  # workspace
    page.open_example()  # parts already on the board
    sch = page.sch  # sheet
    sch.place("Axiom:R", 101.6, 50.8, value="10k")  # a new part
    sch.annotate()  # R5
    changes = page.update_pcb(confirm=False)  # change order without the dialog
    assert any(c.action == "add" and c.target == "R5" for c in changes)  # new footprint added
    assert page.pcb.footprint("R5") is not None  # on the board


def test_roadmap_pane_and_doc_match():  # unfinished features are visible and the docs file is generated from the same list
    from axiom.workspaces import pcb_roadmap as rm  # roadmap data
    doc = ROOT / "docs" / "pcb_todo.md"  # checklist file
    assert doc.read_text(encoding="utf-8") == rm.markdown()  # file matches the data
    assert any(i.status == rm.PLANNED for i in rm.ROADMAP)  # planned items exist and are listed, never hidden


def test_roadmap_shown_in_workspace(window):  # Roadmap tab on the right
    page = window.pages["pcb"]  # workspace
    assert page.roadmap_tree.topLevelItemCount() >= 4  # one group per area


def test_modal_keys_follow_the_running_tool(window):  # the shortcut manager lets these keys through while a tool runs
    page = window.pages["pcb"]  # workspace
    sv, bv = page.schematic, page.board  # canvases
    assert sv.modal_keys() == [] and bv.modal_keys() == []  # idle: registry owns every key
    sv.start_place("Axiom:R")  # placing a part
    assert {"Space", "X", "Y"} <= set(sv.modal_keys())  # rotate and mirror reach the canvas
    sv.cancel()  # stop
    bv.set_tool("route")  # routing tool
    assert {"Space", "*", "2", "Shift+R", "Shift+W"} <= set(bv.modal_keys())  # routing keys reach the canvas
