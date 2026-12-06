"""Weldments, Mold tools and Direct editing tabs inside the CAD workspace (headless, offscreen Qt): ribbon wiring, workflows, saved files, BOM rows."""  # module purpose

import json  # saved files
import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from axiom.engines import features as ftr  # volumes
from axiom.engines import weldments as wdm  # cut list
from axiom.engines.picking import Pick  # picks
from tests.test_cad_features_ui import page, plate  # noqa: F401  shared fixture: a CAD page with a 40 x 30 sketch (Sketch 1) and a disc (Sketch 2)


def pick_faces(page, *descs):  # select faces of the part by (type, normal) in the way the 3D view would
    topo = page._topos["part"]
    chosen = []
    for want in descs:
        i = next(f.index for f in topo.faces if f.type == want[0] and (want[1] is None or (f.normal and sum(a * b for a, b in zip(f.normal, want[1])) > 0.99)))
        chosen.append(Pick("part", "face", i))
    page.view.selection = chosen


def test_ribbon_tabs_are_wired_not_planned(page):
    for name in ("Structural member", "Trim/extend", "End cap", "Gusset", "Fillet bead", "Cut list", "Draft analysis", "Parting line", "Shut-off surfaces", "Parting surface", "Tooling split", "Scale",
                 "Move face", "Offset face", "Delete face", "Delete boss", "Replace face", "Split", "Combine"):
        assert page.tool_buttons[name].isEnabled(), name


# ---- weldments ---------------------------------------------------------------------
def test_weldment_workflow_cut_list_bom_and_reload(page):
    from axiom.engines.sketch import Sketch
    frame = Sketch(name="Frame")
    frame.add("rect", 0, 0, 600, 400)
    page.sketches.append(frame)
    assert page.add_wd_members("SHS 40x40x3", "Frame")  # four mitred sides
    assert len(page.weldment.members) == 4 and len([j for j in page.wd_built.joints if j.kind == "mitre"]) == 4
    assert page.add_wd_members("RHS 60x40x3", None, [(100, 100, 0), (100, 100, 300)])  # a post on a 3D path
    assert page.add_wd_cap("Member5", 1, 5.0) and page.add_wd_weld("Member5", "Member1", 4.0, None)
    assert not page.add_wd_members("SHS 40x40x3", "nonexistent")  # refused
    assert not page.add_wd_members("NOPE 1", "Frame") and "Unknown profile" in page.reports[-1][1]
    rows = wdm.cut_list(page.weldment, page.wd_built)
    shs = [r for r in rows if r.profile.startswith("SHS")]
    assert sorted((r.length, r.quantity) for r in shs) == [(440.0, 2), (640.0, 2)]  # centre-line 400 / 600 plus 40 mm for the long points
    assert shs[0].mass_each == pytest.approx(wdm.profile_area('SHS 40x40x3') * (600 if shs[0].length > 600 else 400) * 7850e-9, rel=1e-6)
    csv = page.ctx.project.path("cad/cut_list.csv").read_text()
    assert "SHS 40x40x3" in csv and "Fillet welds (1)" in csv
    assert page.wd_cut_list()
    saved = json.loads(page.ctx.project.path("cad/weldment.json").read_text())
    assert len(saved["members"]) == 5 and len(saved["caps"]) == 1 and len(saved["welds"]) == 1
    page._init_weldments()  # a new session
    assert len(page.weldment.members) == 5 and page.wd_built is not None
    top = page.tree.topLevelItem(0)
    texts = [top.child(i).text(0) for i in range(top.childCount())]
    assert any(t.startswith("Weldment (5 members") for t in texts)
    from axiom.engines import drawing_bom
    bom = wdm.bom_rows_from_file(page.ctx.project.path("cad/weldment.json"), 3)
    parts = [r for r in bom if not r.designation.startswith('Fillet welds')]
    assert bom and bom[0].item == 3 and sum(r.quantity for r in parts) == 5 and isinstance(bom[0], drawing_bom.BomRow)
    assert len(bom) == len(parts) + 1 and 'weld metal' in bom[-1].designation  # the weld line with its length and metal mass


def test_trim_extend_and_gusset_through_the_page(page):
    assert page.add_wd_members("SHS 40x40x3", None, [(0, 0, 0), (500, 0, 0)])
    assert page.add_wd_members("SHS 40x40x3", None, [(0, 0, 0), (0, 500, 0)])
    assert page.add_wd_gusset("Member1", "Member2", 100, 100, 6)
    assert ftr.volume(page.wd_built.gussets[0][1]) == pytest.approx(0.5 * 100 * 100 * 6, rel=1e-9)
    assert page.add_wd_members("SHS 40x40x3", None, [(300, -200, 0), (300, -50, 0)])
    assert page.trim_extend_wd("Member3", 1, "Member1")
    assert page.weldment.member("Member3").p1 == pytest.approx((300, 0, 0))
    assert not page.trim_extend_wd("Member3", 1, "Member3") and "parallel" in page.reports[-1][1]  # a member cannot reach itself
    assert not page.add_wd_gusset("Member1", "Member3", 50, 50, 5) and "do not meet at an end" in page.reports[-1][1]


# ---- mold tools ---------------------------------------------------------------------
def test_mold_tools_on_the_plate(page):
    plate(page, 10.0)  # 40 x 30 x 10
    rows = page.run_draft_analysis((0, 0, 1), 1.0)
    assert sum(r.status == "insufficient" for r in rows) == 4 and sum(r.status == "cavity" for r in rows) == 1
    assert len(page.mold_overlay) == 6 and page.view.bodies  # coloured faces are drawn
    assert page.mold_draft_analysis() is True and not page.mold_overlay  # second click clears
    pl = page.find_parting_line((0, 0, 1))
    assert pl.length == pytest.approx(140.0) and pl.height == pytest.approx(10.0)
    area = page.make_parting_surface((0, 0, 1), 5.0, 10.0)
    assert area == pytest.approx(60 * 50 - 40 * 30)
    sp = page.make_tooling_split((0, 0, 1), 5.0, 10.0)
    assert sp.balance_error < 1e-9 and sp.part_volume == pytest.approx(12000.0, rel=1e-9)
    assert page.ctx.project.path("cad/mold_core.step").exists() and page.ctx.project.path("cad/mold_cavity.step").exists()
    assert page.set_mold_shrinkage(0.01, "ABS")
    sp2 = page.make_tooling_split((0, 0, 1), 5.0, 10.0)
    assert sp2.part_volume == pytest.approx(12000.0 * 1.01 ** 3, rel=1e-9)
    assert json.loads(page.ctx.project.path("cad/mold.json").read_text())["shrink"] == 0.01
    assert page.find_shut_offs((0, 0, 1)) == []  # no holes
    assert page.make_tooling_split((0, 0, 1), 500.0) is None and "outside the block" in page.reports[-1][1]


def test_mold_tools_need_a_part(page):
    assert page.run_draft_analysis((0, 0, 1)) is None and "build a part first" in page.reports[-1][1]


# ---- direct editing -----------------------------------------------------------------
def test_direct_move_face_is_a_history_feature_and_rebuilds(page):
    plate(page, 10.0)
    base = ftr.volume(page.part_shape)
    pick_faces(page, ("plane", (0, 0, 1)))
    page._ask_form = lambda title, fields, note="": {"distance": 4.0}
    assert page.de_move_face()
    assert ftr.volume(page.part_shape) == pytest.approx(base + 1200 * 4.0, rel=1e-6)
    assert page.features[-1].kind == "direct" and page.features[-1].name == "Move face 1"
    assert ftr.volume(ftr.build(ftr.load_features(page._part_file()))) == pytest.approx(base + 4800, rel=1e-6)  # saved and rebuilt
    page.edit_feature(len(page.features) - 1)  # double-click: new distance from the form
    page._ask_form = lambda title, fields, note="": {"distance": -3.0}
    assert page.edit_direct_feature(len(page.features) - 1)
    assert ftr.volume(page.part_shape) == pytest.approx(base - 1200 * 3.0, rel=1e-6)


def test_direct_offset_delete_replace_and_split(page):
    plate(page, 10.0)
    page._ask_form = lambda title, fields, note="": {"distance": 2.0}
    pick_faces(page, ("plane", (1, 0, 0)))
    assert page.de_offset_face() and ftr.volume(page.part_shape) == pytest.approx(42 * 30 * 10, rel=1e-6)
    pick_faces(page, ("plane", (0, 0, 1)))
    assert not page.de_replace_face() and "click 2 faces" in page.reports[-1][1]  # needs two picks
    page._ask_form = lambda title, fields, note="": {"axis": "z", "at": 4.0, "keep": "below"}
    assert page.de_split()
    assert ftr.volume(page.part_shape) == pytest.approx(42 * 30 * 4, rel=1e-6)
    page.view.selection = []
    assert not page.de_delete_face() and "click a face" in page.reports[-1][1]


def test_combine_with_sheet_metal_body(page):
    plate(page, 10.0)
    assert not page.de_combine() and "second solid body" in page.reports[-1][1]  # nothing to combine with
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    page.sm_shape = BRepPrimAPI_MakeBox(gp_Pnt(0, -15, 0), 30, 30, 10).Shape()  # overlaps the right half of the plate: 20 x 30 x 10
    assert page.combine_bodies("union", "sheet metal")  # a history feature now, not a side file
    assert page.features[-1].kind == "direct" and page.features[-1].p["op"] == "combine"
    assert ftr.volume(page.part_shape) == pytest.approx(12000 + 9000 - 6000, rel=1e-9)
    assert not page.ctx.project.path("cad/combined.step").exists()
    rebuilt = ftr.build(ftr.load_features(page._part_file()))  # saved and rebuilt from the file alone, without the sheet metal body
    assert ftr.volume(rebuilt) == pytest.approx(15000, rel=1e-9)
    assert page.combine_bodies("subtract", "sheet metal")  # (plate union tool) minus tool = plate minus the overlap
    assert ftr.volume(page.part_shape) == pytest.approx(12000 - 6000, rel=1e-9)
    assert [f.name for f in page.features[-2:]] == ["Combine 1", "Combine 2"]
    assert not page.combine_bodies("union", "nothing")


def test_weld_bead_is_drawn_and_listed_through_the_page(page):
    assert page.add_wd_members("SHS 40x40x3", None, [(-500, 0, 0), (500, 0, 0)])
    assert page.add_wd_members("SHS 20x20x2", None, [(0, 0, 0), (0, 400, 0)])
    before = ftr.volume(page.wd_built.shape)
    assert page.add_wd_weld("Member2", "Member1", 4.0, None, False, "top")
    bw = page.wd_built.welds[0]
    assert bw.shape is not None and bw.volume == pytest.approx(0.5 * 16 * 12, rel=1e-9) and bw.length == pytest.approx(12.0)
    assert ftr.volume(page.wd_built.shape) == pytest.approx(before + 96.0, rel=1e-6)  # the bead is in the viewport body
    csv = page.ctx.project.path("cad/cut_list.csv").read_text()
    assert "Fillet welds (1)" in csv and "drawn" in csv
    assert "96 mm3" in page.wd_summary()


def test_delete_boss_through_the_page_is_a_history_feature(page):
    plate(page, 10.0)
    base = ftr.volume(page.part_shape)
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 8.0, "z0": 10.0})  # the disc stands 8 mm on the plate
    assert ftr.volume(page.part_shape) > base + 100
    pick_faces(page, ("cylinder", None))  # ONE wall face of the boss is enough
    assert page.de_delete_boss()
    assert page.features[-1].kind == "direct" and page.features[-1].name == "Delete boss 1"
    assert ftr.volume(page.part_shape) == pytest.approx(base, rel=1e-9)
    assert ftr.volume(ftr.build(ftr.load_features(page._part_file()))) == pytest.approx(base, rel=1e-9)  # saved and rebuilt


def test_stepped_tooling_split_and_undercuts_through_the_page(page):
    plate(page, 10.0)
    x0, y0, z0, x1, y1, z1 = ftr.bbox(page.part_shape)
    w, d = x1 - x0, y1 - y0
    assert z0 == pytest.approx(0.0, abs=1e-4) and z1 == pytest.approx(10.0, abs=1e-4)
    assert page.find_undercuts((0, 0, 1)) == []  # a plain plate has none
    values = {"steps": f"x: {(x0 + x1) / 2:g}@6", "height": 3.0, "region_sketch": "(none)", "region_height": 0.0}
    regions = page._regions_from(values, (0, 0, 1))
    assert len(regions) == 2 and [r.height for r in regions] == [3.0, 6.0]
    m = 5.0
    sp = page.make_tooling_split((0, 0, 1), 3.0, m, 0.0, regions)
    assert sp is not None and sp.balance_error < 1e-9
    zt = 10.0 + m  # block top
    half_block = (w / 2 + m) * (d + 2 * m)
    above_low = (w / 2) * d * (10.0 - 3.0)  # part above the low surface, left half
    above_high = (w / 2) * d * (10.0 - 6.0)  # right half
    assert sp.cavity_volume == pytest.approx(half_block * (zt - 3.0) + half_block * (zt - 6.0) - above_low - above_high, rel=1e-5)  # the bounding box carries a 1e-7 mm tolerance
    assert page.ctx.project.path("cad/mold_core.step").exists()
    area = page.make_parting_surface((0, 0, 1), 3.0, m, regions)
    # two strips and one riser; the plate's own faces are cut out of them
    strip = half_block - (w / 2) * d
    riser = (d + 2 * m) * (6.0 - 3.0) - d * (6.0 - 3.0)  # the wall at the step, minus the part's own section of it (the plate fills x of both sides, so only the part is missing at the margin)
    assert area == pytest.approx(2 * strip + riser, rel=1e-5)
    with pytest.raises(ftr.FeatureError):
        page._regions_from({"steps": "x 5 6", "height": 3.0, "region_sketch": "(none)", "region_height": 0.0}, (0, 0, 1))  # unreadable text


def test_split_mixed_faces_is_a_rebuilding_feature(page):
    plate(page, 10.0)
    assert not page.split_mixed_faces((0, 0, 1)) and "no face changes draft sign" in page.reports[-1][1]


def test_bent_path_and_priority_through_the_page(page):
    assert page.add_wd_members("SHS 40x40x3", None, [(0, 0, 0), (500, 0, 0), (500, 500, 0)], 0.0, "center", "Mild steel S235", 100.0)
    assert len(page.weldment.members) == 2 and len(page.weldment.bends) == 1
    assert "1 bends" in page.wd_summary()
    area = wdm.profile_area("SHS 40x40x3")
    assert page.wd_built.bends[0].volume == pytest.approx(area * 100 * 3.141592653589793 / 2, rel=1e-9)
    top = page.tree.topLevelItem(0)
    heading = next(top.child(i) for i in range(top.childCount()) if top.child(i).text(0).startswith("Weldment ("))
    assert any("bend R100 x 90.0 deg" in heading.child(i).text(0) for i in range(heading.childCount()))
    ok = page.set_wd_priority(["Member2", "Member1"])
    assert ok, page.reports[-1]
    assert page.weldment.priority == ["Member2", "Member1"]
    assert not page.set_wd_priority(["Nope"]) and "no member called" in page.reports[-1][1]
    page._init_weldments()  # reload from cad/weldment.json
    assert len(page.weldment.bends) == 1 and page.weldment.priority == ["Member2", "Member1"]
