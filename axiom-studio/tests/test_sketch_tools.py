"""Sketcher tests: arcs, splines, trim, extend, offset, mirror, relations and driving dimensions, then extrude and revolve of the new entities. Every number is compared with a hand calculation."""  # module purpose
import math  # hand calculations

import pytest  # test framework

from axiom.engines import sketch as sk  # sketch engine
from axiom.engines import sketch_geom as geom  # geometry helpers


def area(s):  # total area of the closed outlines
    return sum(sk.polygon_area(p) for p in s.profiles())  # shoelace sum


# ---- arcs ---------------------------------------------------------------------------
def test_arc_three_point_circle():  # points (10,0), (0,10), (-10,0) lie on a circle of radius 10 about the origin
    s = sk.Sketch()  # empty
    a = s.add_arc_3pt((10, 0), (0, 10), (-10, 0))  # arc
    assert (a.a, a.b, a.c) == pytest.approx((0, 0, 10), abs=1e-9)  # centre and radius
    assert (a.d, a.e) == pytest.approx((0, 180))  # runs anticlockwise from 0 to 180
    assert geom.arc_sweep(a) == pytest.approx(180)  # half circle
    b = s.add_arc_3pt((10, 0), (0, -10), (-10, 0))  # the other half, drawn through the bottom
    assert geom.arc_sweep(b) == pytest.approx(180) and b.d == pytest.approx(180)  # anticlockwise from 180 to 360


def test_arc_three_point_collinear_refused():  # no circle through a straight line
    with pytest.raises(ValueError):  # error
        sk.Sketch().add_arc_3pt((0, 0), (1, 0), (2, 0))  # collinear


def test_arc_centre_and_ends():  # centre (0,0), start (5,0), end ray through (0,5): quarter circle
    a = sk.Sketch().add_arc_centre((0, 0), (5, 0), (0, 9))  # arc
    assert a.c == pytest.approx(5) and geom.arc_sweep(a) == pytest.approx(90)  # radius 5, 90 degrees


def test_half_disc_area_and_two_arc_disc():  # half disc r 10: 157.08 mm2; disc from two arcs: 314.16
    s = sk.Sketch()  # empty
    s.add_arc(0, 0, 10, 0, 180)  # upper half circle
    s.add("line", -10, 0, 10, 0)  # diameter
    assert area(s) == pytest.approx(math.pi * 100 / 2, rel=0.001)  # chords under-estimate by < 0.1 %
    d = sk.Sketch()  # two half circles
    d.add_arc(0, 0, 10, 0, 180)  # top
    d.add_arc(0, 0, 10, 180, 360)  # bottom
    assert area(d) == pytest.approx(math.pi * 100, rel=0.001)  # full disc
    assert sk.extrude(d, 2).volume_mm3 == pytest.approx(math.pi * 100 * 2, rel=0.001)  # mesh prism


def test_arc_drawn_backwards_still_closes():  # an arc entered end-first joins the same loop
    s = sk.Sketch()  # empty
    s.add_arc(0, 0, 10, 0, 180)  # top
    s.add("line", 10, 0, -10, 0)  # line drawn in the opposite direction
    assert area(s) == pytest.approx(math.pi * 50, rel=0.001)  # half disc


# ---- splines ------------------------------------------------------------------------
def test_spline_through_collinear_points_is_straight():  # collinear fit points: the closed shape is a 10 x 4 rectangle
    s = sk.Sketch()  # empty
    s.add_spline([(0, 0), (5, 0), (10, 0)])  # straight spline
    s.add("line", 10, 0, 10, 4)
    s.add("line", 10, 4, 0, 4)
    s.add("line", 0, 4, 0, 0)
    assert area(s) == pytest.approx(40, rel=1e-9)  # 10 x 4
    assert sk.extrude(s, 3).volume_mm3 == pytest.approx(120, rel=1e-9)  # times 3


def test_spline_passes_through_fit_points():  # the sampled curve contains every fit point
    pts = [(0, 0), (4, 3), (9, -2), (14, 1)]  # fit points
    smp = geom.spline_samples(pts)  # samples
    for q in pts:  # each point
        assert min(math.hypot(q[0] - x, q[1] - y) for x, y in smp) < 1e-9  # on the curve


def test_spline_needs_two_points():  # input check
    with pytest.raises(ValueError):  # error
        sk.Sketch().add_spline([(0, 0)])  # one point


# ---- trim, extend, offset, mirror ---------------------------------------------------
def test_trim_line_at_crossing():  # horizontal line crossed at x = 0; trimming the right half leaves (-10,0)-(0,0)
    s = sk.Sketch()  # empty
    h = s.add("line", -10, 0, 10, 0)  # horizontal
    s.add("line", 0, -10, 0, 10)  # vertical cutter
    s.trim(h, 5, 0)  # click on the right half
    lines = [e for e in s.entities if e.kind == "line" and e.b == e.d == 0]  # what is left of the horizontal
    assert len(lines) == 1 and (lines[0].a, lines[0].c) == pytest.approx((-10, 0))  # left half only


def test_trim_middle_between_two_cutters_leaves_two_pieces():  # cutters at x = -2 and x = 3, click at x = 0 removes [-2, 3]
    s = sk.Sketch()  # empty
    h = s.add("line", -10, 0, 10, 0)  # target
    s.add("line", -2, -5, -2, 5)  # cutter 1
    s.add("line", 3, -5, 3, 5)  # cutter 2
    s.trim(h, 0, 0)  # trim
    xs = sorted((min(e.a, e.c), max(e.a, e.c)) for e in s.entities if e.b == e.d == 0)  # remaining pieces
    assert [v for pair in xs for v in pair] == pytest.approx([-10, -2, 3, 10])  # both ends remain


def test_trim_circle_between_two_lines_leaves_270_degrees():  # lines through the centre cut a circle at 0, 90, 180, 270; removing one quarter leaves three quarters
    s = sk.Sketch()  # empty
    c = s.add("circle", 0, 0, 5)  # circle
    s.add("line", -8, 0, 8, 0)  # cutter
    s.add("line", 0, -8, 0, 8)  # cutter
    s.trim(c, 3.5, 3.5)  # click in the first quadrant
    arcs = [e for e in s.entities if e.kind == "arc"]  # remaining arcs
    assert not any(e.kind == "circle" for e in s.entities)  # circle replaced
    assert sum(geom.arc_sweep(a) for a in arcs) == pytest.approx(270)  # three quarters
    assert all(a.c == pytest.approx(5) for a in arcs)  # same radius


def test_trim_arc_by_line():  # arc 0..180 r 10 crossed by x = 0 at 90 degrees; trim the right part leaves 90..180
    s = sk.Sketch()  # empty
    a = s.add_arc(0, 0, 10, 0, 180)  # arc
    s.add("line", 0, -3, 0, 20)  # cutter
    s.trim(a, 9, 3)  # click on the right part
    left = [e for e in s.entities if e.kind == "arc"]  # remaining
    assert len(left) == 1 and (left[0].d, left[0].e) == pytest.approx((90, 180))  # left quarter


def test_trim_without_crossing_removes_entity_and_rect_refused():  # nothing cuts it
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 5, 0)  # lone line
    s.trim(ln, 1, 0)  # trim
    assert s.entities == []  # gone
    r = s.add("rect", 0, 0, 5, 5)  # rectangle
    with pytest.raises(ValueError):  # not trimmable
        s.trim(r, 0, 0)  # refused


def test_extend_line_to_next_entity():  # line (0,0)-(5,0) extended to the vertical line x = 12
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 5, 0)  # target
    s.add("line", 12, -5, 12, 5)  # boundary
    s.extend(ln, 4.5, 0)  # click near the end
    assert (ln.c, ln.d) == pytest.approx((12, 0)) and (ln.a, ln.b) == (0, 0)  # end moved, start kept
    s2 = sk.Sketch()  # nothing in the way
    l2 = s2.add("line", 0, 0, 5, 0)  # line
    with pytest.raises(ValueError):  # no target
        s2.extend(l2, 5, 0)  # refused


def test_extend_start_of_line():  # the start is extended when it is nearer the click
    s = sk.Sketch()  # empty
    ln = s.add("line", 5, 0, 10, 0)  # target
    s.add("line", -3, -5, -3, 5)  # boundary
    s.extend(ln, 5.2, 0)  # near the start
    assert (ln.a, ln.b) == pytest.approx((-3, 0)) and ln.c == 10  # start moved


def test_extend_arc_to_line():  # arc r 10 from 0 to 45 degrees extended anticlockwise until the line x = 0 (at 90 degrees)
    s = sk.Sketch()  # empty
    a = s.add_arc(0, 0, 10, 0, 45)  # arc
    s.add("line", 0, -20, 0, 20)  # boundary
    s.extend(a, *geom.arc_point(a, 45))  # click at the end
    assert a.e == pytest.approx(90) and a.d == pytest.approx(0)  # now a quarter circle


def test_offset_line_circle_arc_rect():  # offsets by hand
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 10, 0)  # line along x
    o = s.offset(ln, 3)  # positive = left = +y
    assert (o.a, o.b, o.c, o.d) == pytest.approx((0, 3, 10, 3))  # moved up 3
    o = s.offset(ln, 3, toward=(5, -9))  # click below
    assert (o.b, o.d) == pytest.approx((-3, -3))  # moved down 3
    c = s.add("circle", 1, 2, 5)  # circle
    assert s.offset(c, 2).c == pytest.approx(7) and s.offset(c, 2, toward=(1, 2)).c == pytest.approx(3)  # outward 7, inward 3
    a = s.add_arc(0, 0, 10, 20, 80)  # arc
    oa = s.offset(a, 4)  # outward
    assert oa.c == pytest.approx(14) and (oa.d, oa.e) == pytest.approx((20, 80))  # same angles
    r = s.add("rect", 0, 0, 20, 10)  # rectangle
    g = s.offset(r, 2)  # grown
    assert (g.a, g.b, g.c, g.d) == pytest.approx((-2, -2, 24, 14))  # 2 more each side
    with pytest.raises(ValueError):  # would vanish
        s.offset(r, -6)  # shrink by 6 each side on a 10 high rectangle
    with pytest.raises(ValueError):  # circle collapses
        s.offset(c, -5)  # radius 0


def test_mirror_arc_line_and_rect_about_axes_and_line():  # mirror results by hand
    s = sk.Sketch()  # empty
    a = s.add_arc(10, 0, 5, 0, 90)  # quarter circle right of the y axis
    (m,) = s.mirror([a], "y")  # mirror in the y axis
    assert (m.a, m.b, m.c) == pytest.approx((-10, 0, 5)) and (m.d, m.e) == pytest.approx((90, 180))  # becomes 90..180
    ln = s.add("line", 1, 0, 3, 0)  # line
    axis = s.add("line", 0, 0, 5, 5)  # y = x
    (ml,) = s.mirror([ln], axis)  # mirror in y = x
    assert (ml.a, ml.b, ml.c, ml.d) == pytest.approx((0, 1, 0, 3))  # swapped coordinates
    r = s.add("rect", 1, 2, 4, 3)  # rectangle
    (mr,) = s.mirror([r], "x")  # mirror in the x axis
    assert sorted((mr.b, mr.b + mr.d)) == pytest.approx([-5, -2]) and abs(mr.c) == 4  # y range -5..-2
    sp = s.add_spline([(1, 1), (2, 3), (4, 2)])  # spline
    (ms,) = s.mirror([sp], "x")  # mirror
    assert ms.pts == [[1, -1], [2, -3], [4, -2]]  # y negated


# ---- relations and dimensions -------------------------------------------------------
def right_triangle():  # roughly drawn triangle: legs 28 and 33, not square to the axes
    s = sk.Sketch()  # empty
    l1 = s.add("line", 0, 0, 28, 2)  # bottom
    l2 = s.add("line", 28, 2, 29, 35)  # right side
    l3 = s.add("line", 29, 35, 0, 0)  # hypotenuse
    return s, l1, l2, l3  # parts


def test_relations_make_a_3_4_5_triangle():  # horizontal + vertical + lengths 30 and 40 give a 30-40-50 triangle of area 600
    s, l1, l2, l3 = right_triangle()  # sketch
    s.add_relation("coincident", l1, l2, pts=("end", "start"))  # corner 1
    s.add_relation("coincident", l2, l3, pts=("end", "start"))  # corner 2
    s.add_relation("coincident", l3, l1, pts=("end", "start"))  # corner 3
    s.add_relation("horizontal", l1)  # bottom level
    s.add_relation("vertical", l2)  # side upright
    s.add_dimension("length", l1, 30)  # 30
    res = s.add_dimension("length", l2, 40)  # 40
    assert res.ok and res.dof == 2  # only the position (x, y) is left free
    assert l1.length() == pytest.approx(30, abs=1e-6) and l2.length() == pytest.approx(40, abs=1e-6)  # sizes
    assert l3.length() == pytest.approx(50, abs=1e-5)  # Pythagoras
    assert l1.d == pytest.approx(l1.b, abs=1e-9) and l2.c == pytest.approx(l2.a, abs=1e-9)  # directions
    assert area(s) == pytest.approx(600, rel=1e-6)  # half of 30 x 40
    assert sk.extrude(s, 2).volume_mm3 == pytest.approx(1200, rel=1e-6)  # times 2


def test_dimension_edit_moves_connected_geometry():  # changing a driving length keeps the corners joined
    s, l1, l2, l3 = right_triangle()  # sketch
    s.add_relation("coincident", l1, l2, pts=("end", "start"))  # corner
    s.add_relation("coincident", l2, l3, pts=("end", "start"))  # corner
    s.add_relation("coincident", l3, l1, pts=("end", "start"))  # corner
    s.add_relation("horizontal", l1)  # level
    s.add_relation("vertical", l2)  # upright
    s.add_dimension("length", l1, 30)  # 30
    s.add_dimension("length", l2, 40)  # 40
    next(r for r in s.relations if r["kind"] == "length" and r["ents"] == [l1.id])["value"] = 60  # edit the dimension
    assert s.solve().ok  # re-solve
    assert area(s) == pytest.approx(0.5 * 60 * 40, rel=1e-6)  # 1200
    assert (l2.a, l2.b) == pytest.approx((l1.c, l1.d), abs=1e-6)  # corner still joined


def test_tangent_equal_parallel_perpendicular_radius():  # several relations at once
    s = sk.Sketch()  # empty
    c = s.add("circle", 0, 0, 5)  # circle
    t = s.add("line", -10, 7, 10, 7)  # line above it
    s.add_relation("horizontal", t)  # level
    s.add_relation("tangent", t, c)  # touching the circle
    assert abs(t.b - c.b) == pytest.approx(c.c, abs=1e-6) and t.b == pytest.approx(t.d)  # one radius from the centre
    c2 = s.add("circle", 30, 0, 2)  # second circle
    s.add_relation("equal", c, c2)  # same radius
    assert c2.c == pytest.approx(c.c, abs=1e-6)  # equal
    s.add_dimension("diameter", c, 16)  # driving diameter
    assert c.c == pytest.approx(8, abs=1e-6) and c2.c == pytest.approx(8, abs=1e-6) and abs(t.b - c.b) == pytest.approx(8, abs=1e-5)  # all follow
    l1 = s.add("line", 0, 20, 10, 21)  # line
    l2 = s.add("line", 0, 30, 10, 29)  # line
    s.add_relation("parallel", l1, l2)  # parallel
    cross = (l1.c - l1.a) * (l2.d - l2.b) - (l1.d - l1.b) * (l2.c - l2.a)  # zero when parallel
    assert cross == pytest.approx(0, abs=1e-5)  # parallel
    l3 = s.add("line", 50, 0, 60, 3)  # another line
    s.add_relation("perpendicular", l1, l3)  # square to l1
    dot = (l1.c - l1.a) * (l3.c - l3.a) + (l1.d - l1.b) * (l3.d - l3.b)  # zero when square
    assert dot == pytest.approx(0, abs=1e-4)  # perpendicular


def test_conflicting_relations_are_refused_and_undone():  # one line cannot be 30 and 40 long
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 10, 0)  # line
    s.add_dimension("length", ln, 30)  # fine
    with pytest.raises(ValueError):  # conflict
        s.add_dimension("length", ln, 40)  # refused
    assert len(s.relations) == 1 and ln.length() == pytest.approx(30, abs=1e-6)  # state kept


def test_relation_on_rectangle_refused_and_deleting_entity_drops_relations():  # limits
    s = sk.Sketch()  # empty
    r = s.add("rect", 0, 0, 5, 5)  # rectangle
    with pytest.raises(ValueError):  # unsupported
        s.add_dimension("length", r, 5)  # refused
    ln = s.add("line", 0, 0, 10, 1)  # line
    s.add_relation("horizontal", ln)  # level
    s.remove(ln)  # delete it
    assert s.relations == []  # relation gone


def test_arc_relations():  # arc end coincident with a line end; arc radius dimension
    s = sk.Sketch()  # empty
    a = s.add_arc(0, 0, 10, 0, 90)  # quarter circle
    ln = s.add("line", 0.3, 9.8, -10, 10)  # line starting near the arc end (0, 10)
    s.add_relation("coincident", a, ln, pts=("end", "start"))  # join
    p, q = geom.arc_point(a, a.e), (ln.a, ln.b)  # the two points
    assert p == pytest.approx(q, abs=1e-6)  # joined
    s.add_dimension("radius", a, 12)  # drive the radius
    assert a.c == pytest.approx(12, abs=1e-6)  # radius
    assert geom.arc_point(a, a.e) == pytest.approx((ln.a, ln.b), abs=1e-6)  # still joined


def test_save_and_load_keeps_arcs_splines_relations(tmp_path):  # round trip
    s = sk.Sketch()  # empty
    s.add_arc(1, 2, 3, 10, 100)  # arc
    s.add_spline([(0, 0), (1, 1), (2, 0)])  # spline
    ln = s.add("line", 0, 0, 4, 1)  # line
    s.add_relation("horizontal", ln)  # relation
    sk.save_sketches(tmp_path / "s.json", [s], [])  # save
    (back,), _ = sk.load_sketches(tmp_path / "s.json")  # load
    assert [e.kind for e in back.entities] == ["arc", "spline", "line"]  # kinds
    assert back.entities[1].pts == [[0, 0], [1, 1], [2, 0]] and back.entities[0].e == 100  # data
    assert back.relations == s.relations and back.solve().ok  # relations kept and solvable


# ---- features (OpenCASCADE): exact solids from arcs and splines ----------------------
ocp = pytest.importorskip("OCP")  # the kernel
from axiom.engines import features as ft  # noqa: E402  features need OCP at call time


def test_extrude_half_disc_is_exact():  # V = pi r^2 / 2 * h = pi * 100 / 2 * 5
    s = sk.Sketch()  # empty
    s.add_arc(0, 0, 10, 0, 180)  # arc
    s.add("line", -10, 0, 10, 0)  # diameter
    v = ft.volume(ft.build([ft.Feature("extrude", "Half disc", {"sketch": s.to_dict(), "depth": 5})]))  # solid
    assert v == pytest.approx(math.pi * 100 / 2 * 5, rel=1e-6)  # exact, not chords


def test_extrude_disc_from_two_arcs_and_cut():  # disc r 10 (two arcs) minus a hole r 3: pi (100 - 9) * 4
    base = sk.Sketch()  # empty
    base.add_arc(0, 0, 10, 0, 180)
    base.add_arc(0, 0, 10, 180, 360)
    hole = sk.Sketch()  # hole sketch
    hole.add_arc_3pt((3, 0), (0, 3), (-3, 0))
    hole.add_arc_3pt((-3, 0), (0, -3), (3, 0))
    feats = [ft.Feature("extrude", "Disc", {"sketch": base.to_dict(), "depth": 4}), ft.Feature("extrude", "Hole", {"sketch": hole.to_dict(), "depth": 4, "mode": "cut"})]  # history
    assert ft.volume(ft.build(feats)) == pytest.approx(math.pi * (100 - 9) * 4, rel=1e-6)  # annulus prism


def test_extrude_rounded_slot_with_arcs():  # stadium: 20 long straight part, radius 5 ends: area 20*10 + pi*25
    s = sk.Sketch()  # empty
    s.add("line", 0, -5, 20, -5)  # bottom
    s.add_arc(20, 0, 5, 270, 90)  # right end (anticlockwise from 270 to 90)
    s.add("line", 20, 5, 0, 5)  # top
    s.add_arc(0, 0, 5, 90, 270)  # left end
    assert area(s) == pytest.approx(200 + math.pi * 25, rel=0.001)  # mesh area
    v = ft.volume(ft.build([ft.Feature("extrude", "Slot", {"sketch": s.to_dict(), "depth": 3})]))  # solid
    assert v == pytest.approx((200 + math.pi * 25) * 3, rel=1e-6)  # exact


def test_revolve_half_disc_matches_pappus():  # left half of a disc r 3 centred at x = 10: centroid x = 10 - 4r/(3 pi); V = 2 pi * x * A
    s = sk.Sketch()  # empty
    s.add_arc(10, 0, 3, 90, 270)  # left half circle
    s.add("line", 10, -3, 10, 3)  # flat side
    A = math.pi * 9 / 2  # area
    xc = 10 - 4 * 3 / (3 * math.pi)  # centroid distance from the y axis
    v = ft.volume(ft.build([ft.Feature("revolve", "Bowl", {"sketch": s.to_dict(), "axis": "y"})]))  # revolved solid
    assert v == pytest.approx(2 * math.pi * xc * A, rel=1e-5)  # Pappus


def test_extrude_spline_edge_collinear_and_curved():  # collinear spline = rectangle 10 x 4 x 3 = 120; a bulging spline stays between bounds
    def shape(mid_y):  # closed outline: spline along the bottom, three lines
        s = sk.Sketch()  # empty
        s.add_spline([(0, 0), (5, mid_y), (10, 0)])  # bottom edge
        s.add("line", 10, 0, 10, 4)
        s.add("line", 10, 4, 0, 4)
        s.add("line", 0, 4, 0, 0)
        return s  # sketch
    v0 = ft.volume(ft.build([ft.Feature("extrude", "Flat", {"sketch": shape(0).to_dict(), "depth": 3})]))  # collinear
    assert v0 == pytest.approx(120, rel=1e-6)  # exact rectangle
    s = shape(-1)  # bulges 1 mm below the chord: extra area between the chord's triangle (5) and the full box (10)
    v1 = ft.volume(ft.build([ft.Feature("extrude", "Bulge", {"sketch": s.to_dict(), "depth": 3})]))  # solid
    assert 3 * (40 + 5) < v1 < 3 * (40 + 10)  # bounds by hand
    assert v1 == pytest.approx(3 * area(s), rel=0.02)  # the mesh version agrees with the kernel within 2 %


def test_arc_loop_open_is_refused():  # an arc alone is not a profile
    s = sk.Sketch()  # empty
    s.add_arc(0, 0, 10, 0, 90)  # arc
    with pytest.raises(ft.FeatureError):  # no outline
        ft.build([ft.Feature("extrude", "Open", {"sketch": s.to_dict(), "depth": 3})])  # refused


# ---- UI: the canvas and the ribbon ---------------------------------------------------
from test_ui import window  # noqa: E402,F401  shared fixture


def test_ribbon_buttons_and_canvas_tools(window):  # new Sketch tab buttons work and drive the canvas
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    for name in ("Arc", "3-point arc", "Spline", "Trim", "Extend", "Offset", "Mirror entities", "Relations"):  # no longer planned
        assert page.tool_buttons[name].isEnabled(), name  # enabled
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view  # canvas
    page.tool_buttons["3-point arc"].click()  # tool
    v.click_mm(10, 0); v.click_mm(0, 10)  # first two points
    arc = v.click_mm(-10, 0)  # third point finishes the arc
    assert arc and arc.kind == "arc" and arc.c == pytest.approx(10)  # radius 10
    page.tool_buttons["Spline"].click()  # tool
    for pt in ((20, 0), (25, 5), (30, 0)):  # fit points
        v.click_mm(*pt)  # click
    v.finish_chain()  # Esc
    assert v.sketch.entities[-1].kind == "spline" and len(v.sketch.entities[-1].pts) == 3  # spline made
    v.set_tool("line")  # draw a diameter under the arc
    v.click_mm(10, 0); v.click_mm(-10, 0); v.finish_chain()  # line
    v.set_tool("trim")  # trim tool
    v.click_mm(0, 0)  # click on the line with nothing crossing: removed
    assert not any(e.kind == "line" for e in v.sketch.entities)  # gone
    v.repaint()  # painting arcs and splines must not raise
    v.set_tool("rel_horizontal")  # relation tool
    v.set_tool("select")  # back


def test_typed_dimension_is_driving_and_relation_clicks(window):  # smart dimension on a line stores a driving dimension; relation tool joins two lines
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view  # canvas
    v.set_tool("line")  # line tool
    v.click_mm(0, 0); l1 = v.click_mm(20, 3)  # first line
    l2 = v.click_mm(20, 30)  # chained line from its end
    v.finish_chain()  # Esc
    page.dim_value.setValue(25)  # type 25
    v.selected = l1  # pick line 1
    page.apply_dimension()  # apply
    assert l1.length() == pytest.approx(25, abs=1e-6) and any(r["kind"] == "length" for r in v.sketch.relations)  # driven
    v.set_tool("rel_horizontal")  # relation
    v.click_mm(*[(l1.a + l1.c) / 2, (l1.b + l1.d) / 2])  # click on line 1
    assert l1.b == pytest.approx(l1.d, abs=1e-6)  # level now
    assert l1.length() == pytest.approx(25, abs=1e-6)  # size kept
