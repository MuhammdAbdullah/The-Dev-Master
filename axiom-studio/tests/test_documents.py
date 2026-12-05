"""Documents and manufacturing tests (tested without a Windows GUI, offscreen Qt only)."""  # module purpose

import shutil  # copy fixtures
from pathlib import Path  # paths

import pytest  # test framework

from axiom.core.model import Part  # model records
from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines import manufacturing as mf  # engine
from axiom.engines.kicad import read_pcb  # board reader
from axiom.engines.step_writer import box, cylinder, write_step  # STEP writer
from axiom.ui.context import AppContext  # shared state
from axiom.workspaces.documents import Workspace  # workspace
from axiom.workspaces.registry import by_id  # specs
from axiom.workspaces.templates import load_robot_buggy  # RB-1 template

FIXTURES = Path(__file__).parent / "fixtures"  # test files


@pytest.fixture  # RB-1 project with the test board
def buggy(tmp_path):  # temporary folder
    p = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(p)  # parts, signals, robot
    shutil.copy(FIXTURES / "buggy.kicad_pcb", p.path("pcb/buggy.kicad_pcb"))  # board
    p.model.files["kicad_pcb"] = "pcb/buggy.kicad_pcb"  # recorded like the PCB workspace does
    return p  # project


def test_bom_groups_sources_and_revisions(buggy, tmp_path):  # grouping, sources, change marks
    pcb = read_pcb(buggy.path("pcb/buggy.kicad_pcb"))  # board
    lines = mf.build_bom(buggy.model, pcb)  # BOM
    drv = next(l for l in lines if l.value == "DRV8833")  # driver line
    assert drv.qty == 2 and drv.designators == ["U2", "U3"]  # grouped
    assert next(l for l in lines if l.value.startswith("N20")).source == "Bought-in"  # motors bought in
    assert any(l.designators == ["R1"] for l in lines)  # board-only part included
    rev = mf.save_revision(tmp_path / "rev", "r1", lines)  # snapshot
    buggy.cmd_add_part(Part("part-u9", "U9", "DRV8833", "Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm"))  # one more driver
    buggy.cmd_add_part(Part("part-c1", "C1", "100n", "Capacitor_SMD:C_0603_1608Metric"))  # new part
    _, prev = mf.latest_revision(rev.parent)  # last snapshot
    marked = mf.mark_changes(mf.build_bom(buggy.model, pcb), prev)  # compare
    assert next(l for l in marked if l.value == "DRV8833").changed == "changed"  # quantity changed
    assert next(l for l in marked if l.value == "100n").changed == "new"  # new line
    assert "Item,Qty" in mf.bom_csv(marked) and "100n" not in mf.bom_csv(marked, "Bought-in")  # CSV and filter


def test_pick_and_place_and_steps(buggy):  # placement file and build steps
    pcb = read_pcb(buggy.path("pcb/buggy.kicad_pcb"))  # board
    pnp = mf.pick_and_place_csv(pcb).splitlines()  # rows
    assert pnp[0].startswith("Designator") and any(r.startswith("U1,") for r in pnp)  # header and MCU
    steps = mf.build_steps(buggy.model, mf.build_bom(buggy.model, pcb), pcb)  # steps
    titles = [s.title for s in steps]  # titles
    assert titles[0] == "Order the bare board" and "Flash the firmware" in titles and titles[-1] == "Final test"  # order


def test_exploded_view_and_writers(buggy, tmp_path):  # assembly, explode, SVG, DXF, STEP
    items = mf.assembly_from_model(buggy.model, read_pcb(buggy.path("pcb/buggy.kicad_pcb")))  # bodies
    names = [i.name for i in items]  # names
    assert "base_link" in names and "left_wheel" in names and "PCB" in names  # robot + board
    wheel = next(i for i in items if i.name == "left_wheel")  # wheel
    assert wheel.pos == pytest.approx((40.0, 60.0, -10.0))  # joint offset in mm
    far = mf.explode(items, 2.0)  # exploded copies
    assert next(i for i in far if i.name == "left_wheel").pos[1] > 60.0  # moved outwards
    sheet = mf.exploded_sheet("RB-1", items, factor=1.0)  # drawing
    svg = mf.sheet_svg(sheet)  # SVG
    assert svg.count("<circle") == len(items) and "Parts list" in svg and "Limits:" in svg  # balloons, list, limits
    dxf = mf.sheet_dxf(mf.part_drawing("RB-1", "bracket", (80, 40, 3)))  # DXF
    assert dxf.startswith("0\nSECTION") and dxf.rstrip().endswith("EOF") and "80" in dxf  # valid shape and dimension
    step = mf.exploded_step(tmp_path / "a.step", "RB-1", items)  # STEP
    text = step.read_text()  # contents
    assert text.startswith("ISO-10303-21;") and text.count("MANIFOLD_SOLID_BREP") == len(items)  # one solid per body


def test_step_writer_reads_in_opencascade(tmp_path):  # optional: real CAD kernel check when gmsh (OpenCASCADE) is installed
    gmsh = pytest.importorskip("gmsh")  # skipped (and reported) when missing
    path = write_step(tmp_path / "t.step", "t", [box("b", (10, 20, 5)), cylinder("c", 3, 8, (30, 0, 0))])  # two solids
    gmsh.initialize()  # start
    try:  # always finalize
        gmsh.option.setNumber("General.Terminal", 0)  # quiet
        gmsh.model.occ.importShapes(str(path))  # read the STEP
        gmsh.model.occ.synchronize()  # update the model
        vols = sorted(gmsh.model.occ.getMass(3, t) for _, t in gmsh.model.getEntities(3))  # volumes
    finally:  # cleanup
        gmsh.finalize()  # stop
    assert vols[1] == pytest.approx(1000.0)  # box 10 x 20 x 5
    assert vols[0] == pytest.approx(223.62, rel=1e-3)  # 24-sided cylinder


def test_workspace_exports_and_goes_amber(qtbot, buggy):  # linked outputs
    ctx = AppContext(buggy, Settings(), ApiKeyStore(use_keyring=False))  # shared state
    ws = Workspace(by_id("docs"), ctx)  # workspace
    qtbot.addWidget(ws)  # cleanup
    assert ws.table.rowCount() >= 9  # BOM shown
    assert "Step 1." in ws.steps.toPlainText()  # steps shown
    assert ws.sheet_pick.count() == 1 + len(ws.items)  # exploded + one per body
    results = ws.export_all()  # export everything
    for oid in ("bom_csv", "pnp_csv", "build_md", "drawings_pdf", "assembly_dxf", "assembly_step"):  # local outputs
        assert results[oid] and results[oid][0].exists(), oid  # written
        assert ws.output_state(oid) == "up to date"  # fresh
    assert results["drawings_pdf"][0].read_bytes()[:4] == b"%PDF"  # real PDF
    buggy.cmd_add_part(Part("part-c9", "C9", "10u", "Capacitor_SMD:C_0805_2012Metric"))  # change the project
    assert ws.output_state("bom_csv") == "out of date"  # turns amber
    assert "▲" in ws.tree.topLevelItem(0).text(0)  # tree says so with a shape and a word
