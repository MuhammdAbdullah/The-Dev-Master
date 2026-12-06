"""Drawings from real geometry: hidden-line views, sections, details, dimensions, GD&T, BOM, sheets and PDF/DXF/SVG export (skipped when OCP is not installed)."""  # module purpose

import pytest  # test runner

from axiom.engines import cad_geom as g  # OCP check

pytestmark = pytest.mark.skipif(not g.have_occt(), reason="OpenCASCADE (OCP) not installed")  # needs real geometry


def _plate():  # 150 x 100 x 4 plate with four Ø3.2 holes on a 60 x 50 pattern
    from axiom.engines import cad_assembly as ca  # shapes
    return ca.component_shape(ca.Component("P", {"kind": "box", "size": [150, 100, 4], "holes": [[x, y, 3.2] for x in (-30, 30) for y in (-25, 25)]}))  # plate


def test_projection_is_exact_and_hides_lines():  # HLR of a plate: outline sizes and holes
    from axiom.engines import cad_drawing as cd  # drawings
    shape = _plate()  # model
    top = cd.project(shape, "Top")  # looking down
    x0, y0, x1, y1 = top.bbox()  # extent
    assert abs((x1 - x0) - 150) < 1e-6 and abs((y1 - y0) - 100) < 1e-6  # exact outline
    assert len([c for c in top.circles if c[3]]) == 4 and all(abs(c[2] - 1.6) < 1e-9 for c in top.circles)  # four visible holes, exact radius
    assert sorted((round(x), round(y)) for x, y, _ in top.centre_marks) == [(-30, -25), (-30, 25), (30, -25), (30, 25)]  # centre marks
    front = cd.project(shape, "Front")  # side on
    assert front.hidden  # hole walls are hidden lines in the front view
    fx0, fy0, fx1, fy1 = front.bbox()  # extent
    assert abs((fy1 - fy0) - 4) < 1e-6  # plate thickness


def test_section_hatching_and_detail_clip():  # section through the holes, and a clipped detail
    from axiom.engines import cad_drawing as cd  # drawings
    shape = _plate()  # model
    sec = cd.section(shape, (30.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))  # cut at x = 30 through two holes
    assert sec.hatch_loops  # cut face boundary
    hatch = cd.hatch_lines(sec.hatch_loops, 1.0)  # hatch at 1 mm
    assert hatch  # hatched
    total = sum(abs(b[0] - a[0]) * 2 ** 0.5 for a, b in hatch)  # hatch length (45 degree lines)
    assert total > 0  # something drawn
    pieces = cd.clip_to_circle([(-10.0, 0.0), (10.0, 0.0)], 0.0, 0.0, 5.0)  # line through a circle
    assert pieces == [[(-5.0, 0.0), (5.0, 0.0)]]  # clipped to the circle


def test_full_sheet_iso_with_annotations(tmp_path):  # views, section, detail, dimensions, GD&T and exports
    from axiom.engines import cad_drawing as cd  # drawings
    doc = cd.DrawingDoc(title="Plate", number="T-001", material="PLA", date="2026-12-06")  # ISO A3
    doc.add_standard_views()  # front, top, left, isometric
    doc.add_section("V1", 30.0)  # section A-A
    doc.add_detail("V2", 30, 25, 8, 4)  # detail B
    doc.dims.append(cd.DimSpec("V2", "horizontal", (-30, 25), (30, 25), 10.0, "±0.1"))  # hole pitch
    doc.gdt.append(cd.GdtSpec("V2", (30, 25), "position", 0.1, True, "M", ["A", "B"]))  # position frame
    doc.datums.append(cd.DatumSpec("V1", (-40, 0), "A"))  # datum A
    built = cd.build(doc, _plate())  # sheet
    texts = built.sheet.texts()  # every text
    assert "SECTION A-A" in texts and any(t.startswith("DETAIL B") for t in texts)  # captions
    assert "60 ±0.1" in texts and "150" in texts and "100" in texts  # measured from the model
    assert "4x Ø3.2 THRU" in texts  # hole callout
    assert "Ø0.1" in texts and "A" in texts and "B" in texts  # GD&T cells
    assert any("Not certified" in t for t in texts) and any(t.startswith("Limits:") for t in texts)  # honest notes
    assert built.scale_text == "1:2"  # auto scale for a 150 mm part on A3
    pv = built.views["V2"]  # top view
    assert pv.from_sheet(pv.to_sheet((12.0, -7.0))) == pytest.approx((12.0, -7.0))  # picking maps back
    front, top = built.views["V1"], built.views["V2"]  # projection alignment
    assert abs(front.sheet_xy[0] - top.sheet_xy[0]) < 1e-9 and front.sheet_xy[1] > top.sheet_xy[1]  # first angle: top view below the front view
    pdf = cd.to_pdf([built.sheet], tmp_path / "d.pdf")  # PDF
    from pypdf import PdfReader  # PDF reader
    page = PdfReader(str(pdf)).pages[0]  # first page
    assert abs(float(page.mediabox.width) - 420 * 72 / 25.4) < 0.01  # A3 landscape
    text = page.extract_text()  # text layer
    assert "SECTION A-A" in text and "Ø3.2" in text  # real text with the diameter sign
    dxf = cd.to_dxf(built.sheet)  # DXF
    assert "AC1009" in dxf and "HIDDEN" in dxf and "%%c3.2" in dxf  # R12, layers, diameter code
    svg = cd.to_svg(built.sheet)  # SVG
    assert svg.startswith("<svg") and "stroke-dasharray" in svg  # hidden lines dashed
    again = cd.DrawingDoc.load(doc.save(tmp_path / "d.json"))  # save and load
    assert again.gdt[0].datums == ["A", "B"] and again.views[4].kind == "section"  # kept


def test_ansi_sheet_with_bom_and_balloons():  # third-angle ANSI B, inches, balloons and BOM from the assembly
    from axiom.engines import cad_assembly as ca  # assemblies
    from axiom.engines import cad_drawing as cd  # drawings
    asm = ca.rb1_demo()  # buggy
    asm.solve()  # place parts
    parts = [(c.name, asm.placed_shape(c)) for c in asm.components]  # placed solids
    doc = cd.DrawingDoc(title="RB-1", number="A-1", sheet="ANSI B", standard="ANSI", units="in", balloons=True, bom=True)  # ANSI
    doc.add_standard_views()  # views
    built = cd.build(doc, g.occt_compound([s for _, s in parts]), parts, asm.bom())  # sheet
    texts = built.sheet.texts()  # every text
    assert "THIRD ANGLE PROJECTION" in texts and "DIMENSIONS ARE IN INCHES" in texts  # ANSI block
    assert "STANDOFF-M3x8" in texts and "PART NUMBER" in texts  # BOM table
    assert {str(i) for i in range(1, 7)} <= set(texts)  # balloons 1..6
    front, top = built.views["V1"], built.views["V2"]  # projection alignment
    assert front.sheet_xy[1] < top.sheet_xy[1]  # third angle: top view above the front view
    with pytest.raises(ValueError):  # unknown symbol
        cd.gdt_symbol(built.sheet, "wobble", 0, 0, 7)  # refused


def test_cad_workspace_drawing_tools(qtbot, tmp_path, monkeypatch):  # ribbon drawing tools in the real window
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    win = MainWindow(AppContext(Project.create(tmp_path / "proj", "Drawing test"), Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no save prompt
    qtbot.addWidget(win)  # cleanup
    win.open_workspace("cad")  # CAD
    page = win.pages["cad"]  # page
    assert page.run_command("Standard 3 views") == "ran"  # drawing of the chassis
    drw = page.drawing  # controller
    assert drw.built and page.view_stack.currentWidget() is drw.page  # sheet shown in the centre
    top = drw.built.views["V2"]  # top view
    drw.start("dim")  # Smart dimension
    drw._clicked(*top.to_sheet((-30.0, -25.0)))  # click near a hole centre (snaps)
    drw._clicked(*top.to_sheet((30.0, -25.0)))  # second hole
    assert len(drw.doc.dims) == 1 and abs(drw.doc.dims[0].p2[0] - drw.doc.dims[0].p1[0] - 60.0) < 1e-6  # 60 mm pitch measured
    drw.start("gdt")  # GD&T frame
    drw.add_pick("V2", (30.0, 25.0))  # on a hole
    assert drw.doc.gdt and "Flatness" not in drw.doc.gdt[0].characteristic  # frame added (default first symbol key)
    for kind in ("pdf", "dxf", "svg"):  # every export
        path = drw.export(kind)  # write
        assert path.endswith(kind) and (tmp_path / "proj" / "outputs" / f"RB1-CH-001.{kind}").exists()  # in outputs/
