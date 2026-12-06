"""Editing recognised fillets, bosses and pockets on solids without history (replace the faces, check the exact volume). Hand calculations in the comments."""  # module purpose

import math  # hand calculations

import pytest  # test framework

pytest.importorskip("OCP")  # engine missing: skip

from axiom.engines import interop as io  # noqa: E402
from axiom.engines import interop_recognize as rec  # noqa: E402
from axiom.engines.features import Feature, FeatureError, build, volume  # noqa: E402
from axiom.engines.sketch import Sketch  # noqa: E402

L, W, H = 60.0, 40.0, 10.0  # plate


def base(extra=()):  # 60 x 40 x 10 plate plus extra features
    s = Sketch(name="S")  # outline
    s.add("rect", 0, 0, L, W)  # rectangle
    return [Feature("extrude", "Base", {"sketch": s.to_dict(), "sketch_name": "S", "depth": H, "z0": 0.0})] + list(extra)  # history


def corner_loss(r):  # volume one R fillet removes from a vertical corner: r^2 (1 - pi/4) x height
    return r * r * (1 - math.pi / 4) * H


def test_fillet_resize_rebuilds_the_round():  # four R3 vertical fillets -> one changed to R5
    shape = build(base([Feature("fillet", "F", {"size": 3.0, "edges": "vertical"})]))  # R3 on all four corners
    assert volume(shape) == pytest.approx(L * W * H - 4 * corner_loss(3.0), rel=1e-9)  # start
    fil = [f for f in rec.recognize(shape) if f.kind == "fillet"]  # fillets
    assert len(fil) == 4 and all(f.editable for f in fil)  # all editable
    x, y, z = fil[0].params["mid"]  # one of them
    out = rec.apply_feature_edit(shape, {"target": "fillet", "op": "resize", "x": x, "y": y, "z": z, "r_old": 3.0, "r_new": 5.0})  # R3 -> R5
    assert volume(out) == pytest.approx(L * W * H - 3 * corner_loss(3.0) - corner_loss(5.0), rel=1e-7)  # hand value
    radii = sorted(round(f.params["radius"], 6) for f in rec.recognize(out) if f.kind == "fillet")  # re-recognised
    assert radii == [3.0, 3.0, 3.0, 5.0]  # one changed


def test_fillet_delete_gives_a_sharp_corner():
    shape = build(base([Feature("fillet", "F", {"size": 3.0, "edges": "vertical"})]))  # R3 on all four corners
    f = next(f for f in rec.recognize(shape) if f.kind == "fillet")  # any one
    x, y, z = f.params["mid"]  # its place
    out = rec.apply_feature_edit(shape, {"target": "fillet", "op": "delete", "x": x, "y": y, "z": z, "r_old": 3.0})  # sharp again
    assert volume(out) == pytest.approx(L * W * H - 3 * corner_loss(3.0), rel=1e-7)  # three left


def test_inside_corner_fillet_resize():  # concave fillet: L-shaped notch with R2 -> R4
    s = Sketch(name="L")  # an L outline
    for a, b, c, d in ((0, 0, 40, 0), (40, 0, 40, 20), (40, 20, 20, 20), (20, 20, 20, 40), (20, 40, 0, 40), (0, 40, 0, 0)):  # L shape, area 1200
        s.add("line", a, b, c, d)  # side
    feats = [Feature("extrude", "L", {"sketch": s.to_dict(), "sketch_name": "L", "depth": H, "z0": 0.0})]  # prism
    shape = build(feats)  # plain L
    assert volume(shape) == pytest.approx(1200 * H, rel=1e-9)  # 40*20 + 20*20 = 1200
    import axiom.engines.features as ft  # edge helpers
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet  # builder
    mk = BRepFilletAPI_MakeFillet(shape)  # round the inside corner at (20, 20)
    for e in ft._edges(shape):  # find the vertical edge there
        if abs(rec._edge_mid(e)[0] - 20) < 1e-6 and abs(rec._edge_mid(e)[1] - 20) < 1e-6 and abs(rec._edge_mid(e)[2] - H / 2) < 1e-6:  # inside corner
            mk.Add(2.0, e)  # R2
    mk.Build()  # run
    filleted = mk.Shape()  # part with an inside R2
    assert volume(filleted) == pytest.approx(1200 * H + corner_loss(2.0), rel=1e-9)  # an inside fillet ADDS r^2 (1 - pi/4) per unit height
    f = next(f for f in rec.recognize(filleted) if f.kind == "fillet")  # the fillet
    assert f.params["concave"]  # inside
    x, y, z = f.params["mid"]  # place
    out = rec.apply_feature_edit(filleted, {"target": "fillet", "op": "resize", "x": x, "y": y, "z": z, "r_old": 2.0, "r_new": 4.0})  # R2 -> R4
    assert volume(out) == pytest.approx(1200 * H + corner_loss(4.0), rel=1e-7)  # hand value


def boss_shape():  # plate with a 10 mm boss, 5 high, at (30, 20) on top
    s = Sketch(name="B")  # boss circle
    s.add("circle", 30, 20, 5.0)  # r = 5
    return build(base([Feature("extrude", "Boss", {"sketch": s.to_dict(), "sketch_name": "B", "depth": 5.0, "z0": H, "mode": "add"})]))  # history


def test_boss_resize_move_delete():
    shape = boss_shape()  # start
    plate = L * W * H  # plate volume
    assert volume(shape) == pytest.approx(plate + math.pi * 25 * 5, rel=1e-9)  # plate + pin
    b = next(f for f in rec.recognize(shape) if f.kind == "boss")  # the boss
    assert b.editable and b.params["base_end"] in ("low", "high")  # stands on the top face
    x, y, z = b.params["centre"]  # place
    key = {"target": "boss", "x": x, "y": y, "z": z, "d_old": 10.0}  # locator
    out = rec.apply_feature_edit(shape, dict(key, op="resize", d_new=16.0, h_new=8.0))  # 16 mm x 8 high
    assert volume(out) == pytest.approx(plate + math.pi * 64 * 8, rel=1e-7)  # r = 8, h = 8
    nb = next(f for f in rec.recognize(out) if f.kind == "boss")  # re-recognised
    assert nb.params["d"] == pytest.approx(16.0) and nb.params["height"] == pytest.approx(8.0, abs=1e-6)  # new size
    moved = rec.apply_feature_edit(shape, dict(key, op="move", dx=10.0, dy=-5.0, dz=0.0))  # across the top
    assert volume(moved) == pytest.approx(plate + math.pi * 25 * 5, rel=1e-7)  # same volume
    nb = next(f for f in rec.recognize(moved) if f.kind == "boss")  # moved boss
    assert nb.params["centre"][0] == pytest.approx(40.0, abs=1e-6) and nb.params["centre"][1] == pytest.approx(15.0, abs=1e-6)  # new centre
    gone = rec.apply_feature_edit(shape, dict(key, op="delete"))  # remove
    assert volume(gone) == pytest.approx(plate, rel=1e-9)  # plate only


def pocket_shape():  # 18 x 8 pocket 4 deep at (5, 5) from the top
    p = Sketch(name="P")  # outline
    p.add("rect", 5, 5, 18, 8)  # rectangle
    return build(base([Feature("extrude", "Pocket", {"sketch": p.to_dict(), "sketch_name": "P", "depth": 4.0, "z0": 6.0, "mode": "cut"})]))  # history


def test_pocket_depth_size_move_delete():
    shape = pocket_shape()  # start
    plate = L * W * H  # plate volume
    assert volume(shape) == pytest.approx(plate - 18 * 8 * 4, rel=1e-9)  # 576 mm3 out
    pk = next(f for f in rec.recognize(shape) if f.kind == "pocket")  # the pocket
    x, y, z = pk.params["centre"]  # place
    key = {"target": "pocket", "x": x, "y": y, "z": z, "depth_old": 4.0}  # locator
    deeper = rec.apply_feature_edit(shape, dict(key, op="resize", depth_new=6.0))  # 4 -> 6 deep
    assert volume(deeper) == pytest.approx(plate - 18 * 8 * 6, rel=1e-7)  # 864
    bigger = rec.apply_feature_edit(shape, dict(key, op="resize", size_new=[20.0, 10.0]))  # 18 x 8 -> 20 x 10 (x, y)
    assert volume(bigger) == pytest.approx(plate - 20 * 10 * 4, rel=1e-7)  # 800
    nb = next(f for f in rec.recognize(bigger) if f.kind == "pocket")  # re-recognised
    assert nb.params["floor_area"] == pytest.approx(200.0, abs=1e-6) and nb.params["depth"] == pytest.approx(4.0, abs=1e-6)  # new floor
    moved = rec.apply_feature_edit(shape, dict(key, op="move", dx=20.0, dy=10.0))  # across the top
    assert volume(moved) == pytest.approx(plate - 18 * 8 * 4, rel=1e-7)  # same volume
    nb = next(f for f in rec.recognize(moved) if f.kind == "pocket")  # moved
    assert nb.params["centre"][0] == pytest.approx(x + 20.0, abs=1e-6) and nb.params["centre"][1] == pytest.approx(y + 10.0, abs=1e-6)  # new place
    gone = rec.apply_feature_edit(shape, dict(key, op="delete"))  # fill
    assert volume(gone) == pytest.approx(plate, rel=1e-9)  # whole plate


def test_edit_of_something_that_is_not_there_is_a_clear_error():
    shape = pocket_shape()  # start
    with pytest.raises(FeatureError, match="No editable fillet"):  # no fillets
        rec.apply_feature_edit(shape, {"target": "fillet", "op": "resize", "x": 0, "y": 0, "z": 0, "r_old": 3.0, "r_new": 4.0})  # nothing
    with pytest.raises(FeatureError, match="target"):  # bad target
        rec.apply_feature_edit(shape, {"target": "weld"})  # nonsense


def test_edits_work_as_history_steps_on_an_imported_body(tmp_path):  # saved as feature steps and replayed after a STEP round trip
    shape = boss_shape()  # boss on a plate
    src = tmp_path / "b.step"  # file
    io.export_shape(shape, src)  # write
    params = io.store_import(io.import_file(src), tmp_path / "proj" / "cad" / "imports")  # keep
    io.set_project_root(tmp_path / "proj")  # root
    try:  # reset after
        b = next(f for f in rec.recognize(io.load_imported(params)) if f.kind == "boss")  # boss of the imported body
        x, y, z = b.params["centre"]  # place
        feats = [Feature("imported", "Imported 1", params), Feature("feature_edit", "Boss resize", {"target": "boss", "op": "resize", "x": x, "y": y, "z": z, "d_old": 10.0, "d_new": 20.0})]  # history
        out = build(feats)  # rebuild
        assert volume(out) == pytest.approx(L * W * H + math.pi * 100 * 5, rel=1e-6)  # r = 10, h = 5 unchanged
    finally:  # reset
        io.set_project_root(None)  # clear
