"""Persistent topological names: picks survive upstream changes that move or split faces and edges (hand-checked volumes), and a deleted pick gives a clear error."""  # module purpose

import math  # hand calculations

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from axiom.engines import features as ftr  # features
from axiom.engines import picking as pk  # picking
from axiom.engines.sketch import Sketch  # sketches

QUARTER = 1.0 - math.pi / 4.0  # fillet removes (1 - pi/4) r^2 per unit length of a right-angle edge


def rect_feature(name, x0, y0, x1, y1, depth, z0=0.0, mode="add") -> ftr.Feature:  # one extrude of a rectangle
    s = Sketch("S")  # sketch
    s.add("rect", x0, y0, x1 - x0, y1 - y0)  # rectangle
    return ftr.Feature("extrude", name, {"sketch": s.to_dict(), "depth": depth, "z0": z0, "mode": mode})  # feature


def pick_edge(features, near, direction):  # descriptor (with name) of the edge whose centre is nearest to a point and that runs along an axis
    shape, names = ftr.build_tracked(features)  # tracked build
    topo = pk.Topology(shape, names)  # numbering and names
    cands = [e for e in topo.edges if e.direction and abs(abs(e.direction[direction]) - 1) < 1e-9]  # parallel to the axis
    best = min(cands, key=lambda e: sum((e.centre[i] - near[i]) ** 2 for i in range(3)))  # closest
    return topo.descriptor("edge", best.index)  # stored form


def fillet(desc, r) -> ftr.Feature:  # fillet of picked edges
    return ftr.Feature("fillet", "Fillet 1", {"edges": "picked", "picked": desc if isinstance(desc, list) else [desc], "size": r})  # feature


def test_descriptors_carry_names():  # every face and edge of a box has a name, all different
    shape, names = ftr.build_tracked([rect_feature("Extrude 1", 0, 0, 40, 20, 10)])  # box
    topo = pk.Topology(shape, names)  # numbering
    got = [topo.name_of("face", f.index) for f in topo.faces] + [topo.name_of("edge", e.index) for e in topo.edges]  # names
    assert all(got) and len(set(got)) == 18  # 6 faces and 12 edges
    assert "Extrude 1.o1.top" in got and "Extrude 1.o1.bottom" in got  # semantic cap names
    assert sum(1 for n in got if ".side" in n and not n.startswith("E(")) == 4  # four sides


def test_pick_follows_edge_that_moves_farther_than_position_matching_allows():  # width 40 -> 80 moves the edge by 40 mm, more than 30 % of the 49 mm diagonal
    base = [rect_feature("Extrude 1", 0, 0, 40, 20, 10)]  # 40 x 20 x 10
    desc = pick_edge(base, (40, 20, 5), 2)  # vertical edge at the far corner
    assert desc["c"] == pytest.approx([40, 20, 5])  # it is the right one
    wide = [rect_feature("Extrude 1", 0, 0, 80, 20, 10), fillet(desc, 2.0)]  # changed upstream dimension
    shape = ftr.build(wide)  # name finds it
    assert ftr.volume(shape) == pytest.approx(80 * 20 * 10 - QUARTER * 4.0 * 10, abs=1e-6)  # one filleted vertical edge, r = 2, length 10
    # the same pick without its name (older file) cannot be found by position: that is the old behaviour, reported as an error
    old = dict(desc)  # copy
    old.pop("name")  # as stored before names existed
    with pytest.raises(ftr.FeatureError, match="no longer exists|ambiguous"):  # 40 mm away
        ftr.build([rect_feature("Extrude 1", 0, 0, 80, 20, 10), fillet(old, 2.0)])  # fallback gives up honestly


def test_pick_survives_split_of_its_edge_by_an_upstream_slot():  # a slot across the top splits the picked 40 mm edge into 15 + 15 mm pieces
    base = [rect_feature("Extrude 1", 0, 0, 40, 20, 10)]  # block
    desc = pick_edge(base, (20, 0, 10), 0)  # top front edge along x
    slot = rect_feature("Slot", 15, -5, 25, 25, 4, z0=7.0, mode="cut")  # 10 wide, 3 deep, across the whole width
    feats = [base[0], slot, fillet(desc, 1.0)]  # slot inserted upstream of the fillet
    shape = ftr.build(feats)  # both pieces are found by the one name
    expected = 40 * 20 * 10 - 10 * 20 * 3 - QUARTER * 1.0 * (15 + 15)  # block - slot - fillet on 2 x 15 mm
    assert ftr.volume(shape) == pytest.approx(expected, abs=1e-6)  # hand calculation


def test_pick_survives_a_hole_through_the_face_next_to_it():  # an upstream hole splits no edge but renumbers many; the pick is still the same edge
    base = [rect_feature("Extrude 1", 0, 0, 40, 20, 10)]  # block
    desc = pick_edge(base, (40, 20, 5), 2)  # far vertical edge
    hole = ftr.Feature("hole", "Hole 1", {"x": 10, "y": 10, "d": 4, "depth": 6})  # plain blind hole from the top, renumbers faces and edges
    shape = ftr.build([base[0], hole, fillet(desc, 2.0)])  # fillet after the hole
    expected = 40 * 20 * 10 - math.pi * 2 ** 2 * 6 - QUARTER * 4.0 * 10  # block - hole - fillet
    assert ftr.volume(shape) == pytest.approx(expected, rel=1e-6)  # hand calculation


def test_deleted_pick_gives_a_clear_error():  # an upstream cut removes the picked corner edge completely
    base = [rect_feature("Extrude 1", 0, 0, 40, 20, 10)]  # block
    desc = pick_edge(base, (0, 0, 5), 2)  # vertical edge at the origin corner
    cutter = rect_feature("Corner cut", -1, -1, 5, 5, 12, z0=-1.0, mode="cut")  # removes the whole corner column
    with pytest.raises(ftr.FeatureError) as err:  # must not silently pick another edge
        ftr.build([base[0], cutter, fillet(desc, 1.0)])  # fillet needs the deleted edge
    text = str(err.value)  # message
    assert text.startswith("Fillet 1:") and "deleted by feature 'Corner cut'" in text  # names both


def test_hole_on_picked_face_follows_the_face():  # a hole is drilled into the +x face; widening the block moves that face by 60 mm
    base = [rect_feature("Extrude 1", 0, 0, 40, 20, 10)]  # block
    shape, names = ftr.build_tracked(base)  # tracked
    topo = pk.Topology(shape, names)  # numbering
    face = next(f for f in topo.faces if f.normal and f.normal[0] > 0.9)  # the +x face
    desc = topo.descriptor("face", face.index)  # with name
    hole = ftr.Feature("hole", "Hole 1", {"face": "picked", "picked": [desc], "x": 10, "y": 5, "d": 4, "depth": 5})  # on that face
    wide = ftr.build([rect_feature("Extrude 1", 0, 0, 100, 20, 10), hole])  # face now at x = 100
    assert ftr.volume(wide) == pytest.approx(100 * 20 * 10 - math.pi * 2 ** 2 * 5, rel=1e-6)  # block - hole


def test_pick_through_pattern_and_extrude_depth_change():  # the picked top edge of a block stays the top edge when the height changes and a pattern of holes is added
    base = [rect_feature("Extrude 1", 0, 0, 60, 20, 10)]  # block
    desc = pick_edge(base, (30, 0, 10), 0)  # top front edge
    hole = ftr.Feature("hole", "Hole 1", {"x": 10, "y": 10, "d": 4, "depth": 6})  # hole
    pat = ftr.Feature("linear_pattern", "Pattern 1", {"source": "Hole 1", "count": 3, "dx": 15, "dy": 0, "dz": 0})  # 3 holes
    tall = [rect_feature("Extrude 1", 0, 0, 60, 20, 25), hole, pat, fillet(desc, 2.0)]  # taller block
    # the edge's z moves from 10 to 25; by name it is still the top front edge
    expected = 60 * 20 * 25 - 3 * math.pi * 4 * 6 - QUARTER * 4.0 * 60  # block - 3 holes - fillet along 60 mm
    assert ftr.volume(ftr.build(tall)) == pytest.approx(expected, rel=1e-6)  # hand calculation


def quad_feature(extra_circle: bool, rotate: bool) -> ftr.Feature:  # a 40 x 20 outline drawn as four lines (ids 0-3), optionally with a separate disc drawn first and the lines listed from another start
    s = Sketch("S")  # sketch
    for a, b, c, d in ((0, 0, 40, 0), (40, 0, 40, 20), (40, 20, 0, 20), (0, 20, 0, 0)):  # four sides, entity numbers 1 to 4
        s.add("line", a, b, c, d)  # line
    if extra_circle:  # a new entity added later (number 5): circles are outlined before line loops, so every outline number shifts
        s.add("circle", 100, 10, 5)  # disc
    if rotate:  # same entities, different list order (the loop starts from another line)
        s.entities = s.entities[2:] + s.entities[:2]  # reordered
    return ftr.Feature("extrude", "Extrude 1", {"sketch": s.to_dict(), "depth": 10.0, "z0": 0.0, "mode": "add"})  # feature


def test_sketch_side_names_use_entity_numbers_not_order():  # inserting or reordering sketch entities upstream must not re-point a stored edge name
    base = [quad_feature(False, False)]  # 40 x 20 x 10 block from four lines
    desc = pick_edge(base, (40, 20, 5), 2)  # vertical edge at the far corner (joins the x = 40 and y = 20 sides)
    assert desc["c"] == pytest.approx([40, 20, 5])  # right edge
    assert "e2.side" in desc["name"] and "e3.side" in desc["name"]  # named from entity numbers 2 and 3
    for extra, rot in ((False, True), (True, False), (True, True)):  # reordered list; extra disc outline; both
        feats = [quad_feature(extra, rot), fillet(desc, 2.0)]  # same pick
        shape = ftr.build(feats)  # build
        disc = math.pi * 25.0 * 10.0 if extra else 0.0  # separate disc of radius 5, height 10
        assert ftr.volume(shape) == pytest.approx(40 * 20 * 10 + disc - QUARTER * 4.0 * 10, abs=1e-6)  # exactly one corner edge (r = 2, length 10) rounded
