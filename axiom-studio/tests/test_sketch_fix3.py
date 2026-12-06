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
