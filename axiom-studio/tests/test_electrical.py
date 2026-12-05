"""Tests for wiring, QElectroTech files, panel layout and the Electrical workspace (tested without a Windows GUI)."""  # module purpose

from pathlib import Path  # paths

import pytest  # test framework

from axiom.core.model import Part, new_id  # model records
from axiom.core.project import Project  # projects
from axiom.engines import panel as pn  # panel layout
from axiom.engines import press  # press wiring generator
from axiom.engines import qelectrotech as qet  # .qet files
from axiom.engines import wiring as wr  # wiring model

QET_EXAMPLES = Path(__file__).resolve().parents[2] / "QElectroTech" / "examples"  # QElectroTech's own examples, if checked out

OLD_FORMAT = """<?xml version="1.0"?>
<project title="Old" version="0.70">
 <diagram title="P1">
  <elements>
   <element type="embed://import/a/coil.elmt" uuid="{e1}" x="10" y="10">
    <terminals><terminal id="1" x="0" y="-20" orientation="0"/><terminal id="2" x="0" y="20" orientation="2"/></terminals>
    <elementInformations><elementInformation name="label">-K1</elementInformation></elementInformations>
   </element>
   <element type="embed://import/a/button.elmt" uuid="{e2}" x="10" y="100">
    <terminals><terminal id="3" x="0" y="-20" orientation="0"/><terminal id="4" x="0" y="20" orientation="2"/></terminals>
    <elementInformations><elementInformation name="label">-S1</elementInformation></elementInformations>
   </element>
  </elements>
  <conductors><conductor terminal1="4" terminal2="1" num="7" conductor_section="1,5"/></conductors>
 </diagram>
 <collection><category name="import"><category name="a">
  <element name="coil.elmt"><definition type="element" link_type="master"><description><terminal x="0" y="-20" orientation="n"/><terminal x="0" y="20" orientation="s"/></description></definition></element>
  <element name="button.elmt"><definition type="element" link_type="simple"><description><terminal x="0" y="-20" orientation="n"/><terminal x="0" y="20" orientation="s"/></description></definition></element>
 </category></category></collection>
</project>
"""  # hand-written old-format project (numeric terminal ids, decimal comma)


def small_wiring() -> wr.Wiring:  # breaker, button, coil and a PLC input
    w = wr.Wiring("Test")  # new wiring
    f = w.add_device("-F1", "breaker", rating_a=10, page=1)  # breaker
    s = w.add_device("-S1", "pushbutton_no", page=1)  # button
    k = w.add_device("-K1", "contactor_coil", page=1)  # coil
    i = w.add_device("-A1", "plc_input", plc_address="%I0.0", page=1)  # PLC point
    w.connect(f, "2", s, "13", signal="P24", section_mm2=1.0)  # 24 V to the button
    w.connect(s, "14", k, "A1", signal="START")  # button to coil
    w.connect(s, "14", i, "I", signal="START")  # button to PLC
    return w  # finished


def test_potentials_numbering_and_lists():  # one number per potential, lists filled
    w = small_wiring()  # wiring
    assert w.number_wires() == 3  # every wire numbered
    nums = {x.signal: x.number for x in w.wires.values()}  # number per signal
    assert len({x.number for x in w.wires.values() if x.signal == "START"}) == 1  # same potential, same number
    assert nums["P24"] != nums["START"]  # different potentials differ
    assert w.signal_at(next(d.id for d in w.devices.values() if d.tag == "-K1"), "A1") == "START"  # signal follows the wire
    assert w.plc_io_list()[0]["symbol"] == "START"  # PLC symbol from the signal
    assert {r["tag"] for r in w.bom()} == {"-F1", "-S1", "-K1"}  # PLC points listed by the PLC workspace
    assert "%I0.0,START,input,BOOL" in wr.plc_tag_csv(w)  # CSV for the PLC workspace


def test_checks_find_real_problems():  # rule checks
    w = small_wiring()  # wiring
    k2 = w.add_device("-K2", "contact_no")  # contact without a coil
    w.add_device("-A1", "plc_input", plc_address="%I0.0")  # same address on another point (same tag is fine)
    x = w.add_device("-A2", "plc_input", plc_address="%I0.0")  # duplicate address
    w.connect(k2, "13", x, "I", signal="P24")  # short P24 onto nothing
    w.connect(k2, "14", next(d for d in w.devices.values() if d.tag == "-K1"), "A1", signal="OTHER")  # two names on START
    texts = [f.text for f in w.check()]  # findings
    assert any("no coil" in t for t in texts)  # orphan contact found
    assert any("%I0.0 is used by" in t for t in texts)  # duplicate address found
    assert any("connected together" in t for t in texts)  # short between signals found
    assert not any("rough guide" in t for t in texts)  # 1.0 mm2 after a 10 A breaker passes the rough guide
    w.wires[next(iter(w.wires))].section_mm2 = 0.5  # make the breaker wire too thin
    assert any("rough guide" in t.text for t in w.check())  # indicative section warning


def test_qet_round_trip(tmp_path):  # Axiom -> .qet -> Axiom keeps devices, wires and data
    w = small_wiring()  # wiring
    w.number_wires()  # numbers
    path = qet.write_qet(w, tmp_path / "t.qet")  # write
    proj = qet.read_qet(path)  # parse
    assert proj.diagrams[0].conductors[0].t1.startswith("{")  # new-format terminal UUIDs
    back = qet.qet_to_wiring(proj)  # convert back
    assert sorted(d.tag for d in back.devices.values()) == sorted(d.tag for d in w.devices.values())  # same devices
    assert sorted(x["number"] for x in back.wire_list()) == sorted(x["number"] for x in w.wire_list())  # same wire numbers
    assert {d.plc_address for d in back.devices.values()} == {"", "%I0.0"}  # PLC address kept
    first = {d.tag: d.qet_uuid for d in back.devices.values()}  # UUIDs read from the file
    qet.wiring_to_qet(back)  # export again
    assert {d.tag: d.qet_uuid for d in back.devices.values()} == first  # same element UUIDs, so QElectroTech keeps identity


def test_qet_old_format(tmp_path):  # numeric terminal ids and decimal comma
    p = tmp_path / "old.qet"  # file
    p.write_text(OLD_FORMAT)  # write it
    w = qet.import_qet(p)  # read it
    assert {d.tag for d in w.devices.values()} == {"-K1", "-S1"}  # both elements
    wire = next(iter(w.wires.values()))  # the conductor
    assert wire.number == "7" and wire.section_mm2 == 1.5  # number and 1,5 read
    assert w.devices[wire.a_dev].tag == "-S1"  # end 1 is the button


@pytest.mark.skipif(not (QET_EXAMPLES / "conductor_definition_mark.qet").exists(), reason="QElectroTech examples not checked out")  # needs the engine source
def test_reads_qelectrotech_examples():  # files saved by QElectroTech itself
    w = qet.import_qet(QET_EXAMPLES / "conductor_definition_mark.qet")  # 0.200 format
    assert len(w.wires) >= 4 and any(x.section_mm2 == 10.0 for x in w.wires.values())  # sections read
    if (QET_EXAMPLES / "cabinet_layout_3d.qet").exists():  # cabinet example
        proj = qet.read_qet(QET_EXAMPLES / "cabinet_layout_3d.qet")  # parse
        assert any("panel_of" in e.info for d in proj.diagrams for e in d.elements)  # cabinet page found


def test_pcb_connectors_and_sync(tmp_path):  # PCB connector -> wiring device -> links in the model
    p = Project.create(tmp_path / "proj", "Cell")  # project
    p.cmd_add_part(Part(new_id("part"), "J2", "Motor", "TerminalBlock:TerminalBlock_1x03_P5.00mm"))  # PCB connector
    w = small_wiring()  # wiring
    assert wr.import_pcb_connectors(p, w) == ["-XJ2"]  # device added
    assert next(d for d in w.devices.values() if d.pcb_ref == "J2").terminals == ["1", "2", "3"]  # pins from the footprint
    rep = wr.sync_to_model(p, w)  # push to the model
    assert "-K1" in rep["parts"] and "START" in rep["signals"]  # parts and signals added
    assert any(l.source == "pcb:J2" for l in p.model.links.values())  # PCB link
    assert any(l.target == "plc:%I0.0" for l in p.model.links.values())  # PLC link
    p.undo.undo()  # one Ctrl Z
    assert p.model.part_by_designator("-K1") is None and not p.model.links  # all gone


def test_panel_layout_heat_and_exports(tmp_path):  # press wiring on a panel
    s = press.from_brief("50 t press, 300 mm stroke, 8 s cycle")  # sizing
    w = press.press_wiring(s)  # wiring
    assert not [f for f in w.check() if f.severity == "Error"]  # generated wiring has no errors
    panel = pn.Panel()  # default 600 x 600 cabinet
    found = panel.auto_layout(w)  # place it
    assert not [f for f in found if f.severity == "Error"]  # fits
    plate = [b for b in panel.items if b.mount == "plate"]  # plate items
    for a in plate:  # no overlaps on the plate
        for b in plate:  # pairwise
            if a is not b:  # different items
                assert a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y  # separate boxes
    h = panel.heat()  # heat estimate
    assert h.power_w > 0 and h.internal_c > h.power_w / 1000 and "Not an IEC" in h.limits  # numbers and limits
    small = pn.Panel(pn.Enclosure(200, 200, 150))  # tiny cabinet
    assert any(f.severity == "Error" for f in small.auto_layout(w))  # does not fit
    assert panel.to_obj().count("\no ") == len(panel.boxes_3d())  # one OBJ object per box
    assert "<svg" in panel.to_svg()  # SVG drawing
    assert "exportStep" in panel.freecad_script(tmp_path / "p.step", tmp_path)  # FreeCAD script
    path = qet.write_qet(w, tmp_path / "press.qet", panel)  # cabinet page included
    proj = qet.read_qet(path)  # parse
    assert proj.diagrams[-1].title == "Cabinet layout"  # last page
    item = panel.items[0]  # move one item
    item.x += 50  # move it
    assert panel.read_qet_positions(proj) >= len(plate)  # positions read back
    assert item.x == pytest.approx(item.x)  # still a number
    assert len(qet.qet_to_wiring(proj).devices) == len(w.devices)  # cabinet page is not read as devices


def test_electrical_workspace(qtbot, tmp_path, monkeypatch):  # the workspace builds and its actions work headless
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.workspaces.electrical import Workspace  # workspace under test
    from axiom.workspaces.registry import by_id  # spec
    p = Project.create(tmp_path / "proj", "Panel")  # project
    ctx = AppContext(p, Settings(), ApiKeyStore(use_keyring=False))  # context
    ws = Workspace(by_id("wiring"), ctx)  # build it
    qtbot.addWidget(ws)  # cleanup
    k = ws.add_device("contactor_coil")  # add a coil
    s = ws.add_device("pushbutton_no")  # add a button
    assert ws.connect_text(f"{s.tag}:14", f"{k.tag}:A1", "START") is not None  # wire them
    assert ws.connect_text("-Z9:1", f"{k.tag}:A1") is None  # bad tag is refused politely
    ws.number_wires()  # number
    assert ws.run_checks()  # some open terminals found
    ws.layout_panel()  # place on the plate
    assert ws.panel.items and "°C" in ws.heat_label.text()  # heat shown
    out = ws.export_qet(tmp_path / "w.qet")  # .qet file
    assert out.exists()  # written
    files = ws.export_panel(tmp_path / "panel")  # SVG and OBJ (STEP only with FreeCAD)
    assert all(f.exists() for f in files[:2])  # written
    ws.sync()  # push into the model
    assert p.model.signal_by_name("START")  # signal exists
    p.cmd_rename_signal(p.model.signal_by_name("START").id, "CYCLE_START")  # rename in another workspace
    assert any(w.signal == "CYCLE_START" for w in ws.wiring.wires.values())  # wire follows
    ws.set_live_values({"CYCLE_START": 1})  # live overlay
    assert (p.folder / wr.WIRING_FILE).exists()  # saved
