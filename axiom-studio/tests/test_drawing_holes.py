"""Hole callouts (drawings3): counterbores, countersinks and tapped holes are recognised in the solid and called out as 'CBORE Ø8 x 3 DEEP', 'CSK Ø8 x 90' and 'M3x0.5 THRU'; each hand-checked from the hole parameters."""

import pytest

from axiom.engines import drawing_def as dd
from axiom.engines import drawing_refs as refs
from axiom.engines import drawing_symbols as sym
from axiom.engines import features as ft
from axiom.engines.sketch import Sketch


def block(holes, w=100, d=40, t=20):
    s = Sketch()
    s.add("rect", 0, 0, w, d)
    feats = [ft.Feature("extrude", "B", {"sketch": s.to_dict(), "depth": t})]
    feats += [ft.Feature("hole", f"H{i}", p) for i, p in enumerate(holes)]
    return ft.build(feats)


def by(holes, x):
    return next(h for h in holes if abs(h["centre"][0] - x) < 1e-6)


def test_counterbore_is_one_hole_with_its_pilot_diameter():
    shape = block([{"x": 10, "y": 10, "d": 3.4, "type": "counterbore", "cbore_d": 8.0, "cbore_depth": 3.0}])
    holes = refs.find_holes(shape)
    assert len(holes) == 1
    h = holes[0]
    assert h["style"] == "cbore" and h["diameter"] == pytest.approx(3.4) and h["cbore_d"] == pytest.approx(8.0) and h["cbore_depth"] == pytest.approx(3.0)
    assert h["through"] and h["depth"] == pytest.approx(20.0) and h["dir"] == -1.0 and h["entry"] == pytest.approx(20.0)
    assert sym.hole_callout_lines(dict(h, count=1)) == ["Ø3.4 THRU", "CBORE Ø8 x 3 DEEP"]


def test_blind_counterbore_depth_is_measured_from_the_top():
    shape = block([{"x": 10, "y": 10, "d": 4.0, "depth": 12.0, "type": "counterbore", "cbore_d": 9.0, "cbore_depth": 5.0}])
    h = refs.find_holes(shape)[0]
    assert h["style"] == "cbore" and not h["through"] and h["depth"] == pytest.approx(12.0)  # pilot bottom 12 mm under the top face
    assert sym.hole_callout_lines(dict(h, count=1)) == ["Ø4 DEEP 12", "CBORE Ø9 x 5 DEEP"]


def test_countersink_angle_comes_from_the_cone():
    shape = block([{"x": 10, "y": 10, "d": 3.4, "type": "countersink", "csink_d": 8.0}])
    h = refs.find_holes(shape)[0]
    # cone from radius 4 to 1.7 over (8 - 3.4) / 2 = 2.3 mm: tan(half angle) = 2.3 / 2.3 = 1, so 90 degrees
    assert h["style"] == "csk" and h["csk_angle"] == pytest.approx(90.0, abs=0.05) and h["csk_d"] == pytest.approx(8.0) and h["through"]
    assert sym.hole_callout_lines(dict(h, count=1)) == ["Ø3.4 THRU", "CSK Ø8 x 90"]


def test_threads_from_specs_and_from_tap_drill_sizes():
    shape = block([{"x": 10, "y": 10, "d": 2.5, "depth": 8.0}, {"x": 30, "y": 10, "d": 5.0}, {"x": 50, "y": 10, "d": 5.5}])
    holes = refs.mark_threads(refs.find_holes(shape), [{"thread": "M3", "centre": [10, 10, 20]}])
    assert by(holes, 10).get("thread") == "M3x0.5" and by(holes, 30).get("thread") is None and by(holes, 50).get("thread") is None  # nothing is guessed from a diameter unless asked
    holes = refs.mark_threads(refs.find_holes(shape), [], recognise=True)
    assert by(holes, 10).get("thread") == "M3x0.5" and by(holes, 30).get("thread") == "M6x1" and by(holes, 50).get("thread") is None  # 5.5 is no tap drill
    g = {h["thread"]: h for h in holes if h.get("thread")}
    assert sym.hole_callout_lines(dict(g["M6x1"], count=1)) == ["M6x1 THRU"]
    assert sym.hole_callout_lines(dict(g["M3x0.5"], count=2)) == ["2x M3x0.5 DEEP 8"]
    assert refs.thread_name("M8") == "M8x1.25" and refs.thread_name("M8x1") == "M8x1"


def test_groups_split_by_style_and_count():
    shape = block([{"x": 10, "y": 10, "d": 3.4, "type": "counterbore", "cbore_d": 8.0, "cbore_depth": 3.0}, {"x": 30, "y": 10, "d": 3.4, "type": "counterbore", "cbore_d": 8.0, "cbore_depth": 3.0},
                   {"x": 50, "y": 10, "d": 3.4}, {"x": 70, "y": 10, "d": 3.4, "type": "countersink", "csink_d": 8.0}])
    groups = refs.hole_groups(refs.find_holes(shape))
    assert sorted((g["style"], g["count"]) for g in groups) == [("cbore", 2), ("csk", 1), ("plain", 1)]
    assert sorted(tuple(sym.hole_callout_lines(g)) for g in groups) == [("2x Ø3.4 THRU", "CBORE Ø8 x 3 DEEP"), ("Ø3.4 THRU",), ("Ø3.4 THRU", "CSK Ø8 x 90")]


def test_sheet_carries_the_callouts_and_the_table_notes():
    shape = block([{"x": 10, "y": 10, "d": 3.4, "type": "counterbore", "cbore_d": 8.0, "cbore_depth": 3.0}, {"x": 30, "y": 10, "d": 3.4, "type": "countersink", "csink_d": 8.0}, {"x": 50, "y": 10, "d": 5.0}])
    d = dd.new_definition("A3")
    d.hole_callouts = True
    d.recognise_threads = True
    d.hole_table = {"view": "Top"}
    res = dd.build("p", d, shape)
    t = [e[3] for e in res.sheet.entities if e[0] == "text"]
    for want in ("CBORE Ø8 x 3 DEEP", "CSK Ø8 x 90", "M6x1 THRU"):
        assert want in t, (want, [x for x in t if "Ø" in str(x) or "M6" in str(x)])
    assert "CBORE THRU" in t and "CSK THRU" in t and "M6x1 THRU" in t  # table notes
    d2 = dd.new_definition("A3")  # without callouts the single diameters carry the same words
    t2 = [e[3] for e in dd.build("p", d2, shape).sheet.entities if e[0] == "text"]
    assert any("CBORE Ø8 x 3 DEEP" in str(x) for x in t2) and any("CSK Ø8 x 90" in str(x) for x in t2)
