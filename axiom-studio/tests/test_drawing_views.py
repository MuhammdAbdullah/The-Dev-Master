"""Section views, detail views, automatic dimensions, GD&T frames, ANSI sheets and the assembly BOM, checked against hand calculations."""  # module purpose

import math  # hand calculations
from types import SimpleNamespace  # stand-in components

import pytest  # test framework

from axiom.engines import drawing_bom as bom  # BOM
from axiom.engines import drawing_gdt as gdt  # GD&T
from axiom.engines import fasteners as fst  # designations
from axiom.engines import manufacturing as mf  # sheets


def texts(sheet):  # all text entities
    return [e[3] for e in sheet.entities if e[0] == "text"]


# ---- GD&T (no geometry engine needed) ----------------------------------------------
def test_gdt_frame_cells_and_text():
    sheet = mf.Sheet("t", "n")
    w = gdt.feature_control_frame(sheet, 10, 10, "position", 0.1, ["a", "B"], diameter=True, modifier="MMC")
    assert w == pytest.approx(7 + max(7, 2.2 * len("Ø0.1(M)") + 3) + 14)  # symbol + tolerance + two datum cells
    assert {"Ø0.1(M)", "A", "B"} <= set(texts(sheet))  # tolerance field and datum letters
    assert sum(e[0] == "circle" for e in sheet.entities) == 1  # position symbol circle
    flat = mf.Sheet("t", "n")
    gdt.feature_control_frame(flat, 0, 0, "flatness", 0.05)
    assert "0.05" in texts(flat)


@pytest.mark.parametrize("args", [("flatness", 0.05, ["A"]), ("perpendicularity", 0.1, []), ("position", 0, ["A"]), ("bogus", 0.1, []), ("flatness", 0.1, [], True), ("position", 0.1, ["AB"]), ("position", 0.1, list("ABCD"))])
def test_gdt_rejects_bad_frames(args):
    with pytest.raises(ValueError):
        gdt.feature_control_frame(mf.Sheet("t", "n"), 0, 0, *args)


def test_every_symbol_draws():
    for s in gdt.SYMBOLS:
        sh = mf.Sheet("t", "n")
        gdt.draw_symbol(sh, s, 0, 0, 7)
        assert sh.entities  # something drawn


# ---- BOM ---------------------------------------------------------------------------
def comps(*sources):
    return [SimpleNamespace(name=f"C{i}", source=s) for i, s in enumerate(sources)]


def test_bom_groups_fasteners_by_designation():
    screw = fst.source_key("screw", "M3", 10)
    rows = bom.assembly_bom(comps("part", screw, fst.source_key("nut", "M3"), screw, "chassis", fst.source_key("screw", "M4", 12), screw, "cad/bracket.step", "part"))
    by = {r.designation: r for r in rows}
    assert by[fst.designation("screw", "M3", 10)].quantity == 3  # three identical screws
    assert by[fst.designation("screw", "M4", 12)].quantity == 1 and by[fst.designation("nut", "M3")].quantity == 1
    assert by["Feature part (CAD)"].quantity == 2 and by["bracket"].quantity == 1 and by["Chassis (RB-1)"].quantity == 1
    assert sum(r.quantity for r in rows) == 9  # every component counted once
    assert [r.item for r in rows] == list(range(1, len(rows) + 1))  # numbered
    assert [r.kind for r in rows] == ["part"] * 3 + ["fastener"] * 3  # parts first, then fasteners
    assert 'Socket head cap screw ISO 4762 M3x10",3,fastener' in bom.bom_csv(rows)


def test_bom_sheet_has_table_text():
    rows = bom.assembly_bom(comps("part", fst.source_key("washer", "M5"), fst.source_key("washer", "M5")))
    t = texts(bom.bom_sheet("P", "assembly", rows))
    assert {"Item", "Designation", "Qty", "Plain washer ISO 7089 M5", "2"} <= set(t)


# ---- everything below needs OpenCASCADE --------------------------------------------
pytest.importorskip("OCP")  # the geometry tests need the OpenCASCADE wheel

from axiom.engines import drawing_views as dv  # engine under test
from axiom.engines import features as ft  # to build the shapes
from axiom.engines.sketch import Sketch  # sketches


def rect(x, y, w, h):  # sketch dict with one rectangle
    s = Sketch()  # sketch
    s.add("rect", x, y, w, h)  # outline
    return s.to_dict()  # saved form


@pytest.fixture(scope="module")  # build once
def block():  # 10 x 20 x 30 block with a 4 mm hole through z at (3, 10)
    return ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, 0, 10, 20), "depth": 30}), ft.Feature("hole", "H", {"x": 3, "y": 10, "d": 4})])


@pytest.mark.parametrize("axis, at, area", [("z", 15, 10 * 20 - math.pi * 2 ** 2), ("y", 10, 10 * 30 - 4 * 30), ("x", 3, 20 * 30 - 4 * 30), ("x", 8, 20 * 30)])
def test_section_hatch_area_equals_section_area(block, axis, at, area):  # hand area of the cut: plate minus the hole
    v = dv.section_view(block, axis, at)  # cut face
    assert v.face_area == pytest.approx(area, rel=1e-4)  # OpenCASCADE face area matches hand calculation
    pitch = 0.1  # fine hatch
    hatched = dv.hatch_area(dv.hatch_segments(v.loops, pitch), pitch)  # total hatch length x pitch
    assert hatched == pytest.approx(area, rel=0.01)  # the hatch covers the section and nothing else


def test_section_outside_the_part_is_an_error(block):
    with pytest.raises(ft.FeatureError):
        dv.section_view(block, "z", 99)


def test_detail_scale_factor_and_clipping():
    src = dv.ViewData("v", [[(0.0, 0.0), (2.0, 0.0)], [(10.0, 10.0), (11.0, 10.0)]])  # one line inside the circle, one far away
    d = dv.detail_view(src, (1.0, 0.0), 5.0, 4.0)  # circle r 5 at (1, 0), 4x
    assert len(d.visible) == 1  # the far line is cut away
    a, b = d.visible[0][0], d.visible[0][-1]
    assert math.hypot(b[0] - a[0], b[1] - a[1]) == pytest.approx(2.0 * 4.0)  # 2 mm line becomes 8 mm
    assert a == pytest.approx((-4.0, 0.0))  # relative to the circle centre, enlarged
    run = dv.clip_segment((-10, 0), (10, 0), (0, 0), 3)  # a chord through the centre
    assert math.hypot(run[1][0] - run[0][0], run[1][1] - run[0][1]) == pytest.approx(6.0)  # diameter


def test_detail_sheet_label_states_scale(block):
    sheet = dv.build_drawing("P", "Blk", block, fmt="A3", details=[{"view": "Front", "u": 5, "v": 15, "radius": 4, "zoom": 4}], dims=False)  # one detail
    label = next(t for t in texts(sheet) if t.startswith("DETAIL"))  # label
    k = float(sheet.scale.split(":")[0]) if sheet.scale.endswith(":1") else 1 / float(sheet.scale.split(":")[1])  # base scale
    assert f"SCALE {dv.scale_text(k * 4)}" in label  # base scale times the zoom
    radii = sorted(round(e[3], 3) for e in sheet.entities if e[0] == "circle")  # source circle and detail boundary
    assert radii[-1] == pytest.approx(4 * 4 * k, abs=1e-2) and radii[0] == pytest.approx(4 * k, abs=1e-2)  # detail circle is 4x the source circle


def test_section_sheet_has_hatch_labels_and_cut_line(block):
    sheet = dv.build_drawing("P", "Blk", block, sections=[{"axis": "z", "at": 15}], dims=False)  # section A-A
    assert "SECTION A-A" in texts(sheet) and texts(sheet).count("A") >= 2  # title and the two ends of the cutting plane
    hatch = [e for e in sheet.entities if e[0] == "line" and abs(abs(e[3] - e[1]) - abs(e[4] - e[2])) < 1e-6 and abs(e[3] - e[1]) > 0.1]  # 45 degree lines
    assert len(hatch) > 10  # many hatch lines


def test_model_dimensions_sizes_and_hole(block):
    info = dv.model_dimensions(block)
    assert (info["width"], info["depth"], info["height"]) == pytest.approx((10, 20, 30), abs=1e-3)  # bounding sizes
    (hole,) = [h for h in info["holes"] if h["view"] == "Top"]  # the through hole seen from above
    assert hole["diameter"] == pytest.approx(4.0)
    assert (hole["from_left"], hole["from_bottom"]) == pytest.approx((3.0, 10.0), abs=1e-3)  # position from the part's edges


def test_sheet_dimension_texts(block):
    t = texts(dv.build_drawing("P", "Blk", block, dims=True))
    assert {"10", "20", "30", "Ø4", "3"} <= set(t)  # sizes, hole diameter, hole position


@pytest.mark.parametrize("fmt, w, h", [("A3", 420, 297), ("ANSI A", 279.4, 215.9), ("ANSI B", 431.8, 279.4), ("ANSI C", 558.8, 431.8), ("ANSI D", 863.6, 558.8)])
def test_sheet_sizes_and_frame(block, fmt, w, h):
    sheet = dv.build_drawing("P", "Blk", block, fmt=fmt)
    assert (sheet.width, sheet.height) == (w, h)  # sizes in mm
    m = 10.0 if fmt == "A3" else 12.7  # border margin
    assert any(e[0] == "line" and e[1:] == pytest.approx((m, m, w - m, m)) for e in sheet.entities)  # border bottom edge
    xs = [c for e in sheet.entities if e[0] == "line" for c in (e[1], e[3])]
    ys = [c for e in sheet.entities if e[0] == "line" for c in (e[2], e[4])]
    assert min(xs) >= m - 1e-9 and max(xs) <= w - m + 1e-9 and min(ys) >= m - 1e-9 and max(ys) <= h - m + 1e-9  # everything inside the frame
    assert any(fmt in t for t in texts(sheet))  # size named in the title block


def test_ansi_defaults_to_third_angle_and_unknown_format_fails(block):
    assert any("Third-angle" in t for t in texts(dv.build_drawing("P", "Blk", block, fmt="ANSI A")))
    assert any("First-angle" in t for t in texts(dv.build_drawing("P", "Blk", block, fmt="A3")))
    with pytest.raises(ft.FeatureError):
        dv.new_sheet("x", "y", "ANSI E")


def test_sheet_with_gdt_says_annotation_only(block):
    frames = [{"symbol": "flatness", "tolerance": 0.05}, {"symbol": "perpendicularity", "tolerance": 0.1, "datums": ["A"], "view": "Front", "at": (0, 0)}]
    sheet = dv.build_drawing("P", "Blk", block, frames=frames, datums=[{"letter": "A", "view": "Front", "at": (5, 0)}])
    assert "GD&T (annotation only)" in texts(sheet) and any("annotations only" in t for t in texts(sheet))  # tag and limits note


def test_ribbon_drawing_tools_save_options_and_documents_uses_them(qtbot, tmp_path, monkeypatch):
    from axiom.core.project import Project
    from axiom.core.settings import ApiKeyStore, Settings
    from axiom.ui.context import AppContext
    from axiom.ui.main_window import MainWindow
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))
    win = MainWindow(ctx)
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    page = win.pages["cad"]
    s = Sketch(name="Sketch 1")
    s.add("rect", -20, -15, 40, 30)
    page.sketches.append(s)
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": 10.0, "z0": 0.0})
    for label in ("Section (drawing)", "Detail view", "GD&T", "Sheet format", "Auto dimensions", "BOM table"):
        assert page.tool_buttons[label].isEnabled()  # wired, not planned
    answers = iter(["z, 5", "Front, 0, 5, 4, 3", "perpendicularity, 0.1, A", "ANSI B"])
    monkeypatch.setattr(page, "_ask_text", lambda *a: next(answers))
    for label in ("Section (drawing)", "Detail view", "GD&T", "Sheet format"):
        page.tool_buttons[label].click()
    page.tool_buttons["Auto dimensions"].click()
    opts = page.drawing_options()
    assert opts["sections"] == [{"axis": "z", "at": 5.0}] and opts["fmt"] == "ANSI B" and opts["dims"] is True
    assert opts["details"][0]["zoom"] == 3.0 and opts["frames"][0]["datums"] == ["A"]
    page.ctx.report = lambda *a, **k: None  # rejections are reported, not raised
    assert not page.add_gdt_frame("flatness", 0.1, ["A"])  # form tolerance with a datum is rejected
    assert not page.add_section_drawing_view("w", 1.0)
    page.add_fastener("screw", "M3", 10.0)
    page.add_fastener("screw", "M3", 10.0, x=20.0)
    win.open_workspace("docs")
    docs = win.pages["docs"]
    docs.refresh()
    names = [docs.sheet_pick.itemText(i) for i in range(docs.sheet_pick.count())]
    assert names[-2:] == ["CAD part (exact geometry)", "CAD assembly BOM (with fasteners)"]
    docs.sheet_pick.setCurrentIndex(len(names) - 2)
    sheet = docs.current_sheet
    assert (sheet.width, sheet.height) == (431.8, 279.4) and "SECTION A-A" in texts(sheet)  # drawn with the saved options
    docs.sheet_pick.setCurrentIndex(len(names) - 1)
    assert "Socket head cap screw ISO 4762 M3x10" in texts(docs.current_sheet) and "2" in texts(docs.current_sheet)


def test_pdf_pages_match_sheet_sizes(tmp_path, qtbot):  # ANSI A page is 279.4 x 215.9 mm (792 x 612 pt), A3 is 420 x 297 mm
    import re
    a = dv.new_sheet("a", "a", "ANSI A")
    b = dv.new_sheet("b", "b", "A3")
    path = mf.sheet_pdf([a, b], tmp_path / "x.pdf")
    boxes = [tuple(float(v) for v in m) for m in re.findall(rb"/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)", path.read_bytes())]
    assert len(boxes) == 2
    assert boxes[0] == pytest.approx((279.4 / 25.4 * 72, 215.9 / 25.4 * 72), abs=1.5)
    assert boxes[1] == pytest.approx((420 / 25.4 * 72, 297 / 25.4 * 72), abs=1.5)
