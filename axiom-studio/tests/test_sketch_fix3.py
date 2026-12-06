"""Wave-3 fixes of the sketcher: conflict naming speed, rank-revealing DOF count, rotatable rectangles, fillets between curves, trim keeps relations, patterns, conics, text, undo and relation editing."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # hand checks
import time  # timing

import pytest  # tests

from axiom.engines.sketch import Sketch  # model


def test_conflict_naming_24_gon_is_fast() -> None:  # gap 5
    s = Sketch()  # sketch
    lines = s.add_polygon(0, 0, 20, 24)  # 24 sides: about 71 relations
    assert len(s.relations) >= 70  # as in the report
    s.add_dimension("length", lines[0], 5.0)  # fine
    t0 = time.perf_counter()  # start
    with pytest.raises(ValueError) as err:  # conflicting second length
        s.add_dimension("length", lines[7], 6.0)  # equal sides cannot have two lengths
    dt = time.perf_counter() - t0  # elapsed
    assert dt < 2.0, f"conflict naming took {dt:.2f} s"  # generous limit on a loaded machine
    msg = str(err.value)  # message
    assert "length 5" in msg and "length 6" in msg  # both dimensions named


def test_conflict_naming_without_numpy_is_correct_and_bounded(monkeypatch) -> None:  # pure-Python fallback
    from axiom.engines import sketch_solver as sv
    monkeypatch.setattr(sv, "USE_NUMPY", False)  # force the fallback
    s = Sketch()
    lines = s.add_polygon(0, 0, 20, 24)
    s.add_dimension("length", lines[0], 5.0)
    t0 = time.perf_counter()
    with pytest.raises(ValueError) as err:
        s.add_dimension("length", lines[7], 6.0)
    assert time.perf_counter() - t0 < 15.0  # was 13 s with numpy-less loops before; about 3 s now
    assert "equal on Line 1 and Line 8" in str(err.value) and "length 6" in str(err.value)


def _nearly_singular(phi: float, width: float = 10.0):  # a line whose length and horizontal extent differ by a direction of phi rad
    s = Sketch()
    ref = s.add("line", 0, 0, 5, 0)
    ln = s.add("line", 0, 0, width, width * phi)
    s.add_relation("fixed", ref)
    s.add_relation("coincident", ln, ref, pts=("start", "start"))
    s.add_dimension("hdist", ln, width, ln, pts=("start", "end"))  # direction (1, 0)
    s.add_dimension("length", ln, math.hypot(width, width * phi))  # direction (cos phi, sin phi): independent by sin(phi)
    return s.solve()


@pytest.mark.parametrize("phi", [1e-3, 1e-5, 1e-6, 3e-7])
@pytest.mark.parametrize("numpy_on", [True, False])
def test_rank_of_nearly_singular_sketch(phi, numpy_on, monkeypatch) -> None:  # gap 4: truly 0 degrees of freedom, nothing redundant
    from axiom.engines import sketch_solver as sv
    monkeypatch.setattr(sv, "USE_NUMPY", numpy_on)
    res = _nearly_singular(phi)
    assert res.dof == 0 and res.status == "fully" and not res.redundant  # four unknowns, four independent rows (the old fixed threshold called the length redundant from 1e-5 rad)


def test_rank_still_reports_true_redundancy_and_freedom(monkeypatch) -> None:  # the finer threshold must not hide real dependencies
    from axiom.engines import sketch_solver as sv
    for numpy_on in (True, False):
        monkeypatch.setattr(sv, "USE_NUMPY", numpy_on)
        s = Sketch()
        ref = s.add("line", 0, 0, 5, 0)
        ln = s.add("line", 0, 0, 10, 0)
        s.add_relation("fixed", ref)
        s.add_relation("coincident", ln, ref, pts=("start", "start"))
        s.add_dimension("length", ln, 10.0)
        assert s.solve().dof == 1  # direction still free
        s.add_relation("horizontal", ln)
        assert s.solve().dof == 0
        res = s.add_relation("horizontal", ln)  # the same relation again: redundant
        assert res.status == "over" and res.dof == 0


# ---- gap 2: rotatable rectangles -----------------------------------------------------------
def _close(p, q, tol=1e-6) -> bool:
    return abs(p[0] - q[0]) < tol and abs(p[1] - q[1]) < tol


def test_centre_rectangle_turned_30_degrees_corners() -> None:
    from axiom.engines.sketch import polygon_area
    from axiom.engines.sketch_geom import rect_corners
    s = Sketch()
    r = s.add_rect_center(10, 5, 8, 4, 30)  # 8 x 4 about (10, 5), turned 30 deg
    c, sn = math.cos(math.radians(30)), math.sin(math.radians(30))
    # hand calculation: corner = centre + (+-4) u + (+-2) v with u = (cos, sin) and v = (-sin, cos)
    want = [(10 - 4 * c + 2 * sn, 5 - 4 * sn - 2 * c), (10 + 4 * c + 2 * sn, 5 + 4 * sn - 2 * c), (10 + 4 * c - 2 * sn, 5 + 4 * sn + 2 * c), (10 - 4 * c - 2 * sn, 5 - 4 * sn + 2 * c)]
    for got, w in zip(rect_corners(r), want):
        assert _close(got, w)
    prof = s.profiles()
    assert len(prof) == 1 and abs(polygon_area(prof[0]) - 32.0) < 1e-9  # 8 x 4 = 32 mm2


def test_three_point_rectangle() -> None:
    from axiom.engines.sketch_geom import rect_corners
    s = Sketch()
    r = s.add_rect_3pt((0, 0), (4, 4), (-1, 3))  # first side along 45 deg, length 4*sqrt(2); (-1, 3) is 2*sqrt(2) left of it
    assert abs(r.c - 4 * math.sqrt(2)) < 1e-9 and abs(r.d - 2 * math.sqrt(2)) < 1e-9 and abs(r.e - 45) < 1e-9
    cs = rect_corners(r)
    assert _close(cs[1], (4, 4)) and _close(cs[3], (-2, 2)) and _close(cs[2], (2, 6))
    right = s.add_rect_3pt((0, 0), (4, 0), (1, -3))  # third point below: negative height keeps the far side through it
    assert _close(rect_corners(right)[3], (0, -3))
    with pytest.raises(ValueError):
        s.add_rect_3pt((0, 0), (4, 0), (2, 0))


def test_rotated_rectangle_relations_and_dimensions() -> None:
    from axiom.engines.sketch_geom import rect_corners
    s = Sketch()
    r = s.add_rect_center(0, 0, 10, 6, 20)
    helper = s.add("line", -5, -5, 5, -5)
    s.add_relation("fixed", helper)
    s.add_relation("parallel", r, helper, pts=("bottom", ""))  # bottom side parallel to the helper: turns the rectangle to 0 deg
    cs = rect_corners(r)
    assert abs(cs[0][1] - cs[1][1]) < 1e-5  # bottom is level now
    s.add_dimension("length", r, 12.0, pts=("bottom",))  # driving width
    assert abs(r.c - 12.0) < 1e-6

    t = Sketch()
    q = t.add_rect_center(0, 0, 10, 6, 20)
    base = t.add("line", -5, -5, 5, -5)
    t.add_relation("fixed", base)
    t.add_dimension("angle", base, 30.0, q, pts=("", "bottom"))  # angle from the base line to the bottom side
    cs = rect_corners(q)
    ang = math.degrees(math.atan2(cs[1][1] - cs[0][1], cs[1][0] - cs[0][0]))
    assert abs(ang - 30.0) < 1e-4  # hand check: the side now runs at 30 degrees
    with pytest.raises(ValueError):  # the left side stands at 120 degrees to the base line, so "perpendicular to the base" contradicts the 30 degree dimension
        t.add_relation("perpendicular", q, base, pts=("left", ""))


def test_rotated_rectangle_dof_and_drag() -> None:
    s = Sketch()
    r = s.add_rect_center(0, 0, 10, 6, 20)
    assert s.solve().dof == 5  # no relation yet: the solver reports only constrained groups, the free entity adds its 5 numbers below
    s.add_relation("fixed", r)
    assert s.solve().dof == 0  # fixed removes all five numbers
    t = Sketch()
    q = t.add_rect_center(0, 0, 10, 6, 20)
    t.add_dimension("length", q, 10.0, pts=("bottom",))
    t.add_dimension("length", q, 6.0, pts=("left",))
    assert t.solve().dof == 3  # position (2) and angle (1) still free; an axis-aligned rectangle would have 2


def test_offset_and_mirror_of_rotated_rectangle() -> None:
    from axiom.engines.sketch_geom import rect_corners
    s = Sketch()
    r = s.add_rect_center(0, 0, 10, 6, 30)
    big = s.offset(r, 1.0, toward=(100, 100))
    assert abs(big.c - 12) < 1e-9 and abs(big.d - 8) < 1e-9 and big.rotatable
    cs, cb = rect_corners(r), rect_corners(big)
    assert _close(((cs[0][0] + cs[2][0]) / 2, (cs[0][1] + cs[2][1]) / 2), ((cb[0][0] + cb[2][0]) / 2, (cb[0][1] + cb[2][1]) / 2))  # same centre
    made = s.mirror([r], "x")
    assert len(made) == 4 and all(m.kind == "line" for m in made)  # mirrored turned rectangle becomes four lines
    assert abs(made[0].c - made[0].a) > 0 and abs(sum(m.length() for m in made) - 32) < 1e-9


# ---- gap 3: fillet and chamfer between lines, arcs and circles ---------------------------------
def test_fillet_line_and_arc_hand_geometry() -> None:
    s = Sketch()
    line = s.add("line", 10, 0, 30, 0)  # runs right from the corner (10, 0)
    arc = s.add_arc(0, 0, 10, 0, 90)  # quarter circle leaving the corner upwards
    fil = s.fillet(line, arc, 2.0, picks=((20, 0), (7.07, 7.07)))
    # hand calculation: the fillet circle (r = 2) touches y = 0, so F_y = 2, and lies outside the R = 10 circle, so |F| = 12:
    fx = math.sqrt(144 - 4)  # 11.8322
    assert abs(fil.a - fx) < 1e-9 and abs(fil.b - 2) < 1e-9 and abs(fil.c - 2) < 1e-12
    assert abs(line.a - fx) < 1e-9 and abs(line.b) < 1e-9 and abs(line.c - 30) < 1e-12  # line starts at the tangent point (fx, 0)
    t_ang = math.degrees(math.atan2(2 * 10 / 12, fx * 10 / 12))  # tangent point on the arc is 10/12 of the way to F: angle 9.5941 deg
    assert abs(arc.d - t_ang) < 1e-7 and abs(arc.e - 90) < 1e-9
    # tangency by distance: centre to line = r, centre to origin = R + r
    assert abs(fil.b - 2) < 1e-9 and abs(math.hypot(fil.a, fil.b) - 12) < 1e-9
    kinds = [(r["kind"], r["pts"]) for r in s.relations if r["kind"] == "tangent"]
    assert len(kinds) == 2  # one smooth join with each curve


def test_fillet_between_two_circles_makes_arcs() -> None:
    s = Sketch()
    c1 = s.add("circle", 0, 0, 10)
    c2 = s.add("circle", 15, 0, 10)
    fil = s.fillet(c1, c2, 2.0, picks=((0, 10), (15, 10)))  # round the upper notch between the two discs
    fy = math.sqrt(144 - 7.5 ** 2)  # |F| = |F - (15, 0)| = 12 -> F = (7.5, 9.3675)
    assert abs(fil.a - 7.5) < 1e-9 and abs(fil.b - fy) < 1e-9
    assert c1.kind == "arc" and c2.kind == "arc" and c1.id == 1  # the circles became arcs: same entities, relations stay
    t1 = math.degrees(math.atan2(fy * 10 / 12, 7.5 * 10 / 12))  # tangent point on circle 1: 51.32 deg
    x1 = math.degrees(math.atan2(math.sqrt(100 - 7.5 ** 2), 7.5))  # crossing of the circles: 41.41 deg
    assert abs(c1.d - t1) < 1e-7 and abs(c1.e - x1) < 1e-7  # the long arc through the pick at 90 deg stays: from the tangent point round to the crossing
    # circle 2: tangent point (15 - 6.25, 7.807) is at 128.68 deg from its centre, the crossing at 138.59 deg; the pick at 90 deg does not lie on the way from the tangent point to the crossing, so the arc runs from the crossing round to the tangent point
    t2 = math.degrees(math.atan2(fy * 10 / 12, -7.5 * 10 / 12 + 0))
    x2 = math.degrees(math.atan2(math.sqrt(100 - 7.5 ** 2), -7.5))
    assert abs(c2.d - x2) < 1e-7 and abs(c2.e - math.degrees(math.atan2(fy * 10 / 12, 15 - 7.5 * 10 / 12 - 15)) % 360) < 1e-7 and abs(t2 - 128.68) < 0.01


def test_fillet_line_through_circle() -> None:
    s = Sketch()
    circ = s.add("circle", 0, 0, 10)
    line = s.add("line", -20, 0, 20, 0)  # crosses the circle at (+-10, 0)
    fil = s.fillet(line, circ, 2.0, picks=((15, 0), (0, 10)))
    fx = math.sqrt(140)
    assert abs(fil.a - fx) < 1e-9 and abs(fil.b - 2) < 1e-9
    assert abs(line.a - fx) < 1e-9 and abs(line.c - 20) < 1e-9  # the far side of the pick stays
    assert circ.kind == "arc" and abs(circ.d - math.degrees(math.atan2(2 * 10 / 12, fx * 10 / 12))) < 1e-7 and abs(circ.e) < 1e-7  # from the tangent point (9.594 deg) round to the crossing at 0 deg


def test_fillet_failures_leave_the_sketch_alone() -> None:
    s = Sketch()
    line = s.add("line", 10, 0, 11, 0)  # only 1 mm long
    arc = s.add_arc(0, 0, 10, 0, 90)
    before = (line.a, line.c, arc.d, arc.e, len(s.entities), len(s.relations))
    with pytest.raises(ValueError):  # tangent point 11.83 lies beyond the 1 mm line
        s.fillet(line, arc, 2.0, picks=((10.5, 0), (7, 7)))
    assert before == (line.a, line.c, arc.d, arc.e, len(s.entities), len(s.relations))
    sp = s.add_spline([(0, 0), (1, 1), (2, 0)])
    with pytest.raises(ValueError):
        s.fillet(line, sp, 1.0)


def test_chamfer_line_and_arc_hand_geometry() -> None:
    s = Sketch()
    line = s.add("line", 10, 0, 30, 0)
    arc = s.add_arc(0, 0, 10, 0, 90)
    cut = s.chamfer(line, arc, 2.0, picks=((20, 0), (7.07, 7.07)))
    # the cut point on the arc is 2 mm from the corner (10, 0) on the R = 10 circle: x = (100 + 100 - 4) / 20 = 9.8, y = sqrt(100 - 96.04)
    py = math.sqrt(100 - 9.8 ** 2)
    pts = {(round(cut.a, 6), round(cut.b, 6)), (round(cut.c, 6), round(cut.d, 6))}
    assert pts == {(12.0, 0.0), (round(9.8, 6), round(py, 6))}
    assert abs(line.a - 12) < 1e-9 and abs(arc.d - math.degrees(math.atan2(py, 9.8))) < 1e-7
    assert abs(cut.length() - math.hypot(2.2, py)) < 1e-9


# ---- gap 3 (second part): trim and fillet keep the relations ---------------------------------------
def test_trim_keeps_and_retargets_relations() -> None:
    s = Sketch()
    anchor = s.add("line", 0, 0, 0, 5)  # vertical reference at x = 0
    s.add_relation("fixed", anchor)
    line = s.add("line", 0.0, 0.0, 20.0, 0.0)
    cutter = s.add("line", 12, -5, 12, 5)
    s.add_relation("horizontal", line)
    s.add_relation("coincident", line, anchor, pts=("start", "start"))
    s.add_dimension("length", line, 20.0)
    s.add_dimension("hdist", anchor, 20.0, line, pts=("end", "end"))  # end of the anchor to the end of the line: -20 would be x of line end; sign kept by the model
    n0 = len(s.relations)
    msg = s.trim(line, 16, 0)  # remove the part 12..20
    pieces = [e for e in s.entities if e.kind == "line" and e not in (anchor, cutter)]
    assert len(pieces) == 1 and abs(pieces[0].c - 12.0) < 1e-9 and abs(pieces[0].a) < 1e-9
    kinds = sorted(r["kind"] for r in s.relations if pieces[0].id in r["ents"])
    assert kinds == ["coincident", "horizontal", "length"]  # the start joint, the level and the length survive; the hdist to the removed end is dropped
    length = next(r for r in s.relations if r["kind"] == "length" and pieces[0].id in r["ents"])
    assert abs(length["value"] - 12.0) < 1e-12  # kept at the new length (hand check: cut at x = 12)
    assert "dropped" in msg
    res = s.solve()
    assert res.ok and abs(pieces[0].length() - 12) < 1e-6


def test_trim_other_side_keeps_the_end_relations() -> None:
    s = Sketch()
    line = s.add("line", 0.0, 0.0, 20.0, 0.0)
    cutter = s.add("line", 12, -5, 12, 5)
    anchor = s.add("line", 20, -5, 20, 5)
    s.add_relation("fixed", anchor)
    s.add_relation("coincident", line, anchor, pts=("end", "start"))
    s.add_relation("horizontal", line)
    s.trim(line, 6, 0)  # remove 0..12, the end stays
    piece = [e for e in s.entities if e.kind == "line" and e not in (anchor, cutter)][0]
    assert abs(piece.a - 12) < 1e-9 and abs(piece.c - 20) < 1e-9
    joint = [r for r in s.relations if r["kind"] == "coincident"]
    assert len(joint) == 1 and joint[0]["ents"] == [piece.id, anchor.id] and joint[0]["pts"] == ["end", "start"]  # the end joint moved to the piece


def test_trim_arc_keeps_radius_and_centre_relations() -> None:
    s = Sketch()
    arc = s.add_arc(0, 0, 10, 0, 180)
    cutter = s.add("line", 0, -5, 0, 15)  # crosses the arc at its top (0, 10), angle 90 deg
    s.add_dimension("radius", arc, 10.0)
    centre = s.add("circle", 0, 0, 3)
    s.add_relation("concentric", arc, centre)
    s.trim(arc, 10 * math.cos(math.radians(150)), 10 * math.sin(math.radians(150)))  # remove 90..180
    piece = [e for e in s.entities if e.kind == "arc"][0]
    assert abs(piece.d - 0) < 1e-9 and abs(piece.e - 90) < 1e-7
    mine = sorted(r["kind"] for r in s.relations if piece.id in r["ents"])
    assert mine == ["concentric", "radius"]
    assert s.solve().ok


def test_fillet_keeps_length_dimensions_at_the_new_length() -> None:
    s = Sketch()
    bottom, right, top, left = s.add_rect_lines(0, 0, 10, 6)
    s.add_dimension("length", bottom, 10.0)
    s.add_dimension("length", right, 6.0)
    arc = s.fillet(bottom, right, 2.0)
    assert abs(bottom.length() - 8.0) < 1e-9 and abs(right.length() - 4.0) < 1e-9  # hand check: tangent points 2 mm from the corner
    vals = sorted(r["value"] for r in s.relations if r["kind"] == "length")
    assert vals == pytest.approx([4.0, 8.0], abs=1e-9)  # the dimensions follow the shortened lines
    assert s.solve().ok


# ---- gap 6: move, copy, patterns, convert, offset chains and splines -----------------------------------
def test_linear_pattern_copies_entities_and_relations() -> None:
    s = Sketch()
    lines = s.add_rect_lines(0, 0, 10, 6)
    s.add_dimension("length", lines[0], 10.0)
    n_rel = len(s.relations)  # 8 implicit + the dimension
    made = s.linear_pattern(lines, 3, 15.0, 0.0)  # three places 15 mm apart (original included)
    assert len(made) == 8 and len(s.entities) == 12
    assert len(s.relations) == 3 * n_rel  # relations copied with each copy
    xs = sorted(round(e.a, 6) for e in made if e.kind == "line" and abs(e.d - e.b) < 1e-9 and e.c > e.a)  # bottoms
    assert xs == [15.0, 30.0]  # hand check: copies at 15 and 30 mm
    assert s.solve().ok
    grid = Sketch()
    c = grid.add("circle", 0, 0, 1)
    pts = grid.linear_pattern([c], 3, 10, 0, rows=2, row_dx=0, row_dy=7)
    assert sorted((round(e.a), round(e.b)) for e in pts) == [(0, 7), (10, 0), (10, 7), (20, 0), (20, 7)]  # 3 x 2 grid minus the original
    with pytest.raises(ValueError):
        grid.linear_pattern([c], 1, 10, 0)


def test_circular_pattern_hand_positions() -> None:
    s = Sketch()
    c = s.add("circle", 10, 0, 2)
    made = s.circular_pattern([c], 6, (0, 0))  # six places 60 deg apart
    assert len(made) == 5
    for k, e in enumerate(made, start=1):
        assert abs(e.a - 10 * math.cos(math.radians(60 * k))) < 1e-9 and abs(e.b - 10 * math.sin(math.radians(60 * k))) < 1e-9 and e.c == 2
    arc = s.add_arc(0, 0, 5, 0, 90)
    more = s.circular_pattern([arc], 4, (0, 0))
    assert [round(e.d) for e in more] == [90, 180, 270] and [round(e.e) for e in more] == [180, 270, 0]  # quarter arcs round the origin
    part = Sketch()
    d = part.add("circle", 10, 0, 1)
    got = part.circular_pattern([d], 3, (0, 0), 90.0)  # three places spread over 90 deg: 0, 45, 90
    assert abs(got[0].a - 10 * math.cos(math.radians(45))) < 1e-9 and abs(got[1].b - 10) < 1e-9


def test_move_rotate_scale_in_place() -> None:
    s = Sketch()
    ln = s.add("line", 0, 0, 10, 0)
    s.rotate_entities([ln], 90.0)  # about the origin: (10, 0) -> (0, 10)
    assert abs(ln.c) < 1e-9 and abs(ln.d - 10) < 1e-9
    s.move_entities([ln], 5, -2)
    assert (round(ln.a, 9), round(ln.b, 9), round(ln.c, 9), round(ln.d, 9)) == (5, -2, 5, 8)
    r = s.add("rect", 0, 0, 4, 2)
    s.rotate_entities([r], 90.0)  # a quarter turn keeps it axis aligned: corners (0,0) and (4,2) -> (0,0) and (-2,4)
    assert not r.rotatable and (round(r.a, 9), round(r.b, 9), round(r.c, 9), round(r.d, 9)) == (0, 0, -2, 4)
    s.rotate_entities([r], 30.0)  # any other angle makes it a rotatable rectangle
    assert r.rotatable and abs(r.e - 30.0) < 1e-9
    t = Sketch()
    sides = t.add_rect_lines(0, 0, 10, 6)
    t.add_dimension("length", sides[0], 10.0)
    t.scale_entities(sides, 2.0)  # about the origin
    assert abs(sides[0].length() - 20) < 1e-6 and abs(sides[1].length() - 12) < 1e-6
    assert next(rr for rr in t.relations if rr["kind"] == "length")["value"] == 20.0  # the dimension scaled with the geometry
    assert t.solve().ok


def test_move_refused_when_relations_forbid_it_restores_everything() -> None:
    s = Sketch()
    a = s.add("line", 0, 0, 10, 0)
    b = s.add("line", 10, 0, 10, 10)
    s.add_relation("fixed", a)
    s.add_relation("coincident", a, b, pts=("end", "start"))
    with pytest.raises(ValueError):
        s.scale_entities([b], 0)  # nonsense factor
    res = s.move_entities([b], 3, 0)  # coincident pulls it back (fixed line cannot follow)
    assert abs(b.a - 10) < 1e-6  # joint still holds


def _square_lines(s: Sketch) -> list:
    return s.add_rect_lines(0, 0, 10, 10)


def test_offset_chain_inner_corner_is_trimmed() -> None:
    s = Sketch()
    l1 = s.add("line", 0, 0, 10, 0)
    l2 = s.add("line", 10, 0, 10, 10)
    made = s.offset_chain(l1, 2.0, toward=(5, 5))  # to the inside of the L
    assert len(made) == 2
    got = sorted((round(e.a, 6), round(e.b, 6), round(e.c, 6), round(e.d, 6)) for e in made)
    assert got == [(0.0, 2.0, 8.0, 2.0), (8.0, 2.0, 8.0, 10.0)]  # hand check: y = 2 up to x = 8, then x = 8 from y = 2


def test_offset_chain_outer_corner_round_and_miter() -> None:
    s = Sketch()
    l1 = s.add("line", 0, 0, 10, 0)
    l2 = s.add("line", 10, 0, 10, 10)
    made = s.offset_chain(l1, 2.0, toward=(5, -5))
    kinds = [e.kind for e in made]
    assert kinds == ["line", "arc", "line"]  # the outer corner is rounded
    arc = made[1]
    assert abs(arc.a - 10) < 1e-9 and abs(arc.b) < 1e-9 and abs(arc.c - 2) < 1e-9 and abs(arc.d - 270) < 1e-6 and abs(arc.e) < 1e-6  # centre = old corner, radius = distance, from -90 to 0 degrees
    t = Sketch()
    m1 = t.add("line", 0, 0, 10, 0)
    t.add("line", 10, 0, 10, 10)
    mit = t.offset_chain(m1, 2.0, toward=(5, -5), corners="miter")
    got = sorted((round(e.a, 6), round(e.b, 6), round(e.c, 6), round(e.d, 6)) for e in mit)
    assert got == [(0.0, -2.0, 12.0, -2.0), (12.0, -2.0, 12.0, 10.0)]  # sharp corner at (12, -2)


def test_offset_closed_chain_areas() -> None:
    from axiom.engines.sketch import polygon_area
    s = Sketch()
    lines = _square_lines(s)
    out = s.offset_chain(lines[0], 1.0, toward=(-5, -5), corners="miter")  # outside
    prof = [p for p in Sketch(entities=list(out)).profiles()]
    assert len(out) == 4 and abs(abs(polygon_area(prof[0])) - 144.0) < 1e-6  # 12 x 12
    s2 = Sketch()
    lines2 = _square_lines(s2)
    out2 = s2.offset_chain(lines2[0], 1.0, toward=(-5, -5), corners="round")
    assert [e.kind for e in out2].count("arc") == 4
    area = abs(polygon_area(Sketch(entities=list(out2)).profiles()[0]))
    assert abs(area - (100 + 4 * 10 + math.pi)) < 0.05  # hand check: square + four 10 x 1 strips + four quarter discs (pi)
    s3 = Sketch()
    lines3 = _square_lines(s3)
    inner = s3.offset_chain(lines3[0], 1.0, toward=(5, 5))
    assert abs(abs(polygon_area(Sketch(entities=list(inner)).profiles()[0])) - 64.0) < 1e-6  # 8 x 8
    with pytest.raises(ValueError):
        s3.offset_chain(lines3[0], 0.0)


def test_offset_chain_too_large_is_refused() -> None:
    s = Sketch()
    lines = _square_lines(s)
    with pytest.raises(ValueError):
        s.offset_chain(lines[0], 6.0, toward=(5, 5))  # the square would vanish


def test_offset_chain_with_a_tangent_arc() -> None:
    s = Sketch()
    ln = s.add("line", 0, 0, 10, 0)
    arc = s.add_arc(10, 5, 5, 270, 90)  # right half circle from (10, 0) to (10, 10), tangent to the line
    made = s.offset_chain(ln, 1.0, toward=(5, 5))  # left of the travel direction = inside the arc
    kinds = [e.kind for e in made]
    assert kinds == ["line", "arc"]
    assert abs(made[1].c - 4.0) < 1e-9 and abs(made[0].d - 1.0) < 1e-9 and abs(made[0].c - 10) < 1e-9  # radius 5 - 1 = 4, line at y = 1


def test_offset_spline_by_sampling_within_tolerance() -> None:
    from axiom.engines.sketch_edit import OFFSET_TOL_MM
    s = Sketch()
    pts = [(10 * math.cos(math.radians(t)), 10 * math.sin(math.radians(t))) for t in range(0, 91, 15)]
    sp = s.add_spline(pts)
    made = s.offset_chain(sp, 2.0, toward=(20, 20))  # outward
    assert len(made) == 1 and made[0].kind == "spline"
    from axiom.engines.sketch_geom import spline_samples
    radii = [math.hypot(*q) for q in spline_samples(made[0].pts)]
    assert max(abs(r - 12.0) for r in radii) < 0.02  # hand check: the offset of a circle of radius 10 by 2 is the circle of radius 12 (the original spline itself deviates about 1e-4)
    assert "within" in s.last_note and OFFSET_TOL_MM <= 0.01
    with pytest.raises(ValueError):  # radius of curvature 10, offset 15 on the inside folds over
        s.offset_chain(sp, 15.0, toward=(0.5, 0.5))


def _box_shape(x=20.0, y=10.0, z=5.0):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    return BRepPrimAPI_MakeBox(x, y, z).Shape()


def test_convert_edges_of_a_box_and_a_cylinder() -> None:
    pytest.importorskip("OCP")
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    s = Sketch()
    made = s.convert_edges(_box_shape())  # Top plane: the four vertical edges project to points
    assert len(made) == 8 and all(e.kind == "line" for e in made)  # top and bottom outlines coincide
    xs = [v for e in made for v in (e.a, e.c)]
    ys = [v for e in made for v in (e.b, e.d)]
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((0, 20, 0, 10))
    assert "skipped" in s.last_note and "4 edge(s)" in s.last_note
    cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(3, 3, 0), gp_Dir(0, 0, 1)), 4.0, 5.0).Shape()
    t = Sketch()
    circles = t.convert_edges(cyl)
    assert sorted(e.kind for e in circles) == ["circle", "circle"] and all(abs(e.a - 3) < 1e-9 and abs(e.b - 3) < 1e-9 and abs(e.c - 4) < 1e-9 for e in circles)
    from axiom.engines.refgeom import STANDARD
    f = Sketch()
    f.place_on(STANDARD["Front plane"])  # sketch x = world x, sketch y = world z
    lines = f.convert_edges(cyl)  # circles seen edge-on become segments 8 mm long at heights 0 and 5, the seam is a vertical line
    flat = sorted((round(min(e.a, e.c), 6), round(max(e.a, e.c), 6), round(e.b, 6), round(e.d, 6)) for e in lines if e.kind == "line" and abs(e.b - e.d) < 1e-9)
    assert flat == [(-1.0, 7.0, 0.0, 0.0), (-1.0, 7.0, 5.0, 5.0)]  # hand check: x from 3 - 4 to 3 + 4


def test_convert_edges_by_pick_descriptor_and_tilted_circle() -> None:
    pytest.importorskip("OCP")
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
    from axiom.engines.picking import Topology
    box = _box_shape()
    topo = Topology(box)
    top_edge = next(i for i, e in enumerate(topo.edges) if e.type == "line" and abs(e.centre[2] - 5) < 1e-9 and abs(e.centre[0] - 10) < 1e-9 and abs(e.centre[1]) < 1e-9)  # the top front edge along x
    desc = topo.descriptor("edge", top_edge)
    s = Sketch()
    made = s.convert_edges(box, [desc])  # by descriptor, as a feature would store it
    assert len(made) == 1 and sorted((made[0].a, made[0].c)) == pytest.approx([0, 20]) and made[0].b == pytest.approx(0) and made[0].d == pytest.approx(0)
    tilt = math.radians(60)  # circle plane turned 60 degrees from the sketch plane
    circ = gp_Circ(gp_Ax2(gp_Pnt(5, 5, 0), gp_Dir(math.sin(tilt), 0, math.cos(tilt))), 4.0)
    edge = BRepBuilderAPI_MakeEdge(circ).Edge()
    t = Sketch()
    ell = t.convert_edges(edge)
    assert len(ell) == 1 and ell[0].kind == "ellipse"
    e = ell[0]
    assert abs(e.a - 5) < 1e-9 and abs(e.b - 5) < 1e-9
    assert sorted((e.c, e.d)) == pytest.approx([4 * math.cos(tilt), 4.0])  # hand check: a circle of radius 4 tilted by 60 degrees projects to semi-axes 4 and 4 cos 60 = 2


# ---- gap 1: conics ---------------------------------------------------------------------------------------
def test_parabola_by_focus_and_vertex_hand_check() -> None:
    from axiom.engines.sketch import polygon_area
    from axiom.engines.sketch_geom import spline_samples
    s = Sketch()
    par = s.add_parabola((0, 2), (0, 0), 8.0)  # focal length f = 2: y = x^2 / 8, from x = -8 to 8
    assert par.kind == "spline" and par.meta["conic"] == "parabola"
    for x, y in par.pts:  # fit points lie exactly on the curve
        assert abs(y - x * x / 8) < 1e-9
    assert abs(par.pts[0][0] + 8) < 1e-9 and abs(par.pts[-1][0] - 8) < 1e-9 and abs(par.pts[0][1] - 8) < 1e-9
    worst = max(abs(y - x * x / 8) / math.sqrt(1 + (x / 4) ** 2) for x, y in spline_samples(par.pts, 8))
    assert worst <= 0.005 and par.meta["tolerance_mm"] <= 0.005  # stated tolerance holds
    s.add("line", 8, 8, -8, 8)  # close it with the chord at y = 8
    prof = s.profiles()
    assert len(prof) == 1
    assert abs(abs(polygon_area(prof[0])) - 256 / 3) < 0.02  # hand check: 2/3 x 16 x 8 = 85.333 mm2
    assert "within" in s.last_note


def test_parabola_with_tilted_axis_and_three_points() -> None:
    s = Sketch()
    par = s.add_parabola((3, 4), (0, 0), 5.0)  # axis along (3, 4)/5, f = 5
    ax, ay = 3 / 5, 4 / 5
    for px, py in par.pts:  # local y along the axis, x across: y = x^2 / 20
        x, y = px * ay - py * ax, px * ax + py * ay
        assert abs(y - x * x / 20) < 1e-9
    t = Sketch()
    q = t.add_parabola_3pt((0, 0), (1, 1), (2, 0))  # y = -x^2 + 2x
    for x, y in q.pts:
        assert abs(y - (-x * x + 2 * x)) < 1e-9
    assert abs(q.pts[0][0]) < 1e-12 and abs(q.pts[-1][0] - 2) < 1e-12
    with pytest.raises(ValueError):
        t.add_parabola_3pt((0, 0), (1, 0), (2, 0))  # collinear
    with pytest.raises(ValueError):
        t.add_parabola((1, 1), (1, 1), 3.0)


def test_hyperbola_branch_hand_check() -> None:
    from axiom.engines.sketch_geom import spline_samples
    s = Sketch()
    h = s.add_hyperbola((0, 0), (3, 0), (5, 0), 8.0)  # a = 3, c = 5 -> b = 4
    assert abs(h.meta["b"] - 4) < 1e-12 and abs(h.meta["a"] - 3) < 1e-12
    for x, y in h.pts:
        assert abs(x * x / 9 - y * y / 16 - 1) < 1e-9  # exactly on x^2/9 - y^2/16 = 1
    assert abs(abs(h.pts[0][1]) - 8) < 1e-9  # reaches the given half height
    assert max(abs((x / 3) ** 2 - (y / 4) ** 2 - 1) / math.hypot(2 * x / 9, 2 * y / 16) for x, y in spline_samples(h.pts, 8)) <= 0.005
    t = Sketch()
    g = t.add_hyperbola_3pt((0, 0), (3, 0), (5, 16 / 3))  # through (5, 16/3): b = 4 as well
    assert abs(g.meta["b"] - 4) < 1e-9
    with pytest.raises(ValueError):
        t.add_hyperbola((0, 0), (3, 0), (2, 0), 5.0)  # focus inside the vertex


def test_conic_works_in_a_profile_and_in_the_exact_kernel() -> None:
    pytest.importorskip("OCP")
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from axiom.engines.features import sketch_faces
    s = Sketch()
    s.add_parabola((0, 2), (0, 0), 8.0)
    s.add("line", 8, 8, -8, 8)
    faces = sketch_faces(s)
    assert len(faces) == 1
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(faces[0], props)
    assert abs(props.Mass() - 256 / 3) < 0.02  # the exact B-spline face has the hand-calculated area within the tolerance


# ---- gap 1: text -----------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def _qt_app(qapp):  # pytest-qt's application, so that window tests in the same session do not meet a second QGuiApplication
    import os
    from PySide6.QtGui import QFontDatabase
    app = qapp
    for path in ("C:/Windows/Fonts/arial.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):  # the offscreen platform has no system fonts: load one from a file when the machine has it
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)
            break
    return app


def _text_or_skip(sketch, string, size=10.0, **kw):
    try:
        ent = sketch.add_text(string, 0, 0, size, **kw)
    except ValueError as exc:  # no fonts in this headless Qt
        pytest.skip(f"no usable font outline here: {exc}")
    probe = Sketch()
    if sum(probe.add_text("O", 0, 0, 10).meta["holes"]) != 1:  # a missing font gives a plain box for every glyph
        pytest.skip("no real font available to Qt on this machine (headless Qt ships none)")
    return ent


def test_text_outline_counters_and_size(_qt_app) -> None:
    s = Sketch()
    o = _text_or_skip(s, "O", 10.0)
    holes = o.meta["holes"]
    assert holes.count(True) == 1 and holes.count(False) == 1  # an O has one outer contour and one counter
    from axiom.engines.sketch_text import text_contours, text_groups
    cs = text_contours(o)
    ys = [p[1] for pts, _h in cs for p in pts]
    assert 0.5 * 10 < max(ys) - min(ys) < 1.1 * 10  # cap-height range of a 10 mm em (font dependent, so only the range is checked)
    outer, inners = text_groups(o)[0]
    assert len(inners) == 1
    # the bridged polygon has the area of outer minus counter
    from axiom.engines.sketch import polygon_area
    from axiom.engines.sketch_text import text_polygons
    a_out, a_in = polygon_area(outer), polygon_area(inners[0])
    assert a_out > 0 > a_in
    assert abs(polygon_area(text_polygons(o)[0]) - (a_out + a_in)) < 1e-9 * max(1, a_out)
    # profiles (mesh extrude) use the bridged polygon: volume = (outer - counter) x depth
    from axiom.engines.sketch import extrude
    res = extrude(s, 3.0)
    assert abs(res.volume_mm3 - (a_out + a_in) * 3.0) < 1e-6 * a_out * 3.0 and res.profiles == 1


def test_text_is_stored_so_a_saved_sketch_rebuilds_the_same_outline(_qt_app) -> None:
    s = Sketch()
    h = _text_or_skip(s, "H", 8.0, rotation_deg=0.0)
    from axiom.engines.sketch_text import text_contours
    before = text_contours(h)
    again = Sketch.from_dict(__import__("json").loads(__import__("json").dumps(s.to_dict())))  # save and load
    e2 = again.entities[0]
    assert e2.kind == "text" and text_contours(e2) == before  # same polygons, no font needed
    moved = Sketch.from_dict(s.to_dict())
    moved.rotate_entities(moved.entities, 90.0)  # rotation turns the stored outline
    p0 = text_contours(moved.entities[0])[0][0][0]
    q0 = before[0][0][0]
    assert abs(p0[0] + q0[1]) < 1e-9 and abs(p0[1] - q0[0]) < 1e-9  # (x, y) -> (-y, x)
    with pytest.raises(ValueError):
        s.add_text("   ", 0, 0, 5)


def test_text_cut_in_the_exact_kernel_has_counters(_qt_app) -> None:
    pytest.importorskip("OCP")
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from axiom.engines.features import sketch_faces
    from axiom.engines.sketch import polygon_area
    from axiom.engines.sketch_text import text_groups
    s = Sketch()
    o = _text_or_skip(s, "O", 12.0)
    faces = sketch_faces(s)
    assert len(faces) == 1
    props = GProp_GProps()
    BRepGProp.SurfaceProperties_s(faces[0], props)
    outer, inners = text_groups(o)[0]
    assert abs(props.Mass() - (polygon_area(outer) + polygon_area(inners[0]))) < 1e-6 * polygon_area(outer)  # the face is the ring, not the disc


# ---- gap 7: undo/redo in the canvas and the relation list ----------------------------------------------------
from test_ui import window  # noqa: E402,F401  shared fixture


def test_canvas_undo_redo_covers_every_kind_of_change(window) -> None:
    window.open_workspace("cad")
    page = window.pages["cad"]
    page.tool_buttons["Sketch"].click()
    v = page.sketch_view
    v.set_tool("rect")
    v.click_mm(0, 0)
    rect = v.click_mm(10, 6)
    assert rect is not None and len(v.sketch.entities) == 1
    v.set_tool("circle")
    v.click_mm(30, 0)
    v.click_mm(33, 0)
    assert len(v.sketch.entities) == 2
    assert v.undo() and len(v.sketch.entities) == 1  # the circle is gone
    assert v.undo() and len(v.sketch.entities) == 0  # then the rectangle
    assert not v.undo()  # nothing more
    assert v.redo() and len(v.sketch.entities) == 1 and v.redo() and len(v.sketch.entities) == 2
    assert not v.redo()
    # a dimension (changes the geometry and the relations) is one step
    v.selected = v.sketch.entities[0]
    page.dim_value.setValue(20)
    page.apply_dimension()
    assert abs(v.sketch.entities[0].c) == pytest.approx(20, abs=1e-6)
    assert v.undo()
    assert abs(v.sketch.entities[0].c) == pytest.approx(10, abs=1e-6) and not v.sketch.relations
    assert v.redo() and abs(v.sketch.entities[0].c) == pytest.approx(20, abs=1e-6) and len(v.sketch.relations) == 1
    # a new change after an undo clears the redo chain
    v.undo()
    v.set_tool("line")
    v.click_mm(0, 20)
    v.click_mm(5, 25)
    v.finish_chain()
    assert not v.can_redo()
    # Delete is undoable too
    v.selected = v.sketch.entities[-1]
    n = len(v.sketch.entities)
    v.delete_selected()
    assert len(v.sketch.entities) == n - 1 and v.undo() and len(v.sketch.entities) == n


def test_canvas_drag_is_one_undo_step_and_keys_work(window) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent
    window.open_workspace("cad")
    page = window.pages["cad"]
    page.tool_buttons["Sketch"].click()
    v = page.sketch_view
    ln = v.sketch.add("line", 0, 0, 10, 0)
    v.refresh_analysis()
    steps = len(v._undo)
    v.set_tool("select")
    v.begin_drag(5, 0)
    for k in range(1, 6):
        v.drag_to(5 + k, 2 * k)
    v.end_drag()
    assert len(v._undo) == steps + 1  # the whole drag is one step
    assert ln.a == pytest.approx(5.0, abs=1e-6)  # moved by (5, 10)
    v.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Z, Qt.ControlModifier))
    assert v.sketch.entities[0].a == pytest.approx(0.0, abs=1e-9)  # Ctrl+Z restored the line
    v.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_Y, Qt.ControlModifier))
    assert v.sketch.entities[0].a == pytest.approx(5.0, abs=1e-6)  # Ctrl+Y again


def test_relation_rows_suppress_delete_and_edit_value() -> None:
    s = Sketch()
    a = s.add("line", 0, 0, 10, 0.5)
    s.add_relation("horizontal", a)
    s.add_dimension("length", a, 12.0)
    rows = s.relation_rows()
    assert [r["kind"] for r in rows] == ["horizontal", "length"] and rows[1]["dimension"] and rows[1]["value"] == 12.0
    assert "length 12 mm" in rows[1]["text"]
    s.set_relation_suppressed(0, True)  # horizontal off: the line may tilt again
    assert s.relation_rows()[0]["suppressed"]
    s.add_dimension("vdist", a, 3.0, a, pts=("start", "end"))  # a vertical offset of 3 mm is now allowed
    assert abs(a.d - a.b - 3.0) < 1e-6 and abs(a.length() - 12.0) < 1e-6
    with pytest.raises(ValueError):  # switching the level relation back on conflicts with the vertical offset: refused, stays off
        s.set_relation_suppressed(0, False)
    assert s.relation_rows()[0]["suppressed"]
    s.set_dimension_value(1, 20.0)  # edit the length
    assert abs(a.length() - 20.0) < 1e-6 and abs(a.d - a.b - 3.0) < 1e-6
    s.delete_relation(2)  # remove the vertical offset
    s.set_relation_suppressed(0, False)  # now the level relation can come back
    assert abs(a.d - a.b) < 1e-6 and abs(a.length() - 20.0) < 1e-6
    assert s.solve().ok
    # suppressed relations are ignored and conflict indexes refer to the full list
    t = Sketch()
    b = t.add("line", 0, 0, 10, 0)
    t.add_dimension("length", b, 10.0)
    t.set_relation_suppressed(0, True)
    t.add_dimension("length", b, 12.0)  # no conflict while the first is suppressed
    with pytest.raises(ValueError) as err:
        t.set_relation_suppressed(0, False)
    assert "length 10" in str(err.value) and "length 12" in str(err.value)


def test_relation_list_panel_in_the_sketch_page(window) -> None:
    from PySide6.QtCore import Qt
    window.open_workspace("cad")
    page = window.pages["cad"]
    page.tool_buttons["Sketch"].click()
    v = page.sketch_view
    v.set_tool("line")
    v.click_mm(0, 0)
    l1 = v.click_mm(20, 3)
    v.finish_chain()
    page.dim_value.setValue(25)
    v.selected = l1
    page.apply_dimension()
    v.changed.emit()
    lst = page.relation_list
    assert lst.count() == 1 and "length 25 mm" in lst.item(0).text() and lst.item(0).checkState() == Qt.Checked
    v.set_tool("rel_horizontal")
    v.click_mm((l1.a + l1.c) / 2, (l1.b + l1.d) / 2)
    assert lst.count() == 2
    lst.item(1).setCheckState(Qt.Unchecked)  # suppress "horizontal" from the list
    assert v.sketch.relations[1].get("suppressed") is True
    assert lst.item(1).checkState() == Qt.Unchecked
    lst.setCurrentRow(0)
    page.delete_selected_relation()  # delete the length dimension
    assert [r["kind"] for r in v.sketch.relations] == ["horizontal"] and lst.count() == 1
    assert v.undo() and len(v.sketch.relations) == 2  # undo brings it back


def test_new_canvas_tools_create_entities_and_text_and_chain_offset(window) -> None:
    window.open_workspace("cad")
    page = window.pages["cad"]
    page.tool_buttons["Sketch"].click()
    v = page.sketch_view
    page.tool_buttons["Centre rectangle"].click()
    v.click_mm(0, 0)
    v.click_mm(4, 3)  # middle of a side: direction atan2(3, 4), half width 5
    r = v.click_mm(-3, 4)  # half height = distance of (-3, 4) from the width axis = |-(-3)*3/5*... | = 5
    assert r is not None and r.rotatable and r.c == pytest.approx(10) and r.d == pytest.approx(10)
    for name in ("Parabola", "Hyperbola"):
        assert page.tool_buttons[name].isEnabled()
    page.tool_buttons["Parabola (3 points)"].click()
    v.click_mm(0, 0)
    v.click_mm(1, 1)
    par = v.click_mm(2, 0)
    assert par is not None and par.meta["conic"] == "parabola"
    page.tool_buttons["Sketch undo"].click()  # ribbon button
    assert par not in v.sketch.entities
    # offset tool offsets whole chains
    v.sketch.entities.clear()
    l1 = v.sketch.add("line", 0, 0, 10, 0)
    v.sketch.add("line", 10, 0, 10, 10)
    v.set_tool("offset")
    v.click_mm(5, 0)  # pick the first line
    made = v.click_mm(5, 2)  # click 2 mm to the left side
    assert made is not None and len(v.sketch.entities) == 4  # both lines offset, joined at the inner corner
    # fillet between a line and an arc through the canvas
    v.sketch.entities.clear()
    v.sketch.add("line", 10, 0, 30, 0)
    v.sketch.add_arc(0, 0, 10, 0, 90)
    v.corner_size = 2.0
    v.set_tool("fillet")
    v.click_mm(20, 0)
    f = v.click_mm(7.07, 7.07)
    assert f is not None and f.kind == "arc" and f.c == pytest.approx(2.0)
    v.repaint()


def test_convert_entities_button_projects_the_part_edges(window) -> None:
    pytest.importorskip("OCP")
    window.open_workspace("cad")
    page = window.pages["cad"]
    page.tool_buttons["Sketch"].click()
    v = page.sketch_view
    v.set_tool("rect")
    v.click_mm(0, 0)
    v.click_mm(30, 20)
    page.depth.setValue(8)
    page.extrude_sketch()  # a 30 x 20 x 8 body
    assert page.part_shape is not None
    page.tool_buttons["Sketch"].click()  # new sketch on the Top plane
    page.tool_buttons["Convert entities"].click()  # every edge of the part
    lines = [e for e in page.sketch_view.sketch.entities if e.kind == "line"]
    assert len(lines) == 8  # top and bottom outline (the four vertical edges project to points)
    xs = [x for e in lines for x in (e.a, e.c)]
    ys = [y for e in lines for y in (e.b, e.d)]
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((0, 30, 0, 20), abs=1e-6)
    assert page.sketch_view.undo() and not page.sketch_view.sketch.entities  # one undo step removes the converted edges


# ---- compatibility and parity ------------------------------------------------------------------------------
def test_old_saved_sketches_still_load_and_new_fields_round_trip() -> None:
    import json
    old = {"name": "Old", "plane": "Top plane", "next_id": 3, "entities": [{"kind": "rect", "a": 0, "b": 0, "c": 4, "d": 2, "id": 1, "e": 0.0, "pts": [], "construction": False}, {"kind": "circle", "a": 1, "b": 1, "c": 1, "d": 0.0, "id": 2, "e": 0.0, "pts": [], "construction": False}], "relations": []}  # a file from before this change
    s = Sketch.from_dict(old)
    assert not s.entities[0].rotatable and s.entities[0].meta == {}
    assert len(s.profiles()) == 2
    t = Sketch()
    t.add_rect_center(0, 0, 4, 2, 15)
    t.add_parabola((0, 1), (0, 0), 3)
    back = Sketch.from_dict(json.loads(json.dumps(t.to_dict())))
    assert back.entities[0].rotatable and back.entities[0].e == pytest.approx(15) and back.entities[1].meta["conic"] == "parabola"


def test_degrees_of_freedom_agree_between_svd_and_pivoted_qr(monkeypatch) -> None:
    from axiom.engines import sketch_solver as sv
    results = {}
    for numpy_on in (True, False):
        monkeypatch.setattr(sv, "USE_NUMPY", numpy_on)
        s = Sketch()
        lines = s.add_polygon(0, 0, 10, 6)  # hexagon: 6 lines (24 numbers) + circle (3): relations leave a few degrees
        s.add_dimension("length", lines[0], 8.0)
        r = s.add_rect_center(30, 0, 10, 6, 20)
        s.add_dimension("length", r, 10.0, pts=("bottom",))
        res = s.solve()
        results[numpy_on] = (res.dof, res.status, sorted(res.entity_state.items()))
    assert results[True] == results[False]
    # hand count for the hexagon alone: 6 lines x 4 numbers + 3 circle numbers = 27 unknowns; 6 joints x 2 + 6 on-circle + 5 equal = 23 rows,
    # leaving 4 = centre (2), rotation (1) and size (1); the length dimension fixes the size -> 3 left, and the rectangle (5 unknowns, 1 dimension) leaves 4
    assert results[True][0] == 3 + 4
