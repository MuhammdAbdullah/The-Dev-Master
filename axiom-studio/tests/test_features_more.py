"""Tests for the second wave of part features (hole wizard, helical threads, fillet and chamfer variants, shell with pockets, body tools, wrap, revolve about a reference axis). Every volume is compared with a hand calculation."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import features as ft  # engine under test
from axiom.engines import features_more as fm  # new tools
from axiom.engines.picking import Topology  # numbering for picks
from axiom.engines.sketch import Sketch  # sketches


def rect(x, y, w, h):  # sketch with one rectangle
    s = Sketch()  # empty sketch
    s.add("rect", x, y, w, h)  # rectangle
    return s.to_dict()  # saved form


def circle(x, y, r):  # sketch with one circle
    s = Sketch()  # empty sketch
    s.add("circle", x, y, r)  # circle
    return s.to_dict()  # saved form


def block(w=40.0, d=30.0, h=10.0):  # plate centred on the origin
    return ft.Feature("extrude", "Base", {"sketch": rect(-w / 2, -d / 2, w, d), "depth": h})  # extrude


def vol(features):  # volume after a rebuild
    return ft.volume(ft.build(features))  # mm^3


def pick(features, kind, test):  # descriptor of the first face or edge of the built part for which test(info) is true
    shape = ft.build(features)  # part so far
    topo = Topology(shape)  # numbering
    infos = topo.faces if kind == "face" else topo.edges  # facts
    return topo.descriptor(kind, next(i.index for i in infos if test(i)))  # stored form


# ---- hole wizard --------------------------------------------------------------------
def test_tables_are_consistent():  # tap drill is the major diameter minus the pitch (within the usual drill step), clearance grows with the fit class
    for size in fm.SIZES:  # each size
        d, p = float(size[1:]), fm.PITCH[size]  # nominal and pitch
        assert abs(fm.TAP_DRILL[size] - (d - p)) <= 0.06 * d, size  # near D - P
        assert fm.internal_minor(size) <= fm.TAP_DRILL[size] + 0.1 * p + 1e-9, size  # drill is not smaller than the basic minor by more than rounding
        c = fm.CLEARANCE[size]  # close, normal, loose
        assert c[0] < c[1] < c[2] and c[0] > d, size  # growing and above nominal
    assert fm.internal_minor("M5") == pytest.approx(5 - 1.0825 * 0.8)  # ISO 724


def test_wizard_clearance_close_normal_loose():  # ISO 273 diameters drilled through a 10 mm plate
    for fit, dia in (("close", 5.3), ("normal", 5.5), ("loose", 5.8)):  # M5
        hole = ft.Feature("hole_wizard", "H", {"standard": "clearance", "size": "M5", "fit": fit, "x": 5, "y": 0})  # through
        assert vol([block(), hole]) == pytest.approx(12000 - math.pi * dia ** 2 / 4 * 10, rel=1e-6), fit  # minus a through drill


def test_wizard_tapped_blind_depths_and_cosmetic_thread():  # M6 blind: thread 12 mm, drill = 12 + 2 pitches
    p = {"standard": "tapped", "size": "M6", "thread_depth": 6.0, "x": 0, "y": 0}  # M6 x 1, drill 5.0
    hole = ft.Feature("hole_wizard", "Tap", p)  # blind tapped hole
    v = vol([block(h=20.0), hole])  # rebuild also stores the cosmetic record
    drill_depth = 6.0 + 2 * 1.0  # thread plus run-out
    assert v == pytest.approx(40 * 30 * 20 - math.pi * 5.0 ** 2 / 4 * drill_depth, rel=1e-6)  # tap drill 5.0 x 8 deep
    c = hole.p["cosmetic"]  # stored with the feature
    assert c["designation"] == "M6x1" and c["major"] == 6.0 and c["pitch"] == 1.0 and c["tap_drill"] == 5.0  # table values
    assert c["minor"] == pytest.approx(6 - 1.0825) and c["thread_depth"] == 6.0 and c["drill_depth"] == 8.0 and not c["modelled"]  # D1 and depths


def test_wizard_tapped_through_is_whole_thickness():  # through tapped M8 in 10 mm
    hole = ft.Feature("hole_wizard", "Tap", {"standard": "tapped", "size": "M8", "x": 0, "y": 0})  # through
    assert vol([block(), hole]) == pytest.approx(12000 - math.pi * 6.8 ** 2 / 4 * 10, rel=1e-6)  # drill 6.8
    assert hole.p["cosmetic"]["through"] and hole.p["cosmetic"]["thread_depth"] is None  # through


def test_wizard_counterbore_iso4762_and_countersink_iso10642():  # M5: bore 10 x 5.4; countersink 11.2 at 90 degrees
    cb = ft.Feature("hole_wizard", "CB", {"standard": "counterbore_4762", "size": "M5", "x": 0, "y": 0})  # normal fit 5.5
    expect = 12000 - math.pi * 5.5 ** 2 / 4 * 10 - math.pi * (10.0 ** 2 - 5.5 ** 2) / 4 * 5.4  # drill plus ring
    assert vol([block(), cb]) == pytest.approx(expect, rel=1e-6)  # exact
    cs = ft.Feature("hole_wizard", "CS", {"standard": "countersink_10642", "size": "M5", "fit": "close", "x": 0, "y": 0})  # close fit 5.3
    r, big = 5.3 / 2, 11.2 / 2  # radii
    h = big - r  # 90 degrees included
    cone_extra = math.pi * h / 3 * (big ** 2 + big * r + r ** 2) - math.pi * r ** 2 * h  # frustum minus the drill
    assert vol([block(), cs]) == pytest.approx(12000 - math.pi * r ** 2 * 10 - cone_extra, rel=1e-5)  # drill plus cone
    with pytest.raises(ft.FeatureError, match="start at M3"):  # M2 is not in ISO 10642
        vol([block(), ft.Feature("hole_wizard", "x", {"standard": "countersink_10642", "size": "M2"})])


def test_wizard_hole_on_picked_face_and_on_sketch_plane():  # a hole from the side face, and from a reference plane
    base = block()  # 40 x 30 x 10
    side = pick([base], "face", lambda f: f.normal is not None and f.normal[0] > 0.9)  # +x face
    hole = ft.Feature("hole_wizard", "Side", {"standard": "clearance", "size": "M4", "fit": "normal", "x": 0, "y": 5, "face": "picked", "picked": [side], "depth": 12.0})  # 12 deep into a 40 mm block
    assert vol([base, hole]) == pytest.approx(12000 - math.pi * 4.5 ** 2 / 4 * 12, rel=1e-6)  # drilled along x
    from axiom.engines.refgeom import offset_plane, STANDARD  # reference geometry
    plane = offset_plane(STANDARD["Top plane"], 10.0, "Face plane")  # at the top of the 10 mm plate
    sk = Sketch(plane=plane.name)  # sketch on it
    sk.place_on(plane)  # remember the frame
    plain = ft.Feature("hole", "Plain", {"x": 3, "y": 0, "d": 4.0, "depth": 6.0, "sketch": sk.to_dict()})  # blind hole drilled from that plane down
    assert vol([base, plain]) == pytest.approx(12000 - math.pi * 4 * 6, rel=1e-6)  # honours the plane
    deeper = ft.Feature("hole", "Low", {"x": 3, "y": 0, "d": 4.0, "depth": 3.0, "sketch": _plane_sketch(6.0)})  # plane at z = 6: hole 3 deep from there
    assert vol([base, deeper]) == pytest.approx(12000 - math.pi * 4 * 3, rel=1e-6)  # starts at z = 6, not at the top


def _plane_sketch(z):  # sketch dict on a plane z = const
    from axiom.engines.refgeom import offset_plane, STANDARD  # reference geometry
    plane = offset_plane(STANDARD["Top plane"], z, f"Plane {z:g}")  # plane
    sk = Sketch(plane=plane.name)  # sketch
    sk.place_on(plane)  # frame
    return sk.to_dict()  # saved form


# ---- real threads -------------------------------------------------------------------
def _shaft(d=10.0, length=20.0):  # cylinder along z from 0
    return ft.Feature("extrude", "Shaft", {"sketch": circle(0, 0, d / 2), "depth": length})  # base


def test_external_thread_volume_matches_pappus():  # M10 x 1.5 shaft, 12 mm of thread starting 4 mm up, with run-out into both ends: groove volume = area x centroid path x turns
    d, pitch, z0, length = 10.0, 1.5, 4.0, 12.0  # thread
    th = ft.Feature("thread", "Thread", {"type": "external", "d": d, "pitch": pitch, "length": length, "z0": z0, "x": 0, "y": 0, "run_out": False})  # blunt ends
    base = vol([_shaft()])  # plain shaft
    removed = base - vol([_shaft(), th])  # volume of the grooves
    turns = length / pitch  # 8 turns
    expect = fm.thread_volume_inside("external", d, pitch, turns)  # Pappus
    assert removed == pytest.approx(expect, rel=0.02)  # within 2 percent (blunt ends are exact: the helix starts and stops inside the stock)
    # independent closed form: the groove is a trapezoid from d3/2 to d/2 with widths w_root (P/6) and 7P/8
    h = (d - (d - 1.2268 * pitch)) / 2  # thread depth 0.6134 P
    w_root = 0.875 * pitch - 2 * h * math.tan(math.radians(30))  # root width
    area = (w_root + 0.875 * pitch) / 2 * h  # trapezoid
    rc = d / 2 - h * (0.875 * pitch + 2 * w_root) / (3 * (w_root + 0.875 * pitch))  # centroid radius: h (a + 2 b) / (3 (a + b)) from the wide base a
    assert removed == pytest.approx(area * 2 * math.pi * rc * turns, rel=0.02)  # same by hand
    sh = ft.build([_shaft(), th])  # the threaded shaft: probe the radii of the profile
    d3 = d - 1.2268 * pitch  # basic minor diameter 8.774
    states = lambda r: {_state(sh, r, 2 * math.pi * k / 30, 10.0) for k in range(30)}  # what lies at radius r around the circle at mid-thread
    assert states(d3 / 2 - 0.05) == {"IN"}  # the core below the root is solid all round
    assert states(d / 2 - 0.02) == {"IN", "OUT"}  # at the major radius there are crests and grooves
    assert states(d / 2 + 0.02) == {"OUT"}  # nothing beyond the major diameter
    assert states(d3 / 2 + 0.05) == {"IN", "OUT"}  # just above the root the groove is open somewhere


def _state(shape, r, ang, z):  # IN, OUT or ON for a point given in cylindrical coordinates
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.gp import gp_Pnt  # point
    st = BRepClass3d_SolidClassifier(shape, gp_Pnt(r * math.cos(ang), r * math.sin(ang), z), 1e-7).State()  # state
    return str(st).split("_")[-1]  # "IN", "OUT" or "ON"


def test_internal_thread_minor_and_major_diameter():  # M8 x 1.25 in a 6.647 mm bore of a block: bore is the minor diameter, grooves reach the major
    d, pitch = 8.0, 1.25  # thread
    d1 = d - 1.0825 * pitch  # basic minor diameter 6.647
    plate = ft.Feature("extrude", "Plate", {"sketch": rect(-15, -15, 30, 30), "depth": 15.0})  # block
    bore = ft.Feature("hole", "Bore", {"x": 0, "y": 0, "d": d1})  # through bore at the minor diameter
    th = ft.Feature("thread", "Thread", {"type": "internal", "d": d, "pitch": pitch, "length": 10.0, "z0": 2.5, "x": 0, "y": 0, "run_out": False})  # 8 turns
    removed = vol([plate, bore]) - vol([plate, bore, th])  # added groove volume
    assert removed == pytest.approx(fm.thread_volume_inside("internal", d, pitch, 10.0 / pitch), rel=0.02)  # Pappus
    # hand: groove from r = D1/2 to D/2 (depth 0.5413 P), width 3P/4 at the bore, P/8 at the root
    h = 0.5413 * pitch  # depth
    area = (0.75 * pitch + 0.125 * pitch) / 2 * h  # trapezoid
    rc = d1 / 2 + h * (0.75 * pitch + 2 * 0.125 * pitch) / (3 * (0.75 * pitch + 0.125 * pitch))  # centroid radius
    assert removed == pytest.approx(area * 2 * math.pi * rc * 10.0 / pitch, rel=0.02)  # by hand
    shape = ft.build([plate, bore, th])  # check that the groove reaches the major diameter: point at r = 3.9 mm lies in a groove somewhere
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_OUT  # state
    found = any(BRepClass3d_SolidClassifier(shape, gp_Pnt(3.95 * math.cos(a), 3.95 * math.sin(a), 7.5), 1e-6).State() == TopAbs_OUT for a in [i * 2 * math.pi / 30 for i in range(30)])  # some angle at mid-height is empty at r = 3.95 (> D1/2 = 3.32, < D/2 = 4)
    assert found  # grooves exist out to the major radius


def test_left_hand_thread_removes_the_same_volume():  # handedness changes the path, not the volume
    args = {"type": "external", "d": 8.0, "pitch": 1.25, "length": 7.5, "z0": 3.0, "x": 0, "y": 0, "run_out": False}  # M8
    r = vol([_shaft(8.0, 15.0)]) - vol([_shaft(8.0, 15.0), ft.Feature("thread", "R", dict(args, hand="right"))])  # right hand
    left = vol([_shaft(8.0, 15.0)]) - vol([_shaft(8.0, 15.0), ft.Feature("thread", "L", dict(args, hand="left"))])  # left hand
    assert left == pytest.approx(r, rel=0.01)  # same groove


def test_thread_where_nothing_is_reports_clearly():  # no shaft at that position
    th = ft.Feature("thread", "T", {"type": "external", "d": 8.0, "pitch": 1.25, "length": 5.0, "z0": 3.0, "x": 50, "y": 50, "run_out": False})  # far away
    with pytest.raises(ft.FeatureError, match="nothing was removed"):  # clear error
        vol([_shaft(), th])


# ---- fillet and chamfer variants ----------------------------------------------------
def test_variable_radius_fillet_volume():  # one vertical edge of a 40 x 30 x 10 plate, radius 1 -> 3 along its 10 mm: removed = (1 - pi/4) L (r1^2 + r1 r2 + r2^2) / 3
    base = block()  # plate
    edge = pick([base], "edge", lambda e: e.direction is not None and abs(e.direction[2]) > 0.9 and e.centre[0] > 19 and e.centre[1] > 14)  # corner edge at (+20, +15)
    fil = ft.Feature("fillet", "Var", {"variant": "variable", "size": 1.0, "size_end": 3.0, "edges": "picked", "picked": [edge]})  # 1 to 3 mm
    removed = 12000 - vol([base, fil])  # volume taken
    assert removed == pytest.approx((1 - math.pi / 4) * 10 * (1 + 3 + 9) / 3, rel=0.03)  # linear radius law (end effects within 3 percent)
    const = ft.Feature("fillet", "Const", {"variant": "variable", "size": 2.0, "size_end": 2.0, "edges": "picked", "picked": [edge]})  # equal radii = constant fillet
    assert 12000 - vol([base, const]) == pytest.approx((1 - math.pi / 4) * 10 * 4, rel=1e-6)  # exact


def test_face_fillet_between_two_picked_faces_and_around_one_face():  # round the edge shared by two faces; round the whole outline of one face
    base = block()  # plate
    top = pick([base], "face", lambda f: f.normal is not None and f.normal[2] > 0.9)  # top
    side = pick([base], "face", lambda f: f.normal is not None and f.normal[0] > 0.9)  # +x
    two = ft.Feature("fillet", "Two", {"variant": "face", "size": 2.0, "picked": [top, side]})  # their shared 30 mm edge
    assert 12000 - vol([base, two]) == pytest.approx((1 - math.pi / 4) * 4 * 30, rel=1e-6)  # one rounded edge
    one = ft.Feature("fillet", "One", {"variant": "face", "size": 1.0, "picked": [top]})  # the four top edges
    removed = 12000 - vol([base, one])  # volume taken
    perimeter = 2 * (40 + 30)  # outline length
    assert removed == pytest.approx((1 - math.pi / 4) * 1.0 * perimeter - (4 - math.pi) * 0.0, rel=0.02)  # four edges plus tiny corner effects
    with pytest.raises(ft.FeatureError, match="share no edge"):  # opposite faces never meet
        bottom = pick([base], "face", lambda f: f.normal is not None and f.normal[2] < -0.9)  # bottom
        vol([base, ft.Feature("fillet", "Bad", {"variant": "face", "size": 1.0, "picked": [top, bottom]})])


def test_full_round_fillet_on_a_rib():  # a 4 mm rib on a plate: rounding its top edges at r = w/2 leaves a half-round crown
    base = block(60, 40, 5)  # plate
    rib = ft.Feature("rib", "Rib", {"sketch": _line_sketch(-20, 0, 20, 0), "thickness": 4.0, "depth": 10.0, "z0": 5.0})  # 40 x 4 x 10 wall on the plate
    shape_vol = vol([base, rib])  # before rounding
    assert shape_vol == pytest.approx(60 * 40 * 5 + 40 * 4 * 10, rel=1e-9)  # plate and rib
    feats = [base, rib]  # history
    top = pick(feats, "face", lambda f: f.normal is not None and f.normal[2] > 0.9 and abs(f.centre[2] - 15) < 1e-6)  # crown of the rib
    s1 = pick(feats, "face", lambda f: f.normal is not None and f.normal[1] > 0.9 and abs(f.centre[1] - 2) < 1e-6)  # +y side of the rib
    s2 = pick(feats, "face", lambda f: f.normal is not None and f.normal[1] < -0.9 and abs(f.centre[1] + 2) < 1e-6)  # -y side
    full = ft.Feature("fillet", "Round", {"variant": "full_round", "picked": [s1, top, s2]})  # side, middle, side
    removed = shape_vol - vol(feats + [full])  # material rounded away
    # a half-round crown of radius 2 over a 40 mm run: the square corner 4 x 2 loses (4 - pi) * 2^2 / 2... per length: 2 r^2 - pi r^2 / 2 with r = 2
    assert removed == pytest.approx((2 * 4 - math.pi * 4 / 2) * 40, rel=0.02)  # (2 r^2 - pi r^2 / 2) x length, end effects within 2 percent


def _line_sketch(x0, y0, x1, y1):  # sketch with one line
    s = Sketch()  # empty
    s.add("line", x0, y0, x1, y1)  # line
    return s.to_dict()  # saved form


def test_chamfer_two_distances_and_distance_angle():  # the long top edge of a 40 x 30 x 10 plate
    base = block()  # plate
    edge = pick([base], "edge", lambda e: e.direction is not None and abs(e.direction[1]) > 0.9 and e.centre[0] > 19 and e.centre[2] > 9)  # edge along y at x = +20, z = 10
    two = ft.Feature("chamfer", "Two", {"variant": "two_distance", "size": 4.0, "size2": 2.0, "edges": "picked", "picked": [edge]})  # 4 on the top face, 2 down the side
    assert 12000 - vol([base, two]) == pytest.approx(4.0 * 2.0 / 2 * 30, rel=1e-6)  # triangle d1 x d2 / 2 times the 30 mm edge
    flip = ft.Feature("chamfer", "Flip", dict(two.p, flip="yes"))  # 4 on the side instead
    assert 12000 - vol([base, flip]) == pytest.approx(4.0 * 2.0 / 2 * 30, rel=1e-6)  # same area, other orientation
    da = ft.Feature("chamfer", "DA", {"variant": "distance_angle", "size": 3.0, "angle": 30.0, "edges": "picked", "picked": [edge]})  # 3 along the top, bevel at 30 degrees to it
    assert 12000 - vol([base, da]) == pytest.approx(3.0 * 3.0 * math.tan(math.radians(30)) / 2 * 30, rel=1e-6)  # triangle: 3 and 3 tan 30


def test_two_distance_chamfer_puts_the_long_leg_on_the_reference_face():  # the cut-away corner reaches 4 mm along the top and 2 mm down the side
    base = block()  # plate
    edge = pick([base], "edge", lambda e: e.direction is not None and abs(e.direction[1]) > 0.9 and e.centre[0] > 19 and e.centre[2] > 9)  # top +x edge
    two = ft.Feature("chamfer", "Two", {"variant": "two_distance", "size": 4.0, "size2": 2.0, "edges": "picked", "picked": [edge]})  # 4 on top
    shape = ft.build([base, two])  # result
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.gp import gp_Pnt  # point
    inside = lambda x, z: str(BRepClass3d_SolidClassifier(shape, gp_Pnt(x, 0, z), 1e-7).State()).endswith("IN")  # in the material?
    assert not inside(18.0, 9.5) and inside(18.0, 8.5)  # hypotenuse from (16, 10) to (20, 8): at x = 18 the surface is at z = 9
    other = ft.build([base, ft.Feature("chamfer", "F", dict(two.p, flip="yes"))])  # 4 mm down the side instead
    inside2 = lambda x, z: str(BRepClass3d_SolidClassifier(other, gp_Pnt(x, 0, z), 1e-7).State()).endswith("IN")  # in the material?
    assert inside2(18.0, 9.5) and not inside2(19.5, 7.0)  # now the wedge runs from (18, 10) to (20, 6)


# ---- shell with pockets and blind holes ---------------------------------------------
def _cut_extrude(name, sk, depth, z0):  # extruded cut feature
    return ft.Feature("extrude", name, {"sketch": sk, "depth": depth, "z0": z0, "mode": "cut"})  # cut


def _box20():  # 40 x 30 x 20 box
    return block(40, 30, 20)  # base


def test_shell_plain_box_hand_volume():  # 40 x 30 x 20, 2 mm walls, open top: 24000 - 36 x 26 x 18
    sh = ft.Feature("shell", "Shell", {"thickness": 2.0, "open": "top"})  # hollow
    assert vol([_box20(), sh]) == pytest.approx(24000 - 36 * 26 * 18, rel=1e-9)  # exact
    assert sh.p["wall_estimate"] == pytest.approx(2.0, rel=0.08)  # volume-based check of the wall (area includes the rim, so slightly under 2)


def test_shell_after_blind_hole_matches_hand_calc_with_both_methods():  # blind hole d6 from the bottom, 5 deep, then shell open at the top; wall around the hole is a boss: cylinder r5 from the floor to the hole's top plus a rounded cap
    hole = _cut_extrude("BHole", circle(0, 0, 3), 6.0, -1.0)  # z -1 .. 5, so 5 mm into the part
    r, R, t, floor = 3.0, 5.0, 2.0, 2.0  # hole and boss radii, wall, floor
    boss = math.pi * R ** 2 * (5.0 - floor) + math.pi * r ** 2 * t + 2 * math.pi * (r * math.pi + 8.0 / 3.0)  # column above the floor + flat cap + quarter-torus rim of the round join
    expect_arc = 24000 - 36 * 26 * 18 + boss - math.pi * r ** 2 * 5.0  # shell + boss - the hole
    for method in ("direct", "pockets"):  # the kernel's own shell and the new wall-around-pocket method
        sh = ft.Feature("shell", "Shell", {"thickness": 2.0, "open": "top", "method": method, "join": "arc"})  # shell
        assert vol([_box20(), hole, sh]) == pytest.approx(expect_arc, rel=1e-4), method  # same answer by hand
    sharp = ft.Feature("shell", "Shell", {"thickness": 2.0, "open": "top", "method": "pockets", "join": "sharp"})  # square corners around the hole
    expect_sharp = 24000 - 36 * 26 * 18 + math.pi * R ** 2 * (5.0 - floor + t) - math.pi * r ** 2 * 5.0  # flat cap 2 above the hole top
    assert vol([_box20(), hole, sharp]) == pytest.approx(expect_sharp, rel=1e-6)  # exact


def test_shell_two_pockets_kernel_returns_wrong_solid_and_we_catch_it():  # two rectangular pockets in the top wall, shell open at the bottom: the kernel alone returns a nearly solid block without an error
    p1 = _cut_extrude("P1", rect(-5, -5, 10, 10), 7.0, 14.0)  # 10 x 10, z 14 .. 21
    p2 = _cut_extrude("P2", rect(8, -10, 8, 8), 7.0, 14.0)  # 8 x 8
    direct = ft.Feature("shell", "S", {"thickness": 2.0, "open": "bottom", "method": "direct"})  # kernel only
    assert vol([_box20(), p1, p2, direct]) > 20000  # the wrong solid (walls of about 8 mm)
    assert direct.p["wall_estimate"] > 6  # and the wall check shows it
    auto = ft.Feature("shell", "S", {"thickness": 2.0, "open": "bottom"})  # automatic choice
    v = vol([_box20(), p1, p2, auto])  # good answer
    assert auto.p["method_used"] == "pockets" and auto.p["wall_estimate"] == pytest.approx(2.0, rel=0.12)  # fallback used, wall about 2
    sharp = ft.Feature("shell", "S", {"thickness": 2.0, "open": "bottom", "method": "pockets", "join": "sharp"})  # square corners
    # shell 7152; bosses: 14 x 14 and 12 x 12 footprints, 6 high (z 12 .. 18), overlapping 1 x 7 x 6; minus the pockets' material: 100 x 6 and 64 x 6
    hand = 24000 - 36 * 26 * 18 + (14 * 14 * 6 + 12 * 12 * 6 - 1 * 7 * 6) - (100 * 6 + 64 * 6)  # 8166
    assert vol([_box20(), p1, p2, sharp]) == pytest.approx(hand, rel=1e-6)  # exact
    assert 7152 < v < hand  # round corners hold a bit less material than square ones


def test_shell_counterbored_through_hole_in_top_wall():  # open bottom, counterbored through hole: tube of wall around it
    cb = ft.Feature("hole", "CB", {"x": 0, "y": 0, "d": 4, "type": "counterbore", "cbore_d": 8, "cbore_depth": 3})  # through
    sh = ft.Feature("shell", "S", {"thickness": 2.0, "open": "bottom"})  # automatic
    hand = 24000 - 36 * 26 * 18 + (math.pi * 16 * 15 + math.pi * 36 * 3) - (math.pi * 4 * 20 + math.pi * 12 * 3)  # sharp: tube r4 to z15 then r6 to z18; minus drill and counterbore ring
    assert vol([_box20(), cb, sh]) == pytest.approx(hand, rel=1e-6)  # exact (round corners fail on this one, square ones are used)
    assert sh.p["join_used"] == "sharp"  # and the feature says so


def test_shell_pocket_floating_in_the_cavity_is_refused_clearly():  # a pocket from the open face lies in the cavity, its wall would float
    pocket = _cut_extrude("P", rect(-5, -5, 10, 10), 6.0, 15.0)  # z 15 .. 21 of a box that is open at the top
    sh = ft.Feature("shell", "S", {"thickness": 2.0, "open": "top"})  # shell
    with pytest.raises(ft.FeatureError, match="float free|does not fit"):  # clear error
        vol([_box20(), pocket, sh])


# ---- body tools ---------------------------------------------------------------------
def test_scale_uniform_and_non_uniform_volumes():  # volume scales with the cube of the factor, or the product of the axis factors
    base = block()  # 12000 mm^3
    assert vol([base, ft.Feature("scale", "S", {"factor": 2.0})]) == pytest.approx(12000 * 8, rel=1e-9)  # 2^3
    nu = ft.Feature("scale", "N", {"fx": 2.0, "fy": 1.0, "fz": 0.5, "about": "centre"})  # stretch x, squash z
    shape = ft.build([base, nu])  # result
    assert ft.volume(shape) == pytest.approx(12000 * 2 * 1 * 0.5, rel=1e-6)  # product of the factors
    x0, y0, z0, x1, y1, z1 = ft.bbox(shape)  # extent
    assert (x1 - x0, y1 - y0, z1 - z0) == pytest.approx((80.0, 30.0, 5.0), abs=1e-3) and (z0 + z1) / 2 == pytest.approx(5.0, abs=1e-6)  # about the centre
    with pytest.raises(ft.FeatureError, match="greater than zero"):  # nonsense
        vol([base, ft.Feature("scale", "Z", {"factor": 0.0})])


def test_move_turn_and_copy_body():  # a move keeps the volume; a copy far away makes two bodies
    base = block()  # plate
    moved = ft.build([base, ft.Feature("move_body", "M", {"dz": 5.0, "dx": 100.0})])  # shifted
    x0, y0, z0, x1, y1, z1 = ft.bbox(moved)  # extent
    assert ft.volume(moved) == pytest.approx(12000, rel=1e-9) and z0 == pytest.approx(5.0, abs=1e-6) and (x0 + x1) / 2 == pytest.approx(100.0, abs=1e-6)  # moved, same volume
    turned = ft.build([base, ft.Feature("move_body", "T", {"rz": 90.0})])  # quarter turn about z
    x0, y0, z0, x1, y1, z1 = ft.bbox(turned)  # extent
    assert (x1 - x0, y1 - y0) == pytest.approx((30.0, 40.0), abs=1e-6)  # 40 x 30 became 30 x 40
    both = ft.build([base, ft.Feature("move_body", "C", {"dx": 100.0, "copy": "yes"})])  # original and a copy
    assert ft.volume(both) == pytest.approx(24000, rel=1e-9) and fm._solid_count(both) == 2  # two bodies
    with pytest.raises(ft.FeatureError, match="Copy needs"):  # no move
        vol([base, ft.Feature("move_body", "C", {"copy": "yes"})])


def test_split_and_merge_bodies():  # split a 10 mm plate at z = 4: 4 mm below, 6 mm above
    base = block()  # plate
    assert vol([base, ft.Feature("split", "Lo", {"plane": "z", "at": 4.0, "keep": "below"})]) == pytest.approx(40 * 30 * 4, rel=1e-9)  # lower part
    assert vol([base, ft.Feature("split", "Hi", {"plane": "z", "at": 4.0, "keep": "above"})]) == pytest.approx(40 * 30 * 6, rel=1e-9)  # upper part
    both = ft.build([base, ft.Feature("split", "Both", {"plane": "z", "at": 4.0, "keep": "both"})])  # two bodies
    assert ft.volume(both) == pytest.approx(12000, rel=1e-9) and fm._solid_count(both) == 2  # same volume, two solids
    merged = ft.build([base, ft.Feature("split", "Both", {"plane": "z", "at": 4.0, "keep": "both"}), ft.Feature("combine", "M", {"op": "merge_bodies"})])  # fuse them again
    assert ft.volume(merged) == pytest.approx(12000, rel=1e-9) and fm._solid_count(merged) == 1  # one body again


def test_combine_with_an_earlier_feature():  # block plus a boss that sticks out, then the three booleans against the feature's solid
    base = block()  # plate
    boss = ft.Feature("extrude", "Boss", {"sketch": circle(0, 0, 5), "depth": 10.0, "z0": 5.0})  # z 5 .. 15, 5 mm sticking out
    both = 12000 + math.pi * 25 * 5  # plate and the part of the boss above it
    assert vol([base, boss]) == pytest.approx(both, rel=1e-9)  # sanity
    assert vol([base, boss, ft.Feature("combine", "C", {"op": "common", "source": "Base"})]) == pytest.approx(12000, rel=1e-9)  # keeps the base's solid only
    assert vol([base, boss, ft.Feature("combine", "S", {"op": "subtract", "source": "Boss"})]) == pytest.approx(12000 - math.pi * 25 * 5, rel=1e-9)  # blind hole where the boss was
    with pytest.raises(ft.FeatureError, match="not found"):  # unknown source
        vol([base, ft.Feature("combine", "X", {"op": "add", "source": "Nope"})])


def _post(r=10.0, h=10.0):  # round post on the ground
    return ft.Feature("extrude", "Post", {"sketch": circle(0, 0, r), "depth": h})  # cylinder


def test_dome_and_dimple_cap_volume():  # spherical cap volume pi h (3 a^2 + h^2) / 6
    a, h = 10.0, 4.0  # base radius and height
    cyl = math.pi * a * a * 10.0  # post
    assert vol([_post(), ft.Feature("dome", "D", {"height": h, "face": "top"})]) == pytest.approx(cyl + math.pi * h * (3 * a * a + h * h) / 6, rel=1e-6)  # dome on top
    assert vol([_post(), ft.Feature("dome", "B", {"height": h, "face": "bottom"})]) == pytest.approx(cyl + math.pi * h * (3 * a * a + h * h) / 6, rel=1e-6)  # dome underneath
    assert vol([_post(), ft.Feature("dome", "P", {"height": -3.0, "face": "top"})]) == pytest.approx(cyl - math.pi * 3 * (3 * a * a + 9) / 6, rel=1e-6)  # dimple
    hemi = vol([_post(), ft.Feature("dome", "H", {"height": 9.99, "face": "top"})])  # almost a hemisphere
    assert hemi == pytest.approx(cyl + 2 * math.pi * a ** 3 / 3, rel=0.01)  # hemisphere volume 2 pi r^3 / 3
    with pytest.raises(ft.FeatureError, match="more than a hemisphere"):  # too tall
        vol([_post(), ft.Feature("dome", "X", {"height": 11.0, "face": "top"})])
    with pytest.raises(ft.FeatureError, match="bounded by one circle"):  # a square face
        vol([block(), ft.Feature("dome", "X", {"height": 2.0, "face": "top"})])


def test_thicken_a_flat_face():  # thicken the top face of the plate by 3 mm: out adds, in cuts, centred does both
    base = block()  # plate 12000
    top = {"face": "top", "thickness": 3.0}  # the top face
    assert vol([base, ft.Feature("thicken", "Out", dict(top, direction="out"))]) == pytest.approx(12000 + 40 * 30 * 3, rel=1e-9)  # slab on top
    assert vol([base, ft.Feature("thicken", "In", dict(top, direction="in"))]) == pytest.approx(12000, rel=1e-9)  # inside the part: nothing new
    assert vol([base, ft.Feature("thicken", "InCut", dict(top, direction="in", mode="cut"))]) == pytest.approx(12000 - 40 * 30 * 3, rel=1e-9)  # pocket of the whole face
    assert vol([base, ft.Feature("thicken", "Mid", dict(top, direction="centred"))]) == pytest.approx(12000 + 40 * 30 * 1.5, rel=1e-9)  # half sticks out


def test_thicken_a_curved_face_or_say_why_not():  # the side of a post, 2 mm outward: pi (12^2 - 10^2) h; if the kernel cannot do it the message says so
    side = pick([_post()], "face", lambda f: f.type == "cylinder")  # the round wall
    th = ft.Feature("thicken", "Side", {"face": "picked", "picked": [side], "thickness": 2.0, "direction": "out"})  # outward
    try:  # curved offsets are the kernel's weak spot
        v = vol([_post(), th])  # result
    except ft.FeatureError as exc:  # clear refusal
        assert "cannot be thickened" in str(exc) or "could not" in str(exc)  # honest message
        return
    assert v == pytest.approx(math.pi * (144 - 100) * 10 + math.pi * 100 * 10, rel=1e-4)  # post plus the sleeve


# ---- wrap ---------------------------------------------------------------------------
def test_wrap_emboss_and_deboss_rectangle_on_a_post():  # 12 x 6 mm rectangle wrapped on a radius-10 post: volume = (12 / R) x 6 x ((R + h)^2 - R^2) / 2
    post = _post(10.0, 20.0)  # post, 20 tall
    art = rect(0, 0, 12.0, 6.0)  # artwork
    em = ft.Feature("wrap", "Emboss", {"sketch": art, "depth": 1.0, "mode": "emboss", "angle0": 30.0, "zc": 3.0})  # raised by 1
    assert vol([post, em]) - math.pi * 100 * 20 == pytest.approx((12 / 10.0) * 6.0 * (11.0 ** 2 - 10.0 ** 2) / 2, rel=1e-6)  # 75.6
    de = ft.Feature("wrap", "Deboss", {"sketch": art, "depth": 1.0, "mode": "deboss", "angle0": 30.0, "zc": 3.0})  # cut 1 deep
    assert math.pi * 100 * 20 - vol([post, de]) == pytest.approx((12 / 10.0) * 6.0 * (10.0 ** 2 - 9.0 ** 2) / 2, rel=1e-6)  # 68.4
    circ = ft.Feature("wrap", "Dot", {"sketch": circle(0, 8.0, 3.0), "depth": 1.0, "mode": "emboss", "zc": 0.0})  # round artwork
    assert vol([post, circ]) - math.pi * 100 * 20 == pytest.approx(math.pi * 9 / 10.0 * 10.5, rel=0.01)  # area / R x ((R + h)^2 - R^2) / 2, circle sampled by 72 corners
    shape = ft.build([post, em])  # the raised letters sit between r = 10 and 11 over the right angles
    a = math.radians(30.0 + math.degrees(6.0 / 10.0))  # middle of the rectangle: 6 mm along the surface
    assert _state(shape, 10.5, a, 6.0) == "IN" and _state(shape, 10.5, a + math.radians(90), 6.0) == "OUT"  # raised there, not elsewhere


def test_wrap_refuses_a_bore_and_a_too_wide_sketch():  # clear errors
    with pytest.raises(ft.FeatureError, match="wider than the circumference"):  # 70 mm on a 62.8 mm circle
        vol([_post(), ft.Feature("wrap", "W", {"sketch": rect(0, 0, 70.0, 2.0), "depth": 1.0})])
    with pytest.raises(ft.FeatureError, match="No vertical cylindrical face"):  # a plain block
        vol([block(), ft.Feature("wrap", "W", {"sketch": rect(0, 0, 5.0, 2.0), "depth": 1.0})])


# ---- revolve about a reference axis -------------------------------------------------
def test_revolve_about_reference_axis_matches_pappus():  # rectangle 5 mm wide, 8 tall, 5 mm from the axis: area 40 x 2 pi x 7.5
    ring = 40 * 2 * math.pi * 7.5  # Pappus
    plain = ft.Feature("revolve", "R", {"sketch": rect(5, 0, 5, 8), "axis": "y"})  # about the sketch y axis
    assert vol([plain]) == pytest.approx(ring, rel=1e-9)  # hand value
    ax = {"origin": [0, 0, 0], "direction": [0, 1, 0]}  # the same line as a reference axis
    assert vol([ft.Feature("revolve", "R", {"sketch": rect(5, 0, 5, 8), "ref_axis": ax})]) == pytest.approx(ring, rel=1e-9)  # same result
    off = {"origin": [30, 0, 0], "direction": [0, 1, 0]}  # a vertical axis at x = 30
    shape = ft.build([ft.Feature("revolve", "R", {"sketch": rect(35, 0, 5, 8), "ref_axis": off})])  # profile 5 to 10 mm from it
    assert ft.volume(shape) == pytest.approx(ring, rel=1e-9)  # same ring about the offset axis
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.gp import gp_Pnt  # point
    st = lambda x, y, z: str(BRepClass3d_SolidClassifier(shape, gp_Pnt(x, y, z), 1e-7).State()).endswith("IN")  # inside?
    assert st(30 + 7.5, 4, 0) and not st(30, 4, 0) and not st(30 + 11, 4, 0)  # ring around the axis x = 30 with a 5 mm bore
    with pytest.raises(ft.FeatureError, match="crosses the reference axis"):  # profile over the axis
        vol([ft.Feature("revolve", "R", {"sketch": rect(25, 0, 10, 8), "ref_axis": off})])


# ---- wizard holes in patterns and with modelled threads -----------------------------
def test_wizard_hole_can_be_patterned_and_saved(tmp_path):  # pattern of a wizard hole; save and load keep the cosmetic data
    hole = ft.Feature("hole_wizard", "Tap", {"standard": "tapped", "size": "M4", "x": -10, "y": 0, "thread_depth": 5.0})  # M4 blind
    pat = ft.Feature("linear_pattern", "Row", {"source": "Tap", "count": 3, "dx": 10.0})  # three holes
    drill = math.pi * 3.3 ** 2 / 4 * (5.0 + 2 * 0.7)  # one tap drill hole
    assert vol([block(), hole, pat]) == pytest.approx(12000 - 3 * drill, rel=1e-6)  # three holes
    path = tmp_path / "part.json"  # file
    ft.save_features(path, [block(), hole, pat])  # save
    again = ft.load_features(path)  # load
    assert again[1].p["cosmetic"]["designation"] == "M4x0.7"  # kept with the feature
    assert vol(again) == pytest.approx(12000 - 3 * drill, rel=1e-6)  # same part


def test_wizard_tapped_hole_with_modelled_thread():  # M6 x 1, 6 mm of thread in a 20 mm block: grooves add the Pappus volume to the tap-drill hole
    p = {"standard": "tapped", "size": "M6", "thread_depth": 6.0, "x": 0, "y": 0}  # cosmetic
    cos = vol([block(h=20.0), ft.Feature("hole_wizard", "T", dict(p))])  # tap drill only
    mod_f = ft.Feature("hole_wizard", "T", dict(p, thread="modelled"))  # with grooves
    mod = vol([block(h=20.0), mod_f])  # real thread
    assert cos - mod == pytest.approx(fm.thread_volume_inside("internal", 6.0, 1.0, 6.0, r_bore=2.5), rel=0.03)  # groove volume by hand, from the 5.0 mm tap drill outwards (the drill is a little over the basic minor diameter 4.92)
    assert mod_f.p["cosmetic"]["modelled"] is True  # recorded


def test_sweep_path_on_a_reference_plane_follows_the_plane():  # 2 x 2 profile along a 30 mm path drawn on the Front, Right and an offset plane: volume 120, and the tube lies along the plane's own x direction
    from axiom.engines.refgeom import STANDARD, offset_plane  # reference geometry
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside test
    from OCP.gp import gp_Pnt  # point
    profile = rect(-1, 0, 2, 2)  # u sideways, v up
    for plane in (STANDARD["Front plane"], STANDARD["Right plane"], offset_plane(STANDARD["Top plane"], 7.0, "Up 7")):  # three planes
        path = Sketch(plane=plane.name)  # sketch on it
        path.place_on(plane)  # frame
        path.add("line", 0, 0, 30, 0)  # 30 mm along the plane's x
        sw = ft.Feature("sweep", "Sw", {"sketch": profile, "sketch_b": path.to_dict(), "z0": 0.0})  # sweep
        shape = ft.build([sw])  # solid
        assert ft.volume(shape) == pytest.approx(120.0, rel=1e-6), plane.name  # 4 x 30
        mid = plane.to_world(15, 0, 1.0)  # half way along the path, 1 mm up the plane normal (inside the profile)
        assert BRepClass3d_SolidClassifier(shape, gp_Pnt(*mid), 1e-7).State() == _IN, plane.name  # inside
        end = plane.to_world(29.5, 0, 1.0)  # near the far end
        assert BRepClass3d_SolidClassifier(shape, gp_Pnt(*end), 1e-7).State() == _IN, plane.name  # inside
        beyond = plane.to_world(31.0, 0, 1.0)  # past the end
        assert BRepClass3d_SolidClassifier(shape, gp_Pnt(*beyond), 1e-7).State() != _IN, plane.name  # outside


from OCP.TopAbs import TopAbs_IN as _IN  # state constant used above


def test_thread_on_a_shaft_built_on_the_right_plane():  # the shaft and its thread both use the Right plane: the axis is the plane normal (world x), the groove volume is the same Pappus value
    from axiom.engines.refgeom import STANDARD  # reference geometry
    plane = STANDARD["Right plane"]  # normal along +x
    sk = Sketch(plane=plane.name)  # sketch on it
    sk.place_on(plane)  # frame
    sk.add("circle", 0, 0, 5)  # 10 mm shaft
    shaft = ft.Feature("extrude", "Shaft", {"sketch": sk.to_dict(), "depth": 20.0})  # 20 long along x
    th = ft.Feature("thread", "T", {"sketch": sk.to_dict(), "type": "external", "d": 10.0, "pitch": 1.5, "length": 7.5, "z0": 4.0, "x": 0, "y": 0, "run_out": False})  # 5 turns
    removed = vol([shaft]) - vol([shaft, th])  # grooves
    assert vol([shaft]) == pytest.approx(math.pi * 25 * 20, rel=1e-9)  # sanity
    assert removed == pytest.approx(fm.thread_volume_inside("external", 10.0, 1.5, 5.0), rel=0.02)  # Pappus
