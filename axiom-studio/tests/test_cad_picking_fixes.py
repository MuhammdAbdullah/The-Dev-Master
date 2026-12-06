"""Picking fixes: hidden-edge highlight, chassis/board/old extrudes/section view pickable, component picks in features and mates, vertices and box select, hole position by click, and the hit-test index. Headless, QTest clicks, numbers checked by hand."""  # module purpose

import math  # hand calculations
import random  # sample pixels
import time  # speed-up measurement
from types import SimpleNamespace  # stub pick data

import pytest  # fixtures

pytest.importorskip("OCP")  # the kernel is optional

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt  # geometry
from PySide6.QtTest import QTest  # simulated mouse

from axiom.engines import features as ftr  # features
from axiom.engines import picking as pk  # picking maths
from axiom.engines.picking import Pick  # record
from axiom.ui.mesh_view import MeshView  # viewport
from axiom.workspaces import cad_features_ui as fui  # dialogs
from tests.test_cad_features_ui import page, plate  # noqa: F401  shared fixture: a CAD page with a 40 x 30 sketch
from tests.test_cad_picking_ui import click, plate_view, screen  # noqa: F401  clicks at part points

SIDE_VIEW = ("View", -30.0, 30.0)  # the view the plate tests use


def screen_eye(view, p):  # like screen() but with the view's own projection (perspective when on)
    centre, cx, cy, scale = view._view_frame()  # frame (also sets the eye distance)
    x, y, _d = view._project(tuple(p[i] - centre[i] for i in range(3)), cx, cy, scale, view._frame_eye)  # project
    return QPoint(round(x), round(y))  # pixel


def edge_index(topo, centre, tol=1e-6):  # the edge whose centre is at a point
    return next(e.index for e in topo.edges if pk._dist(e.centre, centre) < tol)  # index


def vertex_index(topo, p, tol=1e-6):  # the vertex at a point
    return next(i for i, q in enumerate(topo.vertices) if pk._dist(q, p) < tol)  # index


# ---- 1. hidden edges are not highlighted ----------------------------------------------------
def test_edge_behind_a_face_is_not_drawn_but_a_visible_edge_is(plate_view):  # plate x -20..20, y -15..15, z 0..10, seen from the front-left above
    p, v = plate_view, plate_view.view  # shortcuts
    topo = p._topos["part"]  # numbering
    hidden = Pick("part", "edge", edge_index(topo, (0, 15, 0)))  # bottom back edge: behind the plate
    seen = Pick("part", "edge", edge_index(topo, (0, -15, 10)))  # top front edge: in front
    assert v.edge_runs(hidden) == []  # nothing to draw
    runs = v.edge_runs(seen)  # one stretch
    assert len(runs) == 1  # not cut up
    a, b = screen(v, (-20, -15, 10)), screen(v, (20, -15, 10))  # its two ends on screen
    assert math.hypot(runs[0][0][0] - a.x(), runs[0][0][1] - a.y()) < 1.5 and math.hypot(runs[0][-1][0] - b.x(), runs[0][-1][1] - b.y()) < 1.5  # from end to end
    v.pick_mode = "edge"  # only edges
    assert v.pick_at(QPointF(screen(v, (0, 15, 0)))) is None  # the hidden edge cannot be clicked either (it used to win in edge mode)
    hit = v.pick_at(QPointF(screen(v, (0, -15, 10))))  # the visible one can
    assert hit is not None and hit.index == seen.index  # found


def test_edge_is_cut_where_a_nearer_body_covers_it(qtbot):  # partly hidden line, hand-computed from the projection
    v = MeshView()  # bare viewport
    qtbot.addWidget(v)  # cleanup
    v.resize(600, 400)  # size
    v.pick_enabled = True  # picking on
    wall = [((-10, 0, 0), (10, 0, 0), (10, 0, 10)), ((-10, 0, 0), (10, 0, 10), (-10, 0, 10))]  # a wall in front, x -10..10, y = 0, z 0..10
    strip = [((-20, 10, 4.9), (20, 10, 4.9), (20, 10, 5.1)), ((-20, 10, 4.9), (20, 10, 5.1), (-20, 10, 5.1))]  # a thin strip 10 mm behind it, x -20..20
    v.add_body(wall, key="wall", pick=SimpleNamespace(tri_face=[0, 0], edge_lines=[], vertices=[]))  # near body
    v.add_body(strip, key="strip", pick=SimpleNamespace(tri_face=[0, 0], edge_lines=[(0, [(-20, 10, 5), (20, 10, 5)])], vertices=[]))  # far body with an edge on it
    v.set_view("Front", 0.0, 0.0)  # look along +y
    centre, cx, cy, scale = v._view_frame()  # frame
    sx = lambda x: cx + (x - centre[0]) * scale  # screen x of a model x (front view, orthographic)
    runs = v.edge_runs(Pick("strip", "edge", 0))  # visible stretches
    assert len(runs) == 2  # left and right of the wall
    left, right = sorted(runs, key=lambda r: r[0][0])  # in order
    assert left[0][0] == pytest.approx(sx(-20), abs=0.5) and left[-1][0] == pytest.approx(sx(-10), abs=6.0)  # -20 to -10 (piece length is 4 px)
    assert right[0][0] == pytest.approx(sx(10), abs=6.0) and right[-1][0] == pytest.approx(sx(20), abs=0.5)  # 10 to 20
    v.display = "wireframe"  # nothing hides anything
    assert len(v.edge_runs(Pick("strip", "edge", 0))) == 1  # whole line


# ---- 2. chassis, board and old extrudes ---------------------------------------------------
def test_chassis_is_pickable_through_its_step(plate_view, monkeypatch):  # RB-1 plate (150 x 100 x 4 by default)
    monkeypatch.setattr("axiom.engines.cad.find_engine", lambda name: None)  # build with OpenCASCADE
    p, v = plate_view, plate_view.view  # shortcuts
    p.rebuild()  # chassis (the part is drawn next to it)
    assert "chassis" in p.body_keys() and "chassis" in p._topos  # drawn with pick data
    v.resize(900, 700)  # room
    v.set_view("Top", 0.0, 89.0)  # from above
    pr = p.params  # the plate that was built
    centre = (-pr.length / 3, 0.0, pr.thickness)  # top face, clear of the notches (x 15..65 from the centre) and holes (x +-30)
    click(v, centre)  # click it
    assert v.selection and v.selection[0].key == "chassis" and v.selection[0].kind == "face"  # the chassis top
    f = p._topos["chassis"].faces[v.selection[0].index]  # face facts
    assert f.normal == pytest.approx((0, 0, 1), abs=1e-9)  # up
    expect = pr.length * pr.width - 2 * pr.wheel_cut_length * pr.wheel_cut_depth - 4 * math.pi * (pr.hole_d / 2) ** 2  # plate minus two notches minus four holes
    assert f.area == pytest.approx(expect, rel=1e-6)  # hand value
    assert "chassis" in p.pick_status.text()  # readout names the body


def test_board_is_pickable(plate_view, monkeypatch, tmp_path):  # PCB proxy 60 x 40 x 1.6
    monkeypatch.setattr("axiom.engines.cad.find_engine", lambda name: None)  # OpenCASCADE
    monkeypatch.setattr("axiom.workspaces.cad.kicad.read_pcb", lambda path: SimpleNamespace(outline_mm=(0.0, 0.0, 60.0, 40.0), thickness_mm=1.6))  # a board
    p, v = plate_view, plate_view.view  # shortcuts
    (tmp_path / "b.kicad_pcb").write_text("x")  # file must exist
    p.ctx.project.model.files["kicad_pcb"] = str(tmp_path / "b.kicad_pcb")  # remember it
    p.rebuild()  # chassis and board
    assert "board" in p._topos  # pickable
    v.resize(900, 700)  # room
    v.set_view("Top", 0.0, 89.0)  # from above
    z = p.params.thickness + 8.0 + 1.6  # top of the board
    click(v, (0.0, 0.0, z))  # centre of the board
    assert v.selection and v.selection[0].key == "board"  # the board, not the chassis below it
    f = p._topos["board"].faces[v.selection[0].index]  # face facts
    assert f.area == pytest.approx(60 * 40) and f.normal == pytest.approx((0, 0, 1), abs=1e-9)  # 2400 mm2 facing up


def test_old_mesh_extrude_is_pickable(plate_view):  # the older sketch extrude (mesh only before)
    p, v = plate_view, plate_view.view  # shortcuts
    p.features.clear()  # no feature part
    p.part_shape = None  # none
    p.extrudes.append({"sketch": "Sketch 1", "depth": 10.0})  # 40 x 30 x 10 old-style extrude
    p._redraw()  # draw
    assert "extrude_1" in p._topos  # pickable
    v.resize(700, 560)  # room
    v.set_view(*SIDE_VIEW)  # view
    click(v, (0, 0, 10))  # top
    assert v.selection[0].key == "extrude_1"  # picked
    assert p._topos["extrude_1"].faces[v.selection[0].index].area == pytest.approx(1200.0)  # 40 x 30


# ---- 3. section view -----------------------------------------------------------------------
def test_picking_works_on_the_cut_solid_and_features_refuse_those_picks(plate_view):  # keep y <= 0
    p, v = plate_view, plate_view.view  # shortcuts
    assert p.set_section("y", 0.0, "below")  # cut at y = 0
    v.set_view("Back", 180.0, 0.0)  # look at the cut face from +y
    click(v, (0, 0, 5))  # on the cut face
    assert v.selection and v.selection[0].key == "part"  # picked
    f = p._topos["part"].faces[v.selection[0].index]  # its facts
    assert f.normal == pytest.approx((0, 1, 0), abs=1e-9) and f.area == pytest.approx(40 * 10)  # the new face: 40 x 10 at y = 0
    assert not p.add_feature("fillet", {"size": 1.0, "edges": "picked"})  # picks on the cut solid are not the part's
    assert any("section" in m.lower() for _lvl, m in p.reports)  # said why
    p.clear_section()  # whole part again
    assert v.selection == [] or all(s.key == "part" for s in v.selection)  # old picks dropped or valid


# ---- 4. components ---------------------------------------------------------------------------
@pytest.fixture  # two copies of the plate: Part-1 at the origin, Part-2 100 mm along x
def two_plates(plate_view):
    p = plate_view  # page
    assert p.add_component("Part (features)", x=0, y=0, z=0) and p.add_component("Part (features)", x=100, y=0, z=0)  # two components
    assert [c.name for c in p.assembly.components] == ["Part-1", "Part-2"]  # names
    p.view.resize(900, 600)  # room
    p.view.set_view(*SIDE_VIEW)  # view
    return p  # page


def test_component_picks_carry_the_component_name_and_feed_features(two_plates):  # unmoved Part-1 is the part
    p, v = two_plates, two_plates.view  # shortcuts
    click(v, (0, 0, 10))  # top of Part-1
    assert v.selection[0].key == "Part-1"  # the component name
    assert len(p.picked_descriptors("face")) == 1  # usable by a feature (Part-1 sits at the part's own place)
    click(v, (100, 0, 10))  # top of Part-2 (moved 100 mm)
    assert v.selection[0].key == "Part-2" and p.picked_descriptors("face") == []  # its numbering is in placed coordinates: not usable for features


def test_use_selected_fills_a_face_to_face_mate_and_the_solver_moves_b_by_hand_value(two_plates):  # B rests on A through picked faces
    p, v = two_plates, two_plates.view  # shortcuts
    click(v, (0, 0, 10))  # A: top face of Part-1 (z = 10, normal +z)
    v.set_view("Bottom", 0.0, -89.0)  # from below
    click(v, (100, 0, 0), ctrl=True)  # B: bottom face of Part-2 (z = 0, normal -z)
    assert [(s.key, s.kind) for s in v.selection] == [("Part-1", "face"), ("Part-2", "face")]  # two faces on two components
    dlg = fui.FeatureDialog("mate", [], [], None, None, {"@component": ["Part-1", "Part-2"], "@selected": p.mate_selection})  # the Mate dialog
    dlg.use_button.click()  # Use selected
    vals = dlg.values()  # what it would add
    assert vals["kind"] == "face_to_face" and vals["a"] == "Part-1" and vals["b"] == "Part-2"  # filled
    assert vals["face_a"]["type"] == "plane" and vals["face_b"]["type"] == "plane"  # faces stored
    assert p.add_mate(vals["kind"], vals["a"], vals["b"], 2.0, vals["face_a"], vals["face_b"])  # 2 mm gap
    b = p.assembly.find("Part-2")  # the moved one
    assert (b.x, b.y, b.z) == pytest.approx((100.0, 0.0, 12.0), abs=1e-6)  # A top at 10, B bottom at 10 + gap 2: moved up 12, sideways untouched
    from axiom.engines import assembly as asm  # saved file round trip
    again = asm.load_assembly(p.ctx.project.path("cad/assembly.json"))  # reload
    assert again.mates[0].face_a == vals["face_a"] and again.mates[0].kind == "face_to_face"  # descriptors saved


def test_mate_selection_refuses_two_picks_on_one_component(two_plates):  # message, not a guess
    p, v = two_plates, two_plates.view  # shortcuts
    click(v, (0, 0, 10))  # top
    click(v, (20, 0, 5), ctrl=True)  # side of the same plate
    assert p.mate_selection() is None  # unusable
    assert any("another" in m for _l, m in p.reports)  # said so


def test_face_to_face_refuses_non_parallel_faces(two_plates):  # no rotation solver
    from axiom.engines import assembly as asm  # engine
    p = two_plates  # page
    top = next(f for f in pk.Topology(p._asm_local["Part-1"]).faces if f.normal and f.normal[2] > 0.9)  # top face
    side = next(f for f in pk.Topology(p._asm_local["Part-2"]).faces if f.normal and f.normal[0] > 0.9)  # +x face
    topo = pk.Topology(p._asm_local["Part-1"])  # numbering
    with pytest.raises(ftr.FeatureError, match="parallel"):  # clear error
        asm.solve(asm.Assembly(p.assembly.components, [asm.Mate("face_to_face", "Part-1", "Part-2", 0.0, topo.descriptor("face", top.index), pk.Topology(p._asm_local["Part-2"]).descriptor("face", side.index))]), p._asm_local)  # top against a side


# ---- 5. vertices and box select ------------------------------------------------------------
def test_vertex_pick_snaps_and_reports_coordinates_and_distance(plate_view):  # corners of the plate
    p, v = plate_view, plate_view.view  # shortcuts
    topo = p._topos["part"]  # numbering
    near = screen(v, (20, -15, 10))  # a visible top corner on screen
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, near + QPoint(3, 2))  # a few pixels away: snaps
    s = v.selection[0]  # the pick
    assert s.kind == "vertex" and topo.vertices[s.index] == pytest.approx((20.0, -15.0, 10.0), abs=1e-9)  # the corner
    assert s.point == pytest.approx((20.0, -15.0, 10.0), abs=1e-9)  # exact, not the click point
    assert "Vertex" in p.pick_status.text() and "(20.000, -15.000, 10.000)" in p.pick_status.text()  # readout
    click(v, (-20, 15, 10), ctrl=True)  # the opposite top corner
    assert [x.kind for x in v.selection] == ["vertex", "vertex"]  # two vertices
    text = p.pick_status.text()  # status bar
    assert "distance 50.000 mm" in text and "dx -40.000" in text and "dy 30.000" in text  # sqrt(40^2 + 30^2) = 50
    m = p.measure_picks(log=False)  # kernel measure agrees
    assert m[0].value == pytest.approx(50.0)  # smallest distance between two points


def test_hidden_vertex_is_not_snapped(plate_view):  # the bottom corner at the back left is behind the plate
    v = plate_view.view  # viewport
    v.pick_mode = "vertex"  # only corners
    assert v.pick_at(QPointF(screen(v, (-20, 15, 0)))) is None  # hidden
    assert v.pick_at(QPointF(screen(v, (20, -15, 10)))) is not None  # visible one is found


def test_box_select_picks_faces_and_edges_by_projected_centre_and_shift_adds(plate_view):  # real drags
    p, v = plate_view, plate_view.view  # shortcuts
    v.box_mode = True  # plain drag draws a rectangle
    top, front = screen(v, (0, 0, 10)), screen(v, (0, -15, 5))  # face centres on screen

    def drag(c, mods=Qt.NoModifier, r=8):  # a small rectangle round a point
        a, b = c - QPoint(r, r), c + QPoint(r, r)  # corners
        QTest.mousePress(v, Qt.LeftButton, mods, a)  # press
        QTest.mouseMove(v, (a + b) / 2)  # move
        QTest.mouseMove(v, b)  # move
        QTest.mouseRelease(v, Qt.LeftButton, mods, b)  # release
    drag(top)  # the top face centre only
    topo = p._topos["part"]  # numbering
    assert [(s.kind, round(topo.faces[s.index].area, 3)) for s in v.selection] == [("face", 1200.0)]  # exactly the top
    drag(front, Qt.ShiftModifier)  # Shift adds the front face (40 x 10)
    assert sorted(round(topo.faces[s.index].area, 3) for s in v.selection) == [400.0, 1200.0]  # two faces
    drag(front)  # no Shift: replaces
    assert [round(topo.faces[s.index].area, 3) for s in v.selection] == [400.0]  # only the front
    assert v.yaw == -30.0 and v.pitch == 30.0  # no orbit happened
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, QPoint(2, 2))  # whole viewport
    QTest.mouseMove(v, QPoint(v.width() - 2, v.height() - 2))  # drag
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPoint(v.width() - 2, v.height() - 2))  # release
    assert sum(s.kind == "face" for s in v.selection) == 6 and sum(s.kind == "edge" for s in v.selection) == 12  # a box has 6 faces and 12 edges
    v.box_mode = False  # back to orbiting
    QTest.mousePress(v, Qt.LeftButton, Qt.NoModifier, QPoint(300, 300))  # a plain drag
    QTest.mouseMove(v, QPoint(340, 300))  # moves
    QTest.mouseRelease(v, Qt.LeftButton, Qt.NoModifier, QPoint(340, 300))  # orbits
    assert v.yaw != -30.0  # orbit works when box mode is off


# ---- 6. hole position by click -------------------------------------------------------------
def test_hole_xy_from_the_click_by_ray_face_intersection_hand_values(plate_view):  # plate top z = 10, +x side x = 20
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (7.0, -4.0, 10.0))  # click on the top
    x, y = p.hole_click_xy()  # position on the face
    assert (x, y) == pytest.approx((7.0, -4.0), abs=0.1)  # top frame: x = world x, y = world y (half a pixel is 0.05 mm here)
    click(v, (20.0, 3.0, 5.0))  # the +x side: frame origin (20, 0, 0), x direction +y, y direction n cross x = +z
    x, y = p.hole_click_xy()  # position on the face
    assert (x, y) == pytest.approx((3.0, 5.0), abs=0.1)  # hand values
    v.set_perspective(True)  # the ray must be right in perspective too
    QTest.mouseClick(v, Qt.LeftButton, Qt.NoModifier, screen_eye(v, (7.0, -4.0, 10.0)))  # again on the top
    x, y = p.hole_click_xy()  # position
    assert (x, y) == pytest.approx((7.0, -4.0), abs=0.15)  # same point
    ray = v.pick_ray(QPointF(screen_eye(v, (7.0, -4.0, 10.0))))  # line of sight through that pixel
    hit = pk.ray_plane(ray[0], ray[1], (0, 0, 10), (0, 0, 1))  # meets the top plane z = 10
    assert hit == pytest.approx((7.0, -4.0, 10.0), abs=0.15)  # on the clicked point


def test_ray_plane_is_exact_for_a_hand_case():  # tilted ray: from (0, 0, 20) along (1, 0, -1)/sqrt 2 meets z = 10 at x = 10
    s = 1 / math.sqrt(2)  # unit component
    assert pk.ray_plane((0, 0, 20), (s, 0, -s), (0, 0, 10), (0, 0, 1)) == pytest.approx((10.0, 0.0, 10.0))  # similar triangles
    assert pk.ray_plane((0, 0, 20), (1, 0, 0), (0, 0, 10), (0, 0, 1)) is None  # parallel
    assert pk.ray_plane((0, 0, 20), (0, 0, 1), (0, 0, 10), (0, 0, 1)) is None  # plane behind the ray


def test_hole_dialog_click_mode_fills_x_y_and_drills_there(plate_view):  # Click on face
    p, v = plate_view, plate_view.view  # shortcuts
    click(v, (7.0, -4.0, 10.0))  # click the top
    dlg = fui.FeatureDialog("hole", [], [], None, None, {"@click": p.hole_click_xy}, picks=p.pick_counts())  # as _ask_params builds it
    assert dlg.click_box.isChecked() and not dlg.widgets["x"].isEnabled()  # on, values from the click
    assert dlg.widgets["x"].value() == pytest.approx(7.0, abs=0.1) and dlg.widgets["y"].value() == pytest.approx(-4.0, abs=0.1)  # filled
    vals = dlg.values()  # to the feature
    vals["x"], vals["y"] = round(vals["x"]), round(vals["y"])  # snap to the nearest mm so the volume check is exact
    assert vals["face"] == "picked" and p.add_feature("hole", {**vals, "d": 4.0})  # drilled into the picked face
    assert ftr.volume(p.part_shape) == pytest.approx(12000 - math.pi * 2 ** 2 * 10, rel=1e-6)  # one 4 mm through hole
    cyl = next(f for f in pk.Topology(p.part_shape).faces if f.type == "cylinder")  # the bore
    assert cyl.centre == pytest.approx((7.0, -4.0, 5.0), abs=1e-6)  # where it was clicked (rounded)
    dlg2 = fui.FeatureDialog("hole", [], [], None, None, {"@click": lambda: None})  # nothing clicked
    dlg2.click_box.setChecked(True)  # try the mode
    assert not dlg2.click_box.isChecked() and "Click a flat face" in dlg2.note.text()  # refused with a hint


# ---- 7. hit-test index -------------------------------------------------------------------
def grid_mesh(nx, ny, tilt=0.0):  # a plane of nx * ny quads (2 * nx * ny triangles), optionally tilted so depths differ
    tris = []  # result
    for i in range(nx):  # columns
        for j in range(ny):  # rows
            a, b, c, d = (i, j, tilt * i), (i + 1, j, tilt * (i + 1)), (i + 1, j + 1, tilt * (i + 1)), (i, j + 1, tilt * i)  # corners
            tris += [(a, b, c), (a, c, d)]  # two triangles
    return tris  # mesh


def big_view(qtbot, tris, perspective=False):  # a viewport holding one mesh with stub pick data
    v = MeshView()  # viewport
    qtbot.addWidget(v)  # cleanup
    v.resize(800, 600)  # size
    v.pick_enabled = True  # picking on
    v.add_body(tris, key="big", pick=SimpleNamespace(tri_face=[0] * len(tris), edge_lines=[], vertices=[]))  # stub pick data
    v.set_view("View", -20.0, 50.0)  # tilted
    v.set_perspective(perspective)  # projection
    return v  # view


@pytest.mark.parametrize("perspective", [False, True])
@pytest.mark.parametrize("use_numpy", [True, False])
def test_index_gives_the_same_triangle_and_depth_as_the_reference_loop(qtbot, perspective, use_numpy):  # correctness first
    if use_numpy:
        pytest.importorskip("numpy")  # the fast path needs it
    v = big_view(qtbot, grid_mesh(30, 20, tilt=0.3), perspective)  # 1200 triangles with different depths
    v._index_numpy = use_numpy  # which path
    rnd = random.Random(7)  # fixed samples
    hits = 0  # how many pixels were on the mesh
    for _ in range(40):  # random pixels
        pos = QPointF(rnd.uniform(0, 800), rnd.uniform(0, 600))  # pixel
        ref = v.pick_face_reference(pos)  # old loop
        got = v.pick_index().nearest_face(pos.x(), pos.y())  # index
        assert (ref is None) == (got is None)  # both hit or both miss
        if ref is not None:  # compare
            hits += 1  # counted
            assert got[0] == pytest.approx(ref[0], abs=1e-6) and v.pick_index().locate(got[1]) == (0, ref[2])  # same depth and triangle
    assert hits > 5  # the test really hit the mesh


def test_index_is_much_faster_than_projecting_every_triangle_on_every_query(qtbot):  # 50,000 triangles
    tris = grid_mesh(250, 100)  # 250 x 100 quads = 50,000 triangles
    assert len(tris) == 50000  # as asked
    v = big_view(qtbot, tris)  # viewport
    pts = [QPointF(380 + 13.7 * k, 270 + 9.3 * k) for k in range(8)]  # generic pixels near the middle (off triangle edges)
    t0 = time.perf_counter()  # reference timing
    ref = [v.pick_face_reference(q) for q in pts[:3]]  # three queries with the old loop
    t_ref = (time.perf_counter() - t0) / 3  # seconds per query
    assert all(r is not None for r in ref)  # the pixels are on the mesh
    from axiom.ui.mesh_pickindex import numpy_available  # is the fast path possible here?
    for use_numpy in ((True, False) if numpy_available() else (False,)):  # fast path (when numpy is installed) and the pure Python fallback
        v._index_numpy = use_numpy  # which path
        t0 = time.perf_counter()  # build
        idx = v.pick_index()  # projects once
        t_build = time.perf_counter() - t0  # seconds
        t0 = time.perf_counter()  # queries
        got = [idx.nearest_face(q.x(), q.y()) for q in pts * 5]  # 40 queries
        t_new = (time.perf_counter() - t0) / len(pts * 5)  # seconds per query
        assert [idx.locate(g[1])[1] for g in got[:3]] == [r[2] for r in ref]  # same triangles as the reference
        speedup = t_ref / max(t_new, 1e-9)  # per query
        print(f"numpy={use_numpy}: reference {t_ref * 1000:.0f} ms/query, index {t_new * 1000:.3f} ms/query after a {t_build * 1000:.0f} ms build, speed-up x{speedup:.0f}")  # for the report
        assert speedup > (20 if use_numpy else 5)  # generous thresholds (measured values are far higher)
    # the index is reused while the view does not change and rebuilt when it does
    v._index_numpy = None  # default path
    first = v.pick_index()  # index
    assert v.pick_index() is first  # reused
    v.yaw += 5  # orbit
    assert v.pick_index() is not first  # rebuilt
