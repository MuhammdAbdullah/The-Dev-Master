"""Assembly fixes (wave 3): alternate mate solutions, vertex and width mates, one solver pass for position mates, mirrored components in mates. Every number is hand-calculated."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import assembly as asm  # data model
from axiom.engines import assembly_alt as alt  # alternate solutions
from axiom.engines import assembly_mates as am  # solver
from axiom.engines import features as ft  # shapes
from axiom.engines.features import FeatureError  # errors
from axiom.engines.sketch import Sketch  # sketches


def box(w, d, h):  # box with its corner at the origin
    s = Sketch()  # sketch
    s.add("rect", 0, 0, w, d)  # outline
    return ft.build([ft.Feature("extrude", "Box", {"sketch": s.to_dict(), "depth": h})])  # solid


def cyl(r, h):  # cylinder on the z axis, base at z = 0
    s = Sketch()  # sketch
    s.add("circle", 0, 0, r)  # circle
    return ft.build([ft.Feature("extrude", "Cyl", {"sketch": s.to_dict(), "depth": h})])  # solid


def box_of(a, local, name):  # bounding box of a placed component
    return ft.bbox(asm.place(local[name], a.find(name)))  # extent


def rm(kind, a, b, ra, rb, **kw):  # a mate between two rule references
    return asm.Mate(kind, a, b, ref_a=am.rule_ref(ra), ref_b=am.rule_ref(rb), **kw)  # mate


# ---- 1: alternate solutions ------------------------------------------------------------------------
def face_setup(brx=0.0):  # plate A 40 x 30 x 10 held; block B 10 x 10 x 5 at (5, 5, 50); top of A mated to bottom of B
    a = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", 5, 5, 50, rx=brx)], [rm("coincident", "A", "B", "top", "bottom")])  # mate
    return a, {"A": box(40, 30, 10), "B": box(10, 10, 5)}  # assembly and shapes


def test_flipped_plane_mate_is_an_alternate_with_the_block_upside_down():
    a, local = face_setup()  # B's bottom face looks down, A's top looks up: face to face needs no turn
    alts = alt.alternates(a, local)  # search
    assert [x.label for x in alts][:2] == ["as set", "mate 1 flipped"]  # default first, then the flip
    d, f = alts[0], alts[1]  # the two answers
    assert d.translation_mm == pytest.approx(40.0, abs=1e-6) and d.rotation_deg == pytest.approx(0.0, abs=1e-6)  # B drops from z 50 to z 10: 40 mm, no turn
    assert d.poses["B"][:3] == pytest.approx((5.0, 5.0, 10.0), abs=1e-6)  # on top of A
    assert f.rotation_deg == pytest.approx(180.0, abs=1e-4) and f.movement > d.movement  # turned over: 180 degrees
    fa = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", *f.poses["B"])], [])  # B placed as the alternate says
    x0, y0, z0, x1, y1, z1 = box_of(fa, local, "B")  # where it is
    assert (z0, z1) == pytest.approx((5.0, 10.0), abs=1e-6)  # the block hangs below the plane z = 10, inside the plate (back to back with the same-facing normals)
    assert (x0, x1, y0, y1) == pytest.approx((5.0, 15.0, 5.0, 15.0), abs=1e-6)  # turned about its picked point: footprint unchanged
    assert [x.label for x in alts].count("as set") == 1 and len(alts) == 2  # nothing else


def test_solve_nearest_picks_the_flip_when_the_block_is_already_upside_down():
    a, local = face_setup(brx=180.0)  # B turned over: its bottom face already looks up, like A's top
    best, alts = alt.solve_nearest(a, local)  # lowest movement wins
    assert best.label == "mate 1 flipped" and a.mates[0].flip is True  # the flipped solution is nearest
    by = {x.label: x for x in alts}  # both
    assert by["as set"].rotation_deg == pytest.approx(180.0, abs=1e-4) and best.rotation_deg == pytest.approx(0.0, abs=1e-6)  # 180 degrees against none
    assert best.translation_mm == pytest.approx(40.0, abs=1e-6)  # z 50 -> 10
    z0, z1 = box_of(a, local, "B")[2], box_of(a, local, "B")[5]  # extent in z
    assert (z0, z1) == pytest.approx((5.0, 10.0), abs=1e-6)  # B's turned bottom face at z = 10, body below it


def axis_setup():  # fixed cylinder A (r 5, h 20, axis the z axis) and a cylinder B (r 3, h 10) 30 mm along x
    a = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", 30, 0, 0)], [rm("concentric", "A", "B", "axis_z", "axis_z")])  # concentric by rule
    return a, {"A": cyl(5, 20), "B": cyl(3, 10)}  # shapes


def test_reversed_concentric_is_an_alternate():
    a, local = axis_setup()  # axes start parallel
    alts = alt.alternates(a, local)  # search
    assert [x.label for x in alts] == ["as set", "mate 1 axes opposite"]  # same way first
    d, r = alts
    assert d.translation_mm == pytest.approx(30.0, abs=1e-6) and d.rotation_deg == pytest.approx(0.0, abs=1e-6)  # slides 30 mm onto the axis
    # reversed: B turns half a turn about a horizontal axis through the picked point (30, 0, 5), so its origin goes to (30, 0, 10), then slides 30 mm to x = 0
    assert r.poses["B"][:3] == pytest.approx((0.0, 0.0, 10.0), abs=1e-6)  # origin after turn and slide
    assert r.translation_mm == pytest.approx(math.hypot(30.0, 10.0), abs=1e-6) and r.rotation_deg == pytest.approx(180.0, abs=1e-4)  # sqrt(30^2 + 10^2) and 180 degrees
    ra = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", *r.poses["B"])], [])  # B as placed
    assert box_of(ra, local, "B") == pytest.approx((-3.0, -3.0, 0.0, 3.0, 3.0, 10.0), abs=1e-5)  # still on the axis, z 10 down to 0 (upside down)


def test_forced_sense_in_the_mate_is_obeyed_and_apply_makes_it_live():
    a, local = axis_setup()  # setup
    r = alt.alternates(a, local)[1]  # the reversed one
    alt.apply(a, r)  # make it live
    assert a.mates[0].sense == -1  # stored on the mate
    am.solve_all(a, local)  # a plain solve now keeps it reversed
    b = a.find("B")  # component
    d = m3_dir(b)  # its z axis in the world
    assert d == pytest.approx((0.0, 0.0, -1.0), abs=1e-6)  # pointing down


def m3_dir(c):  # world direction of a component's local z axis
    return am.m3.matvec(am.pose_of(c)[0], (0.0, 0.0, 1.0))  # rotated


# ---- 2: vertex, width ---------------------------------------------------------------------------------
def vertex_setup():  # plate A 40 x 30 x 10 held, block B 10 x 10 x 5 at (100, 100, 100)
    a = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", 100, 100, 100)], [])  # two parts
    return a, {"A": box(40, 30, 10), "B": box(10, 10, 5)}  # shapes


def test_vertex_to_vertex_mate_moves_the_block_onto_the_corner():
    a, local = vertex_setup()  # setup
    a.mates.append(asm.Mate("coincident", "A", "B", ref_a=am.vertex_ref(local["A"], (40, 30, 10)), ref_b=am.vertex_ref(local["B"], (0, 0, 0))))  # corner to corner
    rep = asm.solve(a, local)  # solve
    assert box_of(a, local, "B") == pytest.approx((40, 30, 10, 50, 40, 15), abs=1e-6)  # B's corner (0,0,0) sits at (40,30,10)
    assert rep.dof == 3 and a.find("B").rx == pytest.approx(0.0, abs=1e-9)  # only moved, three turns left free


def test_vertex_to_plane_and_vertex_to_axis():
    a, local = vertex_setup()  # setup
    a.mates.append(asm.Mate("coincident", "A", "B", ref_a=am.rule_ref("top"), ref_b=am.vertex_ref(local["B"], (10, 10, 5))))  # vertex on the top plane z = 10
    asm.solve(a, local)  # solve
    assert box_of(a, local, "B") == pytest.approx((100, 100, 5, 110, 110, 10), abs=1e-6)  # vertex z 5 + origin z -> 10 gives origin z = 5; x, y untouched
    b, local2 = vertex_setup()  # again
    local2["A"] = cyl(5, 20)  # a pin
    b.mates.append(asm.Mate("coincident", "A", "B", ref_a=am.rule_ref("axis_z"), ref_b=am.vertex_ref(local2["B"], (10, 10, 5))))  # vertex on the pin axis (x = y = 0)
    asm.solve(b, local2)  # solve
    assert box_of(b, local2, "B") == pytest.approx((-10, -10, 100, 0, 0, 105), abs=1e-6)  # vertex (10,10,5) at x = y = 0: origin (-10, -10), z unchanged


def test_vertex_pick_that_vanished_is_refused():
    a, local = vertex_setup()  # setup
    ref = am.vertex_ref(local["B"], (0, 0, 0))  # vertex at the origin
    local["B"] = box(30, 30, 5)  # the part changed: corners now at 0 and 30 (the old corner (0,0,0) still exists)
    am.resolve_ref(ref, local["B"])  # still found
    ref2 = {"kind": "vertex", "p": [7.0, 7.0, 7.0]}  # nothing near this
    with pytest.raises(FeatureError, match="no longer exists"):
        am.resolve_ref(ref2, local["B"])  # refused


def slot_setup(tab_lo, tab_hi, value=0.0):  # slot walls at x = 15 and x = 25 on A (datum planes), tab faces at local x = tab_lo, tab_hi on B (10 x 10 x 5) at (100, 0, 0)
    a = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", 100, 0, 0)], [])  # components
    local = {"A": box(40, 30, 10), "B": box(10, 10, 5)}  # shapes
    d = am.datum_ref  # shorthand
    a.mates.append(asm.Mate("width", "A", "B", ref_a=d("plane", (15, 0, 0), (1, 0, 0)), ref_a2=d("plane", (25, 0, 0), (1, 0, 0)), ref_b=d("plane", (tab_lo, 0, 0), (1, 0, 0)), ref_b2=d("plane", (tab_hi, 0, 0), (1, 0, 0)), value=value))  # slot and tab
    return a, local  # result


def test_width_mate_centres_the_tab_in_the_slot():
    a, local = slot_setup(2.0, 8.0)  # tab 6 wide in a slot 10 wide
    rep = asm.solve(a, local)  # solve
    # slot mid-plane x = 20; tab mid-plane is at local x = 5, so the origin goes to x = 15; the tab faces then sit at 17 and 23, 2 mm from each wall
    assert a.find("B").x == pytest.approx(15.0, abs=1e-6) and a.find("B").y == pytest.approx(0.0, abs=1e-9)  # centred, only x moves
    assert not rep.warnings  # it fits
    b, local = slot_setup(2.0, 8.0, value=1.0)  # offset 1 mm along +x
    asm.solve(b, local)  # solve
    assert b.find("B").x == pytest.approx(16.0, abs=1e-6)  # centre at 21


def test_width_mate_warns_when_the_tab_is_wider_than_the_slot():
    a, local = slot_setup(-1.0, 11.0)  # tab 12 wide, slot 10
    rep = asm.solve(a, local)  # solve
    assert any("wider than the slot" in w and "2.000 mm" in w for w in rep.warnings)  # 12 - 10 = 2
    assert a.find("B").x == pytest.approx(15.0, abs=1e-6)  # still centred: tab mid-plane local 5 -> x = 20
    c, local = slot_setup(2.0, 8.0)  # needs second faces
    c.mates[0].ref_b2 = None  # removed
    with pytest.raises(FeatureError, match="needs a picked"):
        asm.solve(c, local)  # refused


# ---- 3: one pass for position mates -------------------------------------------------------------------
def test_position_mate_listed_after_a_geometric_mate_no_longer_breaks_it():
    local = {"A": box(40, 30, 10), "B": box(40, 10, 5)}  # plate and a bar 40 x 10 x 5 lying along x
    a = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", 0, 0, 50)], [rm("parallel", "A", "B", "axis_z", "axis_x"), asm.Mate("rest_on", "A", "B")])  # stand the bar up (its long axis parallel to z), then rest it on the plate
    rep = asm.solve(a, local)  # one pass
    x0, y0, z0, x1, y1, z1 = box_of(a, local, "B")  # where the bar is
    # the bar stands on its 10 x 5 end: 40 mm tall, so z from 10 (top of the plate) to 50
    assert (z0, z1) == pytest.approx((10.0, 50.0), abs=1e-5)  # rests on the plate top
    assert (x1 - x0, y1 - y0) == pytest.approx((5.0, 10.0), abs=1e-3)  # upright footprint
    assert rep.max_error < 1e-6  # all mates satisfied together


def test_position_mate_conflicting_with_a_geometric_mate_is_named():
    local = {"A": box(40, 30, 10), "B": box(10, 10, 5)}  # shapes
    a = asm.Assembly([asm.Component("A", "part", fixed=True), asm.Component("B", "part", 0, 0, 50)], [rm("coincident", "A", "B", "top", "bottom", value=7.0), asm.Mate("rest_on", "A", "B")])  # 7 mm gap against touching
    with pytest.raises(FeatureError, match="Conflicting mates"):
        asm.solve(a, local)  # cannot both hold


# ---- 4: mirrored components in mates ---------------------------------------------------------------------------
def mirror_setup():  # seed P (10 x 10 x 5) at (100, 0, 20) mirrored in the yz plane at x = 0; a free block B above
    a = asm.Assembly([asm.Component("Base", "part", fixed=True), asm.Component("P", "part", 100, 0, 20), asm.Component("B", "part", 0, 0, 50)], [])  # components
    local = {"Base": box(10, 10, 2), "P": box(10, 10, 5), "B": box(10, 10, 5)}  # shapes (the mirror has none of its own)
    import axiom.engines.assembly_structure as ast  # structure
    ast.mirror_component(a, "P", "yz", 0.0)  # P-mirror-1
    return a, local  # result


def test_a_mirrored_component_can_be_mated_and_stays_put():
    a, local = mirror_setup()  # setup
    a.mates.append(asm.Mate("coincident", "P-mirror-1", "B", ref_a=am.rule_ref("centre"), ref_b=am.rule_ref("centre")))  # centre to centre
    asm.solve(a, local)  # solve
    # the seed's centre is (105, 5, 22.5); the yz mirror at x = 0 sends x to -x: (-105, 5, 22.5). B (10 x 10 x 5) centred there: x -110..-100, y 0..10, z 20..25
    assert box_of(a, local, "B") == pytest.approx((-110, 0, 20, -100, 10, 25), abs=1e-6)  # B went to the mirror image
    mirror_box = ft.bbox(asm.placed_shapes(a, local)["P-mirror-1"])  # the mirror image itself
    assert mirror_box == pytest.approx((-110, 0, 20, -100, 10, 25), abs=1e-6)  # unmoved and coincident with B
    assert (a.find("P").x, a.find("P").z) == (100.0, 20.0)  # the seed did not move either


def test_face_mate_on_a_mirrored_component_keeps_orientation():
    a, local = mirror_setup()  # setup
    a.mates.append(rm("coincident", "P-mirror-1", "B", "top", "bottom"))  # B sits on the top of the mirrored block
    asm.solve(a, local)  # solve
    b = box_of(a, local, "B")  # where it is
    assert (b[2], b[5]) == pytest.approx((25.0, 30.0), abs=1e-6)  # top of the mirror at z = 20 + 5
    assert a.find("B").rx == pytest.approx(0.0, abs=1e-6) and a.find("B").ry == pytest.approx(0.0, abs=1e-6)  # not turned
    assert a.find("B").x == pytest.approx(0.0, abs=1e-9)  # only z moved (the in-plane position is free)


def test_seed_moved_by_a_mate_carries_its_mirror():
    a, local = mirror_setup()  # setup
    a.mates.append(rm("coincident", "Base", "P", "top", "bottom"))  # seed onto the base: z = 2 (base top)
    a.mates.append(rm("coincident", "P-mirror-1", "B", "top", "bottom"))  # B on the mirror image
    asm.solve(a, local)  # solve
    assert a.find("P").z == pytest.approx(2.0, abs=1e-6)  # seed at the base top
    b = box_of(a, local, "B")  # B
    assert (b[2], b[5]) == pytest.approx((7.0, 12.0), abs=1e-6)  # the mirror followed the seed down: top at 2 + 5 = 7


# ---- 6: continuous collision along the path --------------------------------------------------------------------
def hinge_with_post(px, py, pw, pd):  # arm 50 x 10 x 5 turning about the z axis through the origin (x -5..45, y -5..5 at 0 degrees) and a fixed post pw x pd x 5 at (px, py)
    a = asm.Assembly([asm.Component("Base", "part", fixed=True), asm.Component("Arm", "part", -5, -5, 0), asm.Component("Post", "part", px, py, 0, fixed=True)])  # components
    local = {"Base": box(10, 10, 2), "Arm": box(50, 10, 5), "Post": box(pw, pd, 5)}  # shapes
    a.mates.append(asm.Mate("hinge", "Base", "Arm", ref_a=am.datum_ref("axis", (0, 0, 0), (0, 0, 1)), ref_b=am.datum_ref("axis", (5, 5, 0), (0, 0, 1)), name="H", lo=0.0, hi=180.0))  # hinge
    return a, local  # result


def test_path_sweep_finds_the_25_72_degree_contact_to_a_tenth_of_a_degree():
    from axiom.engines import assembly_sweep as sw  # sweep
    a, local = hinge_with_post(20, 20, 10, 10)  # post x 20..30, y 20..30: its corner (30, 20) meets the arm's upper edge y' = 5
    r = sw.sweep_path(a, local, "H", 0.0, 90.0, coarse_steps=9, ignore={("Base", "Arm")})  # 10 degree stops
    hand = math.degrees(math.atan2(20, 30) - math.asin(5 / math.hypot(20, 30)))  # atan2(20,30) - asin(5/sqrt(30^2+20^2)) = 33.690 - 7.970 = 25.72 degrees
    assert hand == pytest.approx(25.72, abs=0.01)  # the previous agent's number
    assert r.bracket[1] - r.bracket[0] <= 0.1 + 1e-9  # bracket no wider than 0.1 degree
    assert r.first_contact == pytest.approx(hand, abs=0.1)  # within a tenth of a degree
    assert r.bracket[0] < hand < r.bracket[1] + 0.05  # the true contact is inside (the overlap threshold adds a hair)
    assert ("Arm", "Post") in r.pairs  # who touches
    assert a.find("Arm").rz == pytest.approx(0.0, abs=1e-6)  # restored


def test_path_sweep_catches_a_thin_post_that_stops_miss():
    from axiom.engines import assembly_sweep as sw  # sweep
    a, local = hinge_with_post(14, 27, 1, 1)  # a 1 x 1 post at (14..15, 27..28): the arm covers it only from 51.6 to about 72 degrees
    old = am.sweep(a, local, "H", 0.0, 90.0, steps=2, ignore={("Base", "Arm")})  # stops at 0, 45 and 90 degrees: all clear
    assert old.first_collision is None  # the old sweep sees nothing
    r = sw.sweep_path(a, local, "H", 0.0, 90.0, coarse_steps=2, ignore={("Base", "Arm")})  # same 45 degree stops, adaptive inside
    # corner (15, 27) is the first to reach the arm edge: 15 cos t ... y' = -15 sin t + 27 cos t = 5 -> t + atan2(15, 27) = acos(5 / sqrt(15^2 + 27^2))
    hand = math.degrees(math.acos(5 / math.hypot(15, 27)) - math.atan2(15, 27))  # 80.68 - 29.05 = 51.63
    assert hand == pytest.approx(51.63, abs=0.01)  # hand value
    assert r.first_contact == pytest.approx(hand, abs=0.15)  # found between the stops
    assert r.exact_checks < 60 and r.intervals_skipped >= 1  # boxes cleared part of the path


def test_path_sweep_reports_a_clear_path():
    from axiom.engines import assembly_sweep as sw  # sweep
    a, local = hinge_with_post(100, 100, 10, 10)  # far away
    r = sw.sweep_path(a, local, "H", 0.0, 90.0, coarse_steps=9, ignore={("Base", "Arm")})  # sweep
    assert r.first_contact is None and r.exact_checks <= 1 and r.intervals_skipped == 9  # boxes clear all 9 intervals; only the start is tested exactly


# ---- 5: BOM lists the parts of sub-assemblies -----------------------------------------------------------------------
def test_bom_lists_sub_assembly_parts_indented_with_multiplied_quantities(tmp_path):
    from axiom.engines import drawing_bom as db  # BOM
    gearbox = asm.Assembly([asm.Component("Case-1", "cad/case.step"), asm.Component("Shaft-1", "cad/shaft.step"), asm.Component("Shaft-2", "cad/shaft.step"), asm.Component("Screw-1", "fastener:screw:M4:12"), asm.Component("Screw-2", "fastener:screw:M4:12")])  # 1 case, 2 shafts, 2 screws
    top = [asm.Component("Frame-1", "cad/frame.step"), asm.Component("Gearbox-1", "assembly:cad/gearbox.asm.json"), asm.Component("Gearbox-2", "assembly:cad/gearbox.asm.json"), asm.Component("Screw-9", "fastener:screw:M4:12")]  # a frame, two gearboxes, one loose screw
    rows = db.assembly_bom(top, lambda rel: gearbox if rel == "cad/gearbox.asm.json" else None)  # with sub-assembly parts
    table = [(r.level, r.designation.split(" (")[0] if r.kind == "assembly" else r.designation, r.quantity) for r in rows]  # compact view
    assert table[0] == (0, "frame", 1) and table[1] == (0, "gearbox", 2)  # frame, then the two gearboxes as one line
    inner = {d: (lvl, q) for lvl, d, q in table[2:5]}  # the three lines listed under the gearbox: case, shaft, screw
    assert inner["case"] == (1, 2) and inner["shaft"] == (1, 4)  # 1 case x 2 gearboxes = 2; 2 shafts x 2 = 4
    screws = [r for r in rows if r.kind == "fastener"]  # both screw lines
    assert sorted((r.level, r.quantity) for r in screws) == [(0, 1), (1, 4)]  # 2 x 2 = 4 inside, 1 loose
    assert [r.item for r in rows] == list(range(1, len(rows) + 1))  # numbered once, top to bottom
    csv = db.bom_csv(rows)  # text
    assert '"  case"' in csv and '"gearbox (sub-assembly)"' in csv  # indented in the CSV
    flat = db.assembly_bom(top)  # without a loader: old behaviour, the sub-assembly is one line
    assert [r.designation for r in flat if r.kind == "assembly"] == ["gearbox (sub-assembly)"] and len(flat) == 3
    gone = db.assembly_bom(top, lambda rel: None)  # missing file
    assert any("file missing" in r.designation for r in gone)  # said so
    loop = db.assembly_bom([asm.Component("G", "assembly:cad/gearbox.asm.json")], lambda rel: asm.Assembly([asm.Component("Inner", "assembly:cad/gearbox.asm.json")]))  # a file that contains itself
    assert any("cycle" in r.designation for r in loop)  # not expanded forever


# ---- 7: the Documents exploded drawing uses the saved explode steps ----------------------------------------------------
def test_exploded_items_follow_the_saved_steps():
    from axiom.engines import assembly_view as av  # explode
    a = asm.Assembly([asm.Component("A", "part"), asm.Component("B", "part", 20, 0, 0)])  # two identical blocks side by side
    local = {"A": box(10, 10, 5), "B": box(10, 10, 5)}  # shapes
    a.explode_steps = [asm.ExplodeStep("Lift", ["B"], (0, 0, 2), 30.0)]  # direction length is ignored: 30 mm along +z
    for progress, dz in ((0.0, 0.0), (0.5, 15.0), (1.0, 30.0), (4.0, 30.0)):  # half way, done, beyond the last step
        items = {i.name: i for i in av.exploded_items(a, local, progress)}  # boxes
        assert items["A"].pos == pytest.approx((5.0, 5.0, 2.5), abs=1e-6) and items["A"].size == pytest.approx((10, 10, 5), abs=1e-6)  # A never moves
        assert items["B"].pos == pytest.approx((25.0, 5.0, 2.5 + dz), abs=1e-6)  # B: centre (20 + 5, 5, 2.5) plus the step


def test_documents_exploded_drawing_uses_the_saved_steps(tmp_path):
    pytest.importorskip("PySide6")  # UI
    import shutil  # copy fixture
    from pathlib import Path  # paths
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.workspaces.documents import Workspace  # workspace
    from axiom.workspaces.registry import by_id  # specs
    from axiom.workspaces.templates import load_robot_buggy  # template
    from PySide6.QtWidgets import QApplication  # app
    app = QApplication.instance() or QApplication([])  # needed for widgets
    p = Project.create(tmp_path / "rb1", "RB-1")  # project
    load_robot_buggy(p)  # parts, robot
    a = asm.Assembly([asm.Component("Screw-1", "fastener:screw:M4:12"), asm.Component("Screw-2", "fastener:screw:M4:12", 20, 0, 0)])  # two screws
    a.explode_steps = [asm.ExplodeStep("Pull", ["Screw-2"], (0, 0, 1), 30.0)]  # one saved step
    asm.save_assembly(p.path("cad/assembly.json"), a)  # saved
    ws = Workspace(by_id("docs"), AppContext(p, Settings(), ApiKeyStore(use_keyring=False)))  # workspace
    assert (ws.explode.minimum(), ws.explode.maximum()) == (0, 10) and ws.explode.value() == 10  # slider counts tenths of ONE step, fully exploded
    assert "Step 1.0 of 1" in ws.explode_label.text()  # says so
    full = ws._exploded_sheet()  # drawn from the steps
    texts = [e[3] for e in full.entities if e[0] == "text"]  # text entities (x, y, text, size)
    assert any("Saved explode steps of the CAD assembly: 1.0 of 1" in t for t in texts)  # the note
    assert any("Screw-2" in t for t in texts) and any("Screw-1" in t for t in texts)  # the parts list names the two components
    ws.explode.setValue(0)  # assembled
    flat = ws._exploded_sheet()  # again
    assert [e for e in flat.entities if e[0] == "line"] != [e for e in full.entities if e[0] == "line"]  # the drawing changed with the slider
    assert any("0.0 of 1" in e[3] for e in flat.entities if e[0] == "text")  # and says where it is
    shutil.rmtree(p.path("cad"))  # no assembly any more
    ws.refresh()  # back to the plain factor
    assert (ws.explode.minimum(), ws.explode.maximum()) == (0, 30)  # old slider


# ---- 8: lightweight boxes and level of detail on 200 components ------------------------------------------------------------
def test_level_of_detail_rule_by_hand():
    from axiom.engines import assembly_view as av  # view
    boxes = {"near": (0, 0, 0, 10, 10, 10), "mid": (300, 0, 0, 310, 10, 10), "far": (1950, 0, 0, 1960, 10, 10)}  # three 10 mm cubes, diagonal 17.32 mm
    lv = av.lod_levels(boxes, (5.0, 5.0, 5.0))  # eye at the centre of the first cube
    # near: the eye is inside its sphere -> full. mid: centre 305 -> distance 300 - 8.66 = 291.3, ratio 17.32 / 291.3 = 0.0595 -> coarse (0.02 to 0.10).
    # far: centre 1955 -> distance 1950 - 8.66 = 1941.3, ratio 0.00892 < 0.02 -> box
    assert lv == {"near": "full", "mid": "coarse", "far": "box"}  # levels


def test_200_components_timing_full_vs_level_of_detail_vs_lightweight():
    import time  # clock
    from axiom.engines import assembly_view as av  # view
    from axiom.engines import picking as pk  # tessellation
    n = 200  # components
    shape = cyl(20, 40)  # one r 20 x 40 mm part (diagonal 89.4 mm), shared by all
    comps = [asm.Component(f"P{i}", "part", (i % 40) * 200.0, (i // 40) * 200.0, 0.0) for i in range(n)]  # 40 x 5 grid, 200 mm apart
    a = asm.Assembly(comps)  # assembly
    local = {c.name: shape for c in comps}  # the same part
    cache = av.ComponentCache()  # cache
    t0 = time.perf_counter()  # start
    placed = cache.placed(a, local)  # place all
    t_place = time.perf_counter() - t0  # seconds
    assert len(placed) == n and cache.stats.placed_rebuilt == n  # all placed
    def run(**kw):  # mesh everything once in a fresh cache, return (seconds, stats)
        c2 = av.ComponentCache()  # fresh
        c2.placed(a, local)  # shapes
        c2.begin_draw()  # counters
        t = time.perf_counter()  # start
        for name, shp in c2.placed(a, local).items():  # each
            kwargs = {k: (v[name] if isinstance(v, dict) else v) for k, v in kw.items()}  # per component settings
            c2.mesh(name, shp, pk.tessellate, size=lambda m: len(m.triangles), coarse=lambda sh: pk.tessellate(sh, av.coarse_deflection(sh)), **kwargs)  # mesh
        return time.perf_counter() - t, c2.stats  # result
    t_full, s_full = run()  # everything at full detail
    t_box, s_box = run(lightweight=True)  # everything lightweight
    eye = (0.0, 0.0, 100.0)  # camera near the first corner of the grid
    levels = av.lod_levels({nm: ft.bbox(s) for nm, s in placed.items()}, eye)  # by distance
    t_lod, s_lod = run(lod=levels)  # level of detail
    counts = {k: list(levels.values()).count(k) for k in ("full", "coarse", "box")}  # how many of each
    print(f"\n200 components: place {t_place * 1000:.0f} ms; full {t_full * 1000:.0f} ms / {s_full.triangles} triangles; "
          f"lightweight {t_box * 1000:.0f} ms / {s_box.triangles} triangles; level of detail {t_lod * 1000:.0f} ms / {s_lod.triangles} triangles {counts}")  # numbers shown in the test log
    assert s_box.triangles == 12 * n and s_box.meshes_deferred == n and s_box.meshes_built == 0  # a box is 12 triangles; nothing meshed
    assert all(v > 0 for v in counts.values())  # the grid reaches all three levels
    assert s_lod.meshes_built == counts["full"] + counts["coarse"] and s_lod.meshes_coarse == counts["coarse"] and s_lod.meshes_deferred == counts["box"]  # built where needed
    assert s_lod.triangles < s_full.triangles and s_box.triangles < s_lod.triangles  # fewer triangles at each step
    assert t_box < t_full and t_lod < t_full  # and less time (loose: only the order, the machine may be busy)
