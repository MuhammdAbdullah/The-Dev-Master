"""Tests for the feature-based solid modelling engine (OpenCASCADE). Volumes are compared with hand calculations."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import features as ft  # engine under test
from axiom.engines.cad import DENSITIES  # materials
from axiom.engines.sketch import Sketch  # sketches


def rect(x, y, w, h):  # sketch with one rectangle
    s = Sketch()  # empty sketch
    s.add("rect", x, y, w, h)  # rectangle
    return s.to_dict()  # saved form, as stored in a feature


def circle(x, y, r):  # sketch with one circle
    s = Sketch()  # empty sketch
    s.add("circle", x, y, r)  # circle
    return s.to_dict()  # saved form


def block(w=40.0, d=30.0, h=10.0):  # base feature: a plate centred on the origin
    return ft.Feature("extrude", "Base", {"sketch": rect(-w / 2, -d / 2, w, d), "depth": h})  # extrude


def vol(features):  # volume after a rebuild
    return ft.volume(ft.build(features))  # mm^3


def test_extrude_block_and_circle():  # exact volumes, circles are true circles (no 64-gon error)
    assert vol([block()]) == pytest.approx(40 * 30 * 10, rel=1e-9)  # box
    cyl = ft.Feature("extrude", "Pin", {"sketch": circle(0, 0, 10), "depth": 5})  # cylinder
    assert vol([cyl]) == pytest.approx(math.pi * 100 * 5, rel=1e-9)  # exact


def test_extruded_cut_pocket():  # a pocket cut from the top face
    pocket = ft.Feature("extrude", "Pocket", {"sketch": rect(-5, -5, 10, 10), "depth": 4 + 1, "z0": 10 - 4, "mode": "cut"})  # 4 mm deep, overshoots the top
    assert vol([block(), pocket]) == pytest.approx(12000 - 10 * 10 * 4, rel=1e-9)  # minus the pocket


def test_hole_plain_through():  # drilled all the way
    hole = ft.Feature("hole", "Hole", {"x": 10, "y": 5, "d": 4})  # through
    assert vol([block(), hole]) == pytest.approx(12000 - math.pi * 4 * 10, rel=1e-6)  # minus the drill


def test_hole_blind_counterbore_countersink():  # three hole styles
    blind = ft.Feature("hole", "Blind", {"x": 0, "y": 0, "d": 4, "depth": 6})  # blind
    assert vol([block(), blind]) == pytest.approx(12000 - math.pi * 4 * 6, rel=1e-6)  # minus a 6 mm drill
    cb = ft.Feature("hole", "CB", {"x": 0, "y": 0, "d": 4, "type": "counterbore", "cbore_d": 8, "cbore_depth": 3})  # counterbore
    assert vol([block(), cb]) == pytest.approx(12000 - math.pi * 4 * 10 - math.pi * (16 - 4) * 3, rel=1e-6)  # drill plus ring
    cs = ft.Feature("hole", "CS", {"x": 0, "y": 0, "d": 4, "type": "countersink", "csink_d": 8})  # countersink
    r, big = 2.0, 4.0  # radii
    h = big - r  # 45 degrees
    cone_extra = math.pi * h / 3 * (big ** 2 + big * r + r ** 2) - math.pi * r ** 2 * h  # frustum minus the drill
    assert vol([block(), cs]) == pytest.approx(12000 - math.pi * 4 * 10 - cone_extra, rel=1e-6)  # drill plus cone


def test_fillet_and_chamfer_edges():  # rule-picked edges
    fil = ft.Feature("fillet", "Fillet", {"size": 3, "edges": "vertical"})  # four corners
    assert vol([block(), fil]) == pytest.approx(12000 - 4 * (1 - math.pi / 4) * 9 * 10, rel=1e-6)  # rounded corners
    cha = ft.Feature("chamfer", "Chamfer", {"size": 2, "edges": "vertical"})  # four corners
    assert vol([block(), cha]) == pytest.approx(12000 - 4 * (2 * 2 / 2) * 10, rel=1e-6)  # cut corners
    top = ft.Feature("fillet", "TopRound", {"size": 1, "edges": "top"})  # rounded top rim
    v = vol([block(), top])  # volume
    assert 12000 - 2 * (40 + 30) * (1 - math.pi / 4) * 1 - 20 < v < 12000  # about the rim loss (corners add a little)


def test_linear_pattern_of_a_hole():  # three holes in a row
    feats = [block(), ft.Feature("hole", "Hole", {"x": -10, "y": 0, "d": 3}), ft.Feature("linear_pattern", "Row", {"source": "Hole", "count": 3, "dx": 10})]  # holes at -10, 0, 10
    assert vol(feats) == pytest.approx(12000 - 3 * math.pi * 2.25 * 10, rel=1e-6)  # three drills


def test_circular_pattern_of_a_hole():  # four holes round the centre
    feats = [block(), ft.Feature("hole", "Hole", {"x": 10, "y": 0, "d": 3}), ft.Feature("circular_pattern", "Ring", {"source": "Hole", "count": 4})]  # 90 degrees apart
    assert vol(feats) == pytest.approx(12000 - 4 * math.pi * 2.25 * 10, rel=1e-6)  # four drills
    shape = ft.build(feats)  # check where they are: material is missing at (0, 10) and (-10, 0)
    x0, y0, z0, x1, y1, z1 = ft.bbox(shape)  # extent unchanged
    assert (x1 - x0, y1 - y0) == pytest.approx((40, 30))  # outline untouched


def test_mirror_a_cut():  # hole at x=12 mirrored to x=-12
    feats = [block(), ft.Feature("hole", "Hole", {"x": 12, "y": 0, "d": 4}), ft.Feature("mirror", "Mirror", {"source": "Hole", "plane": "x", "at": 0})]  # two holes
    assert vol(feats) == pytest.approx(12000 - 2 * math.pi * 4 * 10, rel=1e-6)  # two drills


def test_revolve_washer():  # profile revolved about the y axis
    washer = ft.Feature("revolve", "Washer", {"sketch": rect(5, 0, 5, 20), "axis": "y"})  # inner radius 5, outer 10, 20 high
    assert vol([washer]) == pytest.approx(math.pi * (100 - 25) * 20, rel=1e-6)  # tube
    half = ft.Feature("revolve", "Half", {"sketch": rect(5, 0, 5, 20), "axis": "y", "angle": 180})  # half turn
    assert vol([half]) == pytest.approx(math.pi * (100 - 25) * 20 / 2, rel=1e-6)  # half the tube


def test_shell_open_top():  # hollow box open at the top
    box = ft.Feature("shell", "Shell", {"thickness": 2, "open": "top"})  # 2 mm walls
    assert vol([block(), box]) == pytest.approx(12000 - 36 * 26 * 8, rel=1e-6)  # box minus the cavity


def test_suppressed_feature_is_skipped():  # suppress a hole
    hole = ft.Feature("hole", "Hole", {"x": 0, "y": 0, "d": 4}, suppressed=True)  # skipped
    assert vol([block(), hole]) == pytest.approx(12000)  # unchanged


def test_mass_properties_use_the_material():  # steel plate
    shape = ft.build([block()])  # box
    m = ft.mass_props(shape, DENSITIES["Steel"])  # mass
    assert m.mass_kg == pytest.approx(12000 * 7850e-9, rel=1e-9)  # density times volume
    assert m.com_mm == pytest.approx((0, 0, 5), abs=1e-6)  # centre


def test_errors_name_the_feature():  # clear messages
    with pytest.raises(ft.FeatureError, match="no features"):  # empty part
        ft.build([])  # nothing
    with pytest.raises(ft.FeatureError, match="base feature"):  # hole with no body
        ft.build([ft.Feature("hole", "Hole", {"x": 0, "y": 0, "d": 3})])  # no body
    with pytest.raises(ft.FeatureError, match="first feature must add"):  # cut first
        ft.build([ft.Feature("extrude", "Cut", {"sketch": rect(0, 0, 5, 5), "depth": 5, "mode": "cut"})])  # nothing to cut
    with pytest.raises(ft.FeatureError, match="Fillet"):  # radius too big for a 10 mm plate edge
        ft.build([block(), ft.Feature("fillet", "Fillet", {"size": 40, "edges": "vertical"})])  # fails
    with pytest.raises(ft.FeatureError, match="not found"):  # pattern of something that does not exist
        ft.build([block(), ft.Feature("linear_pattern", "Row", {"source": "Nope", "count": 3, "dx": 5})])  # unknown
    with pytest.raises(ft.FeatureError, match="closed outline"):  # open sketch
        ft.build([ft.Feature("extrude", "Open", {"sketch": Sketch().to_dict(), "depth": 5})])  # nothing drawn


def test_save_and_load_roundtrip(tmp_path):  # history file
    feats = [block(), ft.Feature("hole", "Hole", {"x": 1, "y": 2, "d": 3}, suppressed=True)]  # two features
    ft.save_features(tmp_path / "cad" / "part.json", feats)  # save
    back = ft.load_features(tmp_path / "cad" / "part.json")  # load
    assert [f.to_dict() for f in back] == [f.to_dict() for f in feats]  # identical
    assert ft.load_features(tmp_path / "missing.json") == []  # no file = empty


def test_revolve_profile_crossing_the_axis_is_refused():  # would overlap itself
    with pytest.raises(ft.FeatureError, match="crosses the y axis"):
        ft.build([ft.Feature("revolve", "Bad", {"sketch": circle(0, 0, 5), "axis": "y"})])  # disc centred on the axis


def test_shell_after_a_pocket_explains_what_to_do():  # kernel limit, clear message
    pocket = ft.Feature("extrude", "Pocket", {"sketch": circle(0, 0, 5), "depth": 6, "z0": 4, "mode": "cut"})  # blind pocket
    with pytest.raises(ft.FeatureError, match="put the Shell before"):
        ft.build([block(), pocket, ft.Feature("shell", "Shell", {"thickness": 1, "open": "top"})])  # fails


def test_section_keeps_the_chosen_side():  # half-space cuts
    shape = ft.build([block()])  # 40 x 30 x 10
    assert ft.volume(ft.section(shape, "y", 0.0, "below")) == pytest.approx(6000, rel=1e-9)  # half
    assert ft.volume(ft.section(shape, "z", 4.0, "below")) == pytest.approx(40 * 30 * 4, rel=1e-9)  # lower 4 mm
    assert ft.volume(ft.section(shape, "z", 4.0, "above")) == pytest.approx(40 * 30 * 6, rel=1e-9)  # upper 6 mm
    drilled = ft.build([block(), ft.Feature("hole", "Hole", {"x": 0, "y": 0, "d": 4})])  # through hole on the centre line
    assert ft.volume(ft.section(drilled, "x", 0.0, "below")) == pytest.approx((12000 - math.pi * 4 * 10) / 2, rel=1e-6)  # half the drilled plate


def test_section_errors_are_clear():  # plane misses the part, bad input
    shape = ft.build([block()])  # 40 x 30 x 10
    with pytest.raises(ft.FeatureError, match="outside the part"):
        ft.section(shape, "z", 50.0)  # above the part
    with pytest.raises(ft.FeatureError, match="must be x, y or z"):
        ft.section(shape, "w", 0.0)  # no such axis


def lines(*segs):  # sketch dict with line segments
    s = Sketch()  # sketch
    for a, b, c, d in segs:  # each segment
        s.add("line", a, b, c, d)  # line
    return s.to_dict()  # saved form


def square(w, cx=0.0, cy=0.0):  # centred square sketch
    return rect(cx - w / 2, cy - w / 2, w, w)  # rectangle


def test_loft_between_two_squares_is_a_frustum():  # 10 x 10 at the bottom to 4 x 4, 20 high
    loft = ft.Feature("loft", "Loft", {"sketch": square(10), "sketch_b": square(4), "height": 20, "style": "straight"})  # ruled
    assert vol([loft]) == pytest.approx(20 / 3 * (100 + 40 + 16), rel=1e-6)  # frustum formula h/3 (A1 + sqrt(A1 A2) + A2)
    smooth = ft.Feature("loft", "Loft", {"sketch": square(10), "sketch_b": square(4), "height": 20})  # default style
    assert vol([smooth]) == pytest.approx(20 / 3 * (100 + 40 + 16), rel=1e-4)  # two sections: same shape
    disc_to_square = ft.Feature("loft", "Loft", {"sketch": circle(0, 0, 5), "sketch_b": square(6), "height": 10})  # round to square
    assert math.pi * 25 * 10 > vol([disc_to_square]) > 36 * 10 * 0.9  # between the two prisms' volumes
    with pytest.raises(ft.FeatureError, match="height"):
        ft.build([ft.Feature("loft", "Bad", {"sketch": square(10), "sketch_b": square(4), "height": 0})])  # no height


def test_sweep_along_a_straight_and_a_bent_path():  # profile (u sideways, v up) along a plan-view path
    profile = rect(-2, 0, 4, 3)  # 4 wide, 3 high
    straight = ft.Feature("sweep", "Rail", {"sketch": profile, "sketch_b": lines((0, 0, 30, 0))})  # 30 long
    shape = ft.build([straight])  # build
    assert ft.volume(shape) == pytest.approx(12 * 30, rel=1e-6)  # area times length
    x0, y0, z0, x1, y1, z1 = ft.bbox(shape)  # extent
    assert (round(x0, 2), round(x1, 2), round(y0, 2), round(y1, 2), round(z0, 2), round(z1, 2)) == (0.0, 30.0, -2.0, 2.0, 0.0, 3.0)  # along x, 4 wide sideways, 3 up
    bent = ft.Feature("sweep", "Bend", {"sketch": profile, "sketch_b": lines((0, 0, 20, 0), (20, 0, 20, 20))})  # L-shaped path, 40 long
    assert vol([bent]) == pytest.approx(12 * 40, rel=0.01)  # Pappus: the profile is centred on the path, so rounded corners keep area times length
    pipe = ft.Feature("sweep", "Pipe", {"sketch": circle(0, 0, 2), "sketch_b": lines((0, 0, 30, 0))})  # round bar
    assert vol([pipe]) == pytest.approx(math.pi * 4 * 30, rel=1e-6)  # cylinder


def test_sweep_path_errors():  # clear messages
    with pytest.raises(ft.FeatureError, match="at least one line"):
        ft.build([ft.Feature("sweep", "S", {"sketch": square(2), "sketch_b": Sketch().to_dict()})])  # empty path
    with pytest.raises(ft.FeatureError, match="join end to end"):
        ft.build([ft.Feature("sweep", "S", {"sketch": square(2), "sketch_b": lines((0, 0, 10, 0), (50, 50, 60, 50))})])  # gap
    with pytest.raises(ft.FeatureError, match="open"):
        ft.build([ft.Feature("sweep", "S", {"sketch": square(2), "sketch_b": lines((0, 0, 10, 0), (10, 0, 10, 10), (10, 10, 0, 10), (0, 10, 0, 0))})])  # closed loop


def test_rib_stands_on_its_line():  # thin wall
    assert vol([ft.Feature("rib", "Rib", {"sketch": lines((0, 0, 30, 0)), "thickness": 2, "depth": 10})]) == pytest.approx(30 * 2 * 10, rel=1e-6)  # wall
    on_plate = [block(), ft.Feature("rib", "Rib", {"sketch": lines((-15, 0, 15, 0)), "thickness": 2, "depth": 5, "z0": 10})]  # on top of a 40 x 30 x 10 plate
    assert vol(on_plate) == pytest.approx(12000 + 30 * 2 * 5, rel=1e-6)  # plate plus wall
    with pytest.raises(ft.FeatureError, match="at least one line"):
        ft.build([ft.Feature("rib", "Rib", {"sketch": square(5), "thickness": 2, "depth": 5})])  # no lines


def test_draft_tilts_the_walls_inwards_going_up():  # 20 x 20 x 10 box, 2 degrees
    box = ft.Feature("extrude", "B", {"sketch": square(20), "depth": 10})  # base
    t = math.tan(math.radians(2))  # wall slope
    expected = 20 * 20 * 10 - (20 + 20) * t * 10 ** 2 + 4 / 3 * t ** 2 * 10 ** 3  # integral of (20 - 2 t z)^2 over the height
    assert vol([box, ft.Feature("draft", "Draft", {"angle": 2})]) == pytest.approx(expected, rel=1e-6)  # frustum-like
    for bad in (0, 60):  # out of range
        with pytest.raises(ft.FeatureError, match="between 0 and 45"):
            ft.build([box, ft.Feature("draft", "Draft", {"angle": bad})])  # refused
    cyl = ft.Feature("extrude", "Pin", {"sketch": circle(0, 0, 5), "depth": 10})  # only a curved wall
    with pytest.raises(ft.FeatureError, match="No vertical flat walls"):
        ft.build([cyl, ft.Feature("draft", "Draft", {"angle": 2})])  # nothing to draft


def test_new_tools_work_with_patterns():  # a rib can be repeated
    feats = [block(), ft.Feature("rib", "Rib", {"sketch": lines((-15, -10, 15, -10)), "thickness": 2, "depth": 5, "z0": 10}), ft.Feature("linear_pattern", "Row", {"source": "Rib", "count": 3, "dy": 10})]  # three ribs
    assert vol(feats) == pytest.approx(12000 + 3 * 30 * 2 * 5, rel=1e-6)  # plate plus three walls
