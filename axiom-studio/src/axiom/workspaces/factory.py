"""Factory scene workspace: parts palette, top-down scene with Edit/Run toggle, tag panel.

Layout follows Factory I/O conventions (layout only): parts palette as a picture grid on the
left, the scene in the centre with an Edit / Run toggle at the top, and a tag panel for sensors
and actuators on the right. Run drives the scene from the PLC simulator on one clock.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # arm drawing
from dataclasses import fields  # property editor

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer  # geometry and timer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap  # drawing
from PySide6.QtWidgets import (QButtonGroup, QFormLayout, QHBoxLayout, QLabel,  # widgets
                               QLineEdit, QListWidget, QListWidgetItem,  # list
                               QPushButton, QRadioButton, QTableWidget,  # more
                               QTableWidgetItem, QWidget)  # more

from ..engines import factory_sim as fs  # scene model
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .factory_cell import load_factory_cell, session_for  # shared session

COLOURS = {"conveyor": "#4B5563", "emitter": "#38BDF8", "photo_eye": "#FACC15", "proximity": "#A78BFA",  # part colours
           "pusher": "#F97316", "bin": "#334155", "light_tower": "#84CC16", "button": "#F87171", "robot_arm": "#22D3EE"}  # more
PALETTE = [("conveyor", "Belt conveyor"), ("emitter", "Emitter"), ("photo_eye", "Photo-eye"), ("proximity", "Proximity sensor"),  # parts
           ("pusher", "Pusher"), ("bin", "Bin"), ("robot_arm", "Pick-and-place arm"), ("light_tower", "Stack light"), ("button", "Push button")]  # more


def palette_icon(kind: str) -> QIcon:  # our own simple pictures (no vendor art)
    pm = QPixmap(48, 48)  # canvas
    pm.fill(QColor("#15181E"))  # background
    p = QPainter(pm)  # painter
    p.setRenderHint(QPainter.Antialiasing)  # smooth
    p.setPen(QPen(QColor(COLOURS[kind]), 3))  # outline
    if kind == "conveyor":  # belt
        p.drawRoundedRect(4, 16, 40, 16, 8, 8)  # belt
    elif kind in ("photo_eye", "proximity", "button"):  # round devices
        p.drawEllipse(14, 14, 20, 20)  # circle
    elif kind == "pusher":  # cylinder
        p.drawRect(6, 18, 22, 12)  # body
        p.drawLine(28, 24, 42, 24)  # rod
    elif kind == "robot_arm":  # arm
        p.drawLine(10, 40, 22, 20)  # upper arm
        p.drawLine(22, 20, 40, 14)  # forearm
    elif kind == "light_tower":  # stack light
        p.drawRect(18, 6, 12, 36)  # column
    else:  # bin, emitter
        p.drawRect(10, 10, 28, 28)  # square
    p.end()  # done
    return QIcon(pm)  # icon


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
                tl = self.to_px(part.x, part.y + part.width / 2)  # top left
                p.fillRect(QRectF(tl.x(), tl.y(), part.length * s, part.width * s), QColor("#262B33"))  # belt
                p.drawRect(QRectF(tl.x(), tl.y(), part.length * s, part.width * s))  # outline
            elif isinstance(part, fs.Bin):  # bin
                tl = self.to_px(part.x - part.w / 2, part.y + part.h / 2)  # top left
                p.drawRect(QRectF(tl.x(), tl.y(), part.w * s, part.h * s))  # outline
                n = sum(self.scene.collected.get(part.name, {}).values())  # count
                p.drawText(tl + QPointF(4, 14), f"{part.name}: {n}")  # label
            elif isinstance(part, fs.Pusher):  # plate
                face = self.to_px(part.x, part.face_y())  # plate face
                p.drawLine(QPointF(face.x() - part.plate * s / 2, face.y()), QPointF(face.x() + part.plate * s / 2, face.y()))  # plate
                p.drawLine(c, face)  # rod
            elif isinstance(part, fs.RobotArm):  # arm links
                ang = part.joint_angles()  # IK
                if ang:  # reachable
                    e = self.to_px(part.x + part.link1 * math.cos(ang[0]), part.y + part.link1 * math.sin(ang[0]))  # elbow
                    p.drawLine(c, e)  # upper arm
                    p.drawLine(e, self.to_px(part.tool_x, part.tool_y))  # forearm
                p.drawEllipse(c, 8, 8)  # base
            elif isinstance(part, fs.LightTower):  # three lamps
                for k, (tag, lamp) in enumerate(((part.red_tag, "#EF4444"), (part.amber_tag, "#F59E0B"), (part.green_tag, "#22C55E"))):  # each lamp
                    on = bool(tags.get(tag, False))  # lit?
                    p.setBrush(QColor(lamp) if on else QColor("#2A2F38"))  # fill
                    p.drawEllipse(c + QPointF(0, k * 14), 6, 6)  # lamp
                p.setBrush(Qt.NoBrush)  # reset
            else:  # sensors, emitter, button
                on = bool(tags.get(getattr(part, "tag", ""), False))  # output state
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
        p.drawText(8, self.height() - 8, f"t = {self.scene.time:.1f} s   boxes in: {self.scene.emitted}   dropped: {self.scene.dropped}   Fidelity {fs.FIDELITY}: {fs.LIMITS}")  # status line with limits
        p.end()  # done

    def part_at(self, pos: QPointF) -> str | None:  # part under the mouse
        x, y = self.to_m(pos)  # metres
        best, dist = None, 0.35  # nearest within 35 cm
        for part in self.scene.parts.values():  # each part
            px = part.x + (getattr(part, "length", 0) / 2 if isinstance(part, fs.Conveyor) else 0)  # centre x
            d = math.hypot(px - x, part.y - y)  # distance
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
        self.ws.show_props(name)  # inspector
        self.update()  # redraw

    def mouseMoveEvent(self, ev) -> None:  # drag a part (Edit mode)
        if self.drag and not self.ws.running:  # dragging
            x, y = self.to_m(ev.position())  # metres
            part = self.scene.parts[self.drag]  # part
            part.x = round(x - (getattr(part, "length", 0) / 2 if isinstance(part, fs.Conveyor) else 0), 2)  # snap to cm
            part.y = round(y, 2)  # snap to cm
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
        self.palette = QListWidget()  # picture grid
        self.palette.setViewMode(QListWidget.IconMode)  # grid of pictures
        self.palette.setIconSize(QSize(48, 48))  # picture size
        self.palette.setGridSize(QSize(96, 80))  # cell size
        self.palette.setResizeMode(QListWidget.Adjust)  # wrap
        for kind, title in PALETTE:  # each part type
            item = QListWidgetItem(palette_icon(kind), title)  # picture and name
            item.setData(Qt.UserRole, kind)  # type
            self.palette.addItem(item)  # add
        self.palette.itemDoubleClicked.connect(lambda it: self.add_part(it.data(Qt.UserRole)))  # add on double-click
        self.splitter.insertWidget(0, self.palette)  # left side
        bar = QHBoxLayout()  # top bar
        self.mode = QButtonGroup(self)  # Edit / Run toggle
        self.edit_btn = QRadioButton("Edit")  # edit mode
        self.run_btn = QRadioButton("Run")  # run mode
        self.edit_btn.setChecked(True)  # start in Edit
        for b in (self.edit_btn, self.run_btn):  # both
            self.mode.addButton(b)  # group
            bar.addWidget(b)  # add
        self.run_btn.toggled.connect(self.set_running)  # switch
        for text, slot in (("Reset", self.reset), ("Load FC-1 template", self.load_fc1), ("Send to FreeCAD", self.send_to_freecad), ("Save", self.save)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(slot)  # action
            bar.addWidget(b)  # add
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # top of the canvas
        self.view = SceneView(self)  # scene drawing
        self.canvas_layout.addWidget(self.view, 1)  # fill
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
        self.timer.timeout.connect(self.advance)  # step
        self.refresh()  # first fill

    def familiar_shortcuts(self) -> dict[str, str]:  # Factory I/O style keys (layout only)
        return {"F5": "Run", "F6": "Edit", "Delete": "Remove part"}  # shortcuts

    def keyPressEvent(self, ev) -> None:  # workspace keys
        if ev.key() == Qt.Key_F5:  # run
            self.run_btn.setChecked(True)  # Run mode
        elif ev.key() == Qt.Key_F6:  # edit
            self.edit_btn.setChecked(True)  # Edit mode
        elif ev.key() == Qt.Key_Delete and self.view.selected and not self.running:  # delete
            self.session.scene.remove(self.view.selected)  # remove
            self.view.selected = None  # nothing selected
            self.refresh()  # redraw
        else:  # other keys
            super().keyPressEvent(ev)  # default

    def refresh(self) -> None:  # redraw everything from the session
        rows = self.session.scene.tag_list()  # tags
        self.tag_table.setRowCount(len(rows))  # rows
        for r, (tag, direction, _part, _role) in enumerate(rows):  # each tag
            self.tag_table.setItem(r, 0, QTableWidgetItem(tag))  # name
            self.tag_table.setItem(r, 1, QTableWidgetItem(direction))  # direction
            self.tag_table.setItem(r, 2, QTableWidgetItem(str(self.session.scene.tags.get(tag, ""))))  # value
        sc = self.session.scene  # scene
        self.counts.setText("Bins: " + ", ".join(f"{b}: " + ", ".join(f"{k} {v}" for k, v in kinds.items()) for b, kinds in sc.collected.items()) if sc.collected else "Bins: empty")  # counters
        self.view.update()  # redraw

    def show_props(self, name: str | None) -> None:  # property editor for a part
        while self.props.rowCount():  # clear the form
            self.props.removeRow(0)  # remove
        if not name or name not in self.session.scene.parts:  # nothing selected
            return  # empty
        part = self.session.scene.parts[name]  # part
        self.props.addRow(QLabel(f"{part.name} ({part.kind})"))  # title
        for f in fields(part):  # each field
            if f.name.startswith("_") or f.name in ("name", "pos", "phase", "t", "holding", "tool_x", "tool_y", "pressed"):  # run state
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
        setattr(part, field_name, value)  # store
        self.ctx.project.dirty = True  # unsaved
        self.refresh()  # redraw

    def add_part(self, kind: str) -> fs.Part:  # place a new part from the palette
        n = 1  # number suffix
        while f"{kind}_{n}" in self.session.scene.parts:  # unique name
            n += 1  # next
        part = fs.PART_TYPES[kind](f"{kind}_{n}", 1.0 + 0.3 * n, 1.0)  # new part near the top left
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
            self.note.setText(f"Running on the PLC simulator. Tags with no PLC tag of the same name: {', '.join(un) if un else 'none'}.")  # status
            self.running = True  # Run mode
            self.session.animating = True  # this view drives the clock
            self.timer.start()  # animate
        elif not on and self.running:  # stop
            self.timer.stop()  # stop animation
            self.session.animating = False  # clock released
            self.session.stop_cosim()  # PLC STOP
            self.running = False  # Edit mode
            self.note.setText("Edit mode.")  # status
        self.refresh()  # redraw

    def advance(self, seconds: float = 0.05) -> None:  # one timer frame of simulated time
        cs = self.session.cosim  # co-simulation
        if cs is None:  # not running
            return  # nothing
        cs.run(seconds)  # PLC scans and scene steps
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

    def send_to_freecad(self) -> None:  # write a FreeCAD macro that builds the cell
        path = self.ctx.project.path("cad/factory_cell.FCMacro")  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(self.session.scene.freecad_macro(), encoding="utf-8")  # write
        self.ctx.log(f"Wrote the cell layout for FreeCAD to {path} (simple solids; the CAD workspace runs it)")  # console

    def load_fc1(self) -> None:  # FC-1 template
        load_factory_cell(self.ctx.project)  # load (session reloads)
        self.ctx.log("Loaded the Factory test cell FC-1 template")  # console
