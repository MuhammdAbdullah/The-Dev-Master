"""Assembly mate solver, joints, sub-assemblies, patterns, mirror, replace, explode and cache (OpenCASCADE). Every number is checked by hand."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import assembly as asm  # data model
from axiom.engines import assembly_math as m3  # maths
from axiom.engines import assembly_mates as am  # solver
from axiom.engines import assembly_structure as ast  # sub-assemblies, patterns
from axiom.engines import assembly_view as av  # explode and cache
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


def bb(a, local, name):  # bounding box of a placed component
    return ft.bbox(asm.place(local[name], a.find(name)))  # extent


def rule_mate(kind, a, b, ra, rb, **kw):  # a mate between two rule references
    return asm.Mate(kind, a, b, ref_a=am.rule_ref(ra) if isinstance(ra, str) else ra, ref_b=am.rule_ref(rb) if isinstance(rb, str) else rb, **kw)  # mate


def plates(extra=None):  # a 40 x 30 x 10 plate A (held) and a 10 x 10 x 5 block B far away
    comps = [asm.Component("A", "part"), asm.Component("B", "part", 5, 5, 50)]  # components
    local = {"A": box(40, 30, 10), "B": box(10, 10, 5)}  # shapes
    return asm.Assembly(comps, list(extra or [])), local  # assembly


# ---- maths --------------------------------------------------------------------------------
def test_euler_roundtrip_and_rotation_conventions():
    for e in ((10, 20, 30), (-45, 60, 170), (90, 0, 0), (0, 0, -90), (33, -80, 5)):  # angles in degrees
        back = m3.mat_to_euler(m3.euler_to_mat(*e))  # there and back
        assert back == pytest.approx(e, abs=1e-7)  # identical
    r = m3.euler_to_mat(0, 0, 90)  # quarter turn about z
    assert m3.matvec(r, (1, 0, 0)) == pytest.approx((0, 1, 0), abs=1e-12)  # x goes to y
    assert m3.mat_to_euler(m3.euler_to_mat(0, 90, 0))[1] == pytest.approx(90.0)  # gimbal case keeps the pitch


def test_least_squares_solves_a_known_system():  # x + y = 3, x - y = 1 -> (2, 1)
    x, r, _ = m3.least_squares(lambda v: [v[0] + v[1] - 3, v[0] - v[1] - 1], [0.0, 0.0])  # solve
    assert x == pytest.approx([2.0, 1.0], abs=1e-8) and max(abs(v) for v in r) < 1e-8  # solved


# ---- face / plane mates ---------------------------------------------------------------------
def test_coincident_faces_put_b_on_a_and_leave_three_degrees_of_freedom():
    m = rule_mate("coincident", "A", "B", "top", "bottom")  # B's bottom on A's top
    a, local = plates([m])  # assembly
    rep = asm.solve(a, local)  # solve
    x0, y0, z0, x1, y1, z1 = bb(a, local, "B")  # block extent
    assert (round(z0, 6), round(z1, 6)) == (10.0, 15.0)  # on the 10 mm plate
    assert (round(x0, 6), round(y0, 6)) == (5.0, 5.0)  # slides freely: stays where it was
    assert rep.dof == 3 and rep.moving == ["B"]  # slide x, slide y, turn about z
    assert asm.interference(asm.placed_shapes(a, local)) == []  # touching only


def test_gap_value_and_flipped_start():
    m = rule_mate("coincident", "A", "B", "top", "bottom", value=2.0)  # 2 mm gap
    a, local = plates([m])  # assembly
    a.find("B").rx = 180.0  # upside down: its "bottom" faces up, the solver must turn it over
    a.find("B").y = 15.0  # keep the turned block over the plate (the half turn about x maps y to -y)
    asm.solve(a, local)  # solve
    d = am.resolve_ref(am.rule_ref("bottom"), local["B"])  # B's bottom in its own frame
    pw = m3.add(m3.matvec(am.pose_of(a.find("B"))[0], d.p), am.pose_of(a.find("B"))[1])  # world point
    nw = m3.matvec(am.pose_of(a.find("B"))[0], d.d)  # world normal
    assert pw[2] == pytest.approx(12.0, abs=1e-6)  # 10 mm plate + 2 mm gap
    assert nw == pytest.approx((0, 0, -1), abs=1e-6)  # bottom faces down again


def test_concentric_with_picked_cylinder_faces():
    a = asm.Assembly([asm.Component("Hub", "part"), asm.Component("Pin", "part", 30, 5, 3)])  # hub r 10, pin r 4
    local = {"Hub": cyl(10, 20), "Pin": cyl(4, 30)}  # shapes
    ta, tb = am.topology_of(local["Hub"]), am.topology_of(local["Pin"])  # numbering
    fa = next(f.index for f in ta.faces if f.type == "cylinder")  # hub wall
    fb = next(f.index for f in tb.faces if f.type == "cylinder")  # pin wall
    a.mates.append(asm.Mate("concentric", "Hub", "Pin", ref_a=am.pick_ref(ta, "face", fa), ref_b=am.pick_ref(tb, "face", fb)))  # concentric
    rep = asm.solve(a, local)  # solve
    pin = a.find("Pin")  # moved component
    assert (round(pin.x, 6), round(pin.y, 6)) == (0.0, 0.0)  # on the hub axis
    assert pin.z == pytest.approx(3.0, abs=1e-6)  # slides along the axis: unchanged
    assert rep.dof == 2  # slide and spin
    a.mates.append(rule_mate("coincident", "Hub", "Pin", "top", "bottom"))  # and rest on the hub top
    rep = asm.solve(a, local)  # solve again
    assert a.find("Pin").z == pytest.approx(20.0, abs=1e-6) and rep.dof == 1  # on top, only the spin is left


def test_concentric_of_circular_edges():
    a = asm.Assembly([asm.Component("Hub", "part"), asm.Component("Pin", "part", 7, -2, 0)])  # same parts
    local = {"Hub": cyl(10, 20), "Pin": cyl(4, 30)}  # shapes
    ta, tb = am.topology_of(local["Hub"]), am.topology_of(local["Pin"])  # numbering
    ea = next(e.index for e in ta.edges if e.type == "circle")  # a circle on the hub
    eb = next(e.index for e in tb.edges if e.type == "circle")  # a circle on the pin
    a.mates.append(asm.Mate("concentric", "Hub", "Pin", ref_a=am.pick_ref(ta, "edge", ea), ref_b=am.pick_ref(tb, "edge", eb)))  # circles
    asm.solve(a, local)  # solve
    assert (round(a.find("Pin").x, 6), round(a.find("Pin").y, 6)) == (0.0, 0.0)  # centres on the same axis


def test_parallel_perpendicular_angle():
    top = am.rule_ref("top")  # reference
    a, local = plates([asm.Mate("angle", "A", "B", ref_a=top, ref_b=top, value=60.0)])  # normals at 60 degrees
    asm.solve(a, local)  # solve
    n = m3.matvec(am.pose_of(a.find("B"))[0], (0, 0, 1))  # B's top normal in the world
    assert math.degrees(math.acos(n[2])) == pytest.approx(60.0, abs=1e-6)  # 60 degrees from A's
    a, local = plates([asm.Mate("perpendicular", "A", "B", ref_a=top, ref_b=top)])  # right angles
    a.find("B").rx = 20.0  # start tilted
    asm.solve(a, local)  # solve
    n = m3.matvec(am.pose_of(a.find("B"))[0], (0, 0, 1))  # normal
    assert n[2] == pytest.approx(0.0, abs=1e-7)  # horizontal normal = a right angle
    a, local = plates([asm.Mate("parallel", "A", "B", ref_a=top, ref_b=top)])  # parallel
    a.find("B").rx, a.find("B").ry = 25.0, -15.0  # start tilted
    asm.solve(a, local)  # solve
    n = m3.matvec(am.pose_of(a.find("B"))[0], (0, 0, 1))  # normal
    assert abs(n[2]) == pytest.approx(1.0, abs=1e-8)  # parallel (either sense)


def test_distance_between_centres():
    c = am.rule_ref("centre")  # centre of the box
    a, local = plates([asm.Mate("distance", "A", "B", ref_a=c, ref_b=c, value=50.0)])  # 50 mm apart
    asm.solve(a, local)  # solve
    pa = (20.0, 15.0, 5.0)  # A's centre
    pb = m3.add(m3.matvec(am.pose_of(a.find("B"))[0], (5, 5, 2.5)), am.pose_of(a.find("B"))[1])  # B's centre
    assert m3.norm(m3.sub(pb, pa)) == pytest.approx(50.0, abs=1e-6)  # as asked


def test_lock_keeps_the_relative_pose_while_the_other_mate_moves_the_pair():
    comps = [asm.Component("A", "part"), asm.Component("B", "part", 0, 0, 50), asm.Component("C", "part", 20, 0, 50)]  # C is 20 mm beside B
    local = {"A": box(40, 30, 10), "B": box(10, 10, 5), "C": box(10, 10, 5)}  # shapes
    mates = [rule_mate("coincident", "A", "B", "top", "bottom"), asm.Mate("lock", "B", "C")]  # B on A, C locked to B
    a = asm.Assembly(comps, mates)  # assembly
    asm.solve(a, local)  # solve
    assert a.find("B").z == pytest.approx(10.0, abs=1e-6)  # B on the plate
    assert (a.find("C").x, a.find("C").z) == pytest.approx((20.0, 10.0), abs=1e-6)  # C followed B down and kept 20 mm beside it


# ---- over- and under-defined ------------------------------------------------------------------
def test_conflicting_mates_are_named():
    a, local = plates([rule_mate("coincident", "A", "B", "top", "bottom", value=0.0), rule_mate("coincident", "A", "B", "top", "bottom", value=5.0)])  # 0 mm and 5 mm gap
    with pytest.raises(FeatureError) as exc:  # cannot both hold
        asm.solve(a, local)  # solve
    msg = str(exc.value)  # text
    assert "Conflicting mates" in msg and "mate 2" in msg and "mate 1" in msg and "coincident: B to A" in msg  # names both


def test_redundant_mate_is_reported_not_rejected():
    a, local = plates([rule_mate("coincident", "A", "B", "top", "bottom"), rule_mate("coincident", "A", "B", "top", "bottom")])  # twice the same
    rep = asm.solve(a, local)  # solve
    assert len(rep.redundant) == 1 and "mate 2" in rep.redundant[0]  # the second adds nothing
    assert rep.dof == 3  # same freedom as with one


def test_loop_of_mates_is_counted_and_consistent():
    comps = [asm.Component("A", "part"), asm.Component("B", "part", 5, 5, 50), asm.Component("C", "part", 25, 5, 70)]  # two blocks
    local = {"A": box(40, 30, 10), "B": box(10, 10, 5), "C": box(10, 10, 5)}  # shapes
    mates = [rule_mate("coincident", "A", "B", "top", "bottom"), rule_mate("coincident", "A", "C", "top", "bottom"), rule_mate("coincident", "B", "C", "bottom", "bottom", flip=True)]  # C's bottom level with B's (same height) closes the loop
    a = asm.Assembly(comps, mates)  # assembly
    rep = asm.solve(a, local)  # solve
    assert rep.loops == 1 and a.find("B").z == pytest.approx(10.0) and a.find("C").z == pytest.approx(10.0)  # consistent loop
    a.mates[2].value = 3.0  # but 3 mm apart cannot hold: both sit on the plate
    with pytest.raises(FeatureError, match="Conflicting mates"):
        asm.solve(a, local)  # loop does not close


def test_errors_are_clear():
    a, local = plates([asm.Mate("concentric", "A", "B", ref_a=am.rule_ref("top"), ref_b=am.rule_ref("bottom"))])  # planes are not axes
    with pytest.raises(FeatureError, match="Concentric needs"):
        asm.solve(a, local)  # refused
    a, local = plates([asm.Mate("coincident", "A", "B")])  # nothing picked
    with pytest.raises(FeatureError, match="needs a picked face"):
        asm.solve(a, local)  # refused
    with pytest.raises(FeatureError, match="Unknown reference rule"):
        am.rule_ref("nowhere")  # refused


# ---- joints, limits, links, motion ---------------------------------------------------------------
def hinge_setup():  # an arm 50 x 10 x 5 turning about a z axis through the origin
    a = asm.Assembly([asm.Component("Base", "part"), asm.Component("Arm", "part", -5, -5, 0)])  # arm axis at its local (5, 5)
    local = {"Base": box(10, 10, 2), "Arm": box(50, 10, 5)}  # shapes
    a.mates.append(asm.Mate("hinge", "Base", "Arm", ref_a=am.datum_ref("axis", (0, 0, 0), (0, 0, 1)), ref_b=am.datum_ref("axis", (5, 5, 0), (0, 0, 1)), name="H", lo=0.0, hi=120.0))  # hinge
    return a, local  # assembly


def test_hinge_turns_the_arm_by_the_value_and_respects_limits():
    a, local = hinge_setup()  # assembly
    asm.solve(a, local)  # at rest
    assert bb(a, local, "Arm") == pytest.approx((-5, -5, 0, 45, 5, 5), abs=1e-6)  # zero position: arm along +x
    used, clamped, _rep = am.drive(a, local, "H", 90.0)  # quarter turn
    assert used == 90.0 and not clamped  # reached
    assert bb(a, local, "Arm") == pytest.approx((-5, -5, 0, 5, 45, 5), abs=1e-5)  # x -5..45 turned onto y -5..45
    assert a.find("Arm").rz == pytest.approx(90.0, abs=1e-5)  # euler angle agrees
    used, clamped, _ = am.drive(a, local, "H", 150.0)  # beyond the 120 degree limit
    assert used == 120.0 and clamped and a.find("Arm").rz == pytest.approx(120.0, abs=1e-5)  # stopped at the limit
    used, clamped, _ = am.drive(a, local, "H", -30.0)  # below zero
    assert used == 0.0 and clamped and a.find("Arm").rz == pytest.approx(0.0, abs=1e-5)  # stopped at zero


def test_slider_travel_and_limits():
    a = asm.Assembly([asm.Component("Rail", "part"), asm.Component("Car", "part", 3, 4, 0)])  # car sits off the line
    local = {"Rail": box(100, 10, 2), "Car": box(10, 10, 5)}  # shapes
    ax = am.datum_ref("axis", (0, 0, 0), (1, 0, 0))  # both slide along x
    a.mates.append(asm.Mate("slider", "Rail", "Car", ref_a=ax, ref_b=ax, name="S", lo=0.0, hi=40.0))  # slider
    asm.solve(a, local)  # pull onto the line
    assert (a.find("Car").y, a.find("Car").z) == pytest.approx((0.0, 0.0), abs=1e-6) and a.find("Car").x == pytest.approx(3.0)  # axis found, travel unchanged
    used, clamped, rep = am.drive(a, local, "S", 25.0)  # 25 mm
    assert used == 25.0 and not clamped and a.find("Car").x == pytest.approx(28.0, abs=1e-6)  # 3 + 25
    assert rep.dof == 0  # fully defined at a value
    used, clamped, _ = am.drive(a, local, "S", 100.0)  # past the end
    assert used == 40.0 and clamped and a.find("Car").x == pytest.approx(43.0, abs=1e-6)  # stops at 40 mm travel


def test_gear_ratio_is_driver_over_driven_and_negative_for_external_gears():
    assert am.gear_ratio(20, 40) == pytest.approx(-0.5)  # 20 teeth drives 40 teeth: half the angle, opposite way
    assert am.gear_ratio(40, 20, internal=True) == pytest.approx(2.0)  # internal: same way, double
    a = asm.Assembly([asm.Component("Frame", "part"), asm.Component("G1", "part", -5, -5, 0), asm.Component("G2", "part", 25, -5, 0)])  # two shafts 30 mm apart
    local = {"Frame": box(10, 10, 2), "G1": box(10, 10, 5), "G2": box(10, 10, 5)}  # shapes
    a.mates += [asm.Mate("hinge", "Frame", "G1", ref_a=am.datum_ref("axis", (0, 0, 0)), ref_b=am.datum_ref("axis", (5, 5, 0)), name="J1"),  # driver shaft
                asm.Mate("hinge", "Frame", "G2", ref_a=am.datum_ref("axis", (30, 0, 0)), ref_b=am.datum_ref("axis", (5, 5, 0)), name="J2"),  # driven shaft
                asm.Mate("gear", "Frame", "G1", link_a="J1", link_b="J2", ratio=am.gear_ratio(20, 40))]  # 20:40
    asm.solve(a, local)  # rest
    am.drive(a, local, "J1", 90.0)  # turn the driver a quarter turn
    assert am.joint(a, "J2").value == pytest.approx(-45.0)  # driven turns -45
    assert a.find("G1").rz == pytest.approx(90.0, abs=1e-5) and a.find("G2").rz == pytest.approx(-45.0, abs=1e-5)  # both bodies


def test_rack_and_pinion_travel_is_radius_times_angle():
    a = asm.Assembly([asm.Component("Frame", "part"), asm.Component("Pinion", "part", -5, -5, 0), asm.Component("Rack", "part", 0, 14, 0)])  # pinion on z, rack along x
    local = {"Frame": box(10, 10, 2), "Pinion": box(10, 10, 5), "Rack": box(100, 4, 4)}  # shapes
    a.mates += [asm.Mate("hinge", "Frame", "Pinion", ref_a=am.datum_ref("axis", (0, 0, 0)), ref_b=am.datum_ref("axis", (5, 5, 0)), name="P"),  # pinion
                asm.Mate("slider", "Frame", "Rack", ref_a=am.datum_ref("axis", (0, 14, 0), (1, 0, 0)), ref_b=am.datum_ref("axis", (0, 14, 0), (1, 0, 0)), name="R"),  # rack
                asm.Mate("rack_pinion", "Frame", "Rack", link_a="P", link_b="R", ratio=am.rack_ratio(10.0))]  # pitch radius 10 mm
    asm.solve(a, local)  # rest
    am.drive(a, local, "P", 90.0)  # quarter turn
    assert am.joint(a, "R").value == pytest.approx(10.0 * math.pi / 2, abs=1e-9)  # r * theta = 15.708 mm
    assert a.find("Rack").x == pytest.approx(15.70796, abs=1e-4)  # the rack moved that far
    used, clamped = am.set_joint(a, "R", 5.0)  # driving the rack back drives the pinion
    assert am.joint(a, "P").value == pytest.approx(5.0 / (10.0 * math.pi / 180.0), abs=1e-9)  # 28.648 degrees


def test_linked_limits_stop_the_driver():  # a limit on the driven joint limits the driver through the ratio
    a = asm.Assembly([asm.Component("Frame", "part"), asm.Component("G1", "part", -5, -5, 0), asm.Component("G2", "part", 25, -5, 0)])  # two shafts
    local = {"Frame": box(10, 10, 2), "G1": box(10, 10, 5), "G2": box(10, 10, 5)}  # shapes
    a.mates += [asm.Mate("hinge", "Frame", "G1", ref_a=am.datum_ref("axis", (0, 0, 0)), ref_b=am.datum_ref("axis", (5, 5, 0)), name="J1"),  # driver
                asm.Mate("hinge", "Frame", "G2", ref_a=am.datum_ref("axis", (30, 0, 0)), ref_b=am.datum_ref("axis", (5, 5, 0)), name="J2", lo=-30.0, hi=0.0),  # driven, may turn 0 to -30
                asm.Mate("gear", "Frame", "G1", link_a="J1", link_b="J2", ratio=-0.5)]  # half, opposite
    asm.solve(a, local)  # rest
    used, clamped, _ = am.drive(a, local, "J1", 90.0)  # wants 90, but J2 would be -45
    assert clamped and used == pytest.approx(60.0) and am.joint(a, "J2").value == pytest.approx(-30.0)  # driver stops at 60 = 30 / 0.5
    used, clamped, _ = am.drive(a, local, "J1", -20.0)  # backwards: J2 would become +10
    assert clamped and used == pytest.approx(0.0)  # stops at zero


def test_sweep_finds_the_first_collision_at_the_sampled_step():
    a, local = hinge_setup()  # arm along +x from the axis (x -5..45, y -5..5)
    a.components.append(asm.Component("Post", "part", 20, 20, 0))  # obstacle x 20..30, y 20..30
    local["Post"] = box(10, 10, 5)  # shape
    a.find("Post").fixed = True  # stays
    a.find("Base").fixed = True  # stays
    a.mates[0].lo, a.mates[0].hi = 0.0, 180.0  # wide limits
    res = am.sweep(a, local, "H", 0.0, 90.0, steps=9, ignore={("Base", "Arm")})  # 10 degree stops
    first_contact = math.degrees(math.atan2(20, 30) - math.asin(5 / math.hypot(20, 30)))  # hand calculation: corner (30, 20) meets the arm edge at 25.7 degrees
    assert 20.0 < first_contact < 30.0 and first_contact == pytest.approx(25.72, abs=0.05)  # between two stops
    assert res.first_collision == 30.0  # first sampled stop past it
    assert [s.value for s in res.samples if s.value < 30 and not s.overlaps][-1] == 20.0  # 20 degrees is clear
    assert a.find("Arm").rz == pytest.approx(0.0, abs=1e-6)  # the sweep puts the assembly back


# ---- structure ---------------------------------------------------------------------------------
def test_linear_and_circular_patterns_and_save_load(tmp_path):
    a = asm.Assembly([asm.Component("Peg", "part", 10, 0, 0)])  # seed 10 mm from the axis
    local = {"Peg": box(2, 2, 5)}  # shape
    ast.add_linear_pattern(a, "Peg", 4, 15.0, 0.0, 0.0, name="Row")  # 4 pegs 15 mm apart
    assert [round(c.x, 6) for c in a.components] == [10.0, 25.0, 40.0, 55.0]  # 10 + 15 i
    b = asm.Assembly([asm.Component("Peg", "part", 10, 0, 0)])  # fresh
    ast.add_circular_pattern(b, "Peg", 4, name="Ring")  # 4 pegs round z
    got = [(round(c.x, 6) + 0.0, round(c.y, 6) + 0.0, round(c.rz, 6) + 0.0) for c in b.components]  # poses
    assert got == [(10.0, 0.0, 0.0), (0.0, 10.0, 90.0), (-10.0, 0.0, 180.0), (0.0, -10.0, -90.0)]  # quarter turns (270 is written as -90)
    b.patterns[0].count = 3  # three instead
    asm.solve(b, {"Peg": local["Peg"]})  # patterns follow in solve
    assert len(b.components) == 3 and round(b.components[1].rz, 6) == 120.0  # 360 / 3 = 120 degrees apart
    b.find("Peg").x = 20.0  # move the seed
    loc = {c.name: local["Peg"] for c in b.components}  # shapes
    asm.solve(b, loc)  # members follow
    assert round(b.components[1].x, 6) == round(20 * math.cos(math.radians(120)), 6)  # 20 cos 120 = -10
    asm.save_assembly(tmp_path / "a.json", b)  # save
    assert asm.load_assembly(tmp_path / "a.json") == b  # patterns survive the file
    ast.remove_pattern(b, "Ring")  # remove
    assert [c.name for c in b.components] == ["Peg"]  # only the seed is left


def test_mirror_component_reflects_geometry_and_keeps_volume():
    a = asm.Assembly([asm.Component("Leg", "part", 10, 0, 0)])  # box x 10..20 after placing
    local = {"Leg": box(10, 5, 30)}  # shape
    m = ast.mirror_component(a, "Leg", "yz", 0.0)  # mirror in the yz plane
    local[m.name] = local["Leg"]  # same part
    placed = asm.placed_shapes(a, local)  # both
    assert ft.bbox(placed[m.name]) == pytest.approx((-20, 0, 0, -10, 5, 30), abs=1e-6)  # x flipped
    assert ft.volume(placed[m.name]) == pytest.approx(10 * 5 * 30, rel=1e-9)  # same volume
    with pytest.raises(FeatureError, match="itself a mirror"):
        ast.mirror_component(a, m.name, "xy")  # mirror of a mirror refused


def test_replace_component_keeps_place_and_checks_picks():
    a, local = plates()  # plate A, block B
    tb = am.topology_of(local["B"])  # numbering
    bottom = next(f.index for f in tb.faces if f.normal == pytest.approx((0, 0, -1)))  # B's bottom face
    top_a = am.topology_of(local["A"])  # A numbering
    top = next(f.index for f in top_a.faces if f.normal == pytest.approx((0, 0, 1)))  # A's top
    a.mates.append(asm.Mate("coincident", "A", "B", ref_a=am.pick_ref(top_a, "face", top), ref_b=am.pick_ref(tb, "face", bottom)))  # picked faces
    asm.solve(a, local)  # B on A
    assert a.find("B").z == pytest.approx(10.0, abs=1e-6)  # placed
    problems = ast.replace_component(a, "B", "part2", box(10, 10, 8), local)  # a taller block, same footprint
    assert problems == []  # the picked bottom face is still there
    asm.solve(a, local)  # solve again
    assert a.find("B").source == "part2" and bb(a, local, "B")[5] == pytest.approx(18.0, abs=1e-6)  # 10 + 8
    problems = ast.replace_component(a, "B", "part3", cyl(5, 5), local)  # a cylinder: its flat bottom is round, centred elsewhere
    assert len(problems) <= 1  # either found (moved less than 30 %) or reported with the mate number
    side = next(f.index for f in tb.faces if f.normal == pytest.approx((1, 0, 0)))  # a side face of the old block
    a.mates[0].ref_b = am.pick_ref(tb, "face", side)  # now mated on a side face
    problems = ast.replace_component(a, "B", "part4", cyl(5, 5), local)  # a cylinder has no flat side
    assert problems and "mate 1" in problems[0]  # named


def test_sub_assembly_is_built_and_cycles_are_found(tmp_path):
    def path_of(rel):  # project folder
        return tmp_path / rel  # file
    sub = asm.Assembly([asm.Component("P", "box1"), asm.Component("Q", "box2", 20, 0, 0)])  # two boxes
    asm.save_assembly(path_of("cad/sub.json"), sub)  # file
    leaf = lambda src: {"box1": box(10, 10, 10), "box2": box(5, 5, 5)}[src]  # source loader
    shape = ast.build_local(ast.sub_key("cad/sub.json"), leaf, path_of)  # build
    assert ft.volume(shape) == pytest.approx(1000 + 125, rel=1e-9)  # both boxes
    assert ft.bbox(shape) == pytest.approx((0, 0, 0, 25, 10, 10), abs=1e-6)  # Q at x 20..25
    host = asm.Assembly([asm.Component("S1", ast.sub_key("cad/sub.json")), asm.Component("S2", ast.sub_key("cad/sub.json"), 100, 0, 0)])  # the sub used twice
    local = {c.name: ast.build_local(c.source, leaf, path_of) for c in host.components}  # build
    placed = asm.placed_shapes(host, local)  # place
    assert ft.bbox(placed["S2"])[0] == pytest.approx(100.0) and asm.interference(placed) == []  # moved as a whole
    # a cycle: sub -> mid -> sub
    asm.save_assembly(path_of("cad/mid.json"), asm.Assembly([asm.Component("M", ast.sub_key("cad/sub.json"))]))  # mid uses sub
    ast.check_insert("cad/assembly.json", "cad/mid.json", path_of)  # fine so far
    asm.save_assembly(path_of("cad/sub.json"), asm.Assembly([asm.Component("X", ast.sub_key("cad/mid.json"))]))  # now sub uses mid: loop
    with pytest.raises(FeatureError, match="Assembly cycle: cad/mid.json -> cad/sub.json -> cad/mid.json"):
        ast.dependencies("cad/mid.json", path_of)  # found
    with pytest.raises(FeatureError, match="Assembly cycle"):
        ast.build_local(ast.sub_key("cad/mid.json"), leaf, path_of)  # building refuses too
    with pytest.raises(FeatureError, match="cannot contain itself"):
        ast.check_insert("cad/mid.json", "cad/mid.json", path_of)  # self


def test_explode_steps_are_ordered_and_saved(tmp_path):
    a = asm.Assembly([asm.Component("Base", "part"), asm.Component("Lid", "part", 0, 0, 10), asm.Component("Knob", "part", 0, 0, 20)])  # three parts
    av.add_explode_step(a, "Lid off", ["Lid", "Knob"], (0, 0, 2), 30.0)  # direction is normalised: moves 30 mm up
    av.add_explode_step(a, "Knob out", ["Knob"], (1, 0, 0), 20.0)  # then 20 mm along x
    off = av.explode_offsets(a, 0.5)  # halfway through step 1
    assert off["Lid"] == pytest.approx((0, 0, 15)) and off["Knob"] == pytest.approx((0, 0, 15)) and off["Base"] == (0.0, 0.0, 0.0)  # half of 30
    off = av.explode_offsets(a, 1.5)  # step 1 done, step 2 half
    assert off["Knob"] == pytest.approx((10, 0, 30)) and off["Lid"] == pytest.approx((0, 0, 30))  # 30 up, 10 along x
    off = av.explode_offsets(a, 99)  # all done
    assert off["Knob"] == pytest.approx((20, 0, 30))  # full
    local = {"Base": box(10, 10, 5), "Lid": box(10, 10, 5), "Knob": box(2, 2, 2)}  # shapes
    moved = av.exploded_shapes(a, asm.placed_shapes(a, local), 1.0)  # one step in
    assert ft.bbox(moved["Lid"])[2] == pytest.approx(40.0)  # 10 + 30
    av.move_explode_step(a, 1, 0)  # reorder
    assert [s.name for s in a.explode_steps] == ["Knob out", "Lid off"]  # moved
    asm.save_assembly(tmp_path / "e.json", a)  # save
    assert asm.load_assembly(tmp_path / "e.json").explode_steps == a.explode_steps  # saved with the assembly
    with pytest.raises(FeatureError, match="not found"):
        av.add_explode_step(a, "bad", ["Nope"], (1, 0, 0), 5)  # unknown component
    with pytest.raises(FeatureError, match="direction"):
        av.add_explode_step(a, "bad", ["Lid"], (0, 0, 0), 5)  # no direction


def test_cache_rebuilds_only_changed_components_and_lightweight_uses_boxes():
    from axiom.engines import picking as pk  # real tessellation
    a = asm.Assembly([asm.Component("A", "part"), asm.Component("B", "part", 50, 0, 0), asm.Component("C", "part", 100, 0, 0)])  # three boxes
    local = {n: box(10, 10, 10) for n in "ABC"}  # separate shapes
    cache = av.ComponentCache()  # empty
    placed = cache.placed(a, local)  # first time
    for n, s in placed.items():  # mesh each
        cache.mesh(n, s, pk.tessellate)  # build
    assert (cache.stats.placed_rebuilt, cache.stats.meshes_built) == (3, 3)  # all new
    assert cache.stats.triangles == 3 * 12  # a box is 12 triangles
    a.find("B").x = 70.0  # only B moves
    placed = cache.placed(a, local)  # again
    for n, s in placed.items():  # mesh each
        cache.mesh(n, s, pk.tessellate)  # reuse or build
    assert (cache.stats.placed_rebuilt, cache.stats.placed_reused) == (1, 2)  # one rebuilt
    assert (cache.stats.meshes_built, cache.stats.meshes_reused) == (1, 2)  # one tessellated
    assert cache.stats.per_component["B"][2] == "built" and cache.stats.per_component["A"][2] == "reused"  # which
    tris = cache.mesh("C", placed["C"], pk.tessellate, lightweight=True)  # lightweight
    assert len(tris) == 12 and cache.stats.meshes_deferred == 1  # a bounding box, nothing tessellated
    assert "rebuilt" in cache.stats.text() and cache.stats.memory_mb == pytest.approx(cache.stats.triangles * 72 / 1e6)  # numbers shown
