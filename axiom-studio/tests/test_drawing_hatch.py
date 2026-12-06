"""Material hatch (drawings3): each material has its own pattern, the hatch covers the cut area (length x pitch = area), touching bodies of an assembly section get different directions, and the mass in the title block follows the material density."""

import math

import pytest

from axiom.engines import drawing_def as dd
from axiom.engines import drawing_hatch as hatch
from axiom.engines import features as ft
from axiom.engines.sketch import Sketch

RECT = [[(0, 0), (40, 0), (40, 30), (0, 30), (0, 0)]]  # 40 x 30 = 1200 mm2
HOLED = RECT + [[(10, 10), (20, 10), (20, 20), (10, 20), (10, 10)]]  # a 10 x 10 hole: 1100 mm2


def covered(prims, pitch, kinds=("line",)):
    return sum(math.hypot(x2 - x1, y2 - y1) for k, x1, y1, x2, y2 in prims if k in kinds) * pitch


def angle_of(p):
    return round(math.degrees(math.atan2(p[4] - p[2], p[3] - p[1])) % 180, 3)


@pytest.mark.parametrize("angle", [0.0, 30.0, 45.0, 90.0, 135.0])
def test_hatch_direction_and_covered_area(angle):
    pitch = 0.5
    prims = hatch.primitives(HOLED, pitch, "steel", angle)
    assert prims and all(abs(angle_of(p) - angle % 180) < 1e-3 or abs(abs(angle_of(p) - angle % 180) - 180) < 1e-3 for p in prims)
    assert covered(prims, pitch) == pytest.approx(1100.0, rel=0.02)  # line length x spacing = area, the hole is left out


def test_material_names_pick_the_pattern():
    assert [hatch.material_key(n) for n in ("S235JR structural steel", "Aluminium 6061-T6", "ABS plastic", "C25 concrete", "Brass CuZn37", "grey iron GG25", "Silicone rubber", "unobtainium", "")] == \
        ["steel", "aluminium", "plastic", "concrete", "brass", "cast_iron", "rubber", "general", "general"]
    assert hatch.density("6061 aluminium") == 2.70 and hatch.density("S235 steel") == 7.85 and hatch.density("mystery") is None
    assert hatch.mass_kg(144000, "steel") == pytest.approx(1.1304)  # 144 cm3 x 7.85 g/cm3


def test_each_material_draws_its_own_pattern():
    pitch = 1.0
    steel = hatch.primitives(RECT, pitch, "steel")
    assert {p[0] for p in steel} == {"line"}
    alu = hatch.primitives(RECT, pitch, "aluminium")
    kinds = [p[0] for p in alu]
    assert set(kinds) == {"line", "dash"} and abs(kinds.count("line") - kinds.count("dash")) <= 1  # continuous and dashed lines alternate
    assert covered(alu, pitch, ("line", "dash")) == pytest.approx(1200.0, rel=0.03)  # together they have the pitch of the general hatch
    cu = hatch.primitives(RECT, pitch, "copper")
    assert {p[0] for p in cu} == {"line", "chain"}
    ci = hatch.primitives(RECT, pitch, "cast iron")  # pairs of lines
    assert {p[0] for p in ci} == {"line"} and len(ci) == pytest.approx(2 * len(steel), abs=4)
    pl = hatch.primitives(RECT, pitch, "plastic")  # cross hatch at 1.5 pitch
    assert {angle_of(p) for p in pl} == {45.0, 135.0}
    assert covered(pl, pitch * 1.5) == pytest.approx(2 * 1200.0, rel=0.05)
    cc = hatch.primitives(RECT, pitch, "concrete")  # stipple
    assert {p[0] for p in cc} == {"dot"} and all(0 < p[1] < 40 and 0 < p[2] < 30 for p in cc)
    step = pitch * 1.2
    assert len(cc) == pytest.approx(1200.0 / (step * step * 0.866), rel=0.1)


def _two_boxes(touching=True, n=2):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound
    comp, bld = TopoDS_Compound(), BRep_Builder()
    bld.MakeCompound(comp)
    for k in range(n):
        s = Sketch()
        s.add("rect", k * (30 if touching else 45), 0, 30, 30)
        bld.Add(comp, ft.build([ft.Feature("extrude", f"B{k}", {"sketch": s.to_dict(), "depth": 20})]))
    return comp


def test_touching_bodies_get_different_hatch_directions():
    styles = hatch.touching_styles([(0, 0, 0, 30, 30, 20), (30, 0, 0, 60, 30, 20), (60, 0, 0, 90, 30, 20), (200, 0, 0, 230, 30, 20)])
    assert styles[0] != styles[1] and styles[1] != styles[2] and styles[0] == styles[2] and styles[3] == styles[0]  # a body only differs from the ones it touches


def test_assembly_section_hatches_each_body_in_its_own_direction():
    from axiom.engines import drawing_sections as sec
    comp = _two_boxes()
    v = sec.section_by_bodies(comp, "z", 10, "S", ["steel", "aluminium"])
    assert len(v.regions) == 2 and v.face_area == pytest.approx(2 * 900.0, rel=1e-6)
    a0 = {angle_of(p) for p in hatch.primitives(v.regions[0]["loops"], 0.5, "steel", v.regions[0]["angle"], v.regions[0]["spacing"])}
    a1 = {angle_of(p) for p in hatch.primitives(v.regions[1]["loops"], 0.5, "aluminium", v.regions[1]["angle"], v.regions[1]["spacing"])}
    assert a0 == {45.0} and a1 == {135.0}
    # on the sheet: the two halves of the section carry hatch of different directions and the area under each is its own box
    d = dd.new_definition("A3")
    d.views = [{"id": "sec", "kind": "section", "axis": "z", "at": 10, "per_body": True, "materials": ["steel", "plastic"], "pos": [200, 150]}]
    d.auto_dims = False
    res = dd.build("p", d, comp)
    lay = res.layout["sec"]
    hs = [e for e in res.sheet.entities if e[0] == "line" and getattr(e, "layer", "") == "HATCH"]
    mid_x = (lay["bbox"][0] + lay["bbox"][2]) / 2
    left = {round(math.degrees(math.atan2(e[4] - e[2], e[3] - e[1])) % 180) for e in hs if (e[1] + e[3]) / 2 < mid_x}
    right = {round(math.degrees(math.atan2(e[4] - e[2], e[3] - e[1])) % 180) for e in hs if (e[1] + e[3]) / 2 > mid_x}
    assert left == {45} and 135 in right and 135 not in left  # steel keeps 45; the plastic body is turned to 135 (and cross-hatched)


def test_mass_in_the_title_block_follows_the_material():
    s = Sketch()
    s.add("rect", 0, 0, 120, 60)
    plate = ft.build([ft.Feature("extrude", "B", {"sketch": s.to_dict(), "depth": 20})])
    d = dd.new_definition("A3")
    d.info = {"material": "S235JR structural steel"}
    res = dd.build("p", d, plate)
    texts = [e[3] for e in res.sheet.entities if e[0] == "text"]
    assert "1.13 (calc.)" in texts and "S235JR structural steel" in texts  # 120 x 60 x 20 = 144 cm3 x 7.85 = 1.1304 kg
    d.info = {"material": "AlMg3 aluminium"}
    assert "0.389 (calc.)" in [e[3] for e in dd.build("p", d, plate).sheet.entities if e[0] == "text"]  # 144 x 2.70 = 388.8 g
    d.info = {"material": "unobtainium"}
    assert not [e for e in dd.build("p", d, plate).sheet.entities if e[0] == "text" and "(calc.)" in str(e[3])]  # unknown density: no number
    d.info = {"material": "steel", "mass": "2.5"}
    assert "2.5" in [e[3] for e in dd.build("p", d, plate).sheet.entities if e[0] == "text"]  # a typed mass wins
