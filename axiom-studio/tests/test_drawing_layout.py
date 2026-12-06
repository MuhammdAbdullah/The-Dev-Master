"""Dimension label placement (drawings3): on a busy sheet no two text boxes overlap, parallel dimension lines are stacked at 7 mm, labels that must move are joined to their line by a leader. Boxes come from a fixed glyph width of 0.62 x the text height."""

import pytest

from axiom.engines import drawing_def as dd
from axiom.engines import drawing_layout as lay
from axiom.engines import drawing_std as std
from axiom.engines import drawing_symbols as sym
from axiom.engines import features as ft
from axiom.engines.manufacturing import Sheet
from axiom.engines.sketch import Sketch


def _plate(holes):
    s = Sketch()
    s.add("rect", 0, 0, 120, 60)
    feats = [ft.Feature("extrude", "B", {"sketch": s.to_dict(), "depth": 20})]
    feats += [ft.Feature("hole", f"H{i}", {"x": x, "y": y, "d": d}) for i, (x, y, d) in enumerate(holes)]
    return ft.build(feats)


HOLES = [(10, 10, 4), (22, 10, 4), (34, 10, 4), (46, 12, 5), (58, 10, 4), (70, 12, 4), (82, 10, 4), (94, 12, 6), (106, 10, 4), (20, 40, 6), (40, 40, 6), (60, 40, 6), (80, 40, 6), (100, 40, 6)]


def _busy_definition(shape):
    d = dd.new_definition("A3")
    f = dd.refs.Features(shape)
    corners = {tuple(round(c, 6) for c in v): v for v in f.vertices}
    pts = sorted([v for v in f.vertices if abs(v[2] - 20) < 1e-6 and abs(v[1]) < 1e-6])  # top front edge corners
    centres = sorted(f.centres(), key=lambda c: (c[2], c[0]))
    top = [c for c in centres if abs(c[2] - 20) < 1e-6]
    refs_of = lambda ps: [{"kind": "point", "sub": "centre", "p": list(p)} for p in ps]
    row = [c for c in top if abs(c[1] - 10) < 3]
    dd.add_dimension(d, {"type": "chain", "view": "top", "refs": refs_of(row), "dir": "h", "offset": -14.0, "decimals": 2, "tol": {"mode": "plusminus", "plus": 0.1, "minus": -0.05}})
    dd.add_dimension(d, {"type": "baseline", "view": "top", "refs": refs_of(row), "dir": "h", "offset": -14.0})
    dd.add_dimension(d, {"type": "chain", "view": "top", "refs": refs_of(row[:5]), "dir": "h", "offset": -14.0})
    for k, c in enumerate(top[:6]):
        circ = {"kind": "circle", "c": list(c), "axis": [0, 0, 1], "r": 2.0 + 0.1 * k}
        dd.add_dimension(d, {"type": "diameter", "view": "top", "refs": [circ], "angle": 30 + 15 * k, "tol": {"mode": "fit", "fit": "H7"}})
    for k in range(4):
        dd.add_note(d, {"type": "note", "view": "top", "anchor": {"kind": "point", "sub": "centre", "p": list(row[k])}, "text": f"NOTE {k}\nSECOND LINE", "offset": [6.0, 6.0]})
    return d


def test_no_two_labels_overlap_on_a_busy_sheet():
    shape = _plate(HOLES)
    d = _busy_definition(shape)
    d.hole_callouts = False
    res = dd.build("p", d, shape)
    assert res.report["ok"] >= 10, res.report
    sheet = res.sheet
    area = std.draw_frame(Sheet("p", "p", sheet.width, sheet.height), "A3", {}, "first", "x", d.revisions, d.zones)
    boxes = lay.text_boxes(sheet, area=area)
    assert len(boxes) > 60  # a busy sheet: dozens of texts
    assert lay.overlaps(boxes) == [], lay.overlaps(boxes)[:5]
    assert sheet.placer.displaced > 0  # labels did have to move


def test_without_the_placer_the_same_sheet_has_overlaps():
    shape = _plate(HOLES)
    d = _busy_definition(shape)
    real = lay.attach
    try:
        dd.lay_out.attach = lambda sheet, area=None: None  # switch the placement off
        res = dd.build("p", d, shape)
    finally:
        dd.lay_out.attach = real
    area = std.draw_frame(Sheet("p", "p", res.sheet.width, res.sheet.height), "A3", {}, "first", "x", d.revisions, d.zones)
    assert len(lay.overlaps(lay.text_boxes(res.sheet, area=area))) > 3


def test_text_box_uses_the_fixed_glyph_width():
    b = lay.text_box(10, 20, "Ø12.5", 3.0)
    assert b == pytest.approx((10, 20 - 0.45, 10 + 0.62 * 3 * 5, 23))
    assert lay.overlap((0, 0, 5, 5), (5.2, 0, 8, 5), 0.0) is False and lay.overlap((0, 0, 5, 5), (5.2, 0, 8, 5), 0.6) is True


def test_parallel_dimension_lines_are_stacked_at_least_7_mm():
    sheet = Sheet("t", "t", 200, 200)
    lay.attach(sheet)
    levels = []
    for off in (8.0, 8.0, 9.0):  # three dimensions over the same stretch asked for the same height
        g = sym.dim_linear(sheet, (20.0, 50.0), (80.0, 50.0), off, "h", "60")
        levels.append(g["start"][1])
    assert levels[0] == pytest.approx(58.0) and levels[1] == pytest.approx(65.0) and levels[2] == pytest.approx(72.0)
    # adjacent chain pieces (touching ends) stay on one line
    sheet2 = Sheet("t", "t", 200, 200)
    lay.attach(sheet2)
    a = sym.dim_linear(sheet2, (20.0, 50.0), (50.0, 50.0), 8.0, "h", "30")["start"][1]
    b = sym.dim_linear(sheet2, (50.0, 50.0), (80.0, 50.0), 8.0, "h", "30")["start"][1]
    assert a == pytest.approx(b)
    # vertical lines to the left stack toward the left
    sheet3 = Sheet("t", "t", 200, 200)
    lay.attach(sheet3)
    xs = [sym.dim_linear(sheet3, (50.0, 20.0), (50.0, 80.0), -8.0, "v", "60")["start"][0] for _ in range(2)]
    assert xs == pytest.approx([42.0, 35.0])


def test_a_pushed_label_gets_a_leader_to_its_dimension_line():
    sheet = Sheet("t", "t", 200, 200)
    lay.attach(sheet)
    sym.dim_linear(sheet, (20.0, 50.0), (60.0, 50.0), 8.0, "h", "40")
    n_lines = len([e for e in sheet.entities if e[0] == "line"])
    sheet.placer.sync(sheet)
    box = sheet.placer.boxes[-1]
    # a second label that wants exactly the same place
    sym.place_text(sheet, box[0], box[1] + 0.45, "40", 3.0, {"slide": None, "push": (0.0, 1.0), "attach": (40.0, 58.0)})
    new_lines = [e for e in sheet.entities if e[0] == "line"][n_lines:]
    assert len(new_lines) == 1 and new_lines[0].layer == "DIM"  # leader
    t = [e for e in sheet.entities if e[0] == "text"]
    assert not lay.overlap(lay.text_box(t[-1][1], t[-1][2], t[-1][3], t[-1][4]), lay.text_box(t[-2][1], t[-2][2], t[-2][3], t[-2][4]), 0.0)
