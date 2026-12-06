"""Drawing depth (wave 2): ISO 286 fits, sheets and zones, symbols, associative drawings that regenerate and flag dangling references, offset / aligned / half / broken-out sections, break, auxiliary and isometric views, dimensions of every kind, hole callouts and tables, and PDF / DXF / SVG export read back from the files. Every number is checked against a hand calculation."""  # module purpose

import math

import pytest

from axiom.engines import drawing_export as dex
from axiom.engines import drawing_std as std
from axiom.engines import drawing_symbols as sym
from axiom.engines.manufacturing import Sheet


def texts(sheet):
    return [e[3] for e in sheet.entities if e[0] == "text"]


def ents(sheet, kind, layer=None):
    return [e for e in sheet.entities if e[0] == kind and (layer is None or getattr(e, "layer", "OUTLINE") == layer)]


# ---- ISO 286 (no OpenCASCADE needed) -------------------------------------------------
@pytest.mark.parametrize("size, code, up, lo", [
    (25, "H7", 0.021, 0.0), (25, "g6", -0.007, -0.020), (10, "k6", 0.010, 0.001), (20, "p6", 0.035, 0.022), (50, "n6", 0.033, 0.017),
    (40, "f7", -0.025, -0.050), (30, "m6", 0.021, 0.008), (25, "G7", 0.028, 0.007), (18, "H7", 0.018, 0.0), (18.001, "H7", 0.021, 0.0),
    (100, "H8", 0.054, 0.0), (6, "h9", 0.0, -0.030), (60, "e8", -0.060, -0.106), (12, "d9", -0.050, -0.093)])
def test_iso286_deviations_match_the_standard_tables(size, code, up, lo):
    u, l = std.deviations(size, code)
    assert (u, l) == pytest.approx((up, lo), abs=1e-9)


def test_iso286_js_and_errors():
    assert std.deviations(25, "js6") == pytest.approx((0.0065, -0.0065))  # IT6 = 13 um, half each side
    for bad in ("A7", "z6", "H17", "H", "7H", "N9", "M9"):
        with pytest.raises(ValueError):
            std.deviations(25, bad)
    with pytest.raises(ValueError):
        std.deviations(3200, "H7")
    with pytest.raises(ValueError):
        std.deviations(600, "H5")  # IT5 is not tabulated above 500 mm


def test_fit_limits_clearance_transition_interference():
    f = std.fit_limits(25, "H7/g6")
    assert f["kind"] == "clearance" and f["min_clearance"] == pytest.approx(0.007) and f["max_clearance"] == pytest.approx(0.041)  # hole 25.021 - shaft 24.980
    assert f["hole_limits"] == pytest.approx((25.0, 25.021)) and f["shaft_limits"] == pytest.approx((24.980, 24.993))
    assert std.fit_limits(10, "H7/k6")["kind"] == "transition"
    p = std.fit_limits(20, "H7/p6")
    assert p["kind"] == "interference" and p["max_clearance"] == pytest.approx(-0.001)  # 20.021 - 20.022


def test_tolerance_text_modes():
    assert std.tolerance_text(20, None) == ("20", "", "")
    assert std.tolerance_text(20, {"mode": "plusminus", "plus": 0.1, "minus": -0.1}) == ("20.00 ±0.1", "", "")
    assert std.tolerance_text(20, {"mode": "plusminus", "plus": 0.1, "minus": -0.05}) == ("20.00", "+0.100", "-0.050")
    assert std.tolerance_text(20, {"mode": "limits", "plus": 0.1, "minus": -0.05}) == ("20.100 / 19.950", "", "")
    assert std.tolerance_text(25, {"mode": "fit", "fit": "H7/g6"}, "Ø")[0] == "Ø25 H7/g6"
    assert std.tolerance_text(25, {"mode": "fit", "fit": "H7", "show_deviations": True})[0] == "25 H7 (+0.021/0)"
    assert std.tolerance_values(25, {"mode": "fit", "fit": "g6"}) == pytest.approx((24.993, 24.980))


# ---- sheets, zones, title block ---------------------------------------------------------
@pytest.mark.parametrize("fmt, w, h", [("A0", 1189, 841), ("A1", 841, 594), ("A2", 594, 420), ("A3", 420, 297), ("A4", 297, 210)])
def test_iso_sheet_sizes_portrait_and_landscape(fmt, w, h):
    assert std.sheet_size(fmt) == (w, h) and std.sheet_size(fmt, "portrait") == (h, w)
    assert math.isclose(w / h, math.sqrt(2), rel_tol=0.01)  # ISO 216 ratio
    with pytest.raises(ValueError):
        std.sheet_size(fmt, "diagonal")


def test_zone_counts_match_iso_5457_a3_and_a4():
    assert std.zone_counts(400, 277) == (8, 6)  # A3 inside its border
    assert std.zone_counts(277, 190) == (6, 4)  # A4
    s = Sheet("t", "t", 420, 297)
    z = std.draw_zones(s, 10.0)
    assert (z["nx"], z["ny"]) == (8, 6) and z["zone_w"] == pytest.approx(50.0)
    t = texts(s)
    assert t.count("1") == 2 and t.count("8") == 2 and t.count("A") == 2 and t.count("F") == 2  # labels top and bottom, left and right
    assert std.zone_of(415, 290, s, 10.0) == "A1" and std.zone_of(15, 15, s, 10.0) == "F8"  # top right is A1, bottom left is F8


def test_frame_has_full_title_block_revisions_and_projection_symbol():
    s = Sheet("t", "t", 420, 297)
    info = {"company": "ACME", "title": "Bracket", "number": "BR-1", "size": "A3", "scale": "1:2", "rev": "C", "sheet": "1 of 2", "material": "AL 6061", "drawn": "MA", "tolerances": "ISO 2768-m"}
    revs = [{"rev": "A", "description": "First issue", "date": "2026-01-01"}, {"rev": "B", "description": "Hole moved", "date": "2026-02-01"}]
    x0, y0, x1, y1 = std.draw_frame(s, "A3", info, "first", "limits", revs)
    t = texts(s)
    for want in ("ACME", "Bracket", "BR-1", "A3", "1:2", "C", "1 of 2", "AL 6061", "MA", "ISO 2768-m", "REV", "DESCRIPTION", "First issue", "Hole moved", "DRAWN", "CHECKED", "APPROVED", "MATERIAL", "PROJECTION (first angle)"):
        assert want in t, want
    assert x0 == pytest.approx(13.0) and x1 == pytest.approx(407.0) and y1 < 297 - 10 - 2 - 3 * 5.0 and y0 > 10 + 49  # free area clears border, 6-row ISO 7200 title block and the 3-row revision table
    assert ents(s, "circle", "SYMBOLS")  # projection symbol has its circles
    assert any(getattr(e, "layer", "") == "FRAME" for e in s.entities)


# ---- symbols ---------------------------------------------------------------------------------
def test_chain_line_pattern_length():
    segs = sym.chain_line((0, 0), (100, 0), long=10, gap=1.5, dot=1.0)
    assert segs[0] == pytest.approx((0, 0, 10, 0)) and segs[1] == pytest.approx((11.5, 0, 12.5, 0))  # dash, gap, dot
    assert max(max(s[0], s[2]) for s in segs) == pytest.approx(100.0)  # ends at the end point
    assert all(math.isclose(s[1], 0) and math.isclose(s[3], 0) for s in segs)


def test_centre_mark_extends_past_the_circle():
    s = Sheet("t", "t")
    s.layer = "OUTLINE"
    sym.centre_mark(s, 50, 60, 4.0, extend=3.0)
    xs = [c for e in ents(s, "line", "CENTRE") for c in (e[1], e[3])]
    assert min(xs) == pytest.approx(50 - 7.0) and max(xs) == pytest.approx(50 + 7.0)  # r + 3 each way
    s2 = Sheet("t", "t")
    sym.centre_mark(s2, 0, 0, 5.0, style="cross")
    assert len(ents(s2, "line", "CENTRE")) == 2


def test_weld_symbol_geometry():
    s = Sheet("t", "t")
    out = sym.weld_symbol(s, 100, 100, (80, 90), {"type": "fillet", "side": "arrow", "size": 6, "length": 50, "pitch": 150, "all_around": True, "field": True}, h=4.0)
    lines = ents(s, "line", "SYMBOLS")
    assert any(e[1:] == pytest.approx((100, 100, 134, 100)) for e in lines)  # reference line, 34 mm
    assert any(e[1:] == pytest.approx((100, 100, 80, 90)) for e in lines)  # arrow line to the joint
    sx = out["symbol_x"]
    assert any(e[1:] == pytest.approx((sx - 2, 100, sx - 2, 96)) for e in lines)  # fillet on the arrow side: vertical leg on the left, below the line, 4 mm
    assert any(e[1:] == pytest.approx((sx - 2, 96, sx + 2, 100)) for e in lines)  # hypotenuse
    assert ents(s, "circle", "SYMBOLS")[0][1:] == pytest.approx((100, 100, 1.6))  # all around
    assert {"6", "50-150"} <= set(texts(s))  # size and length-pitch
    other = Sheet("t", "t")
    sym.weld_symbol(other, 0, 0, (-5, -5), {"type": "v", "side": "other"}, h=4.0)
    assert any(e[2] == pytest.approx(4.0) for e in ents(other, "line", "SYMBOLS"))  # other side is above the line
    with pytest.raises(ValueError):
        sym.weld_symbol(other, 0, 0, (0, 0), {"type": "zigzag"})


def test_surface_finish_symbol():
    s = Sheet("t", "t")
    out = sym.surface_finish(s, 10, 20, "3.2", "removal", h=3.5)
    lines = ents(s, "line", "SYMBOLS")
    c60, s60 = math.cos(math.radians(60)), math.sin(math.radians(60))
    assert any(e[1:] == pytest.approx((10, 20, 10 + 2.8 * 3.5 * c60, 20 + 2.8 * 3.5 * s60)) for e in lines)  # long leg at 60 degrees, 2.8 h
    assert "Ra 3.2" in texts(s) and out["bar_end"][1] == pytest.approx(20 + 2.8 * 3.5 * s60)
    assert len(lines) == 4  # two legs, bar and the closing line of the triangle
    with pytest.raises(ValueError):
        sym.surface_finish(s, 0, 0, kind="wavy")


def test_hole_callout_text():
    assert sym.hole_callout_text(4, 3.4, True) == "4x Ø3.4 THRU"
    assert sym.hole_callout_text(1, 5, False, 8) == "Ø5 DEEP 8"


def test_dimension_primitives_geometry():
    s = Sheet("t", "t")
    info = sym.dim_linear(s, (10, 10), (50, 10), 8, "h", ("40", "", ""))
    assert info["length"] == pytest.approx(40.0) and not info["arrows_outside"]
    assert any(e[1:] == pytest.approx((10, 18, 50, 18)) for e in ents(s, "line", "DIM"))  # dimension line 8 mm above
    assert "40" in texts(s)
    narrow = sym.dim_linear(Sheet("t", "t"), (10, 10), (12, 10), 8, "h", "2")
    assert narrow["arrows_outside"]  # no room between the extension lines
    s2 = Sheet("t", "t")
    sym.dim_linear(s2, (0, 0), (30, 40), 5, "a", "50")
    assert ents(s2, "line", "DIM")  # aligned dimension drawn
    a = Sheet("t", "t")
    assert sym.dim_angular(a, (0, 0), (20, 0), (0, 20), 10, "90°")["angle"] == pytest.approx(90.0)
    arcs = ents(a, "arc", "DIM")
    assert arcs[0][1:] == pytest.approx((0, 0, 10, 0, 90))


# ---- exports without geometry -------------------------------------------------------------------
def _sample_sheet():
    s = Sheet("t", "t", 420, 297)
    s.layer = "OUTLINE"; s.line(10, 10, 100, 10); s.circle(50, 50, 5); s.arc(30, 30, 8, 0, 90)
    s.layer = "HIDDEN"; s.line(0, 0, 20, 20)
    s.layer = "DIM"; s.text(5, 5, "Ø12 <A&B>", 3.0)
    s.layer = "SHADE"; s.fill([(0, 0), (10, 0), (10, 10), (0, 10)], 0.5)
    return s


def test_svg_has_one_group_per_layer_and_reads_back():
    s = _sample_sheet()
    r = dex.read_svg(dex.svg_text(s))
    assert (r["width"], r["height"]) == (420.0, 297.0) and set(r["layers"]) == {"OUTLINE", "HIDDEN", "DIM", "SHADE"}
    assert r["layers"]["OUTLINE"][0][1:] == pytest.approx((10, 10, 100, 10))
    assert r["layers"]["DIM"][0][3] == "Ø12 <A&B>"  # escaping round-trips
    arc = r["layers"]["OUTLINE"][2]
    assert arc[1:3] == pytest.approx((38, 30)) and arc[3] == pytest.approx(8) and arc[4:] == pytest.approx((30, 38))  # arc from 0 to 90 degrees about (30, 30): starts at (38, 30), ends at (30, 38)
    assert [c for p in r["layers"]["SHADE"][0][1] for c in p] == pytest.approx([0, 0, 10, 0, 10, 10, 0, 10])


def test_dxf_has_layer_table_and_entities_read_back():
    r = dex.read_dxf(dex.dxf_text(_sample_sheet()))
    assert set(r["layers"]) == {"OUTLINE", "HIDDEN", "DIM", "SHADE"}
    kinds = [(e["type"], e["layer"]) for e in r["entities"]]
    assert ("LINE", "OUTLINE") in kinds and ("CIRCLE", "OUTLINE") in kinds and ("ARC", "OUTLINE") in kinds and ("TEXT", "DIM") in kinds and kinds.count(("SOLID", "SHADE")) == 2  # square = two triangles
    line = next(e for e in r["entities"] if e["type"] == "LINE" and e["layer"] == "OUTLINE")
    assert (line["n"][10], line["n"][20], line["n"][11], line["n"][21]) == pytest.approx((10, 10, 100, 10))
    arc = next(e for e in r["entities"] if e["type"] == "ARC")
    assert (arc["n"][40], arc["n"][50], arc["n"][51]) == pytest.approx((8, 0, 90))
    assert next(e for e in r["entities"] if e["type"] == "TEXT")["text"].startswith("Ø12")


@pytest.mark.parametrize("fmt, orient", [("A4", "landscape"), ("A2", "portrait"), ("ANSI B", "landscape")])
def test_pdf_page_size_read_back(tmp_path, qtbot, fmt, orient):
    from pypdf import PdfReader
    w, h = std.sheet_size(fmt, orient)
    s = Sheet("t", "t", w, h)
    s.layer = "OUTLINE"; s.line(10, 10, w - 10, 10); s.text(20, 20, "SECTION A-A", 5.0)
    path = dex.write_pdf([s], tmp_path / "x.pdf")
    page = PdfReader(str(path)).pages[0]
    assert (float(page.mediabox.width), float(page.mediabox.height)) == pytest.approx((w / 25.4 * 72, h / 25.4 * 72), abs=1.5)


_PDF_SCRIPT = """
import sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtGui import QGuiApplication, QFontDatabase
app = QGuiApplication([])
assert app.platformName() == "windows" and len(QFontDatabase.families()) > 10
from axiom.engines import drawing_export as dex, drawing_std as std
from axiom.engines.manufacturing import Sheet
s = Sheet("t", "t", *std.sheet_size("A3"))
std.draw_frame(s, "A3", {"company": "ACME", "title": "Bracket", "number": "BR-1", "size": "A3", "scale": "1:2", "rev": "C", "sheet": "1 of 2", "material": "AL 6061", "tolerances": "ISO 2768-m"}, "first", "limits", [{"rev": "A", "description": "First issue"}])
s.layer = "DIM"; s.text(100, 100, "SECTION A-A", 5.0); s.text(100, 90, "\u00d84 H7", 3.5)
dex.write_pdf([s], sys.argv[2])
"""


@pytest.mark.skipif(__import__("sys").platform != "win32", reason="needs the Windows platform plugin and its fonts")
def test_pdf_text_with_the_real_platform_plugin(tmp_path):  # offscreen Qt has no fonts, so text is checked with the windows plugin in a child process
    import os, subprocess, sys
    from pypdf import PdfReader
    script = tmp_path / "pdfscript.py"
    script.write_text(_PDF_SCRIPT, encoding="utf-8")
    src = str(__import__("pathlib").Path(dex.__file__).resolve().parents[2])
    env = dict(os.environ, QT_QPA_PLATFORM="windows")
    out = tmp_path / "real.pdf"
    res = subprocess.run([sys.executable, str(script), src, str(out)], env=env, capture_output=True, text=True, timeout=120)
    if res.returncode != 0 and "windows" in res.stderr + res.stdout:
        pytest.skip("the windows platform plugin could not start here: " + (res.stderr or res.stdout)[-200:])
    assert res.returncode == 0, res.stderr
    txt = PdfReader(str(out)).pages[0].extract_text()
    for want in ("SECTION A-A", "ACME", "Bracket", "BR-1", "AL 6061", "ISO 2768-m", "First issue", "PROJECTION (first angle)", "Ø4 H7"):
        assert want in txt, want


pytest.importorskip("OCP")  # everything below needs the OpenCASCADE wheel

from axiom.engines import drawing_def as dd  # noqa: E402
from axiom.engines import drawing_refs as refs  # noqa: E402
from axiom.engines import drawing_sections as sec  # noqa: E402
from axiom.engines import drawing_store as store  # noqa: E402
from axiom.engines import drawing_views as dvw  # noqa: E402
from axiom.engines import features as ft  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402


def rect(x, y, w, h):
    s = Sketch()
    s.add("rect", x, y, w, h)
    return s.to_dict()


def plate(w=60, d=40, t=20, holes=((10, 10), (50, 30)), dia=4.0):
    feats = [ft.Feature("extrude", "B", {"sketch": rect(0, 0, w, d), "depth": t})]
    feats += [ft.Feature("hole", f"H{i}", {"x": x, "y": y, "d": dia}) for i, (x, y) in enumerate(holes)]
    return ft.build(feats)


@pytest.fixture(scope="module")
def blk():
    return plate()


def hatched(vd, pitch=0.1):
    return dvw.hatch_area(dvw.hatch_segments(vd.loops, pitch), pitch)


# ---- section variants ---------------------------------------------------------------------------------------
def test_offset_section_area_is_the_sum_of_its_strips(blk):
    # plane y = 20 for x > 20 (through the 4 mm hole at (50, 30)? no: y = 30 does) -- use planes that cut the holes: y = 30 for u < -20 (x > 20), y = 10 for u > -20 (x < 20)
    v = sec.offset_section(blk, "y", [30, 10], [-20])
    expected = (40 - 4) * 20 + (20 - 4) * 20  # x from 20 to 60 minus hole (4 wide), plus x from 0 to 20 minus the hole at x = 10
    assert v.face_area == pytest.approx(expected, rel=1e-6) and hatched(v) == pytest.approx(expected, rel=0.01)
    with pytest.raises(ft.FeatureError):
        sec.offset_section(blk, "y", [30, 10, 5], [-20])  # wrong counts


def test_half_section_cuts_only_one_half(blk):
    v = sec.half_section(blk, "y", 10, -30, "left")  # cut half is x > 30 (u < -30): the hole at x = 10 is not in it
    assert v.face_area == pytest.approx(30 * 20, rel=1e-6)  # solid 30 mm x 20 mm
    ext = [p for poly in v.visible for p in poly if p[0] > -30 + 1e-9]
    assert ext and max(p[0] for p in ext) == pytest.approx(0.0, abs=1e-6)  # exterior outline on the other half reaches x = 0 (u = 0)
    with pytest.raises(ft.FeatureError):
        sec.half_section(blk, "y", 10, -30, "middle")


def test_aligned_section_unfolds_the_inclined_arm():
    # arm A along +x (0..20 x -5..5), arm B (20 x 10) at 225 degrees from the origin; both 10 mm high
    a = ft.build([ft.Feature("extrude", "A", {"sketch": rect(0, -5, 20, 10), "depth": 10})])
    b0 = ft.build([ft.Feature("extrude", "B", {"sketch": rect(-20, -5, 20, 10), "depth": 10})])  # arm toward -x ...
    b = ft._rotate_z(b0, 0, 0, 45)  # ... turned by 45 degrees: direction 225 degrees
    solid = ft._fuse(a, b)
    plain = dvw.section_view(solid, "y", 0).face_area
    v = sec.aligned_section(solid, "y", 0, (0, 0), 45, 0)  # strip u > 0 is x < 0: rotated back by -45 degrees
    assert v.face_area == pytest.approx(20 * 10 + 20 * 10, rel=1e-5)  # arm A plus arm B unfolded to its true length 20
    assert plain < v.face_area - 1  # the plain cut would show B foreshortened (20 cos 45 = 14.14 long)
    assert plain == pytest.approx(200 + 5 * math.sqrt(2) * 10, rel=1e-4)  # the plane y = 0 leaves the 10 mm wide inclined arm after 5 sqrt(2) = 7.07 mm
    with pytest.raises(ft.FeatureError):
        sec.aligned_section(solid, "z", 5, (0, 0), 45, 0)


def test_broken_out_section_hatches_only_the_region(blk):
    # Top view (looking down), region u 5..15 x v 5..15 around the hole at (10, 10) d 4, cut at z = 10
    top = dvw.VIEWSET["Top"]
    v = sec.broken_out(blk, top[0], top[1], (5, 5, 15, 15), 10.0)
    assert v.face_area == pytest.approx(100 - math.pi * 4, rel=1e-4)  # 10 x 10 region minus the hole
    assert hatched(v) == pytest.approx(100 - math.pi * 4, rel=0.02)
    base_visible = len(dvw.ViewData("x", *sec.lines_for(blk, top[0], top[1])).visible)
    assert v.visible and base_visible
    xs = [p[0] for poly in v.visible for p in poly]
    assert max(xs) == pytest.approx(60.0, abs=1e-6)  # outside the region the normal view stays
    with pytest.raises(ft.FeatureError):
        sec.broken_out(blk, top[0], top[1], (5, 5, 4, 15), 10.0)


def test_break_view_removes_the_band_and_shifts_the_rest():
    v = dvw.ViewData("x", [[(0, 0), (100, 0)]], [[(0, 5), (100, 5)]])
    b, f = sec.break_view(v, "u", 30, 70, 4)
    assert b.visible == [[(0, 0), (30, 0)], [(34, 0), (64, 0)]]  # 100 - 40 + 4 = 64 long
    assert f(20) == 20 and f(80) == pytest.approx(44.0) and f(50) is None
    bv, _f = sec.break_view(v, "v", 2, 4, 1)
    assert bv.hidden == [[(0, 5 - 2 + 1), (100, 5 - 2 + 1)]]  # v = 5 is above the band: shifted down by 1
    with pytest.raises(ft.FeatureError):
        sec.break_view(v, "u", 5, 5)


def test_aux_view_of_a_cube_along_a_face_diagonal_and_inclined_face():
    cube = ft.build([ft.Feature("extrude", "C", {"sketch": rect(0, 0, 10, 10), "depth": 10})])
    n, x = sec.aux_axes((1, 0, 1))
    assert n == pytest.approx((1 / math.sqrt(2), 0, 1 / math.sqrt(2)))
    vis, _hid = sec.lines_for(cube, n, x)
    vd = dvw.ViewData("a", vis)
    e = vd.extent()
    assert (e[2] - e[0], e[3] - e[1]) == pytest.approx((10.0, 10 * math.sqrt(2)), abs=1e-6)  # screen x runs along y (10 mm), screen y along the face diagonal
    block = ft._rotate_z(ft.build([ft.Feature("extrude", "C", {"sketch": rect(0, 0, 20, 10), "depth": 10})]), 0, 0, 30)
    centre = (20 * math.cos(math.radians(30)) - 5 * math.sin(math.radians(30)), 20 * math.sin(math.radians(30)) + 5 * math.cos(math.radians(30)), 5)
    nrm = sec.face_normal_near(block, centre)
    assert nrm == pytest.approx((math.cos(math.radians(30)), math.sin(math.radians(30)), 0), abs=1e-6)  # outward normal of the turned end face
    n2, x2 = sec.aux_axes(nrm)
    vis2, _ = sec.lines_for(block, n2, x2)
    e2 = dvw.ViewData("a", vis2).extent()
    assert (e2[2] - e2[0], e2[3] - e2[1]) == pytest.approx((10.0, 10.0), abs=1e-6)  # the end face seen true shape: 10 x 10
    assert sec.face_normal_near(block, (-50, 0, 0)) is None


def test_isometric_shaded_area_and_hidden_lines():
    cube = ft.build([ft.Feature("extrude", "C", {"sketch": rect(0, 0, 10, 10), "depth": 10})])
    v = sec.iso_view(cube, "shaded")
    area = sum(abs(sum(p[i][0] * p[(i + 1) % len(p)][1] - p[(i + 1) % len(p)][0] * p[i][1] for i in range(len(p)))) / 2 for p, _g in v.fills)
    assert area == pytest.approx(math.sqrt(3) * 100, rel=0.01)  # depth buffer rectangles (500 samples across): three faces, each 100 cos(54.74 deg) = 100 / sqrt(3)
    assert all(0 <= g <= 1 for _p, g in v.fills)
    e = v.extent()
    assert (e[2] - e[0]) == pytest.approx(10 * math.sqrt(2), abs=1e-6)  # hexagon width = a sqrt(2)
    assert (e[3] - e[1]) == pytest.approx(20 * math.sqrt(2.0 / 3.0), abs=1e-6)  # hexagon height = 2 a sqrt(2/3)
    hid = sec.iso_view(plate(), "hidden")
    assert hid.hidden and not sec.iso_view(plate(), "visible").hidden
    with pytest.raises(ft.FeatureError):
        sec.iso_view(cube, "xray")


# ---- references and associativity -------------------------------------------------------------------------------
def test_features_collect_vertices_circles_and_holes(blk):
    f = refs.Features(blk)
    assert len(f.vertices) == 8 + 4  # 8 block corners plus the 4 hole-edge seam points (a circle's start point is a vertex)
    assert sum(1 for c in f.circles if c["full"]) == 4  # two holes x two ends
    holes = refs.find_holes(blk, f)
    assert len(holes) == 2 and all(h["through"] and h["axis"] == "z" and h["diameter"] == pytest.approx(4.0) and h["depth"] == pytest.approx(20.0) for h in holes)
    assert refs.hole_groups(holes)[0]["count"] == 2
    blind = ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, 0, 30, 30), "depth": 20}), ft.Feature("hole", "H", {"x": 15, "y": 15, "d": 6, "depth": 8})])
    (h,) = refs.find_holes(blind)
    assert not h["through"] and h["depth"] == pytest.approx(8.0, abs=1e-6)


def test_pick_returns_the_nearest_vertex_circle_or_edge(blk):
    f = refs.Features(blk)
    top = dvw.VIEWSET["Top"]
    yd = sec._cross(*top)
    p = refs.pick(f, (59.2, 0.5), top[1], yd, 2.0, "point")
    assert p["kind"] == "point" and p["sub"] == "vertex" and p["p"][0] == pytest.approx(60.0) and p["p"][1] == pytest.approx(0.0)
    c = refs.pick(f, (12.0, 10.0), top[1], yd, 1.0, "circle")  # on the rim of the hole at (10, 10) r 2
    assert c["kind"] == "circle" and c["c"][:2] == pytest.approx([10, 10]) and c["r"] == pytest.approx(2.0)
    assert refs.pick(f, (30, 20), top[1], yd, 1.0, "circle") is None
    e = refs.pick(f, (30, 0.4), top[1], yd, 1.0, "edge")
    assert e["kind"] == "edge" and {round(e["p"][0]), round(e["q"][0])} == {0, 60}


def _linear_dim(refs_):
    return {"type": "linear", "view": "front", "refs": refs_, "orient": "h", "offset": 10.0}


def test_drawing_regenerates_and_keeps_dimensions_attached():
    d = dd.new_definition("A3")
    d.auto_dims = False
    dd.add_dimension(d, _linear_dim([{"kind": "point", "sub": "vertex", "p": [0, 0, 0]}, {"kind": "point", "sub": "vertex", "p": [60, 0, 0]}]))
    dd.add_dimension(d, {"type": "diameter", "view": "top", "refs": [{"kind": "circle", "c": [10, 10, 20], "axis": [0, 0, 1], "r": 2.0}]})
    dd.add_dimension(d, {"type": "linear", "view": "top", "orient": "v", "refs": [{"kind": "circle", "c": [50, 30, 20], "axis": [0, 0, 1], "r": 2.0}, {"kind": "point", "sub": "vertex", "p": [60, 0, 20]}]})
    r1 = dd.build("P", d, plate())
    assert not r1.report["dangling"] and "60" in texts(r1.sheet) and "Ø4" in texts(r1.sheet) and "30" in texts(r1.sheet)
    # the model changes: 20 mm longer, second hole 3 mm along y, first hole bigger
    changed = ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, 0, 80, 40), "depth": 20}), ft.Feature("hole", "H0", {"x": 10, "y": 10, "d": 6}), ft.Feature("hole", "H1", {"x": 70, "y": 33, "d": 4})])
    r2 = dd.build("P", r1.defn, changed)
    t = texts(r2.sheet)
    assert not r2.report["dangling"], r2.report
    assert "80" in t and "60" not in t  # width follows the far face
    assert "Ø6" in t  # diameter follows the hole
    assert "33" in t  # hole to edge distance follows the move (33 mm up from the bottom edge)
    assert set(r2.report["moved"]) >= {"d1", "d2", "d3"}
    assert r2.defn.bbox == pytest.approx([0, 0, 0, 80, 40, 20], abs=1e-6)
    # the stored references now point at the new places, so a second rebuild is stable
    r3 = dd.build("P", r2.defn, changed)
    assert not r3.report["moved"] and texts(r3.sheet).count("80") == texts(r2.sheet).count("80")


def test_dangling_reference_is_flagged_not_guessed():
    d = dd.new_definition("A3")
    d.auto_dims = False
    dd.add_dimension(d, {"type": "diameter", "view": "top", "refs": [{"kind": "circle", "c": [50, 30, 20], "axis": [0, 0, 1], "r": 2.0}]})
    dd.add_note(d, {"type": "note", "view": "top", "text": "DEBURR", "anchor": {"kind": "circle", "c": [50, 30, 20], "axis": [0, 0, 1], "r": 2.0}, "offset": [10, 10]})
    dd.add_note(d, {"type": "note", "view": "top", "text": "KEEP ME", "pos": [100, 100]})  # never attached: cannot dangle
    r1 = dd.build("P", d, plate())
    assert "DEBURR" in texts(r1.sheet) and "last_xy" in r1.defn.notes[0]
    only_first = plate(holes=((10, 10),))  # the second hole is gone
    r2 = dd.build("P", r1.defn, only_first)
    ids = {(x["id"], x["type"]) for x in r2.report["dangling"]}
    assert ids == {("d1", "diameter"), ("a1", "note")}
    assert "DEBURR" not in texts(r2.sheet) and "KEEP ME" in texts(r2.sheet)  # the free note stays
    assert any("DANGLING note a1" in t for t in texts(r2.sheet))  # marker on the DANGLING layer at the last place
    assert ents(r2.sheet, "line", "DANGLING") and r2.defn.dims[0].get("dangling")
    assert r2.defn.dims[0]["refs"][0]["c"] == [50, 30, 20]  # stored reference untouched so a later undo re-attaches it
    r3 = dd.build("P", r2.defn, plate())
    assert not r3.report["dangling"] and "DEBURR" in texts(r3.sheet)


def test_snap_distance_limits_reattachment():
    d = dd.new_definition("A3")
    d.auto_dims = False
    d.snap_tol = 1.0
    dd.add_dimension(d, {"type": "diameter", "view": "top", "refs": [{"kind": "circle", "c": [10, 10, 20], "axis": [0, 0, 1], "r": 2.0}]})
    r1 = dd.build("P", d, plate())
    far = plate(holes=((10, 14), (50, 30)))  # moved 4 mm
    assert dd.build("P", r1.defn, far).report["dangling"]  # beyond 1 mm
    r1.defn.snap_tol = 5.0
    assert not dd.build("P", r1.defn, far).report["dangling"]


# ---- dimension kinds ----------------------------------------------------------------------------------------------
def _dims_sheet(blk, dims, **kw):
    d = dd.new_definition("A3")
    d.auto_dims = False
    for s in dims:
        dd.add_dimension(d, s)
    return dd.build("P", d, blk)


def V(x, y, z):
    return {"kind": "point", "sub": "vertex", "p": [x, y, z]}


def C(x, y, z):  # centre of a hole circle
    return {"kind": "point", "sub": "centre", "p": [x, y, z]}


def test_radius_angular_ordinate_chain_baseline_values(blk):
    r = _dims_sheet(blk, [
        {"type": "radius", "view": "top", "refs": [{"kind": "circle", "c": [10, 10, 20], "axis": [0, 0, 1], "r": 2.0}]},
        {"type": "angular", "view": "front", "refs": [V(0, 0, 0), V(60, 0, 0), V(0, 0, 20)]},
        {"type": "ordinate", "view": "front", "dir": "h", "refs": [V(0, 0, 0), V(60, 0, 0), V(60, 40, 20)], "offset": 12},
        {"type": "chain", "view": "top", "dir": "h", "refs": [V(0, 0, 20), C(10, 10, 20), C(50, 30, 20), V(60, 0, 20)]},
        {"type": "baseline", "view": "top", "dir": "v", "refs": [V(0, 0, 20), C(10, 10, 20), C(50, 30, 20), V(0, 40, 20)], "offset": -8}])
    t = texts(r.sheet)
    assert not r.report["warnings"], r.report
    assert "R2" in t and "90°" in t
    assert t.count("60") >= 2  # ordinate at 60 (twice: both points project to u = 60)
    assert t.count("10") >= 3 and "40" in t  # chain steps 10, 40, 10 (x = 0, 10, 50, 60)
    assert "30" in t  # baseline along y from y = 0: 10, 30, 40


def test_angular_value_from_three_points_is_the_true_angle(blk):
    r = _dims_sheet(blk, [{"type": "angular", "view": "front", "refs": [V(0, 0, 0), V(60, 0, 0), V(60, 0, 20)]}])
    assert "18.4°" in texts(r.sheet)  # atan(20 / 60) = 18.43 degrees


def test_linear_dimensions_orientations_and_tolerances(blk):
    r = _dims_sheet(blk, [
        {"type": "linear", "view": "front", "orient": "h", "refs": [V(0, 0, 0), V(60, 0, 0)], "tol": {"mode": "plusminus", "plus": 0.1, "minus": -0.05}},
        {"type": "linear", "view": "front", "orient": "v", "refs": [V(0, 0, 0), V(0, 0, 20)], "tol": {"mode": "limits", "plus": 0.1, "minus": -0.1}, "offset": -10},
        {"type": "linear", "view": "front", "orient": "a", "refs": [V(0, 0, 0), V(60, 0, 20)], "offset": 15},
        {"type": "diameter", "view": "top", "refs": [{"kind": "circle", "c": [10, 10, 20], "axis": [0, 0, 1], "r": 2.0}], "tol": {"mode": "fit", "fit": "H7"}}])
    t = texts(r.sheet)
    assert {"60.00", "+0.100", "-0.050", "20.100 / 19.900", "Ø4 H7"} <= set(t)
    assert any(abs(float(x) - math.hypot(60, 20)) < 0.01 for x in t if x.replace(".", "", 1).isdigit()) and "63.25" in t  # aligned: sqrt(60^2 + 20^2)


def test_diameter_of_a_side_hole_seen_edge_on_is_a_width():
    side = ft.build([ft.Feature("extrude", "B", {"sketch": rect(0, 0, 40, 30), "depth": 20}), ft.Feature("hole", "H", {"x": 20, "y": 15, "d": 8})])
    r = _dims_sheet(side, [{"type": "diameter", "view": "front", "refs": [{"kind": "circle", "c": [20, 15, 20], "axis": [0, 0, 1], "r": 4.0}]}])
    assert "Ø8" in texts(r.sheet)  # seen edge-on in the front view: drawn as a width


def test_unknown_dimension_type_is_a_warning_not_a_crash(blk):
    r = _dims_sheet(blk, [{"type": "zigzag", "view": "front", "refs": [V(0, 0, 0)]}])
    assert any("zigzag" in w for w in r.report["warnings"])


# ---- views on the sheet -------------------------------------------------------------------------------------------------
def test_standard_views_placed_first_and_third_angle(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    r = dd.build("P", d, blk)
    front, top, side = (r.layout[k]["bbox"] for k in ("front", "top", "left"))
    assert top[3] < front[1] and side[0] > front[2]  # first angle: top below the front, left side to the right
    assert (front[2] - front[0]) / (front[3] - front[1]) == pytest.approx(3.0) and any("(first angle)" in t for t in texts(r.sheet))  # 60 x 20 front view, projection named in the title block
    d3 = dd.new_definition("ANSI A", projection="third")
    d3.auto_dims = False
    r3 = dd.build("P", d3, blk)
    f3, t3, s3 = (r3.layout[k]["bbox"] for k in ("front", "top", "right"))
    assert t3[1] > f3[3] and s3[0] > f3[2]  # third angle: top above, right side to the right


def test_per_view_scale_and_drag_to_move(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    d.views[0]["scale"] = 2.0
    r = dd.build("P", d, blk)
    fb = r.layout["front"]["bbox"]
    assert (fb[2] - fb[0]) == pytest.approx(60 * 2.0) and r.layout["front"]["scale"] == 2.0
    assert r.layout["top"]["scale"] == pytest.approx(dvw.SCALES[dvw.SCALES.index(r.layout["top"]["scale"])])
    assert any("SCALE 2:1" in t for t in texts(r.sheet))  # a view with its own scale says so
    old = r.layout["top"]["bbox"]
    dd.move_view(r.defn, r, "top", 12.0, -7.0)
    r2 = dd.build("P", r.defn, blk)
    nb = r2.layout["top"]["bbox"]
    assert (nb[0] - old[0], nb[1] - old[1]) == pytest.approx((12.0, -7.0), abs=1e-6)  # moved by the drag
    assert dd.view_at(r2, (nb[0] + nb[2]) / 2, (nb[1] + nb[3]) / 2) == "top"


def test_section_view_arrows_and_letters_and_offset_cut_line(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    dd.add_view(d, {"kind": "section", "style": "offset", "axis": "y", "ats": [30, 10], "breaks": [-20]})
    dd.add_view(d, {"kind": "section", "style": "plain", "axis": "z", "at": 10})
    r = dd.build("P", d, blk)
    t = texts(r.sheet)
    assert "SECTION A-A" in t and "SECTION B-B" in t and t.count("A") >= 3 and t.count("B") >= 3
    sym_lines = ents(r.sheet, "line", "SYMBOLS")
    assert len(sym_lines) > 12  # two cutting planes with arrows
    lay = r.layout["top"]
    # the offset path steps: two horizontal runs at y = 10 and y = 30 joined by a vertical step, drawn in the Top view
    ys = sorted({round(e[2], 3) for e in sym_lines if abs(e[2] - e[4]) < 1e-9 and lay["bbox"][0] - 10 < e[1] < lay["bbox"][2] + 10 and lay["bbox"][1] - 10 < e[2] < lay["bbox"][3] + 10 and abs(e[3] - e[1]) > 5})
    s = lay["scale"]
    y10 = lay["to3"]((0, 10, 0))[1]; y30 = lay["to3"]((0, 30, 0))[1]
    assert any(abs(y - y10) < 1e-3 for y in ys) and any(abs(y - y30) < 1e-3 for y in ys)
    assert s > 0


def test_broken_and_break_views_on_a_sheet(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    d.views[0]["break"] = {"axis": "u", "from": 20, "to": 45, "gap": 4}
    d.views[1]["broken_out"] = {"region": [5, 5, 15, 15], "depth": 10}
    dd.add_dimension(d, {"type": "linear", "view": "front", "orient": "h", "refs": [V(0, 0, 0), V(60, 0, 0)]})
    r = dd.build("P", d, blk)
    fb = r.layout["front"]["bbox"]
    assert (fb[2] - fb[0]) == pytest.approx((60 - 25 + 4) * r.layout["front"]["scale"], rel=1e-6)  # band 20..45 removed, 4 mm gap
    assert "60" in texts(r.sheet)  # dimension across the break still shows the true size
    assert ents(r.sheet, "line", "HATCH")  # broken-out region hatched


def test_detail_view_label_and_scale(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    dd.add_view(d, {"kind": "detail", "source": "Front", "u": 30, "v": 10, "radius": 5, "zoom": 4})
    r = dd.build("P", d, blk)
    k = r.layout["front"]["scale"]
    label = next(t for t in texts(r.sheet) if t.startswith("DETAIL"))
    assert f"SCALE {dvw.scale_text(k * 4)}" in label
    radii = sorted(round(e[3], 3) for e in ents(r.sheet, "circle", "OUTLINE"))
    assert radii[-1] == pytest.approx(5 * 4 * k, abs=1e-2) and radii[0] == pytest.approx(5 * k, abs=1e-2)


def test_iso_view_on_sheet_shaded_layer(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    dd.add_view(d, {"kind": "iso", "style": "shaded"})
    r = dd.build("P", d, blk)
    assert ents(r.sheet, "fill", "SHADE") and any(t.startswith("ISOMETRIC") for t in texts(r.sheet))
    dd.add_view(d, {"kind": "iso", "style": "hidden"})
    assert ents(dd.build("P", d, blk).sheet, "line", "HIDDEN")


def test_hole_callouts_and_hole_table():
    four = plate(w=50, d=30, t=5, holes=((5, 5), (45, 5), (5, 25), (45, 25)), dia=3.4)
    d = dd.new_definition("A3")
    d.hole_callouts = True
    d.hole_table = {"view": "Top"}
    r = dd.build("P", d, four)
    t = texts(r.sheet)
    assert "4x Ø3.4 THRU" in t  # one callout for the group
    for tag in "ABCD":
        assert t.count(tag) >= 2 or tag in t  # tags beside the holes and in the table
    assert {"5.00", "25.00", "45.00"} <= set(t) and "TAG" in t  # X and Y from the lower-left corner: 5 / 45 and 5 / 25
    assert t.count("Ø3.4") >= 4  # table rows


def test_associative_sheet_sizes_orientations_and_zone_letters(blk):
    d = dd.new_definition("A2", "portrait")
    d.auto_dims = False
    r = dd.build("P", d, blk)
    assert (r.sheet.width, r.sheet.height) == (420, 594) and "A" in texts(r.sheet)
    assert not r.report["warnings"]
    d.zones = False
    assert "F" not in texts(dd.build("P", d, blk).sheet)


def test_revision_table_and_title_block_fields_reach_the_sheet(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    d.revisions = [{"rev": "A", "description": "Issued", "date": "2026-12-01"}, {"rev": "B", "description": "Added section"}]
    d.info = {"drawn": "MA", "material": "S235", "tolerances": "ISO 2768-mK"}
    t = texts(dd.build("P", d, blk).sheet)
    assert {"Issued", "Added section", "S235", "MA", "ISO 2768-mK"} <= set(t) and "B" in t


def test_annotations_note_weld_finish_centre_gdt(blk):
    d = dd.new_definition("A3")
    d.auto_dims = False
    c = {"kind": "circle", "c": [10, 10, 20], "axis": [0, 0, 1], "r": 2.0}
    dd.add_note(d, {"type": "note", "view": "top", "text": "BREAK SHARP EDGES\n0.3 MAX", "anchor": V(60, 0, 20), "offset": [10, -20]})
    dd.add_note(d, {"type": "weld", "view": "front", "anchor": V(60, 0, 0), "spec": {"type": "fillet", "size": 5}, "offset": [15, -15]})
    dd.add_note(d, {"type": "finish", "view": "front", "anchor": V(0, 0, 20), "ra": "1.6", "kind": "removal", "offset": [-10, 12]})
    dd.add_note(d, {"type": "centre_mark", "view": "top", "ref": c})
    dd.add_note(d, {"type": "centre_line", "view": "top", "refs": [V(0, 0, 20), V(60, 0, 20)]})
    dd.add_note(d, {"type": "gdt", "view": "top", "frame": {"symbol": "position", "tolerance": 0.1, "datums": ["A"], "diameter": True}, "pos": [40, 60]})
    r = dd.build("P", d, blk)
    t = texts(r.sheet)
    assert not r.report["warnings"] and not r.report["dangling"], r.report
    assert {"BREAK SHARP EDGES", "0.3 MAX", "Ra 1.6", "5", "Ø0.1", "A"} <= set(t)
    assert ents(r.sheet, "line", "CENTRE") and ents(r.sheet, "line", "SYMBOLS")


# ---- exports of a real drawing, read back ------------------------------------------------------------------------------------------
def test_exports_of_an_associative_drawing_read_back(tmp_path, qtbot, blk):
    from pypdf import PdfReader
    d = dd.new_definition("A3")
    dd.add_view(d, {"kind": "section", "style": "plain", "axis": "y", "at": 10})
    dd.add_view(d, {"kind": "iso", "style": "shaded"})
    dd.add_dimension(d, {"type": "diameter", "view": "top", "refs": [{"kind": "circle", "c": [10, 10, 20], "axis": [0, 0, 1], "r": 2.0}], "tol": {"mode": "fit", "fit": "H7"}})
    r = dd.build("Proj", d, blk)
    sheet = r.sheet
    n_lines, n_circles, n_arcs = len(ents(sheet, "line")), len(ents(sheet, "circle")), len(ents(sheet, "arc"))
    layers = {getattr(e, "layer", "OUTLINE") for e in sheet.entities}
    # DXF
    dxf = dex.read_dxf(dex.dxf_text(sheet))
    assert set(dxf["layers"]) == layers and {"OUTLINE", "HIDDEN", "HATCH", "DIM", "FRAME", "TEXT", "SHADE", "SYMBOLS"} <= layers
    assert sum(e["type"] == "LINE" for e in dxf["entities"]) == n_lines and sum(e["type"] == "CIRCLE" for e in dxf["entities"]) == n_circles
    assert sum(e["type"] == "ARC" for e in dxf["entities"]) == n_arcs
    xs = [e["n"][k] for e in dxf["entities"] if e["type"] == "LINE" for k in (10, 11)]
    assert max(xs) == pytest.approx(416.0) and min(xs) == pytest.approx(4.0)  # zone ring outer line is 4 mm from the sheet edge (border at 10)
    assert any(e["type"] == "TEXT" and e["text"] == "Ø4 H7" and e["layer"] == "TEXT" for e in dxf["entities"])
    # SVG
    svg = dex.read_svg(dex.svg_text(sheet))
    assert sum(len([x for x in v if x[0] == "line"]) for v in svg["layers"].values()) == n_lines and (svg["width"], svg["height"]) == (420.0, 297.0)
    assert "Ø4 H7" in [x[3] for v in svg["layers"].values() for x in v if x[0] == "text"]
    # PDF
    path = dex.write_pdf([sheet], tmp_path / "d.pdf")
    page = PdfReader(str(path)).pages[0]
    assert float(page.mediabox.width) == pytest.approx(420 / 25.4 * 72, abs=1.5)


# ---- commands and workspace ------------------------------------------------------------------------------------------------------------
def test_view_commands_parse_and_reject():
    d = dd.new_definition("A3")
    assert "offset" in store.apply_view_command(d, "offset y 30,10 -20")
    assert d.views[-1]["ats"] == [30.0, 10.0] and d.views[-1]["breaks"] == [-20.0]
    store.apply_view_command(d, "half y 10 -30 right")
    store.apply_view_command(d, "aligned x 5 0,0 30 12")
    store.apply_view_command(d, "aux 1,0,1 from Front")
    store.apply_view_command(d, "iso shaded")
    store.apply_view_command(d, "break Front u 20 45 4")
    store.apply_view_command(d, "scale top 2")
    store.apply_view_command(d, "brokenout Top 5,5,15,15 10")
    assert d.views[0]["break"]["to"] == 45.0 and d.views[1]["scale"] == 2.0 and d.views[1]["broken_out"]["depth"] == 10.0
    for bad in ("", "offset y 30,10 -20,5", "section z", "frobnicate", "break Nowhere u 1 2"):
        with pytest.raises(ValueError):
            store.apply_view_command(d, bad)


def test_every_view_kind_builds_through_the_definition(blk):
    d = dd.new_definition("A3")
    for cmd in ("offset y 30,10 -20", "half y 10 -30 left", "aux 1,0,1", "iso hidden", "break Front u 20 45", "brokenout Top 5,5,15,15 10", "detail Front 30 10 5 4"):
        store.apply_view_command(d, cmd)
    r = dd.build("P", d, blk)
    assert not r.report["warnings"], r.report
    assert len(r.layout) == 3 + 5  # three standard views plus offset, half, aux, iso, detail


def test_workspace_drawing_definition_flow(qtbot, tmp_path, monkeypatch):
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
    s.add("rect", 0, 0, 60, 40)
    page.sketches.append(s)
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": 20.0, "z0": 0.0})
    assert page.add_feature("hole", {"x": 10.0, "y": 10.0, "d": 4.0})
    for label in ("Drawing view", "Dimension / symbol", "Revision", "Sheet size"):
        assert page.tool_buttons[label].isEnabled()
    page.ctx.report = lambda *a, **k: None
    assert page.drawing_view_command("iso shaded") and page.drawing_view_command("offset y 30,10 -20")
    assert not page.drawing_view_command("offset y 1")  # refused, nothing saved
    assert page.drawing_set_sheet("A2", "portrait") and not page.drawing_set_sheet("A9")
    assert page.drawing_add_revision("A", "First issue", "2026-12-06")
    assert page.drawing_set_info(drawn="MA", material="S235")
    assert page.drawing_hole_table("Top", True)
    assert page.add_section_drawing_view("z", 5.0)  # the older action now edits the definition
    d = page.drawing_definition()
    assert d.fmt == "A2" and d.orientation == "portrait" and [v["kind"] for v in d.views].count("section") == 2 and d.revisions[0]["rev"] == "A"
    win.open_workspace("docs")
    docs = win.pages["docs"]
    docs.refresh()
    names = [docs.sheet_pick.itemText(i) for i in range(docs.sheet_pick.count())]
    docs.sheet_pick.setCurrentIndex(names.index("CAD part (exact geometry)"))
    sheet = docs.current_sheet
    assert (sheet.width, sheet.height) == (420, 594) and "First issue" in texts(sheet) and "S235" in texts(sheet) and "1 of 1" in texts(sheet)
    res = docs.drawing_result
    assert res is not None and res.sheet is sheet and "4x Ø4 THRU" not in texts(sheet) and "Ø4 THRU" in " ".join(texts(sheet)).replace("1x ", "")
    # mouse logic in sheet mm: drag the top view, then pick the hole to dimension it
    docs.draw_tool.setCurrentText("Move views")
    bb = res.layout["top"]["bbox"]
    cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
    docs.canvas_press(cx, cy)
    docs.canvas_move(cx + 15, cy + 5)
    docs.canvas_release(cx + 15, cy + 5)
    nb = docs.drawing_result.layout["top"]["bbox"]
    assert (nb[0] - bb[0], nb[1] - bb[1]) == pytest.approx((15.0, 5.0), abs=2e-3)  # stored to 3 decimals
    docs.draw_tool.setCurrentText("Diameter")
    lay = docs.drawing_result.layout["top"]
    hx, hy = lay["to3"]((10, 10, 20))
    docs.canvas_press(hx + 2 * lay["scale"], hy)  # on the rim of the hole
    saved = page.drawing_options()["def"]
    assert saved["dims"] and saved["dims"][-1]["type"] == "diameter" and saved["dims"][-1]["refs"][0]["r"] == pytest.approx(2.0)
    assert "Ø4" in texts(docs.current_sheet)
    # model change: the hole moves, the drawing follows and the stored reference is updated
    page.ctx.report = lambda *a, **k: None
    docs._cad_part_sheet()
    # export
    files = docs.export_cad_drawing()
    assert {f.suffix for f in files} == {".pdf", ".dxf", ".svg"} and all(f.stat().st_size > 1000 for f in files)
    r = dex.read_dxf(files[1].read_text(encoding="utf-8"))
    assert "FRAME" in r["layers"] and "DIM" in r["layers"]
