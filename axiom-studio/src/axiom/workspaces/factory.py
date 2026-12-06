"""Factory scene workspace: parts palette, top-down 2D scene and 3D view with Edit/Run toggle, tag panel.

Layout follows Factory I/O conventions (layout only): parts palette as a picture grid on the
left, the scene in the centre with an Edit / Run toggle at the top, and a tag panel for sensors
and actuators on the right. Run drives the scene from the PLC simulator on one clock, paced to
the wall clock (real time) or as fast as the PC can go. The 3D view and the 2D view draw the
same scene object, so they always agree.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # arm drawing
from dataclasses import fields  # property editor
from pathlib import Path  # file paths

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer  # geometry and timer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap  # drawing

from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFormLayout, QHBoxLayout, QLabel, QSplitter,  # widgets
                               QLineEdit, QListWidget, QListWidgetItem,  # list
                               QPushButton, QRadioButton, QTableWidget,  # more
                               QTableWidgetItem, QWidget)  # more

from ..engines import factory_3d as f3  # 3D model and STEP export
from ..engines import factory_sim as fs  # scene model
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .factory_cell import load_factory_cell, session_for  # shared session
from ..engines.factory_edit import SceneEditor  # edit commands with undo (2D and 3D views)
from .factory_view3d import FactoryView3D  # simple 3D view (fallback when the game engine cannot start)

COLOURS = {"conveyor": "#4B5563", "emitter": "#38BDF8", "photo_eye": "#FACC15", "proximity": "#A78BFA",  # part colours
           "pusher": "#F97316", "bin": "#334155", "light_tower": "#84CC16", "button": "#F87171", "robot_arm": "#22D3EE",  # more
           "capacitive": "#34D399", "distance": "#2DD4BF", "vision": "#E879F9", "scale": "#94A3B8", "encoder": "#F472B6",  # sensors
           "stopper": "#EF4444", "linear_axis": "#60A5FA"}  # actuators
PALETTE = [("conveyor", "Belt conveyor"), ("emitter", "Emitter"), ("photo_eye", "Photo-eye"), ("proximity", "Inductive sensor"),  # parts
           ("capacitive", "Capacitive sensor"), ("distance", "Distance sensor"), ("vision", "Vision sensor"), ("scale", "Scale"),  # sensors
           ("encoder", "Belt encoder"), ("stopper", "Stopper"), ("pusher", "Pusher"), ("linear_axis", "Servo axis + gripper"),  # actuators
           ("bin", "Bin"), ("robot_arm", "SCARA arm"), ("light_tower", "Stack light"), ("button", "Push button")]  # more
CAMERA_MODES = [("Orbit", "orbit"), ("Fly", "fly"), ("Walk", "walk"), ("Follow box", "follow")]  # camera choices for the game view
SPEEDS = [("Real time (1x)", 1.0), ("Half speed (0.5x)", 0.5), ("Double speed (2x)", 2.0), ("Fast (not paced)", 0.0)]  # clock choices


def palette_icon(kind: str) -> QIcon:  # our own simple pictures (no vendor art)
    pm = QPixmap(48, 48)  # canvas
    pm.fill(QColor("#15181E"))  # background
    p = QPainter(pm)  # painter
    p.setRenderHint(QPainter.Antialiasing)  # smooth
    p.setPen(QPen(QColor(COLOURS[kind]), 3))  # outline
    if kind == "conveyor":  # belt
        p.drawRoundedRect(4, 16, 40, 16, 8, 8)  # belt
    elif kind in ("photo_eye", "proximity", "button", "capacitive", "distance", "vision", "encoder"):  # round devices
        p.drawEllipse(14, 14, 20, 20)  # circle
    elif kind == "pusher":  # cylinder
        p.drawRect(6, 18, 22, 12)  # body
        p.drawLine(28, 24, 42, 24)  # rod
    elif kind == "robot_arm":  # arm
        p.drawLine(10, 40, 22, 20)  # upper arm
        p.drawLine(22, 20, 40, 14)  # forearm
    elif kind == "light_tower":  # stack light
        p.drawRect(18, 6, 12, 36)  # column
    elif kind == "linear_axis":  # rail and carriage
        p.drawLine(4, 16, 44, 16)  # rail
        p.drawRect(18, 12, 12, 10)  # carriage
        p.drawLine(24, 22, 24, 40)  # gripper
    elif kind == "stopper":  # blade
        p.drawRect(20, 8, 8, 32)  # blade
    else:  # bin, emitter
        p.drawRect(10, 10, 28, 28)  # square
    p.end()  # done
    return QIcon(pm)  # icon


class PaletteList(QListWidget):  # parts catalogue that can be dragged into the 3D view
    def mimeData(self, items):  # drag data: "axiom-part:<kind>"
        from PySide6.QtCore import QMimeData  # drag payload
        data = QMimeData()  # payload
        if items:  # one part type
            data.setText("axiom-part:" + items[0].data(Qt.UserRole))  # type name
        return data  # payload


class SceneView(QWidget):  # top-down drawing of the cell
    """Draws parts and boxes; drag parts in Edit mode; click buttons in Run mode."""  # class purpose

    def __init__(self, ws: "Workspace") -> None:  # build
        super().__init__()  # Qt setup
        self.ws = ws  # owning workspace
        self.setMinimumSize(600, 360)  # room
        self.drag: str | None = None  # part being dragged
        self.selected: str | None = None  # selected part

    @property  # scene shortcut
    def scene(self) -> fs.Scene:  # shared scene
        return self.ws.session.scene  # from the session

    def _xf(self) -> tuple[float, float, float]:  # scale and offset so every part fits
        xs, ys = [-1.0, 7.0], [-1.5, 1.5]  # default extents (m)
        for p in self.scene.parts.values():  # each part
            if isinstance(p, fs.Conveyor) and p.axis == "y":  # belt along y
                xs.append(p.x)  # x extent
                ys += [p.y, p.y + p.length]  # y extent
            elif isinstance(p, fs.LinearAxis):  # rail
                ex, ey = (p.x + p.stroke, p.y) if p.axis == "x" else (p.x, p.y + p.stroke)  # rail end
                xs += [p.x, ex]  # x extent
                ys += [p.y, ey]  # y extent
            else:  # everything else
                xs += [p.x, p.x + getattr(p, "length", 0)]  # x extent
                ys.append(p.y)  # y extent
        w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1  # size with margin
        s = min(self.width() / w, self.height() / h)  # pixels per metre
        return s, min(xs) - 0.5, max(ys) + 0.5  # scale, left, top

    def to_px(self, x: float, y: float) -> QPointF:  # metres -> pixels (y up)
        s, x0, y0 = self._xf()  # transform
        return QPointF((x - x0) * s, (y0 - y) * s)  # point

    def to_m(self, px: QPointF) -> tuple[float, float]:  # pixels -> metres
        s, x0, y0 = self._xf()  # transform
        return px.x() / s + x0, y0 - px.y() / s  # metres

    def paintEvent(self, _ev) -> None:  # draw
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#15181E"))  # floor
        s, _, _ = self._xf()  # scale
        tags = self.scene.tags  # values
        for part in self.scene.parts.values():  # parts
            col = QColor(COLOURS.get(part.kind, "#888"))  # colour
            pen = QPen(QColor("#FFFFFF") if part.name == self.selected else col, 2)  # outline
            p.setPen(pen)  # set
            c = self.to_px(part.x, part.y)  # centre in pixels
            if isinstance(part, fs.Conveyor):  # belt rectangle
                x0, y0, lx, ly = f3._belt_rect(part)  # footprint
                tl = self.to_px(x0, y0 + ly)  # top left
                p.fillRect(QRectF(tl.x(), tl.y(), lx * s, ly * s), QColor("#262B33"))  # belt
                p.drawRect(QRectF(tl.x(), tl.y(), lx * s, ly * s))  # outline
                a0, a1 = self.to_px(*part.point(0.2)), self.to_px(*part.point(min(0.5, part.length)))  # direction arrow
                p.drawLine(a0, a1)  # arrow shaft
            elif isinstance(part, fs.Bin):  # bin
                tl = self.to_px(part.x - part.w / 2, part.y + part.h / 2)  # top left
                p.drawRect(QRectF(tl.x(), tl.y(), part.w * s, part.h * s))  # outline
                n = sum(self.scene.collected.get(part.name, {}).values())  # count
                p.drawText(tl + QPointF(4, 14), f"{part.name}: {n}")  # label
            elif isinstance(part, fs.Pusher):  # plate
                face = self.to_px(part.x, part.face_y())  # plate face
                p.drawLine(QPointF(face.x() - part.plate * s / 2, face.y()), QPointF(face.x() + part.plate * s / 2, face.y()))  # plate
                p.drawLine(c, face)  # rod
            elif isinstance(part, fs.RobotArm):  # arm links from the joint angles (forward kinematics)
                e = self.to_px(*part.elbow_point())  # elbow
                p.drawLine(c, e)  # upper arm
                p.drawLine(e, self.to_px(part.tool_x, part.tool_y))  # forearm
                p.drawEllipse(c, 8, 8)  # base
                p.setPen(QPen(QColor("#334155"), 1, Qt.DashLine))  # reach circle
                r = (part.link1 + part.link2) * s  # outer reach in pixels
                p.drawEllipse(c, r, r)  # work envelope
                if part.phase == "fault":  # reach or limit error
                    p.setPen(QColor("#EF4444"))  # red
                    p.drawText(c + QPointF(9, 12), "FAULT")  # mark
            elif isinstance(part, fs.LinearAxis):  # rail and carriage
                ex, ey = (part.x + part.stroke, part.y) if part.axis == "x" else (part.x, part.y + part.stroke)  # rail end
                p.drawLine(c, self.to_px(ex, ey))  # rail
                cc = self.to_px(*part.carriage())  # carriage
                p.drawRect(QRectF(cc.x() - 6, cc.y() - 6, 12, 12))  # carriage
            elif isinstance(part, fs.Scale):  # plate outline
                tl = self.to_px(part.x - part.w / 2, part.y + part.h / 2)  # top left
                p.drawRect(QRectF(tl.x(), tl.y(), part.w * s, part.h * s))  # plate
            elif isinstance(part, fs.Stopper):  # blade across the belt
                p.setPen(QPen(QColor("#EF4444") if part.up else QColor("#7F1D1D"), 4))  # thick when up
                p.drawLine(c + QPointF(0, -10), c + QPointF(0, 10))  # blade
            elif isinstance(part, fs.LightTower):  # three lamps
                for k, (tag, lamp) in enumerate(((part.red_tag, "#EF4444"), (part.amber_tag, "#F59E0B"), (part.green_tag, "#22C55E"))):  # each lamp
                    on = bool(tags.get(tag, False))  # lit?
                    p.setBrush(QColor(lamp) if on else QColor("#2A2F38"))  # fill
                    p.drawEllipse(c + QPointF(0, k * 14), 6, 6)  # lamp
                p.setBrush(Qt.NoBrush)  # reset
            else:  # sensors, emitter, button
                on = bool(tags.get(getattr(part, "tag", ""), False)) if getattr(part, "tag", "") else False  # output state (analog sensors: non-zero)
                if isinstance(part, fs.Button):  # button pressed state
                    on = part.pressed  # pressed
                p.setBrush(col if on else Qt.NoBrush)  # filled when active
                p.drawEllipse(c, 7, 7)  # marker
                p.setBrush(Qt.NoBrush)  # reset
            p.setPen(QColor("#A9B1BF"))  # label colour
            if not isinstance(part, fs.Bin):  # bins have their own label
                p.drawText(c + QPointF(9, -9), part.name)  # name
        for b in self.scene.boxes:  # boxes
            tl = self.to_px(b.x - b.size / 2, b.y + b.size / 2)  # top left
            p.fillRect(QRectF(tl.x(), tl.y(), b.size * s, b.size * s), QColor("#9CA3AF" if b.kind == "metal" else "#D97706"))  # metal grey, plastic brown
        p.setPen(QColor("#A9B1BF"))  # footer colour
        p.drawText(8, self.height() - 8, f"t = {self.scene.time:.1f} s   boxes in: {self.scene.emitted}   dropped: {self.scene.dropped}   Fidelity {self.scene.fidelity()[0]}" + ("" if self.scene.physics is not None else f": {fs.LIMITS}"))  # status line (physics limits are in the note under the views)
        p.end()  # done

    def part_at(self, pos: QPointF) -> str | None:  # part under the mouse
        x, y = self.to_m(pos)  # metres
        best, dist = None, 0.35  # nearest within 35 cm
        for part in self.scene.parts.values():  # each part
            px, py = part.point(part.length / 2) if isinstance(part, fs.Conveyor) else (part.x, part.y)  # centre (belts: middle of the belt)
            d = math.hypot(px - x, py - y)  # distance
            if d < dist:  # closer
                best, dist = part.name, d  # remember
        return best  # name or None

    def mousePressEvent(self, ev) -> None:  # select, drag or press
        name = self.part_at(ev.position())  # part under the mouse
        self.selected = name  # select it
        if name and self.ws.running:  # Run mode: operate buttons
            part = self.scene.parts[name]  # part
            if isinstance(part, fs.Button):  # button
                part.pressed = not part.pressed if part.latching else True  # press
        elif name:  # Edit mode: start dragging
            self.drag = name  # drag it
            self.ws.editor.begin()  # one undo step per drag
        self.ws.show_props(name)  # inspector
        self.update()  # redraw

    def mouseMoveEvent(self, ev) -> None:  # drag a part (Edit mode)
        if self.drag and not self.ws.running:  # dragging
            x, y = self.to_m(ev.position())  # metres
            part = self.scene.parts[self.drag]  # part
            if isinstance(part, fs.Conveyor):  # belts are held by their middle
                cx, cy = part.point(part.length / 2)  # current middle
                part.x, part.y = round(part.x + x - cx, 2), round(part.y + y - cy, 2)  # move by the drag, snap to cm
            else:  # other parts by their position
                part.x, part.y = round(x, 2), round(y, 2)  # snap to cm
            self.ws.view3d.rebuild(self.scene, self.selected, reframe=False)  # 3D follows the drag
            self.ws.ctx.project.dirty = True  # unsaved
            self.update()  # redraw

    def mouseReleaseEvent(self, _ev) -> None:  # end drag, release momentary buttons
        self.drag = None  # stop dragging
        for part in self.scene.of(fs.Button):  # buttons
            if not part.latching:  # momentary
                part.pressed = False  # released


class Workspace(WorkspaceWidget):  # the factory scene workspace
    """Palette left, scene centre with Edit/Run, tag panel and properties right."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.session = session_for(self.ctx.project)  # shared session
        self.session.listeners.append(self.refresh)  # reload hook
        self.running = False  # Edit mode
        self.tree.setHeaderLabel("Parts")  # palette header
        self.tree.hide()  # the picture grid replaces the tree
        self.palette = PaletteList()  # picture grid (drag a part into the 3D view, or double-click)
        self.palette.setViewMode(QListWidget.IconMode)  # grid of pictures
        self.palette.setIconSize(QSize(48, 48))  # picture size
        self.palette.setGridSize(QSize(96, 80))  # cell size
        self.palette.setResizeMode(QListWidget.Adjust)  # wrap
        self.palette.setDragEnabled(True)  # drag parts into the 3D view
        self.palette.setMovement(QListWidget.Static)  # items stay in place in the grid
        for kind, title in PALETTE:  # each part type
            item = QListWidgetItem(palette_icon(kind), title)  # picture and name
            item.setData(Qt.UserRole, kind)  # type
            self.palette.addItem(item)  # add
        self.palette.itemDoubleClicked.connect(lambda it: self.add_part(it.data(Qt.UserRole)))  # add on double-click
        self.splitter.insertWidget(0, self.palette)  # left side
        bar = QHBoxLayout()  # top bar
        self.paused = False  # Pause holds the scene and the PLC where they are
        for attr, text, tip, slot in (("play_btn", "Play", "Play (run the scene)", self.play), ("pause_btn", "Pause", "Pause (hold everything where it is)", self.pause),  # transport buttons
                                      ("stop_btn", "Stop", "Stop (back to Edit, scene and PLC stop)", self.stop)):  # stop
            b = QPushButton(text)  # Factory I/O-style transport button
            b.setToolTip(tip)  # words for the symbol
            b.setAccessibleName(tip.split(" (")[0])  # screen readers
            b.clicked.connect(slot)  # action
            setattr(self, attr, b)  # keep
            bar.addWidget(b)  # add
        self.mode = QButtonGroup(self)  # Edit / Run toggle
        self.edit_btn = QRadioButton("Edit")  # edit mode
        self.run_btn = QRadioButton("Run")  # run mode
        self.edit_btn.setChecked(True)  # start in Edit
        for b in (self.edit_btn, self.run_btn):  # both
            self.mode.addButton(b)  # group
            bar.addWidget(b)  # add
        self.run_btn.toggled.connect(self.set_running)  # switch
        bar.addWidget(QLabel("View"))  # view label
        self.view_pick = QComboBox()  # 2D, 3D or both
        self.view_pick.addItems(["2D + 3D", "2D", "3D"])  # choices
        self.view_pick.currentTextChanged.connect(self.set_view_mode)  # switch
        bar.addWidget(self.view_pick)  # add
        bar.addWidget(QLabel("Clock"))  # pacing label
        self.speed = QComboBox()  # real-time pacing
        for text, val in SPEEDS:  # each choice
            self.speed.addItem(text, val)  # entry
        self.speed.currentIndexChanged.connect(lambda _i: self.session.set_speed(self.speed.currentData()))  # change pacing
        bar.addWidget(self.speed)  # add
        from PySide6.QtWidgets import QCheckBox  # tick box
        self.physics_box = QCheckBox("Physics")  # rigid-body physics on or off
        self.physics_box.setToolTip("Real rigid-body physics (Bullet in the Panda3D engine): boxes fall, tip, collide and stack. Off = 2D kinematic model.")  # explain
        self.physics_box.setChecked(self.session.physics)  # current choice
        self.physics_box.toggled.connect(self.set_physics)  # switch
        bar.addWidget(self.physics_box)  # add
        bar.addStretch(1)  # gap
        from .hardware_link import LinkBadge  # hardware link status (late import: same session module)
        self.link_badge = LinkBadge(self.session)  # hardware status + always-visible Disconnect
        bar.addWidget(self.link_badge)  # right end of the first row
        self.canvas_layout.addLayout(bar)  # first row: run controls
        bar = QHBoxLayout()  # second row: scene and file actions
        self.editor = SceneEditor(self.session.scene)  # undo history and edit commands shared by both views
        self.view3d = self._make_view3d()  # game-engine view, or the simple view when the engine cannot start
        self.game = not isinstance(self.view3d, FactoryView3D)  # True with the game engine
        for text, slot in (("Reset", self.reset), ("FC-1 template", self.load_fc1), ("Undo", self.undo), ("Redo", self.redo), ("Iso", lambda: self.view3d.set_view("Isometric", -35.0, 25.0)),  # actions
                           ("Top", lambda: self.view3d.set_view("Top", 0.0, 89.0)), ("Front", lambda: self.view3d.set_view("Front", 0.0, 8.0)), ("Export STEP", self.export_step), ("FreeCAD macro", self.send_to_freecad), ("Save", self.save)):  # more
            b = QPushButton(text)  # button
            b.clicked.connect(slot)  # action
            bar.addWidget(b)  # add
        if self.game:  # game-engine controls
            bar.addWidget(QLabel("Camera"))  # label
            self.camera_pick = QComboBox()  # camera mode
            for text, mode in CAMERA_MODES:  # each mode
                self.camera_pick.addItem(text, mode)  # entry
            self.camera_pick.currentIndexChanged.connect(lambda _i: self.view3d.set_camera_mode(self.camera_pick.currentData()))  # switch
            bar.addWidget(self.camera_pick)  # add
            self.xray_btn = QPushButton("X-ray")  # see-through parts
            self.xray_btn.setCheckable(True)  # toggle
            self.xray_btn.toggled.connect(self.view3d.set_xray)  # switch
            bar.addWidget(self.xray_btn)  # add
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # second row
        self.views = QSplitter(Qt.Horizontal)  # 2D and 3D side by side
        self.view = SceneView(self)  # 2D scene drawing
        self.views.addWidget(self.view)  # left
        self.views.addWidget(self.view3d)  # right
        self.canvas_layout.addWidget(self.views, 1)  # fill
        self.note = QLabel("")  # unmapped tags and messages
        self.note.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.note)  # under the scene
        self.inspector_layout.addWidget(QLabel("Tags (sensors to PLC, PLC to actuators)"))  # tag panel title
        self.tag_table = QTableWidget(0, 3)  # tag panel
        self.tag_table.setHorizontalHeaderLabels(["Tag", "Direction", "Value"])  # columns
        self.inspector_layout.addWidget(self.tag_table)  # add
        self.counts = QLabel("")  # counters
        self.inspector_layout.addWidget(self.counts)  # add
        self.props_box = QWidget()  # part properties
        self.props = QFormLayout(self.props_box)  # form
        self.inspector_layout.addWidget(self.props_box)  # add
        self.timer = QTimer(self)  # simulation timer
        self.timer.setInterval(50)  # 20 frames a second
        self.timer.setTimerType(Qt.PreciseTimer)  # steadier frame timing
        self.timer.timeout.connect(self._frame)  # redraw (and step in fast mode)
        self.pace_timer = QTimer(self)  # real-time pacing, much finer than the redraw
        self.pace_timer.setInterval(2)  # every 2 ms (Windows timers resolve about 1 ms at best)
        self.pace_timer.setTimerType(Qt.PreciseTimer)  # precise
        self.pace_timer.timeout.connect(self._pace)  # run due scans
        self.refresh()  # first fill



    def _make_view3d(self):  # the 3D view: Panda3D game view when it starts, else the simple mesh view
        from . import factory_game_view as gv  # game view (needs Panda3D)
        try:  # the engine may be missing or the driver may refuse
            if gv.can_use():  # engine running
                v = gv.FactoryGameView(self.editor)  # game view
                v.on_select = self._select_from_3d  # selection sync
                v.on_edited = self._edited_in_3d  # layout sync
                v.on_add = lambda kind, x, y: self.add_part(kind, x, y)  # palette drop
                return v  # use it
        except Exception as exc:  # engine trouble: say so and fall back
            self.ctx.log(f"3D game engine unavailable, using the simple 3D view: {exc}")  # console
        from ..ui import game_engine as ge  # error text
        if ge.error():  # why it could not start
            self.ctx.log(ge.error() + " Using the simple 3D view.")  # console
        return FactoryView3D()  # fallback

    def _select_from_3d(self, name: str | None) -> None:  # a part was clicked in 3D
        self.view.selected = name  # same selection in 2D
        self.show_props(name)  # inspector
        self.view.update()  # redraw 2D

    def _edited_in_3d(self) -> None:  # layout changed in 3D (move, rotate, level, delete, paste, undo)
        self.ctx.project.dirty = True  # unsaved
        self.view.update()  # 2D follows
        self.show_props(self.view3d.selected if self.game else self.view.selected)  # inspector shows new values
        self.view.selected = self.view3d.selected if self.game else self.view.selected  # same selection

    def undo(self) -> None:  # Undo button / Ctrl+Z
        if self.editor.undo():  # changed
            self.ctx.project.dirty = True  # unsaved
            self.refresh()  # redraw

    def redo(self) -> None:  # Redo button / Ctrl+Y
        if self.editor.redo():  # changed
            self.ctx.project.dirty = True  # unsaved
            self.refresh()  # redraw

    def set_physics(self, on: bool) -> None:  # Physics tick box
        self.session.physics = on  # remember the choice
        if self.running:  # switch the live scene now
            if not self.session.apply_physics() and on:  # engine missing
                self.note.setText("Physics engine (Panda3D with Bullet) is not installed; using the 2D model.")  # explain
        self.refresh()  # redraw

    def refresh(self) -> None:  # redraw everything from the session
        self.editor.rebind(self.session.scene)  # the session may have loaded another scene
        if self.game:  # run state for clicks
            self.view3d.running = self.running  # buttons in Run, editing in Edit
        rows = self.session.scene.tag_list()  # tags
        self.tag_table.setRowCount(len(rows))  # rows
        for r, (tag, direction, _part, _role) in enumerate(rows):  # each tag
            self.tag_table.setItem(r, 0, QTableWidgetItem(tag))  # name
            self.tag_table.setItem(r, 1, QTableWidgetItem(direction))  # direction
            self.tag_table.setItem(r, 2, QTableWidgetItem(str(self.session.scene.tags.get(tag, ""))))  # value
        sc = self.session.scene  # scene
        self.counts.setText("Bins: " + ", ".join(f"{b}: " + ", ".join(f"{k} {v}" for k, v in kinds.items()) for b, kinds in sc.collected.items()) if sc.collected else "Bins: empty")  # counters
        self.view.update()  # redraw
        if self.view3d.isVisible() or not self.running:  # 3D view shown (or Edit mode, where it is cheap)
            self.view3d.rebuild(sc, self.view.selected, reframe=not self.running)  # same scene in 3D

    def show_props(self, name: str | None) -> None:  # property editor for a part
        while self.props.rowCount():  # clear the form
            self.props.removeRow(0)  # remove
        if not name or name not in self.session.scene.parts:  # nothing selected
            return  # empty
        part = self.session.scene.parts[name]  # part
        self.props.addRow(QLabel(f"{part.name} ({part.kind})"))  # title
        for f in fields(part):  # each field
            if f.name.startswith("_") or f.name == "name" or f.name in fs.RUN_STATE or f.name == "pressed":  # run state
                continue  # skip
            edit = QLineEdit(str(getattr(part, f.name)))  # value
            edit.editingFinished.connect(lambda e=edit, fn=f.name, pt=part: self._set_prop(pt, fn, e.text()))  # store on enter
            self.props.addRow(f.name, edit)  # row

    def _set_prop(self, part: fs.Part, field_name: str, text: str) -> None:  # store a property
        cur = getattr(part, field_name)  # current value
        try:  # convert to the field's type
            value = (text.strip().lower() in ("1", "true", "yes")) if isinstance(cur, bool) else type(cur)(text) if cur is not None else text  # typed value
        except ValueError:  # bad number
            self.ctx.report("Error", f"{part.name}.{field_name}: {text} is not valid", "factory")  # report
            return  # keep the old value
        self.editor.begin()  # one undo step
        setattr(part, field_name, value)  # store
        self.ctx.project.dirty = True  # unsaved
        self.refresh()  # redraw

    def add_part(self, kind: str, x: float | None = None, y: float | None = None) -> fs.Part:  # place a new part from the palette (at x, y when dropped in 3D)
        self.editor.begin()  # one undo step
        if x is not None and y is not None:  # dropped at a point
            part = self.editor.add(kind, x, y)  # snapped to the grid
        else:  # double-click: near the top left
            n = 1  # number suffix
            while f"{kind}_{n}" in self.session.scene.parts:  # unique name
                n += 1  # next
            part = fs.PART_TYPES[kind](f"{kind}_{n}", 1.0 + 0.3 * n, 1.0)  # new part
            self.session.scene.add(part)  # add
        self.ctx.project.dirty = True  # unsaved
        self.refresh()  # redraw
        return part  # the part

    def set_running(self, on: bool) -> None:  # Edit <-> Run
        if on and not self.running:  # start
            result = self.session.start_cosim()  # compile, PLC RUN, link scene
            if not result.ok:  # PLC errors
                self.note.setText("The PLC program has errors; fix them in PLC programming. " + "; ".join(p.message for p in result.problems[:3]))  # explain
                self.edit_btn.setChecked(True)  # back to Edit
                return  # stay in Edit
            un = self.session.cosim.unmapped  # tags without a PLC tag
            who = "real hardware (" + self.session.link.mode.upper() + ")" if self.session.link.active else "the PLC simulator"  # who drives the scene
            self.note.setText(f"Running on {who}. Tags not linked: {', '.join(un) if un else 'none'}.")  # status
            self.running = True  # Run mode
            self.session.animating = True  # this view drives the clock
            self.timer.start()  # animate
            self.pace_timer.start()  # real-time scans
        elif not on and self.running:  # stop
            self.paused = False  # clear Pause
            self.timer.stop()  # stop animation
            self.pace_timer.stop()  # no more scans
            self.session.animating = False  # clock released
            self.session.stop_cosim()  # PLC STOP
            self.running = False  # Edit mode
            self.note.setText("Edit mode.")  # status
        self.refresh()  # redraw

    def play(self) -> None:  # ▶: start, or carry on after Pause
        if self.running and self.paused:  # paused
            self.paused = False  # carry on
            self.session.set_speed(self.session.speed)  # fresh pacer from now (no catch-up burst)
            self.timer.start()  # animate
            self.pace_timer.start()  # scans
            self.note.setText("Running again after Pause.")  # status
        elif not self.running:  # in Edit
            self.run_btn.setChecked(True)  # same as Run

    def pause(self) -> None:  # ⏸: hold scene and PLC (HIL: the real PLC keeps scanning but gets no new sensor values)
        if self.running and not self.paused:  # running
            self.paused = True  # hold
            self.timer.stop()  # no frames
            self.pace_timer.stop()  # no scans
            held = " The real PLC keeps running but sees frozen sensor values." if self.session.link.active and self.session.link.mode == "hil" else ""  # HIL note
            self.note.setText("Paused." + held)  # status

    def stop(self) -> None:  # ■: back to Edit
        self.paused = False  # clear
        self.edit_btn.setChecked(True)  # same as Edit

    def set_view_mode(self, mode: str) -> None:  # 2D, 3D or both
        self.view.setVisible(mode in ("2D", "2D + 3D"))  # 2D
        self.view3d.setVisible(mode in ("3D", "2D + 3D"))  # 3D
        self.refresh()  # draw

    def _pace(self) -> None:  # fine timer: run the scans that are due by now (real-time mode)
        if self.session.cosim is not None and self.session.pacer is not None:  # paced run
            self.session.pacer.pump()  # due ticks only, no redraw

    def _frame(self) -> None:  # redraw timer: status, faults and pictures (and the stepping itself in fast mode)
        if self.session.cosim is None:  # not running
            return  # nothing
        self.session.advance(self.timer.interval() / 1000.0)  # due ticks (fast mode: half a second of simulated time)
        pace = self.session.pacer.stats.summary() if self.session.pacer is not None else "Fast mode: not paced to the wall clock."  # timing line
        who = "real hardware (" + self.session.link.mode.upper() + ")" if self.session.link.active else "the PLC simulator"  # who drives the scene
        fid, lim = self.session.scene.fidelity()  # model in use
        self.note.setText(f"Running on {who}. {pace} Scene model: fidelity {fid}. {lim} 3D: {f3.LIMITS_3D}")  # status with the stated limits
        self._after_step()  # faults and redraw

    def advance(self, seconds: float = 0.05) -> None:  # run a fixed amount of simulated time (tests, single-step)
        cs = self.session.cosim  # co-simulation
        if cs is None:  # not running
            return  # nothing
        cs.run(seconds)  # PLC scans and scene steps
        self._after_step()  # faults and redraw

    def _after_step(self) -> None:  # common end of a step
        if self.session.runtime.state == "fault":  # PLC fault
            self.note.setText(f"PLC fault: {self.session.runtime.fault}")  # show it
            self.edit_btn.setChecked(True)  # stop
        self.refresh()  # redraw

    def reset(self) -> None:  # empty the scene of boxes
        self.session.scene.reset()  # reset
        self.refresh()  # redraw

    def save(self) -> None:  # save PLC and scene files
        self.session.save()  # write
        self.ctx.log("Saved the factory scene and PLC program")  # console

    def export_step(self) -> Path:  # the cell layout as STEP (open it in FreeCAD or the CAD workspace)
        path = self.ctx.project.path("cad/factory_cell.step")  # file
        f3.export_step(self.session.scene, path)  # write
        self.ctx.log(f"Exported the cell layout as STEP to {path} ({len(f3.bodies(self.session.scene, False))} solids; {f3.LIMITS_3D})")  # console
        return path  # where

    def send_to_freecad(self) -> None:  # write a FreeCAD macro that builds the cell
        path = self.ctx.project.path("cad/factory_cell.FCMacro")  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(self.session.scene.freecad_macro(), encoding="utf-8")  # write
        self.ctx.log(f"Wrote the cell layout for FreeCAD to {path} (simple solids; the CAD workspace runs it)")  # console

    def load_fc1(self) -> None:  # FC-1 template
        load_factory_cell(self.ctx.project)  # load (session reloads)
        self.ctx.log("Loaded the Factory test cell FC-1 template")  # console
