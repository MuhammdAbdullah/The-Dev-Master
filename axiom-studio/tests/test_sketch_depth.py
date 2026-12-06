"""Sketcher depth tests: relations and dimensions on rectangles and splines, point and angle dimensions, midpoint / concentric / collinear / symmetric, degrees-of-freedom analysis,
dragging, ellipse, polygon, slot, centre lines, sketch fillet and chamfer, one spline curve everywhere, and solver robustness. Every number is compared with a hand calculation."""  # module purpose
import math  # hand calculations

import pytest  # test framework

from axiom.engines import sketch as sk  # sketch engine
from axiom.engines import sketch_geom as geom  # geometry helpers
from axiom.engines import sketch_solver as solver  # solver

ocp = pytest.importorskip  # alias used below for the exact-geometry tests


def area(s):  # total area of the closed outlines
    return sum(sk.polygon_area(p) for p in s.profiles())  # shoelace sum


def has_ocp() -> bool:  # OpenCASCADE wheel present?
    try:
        import OCP  # noqa: F401
        return True
    except ImportError:
        return False


needs_ocp = pytest.mark.skipif(not has_ocp(), reason="OpenCASCADE (cadquery-ocp) is not installed")  # skip, never fail


def joined_triangle():  # three roughly drawn lines forming a triangle, corners joined
    s = sk.Sketch()  # empty
    l1 = s.add("line", 0, 0, 29, 2)  # bottom
    l2 = s.add("line", 29, 2, 31, 38)  # side
    l3 = s.add("line", 31, 38, 1, 1)  # hypotenuse
    s.add_relation("coincident", l1, l2, pts=("end", "start"))  # corner
    s.add_relation("coincident", l2, l3, pts=("end", "start"))  # corner
    s.add_relation("coincident", l3, l1, pts=("end", "start"))  # corner
    return s, l1, l2, l3  # parts


# ---- new dimensions ------------------------------------------------------------------
def test_345_triangle_from_three_lengths_is_rigid_with_three_free_motions():  # sides 30, 40, 50: Heron area sqrt(60*30*20*10) = 600
    s, l1, l2, l3 = joined_triangle()  # sketch
    s.add_dimension("length", l1, 30)  # 30
    s.add_dimension("length", l2, 40)  # 40
    res = s.add_dimension("length", l3, 50)  # 50
    assert res.ok and res.dof == 3 and res.status == "under"  # a rigid triangle still moves (x, y, turn)
    assert area(s) == pytest.approx(600, rel=1e-6)  # Heron
    ang = abs(math.degrees(solver._angle_between((l1.a, l1.b, l1.c, l1.d), (l2.a, l2.b, l2.c, l2.d))))  # angle between the legs
    assert ang == pytest.approx(90, abs=1e-4)  # the 3-4-5 triangle is right-angled


def test_345_triangle_from_angle_and_two_lengths():  # leg 30, leg 40 and a 90 degree angle give hypotenuse 50
    s, l1, l2, l3 = joined_triangle()  # sketch
    s.add_dimension("length", l1, 30)  # leg
    s.add_dimension("length", l2, 40)  # leg
    s.add_dimension("angle", l1, 90, l2, pts=("", ""))  # right angle between the legs
    assert l3.length() == pytest.approx(50, abs=1e-5)  # hypotenuse
    assert area(s) == pytest.approx(600, rel=1e-6)  # half of 30 x 40


def test_point_distance_horizontal_and_vertical_distance():  # 6 across and 8 up is a distance of 10
    s = sk.Sketch()  # empty
    a = s.add("line", 0, 0, 5, 7)  # line
    s.add_relation("fixed", s.add("circle", 0, 0, 1))  # anchor circle (keeps things in place)
    s.add_relation("coincident", a, s.entities[-1], pts=("start", "centre"))  # line start at the circle centre
    s.add_dimension("hdist", a, 6, a, pts=("start", "end"))  # 6 across
    res = s.add_dimension("vdist", a, 8, a, pts=("start", "end"))  # 8 up
    assert (a.c - a.a, a.d - a.b) == pytest.approx((6, 8), abs=1e-6)  # offsets
    assert a.length() == pytest.approx(10, abs=1e-6)  # 3-4-5 scaled by two
    assert res.dof == 0 and res.status == "fully"  # nothing left to move
    s2 = sk.Sketch()  # direct distance
    b = s2.add("line", 0, 0, 3, 3)  # line
    s2.add_relation("fixed", s2.add("circle", 0, 0, 1))  # anchor
    s2.add_relation("coincident", b, s2.entities[-1], pts=("start", "centre"))  # at the centre
    s2.add_dimension("distance", b, 25, b, pts=("start", "end"))  # end 25 mm from the start
    assert b.length() == pytest.approx(25, abs=1e-6)  # distance
    assert b.d / b.c == pytest.approx(1, abs=1e-6)  # direction kept (45 degrees)


def test_negative_direction_is_kept_for_horizontal_distance():  # a line drawn leftwards stays leftwards
    s = sk.Sketch()  # empty
    a = s.add("line", 10, 0, 4, 0)  # drawn right to left
    s.add_dimension("hdist", a, 9, a, pts=("start", "end"))  # 9 mm
    assert a.c - a.a == pytest.approx(-9, abs=1e-6)  # still leftwards


# ---- new relations ---------------------------------------------------------------------
def test_midpoint_concentric_collinear_symmetric():  # each against a hand result
    s = sk.Sketch()  # empty
    base = s.add("line", 0, 0, 10, 0)  # base line
    s.add_relation("fixed", base)  # fixed
    tick = s.add("line", 4, 3, 4, 8)  # a tick
    s.add_relation("midpoint", tick, base, pts=("start", ""))  # tick starts at the middle of the base
    assert (tick.a, tick.b) == pytest.approx((5, 0), abs=1e-6)  # (5, 0)
    c1, a1 = s.add("circle", 20, 20, 5), s.add_arc(22, 19, 8, 0, 90)  # circle and arc
    s.add_relation("fixed", c1)  # circle fixed
    s.add_relation("concentric", c1, a1)  # arc about the same centre
    assert (a1.a, a1.b) == pytest.approx((20, 20), abs=1e-6)  # centres equal
    far = s.add("line", 20, 3, 30, 4)  # a line near, not on, the base's line
    s.add_relation("collinear", base, far)  # on the same line
    assert far.b == pytest.approx(0, abs=1e-6) and far.d == pytest.approx(0, abs=1e-6)  # both ends on y = 0
    axis = s.add("line", 0, -5, 0, 5)  # mirror line x = 0
    s.add_relation("fixed", axis)  # fixed
    p, q = s.add("line", 3, 4, 3.5, 4.5), s.add("line", -2, 3, -2.5, 3.5)  # two lines whose starts should mirror each other
    s.add_relation("fixed", p)  # one stays
    s.add_relation("symmetric", p, q, axis, pts=("start", "start", ""))  # starts are mirror images
    assert (q.a, q.b) == pytest.approx((-p.a, p.b), abs=1e-6)  # (-3, 4)


def test_point_on_line_and_circle():  # a point on a circle of radius 5 and on the line y = 2
    s = sk.Sketch()  # empty
    c = s.add("circle", 0, 0, 5)  # circle
    s.add_relation("fixed", c)  # fixed
    ln = s.add("line", -10, 2, 10, 2)  # line y = 2
    s.add_relation("fixed", ln)  # fixed
    pt = s.add("line", 3, 3, 4, 5)  # whose start is the point
    s.add_relation("pointon", pt, c, pts=("start", ""))  # on the circle
    s.add_relation("pointon", pt, ln, pts=("start", ""))  # on the line
    assert math.hypot(pt.a, pt.b) == pytest.approx(5, abs=1e-6) and pt.b == pytest.approx(2, abs=1e-6)  # x = sqrt(21)
    assert abs(pt.a) == pytest.approx(math.sqrt(21), abs=1e-6)  # hand value


# ---- rectangles -------------------------------------------------------------------------
def test_rectangle_entity_dimensions_and_corner_relations():  # 30 x 20 rectangle: area 600, corner placed on a fixed point
    s = sk.Sketch()  # empty
    r = s.add("rect", 1, 2, 25, 15)  # rectangle
    s.add_dimension("length", r, 30, pts=("bottom",))  # width
    res = s.add_dimension("length", r, 20, pts=("left",))  # height
    assert (abs(r.c), abs(r.d)) == pytest.approx((30, 20), abs=1e-6)  # size
    assert res.dof == 2  # position still free
    dot = s.add("circle", 100, 50, 1)  # a fixed circle
    s.add_relation("fixed", dot)  # fixed
    s.add_relation("coincident", r, dot, pts=("c2", "centre"))  # top-right corner on its centre
    assert (r.a + r.c, r.b + r.d) == pytest.approx((100, 50), abs=1e-6)  # corner
    assert (r.a, r.b) == pytest.approx((70, 30), abs=1e-6)  # origin from the size
    assert area(s) == pytest.approx(600 + math.pi, rel=2e-3)  # rectangle plus the small circle (separate profiles)


def test_rectangle_as_four_lines_has_four_degrees_of_freedom():  # x, y, width, height
    s = sk.Sketch()  # empty
    sides = s.add_rect_lines(0, 0, 30, 20)  # rectangle of lines
    assert s.solve().dof == 4  # hand count: 16 unknowns - 8 (corners) - 4 (level and upright)
    s.add_dimension("length", sides[0], 40)  # widen the bottom
    assert (sides[2].a - sides[2].c) == pytest.approx(40, abs=1e-6)  # the top follows
    assert sides[1].a - sides[3].a == pytest.approx(40, abs=1e-6)  # right side is 40 from the left side (the pair shares the change: the minimal move centres it)
    assert area(s) == pytest.approx(40 * 20, rel=1e-9)  # 800


def test_rectangle_sides_equal_makes_a_square():  # equal on two sides of a rect entity
    s = sk.Sketch()  # empty
    r = s.add("rect", 0, 0, 12, 7)  # rectangle
    s.add_relation("equal", r, r, pts=("bottom", "left"))  # square
    assert abs(r.c) == pytest.approx(abs(r.d), abs=1e-6)  # equal sides


# ---- splines ------------------------------------------------------------------------------
def test_spline_end_coincident_and_tangent_to_a_line():  # a collinear spline along x ends tangent to a line, which becomes horizontal
    s = sk.Sketch()  # empty
    sp = s.add_spline([(0, 0), (5, 0), (10, 0)])  # straight spline along x
    s.add_relation("fixed", sp)  # fixed
    ln = s.add("line", 10.4, -0.3, 14, 3)  # line starting near the end
    s.add_relation("tangent", sp, ln, pts=("end", "start"))  # smooth join
    assert (ln.a, ln.b) == pytest.approx((10, 0), abs=1e-6)  # starts at the spline end
    assert ln.d == pytest.approx(ln.b, abs=1e-6)  # horizontal: tangent to the straight spline
    s.add_dimension("length", ln, 5)  # 5 long
    assert (ln.c, ln.d) == pytest.approx((15, 0), abs=1e-5) or (ln.c, ln.d) == pytest.approx((5, 0), abs=1e-5)  # along the x axis


def test_spline_tangent_to_arc_end_uses_the_real_curve_slope():  # a curved spline joined smoothly to an arc
    s = sk.Sketch()  # empty
    arc = s.add_arc(0, 0, 10, 0, 90)  # quarter circle, end at (0, 10) heading in -x
    s.add_relation("fixed", arc)  # fixed
    sp = s.add_spline([(0.3, 10.2), (-4, 11), (-9, 9), (-12, 6)])  # spline starting near the arc end
    s.add_relation("tangent", arc, sp, pts=("end", "start"))  # smooth join
    assert (sp.pts[0][0], sp.pts[0][1]) == pytest.approx((0, 10), abs=1e-5)  # starts at the arc end
    tx, ty = geom.spline_end_tangent(sp.pts, "start")  # real slope of the curve
    assert abs(ty) == pytest.approx(0, abs=1e-5) and abs(tx) == pytest.approx(1, abs=1e-5)  # horizontal like the arc end


def test_spline_viewport_curve_is_the_exact_feature_curve():  # canvas samples == OpenCASCADE interpolating curve
    pytest.importorskip("OCP")  # skipped when absent
    from OCP.GeomAPI import GeomAPI_Interpolate  # exact interpolation
    from OCP.collections import HArray1_gp_Pnt  # point array
    from OCP.gp import gp_Pnt  # point
    for pts in ([(0, 0), (5, 3)], [(0, 0), (5, 3), (10, 0)], [(0, 0), (5, 3), (9, 1), (14, 6)], [(0, 0), (2, 3), (6, 4), (9, 1), (14, 6), (15, -2), (20, 0)]):  # 2 to 7 fit points
        arr = HArray1_gp_Pnt(1, len(pts))  # array
        for i, (x, y) in enumerate(pts, start=1):  # fill
            arr.SetValue(i, gp_Pnt(x, y, 0))  # point
        it = GeomAPI_Interpolate(arr, False, 1e-6)  # interpolate
        it.Perform()  # run
        curve = it.Curve()  # exact curve
        mine = geom.SplineCurve(pts)  # the curve the canvas uses
        assert mine.length_param == pytest.approx(curve.LastParameter(), abs=1e-9)  # same parameter range
        worst = 0.0  # largest gap
        for k in range(201):  # compare along the curve
            s = mine.length_param * k / 200  # parameter
            q, p = mine.point(s), curve.Value(s)  # both points
            worst = max(worst, math.hypot(q[0] - p.X(), q[1] - p.Y()))  # gap
        assert worst < 1e-9, (len(pts), worst)  # the same curve to rounding error


def test_spline_samples_pass_through_fit_points_and_collinear_is_straight():  # basic properties
    pts = [(0, 0), (5, 2), (9, -1), (14, 3)]  # fit points
    smp = geom.spline_samples(pts)  # samples
    for q in pts:  # every fit point is a sample
        assert any(math.hypot(q[0] - p[0], q[1] - p[1]) < 1e-12 for p in smp)  # present
    line = geom.spline_samples([(0, 0), (4, 0), (10, 0), (12, 0)])  # collinear
    assert max(abs(p[1]) for p in line) < 1e-12  # straight


@needs_ocp
def test_mesh_extrude_and_exact_feature_agree_for_a_spline_profile():  # the mismatch from wave 1 is gone
    from axiom.engines import features as feat  # exact features
    s = sk.Sketch()  # empty
    s.add_spline([(0, 0), (5, 4), (10, 3), (15, 0)])  # curved top
    s.add("line", 15, 0, 0, 0)  # base
    mesh = sk.extrude(s, 3).volume_mm3  # chord mesh volume
    faces = feat.sketch_faces(s)  # exact faces
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # properties
    props = GProp_GProps()  # container
    BRepGProp.SurfaceProperties_s(faces[0], props)  # face area
    assert mesh / 3 == pytest.approx(props.Mass(), rel=1e-3)  # polygon of the same curve: within sampling error (inscribed chords, 2.5e-4 here)


# ---- degrees of freedom analysis ----------------------------------------------------------
def test_dof_states_under_fully_over_and_conflict_with_named_relations():  # all four states
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 10, 1)  # a line
    assert s.solve().dof == 4 and s.solve().status == "under"  # four free numbers, no relation: under-defined
    s.add_relation("fixed", ln)  # all four numbers pinned
    res = s.solve()  # analyse
    assert res.status == "fully" and res.dof == 0 and res.entity_state[ln.id] == "fully"  # fully defined
    s2 = sk.Sketch()  # redundant
    a = s2.add("line", 0, 0, 10, 1)  # line
    s2.add_relation("horizontal", a)  # level
    r2 = s2.add_relation("horizontal", a)  # the same again
    assert r2.status == "over" and r2.redundant == [1] and r2.entity_state[a.id] == "over"  # flagged
    assert "horizontal on Line" in r2.message  # named
    s3 = sk.Sketch()  # conflict
    b = s3.add("line", 0, 0, 10, 0)  # line
    s3.add_dimension("length", b, 30)  # 30
    with pytest.raises(ValueError) as err:  # 40 as well
        s3.add_dimension("length", b, 40)  # impossible
    msg = str(err.value)  # message
    assert "length 30 mm on Line 1" in msg and "length 40 mm on Line 1" in msg  # both relations named


def test_dof_counts_match_hand_counts():  # line: 4; 3 independent relations leave 1
    s = sk.Sketch()  # empty
    a = s.add("line", 0, 0, 10, 2)  # line
    s.add_relation("horizontal", a)  # -1
    s.add_dimension("length", a, 10)  # -1
    assert s.solve().dof == 2  # 4 - 2
    c = s.add("circle", 20, 5, 3)  # circle: 3 more
    assert s.solve().dof == 5  # 2 + 3
    s.add_dimension("diameter", c, 8)  # -1
    assert s.solve().dof == 4  # 5 - 1
    s.add_relation("fixed", c)  # pins the other numbers (the circle was already sized: radius row repeats)
    res = s.solve()  # analyse
    assert res.dof == 2 and res.status == "over" and res.entity_state[c.id] == "over"  # the diameter is now redundant


def test_entity_state_marks_only_fully_defined_parts():  # a fixed line is fully defined, a free circle is not
    s = sk.Sketch()  # empty
    a, c = s.add("line", 0, 0, 5, 0), s.add("circle", 10, 10, 2)  # two entities
    s.add_relation("fixed", a)  # pin the line
    s.add_dimension("radius", c, 2)  # size only
    res = s.solve()  # analyse
    assert res.entity_state[a.id] == "fully" and res.entity_state[c.id] == "under"  # states
    s.add_relation("fixed", c)  # now both
    res = s.solve()  # analyse
    assert res.status == "over"  # the radius is redundant with fixed
    assert res.entity_state[a.id] == "fully"  # the line is still just fully defined


def test_partially_constrained_chain_leaves_the_right_ends_free():  # one fixed end, the other free
    s = sk.Sketch()  # empty
    a = s.add("line", 0, 0, 10, 0)  # line
    b = s.add("line", 10, 0, 10, 10)  # joined line
    s.add_relation("coincident", a, b, pts=("end", "start"))  # corner
    s.add_relation("fixed", a)  # first fixed
    res = s.solve()  # analyse
    assert res.dof == 2  # b's far end is free
    assert res.entity_state[a.id] == "fully" and res.entity_state[b.id] == "under"  # states


# ---- drag ----------------------------------------------------------------------------------
def test_drag_end_point_moves_joined_neighbour():  # dragging the shared corner drags both lines' ends
    s = sk.Sketch()  # empty
    l1, l2 = s.add("line", 0, 0, 10, 0), s.add("line", 10, 0, 10, 10)  # two lines
    s.add_relation("coincident", l1, l2, pts=("end", "start"))  # joined
    res = s.drag(l1, "end", 12, 5)  # drag the corner
    assert res.ok  # allowed
    assert (l1.c, l1.d) == pytest.approx((12, 5), abs=1e-6) and (l2.a, l2.b) == pytest.approx((12, 5), abs=1e-6)  # both at the new point
    assert (l1.a, l1.b, l2.c, l2.d) == pytest.approx((0, 0, 10, 10), abs=1e-6)  # far ends stay


def test_drag_follows_dimensions_and_slides_along_constraints():  # horizontal line with a fixed start: the end can only slide along x
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 10, 0)  # line
    s.add_relation("horizontal", ln)  # level
    s.add_relation("fixed", s.add("circle", 0, 0, 0.5))  # anchor
    s.add_relation("coincident", ln, s.entities[-1], pts=("start", "centre"))  # start pinned to the anchor
    res = s.drag(ln, "end", 14, 6)  # pulled up and right
    assert res.ok  # allowed
    assert (ln.c, ln.d) == pytest.approx((14, 0), abs=0.05)  # slides to x = 14, y stays 0
    assert ln.d == pytest.approx(ln.b, abs=1e-6) and (ln.a, ln.b) == pytest.approx((0, 0), abs=1e-6)  # relations still hold exactly
    s.add_dimension("length", ln, 14)  # now sized
    res = s.drag(ln, "end", 30, 0)  # cannot get longer
    assert ln.length() == pytest.approx(14, abs=1e-6)  # dimension wins


def test_drag_whole_rectangle_of_lines_keeps_its_size():  # translate by (3, 2)
    s = sk.Sketch()  # empty
    sides = s.add_rect_lines(0, 0, 30, 20)  # rectangle
    s.add_dimension("length", sides[0], 30)  # width
    s.add_dimension("length", sides[1], 20)  # height
    res = s.drag(sides[0], None, 0, 0, 3, 2)  # drag the bottom line by (3, 2)
    assert res.ok  # allowed
    assert (sides[0].a, sides[0].b, sides[0].c, sides[0].d) == pytest.approx((3, 2, 33, 2), abs=1e-6)  # bottom moved
    assert (sides[2].a, sides[2].b) == pytest.approx((33, 22), abs=1e-6)  # top followed
    assert area(s) == pytest.approx(600, rel=1e-9)  # same size


def test_drag_corner_of_four_line_rectangle_resizes_it():  # the unsized rectangle follows the corner
    s = sk.Sketch()  # empty
    sides = s.add_rect_lines(0, 0, 30, 20)  # rectangle
    s.drag(sides[1], "end", 40, 25)  # top-right corner
    assert area(s) == pytest.approx(40 * 25, rel=1e-9)  # 1000
    assert (sides[3].c, sides[3].d) == pytest.approx((0, 0), abs=1e-9)  # the origin corner stayed


def test_drag_fixed_entity_does_not_move():  # fixed wins
    s = sk.Sketch()  # empty
    ln = s.add("line", 0, 0, 10, 0)  # line
    s.add_relation("fixed", ln)  # fixed
    s.drag(ln, None, 0, 0, 5, 5)  # try to push it
    assert (ln.a, ln.b, ln.c, ln.d) == pytest.approx((0, 0, 10, 0), abs=1e-6)  # unchanged


# ---- ellipse, polygon, slot, construction, fillet, chamfer -------------------------------
def test_ellipse_area_and_dimensions():  # area pi a b (96 chords: 0.07 % low)
    s = sk.Sketch()  # empty
    e = s.add_ellipse(0, 0, 10, 6, 30)  # ellipse
    assert area(s) == pytest.approx(math.pi * 60, rel=1e-3)  # 188.5
    assert sk.extrude(s, 2).volume_mm3 == pytest.approx(math.pi * 60 * 2, rel=1e-3)  # prism
    s.add_dimension("major", e, 12)  # semi-axis 12
    s.add_dimension("minor", e, 5)  # semi-axis 5
    assert (e.c, e.d) == pytest.approx((12, 5), abs=1e-6)  # sizes
    assert area(s) == pytest.approx(math.pi * 60, rel=1e-3)  # 12 * 5 = 60 again
    far = s.add("circle", 50, 0, 3)  # concentric with the ellipse centre
    s.add_relation("concentric", far, e)  # same centre
    assert (far.a, far.b) == pytest.approx((e.a, e.b), abs=1e-6) or (e.a, e.b) == pytest.approx((far.a, far.b), abs=1e-6)  # one moved onto the other
    m = s.mirror([e], "y")[0]  # mirror about the y axis
    assert m.e == pytest.approx((-30) % 180) and m.c == 12  # long axis flips


@needs_ocp
def test_ellipse_extrude_exact_volume_in_features():  # V = pi a b h exactly
    from axiom.engines import features as feat  # exact features
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # properties
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Vec  # vector
    s = sk.Sketch()  # empty
    s.add_ellipse(3, 4, 10, 6, 30)  # ellipse
    s.add_ellipse(30, 0, 4, 9, 0)  # minor along x is the larger one: handled
    total = 0.0  # volume
    for f in feat.sketch_faces(s):  # each face
        solid = BRepPrimAPI_MakePrism(f, gp_Vec(0, 0, 2)).Shape()  # extrude 2
        props = GProp_GProps()  # container
        BRepGProp.VolumeProperties_s(solid, props)  # volume
        total += props.Mass()  # add
    assert total == pytest.approx(math.pi * (60 + 36) * 2, rel=1e-9)  # exact


def test_hexagon_polygon_area_dof_and_regularity():  # hexagon, corner radius 10: area 3*sqrt(3)/2 * 100 = 259.81
    s = sk.Sketch()  # empty
    sides = s.add_polygon(0, 0, 10, 6)  # inscribed hexagon
    assert len(sides) == 6 and area(s) == pytest.approx(1.5 * math.sqrt(3) * 100, rel=1e-9)  # exact for straight sides
    assert all(l.length() == pytest.approx(10, abs=1e-9) for l in sides)  # side = circumradius
    assert s.solve().dof == 4  # centre (2) + radius (1) + turn (1)
    sides[2].c += 1.3  # disturb a corner
    sides[2].d -= 0.8  # and again
    sides[3].a, sides[3].b = sides[2].c, sides[2].d  # keep the corner joined
    assert s.solve().ok  # restore regularity
    lens = [l.length() for l in sides]  # side lengths
    assert max(lens) - min(lens) < 1e-6  # all equal again
    cir = s.add_polygon(0, 0, 10, 6, circumscribed=True)  # apothem 10: area n a^2 tan(pi/n) = 6 * 100 * tan(30 deg)
    assert sum(sk.polygon_area(p) for p in s.profiles()) > 0  # sanity
    sq = sk.Sketch()  # a lone circumscribed hexagon
    sq.add_polygon(0, 0, 10, 6, circumscribed=True)  # apothem 10
    assert area(sq) == pytest.approx(6 * 100 * math.tan(math.pi / 6), rel=1e-9)  # 346.41


def test_slot_area_dof_and_tangency():  # centres 20 apart, width 10: area 20 * 10 + pi * 25 = 278.54
    s = sk.Sketch()  # empty
    bottom, arc2, top, arc1 = s.add_slot((0, 0), (20, 0), 10)  # slot
    assert area(s) == pytest.approx(20 * 10 + math.pi * 25, rel=1e-3)  # chords of the end arcs under-estimate by < 0.1 %
    res = s.solve()  # analyse
    assert res.ok and res.dof == 5  # centre line (4) + width (1)
    s.add_dimension("radius", arc1, 4)  # narrower
    assert arc2.c == pytest.approx(4, abs=1e-6)  # equal radius follows
    assert top.length() == pytest.approx(bottom.length(), abs=1e-6)  # straight sides stay the same length
    ends = [geom.arc_point(arc1, arc1.d), geom.arc_point(arc1, arc1.e)]  # arc ends
    assert ends[0] == pytest.approx((top.c, top.d), abs=1e-5) and ends[1] == pytest.approx((bottom.a, bottom.b), abs=1e-5)  # joined
    assert area(s) == pytest.approx(bottom.length() * 8 + math.pi * 16, rel=1e-3)  # new area by hand


@needs_ocp
def test_slot_exact_volume():  # OpenCASCADE arcs: V = (L * w + pi r^2) h exactly
    from axiom.engines import features as feat  # exact features
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # properties
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Vec  # vector
    s = sk.Sketch()  # empty
    s.add_slot((0, 0), (20, 0), 10)  # slot
    (f,) = feat.sketch_faces(s)  # one face
    props = GProp_GProps()  # container
    BRepGProp.VolumeProperties_s(BRepPrimAPI_MakePrism(f, gp_Vec(0, 0, 3)).Shape(), props)  # volume
    assert props.Mass() == pytest.approx((20 * 10 + math.pi * 25) * 3, rel=1e-9)  # exact


def test_construction_geometry_is_not_a_profile_and_survives_save(tmp_path):  # centre line
    s = sk.Sketch()  # empty
    s.add("rect", 0, 0, 10, 10)  # rectangle
    c = s.add_centerline(5, -2, 5, 12)  # centre line through it
    assert c.construction and area(s) == pytest.approx(100)  # only the rectangle counts
    loop = sk.Sketch()  # a closed loop of construction lines gives nothing
    for q in ((0, 0, 4, 0), (4, 0, 4, 4), (4, 4, 0, 4), (0, 4, 0, 0)):  # four sides
        loop.add("line", *q).construction = True  # construction
    assert loop.profiles() == []  # no outline
    s.add_relation("midpoint", c, s.add("line", 0, 0, 10, 0), pts=("start", ""))  # relations still work on it
    sk.save_sketches(tmp_path / "s.json", [s], [])  # save
    (back,), _ = sk.load_sketches(tmp_path / "s.json")  # load
    assert [e.construction for e in back.entities] == [False, True, False]  # flag kept


@needs_ocp
def test_construction_geometry_makes_no_face_in_features():  # exact faces too
    from axiom.engines import features as feat  # exact features
    s = sk.Sketch()  # empty
    s.add("circle", 0, 0, 5).construction = True  # helper circle
    s.add("rect", 0, 0, 4, 4)  # real outline
    assert len(feat.sketch_faces(s)) == 1  # only the rectangle


def test_fillet_right_corner_by_hand():  # corner of a 20 x 20 square, r = 5: arc centre (5, 5), area 400 - r^2 (1 - pi/4)
    s = sk.Sketch()  # empty
    sides = s.add_rect_lines(0, 0, 20, 20)  # square of lines
    arc = s.fillet(sides[3], sides[0], 5)  # left side meets bottom at the origin
    assert (arc.a, arc.b, arc.c) == pytest.approx((5, 5, 5), abs=1e-9)  # centre and radius
    assert geom.arc_sweep(arc) == pytest.approx(90, abs=1e-9)  # quarter turn
    assert (sides[0].a, sides[0].b) == pytest.approx((5, 0), abs=1e-9) and (sides[3].c, sides[3].d) == pytest.approx((0, 5), abs=1e-9)  # tangent points
    assert area(s) == pytest.approx(400 - 25 * (1 - math.pi / 4), rel=1e-3)  # 394.63 (chord error < 0.1 %)
    assert any(r["kind"] == "tangent" for r in s.relations) and s.solve().ok  # relations hold
    with pytest.raises(ValueError):  # radius larger than the line
        s.fillet(sides[1], sides[2], 25)  # too large


def test_fillet_acute_corner_tangent_length():  # 60 degree corner, r = 4: tangent length t = r / tan(30 deg) = 6.928
    s = sk.Sketch()  # empty
    l1 = s.add("line", 0, 0, 30, 0)  # along x
    l2 = s.add("line", 0, 0, 15, 15 * math.sqrt(3))  # at 60 degrees, length 30
    arc = s.fillet(l1, l2, 4)  # fillet
    t = 4 / math.tan(math.radians(30))  # hand value
    assert (l1.a, l1.b) == pytest.approx((t, 0), abs=1e-9)  # first tangent point
    assert math.hypot(l2.a, l2.b) == pytest.approx(t, abs=1e-9)  # second tangent point at the same distance
    assert math.hypot(arc.a, arc.b) == pytest.approx(4 / math.sin(math.radians(30)), abs=1e-9)  # corner to centre = r / sin(30) = 8
    assert geom.arc_sweep(arc) == pytest.approx(120, abs=1e-9)  # 180 - 60


def test_chamfer_cuts_the_corner():  # 20 square, 4 mm legs: area 400 - 8
    s = sk.Sketch()  # empty
    sides = s.add_rect_lines(0, 0, 20, 20)  # square
    cut = s.chamfer(sides[3], sides[0], 4)  # corner at the origin
    assert cut.length() == pytest.approx(4 * math.sqrt(2), abs=1e-9)  # hypotenuse
    assert area(s) == pytest.approx(400 - 8, rel=1e-9)  # straight edges: exact
    s2 = sk.Sketch()  # unequal legs
    r2 = s2.add_rect_lines(0, 0, 20, 20)  # square
    s2.chamfer(r2[3], r2[0], 3, 5)  # legs 3 (up the left side) and 5 (along the bottom)
    assert area(s2) == pytest.approx(400 - 7.5, rel=1e-9)  # triangle 3 * 5 / 2


# ---- tangent-line lengths (hand) ----------------------------------------------------------
def test_tangent_line_from_point_to_circle_has_the_hand_length():  # circle r 3 at the origin; a line from (5, 0) tangent to it has length sqrt(25 - 9) = 4
    s = sk.Sketch()  # empty
    c = s.add("circle", 0, 0, 3)  # circle
    s.add_relation("fixed", c)  # fixed
    anchor = s.add("circle", 5, 0, 0.1)  # point the line starts from
    s.add_relation("fixed", anchor)  # fixed
    ln = s.add("line", 5, 0, 1, 3.5)  # line
    s.add_relation("coincident", ln, anchor, pts=("start", "centre"))  # starts at (5, 0)
    radius = s.add("line", 0, 0, 1.2, 2.9)  # helper from the centre to the touching point
    s.add_relation("coincident", radius, c, pts=("start", "centre"))  # starts at the centre
    s.add_relation("coincident", radius, ln, pts=("end", "end"))  # ends where the tangent line ends
    s.add_relation("pointon", radius, c, pts=("end", ""))  # on the circle
    s.add_relation("perpendicular", ln, radius)  # tangent
    assert ln.length() == pytest.approx(4, abs=1e-5)  # hand value
    assert math.hypot(ln.c, ln.d) == pytest.approx(3, abs=1e-6)  # on the circle
    assert (ln.c, ln.d) == pytest.approx((9 / 5, 12 / 5), abs=1e-5) or (ln.c, ln.d) == pytest.approx((9 / 5, -12 / 5), abs=1e-5)  # touching point: x = r^2 / 5, y = +-sqrt(9 - 3.24)


# ---- robustness ----------------------------------------------------------------------------
def test_rough_quadrilateral_becomes_a_rectangle_from_far_away():  # sloppy drawing, relations pull it square
    s = sk.Sketch()  # empty
    pts = [(0, 0), (47, 9), (38, 41), (-12, 30)]  # a badly drawn quadrilateral
    ls = [s.add("line", *pts[i], *pts[(i + 1) % 4]) for i in range(4)]  # sides
    for i in range(4):  # joined corners
        s.add_relation("coincident", ls[i], ls[(i + 1) % 4], pts=("end", "start"))  # corner
    s.add_relation("parallel", ls[0], ls[2])  # opposite sides parallel
    s.add_relation("parallel", ls[1], ls[3])  # opposite sides parallel
    s.add_relation("perpendicular", ls[0], ls[1])  # square corner
    s.add_dimension("length", ls[0], 50)  # 50
    res = s.add_dimension("length", ls[1], 30)  # 30
    assert res.ok and area(s) == pytest.approx(1500, rel=1e-6)  # 50 x 30
    assert res.dof == 3  # position and rotation
    for l in ls:  # side lengths
        assert l.length() in [pytest.approx(50, abs=1e-5), pytest.approx(30, abs=1e-5)]  # right sizes


def test_many_random_starts_converge_to_the_same_345_triangle():  # robustness over deterministic pseudo-random drawings
    seed = 7  # generator state
    def rnd(lo, hi):  # simple deterministic generator
        nonlocal seed
        seed = (1103515245 * seed + 12345) % 2147483648
        return lo + (hi - lo) * seed / 2147483648
    for _ in range(12):  # twelve drawings
        s = sk.Sketch()  # empty
        a, b, c = (rnd(-40, 40), rnd(-40, 40)), (rnd(-40, 40), rnd(-40, 40)), (rnd(-40, 40), rnd(-40, 40))  # random corners
        l1, l2, l3 = s.add("line", *a, *b), s.add("line", *b, *c), s.add("line", *c, *a)  # triangle
        s.add_relation("coincident", l1, l2, pts=("end", "start"))  # joined
        s.add_relation("coincident", l2, l3, pts=("end", "start"))  # joined
        s.add_relation("coincident", l3, l1, pts=("end", "start"))  # joined
        s.add_dimension("length", l1, 30)  # 30
        s.add_dimension("length", l2, 40)  # 40
        res = s.add_dimension("length", l3, 50)  # 50
        assert res.ok and res.dof == 3  # solved
        assert area(s) == pytest.approx(600, rel=1e-6)  # Heron


def test_tolerance_and_conflict_in_a_larger_sketch_names_only_the_cause():  # a conflict among many relations
    s = sk.Sketch()  # empty
    sides = s.add_rect_lines(0, 0, 30, 20)  # rectangle
    s.add_dimension("length", sides[0], 30)  # fine
    s.add_dimension("length", sides[1], 20)  # fine
    with pytest.raises(ValueError) as err:  # top cannot be 35 when the bottom is 30 and both are horizontal between vertical sides
        s.add_dimension("length", sides[2], 35)  # conflict
    msg = str(err.value)  # message
    assert "length 35 mm on Line 3" in msg and "length 30 mm on Line 1" in msg  # the offending dimensions are named
    assert len(s.relations) == 4 + 4 + 2 and sides[2].length() == pytest.approx(30, abs=1e-6)  # state kept (4 corners + 4 level/upright + 2 dimensions)


def test_unconstrained_entities_are_not_moved_by_the_solver():  # minimal change
    s = sk.Sketch()  # empty
    free = s.add("line", 3.3, 4.4, 9.9, 1.1)  # far away
    ln = s.add("line", 0, 0, 10, 1)  # constrained
    s.add_relation("horizontal", ln)  # level
    assert (free.a, free.b, free.c, free.d) == (3.3, 4.4, 9.9, 1.1)  # untouched
    assert abs(ln.d - ln.b) < 1e-9 and abs((ln.c - ln.a) - 10) < 0.06  # almost the same length


# ---- the canvas and the ribbon (headless: nothing here has been seen on a real screen) ------
from test_ui import window  # noqa: E402,F401  shared fixture


def test_canvas_colours_dof_and_drag(window):  # states, header, dragging, new tools
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view  # canvas
    v.set_tool("line")  # two joined lines
    v.click_mm(0, 0); l1 = v.click_mm(20, 0)  # first line
    l2 = v.click_mm(20, 10)  # chained
    v.finish_chain()  # Esc
    assert v.analysis is not None and v.analysis.status == "under" and v.analysis.dof == 8  # two lines, eight numbers, no relation yet
    v.sketch.add_relation("coincident", l1, l2, pts=("end", "start"))  # joined
    v.sketch.add_relation("horizontal", l1)  # level
    v.refresh_analysis()  # classify
    assert v.analysis.dof == 5 and v.analysis.entity_state[l1.id] == "under"  # 8 - 2 - 1; still free to move
    v.sketch.add_relation("fixed", l1)  # pin it
    v.refresh_analysis()  # classify
    assert v.analysis.entity_state[l1.id] == "over"  # horizontal is now redundant with fixed: flagged
    v.repaint()  # painting with colours and the header must not raise
    assert v.begin_drag(10, 0) is l1  # grabbed the middle of the fixed line
    v.drag_to(14, 6)  # fixed: stays
    v.end_drag()  # release
    assert (l1.a, l1.b, l1.c, l1.d) == pytest.approx((0, 0, 20, 0), abs=1e-6)  # fixed did not move
    assert v.begin_drag(20, 10) is l2  # the far end of line 2
    assert v.drag_to(25, 14)  # solver follows
    v.end_drag()  # release
    assert (l2.c, l2.d) == pytest.approx((25, 14), abs=1e-6)  # end followed the mouse
    assert (l2.a, l2.b) == pytest.approx((l1.c, l1.d), abs=1e-6)  # the join to the fixed line held


def test_canvas_new_tools_make_entities(window):  # ellipse, slot, polygon, centre line, fillet by clicks
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    for name in ("Ellipse", "Polygon", "Slot", "Centre line", "Construction", "Sketch fillet", "Sketch chamfer", "More dimensions"):  # new buttons
        assert page.tool_buttons[name].isEnabled(), name  # enabled
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view  # canvas
    v.set_tool("ellipse")  # ellipse tool
    v.click_mm(0, 0); v.click_mm(10, 0)  # centre and first axis end
    e = v.click_mm(0, 6)  # second radius point
    assert e.kind == "ellipse" and (e.c, e.d) == pytest.approx((10, 6), abs=1e-9)  # semi-axes
    v.set_tool("slot")  # slot tool
    v.click_mm(30, 0); v.click_mm(50, 0)  # centres
    v.click_mm(40, 5)  # width point: 5 from the centre line
    assert sum(1 for x in v.sketch.entities if x.kind == "arc") == 2 and sum(1 for x in v.sketch.entities if x.kind == "line") == 2  # slot parts
    v.polygon_sides = 5  # pentagon
    v.set_tool("polygon")  # tool
    v.click_mm(0, 30); first = v.click_mm(8, 30)  # centre and a corner
    assert first.kind == "line" and first.length() == pytest.approx(2 * 8 * math.sin(math.pi / 5), rel=1e-6)  # pentagon side 2 R sin(36 deg)
    v.set_tool("centerline")  # tool
    v.click_mm(-20, 0); cl = v.click_mm(-20, 20)  # centre line
    assert cl.construction  # flagged
    v.set_tool("select")  # back
    v.selected = cl  # pick it
    v.toggle_construction()  # flip
    assert not cl.construction  # a normal line now
    v.corner_size = 3  # fillet radius
    v.set_tool("line")  # an L of two lines
    v.click_mm(-40, -10); v.click_mm(-40, -30); l2 = v.click_mm(-20, -30)  # corner at (-40, -30)
    v.finish_chain()  # Esc
    l1 = [x for x in v.sketch.entities if x.kind == "line" and x.a == -40 and x.b == -10][0]  # first line
    v.set_tool("fillet")  # fillet tool
    v.click_mm(-40, -20); arc = v.click_mm(-30, -30)  # click both lines
    assert arc.kind == "arc" and arc.c == pytest.approx(3)  # fillet made
    v.repaint()  # painting everything must not raise


def test_typed_dimension_on_rectangle_and_ellipse_is_driving(window):  # smart dimension now drives rectangles and ellipses
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view  # canvas
    v.set_tool("rect")  # tool
    v.click_mm(0, 0); r = v.click_mm(10, 5)  # rectangle
    page.dim_which.setCurrentText("width")  # width
    page.dim_value.setValue(24)  # 24 mm
    v.selected = r  # pick it
    page.apply_dimension()  # apply
    assert abs(r.c) == pytest.approx(24, abs=1e-6) and any(x["kind"] == "length" and x["pts"] == ["bottom"] for x in v.sketch.relations)  # driven
    assert v.analysis is not None and v.analysis.dof == 3  # four numbers minus the width


def test_two_click_dimension_and_relation_with_points(window):  # distance between two points and midpoint by clicks
    window.open_workspace("cad")  # Mechanical CAD
    page = window.pages["cad"]  # its page
    page.tool_buttons["Sketch"].click()  # new sketch
    v = page.sketch_view  # canvas
    base = v.sketch.add("line", 0, 0, 10, 0)  # base
    far = v.sketch.add("line", 20, 5, 30, 5)  # other line
    v.dimension_value = 17.0  # typed value
    v.set_tool("dim_distance")  # tool
    v.click_mm(10, 0)  # nearest the end of the base
    v.click_mm(20, 5)  # nearest the start of the other
    rel = [r for r in v.sketch.relations if r["kind"] == "distance"]  # stored dimension
    assert rel and rel[0]["pts"] == ["end", "start"] and rel[0]["value"] == 17.0  # with its points
    assert math.hypot(far.a - base.c, far.b - base.d) == pytest.approx(17, abs=1e-6)  # driven
