"""Full 3D factory view on the Panda3D game engine: lit and shadowed scene, physics boxes, moving
belts, camera modes, picking and editing in 3D. Draws the same Scene the 2D view and the PLC use.

Layout and controls follow the familiar factory-simulator conventions (layout only, no names or
art): right-drag turns the camera, middle-drag pans, wheel zooms; left-click selects and drags
parts in Edit mode and presses buttons in Run mode; W A S D (Q E up/down) move in fly and walk
modes; F fits the cell; C cycles the camera mode; X toggles x-ray; 1 to 4 recall and Ctrl+1 to 4
save camera bookmarks, Page Up/Down switch between them. Edit keys: R rotate, Shift+Page Up/Down change level, Delete, Ctrl+C, Ctrl+V,
Ctrl+D duplicate, Ctrl+Z undo, Ctrl+Y redo. Parts can be dragged in from the palette.

Limits: part shapes are simple stand-ins built from the scene layout (no vendor models); the
scene is rendered off-screen and copied to the widget each frame.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import json  # layout signature
import time  # frame timing
from typing import Any, Callable  # type hints

from PySide6.QtCore import QPointF, Qt, QTimer  # geometry and timers
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # drawing
from PySide6.QtWidgets import QWidget  # base widget

from ..engines import factory_3d as f3  # solids of the scene
from ..engines import factory_sim as fs  # scene model
from ..engines.factory_edit import LEVEL_STEP, SceneEditor, part_centre  # editing commands
from ..ui import game_engine as ge  # Panda3D host
from ..ui.camera_rig import MODES, CameraRig  # camera maths

DYNAMIC = (fs.Pusher, fs.Stopper, fs.RobotArm, fs.LinearAxis, fs.LightTower, fs.Button, fs.PhotoEye, fs.ProximitySensor)  # parts whose look changes while running
LAMP_ON = {"#22C55E", "#F59E0B", "#EF4444"}  # stack light colours when lit
MODE_NAMES = {"orbit": "Orbit", "fly": "Fly", "walk": "Walk", "follow": "Follow box"}  # labels
PART_MIME = "axiom-part:"  # palette drag text prefix


def can_use() -> bool:  # can this PC show the game view (engine installed and started)
    return ge.available() and ge.host() is not None  # engine running


class FactoryGameView(QWidget):  # the 3D view of the cell
    """Drop-in for the old mesh view: rebuild(scene, selected, reframe) then it draws itself."""  # class purpose

    def __init__(self, editor: SceneEditor | None = None) -> None:  # build
        super().__init__()  # widget
        from panda3d.core import AmbientLight, DirectionalLight, NodePath  # scene classes
        self.eng = ge.host()  # engine (caller checked can_use)
        self.setMinimumSize(320, 240)  # usable size
        self.setFocusPolicy(Qt.StrongFocus)  # keyboard for camera and edit keys
        self.setAcceptDrops(True)  # palette drag and drop
        self.setMouseTracking(False)  # only while a button is down
        self.editor = editor  # shared edit commands (set by the workspace)
        self.scene: fs.Scene | None = None  # scene shown
        self.selected: str | None = None  # selected part name
        self.running = False  # Run mode: clicks press buttons instead of editing
        self.on_select: Callable[[str | None], None] | None = None  # workspace callback: selection changed
        self.on_edited: Callable[[], None] | None = None  # workspace callback: layout changed here
        self.on_add: Callable[[str, float, float], Any] | None = None  # workspace callback: part dropped from the palette
        self.rig = CameraRig()  # camera
        self.xray = False  # see-through parts
        self.hint = "Right-drag turn · middle-drag pan · wheel zoom · C camera mode · X x-ray · F fit"  # help line
        self.root = NodePath("factory3d")  # scene root
        shader = self._shader()  # our lighting shader (None on drivers without GLSL)
        if shader is not None:  # GLSL available
            self.root.setShader(shader)  # per-pixel lighting and shadows
        else:  # fixed-function lighting still works
            self.root.setShaderOff()  # no shader
        for k, v in (("use_tex", 0.0), ("shadows_on", 1.0 if self.eng.shadows else 0.0), ("uv_shift", (0.0, 0.0)), ("ambient", (0.42, 0.44, 0.48, 1.0)), ("glow", 0.0)):  # shader defaults
            self.root.setShaderInput(k, v)  # set
        amb = self.root.attachNewNode(AmbientLight("ambient"))  # fixed-function fallback ambient
        amb.node().setColor((0.42, 0.44, 0.48, 1))  # soft grey
        self.root.setLight(amb)  # on
        self.sun = self.root.attachNewNode(DirectionalLight("sun"))  # the sun
        self.sun.node().setColor((0.78, 0.77, 0.74, 1))  # warm white
        self.sun.setPos(-8, -10, 18)  # high and to the side
        self.sun.lookAt(0, 0, 0)  # aim
        if self.eng.shadows:  # shadow map on capable drivers
            self.sun.node().setShadowCaster(True, 2048, 2048)  # 2k shadow map
        self.root.setLight(self.sun)  # on
        self.floor = self.root.attachNewNode("floor")  # floor tiles
        self.static = self.root.attachNewNode("static")  # parts that do not move
        self.dynamic = self.root.attachNewNode("dynamic")  # moving or colour-changing parts
        self.belts = self.root.attachNewNode("belts")  # textured belt tops
        self.items = self.root.attachNewNode("boxes")  # boxes
        self.cube = ge.unit_cube("box")  # shared box mesh
        self.box_nodes: dict[str, Any] = {}  # key -> box node path
        self.belt_nodes: dict[str, Any] = {}  # conveyor -> belt top node
        self.belt_travel: dict[str, float] = {}  # conveyor -> belt travel so far (m), for the scrolling texture
        self.part_nodes: dict[str, Any] = {}  # part -> static node path
        self._sig = ""  # layout signature of the static group
        self._last_time = 0.0  # scene time at the last frame
        self._frame = ((0.0, 0.0, 0.0), (5.0, 2.0, 2.0))  # framing box (m)
        self.view = self.eng.make_view(self.root, 640, 480)  # off-screen buffer
        self.image: QImage | None = None  # last frame
        self._bytes = b""  # keeps the frame's memory alive for QImage
        self.frame_ms = 0.0  # last render time
        self.triangles = 0  # triangles in the scene (status)
        self._press: tuple | None = None  # (button, position, rig copy) at mouse down
        self._drag: dict | None = None  # part drag state
        self._keys: set[int] = set()  # movement keys held
        self.move_timer = QTimer(self)  # smooth fly/walk movement and follow mode
        self.move_timer.setInterval(16)  # about 60 Hz
        self.move_timer.timeout.connect(self._tick_move)  # step the camera
        self._make_floor()  # floor tiles

    # ---- setup ----------------------------------------------------------
    def _shader(self) -> Any:  # GLSL shader, or None on drivers without shaders
        if not self.eng.shaders:  # software renderer
            return None  # fixed-function lighting
        from ..ui import scene_shaders  # shader sources
        return scene_shaders.make()  # shader

    def _make_floor(self, half: float = 30.0) -> None:  # tiled floor quad, 60 m square
        node = _quad("floor", [(-half, -half, 0.0), (half, -half, 0.0), (half, half, 0.0), (-half, half, 0.0)], [(0, 0), (2 * half, 0), (2 * half, 2 * half), (0, 2 * half)])  # one tile per metre
        np = self.floor.attachNewNode(node)  # in the scene
        np.setTexture(ge.checker_texture("floor"))  # tiles
        np.setShaderInput("use_tex", 1.0)  # textured
        from panda3d.core import BitMask32  # collide masks
        np.setCollideMask(BitMask32.allOff())  # clicks on the floor select nothing

    # ---- scene sync -----------------------------------------------------
    def rebuild(self, scene: fs.Scene, selected: str | None = None, reframe: bool = False) -> int:  # sync with the scene and draw; returns the triangle count
        self.scene, self.selected = scene, selected  # remember
        sig = json.dumps(scene.to_dict(), sort_keys=True, default=str)  # layout signature
        if sig != self._sig:  # layout changed (edit, load, undo)
            self._sig = sig  # remember
            self._build_static(scene)  # rebuild fixed parts
        if reframe or self._frame is None:  # framing from the layout
            lo, hi = f3.extents(scene)  # millimetres
            self._frame = (tuple(v / 1000 for v in lo), tuple(v / 1000 for v in hi))  # metres
        self._build_dynamic(scene)  # moving parts as they are now
        self._sync_boxes(scene)  # boxes
        self._sync_belts(scene)  # belt texture scroll
        for name, np in self.part_nodes.items():  # selection tint on fixed parts
            np.setColorScale((1.35, 1.35, 1.35, 1.0) if name == selected else (1, 1, 1, 1))  # lighter when selected
        self.render_frame()  # draw
        return self.triangles  # size

    def _add_bodies(self, parent: Any, bodies: list[f3.Body], tint: str | None) -> int:  # one node path per part, one child per solid
        tris = 0  # count
        groups: dict[str, Any] = {}  # part -> node path
        for b in bodies:  # each solid
            np = groups.get(b.part)  # part group
            if np is None:  # first solid of this part
                np = parent.attachNewNode(b.part or "item")  # group
                np.setTag("part", b.part)  # for picking
                groups[b.part] = np  # remember
            colour = QColor(b.colour)  # base colour
            if tint and b.part == tint:  # selected moving part
                colour = colour.lighter(135)  # highlight
            child = np.attachNewNode(ge.mesh_node(b.solid.name, b.solid.faces, (colour.redF(), colour.greenF(), colour.blueF(), 1.0), scale=0.001))  # mesh in metres
            if b.colour in LAMP_ON and "_lamp" in b.solid.name:  # lit lamp
                child.setShaderInput("glow", 1.0)  # shines
            tris += sum(len(f) - 2 for f in b.solid.faces)  # triangles
        self._last_groups = groups  # for the caller
        return tris  # count

    def _build_static(self, scene: fs.Scene) -> None:  # parts that do not move or change colour
        self.static.getChildren().detach()  # clear
        names = [p.name for p in scene.parts.values() if not isinstance(p, DYNAMIC)]  # fixed parts
        bodies = [b for b in f3.bodies(scene, include_boxes=False, parts=names) if not b.solid.name.endswith("_belt")]  # belt tops are drawn textured
        self.static_tris = self._add_bodies(self.static, bodies, None)  # build
        self.part_nodes = dict(self._last_groups)  # part -> node
        for np in list(self.belt_nodes.values()):  # old belt tops
            np.removeNode()  # gone
        self.belt_nodes.clear()  # forget
        for c in scene.of(fs.Conveyor):  # each belt: a textured top that scrolls with the belt
            x0, y0, lx, ly = f3._belt_rect(c)  # footprint
            z = f3.BELT_Z + c.z  # belt top
            pts = [(x0 + 0.01, y0 + 0.01, z), (x0 + lx - 0.01, y0 + 0.01, z), (x0 + lx - 0.01, y0 + ly - 0.01, z), (x0 + 0.01, y0 + ly - 0.01, z)]  # corners
            u = c.length * 10.0  # one cleat every 10 cm
            uvs = [(0, 0), (u, 0), (u, 1), (0, 1)] if c.axis == "x" else [(0, 0), (0, 1), (u, 1), (u, 0)]  # texture runs along the belt
            np = self.belts.attachNewNode(_quad(f"{c.name}_top", pts, uvs))  # quad
            np.setTexture(ge.stripe_texture(f"{c.name}_tex"))  # rubber with cleats
            np.setShaderInput("use_tex", 1.0)  # textured
            np.setTag("part", c.name)  # pick the belt
            self.belt_nodes[c.name] = np  # remember
        self._apply_xray()  # keep x-ray state

    def _build_dynamic(self, scene: fs.Scene) -> None:  # moving parts, rebuilt every frame (a few dozen solids)
        self.dynamic.getChildren().detach()  # clear
        names = [p.name for p in scene.parts.values() if isinstance(p, DYNAMIC)]  # moving parts
        tris = self._add_bodies(self.dynamic, f3.bodies(scene, include_boxes=False, parts=names), self.selected)  # build
        self.triangles = getattr(self, "static_tris", 0) + tris  # total
        self._apply_xray()  # keep x-ray state

    def _sync_boxes(self, scene: fs.Scene) -> None:  # one cube per box, posed from physics (or from the 2D model)
        from panda3d.core import Quat  # orientation
        want: dict[str, tuple] = {}  # key -> (box, centre, quaternion)
        for b in scene.boxes:  # boxes on the line
            want[str(b.id)] = (b, *f3.box_pose(scene, b))  # pose
        if scene.physics is not None:  # boxes lying in bins or on the floor
            for b, centre, q in scene.physics.resting_poses():  # each
                want[f"r{b.id}"] = (b, centre, q)  # pose
        for key in [k for k in self.box_nodes if k not in want]:  # boxes that left
            self.box_nodes.pop(key).removeNode()  # gone
        for key, (b, centre, q) in want.items():  # each box
            np = self.box_nodes.get(key)  # node
            if np is None:  # new box
                np = self.items.attachNewNode("box")  # holder
                np.attachNewNode(self.cube)  # shared mesh
                np.setTag("box", str(b.id))  # for picking and follow
                c = QColor(f3.box_colour(b))  # colour by kind
                np.setColor(c.redF(), c.greenF(), c.blueF(), 1.0)  # tint
                self.box_nodes[key] = np  # remember
            np.setScale(b.size, b.size, b.height())  # size
            np.setPos(*centre)  # position
            np.setQuat(Quat(*q))  # orientation (tipped boxes)
        self.triangles += 12 * len(want)  # boxes

    def _sync_belts(self, scene: fs.Scene) -> None:  # belt cleats move with the belt speed
        dt = max(0.0, scene.time - self._last_time) if scene.time >= self._last_time else 0.0  # simulated time since the last frame
        self._last_time = scene.time  # remember
        for c in scene.of(fs.Conveyor):  # each belt
            self.belt_travel[c.name] = (self.belt_travel.get(c.name, 0.0) + c.v * dt) % 0.1  # travel modulo one cleat
            np = self.belt_nodes.get(c.name)  # top
            if np is not None:  # drawn
                shift = -self.belt_travel[c.name] * 10.0  # texture units (one cleat = one unit)
                np.setShaderInput("uv_shift", (shift, 0.0) if c.axis == "x" else (0.0, shift))  # scroll

    def _apply_xray(self) -> None:  # see-through parts so boxes inside machines show
        from panda3d.core import TransparencyAttrib  # alpha blending
        for group in (self.static, self.dynamic, self.belts):  # every part group
            if self.xray:  # see-through
                group.setTransparency(TransparencyAttrib.MAlpha)  # blend
                group.setAlphaScale(0.3)  # 30 % opaque
                group.setDepthWrite(False)  # boxes behind still draw
            else:  # solid
                group.clearTransparency()  # opaque
                group.clearColorScale()  # full alpha
                group.clearDepthWrite()  # normal depth
        for name, np in self.part_nodes.items():  # keep the selection tint
            if name == self.selected:  # selected
                np.setColorScale((1.35, 1.35, 1.35, 1.0))  # tint

    # ---- drawing --------------------------------------------------------
    def render_frame(self) -> None:  # place the camera, render, copy the picture
        if self.scene is not None and self.rig.mode == "follow":  # follow a box
            box = next((b for b in self.scene.boxes if b.id == self.rig.follow_id), None) or (self.scene.boxes[-1] if self.scene.boxes else None)  # the followed box, or the newest
            if box is not None:  # something to follow
                self.rig.follow_id = box.id  # keep following it
                centre, _ = f3.box_pose(self.scene, box)  # where it is
                self.rig.follow(centre)  # glide towards it
        dpr = self.devicePixelRatioF()  # high-DPI screens
        self.view.resize(int(self.width() * dpr), int(self.height() * dpr))  # buffer matches the widget
        self.view.set_fov(self.rig.fov)  # lens
        self.view.place(self.rig.eye(), self.rig.look_at())  # camera
        lo, hi = self._frame  # cell box
        if self.eng.shadows:  # shadow camera covers the cell
            cx, cy = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2  # centre
            span = max(hi[0] - lo[0], hi[1] - lo[1], 4.0) + 3.0  # size with margin
            self.sun.setPos(cx - 8, cy - 10, 18)  # keep the angle
            self.sun.lookAt(cx, cy, 0)  # aim at the cell
            lens = self.sun.node().getLens()  # shadow lens
            lens.setFilmSize(span * 1.3, span * 1.3)  # whole cell
            lens.setNearFar(1.0, 60.0)  # depth range
        t0 = time.perf_counter()  # timing
        self.eng.render()  # draw
        got = self.view.image_bytes()  # picture
        self.frame_ms = (time.perf_counter() - t0) * 1000.0  # time taken
        if got is not None:  # have a frame
            self._bytes, w, h = got  # keep the memory
            self.image = QImage(self._bytes, w, h, QImage.Format_RGBA8888)  # wrap
            self.image.setDevicePixelRatio(dpr)  # crisp on high-DPI
        self.update()  # repaint

    def paintEvent(self, _ev) -> None:  # show the frame and a small status overlay
        p = QPainter(self)  # painter
        if self.image is not None:  # frame ready
            p.drawImage(0, 0, self.image)  # picture
        p.setFont(QFont("Segoe UI", 9))  # small text
        sc = self.scene  # scene
        phys = "Physics: " + (sc.fidelity()[0] + " (Bullet)" if sc is not None and sc.physics is not None else "off (2D model)") if sc is not None else ""  # physics line
        lines = [f"Camera: {MODE_NAMES[self.rig.mode]}" + ("  ·  X-ray" if self.xray else ""), phys, f"{self.frame_ms:.1f} ms/frame  ·  {self.triangles} triangles"]  # status
        if self.selected:  # selection
            lines.append(f"Selected: {self.selected}" + ("" if self.running else "  (R rotate · Shift+PgUp/PgDn level · Del)"))  # selection line
        p.fillRect(6, 6, 330, 16 * len(lines) + 8, QColor(15, 18, 24, 150))  # backing
        p.setPen(QColor("#F3F4F6"))  # text colour
        for i, line in enumerate(lines):  # each line
            p.drawText(12, 20 + 16 * i, line)  # draw
        p.setPen(QColor(20, 24, 30))  # hint colour
        p.drawText(8, self.height() - 8, self.hint)  # help
        p.end()  # done

    def resizeEvent(self, ev) -> None:  # new buffer size
        super().resizeEvent(ev)  # base
        if self.scene is not None:  # have something to draw
            self.render_frame()  # redraw at the new size

    # ---- camera ---------------------------------------------------------
    def set_view(self, name: str, *_args: Any) -> None:  # Top, Front, Side, Iso (old view passed yaw and pitch too)
        self.rig.named({"Isometric": "Iso"}.get(name, name), *self._frame)  # named view of the cell
        self.render_frame()  # draw

    def set_camera_mode(self, mode: str) -> None:  # orbit, fly, walk or follow
        self.rig.set_mode(mode)  # switch
        if mode == "follow" and self.selected_box() is not None:  # a box was clicked
            self.rig.follow_id = self.selected_box()  # follow it
        self.move_timer.start() if mode == "follow" else self.move_timer.stop()  # follow needs frames even in Edit
        self.render_frame()  # draw

    def selected_box(self) -> int | None:  # box last clicked (follow target)
        return getattr(self, "_box_click", None)  # id or None

    def fit(self) -> None:  # F: whole cell in view
        self.rig.fit(*self._frame)  # frame it
        self.render_frame()  # draw

    def set_xray(self, on: bool) -> None:  # X
        self.xray = on  # remember
        self._apply_xray()  # apply
        self.render_frame()  # draw

    # ---- picking --------------------------------------------------------
    def pick(self, pos: QPointF) -> tuple[str | None, int | None, tuple[float, float, float] | None]:  # (part, box id, hit point) under a widget point
        from panda3d.core import CollisionHandlerQueue, CollisionNode, CollisionRay, CollisionTraverser, GeomNode, Point3, Vec3  # collision classes
        w, h = max(1, self.width()), max(1, self.height())  # size
        nx, ny = pos.x() / w * 2 - 1, 1 - pos.y() / h * 2  # normalised device coordinates
        origin, direction = self.rig.ray(nx, ny, w / h)  # ray from the camera
        ray = CollisionRay(Point3(*origin), Vec3(*direction))  # ray solid
        cn = CollisionNode("pick")  # holder
        cn.addSolid(ray)  # add
        cn.setFromCollideMask(GeomNode.getDefaultCollideMask())  # test against visible geometry
        cn.setIntoCollideMask(0)  # nothing hits the ray
        rnp = self.root.attachNewNode(cn)  # in the scene
        q = CollisionHandlerQueue()  # results
        trav = CollisionTraverser("pick")  # traverser
        trav.addCollider(rnp, q)  # ray
        trav.traverse(self.root)  # test
        rnp.removeNode()  # clean up
        if q.getNumEntries() == 0:  # nothing
            return None, None, None  # miss
        q.sortEntries()  # nearest first
        e = q.getEntry(0)  # nearest
        hit = e.getSurfacePoint(self.root)  # world point
        into = e.getIntoNodePath()  # what was hit
        box = into.getNetTag("box")  # a box?
        part = into.getNetTag("part") or None  # a part?
        return part, (int(box) if box else None), (hit.x, hit.y, hit.z)  # result

    def ground_point(self, pos: QPointF, z: float = 0.0) -> tuple[float, float] | None:  # floor (or plane at height z) under a widget point
        w, h = max(1, self.width()), max(1, self.height())  # size
        origin, direction = self.rig.ray(pos.x() / w * 2 - 1, 1 - pos.y() / h * 2, w / h)  # ray
        return CameraRig.ground_hit(origin, direction, z)  # plane hit

    # ---- mouse ----------------------------------------------------------
    def mousePressEvent(self, ev) -> None:  # select, drag, press, or start a camera move
        self.setFocus()  # keys come here
        self._press = (ev.button(), ev.position(), None)  # remember
        if ev.button() != Qt.LeftButton or self.scene is None:  # camera buttons
            return  # handled in move
        part, box, hit = self.pick(ev.position())  # what is under the mouse
        self._box_click = box  # follow target
        self.selected = part  # select (None clears)
        if self.on_select:  # tell the workspace (2D view and properties)
            self.on_select(part)  # sync
        if part and self.running:  # Run mode: operate push buttons
            p = self.scene.parts.get(part)  # part
            if isinstance(p, fs.Button):  # button
                p.pressed = (not p.pressed) if p.latching else True  # press
        elif part and self.editor is not None and hit is not None:  # Edit mode: start dragging
            self.editor.begin()  # one undo step for the whole drag
            cx, cy = part_centre(self.scene.parts[part])  # part centre
            self._drag = {"name": part, "z": hit[2], "off": (cx - hit[0], cy - hit[1]), "before": self.editor.undo_stack[-1]}  # drag state
        self.rebuild(self.scene, self.selected)  # redraw with the tint

    def mouseMoveEvent(self, ev) -> None:  # drag part or move camera
        if self._press is None:  # no button
            return  # nothing
        button, last, _ = self._press  # start
        pos = ev.position()  # now
        dx, dy = pos.x() - last.x(), pos.y() - last.y()  # pixels moved
        self._press = (button, pos, None)  # next delta from here
        if button == Qt.RightButton:  # turn
            self.rig.turn(dx * 0.3, dy * 0.3)  # degrees
        elif button == Qt.MiddleButton:  # pan
            k = self.rig.dist * 0.0015 if self.rig.mode in ("orbit", "follow") else 0.01  # metres per pixel
            self.rig.pan(dx * k, dy * k)  # slide
        elif button == Qt.LeftButton and self._drag and not self.running and self.scene is not None:  # move the part
            g = self.ground_point(pos, self._drag["z"])  # point at the grab height
            if g is not None:  # on screen
                ox, oy = self._drag["off"]  # grab offset
                self.editor.move_to(self._drag["name"], g[0] + ox, g[1] + oy, use_snap=not (ev.modifiers() & Qt.ShiftModifier))  # Shift = free move
                if self.on_edited:  # tell the workspace
                    self.on_edited()  # 2D view and properties follow
        else:  # left drag on empty space orbits too (laptop touchpads)
            self.rig.turn(dx * 0.3, dy * 0.3)  # degrees
        self.rebuild(self.scene, self.selected) if self.scene is not None else None  # draw

    def mouseReleaseEvent(self, _ev) -> None:  # end drag, release momentary buttons
        if self._drag and self.editor is not None and self.scene is not None:  # a drag ended
            if self.scene.to_dict() == self._drag["before"]:  # nothing moved
                self.editor.undo_stack.pop()  # no empty undo step
        self._drag, self._press = None, None  # done
        if self.scene is not None:  # momentary buttons
            for b in self.scene.of(fs.Button):  # each
                if not b.latching:  # spring return
                    b.pressed = False  # released

    def wheelEvent(self, ev) -> None:  # zoom
        self.rig.zoom(ev.angleDelta().y() / 120.0)  # notches
        if self.scene is not None:  # draw
            self.rebuild(self.scene, self.selected)  # redraw

    # ---- keyboard -------------------------------------------------------
    def keyPressEvent(self, ev) -> None:  # camera and edit keys
        k, mods = ev.key(), ev.modifiers()  # key and modifiers
        ctrl = bool(mods & Qt.ControlModifier)  # Ctrl held
        if k in (Qt.Key_W, Qt.Key_A, Qt.Key_S, Qt.Key_D, Qt.Key_Q, Qt.Key_E) and not ctrl:  # movement
            self._keys.add(k)  # held
            self.move_timer.start()  # move smoothly
            return  # done
        if Qt.Key_1 <= k <= Qt.Key_4:  # bookmarks
            slot = k - Qt.Key_0  # 1..4
            self.rig.save_bookmark(slot) if ctrl else self.rig.recall_bookmark(slot)  # save or recall
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown) and not (mods & Qt.ShiftModifier):  # switch saved cameras (familiar Page Up/Down)
            self._cycle_bookmark(1 if k == Qt.Key_PageDown else -1)  # next or previous
        elif k == Qt.Key_F:  # fit
            self.rig.fit(*self._frame)  # frame
        elif k == Qt.Key_C and not ctrl:  # next camera mode
            self.set_camera_mode(MODES[(MODES.index(self.rig.mode) + 1) % len(MODES)])  # cycle
        elif k == Qt.Key_X and not ctrl:  # x-ray
            self.set_xray(not self.xray)  # toggle
        elif self.editor is not None and not self.running and self.scene is not None:  # edit keys (Edit mode only)
            if not self._edit_key(k, ctrl, bool(mods & Qt.ShiftModifier)):  # not an edit key
                super().keyPressEvent(ev)  # let the workspace see it
                return  # done
            if self.on_edited:  # tell the workspace
                self.on_edited()  # refresh
        else:  # anything else
            super().keyPressEvent(ev)  # pass on
            return  # done
        if self.scene is not None:  # redraw
            self.rebuild(self.scene, self.selected)  # draw

    def _edit_key(self, k: int, ctrl: bool, shift: bool) -> bool:  # one edit command; False when the key is not an edit key
        ed, sel = self.editor, self.selected  # editor and selection
        has = sel is not None and sel in self.scene.parts  # valid selection
        if ctrl and k == Qt.Key_Z:  # undo
            ed.undo()  # back
        elif ctrl and (k == Qt.Key_Y or (shift and k == Qt.Key_Z)):  # redo
            ed.redo()  # forward
        elif ctrl and k == Qt.Key_C and has:  # copy
            ed.copy([sel])  # clipboard
        elif ctrl and k == Qt.Key_V and ed.clipboard:  # paste
            ed.begin()  # undo step
            made = ed.paste()  # new parts
            self.selected = made[-1] if made else sel  # select the copy
        elif ctrl and k == Qt.Key_D and has:  # duplicate
            ed.begin()  # undo step
            ed.copy([sel])  # clipboard
            made = ed.paste()  # copy
            self.selected = made[-1] if made else sel  # select the copy
        elif k == Qt.Key_R and has and not ctrl:  # rotate
            ed.begin()  # undo step
            ed.rotate(sel)  # quarter turn
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown) and has and shift:  # Shift+Page Up/Down: level (plain Page Up/Down switch cameras)
            ed.begin()  # undo step
            ed.raise_by(sel, LEVEL_STEP if k == Qt.Key_PageUp else -LEVEL_STEP)  # up or down
        elif k == Qt.Key_Delete and has:  # delete
            ed.begin()  # undo step
            ed.delete([sel])  # gone
            self.selected = None  # nothing selected
        else:  # not ours
            return False  # pass on
        if self.on_select:  # selection may have changed
            self.on_select(self.selected)  # sync
        return True  # handled

    def _cycle_bookmark(self, step: int) -> None:  # next or previous saved camera
        slots = sorted(self.rig.bookmarks)  # saved slots
        if not slots:  # none
            return  # nothing
        cur = getattr(self, "_bm", slots[0] - step)  # last used
        later = [s for s in slots if (s > cur if step > 0 else s < cur)]  # in that direction
        self._bm = (later[0] if step > 0 else later[-1]) if later else (slots[0] if step > 0 else slots[-1])  # wrap around
        self.rig.recall_bookmark(self._bm)  # go there

    def keyReleaseEvent(self, ev) -> None:  # movement key up
        self._keys.discard(ev.key())  # released
        if not self._keys and self.rig.mode != "follow":  # nothing held
            self.move_timer.stop()  # idle

    def _tick_move(self) -> None:  # held keys move the camera; follow mode keeps drawing
        step = 0.06 if self.rig.mode != "walk" else 0.045  # metres per tick (about 3.6 and 2.7 m/s)
        ahead = (Qt.Key_W in self._keys) - (Qt.Key_S in self._keys)  # forwards
        side = (Qt.Key_D in self._keys) - (Qt.Key_A in self._keys)  # sideways
        up = (Qt.Key_E in self._keys) - (Qt.Key_Q in self._keys)  # up and down (fly)
        if ahead or side or up:  # moving
            self.rig.move(ahead * step, side * step, up * step)  # move
        if self.scene is not None:  # draw
            self.rebuild(self.scene, self.selected)  # redraw

    # ---- drag and drop from the palette --------------------------------
    def dragEnterEvent(self, ev) -> None:  # accept parts from the palette
        if ev.mimeData().hasText() and ev.mimeData().text().startswith(PART_MIME) and not self.running:  # one of ours, in Edit mode
            ev.acceptProposedAction()  # allow
        else:  # anything else
            ev.ignore()  # refuse

    def dragMoveEvent(self, ev) -> None:  # keep accepting while moving
        self.dragEnterEvent(ev)  # same rule

    def dropEvent(self, ev) -> None:  # place the part where it was dropped
        kind = ev.mimeData().text()[len(PART_MIME):]  # part type
        g = self.ground_point(ev.position())  # floor point
        if g is None or kind not in fs.PART_TYPES or self.on_add is None:  # off the floor or unknown
            ev.ignore()  # refuse
            return  # done
        part = self.on_add(kind, g[0], g[1])  # workspace adds it (with undo)
        self.selected = getattr(part, "name", None)  # select it
        if self.on_select:  # sync
            self.on_select(self.selected)  # 2D and properties
        ev.acceptProposedAction()  # done

    def close_view(self) -> None:  # free the GPU buffer
        self.move_timer.stop()  # no more frames
        self.view.close()  # buffer
        self.root.removeNode()  # scene


def _quad(name: str, pts: list[tuple[float, float, float]], uvs: list[tuple[float, float]]) -> Any:  # textured quad facing up (+z)
    from panda3d.core import Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat, GeomVertexWriter  # geometry classes
    vdata = GeomVertexData(name, GeomVertexFormat.getV3n3c4t2(), Geom.UHStatic)  # position, normal, colour, uv
    vw, nw, cw, tw = (GeomVertexWriter(vdata, c) for c in ("vertex", "normal", "color", "texcoord"))  # writers
    for p, uv in zip(pts, uvs):  # corners
        vw.addData3(*p)  # position
        nw.addData3(0, 0, 1)  # up
        cw.addData4(1, 1, 1, 1)  # white (texture gives the colour)
        tw.addData2(*uv)  # texture coordinate
    tris = GeomTriangles(Geom.UHStatic)  # two triangles
    tris.addVertices(0, 1, 2)  # first
    tris.addVertices(0, 2, 3)  # second
    geom = Geom(vdata)  # geometry
    geom.addPrimitive(tris)  # triangles
    node = GeomNode(name)  # node
    node.addGeom(geom)  # attach
    return node  # GeomNode
