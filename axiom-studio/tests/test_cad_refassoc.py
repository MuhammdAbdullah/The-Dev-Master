"""Associative reference geometry, picked-geometry planes, axes and points, drawing against the model, and extrude direction (normal, flip, both) on any plane, each checked against a hand calculation."""  # purpose

import math

import pytest

from axiom.engines import refgeom as rg
from axiom.engines import sketch as sk
from axiom.engines.sketch import Sketch

ocp = pytest.importorskip("OCP")
from axiom.engines import features as ftr  # noqa: E402
from axiom.engines.picking import Topology  # noqa: E402


def rect_sketch(x, y, w, h, plane=None):
    s = Sketch("S")
    s.add("rect", x, y, w, h)
    if plane is not None:
        s.place_on(plane)
    return s


def extrude(sketch, depth, mode="add", **p):
    return ftr.Feature("extrude", "E", {"sketch": sketch.to_dict(), "mode": mode, "depth": depth, "z0": 0.0, **p})


def box(depth):  # 20 x 10 block on Top, height = depth
    return extrude(rect_sketch(0, 0, 20, 10), depth)


def top_face(shape):
    t = Topology(shape)
    return t, next(f for f in t.faces if f.normal and f.normal[2] > 0.9)


# ---- (1) associative planes ---------------------------------------------------------
def test_face_plane_follows_the_part_height():
    feat = box(5)
    shape = ftr.build([feat])
    t, f = top_face(shape)
    refs = rg.RefSet()
    refs.planes.append(rg.make_plane(refs, shape, {"type": "face", "desc": t.descriptor("face", f.index), "offset": 2.0}, "Plane 1", "n"))
    assert refs.planes[0].origin == pytest.approx((10, 5, 7))  # top face centre (10, 5, 5) + 2 mm along +z
    feat.p["depth"] = 8  # part grows
    assert refs.refresh(ftr.build([feat])) == []
    assert refs.planes[0].origin == pytest.approx((10, 5, 10)) and refs.planes[0].normal == pytest.approx((0, 0, 1))  # 8 + 2
    assert refs.planes[0].broken == ""


def test_face_plane_keeps_its_origin_when_a_boss_changes_the_face():  # centre of mass of the top face moves when a hole appears; sketches on the plane must not jump
    base = box(5)
    shape = ftr.build([base])
    t, f = top_face(shape)
    refs = rg.RefSet()
    refs.planes.append(rg.make_plane(refs, shape, {"type": "face", "desc": t.descriptor("face", f.index), "offset": 0.0}, "Plane 1", "n"))
    s = Sketch("B")
    s.add("circle", 4, 3, 2)
    boss = extrude(s, 3, z0=5.0)
    after = ftr.build([base, boss])
    assert refs.refresh(after) == []
    assert refs.planes[0].origin == pytest.approx((10, 5, 5))  # still the top of the base, same sketch origin


def test_three_vertex_plane_follows_and_mid_plane_halves_the_height():
    feat = box(5)
    shape = ftr.build([feat])
    t, top = top_face(shape)
    bottom = next(f for f in t.faces if f.normal and f.normal[2] < -0.9)
    refs = rg.RefSet()
    pts = [{"vertex": [0, 0, 5]}, {"vertex": [20, 0, 5]}, {"vertex": [20, 10, 5]}]
    refs.planes.append(rg.make_plane(refs, shape, {"type": "points", "pts": pts}, "Plane 1", "3pt"))
    refs.planes.append(rg.make_plane(refs, shape, {"type": "mid", "a": {"face": t.descriptor("face", top.index)}, "b": {"face": t.descriptor("face", bottom.index)}}, "Plane 2", "mid"))
    assert refs.planes[0].origin == pytest.approx((0, 0, 5)) and refs.planes[0].normal == pytest.approx((0, 0, 1))  # (20,0,0) x (20,10,0) = +z
    assert refs.planes[1].origin[2] == pytest.approx(2.5)  # half of 5 mm
    feat.p["depth"] = 8
    assert refs.refresh(ftr.build([feat])) == []
    assert refs.planes[0].origin == pytest.approx((0, 0, 8))  # the three vertices rose with the top
    assert refs.planes[1].origin[2] == pytest.approx(4.0)  # half of 8 mm
    ex = ftr.build([feat, extrude(rect_sketch(0, 0, 4, 4, refs.planes[1]), 1)])  # a sketch on the mid-plane extrudes 1 mm up from z = 4
    assert ex is not None and ftr.volume(ex) == pytest.approx(20 * 10 * 8, rel=1e-6)  # inside the block: volume unchanged


def test_plane_is_flagged_when_its_face_disappears():
    feat = box(5)
    shape = ftr.build([feat])
    t = Topology(shape)
    side = next(f for f in t.faces if f.normal and f.normal[0] > 0.9)  # the +x wall
    refs = rg.RefSet()
    refs.planes.append(rg.make_plane(refs, shape, {"type": "face", "desc": t.descriptor("face", side.index)}, "Plane 1", "n"))
    s = Sketch("C")
    s.add("circle", 5, 5, 3)
    msgs = refs.refresh(ftr.build([extrude(s, 4)]))  # now a cylinder: no flat +x face
    assert len(msgs) == 1 and "Plane 1" in msgs[0] and "no longer exists" in msgs[0]
    assert refs.planes[0].broken and refs.planes[0].origin == pytest.approx((20, 5, 2.5))  # last good frame kept
    assert refs.refresh(shape) == [] and refs.planes[0].broken == ""  # the face came back: repaired


def test_associative_refs_survive_save_and_load(tmp_path):
    feat = box(5)
    shape = ftr.build([feat])
    t, f = top_face(shape)
    refs = rg.RefSet()
    refs.planes.append(rg.make_plane(refs, shape, {"type": "face", "desc": t.descriptor("face", f.index)}, "Plane 1", "n"))
    rg.save_refs(tmp_path / "r.json", refs)
    back = rg.load_refs(tmp_path / "r.json")
    feat.p["depth"] = 9
    assert back.refresh(ftr.build([feat])) == [] and back.planes[0].origin == pytest.approx((10, 5, 9))


# ---- (4) axes, mid-plane, curve normal, axis x plane --------------------------------
def cylinder_shape(cx=5, cy=5, r=3, h=4):
    s = Sketch("C")
    s.add("circle", cx, cy, r)
    return ftr.build([extrude(s, h)])


def test_axis_from_cylinder_follows_and_point_is_axis_meets_plane():
    shape = cylinder_shape()
    t = Topology(shape)
    cyl = next(f for f in t.faces if f.type == "cylinder")
    refs = rg.RefSet()
    refs.axes.append(rg.make_axis(refs, shape, {"type": "cylinder", "desc": t.descriptor("face", cyl.index)}, "Axis 1"))
    a = refs.axes[0]
    assert a.origin[:2] == pytest.approx((5, 5)) and abs(a.direction[2]) == pytest.approx(1.0)
    refs.planes.append(rg.offset_plane(rg.STANDARD["Top plane"], 7, "Plane 1"))
    refs.planes[0].assoc = {"type": "offset", "base": "Top plane", "distance": 7}
    refs.points.append(rg.make_point(refs, shape, {"type": "axis_plane", "axis": "Axis 1", "plane": "Plane 1"}, "Point 1"))
    assert refs.points[0].p == pytest.approx((5, 5, 7))  # the axis pierces z = 7 at its own x, y
    assert refs.refresh(cylinder_shape(7, 6)) == []  # hole moved by (2, 1)
    assert refs.axes[0].origin[:2] == pytest.approx((7, 6)) and refs.points[0].p == pytest.approx((7, 6, 7))


def test_axis_through_a_straight_edge_and_curve_normal_plane():
    shape = ftr.build([box(5)])
    t = Topology(shape)
    edge = next(e for e in t.edges if e.type == "line" and abs(e.direction[2]) > 0.9 and e.centre[0] < 1 and e.centre[1] < 1)  # vertical edge at x = 0, y = 0
    refs = rg.RefSet()
    refs.axes.append(rg.make_axis(refs, shape, {"type": "edge", "desc": t.descriptor("edge", edge.index)}, "Axis 1"))
    assert refs.axes[0].origin == pytest.approx((0, 0, 2.5)) and abs(refs.axes[0].direction[2]) == pytest.approx(1.0)
    c = cylinder_shape()  # circle r = 3 about (5, 5)
    tc = Topology(c)
    ring = next(e for e in tc.edges if e.type == "circle" and e.centre[2] < 1)  # circle at z = 0
    pl = rg.make_plane(refs, c, {"type": "curve_normal", "desc": tc.descriptor("edge", ring.index), "t": 0.25}, "Plane 1", "n")
    assert pl.origin == pytest.approx((5, 8, 0), abs=1e-6)  # a quarter of the way round from angle 0: 90 degrees, (5, 5 + 3)
    assert abs(pl.normal[0]) == pytest.approx(1.0, abs=1e-6)  # tangent there is along x
    assert abs(rg._dot(pl.x, pl.normal)) < 1e-9


def test_mid_plane_of_non_parallel_planes_is_refused_and_axis_parallel_to_plane():
    with pytest.raises(ValueError, match="parallel"):
        rg.mid_plane(rg.STANDARD["Top plane"], rg.STANDARD["Front plane"])
    with pytest.raises(ValueError, match="parallel"):
        rg.axis_plane_point(rg.RefAxis("A", (0, 0, 0), (1, 0, 0)), rg.STANDARD["Top plane"])
    m = rg.mid_plane(rg.STANDARD["Top plane"], rg.offset_plane(rg.STANDARD["Top plane"], 10))
    assert m.origin == pytest.approx((0, 0, 5))


def test_axes_as_inputs_for_sketch_and_revolve_choice():
    top = rg.STANDARD["Top plane"]
    refs = rg.RefSet([], [rg.RefAxis("Ax X", (0, 0, 0), (1, 0, 0)), rg.RefAxis("Ax Z", (0, 0, 0), (0, 0, 1)), rg.RefAxis("Off", (3, 0, 0), (0, 1, 0)), rg.RefAxis("Slant", (2, 0, 0), (1, 1, 0))], [])
    got = {a["name"]: a for a in rg.axes_for_plane(refs, top)}
    assert "Ax Z" not in got  # square to the sketch: projects to a point
    assert got["Ax X"]["sketch_axis"] == "x" and got["Off"]["sketch_axis"] is None  # Off is parallel to y but 3 mm from the origin line
    assert got["Slant"]["point"] == pytest.approx((2, 0)) and got["Slant"]["dir"] == pytest.approx((math.sqrt(0.5), math.sqrt(0.5)))
    assert rg.sketch_axis_choice(refs.axes[1], rg.STANDARD["Front plane"]) == "y"  # world z is the Front plane's sketch y axis


# ---- (6) extrude / cut direction ----------------------------------------------------
@pytest.mark.parametrize("plane,expect", [
    ("Top plane", {"normal": (0, 0, 0, 10, 10, 5), "flip": (0, 0, -5, 10, 10, 0), "both": (0, 0, -5, 10, 10, 5)}),
    ("Front plane", {"normal": (0, -5, 0, 10, 0, 10), "flip": (0, 0, 0, 10, 5, 10), "both": (0, -5, 0, 10, 5, 10)}),  # Front normal is -y
    ("Right plane", {"normal": (0, 0, 0, 5, 10, 10), "flip": (-5, 0, 0, 0, 10, 10), "both": (-5, 0, 0, 5, 10, 10)}),  # Right normal is +x; sketch u = y, v = z
])
def test_extrude_direction_on_every_default_plane(plane, expect):
    sketch = rect_sketch(0, 0, 10, 10, rg.STANDARD[plane])
    for direction, bbox in expect.items():
        shape = ftr.build([extrude(sketch, 5, direction=direction)])
        assert ftr.bbox(shape) == pytest.approx(bbox, abs=1e-6), (plane, direction)
        assert ftr.volume(shape) == pytest.approx(10 * 10 * (10 if direction == "both" else 5), rel=1e-6)  # both = 5 mm each way


def test_cut_both_sides_and_flip_remove_the_right_volume():
    base = extrude(rect_sketch(0, 0, 100, 100), 100)
    plane = rg.offset_plane(rg.STANDARD["Front plane"], -50)  # Front normal is -y, so -50 puts the plane at y = +50
    assert plane.origin == pytest.approx((0, 50, 0))
    sketch = rect_sketch(10, 10, 10, 10, plane)
    both = extrude(sketch, 5, mode="cut", direction="both")  # y 45 to 55
    assert ftr.volume(ftr.build([base, both])) == pytest.approx(1e6 - 10 * 10 * 10, rel=1e-6)
    flip = extrude(sketch, 5, mode="cut", direction="flip")  # y 50 to 55
    assert ftr.volume(ftr.build([base, flip])) == pytest.approx(1e6 - 10 * 10 * 5, rel=1e-6)
    at_edge = rect_sketch(10, 10, 10, 10, rg.STANDARD["Front plane"])  # on the part's front face (y = 0)
    assert ftr.volume(ftr.build([base, extrude(at_edge, 5, mode="cut")])) == pytest.approx(1e6, rel=1e-6)  # normal = -y: goes outside the block, removes nothing
    assert ftr.volume(ftr.build([base, extrude(at_edge, 5, mode="cut", direction="flip")])) == pytest.approx(1e6 - 500, rel=1e-6)  # flip = +y: into the block
    with pytest.raises(ftr.FeatureError, match="direction"):
        ftr.build([extrude(at_edge, 5, direction="sideways")])


def test_dialog_offers_direction_for_extrude_and_cut():
    from axiom.workspaces import cad_features_ui as fui
    for tool in ("extrude", "cut"):
        assert fui.defaults(tool)["direction"] == "normal"
        assert next(f for f in fui.SPECS[tool][2] if f.key == "direction").choices == ("normal", "flip", "both")


# ---- (5) the mesh extrude honours the plane -----------------------------------------
def test_mesh_extrude_sits_on_the_sketch_plane_and_direction():
    s = rect_sketch(0, 0, 10, 10, rg.STANDARD["Front plane"])
    res = sk.extrude(s, 5)
    ys = [v[1] for tri in res.triangles for v in tri]
    zs = [v[2] for tri in res.triangles for v in tri]
    assert (min(ys), max(ys)) == pytest.approx((-5, 0)) and (min(zs), max(zs)) == pytest.approx((0, 10))  # toward -y, like the solid
    assert res.volume_mm3 == pytest.approx(500)
    both = sk.extrude(s, 5, direction="both")
    ys = [v[1] for tri in both.triangles for v in tri]
    assert (min(ys), max(ys)) == pytest.approx((-5, 5)) and both.volume_mm3 == pytest.approx(1000)
    flip = sk.extrude(rect_sketch(0, 0, 10, 10, rg.STANDARD["Right plane"]), 5, direction="flip")
    xs = [v[0] for tri in flip.triangles for v in tri]
    assert (min(xs), max(xs)) == pytest.approx((-5, 0))
    with pytest.raises(ValueError, match="direction"):
        sk.extrude(s, 5, direction="up")


# ---- (3) drawing: offset, size and depth order --------------------------------------
from PySide6.QtGui import QColor  # noqa: E402

from axiom.ui import refgeom_draw as rd  # noqa: E402
from axiom.ui.mesh_view import MeshView  # noqa: E402


def cube_tris(x0, y0, z0, x1, y1, z1):
    c = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return [t for q in quads for t in ((c[q[0]], c[q[1]], c[q[2]]), (c[q[0]], c[q[2]], c[q[3]]))]


def test_overlay_uses_the_part_offset_and_size(qtbot):
    v = MeshView()
    qtbot.addWidget(v)
    v.add_body(cube_tris(-50, -50, 0, 50, 50, 20), "#F5A524", key="chassis")
    v.add_body(cube_tris(0, 0, 0, 20, 10, 5), "#9AA4B1", (90.0, 0.0, 0.0), key="part")  # drawn 90 mm to the side, like cad.py does
    offset, centre, size = rd._body_frame(v)
    assert offset == (90.0, 0.0, 0.0) and centre == pytest.approx((10, 5, 2.5)) and size == pytest.approx(20.0)  # box 20 x 10 x 5, largest side 20
    refs = rg.RefSet([rg.offset_plane(rg.STANDARD["Top plane"], 5, "Plane 1")], [], [rg.RefPoint("Point 1", (10, 5, 5))])
    v.ref_overlays = rd.overlay_for(refs)
    v.resize(300, 300)
    v._frame_eye = None
    scale, cx, cy, ctr = 2.0, 150.0, 150.0, (0.0, 0.0, 10.0)
    items = rd.ref_faces(v, ctr, cx, cy, scale, None)
    dot = next(it for it in items if it[0] < 0 and it[2].count() == 8)  # the point's octagon
    px = sum(p.x() for p in dot[2]) / 8
    expect = v._project((10 + 90 - ctr[0], 5 - ctr[1], 5 - ctr[2]), cx, cy, scale, None)  # the point in the part's own offset position
    assert px == pytest.approx(expect[0], abs=0.01)  # drawn beside the chassis, not inside it
    sheet = [it for it in items if it[3].alpha() < 255]
    assert len(sheet) == rd.GRID ** 2  # translucent cells of one sheet


def pixel(view, x, y):
    img = view.grab().toImage()
    return QColor(img.pixel(x, y))


def test_sheet_is_in_front_of_or_behind_the_model_by_depth(qtbot):
    results = {}
    for name, z in (("above", 30.0), ("below", -30.0)):
        v = MeshView()
        qtbot.addWidget(v)
        v.resize(300, 300)
        v.light_style = True
        v.show_triad = False
        v.show_cube = False
        v.yaw, v.pitch = 0.0, 90.0  # looking straight down
        v.add_body(cube_tris(0, 0, 0, 20, 20, 20), "#9AA4B1", key="part")
        refs = rg.RefSet([rg.offset_plane(rg.STANDARD["Top plane"], z, "P")], [], [])
        v.ref_overlays = rd.overlay_for(refs)
        results[name] = pixel(v, 150, 150)
    bare = MeshView()
    qtbot.addWidget(bare)
    bare.resize(300, 300)
    bare.light_style = True
    bare.show_triad = False
    bare.show_cube = False
    bare.yaw, bare.pitch = 0.0, 90.0
    bare.add_body(cube_tris(0, 0, 0, 20, 20, 20), "#9AA4B1", key="part")
    plain = pixel(bare, 150, 150)
    assert results["below"].rgb() == plain.rgb()  # the plane under the part is hidden by it
    assert results["above"].rgb() != plain.rgb() and results["above"].blue() > plain.blue()  # the plane over the part tints it blue


# ---- workspace: picks, follow, sketch on a picked face -----------------------------
from axiom.core.project import Project  # noqa: E402
from axiom.core.settings import ApiKeyStore, Settings  # noqa: E402
from axiom.engines.picking import Pick  # noqa: E402
from axiom.ui.context import AppContext  # noqa: E402
from axiom.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture
def page(qtbot, tmp_path, monkeypatch):
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))
    ctx = AppContext(Project.create(tmp_path / "proj", "Test project"), Settings(), ApiKeyStore(use_keyring=False))
    win = MainWindow(ctx)
    win.confirm_close = False
    qtbot.addWidget(win)
    win.open_workspace("cad")
    p = win.pages["cad"]
    p.reports = []
    p.ctx.report = lambda level, msg, ws="": p.reports.append((level, msg))
    return p


def make_base(page, depth=5):
    s = Sketch("Sketch 1")
    s.add("rect", 0, 0, 20, 10)
    page.sketches.append(s)
    assert page.add_feature("extrude", {"sketch": "Sketch 1", "depth": depth, "z0": 0.0})


def pick_face(page, pred):
    topo = page._topos["part"]
    f = next(f for f in topo.faces if f.normal and pred(f.normal))
    page.view.selection = [Pick("part", "face", f.index)]
    return f


def test_click_a_face_make_a_plane_sketch_on_it_and_follow_an_edit(page):
    make_base(page)
    pick_face(page, lambda n: n[2] > 0.9)
    assert page.sketch_on_picked_face(2.0)  # offset 2 mm from the picked top face, then a sketch on it
    pl = page.refs.planes[0]
    assert pl.origin == pytest.approx((10, 5, 7)) and page.sketch_view.sketch.plane == pl.name
    sketch = page.sketches[-1]
    sketch.add("rect", 0, 0, 4, 4)
    assert page.add_feature("extrude", {"sketch": sketch.name, "depth": 3, "z0": 0.0})
    assert ftr.bbox(page.part_shape)[2:6:3] == pytest.approx((0, 10), abs=1e-4)  # base top 5, plane at 7: the boss rests on the plane (floating), top at 10
    page.features[0].p["depth"] = 8  # edit the base: its top face rises by 3
    assert page._rebuild_part()
    assert page.refs.planes[0].origin == pytest.approx((10, 5, 10))  # plane followed
    assert page.sketches[-1].placement().origin == pytest.approx((10, 5, 10))  # so did the sketch on it
    assert ftr.bbox(page.part_shape)[5] == pytest.approx(13)  # boss now 10 to 13
    assert page.refs.planes[0].broken == ""
    assert any("[follows part]" in r for r in [t.text(0) for t in [page.tree.topLevelItem(0).child(i) for i in range(page.tree.topLevelItem(0).childCount())]])


def test_three_picked_points_axis_and_midplane_from_clicks(page):
    make_base(page)
    topo = page._topos["part"]
    top = next(f for f in topo.faces if f.normal and f.normal[2] > 0.9)
    page.view.selection = [Pick("part", "face", top.index, p) for p in ((0.2, 0.1, 5.0), (19.9, 0.2, 5.0), (19.8, 9.9, 5.0))]  # clicks near three corners
    assert page.plane_through_picked_points()
    pl = page.refs.planes[0]
    assert pl.assoc["pts"][0] == {"vertex": [0.0, 0.0, 5.0]} and pl.origin == pytest.approx((0, 0, 5))  # snapped to the vertices
    page.features[0].p["depth"] = 7
    page._rebuild_part()
    assert page.refs.planes[0].origin == pytest.approx((0, 0, 7)) and page.refs.planes[0].broken == ""
    bottom = next(f for f in page._topos["part"].faces if f.normal and f.normal[2] < -0.9)
    top = next(f for f in page._topos["part"].faces if f.normal and f.normal[2] > 0.9)
    page.view.selection = [Pick("part", "face", top.index), Pick("part", "face", bottom.index)]
    assert page.add_reference({"item": "plane", "how": "Mid-plane of two picked faces or planes"})
    assert page.refs.planes[-1].origin[2] == pytest.approx(3.5)  # 7 / 2
    cyl = Sketch("Sketch 2")
    cyl.add("circle", 10, 5, 2)
    page.sketches.append(cyl)
    assert page.add_feature("extrude", {"sketch": "Sketch 2", "depth": 2, "z0": 7.0, "direction": "normal"})
    face = next(f for f in page._topos["part"].faces if f.type == "cylinder")
    page.view.selection = [Pick("part", "face", face.index)]
    assert page.axis_from_picked()
    ax = page.refs.axes[0]
    assert ax.origin[:2] == pytest.approx((10, 5)) and abs(ax.direction[2]) == pytest.approx(1.0)
    assert page.add_reference({"item": "point", "how": "Axis meets plane", "axis": ax.name, "base": "Plane 2"})
    assert page.refs.points[0].p == pytest.approx((10, 5, 3.5))  # axis x, y on the mid-plane height


def test_picked_methods_explain_what_is_missing(page):
    assert not page.plane_on_picked_face() and "Build a part first" in page.reports[-1][1]
    make_base(page)
    page.view.selection = []
    assert not page.plane_on_picked_face() and "exactly one flat face" in page.reports[-1][1]
    assert not page.plane_through_picked_points() and "three points" in page.reports[-1][1]
    assert not page.axis_from_picked() and "Pick one" in page.reports[-1][1]
