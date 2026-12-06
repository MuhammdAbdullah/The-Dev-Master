"""Factory physics (Bullet in Panda3D), the 3D game view, camera modes and editing in 3D."""  # module purpose

import math  # angles

import pytest  # test framework

from axiom.engines import factory_3d as f3  # 3D model
from axiom.engines import factory_physics as fp  # physics world
from axiom.engines import factory_sim as fs  # scene
from axiom.engines.factory_edit import SceneEditor, snap  # edit commands
from axiom.ui.camera_rig import EYE_HEIGHT, CameraRig  # camera maths

needs_physics = pytest.mark.skipif(not fp.available(), reason="Panda3D (with Bullet) not installed")  # physics tests need the engine


def _scene(*parts, physics: bool = True) -> fs.Scene:  # small scene helper
    s = fs.Scene("test")  # scene
    for p in parts:  # each part
        s.add(p)  # add
    s.reset()  # initial state
    if physics:  # rigid bodies
        assert s.enable_physics(True)  # engine on
    return s  # ready


def _run(s: fs.Scene, seconds: float, dt: float = 0.01) -> None:  # step the scene
    for _ in range(int(round(seconds / dt))):  # each step
        s.step(dt)  # advance


def _tilt_deg(q) -> float:  # angle between the box's up axis and world up
    up = f3.rotate_point(q, (0.0, 0.0, 1.0))  # box up axis in the world
    return math.degrees(math.acos(max(-1.0, min(1.0, up[2]))))  # angle


# ---- physics -------------------------------------------------------------------
@needs_physics  # engine needed
def test_belt_friction_carries_boxes_at_belt_speed_and_they_queue():  # traction, end stop, box-box contact
    s = _scene(fs.Conveyor("C", 0, 0, length=3.0, speed=0.4, end_stop=True), fs.Emitter("E", 0.2, 0, period=1.0, max_boxes=3))  # belt and feeder
    _run(s, 2.0)  # two seconds
    b1 = next(b for b in s.boxes if b.id == 1)  # first box
    assert 0.2 + 0.4 * 1.8 < b1.x < 0.2 + 0.4 * 2.05  # moved at about the belt speed (short start-up slip)
    assert abs(b1.z - (fs.BELT_Z + 0.1)) < 0.01  # resting on the belt top
    _run(s, 10.0)  # long enough to reach the end
    xs = sorted(b.x for b in s.boxes)  # positions
    assert len(xs) == 3 and xs[-1] == pytest.approx(3.0 - 0.01 - 0.1, abs=0.01)  # front box against the stop plate
    assert all(xs[i + 1] - xs[i] >= 0.2 - 0.005 for i in range(2))  # queued behind each other, no overlap
    assert s.fidelity()[0] == "Medium" and "Bullet" in s.fidelity()[1]  # honest labels


@needs_physics  # engine needed
def test_stopper_blade_holds_and_releases_a_box():  # kinematic blade body
    s = _scene(fs.Conveyor("C", 0, 0, length=3.0, speed=0.5), fs.Stopper("ST", 1.5, 0.0, up_tag="drop"), fs.Emitter("E", 0.2, 0, max_boxes=1))  # blade in the belt
    _run(s, 4.0)  # box arrives at the blade
    b = s.boxes[0]  # the box
    assert b.x == pytest.approx(1.5 - 0.01 - 0.1, abs=0.01)  # held in front of the blade
    s.tags["drop"] = True  # blade down
    _run(s, 1.0)  # passes
    assert s.boxes[0].x > 1.7  # carried on


@needs_physics  # engine needed
def test_tall_boxes_tip_over_when_they_run_off_the_belt_end():  # rigid-body tipping (2D model cannot do this)
    s = _scene(fs.Conveyor("C", 0, 0, length=2.0, speed=0.5), fs.Emitter("E", 0.2, 0, max_boxes=1, box_size=0.12, box_height=0.4))  # tall box, no end stop
    _run(s, 6.0)  # off the end and onto the floor
    assert s.dropped == 1 and not s.boxes  # fell off
    (b, centre, q), = s.physics.resting_poses()  # lying on the floor
    assert _tilt_deg(q) > 45 and centre[2] < 0.2  # tipped over, near the floor


@needs_physics  # engine needed
def test_boxes_stack_when_an_arm_places_them_on_one_spot():  # stacking in a bin
    s = _scene(fs.Conveyor("C", 0, 0, length=1.5, speed=0.4, end_stop=True), fs.Emitter("E", 0.2, 0, period=1.0, max_boxes=2, pattern="plastic"),  # belt and two boxes
               fs.RobotArm("A", 1.9, 0.6, pick_x=1.4, pick_y=0.0, place_x=2.5, place_y=0.6, start_tag="go"),  # arm, same place every time
               fs.Bin("B", 2.5, 0.6, w=0.3, h=0.3))  # narrow bin: boxes must stack
    for _ in range(2):  # two cycles
        _run(s, 4.0)  # box waits at the end stop
        s.tags["go"] = True  # start
        _run(s, 0.05)  # edge seen
        s.tags["go"] = False  # release (handshake)
        _run(s, 6.0)  # pick, place, home
    poses = sorted(c[2] for _, c, _ in s.physics.resting_poses())  # heights in the bin
    assert s.collected["B"]["plastic"] == 2  # both counted
    assert poses[0] == pytest.approx(0.02 + 0.1, abs=0.02) and poses[1] == pytest.approx(0.02 + 0.3, abs=0.03)  # one on the floor, one on top of it


@needs_physics  # engine needed
def test_pusher_plate_pushes_a_box_off_the_belt_into_a_bin():  # kinematic plate, falling, bin collection
    s = _scene(fs.Conveyor("C", 0, 0, length=3.0, speed=0.4), fs.Stopper("ST", 1.6, 0.0), fs.Emitter("E", 0.2, 0, max_boxes=1),  # box held at the blade
               fs.Pusher("P", 1.5, 0.35, stroke=0.9, direction=-1, extend_tag="push"), fs.Bin("R", 1.5, -0.75, w=0.6, h=1.0))  # pusher and bin
    _run(s, 4.0)  # box at the blade, in front of the plate
    s.tags["push"] = True  # extend
    _run(s, 3.0)  # pushed and fallen
    assert s.collected.get("R", {}).get("plastic") == 1 and not s.boxes  # in the bin


@needs_physics  # engine needed
def test_raycast_sensors_and_levels():  # photo-eye and distance sensor rays, raised parts
    s = _scene(fs.Conveyor("C", 0, 0, length=3.0, speed=0.3, end_stop=True), fs.Emitter("E", 0.2, 0, max_boxes=1),  # box at the end
               fs.PhotoEye("PE", 2.9, 0.0, tag="pe"), fs.DistanceSensor("D", 2.5, 0.6, heading=-90.0, range_max=1.0, tag="dist"))  # sensors
    _run(s, 12.0)  # box at the end stop
    assert s.tags["pe"] is True  # beam broken by the real body
    _run(s, 0.01)  # one step
    assert s.tags["dist"] == 1000  # box at x 2.89 is not on the beam at x 2.5
    s.parts["D"].x = 2.9  # move the sensor over the box line
    s.step(0.01)  # read again
    assert s.tags["dist"] == pytest.approx(500, abs=10)  # 0.6 m to the box centre line minus half the box (0.1 m) = 0.5 m
    up = _scene(fs.Conveyor("U", 0, 0, length=2.0, speed=0.3), fs.Emitter("E", 0.2, 0, max_boxes=1))  # raised belt
    up.parts["U"].z = up.parts["E"].z = 0.5  # half a metre higher
    up.reset()  # rebuild bodies
    _run(up, 1.0)  # ride
    assert up.boxes[0].z == pytest.approx(fs.BELT_Z + 0.5 + 0.1, abs=0.01)  # on the raised belt


@needs_physics  # engine needed
def test_scene_without_physics_is_unchanged_and_physics_can_be_switched_off():  # the 2D model still works
    s = _scene(fs.Conveyor("C", 0, 0, length=3.0, speed=0.4), fs.Emitter("E", 0.2, 0, max_boxes=1), physics=False)  # kinematic
    _run(s, 1.0)  # one second
    assert s.boxes[0].x == pytest.approx(0.2 + 0.4 * 1.0, abs=1e-6) and s.boxes[0].z == 0.0  # exact kinematic motion, no height
    assert s.fidelity()[0] == "Low"  # 2D labels
    assert s.enable_physics(True) and s.physics is not None  # on
    assert s.enable_physics(False) and s.physics is None  # off again


@needs_physics  # engine needed
def test_fc1_sorts_every_box_with_real_physics(tmp_path):  # acceptance cell on the physics model
    from axiom.core.project import Project  # projects
    from axiom.workspaces.factory_cell import load_factory_cell, session_for  # FC-1
    project = Project.create(tmp_path / "fc1", "FC-1")  # project
    load_factory_cell(project)  # template
    sess = session_for(project)  # session (physics on by default)
    sess.scene.parts["Feeder"].max_boxes = 12  # batch
    assert sess.start_cosim().ok and sess.scene.physics is not None  # running on physics
    sc, cs = sess.scene, sess.cosim  # short names
    sc.parts["Start_PB"].pressed = True  # start
    cs.run(0.1)  # hold
    sc.parts["Start_PB"].pressed = False  # release
    cs.run(90)  # batch
    assert sc.emitted == 12 and sc.dropped == 0 and not sc.boxes  # every box in a bin
    assert sc.collected["Reject"] == {"metal": 4} and sc.collected["Out"] == {"plastic": 8}  # sorted
    assert sess.runtime.read("Count_Good") == 8  # PLC agrees
    lying = [c for _, c, _ in sc.physics.resting_poses()]  # boxes lying in the bins
    assert len(lying) == 12 and all(c[2] < 0.5 for c in lying)  # all below the bin rims


# ---- 3D model helpers ----------------------------------------------------------
def test_box_pose_and_part_levels_in_the_3d_model():  # quaternion rotation, raised parts, held box height
    q = (math.cos(math.pi / 4), 0.0, math.sin(math.pi / 4), 0.0)  # 90 degrees about y
    x, y, z = f3.rotate_point(q, (0.0, 0.0, 1.0))  # up axis
    assert (x, y, z) == pytest.approx((1.0, 0.0, 0.0), abs=1e-9)  # now along x
    s = _scene(fs.Conveyor("C", 0, 0, length=2.0), physics=False)  # one belt
    flat = max(v[2] for b in f3.bodies(s) for f in b.solid.faces for v in f)  # top at level 0
    s.parts["C"].z = 0.5  # raise it
    raised = max(v[2] for b in f3.bodies(s) for f in b.solid.faces for v in f)  # top now
    legs = min(v[2] for b in f3.bodies(s) for f in b.solid.faces for v in f)  # legs still reach the floor
    assert raised == pytest.approx(flat + 500.0) and legs == pytest.approx(0.0)  # millimetres
    a = fs.RobotArm("A", 0, 0)  # arm
    s.add(a)  # add
    b = fs.Box(1, 0.0, 0.0, state="held")  # gripped box
    s.boxes.append(b)  # in the scene
    a.holding, a.tool_z = 1, a.stroke_z  # quill fully down
    (_, _, zc), _ = f3.box_pose(s, b)  # pose
    assert zc == pytest.approx(fs.BELT_Z + 0.1)  # bottom on the belt top when fully down


# ---- camera rig ----------------------------------------------------------------
def test_camera_rig_orbit_fly_walk_follow_and_bookmarks():  # pure camera maths
    rig = CameraRig(target=(0.0, 0.0, 0.0), yaw=0.0, pitch=0.0, dist=5.0)  # looking along +y
    assert rig.eye() == pytest.approx((0.0, -5.0, 0.0))  # behind the target
    rig.turn(90.0, 0.0)  # orbit a quarter turn
    assert rig.eye() == pytest.approx((-5.0, 0.0, 0.0), abs=1e-9)  # now looking along +x
    rig.zoom(1.0)  # closer
    assert math.dist(rig.eye(), rig.target) == pytest.approx(5.0 * 0.88)  # 12 % closer
    o, d = rig.ray(0.0, 0.0, 1.5)  # centre ray
    assert d == pytest.approx(rig.forward())  # straight ahead
    top = CameraRig(target=(1.0, 2.0, 0.0), pitch=89.0, dist=10.0)  # nearly straight down
    o, d = top.ray(0.0, 0.0, 1.0)  # centre ray
    hit = CameraRig.ground_hit(o, d)  # floor point
    assert hit == pytest.approx((1.0, 2.0), abs=0.01)  # the target
    rig.save_bookmark(1)  # remember
    rig.set_mode("walk")  # first person
    assert rig.eye()[2] == EYE_HEIGHT  # eye height
    rig.move(1.0, 0.0, 5.0)  # walking ignores "up"
    assert rig.eye()[2] == EYE_HEIGHT  # still on the floor
    rig.set_mode("fly")  # fly
    z0 = rig.eye()[2]  # height
    rig.move(0.0, 0.0, 1.0)  # up
    assert rig.eye()[2] == pytest.approx(z0 + 1.0)  # flew up
    assert rig.recall_bookmark(1) and rig.mode == "orbit"  # saved view back
    assert not rig.recall_bookmark(3)  # empty slot
    rig.set_mode("follow")  # follow
    rig.follow((10.0, 0.0, 0.0), dt=1.0)  # glide (k clamps at 1)
    assert rig.target == pytest.approx((10.0, 0.0, 0.0))  # on the item
    again = CameraRig.from_dict(rig.to_dict())  # save and load
    assert again.target == rig.target and 1 in again.bookmarks  # round trip


# ---- editing -------------------------------------------------------------------
def test_scene_editor_snap_rotate_level_copy_paste_and_undo():  # edit commands shared by both views
    s = _scene(fs.Conveyor("A", 0.0, 0.0, length=2.0), fs.Conveyor("B", 5.0, 3.0, length=2.0), physics=False)  # two belts
    ed = SceneEditor(s)  # editor
    ed.begin()  # undo step
    ed.move_to("B", 3.08, 0.07)  # drop B's middle near A's end (B starts 8 cm past A's end)
    assert (s.parts["B"].x, s.parts["B"].y) == (2.0, 0.0)  # snapped end to end
    assert snap(0.123) == 0.1 and snap(0.126) == 0.15  # 5 cm grid
    ed.begin()  # undo step
    ed.rotate("B")  # quarter turn about the middle
    assert s.parts["B"].axis == "y" and s.parts["B"].point(1.0) == pytest.approx((3.0, 0.0))  # turned in place
    ed.begin()  # undo step
    assert ed.raise_by("A", 0.1) == 0.1 and ed.raise_by("A", -1.0) == 0.0  # level, never below the floor
    assert ed.copy(["A"]) == 1  # clipboard
    ed.begin()  # undo step
    made = ed.paste()  # copy
    assert made == ["A_1"] and s.parts["A_1"].x == 0.5  # new name, shifted
    ed.begin()  # undo step
    ed.delete(["A"])  # gone
    assert "A" not in s.parts  # deleted
    for _ in range(4):  # undo delete, paste, level, rotate
        assert ed.undo()  # back
    assert "A" in s.parts and "A_1" not in s.parts and s.parts["B"].axis == "x"  # before the rotate
    assert ed.redo() and s.parts["B"].axis == "y"  # rotate again
    p = ed.add("pusher", 1.02, 0.98)  # dropped from the palette
    assert (p.x, p.y) == (1.0, 1.0)  # on the grid


# ---- game view inside the workspace ---------------------------------------------
@pytest.fixture  # main window on an empty project
def window(qtbot, tmp_path, monkeypatch):  # qtbot from pytest-qt
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    from axiom.core.project import Project  # projects
    from axiom.core.settings import ApiKeyStore, Settings  # settings
    from axiom.ui.context import AppContext  # shared state
    from axiom.ui.main_window import MainWindow  # window
    project = Project.create(tmp_path / "proj", "Test")  # project
    win = MainWindow(AppContext(project, Settings(), ApiKeyStore(use_keyring=False)))  # window
    win.confirm_close = False  # no prompt
    qtbot.addWidget(win)  # cleanup
    return win  # window


def _game_ws(window):  # factory workspace with the game view, or skip
    from axiom.workspaces import factory_game_view as gv  # game view
    if not gv.can_use():  # no engine or no GL driver
        pytest.skip("3D game engine cannot start here")  # skip
    window.resize(1400, 900)  # room
    window.show()  # real sizes
    window.open_workspace("factory")  # workspace
    ws = window.pages["factory"]  # page
    ws.load_fc1()  # template
    ws.view_pick.setCurrentText("3D")  # 3D only
    if not ws.game:  # engine started but the driver refused a buffer (e.g. a GPU-less Windows runner)
        pytest.skip("3D game view fell back to the simple view on this machine")  # skip
    return ws  # page


def test_game_view_renders_fc1_and_picks_parts(window, qtbot):  # GPU render, picking, selection sync
    from PySide6.QtCore import QPoint, Qt  # mouse
    ws = _game_ws(window)  # workspace
    v = ws.view3d  # game view
    assert v.rebuild(ws.session.scene, None, reframe=True) > 500 and v.image is not None  # rendered
    assert v.image.width() >= 16 and not v.image.isNull()  # real picture
    cv = ws.session.scene.parts["CV1"]  # the belt
    v.rig.mode, v.rig.target, v.rig.pitch, v.rig.dist = "orbit", (cv.x + 2.0, cv.y + 0.0, fs.BELT_Z), 89.0, 3.0  # straight down over the belt
    v.render_frame()  # draw
    qtbot.mouseClick(v, Qt.LeftButton, pos=QPoint(v.width() // 2, v.height() // 2))  # click the middle
    assert v.selected == "CV1" and ws.view.selected == "CV1"  # selected in 3D and 2D
    for mode in ("fly", "walk", "follow", "orbit"):  # every camera mode draws
        ws.camera_pick.setCurrentIndex([ws.camera_pick.itemData(i) for i in range(ws.camera_pick.count())].index(mode))  # switch
        assert v.rig.mode == mode and v.image is not None  # drawn
    ws.xray_btn.setChecked(True)  # x-ray
    assert v.xray  # on


def test_game_view_edits_in_3d_with_undo(window, qtbot):  # drag, rotate key, palette drop, undo
    from PySide6.QtCore import QPoint, Qt  # mouse and keys
    ws = _game_ws(window)  # workspace
    v = ws.view3d  # game view
    sc = ws.session.scene  # scene
    bin_ = sc.parts["Out"]  # a bin to move
    v.rig.mode, v.rig.target, v.rig.pitch, v.rig.yaw, v.rig.dist = "orbit", (bin_.x, bin_.y, 0.0), 89.0, 0.0, 4.0  # top view centred on the bin
    v.render_frame()  # draw
    mid = QPoint(v.width() // 2, v.height() // 2)  # bin centre on screen
    qtbot.mousePress(v, Qt.LeftButton, pos=mid)  # grab
    qtbot.mouseMove(v, QPoint(mid.x() + 80, mid.y()))  # drag right (+x on screen with yaw 0)
    qtbot.mouseRelease(v, Qt.LeftButton, pos=QPoint(mid.x() + 80, mid.y()))  # drop
    assert v.selected == "Out" and sc.parts["Out"].x > 6.3  # moved in +x, snapped
    assert round(sc.parts["Out"].x / 0.05, 6) == round(sc.parts["Out"].x / 0.05)  # on the 5 cm grid
    v.selected = "CV1"  # select the belt
    qtbot.keyClick(v, Qt.Key_R)  # rotate
    assert sc.parts["CV1"].axis == "y"  # turned
    qtbot.keyClick(v, Qt.Key_PageUp, Qt.ShiftModifier)  # raise
    assert sc.parts["CV1"].z == pytest.approx(0.1)  # one level step
    qtbot.keyClick(v, Qt.Key_Z, Qt.ControlModifier)  # undo raise
    qtbot.keyClick(v, Qt.Key_Z, Qt.ControlModifier)  # undo rotate
    assert sc.parts["CV1"].axis == "x" and sc.parts["CV1"].z == 0.0  # back
    v.rig.save_bookmark(1)  # two saved cameras
    v.rig.yaw = 45.0  # turn
    v.rig.save_bookmark(2)  # second
    qtbot.keyClick(v, Qt.Key_PageDown)  # first saved camera
    assert v.rig.yaw == 0.0  # bookmark 1
    qtbot.keyClick(v, Qt.Key_PageDown)  # next
    assert v.rig.yaw == 45.0  # bookmark 2
    part = v.on_add("photo_eye", 1.02, 1.49)  # what a palette drop does
    assert part.name in sc.parts and (part.x, part.y) == (1.0, 1.5)  # placed on the grid
    ws.undo()  # Undo button
    assert part.name not in sc.parts  # removed again
    mime = ws.palette.mimeData([ws.palette.item(0)])  # palette drag payload
    assert mime.text() == "axiom-part:conveyor"  # what the 3D view accepts


def test_game_view_runs_fc1_with_physics_and_buttons(window, qtbot):  # Run mode: physics boxes drawn, click a button in 3D
    ws = _game_ws(window)  # workspace
    v = ws.view3d  # game view
    ws.speed.setCurrentIndex(3)  # fast mode
    ws.run_btn.setChecked(True)  # Run
    sc = ws.session.scene  # scene
    assert sc.physics is not None and ws.physics_box.isChecked()  # physics on
    sc.parts["Start_PB"].pressed = True  # start
    ws.advance(0.2)  # scan
    sc.parts["Start_PB"].pressed = False  # release
    ws.advance(15.0)  # run
    assert len(v.box_nodes) >= 3  # boxes drawn from the physics poses
    ws._frame()  # one timer frame
    assert "fidelity Medium" in ws.note.text() and "Bullet" in ws.note.text()  # physics labels on screen
    ws.physics_box.setChecked(False)  # switch to the 2D model while running
    assert sc.physics is None  # off
    ws.advance(1.0)  # still runs
    ws.edit_btn.setChecked(True)  # stop
