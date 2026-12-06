"""Assembly engine: placement, mates, interference and clearance (OpenCASCADE). Numbers are checked by hand."""  # module purpose

import pytest  # test framework

pytest.importorskip("OCP")  # needs the OpenCASCADE wheel

from axiom.engines import assembly as asm  # engine under test
from axiom.engines import features as ft  # to build the shapes
from axiom.engines.features import FeatureError  # errors
from axiom.engines.sketch import Sketch  # sketches


def box(w, d, h):  # a box with its corner at the origin
    s = Sketch()  # sketch
    s.add("rect", 0, 0, w, d)  # outline
    return ft.build([ft.Feature("extrude", "Box", {"sketch": s.to_dict(), "depth": h})])  # solid


def setup(gap=0.0, kind="rest_on"):  # a 40 x 30 x 10 plate and a 10 x 10 x 5 block mated to it
    a = asm.Component("Plate-1", "part")  # fixed
    b = asm.Component("Block-1", "part", 5, 5, 50)  # starts far away
    m = asm.Assembly([a, b], [asm.Mate(kind, "Plate-1", "Block-1", gap)])  # one mate
    local = {"Plate-1": box(40, 30, 10), "Block-1": box(10, 10, 5)}  # unplaced shapes
    asm.solve(m, local)  # move the block
    return m, local, asm.placed_shapes(m, local)  # all three


def test_rest_on_puts_the_block_on_the_plate():  # touching, not interfering
    m, local, placed = setup(0.0)  # no gap
    x0, y0, z0, x1, y1, z1 = ft.bbox(placed["Block-1"])  # block extent
    assert (round(z0, 6), round(z1, 6)) == (10.0, 15.0)  # on top of the 10 mm plate
    assert (round(x0, 6), round(y0, 6)) == (5.0, 5.0)  # x and y untouched by this mate
    assert asm.interference(placed) == []  # touching only
    assert asm.clearance(placed, "Plate-1", "Block-1").distance_mm == pytest.approx(0.0, abs=1e-6)  # no gap


def test_gap_gives_clearance():  # 2 mm above the plate
    m, local, placed = setup(2.0)  # gap
    c = asm.clearance(placed, "Plate-1", "Block-1")  # measure
    assert c.distance_mm == pytest.approx(2.0, abs=1e-6)  # the gap
    assert c.point_b[2] - c.point_a[2] == pytest.approx(2.0, abs=1e-6)  # closest points are 2 mm apart in z


def test_overlap_is_found_with_its_volume():  # block sunk 3 mm into the plate
    m, local, placed = setup(-3.0)  # negative gap = overlap
    hits = asm.interference(placed)  # check
    assert len(hits) == 1 and {hits[0].a, hits[0].b} == {"Plate-1", "Block-1"}  # the pair
    assert hits[0].volume_mm3 == pytest.approx(10 * 10 * 3, rel=1e-6)  # footprint times depth
    assert asm.clearance(placed, "Plate-1", "Block-1").distance_mm == pytest.approx(0.0, abs=1e-6)  # overlapping = 0


def test_other_mates():  # beside, under, centre, flush
    for kind, check in (("beside_x", lambda b: b[0] == pytest.approx(45.0)), ("beside_y", lambda b: b[1] == pytest.approx(35.0)),  # b starts 5 mm past a's end
                        ("under", lambda b: b[5] == pytest.approx(-5.0)), ("flush_bottom", lambda b: b[2] == pytest.approx(0.0, abs=1e-5))):  # b's top 5 mm under a's bottom
        m, local, placed = setup(5.0 if kind != "flush_bottom" else 0.0, kind)  # mate
        ext = ft.bbox(placed["Block-1"])  # block extent
        assert check(ext), (kind, ext)  # as defined
    m, local, placed = setup(0.0, "centre_xy")  # centre on the plate
    x0, y0, _z0, x1, y1, _z1 = ft.bbox(placed["Block-1"])  # block extent
    assert ((x0 + x1) / 2, (y0 + y1) / 2) == pytest.approx((20.0, 15.0))  # middle of the 40 x 30 plate


def test_rotation_is_applied_before_the_move():  # 90 degrees about z turns 10 x 5 into 5 x 10
    s = Sketch()  # sketch
    s.add("rect", 0, 0, 10, 5)  # 10 x 5
    shape = ft.build([ft.Feature("extrude", "B", {"sketch": s.to_dict(), "depth": 2})])  # solid
    x0, y0, _z0, x1, y1, _z1 = ft.bbox(asm.place(shape, asm.Component("C", "part", 100, 0, 0, rz=90)))  # turned then moved
    assert (round(x1 - x0, 6), round(y1 - y0, 6)) == (5.0, 10.0)  # footprint turned
    assert round(x1, 6) == 100.0  # turning about the origin sends x in 0..10 to y, and 0..-5 to x; then +100


def test_mate_errors_are_clear():  # unknown kind, same component, unknown name
    local = {"A": box(10, 10, 10), "B": box(10, 10, 10)}  # shapes
    m = asm.Assembly([asm.Component("A", "part"), asm.Component("B", "part")], [asm.Mate("spin", "A", "B")])  # bad kind
    with pytest.raises(FeatureError, match="Unknown mate"):
        asm.solve(m, local)  # refused
    m.mates = [asm.Mate("rest_on", "A", "A")]  # same component
    with pytest.raises(FeatureError, match="two different"):
        asm.solve(m, local)  # refused
    m.mates = [asm.Mate("rest_on", "A", "Z")]  # missing
    with pytest.raises(FeatureError, match="not found"):
        asm.solve(m, local)  # refused
    with pytest.raises(FeatureError, match="two different"):
        asm.clearance({"A": local["A"]}, "A", "A")  # same pair


def test_chain_of_mates_is_solved_in_order():  # B on A, C on B
    local = {"A": box(40, 30, 10), "B": box(10, 10, 5), "C": box(5, 5, 2)}  # three shapes
    m = asm.Assembly([asm.Component("A", "part"), asm.Component("B", "part", 3, 3, 99), asm.Component("C", "part", 0, 0, -99)],
                     [asm.Mate("rest_on", "A", "B"), asm.Mate("rest_on", "B", "C")])  # stack of three
    asm.solve(m, local)  # solve
    placed = asm.placed_shapes(m, local)  # placed
    assert ft.bbox(placed["C"])[2] == pytest.approx(15.0)  # on top of B, which is on top of A
    assert asm.interference(placed) == []  # nothing overlaps


def test_save_and_load_roundtrip(tmp_path):  # history file
    m, _local, _placed = setup(2.0)  # an assembly
    asm.save_assembly(tmp_path / "cad" / "assembly.json", m)  # save
    back = asm.load_assembly(tmp_path / "cad" / "assembly.json")  # load
    assert back == m  # identical
    assert asm.load_assembly(tmp_path / "none.json") == asm.Assembly()  # no file = empty
    assert back.unique_name("Plate") == "Plate-2" and asm.Assembly().unique_name("Plate") == "Plate-1"  # naming: Plate-1 is taken in the saved assembly
