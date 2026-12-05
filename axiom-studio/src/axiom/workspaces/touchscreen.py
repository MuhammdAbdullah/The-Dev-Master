"""Touchscreen designer: LVGL 9.4 XML screens from XML or pictures, button simulation and motor drive."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # bindings file
import shutil  # copy imported pictures
from pathlib import Path  # file paths

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal as QtSignal  # core Qt types
from PySide6.QtGui import QColor, QImage, QPainter, QPen  # drawing
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout,  # widgets, part 1
                               QLabel, QLineEdit, QPlainTextEdit, QPushButton, QSpinBox,  # widgets, part 2
                               QTreeWidgetItem, QVBoxLayout, QWidget)  # widgets, part 3

from ..core.model import Signal, new_id  # shared model records
from ..core.undo import Command  # undoable edits
from ..engines import lvgl_xml as lx  # LVGL XML engine
from ..engines.motor_drive import LIMITS as MOTOR_LIMITS, MotorParams, SerialMotorLink, SimulatedMotor  # motors
from ..ui.workspace_base import WorkspaceWidget  # common skeleton

HMI_FOLDER = "hmi"  # project subfolder for the touchscreen design


def _qcolor(text: str, default: str = "#2b2b2b") -> QColor:  # LVGL 0xRRGGBB or 0xRGB to QColor
    t = (text or "").strip().lower().replace("0x", "#")  # LVGL hex to CSS hex
    if len(t) == 4 and t.startswith("#"):  # short form #rgb
        t = "#" + "".join(ch * 2 for ch in t[1:])  # expand to #rrggbb
    c = QColor(t)  # parse it
    return c if c.isValid() else QColor(default)  # fall back when unknown


class ScreenCanvas(QWidget):  # draws one LVGL screen and handles touches
    selected = QtSignal(object)  # emitted with the clicked UiWidget (or None)
    moved = QtSignal(object, int, int)  # emitted with (widget, new x, new y) after a drag in edit mode

    def __init__(self) -> None:  # empty canvas
        super().__init__()  # Qt setup
        self.screen: lx.UiScreen | None = None  # screen being drawn
        self.sim: lx.HmiSimulator | None = None  # simulator for live values (None in edit mode)
        self.background: QImage | None = None  # imported picture
        self.current: lx.UiWidget | None = None  # selected widget
        self._drag: tuple[lx.UiWidget, QPointF, int, int] | None = None  # drag state
        self.setMinimumSize(320, 240)  # sensible minimum
        self.setMouseTracking(False)  # only drags matter

    def _scale(self) -> tuple[float, float, float]:  # scale and offset to fit the screen in the widget
        if not self.screen:  # nothing to draw
            return 1.0, 0.0, 0.0  # identity
        s = min(self.width() / self.screen.width, self.height() / self.screen.height) * 0.95  # fit with a margin
        ox = (self.width() - self.screen.width * s) / 2  # centre horizontally
        oy = (self.height() - self.screen.height * s) / 2  # centre vertically
        return s, ox, oy  # result

    def _rects(self) -> list[tuple[lx.UiWidget, QRectF]]:  # every widget with its rectangle in screen pixels
        out = []  # result
        def add(ws: list[lx.UiWidget], px: float, py: float) -> None:  # recurse with parent offset
            for w in ws:  # each widget
                width, height = w.size()  # size with defaults
                r = QRectF(px + w.x, py + w.y, width, height)  # rectangle
                out.append((w, r))  # keep it
                add([c for c in w.children if not (w.tag == "lv_button" and c.tag == "lv_label")], r.x(), r.y())  # children (button labels drawn by the button)
        add(self.screen.widgets if self.screen else [], 0, 0)  # start at the top
        return out  # result

    def widget_at(self, pos: QPointF) -> lx.UiWidget | None:  # top-most widget under a point in widget coordinates
        s, ox, oy = self._scale()  # transform
        p = QPointF((pos.x() - ox) / s, (pos.y() - oy) / s)  # to screen pixels
        for w, r in reversed(self._rects()):  # top-most first
            if r.contains(p):  # hit
                return w  # found it
        return None  # empty space

    def paintEvent(self, _event) -> None:  # draw the screen
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth edges
        p.fillRect(self.rect(), QColor("#151515"))  # canvas background
        if not self.screen:  # nothing loaded
            p.setPen(QColor("#aaaaaa"))  # grey text
            p.drawText(self.rect(), Qt.AlignCenter, "No screen yet. Use New screen, Import XML or Import picture.")  # hint
            return  # done
        s, ox, oy = self._scale()  # transform
        p.translate(ox, oy)  # move to the screen corner
        p.scale(s, s)  # scale to fit
        p.fillRect(QRectF(0, 0, self.screen.width, self.screen.height), _qcolor(self.screen.bg_color))  # screen background
        if self.background is not None and not self.background.isNull():  # imported picture
            p.drawImage(QRectF(0, 0, self.screen.width, self.screen.height), self.background)  # draw it full screen
        for w, r in self._rects():  # each widget
            self._draw_widget(p, w, r)  # draw it
        p.setPen(QPen(QColor("#555555"), 1))  # screen border
        p.setBrush(Qt.NoBrush)  # outline only
        p.drawRect(QRectF(0, 0, self.screen.width, self.screen.height))  # border

    def _draw_widget(self, p: QPainter, w: lx.UiWidget, r: QRectF) -> None:  # draw one widget approximately like LVGL's default theme
        value = self.sim.widget_value(w) if self.sim else None  # live value when simulating
        accent = _qcolor(w.attrs.get("style_bg_color", "0x2196F3"), "#2196F3")  # LVGL default blue
        transparent = w.attrs.get("style_bg_opa") == "0"  # picture buttons are see-through
        p.setPen(Qt.NoPen)  # no outline by default
        if w.tag == "lv_button":  # button
            if not transparent:  # normal button
                p.setBrush(accent)  # fill
                p.drawRoundedRect(r, 6, 6)  # rounded
            p.setPen(QColor("white"))  # text colour
            p.drawText(r, Qt.AlignCenter, w.text)  # label
        elif w.tag == "lv_label":  # text
            p.setPen(_qcolor(w.attrs.get("style_text_color", "0xEEEEEE"), "#eeeeee"))  # text colour
            text = self.sim.label_text(w) if self.sim else (w.text or "{" + w.attrs.get("bind_text", "") + "}")  # live or placeholder
            p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, text)  # draw it
        elif w.tag in ("lv_slider", "lv_bar"):  # horizontal track with fill
            lo, hi = float(w.attrs.get("min_value", 0)), float(w.attrs.get("max_value", 100))  # range
            v = value if value is not None else float(w.attrs.get("value", lo))  # current value
            frac = 0.0 if hi == lo else (v - lo) / (hi - lo)  # 0..1
            p.setBrush(QColor("#3a3a3a"))  # track
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)  # track shape
            p.setBrush(accent)  # fill
            p.drawRoundedRect(QRectF(r.x(), r.y(), r.width() * max(0.0, min(1.0, frac)), r.height()), r.height() / 2, r.height() / 2)  # fill shape
            if w.tag == "lv_slider":  # sliders have a knob
                p.setBrush(QColor("white"))  # knob
                p.drawEllipse(QPointF(r.x() + r.width() * max(0.0, min(1.0, frac)), r.center().y()), r.height(), r.height())  # knob shape
        elif w.tag in ("lv_switch", "lv_checkbox"):  # on/off
            on = bool(value) if value is not None else w.attrs.get("checked") == "true"  # state
            p.setBrush(accent if on else QColor("#555555"))  # colour by state
            p.drawRoundedRect(r if w.tag == "lv_switch" else QRectF(r.x(), r.y(), r.height(), r.height()), 8, 8)  # body
            if w.tag == "lv_checkbox":  # text next to the box
                p.setPen(QColor("#eeeeee"))  # text colour
                p.drawText(r.adjusted(r.height() + 6, 0, 0, 0), Qt.AlignVCenter, w.text)  # text
        elif w.tag == "lv_arc":  # dial
            p.setPen(QPen(QColor("#3a3a3a"), 8))  # track
            p.drawArc(r.adjusted(6, 6, -6, -6), -45 * 16, 270 * 16)  # track arc
            frac = (value or 0) / 100.0  # 0..1 of the default range
            p.setPen(QPen(accent, 8))  # fill
            p.drawArc(r.adjusted(6, 6, -6, -6), 225 * 16, int(-270 * 16 * max(0, min(1, frac))))  # fill arc
        else:  # lv_obj, lv_image and anything else: a plain box
            p.setPen(QPen(QColor("#777777"), 1, Qt.DashLine))  # dashed outline
            p.setBrush(Qt.NoBrush)  # no fill
            p.drawRect(r)  # box
            p.drawText(r, Qt.AlignCenter, w.tag)  # say what it is
        if w.uncertain:  # found in a picture, not confirmed
            p.setPen(QPen(QColor("#F5A524"), 2, Qt.DashLine))  # amber dashed outline
            p.setBrush(Qt.NoBrush)  # outline only
            p.drawRect(r)  # mark it
        if w is self.current and self.sim is None:  # selected in edit mode
            p.setPen(QPen(QColor("#F472B6"), 2))  # workspace colour
            p.setBrush(Qt.NoBrush)  # outline only
            p.drawRect(r.adjusted(-2, -2, 2, 2))  # selection box

    def mousePressEvent(self, event) -> None:  # click: select (edit) or press (simulate)
        w = self.widget_at(event.position())  # what was hit
        self.current = w  # remember it
        self.touch_frac = None  # where along a slider the touch landed (0..1)
        if w is not None and w.tag in ("lv_slider", "lv_bar", "lv_arc"):  # value widgets
            rect = dict((id(a), r) for a, r in self._rects()).get(id(w))  # its rectangle in screen pixels
            s, ox, _oy = self._scale()  # transform
            if rect is not None and rect.width() > 0:  # known
                self.touch_frac = max(0.0, min(1.0, ((event.position().x() - ox) / s - rect.x()) / rect.width()))  # 0..1
        self.selected.emit(w)  # tell the workspace
        if w and self.sim is None:  # start a drag in edit mode
            self._drag = (w, event.position(), w.x, w.y)  # drag state
        self.update()  # redraw

    def mouseMoveEvent(self, event) -> None:  # drag to move in edit mode
        if not self._drag:  # not dragging
            return  # nothing to do
        w, start, x0, y0 = self._drag  # drag state
        s, _, _ = self._scale()  # scale
        w.x = int(x0 + (event.position().x() - start.x()) / s)  # new x
        w.y = int(y0 + (event.position().y() - start.y()) / s)  # new y
        self.update()  # redraw

    def mouseReleaseEvent(self, _event) -> None:  # finish a drag
        if self._drag:  # was dragging
            w, _, x0, y0 = self._drag  # drag state
            if (w.x, w.y) != (x0, y0):  # it actually moved
                self.moved.emit(w, x0, y0)  # tell the workspace (old position for undo)
        self._drag = None  # clear


class Workspace(WorkspaceWidget):  # the Touchscreen designer workspace
    """Panel HMI editor layout: screens tree left, screen centre, properties right, simulate and motors below."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.hmi = lx.HmiProject()  # current design
        self.screen_name = ""  # screen being edited
        self.sim: lx.HmiSimulator | None = None  # running simulator
        self.motors: dict[str, SimulatedMotor] = {}  # simulated motors by subject
        self.bindings: dict[str, dict[str, str]] = {}  # subject -> {"motor": name, "signal": signal name}
        self.real_link: SerialMotorLink | None = None  # real motor link when connected
        self.images: dict[str, QImage] = {}  # loaded pictures by name
        bar = QHBoxLayout()  # toolbar
        self.btn_new = QPushButton("New screen")  # new empty screen
        self.btn_starter = QPushButton("Motor starter")  # working example
        self.btn_xml = QPushButton("Import XML…")  # LVGL XML folder or file
        self.btn_pic = QPushButton("Import picture…")  # PNG/JPG to screen
        self.add_kind = QComboBox()  # widget type to add
        self.add_kind.addItems([w for w in lx.WIDGETS if w != "lv_obj"] + ["lv_obj"])  # every known widget
        self.btn_add = QPushButton("Add")  # add widget
        self.btn_save = QPushButton("Save XML")  # write hmi/ folder
        self.btn_export = QPushButton("Export C glue")  # C init + motor observers
        self.btn_check = QPushButton("Check")  # unbound buttons and bad bindings
        self.sim_toggle = QCheckBox("Simulate")  # edit / simulate mode
        for w in (self.btn_new, self.btn_starter, self.btn_xml, self.btn_pic, self.add_kind, self.btn_add,  # toolbar order
                  self.btn_save, self.btn_export, self.btn_check, self.sim_toggle):  # continued
            bar.addWidget(w)  # add it
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # toolbar on top of the canvas
        self.screen_canvas = ScreenCanvas()  # the screen
        self.canvas_layout.addWidget(self.screen_canvas, 1)  # fills the space
        motors = QHBoxLayout()  # motor strip under the screen
        self.motor_label = QLabel("Motors: none bound")  # live motor speeds
        self.motor_label.setObjectName("MotorStatus")  # name for tests
        self.port = QLineEdit()  # serial port for real motors
        self.port.setPlaceholderText("COM5")  # example
        self.port.setMaximumWidth(90)  # small field
        self.btn_real = QPushButton("Connect real motors")  # explicit user action only
        self.btn_stop = QPushButton("STOP ALL")  # always available
        self.btn_stop.setStyleSheet("background:#C62828;color:white;font-weight:600;")  # obvious stop
        for w in (self.motor_label, self.port, self.btn_real, self.btn_stop):  # strip order
            motors.addWidget(w)  # add it
        motors.insertStretch(1, 1)  # gap after the label
        self.canvas_layout.addLayout(motors)  # under the screen
        self.limits = QLabel(f"Preview engine: {lx.ENGINE}. Limits: {lx.LIMITS}")  # honest limits on every result
        self.limits.setWordWrap(True)  # wrap
        self.limits.setStyleSheet("color:#9aa;font-size:11px;")  # quiet style
        self.canvas_layout.addWidget(self.limits)  # bottom
        self.log = QPlainTextEdit()  # event log
        self.log.setReadOnly(True)  # output only
        self.log.setMaximumHeight(90)  # small
        self.canvas_layout.addWidget(self.log)  # bottom
        self._build_inspector()  # right panel
        self.timer = QTimer(self)  # motor model clock
        self.timer.setInterval(50)  # 20 steps per second
        self.timer.timeout.connect(self._tick)  # advance motors
        self.btn_new.clicked.connect(lambda: self.new_screen())  # wire buttons
        self.btn_starter.clicked.connect(self.load_starter)  # starter
        self.btn_xml.clicked.connect(self._ask_xml)  # import XML
        self.btn_pic.clicked.connect(self._ask_picture)  # import picture
        self.btn_add.clicked.connect(lambda: self.add_widget(self.add_kind.currentText()))  # add widget
        self.btn_save.clicked.connect(self.save)  # save
        self.btn_export.clicked.connect(self.export_c)  # export C
        self.btn_check.clicked.connect(self.check)  # checks
        self.sim_toggle.toggled.connect(self.set_simulating)  # mode switch
        self.btn_real.clicked.connect(self.connect_real)  # real motors
        self.btn_stop.clicked.connect(self.stop_all)  # stop
        self.screen_canvas.selected.connect(self._on_canvas_click)  # canvas clicks
        self.screen_canvas.moved.connect(self._on_moved)  # drags
        self.tree.itemClicked.connect(self._on_tree_click)  # tree clicks
        self._load_existing()  # open hmi/ if the project has one

    # ---- inspector -------------------------------------------------------------
    def _build_inspector(self) -> None:  # property editor on the right
        form = QFormLayout()  # label: field rows
        self.f_name = QLineEdit()  # name
        self.f_text = QLineEdit()  # text
        self.f_x, self.f_y, self.f_w, self.f_h = (QSpinBox() for _ in range(4))  # geometry
        for sb in (self.f_x, self.f_y, self.f_w, self.f_h):  # each spin box
            sb.setRange(0, 4000)  # pixels
        self.f_bind = QLineEdit()  # bind_value / bind_text subject
        self.f_events = QPlainTextEdit()  # events as text, one per line
        self.f_events.setMaximumHeight(80)  # small
        self.f_events.setPlaceholderText("increment motor_left 10\nset motor_left 0\nscreen settings\ncall my_cb")  # syntax hint
        for label, w in (("Name", self.f_name), ("Text", self.f_text), ("X", self.f_x), ("Y", self.f_y),  # rows, part 1
                         ("Width", self.f_w), ("Height", self.f_h), ("Bound subject", self.f_bind), ("On click", self.f_events)):  # rows, part 2
            form.addRow(label, w)  # add the row
        self.inspector_layout.addLayout(form)  # into the inspector
        self.btn_apply = QPushButton("Apply")  # write fields to the widget
        self.btn_confirm = QPushButton("Confirm found button")  # accept a picture guess
        self.btn_delete = QPushButton("Delete widget")  # remove it
        self.motor_for = QLineEdit()  # motor name for the bound subject
        self.motor_for.setPlaceholderText("motor name, e.g. left")  # hint
        self.signal_for = QLineEdit()  # System Model signal for the motor
        self.signal_for.setPlaceholderText("signal, e.g. MOTOR_L_PWM")  # hint
        self.btn_bind = QPushButton("Bind subject to motor")  # create the binding
        for w in (self.btn_apply, self.btn_confirm, self.btn_delete, QLabel("Motor binding"), self.motor_for, self.signal_for, self.btn_bind):  # order
            self.inspector_layout.addWidget(w)  # add it
        self.btn_apply.clicked.connect(self.apply_inspector)  # wire
        self.btn_confirm.clicked.connect(self.confirm_current)  # wire
        self.btn_delete.clicked.connect(self.delete_current)  # wire
        self.btn_bind.clicked.connect(lambda: self.bind_motor(self.f_bind.text().strip(), self.motor_for.text().strip(), self.signal_for.text().strip()))  # wire

    @property  # convenience
    def screen(self) -> lx.UiScreen | None:  # screen being edited
        return self.hmi.screens.get(self.screen_name)  # look it up

    def _fill_inspector(self, w: lx.UiWidget | None) -> None:  # show a widget's properties
        self.f_name.setText(w.name if w else "")  # name
        self.f_text.setText(w.text if w else "")  # text
        for sb, val in ((self.f_x, w.x if w else 0), (self.f_y, w.y if w else 0), (self.f_w, w.size()[0] if w else 0), (self.f_h, w.size()[1] if w else 0)):  # geometry
            sb.setValue(val)  # set it
        self.f_bind.setText((w.attrs.get("bind_value") or w.attrs.get("bind_text") or w.attrs.get("bind_checked") or "") if w else "")  # bound subject
        self.f_events.setPlainText("\n".join(self._event_text(e) for e in w.events) if w else "")  # events
        self.btn_confirm.setEnabled(bool(w and w.uncertain))  # only for guesses

    @staticmethod  # no instance needed
    def _event_text(e: lx.UiEvent) -> str:  # event to the short editor syntax
        a = e.attrs  # attributes
        if e.kind == "subject_increment_event":  # increment
            return f"increment {a.get('subject', '')} {a.get('step', '1')}"  # short form
        if e.kind == "subject_set_int_event":  # set
            return f"set {a.get('subject', '')} {a.get('value', '0')}"  # short form
        if e.kind in ("screen_load_event", "screen_create_event"):  # screen change
            return f"screen {a.get('screen', '')}"  # short form
        return f"call {a.get('callback', '')}"  # C callback

    @staticmethod  # no instance needed
    def parse_events(text: str) -> list[lx.UiEvent]:  # short editor syntax to LVGL events
        out = []  # result
        for line in text.splitlines():  # each line
            parts = line.split()  # words
            if not parts:  # blank line
                continue  # skip
            verb = parts[0].lower()  # first word
            if verb == "increment" and len(parts) >= 3:  # increment subject step
                out.append(lx.UiEvent("subject_increment_event", "clicked", {"subject": parts[1], "step": parts[2]}))  # event
            elif verb == "set" and len(parts) >= 3:  # set subject value
                out.append(lx.UiEvent("subject_set_int_event", "clicked", {"subject": parts[1], "value": parts[2]}))  # event
            elif verb == "screen" and len(parts) >= 2:  # load screen
                out.append(lx.UiEvent("screen_load_event", "clicked", {"screen": parts[1]}))  # event
            elif verb == "call" and len(parts) >= 2:  # C callback
                out.append(lx.UiEvent("event_cb", "clicked", {"callback": parts[1]}))  # event
            else:  # unknown line
                raise ValueError(f"Cannot read event line: {line}")  # tell the user
        return out  # events

    def apply_inspector(self) -> None:  # write the inspector fields to the selected widget (one undo step)
        w = self.screen_canvas.current  # selected widget
        if not w:  # nothing selected
            return  # nothing to do
        try:  # events may not parse
            events = self.parse_events(self.f_events.toPlainText())  # new events
        except ValueError as exc:  # bad line
            self.ctx.report("Warning", str(exc), self.spec.id)  # Problems dock
            return  # keep the old values
        old = (w.name, w.text, w.x, w.y, w.width, w.height, dict(w.attrs), list(w.events))  # for undo
        attrs = dict(w.attrs)  # new attributes
        for key in ("bind_value", "bind_text", "bind_checked"):  # clear old bindings
            attrs.pop(key, None)  # remove
        subj = self.f_bind.text().strip()  # bound subject
        if subj:  # one given
            attrs["bind_text" if w.tag == "lv_label" else "bind_checked" if w.tag in ("lv_switch", "lv_checkbox") else "bind_value"] = subj  # right attribute
            self._ensure_subject(subj)  # define it in globals
        new = (self.f_name.text().strip(), self.f_text.text(), self.f_x.value(), self.f_y.value(), self.f_w.value(), self.f_h.value(), attrs, events)  # new values

        def put(vals: tuple) -> None:  # write a set of values
            w.name, w.text, w.x, w.y, w.width, w.height, w.attrs, w.events = vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], dict(vals[6]), list(vals[7])  # assign
            self._refresh()  # redraw
        self.ctx.project.undo.push(Command(f"Edit {w.name or w.tag}", lambda: put(new), lambda: put(old), self.spec.id))  # undoable

    def _ensure_subject(self, name: str) -> None:  # make sure a subject exists
        if name not in self.hmi.subjects:  # new subject
            self.hmi.subjects[name] = lx.Subject(name, "int", 0)  # int, starts at 0

    def confirm_current(self) -> None:  # accept a button found in a picture
        w = self.screen_canvas.current  # selected
        if w and w.uncertain:  # a guess
            w.uncertain = False  # confirmed by the user
            self._refresh()  # redraw

    def delete_current(self) -> None:  # remove the selected widget (undoable)
        w, s = self.screen_canvas.current, self.screen  # selected widget and screen
        if not w or not s or w not in s.widgets:  # only top-level widgets can be deleted here
            return  # nothing to do
        idx = s.widgets.index(w)  # position for undo

        def do() -> None:  # remove it
            s.widgets.remove(w)  # take out
            self.screen_canvas.current = None  # clear selection
            self._refresh()  # redraw

        def undo() -> None:  # put it back
            s.widgets.insert(idx, w)  # same place
            self._refresh()  # redraw
        self.ctx.project.undo.push(Command(f"Delete {w.name or w.tag}", do, undo, self.spec.id))  # undoable

    # ---- screens and widgets ---------------------------------------------------
    def new_screen(self, name: str = "") -> lx.UiScreen:  # add an empty screen
        name = name or f"screen_{len(self.hmi.screens) + 1}"  # default name
        s = lx.UiScreen(name)  # 480 x 320 default
        self.hmi.screens[name] = s  # add it
        self.hmi.start_screen = self.hmi.start_screen or name  # first one starts
        self.screen_name = name  # edit it
        self._refresh()  # redraw
        return s  # the new screen

    def load_starter(self) -> None:  # working two-motor example
        self.hmi = lx.starter_motor_screen()  # design
        self.bindings = {"motor_left": {"motor": "left", "signal": "MOTOR_L_PWM"}, "motor_right": {"motor": "right", "signal": "MOTOR_R_PWM"}}  # motor bindings
        self.screen_name = self.hmi.start_screen  # show it
        self._sync_signals()  # link to the shared model
        self._refresh()  # redraw

    def add_widget(self, tag: str) -> lx.UiWidget | None:  # add a widget to the current screen (undoable)
        s = self.screen or self.new_screen()  # make a screen if none
        w = lx.UiWidget(tag, name=f"{tag.removeprefix('lv_')}_{len(s.all_widgets()) + 1}", x=20, y=20,  # default place
                        text={"lv_button": "Button", "lv_label": "Label", "lv_checkbox": "Option"}.get(tag, ""))  # default text
        self.ctx.project.undo.push(Command(f"Add {w.name}", lambda: (s.widgets.append(w), self._refresh()),  # do
                                           lambda: (s.widgets.remove(w), self._refresh()), self.spec.id))  # undo
        self.screen_canvas.current = w  # select it
        self._fill_inspector(w)  # show it
        return w  # the new widget

    def _on_moved(self, w: lx.UiWidget, x0: int, y0: int) -> None:  # record a drag as one undo step
        x1, y1 = w.x, w.y  # new place

        def put(x: int, y: int) -> None:  # set position
            w.x, w.y = x, y  # assign
            self._refresh()  # redraw
        cmd = Command(f"Move {w.name or w.tag}", lambda: put(x1, y1), lambda: put(x0, y0), self.spec.id)  # do/undo
        self.ctx.project.undo.push(cmd)  # record (redo is a no-op the first time)
        self._fill_inspector(w)  # update fields

    # ---- import ----------------------------------------------------------------
    def _ask_xml(self) -> None:  # file dialog for XML
        path, _ = QFileDialog.getOpenFileName(self, "Import LVGL XML", str(self.ctx.project.folder), "LVGL XML (*.xml)")  # pick a file
        if path:  # chosen
            self.import_xml(Path(path))  # import it

    def import_xml(self, path: Path) -> None:  # import one screen file, or a folder with globals.xml and screens/
        path = Path(path)  # accept strings
        try:  # bad XML is reported, not fatal
            if path.is_dir():  # whole LVGL project folder
                loaded = lx.load_folder(path)  # read everything
                self.hmi.screens.update(loaded.screens)  # add screens
                self.hmi.subjects.update(loaded.subjects)  # add subjects
                self.hmi.images.update(loaded.images)  # add images
                first = loaded.start_screen  # first screen
            elif path.name == "globals.xml":  # subjects only
                lx.parse_globals(path.read_text(encoding="utf-8"), self.hmi)  # read them
                first = self.screen_name  # keep current screen
            else:  # one screen
                s = lx.parse_screen(path.read_text(encoding="utf-8"), path.stem)  # read it
                self.hmi.screens[s.name] = s  # add it
                first = s.name  # show it
                for w in s.all_widgets():  # define subjects the screen uses
                    for key in ("bind_value", "bind_text", "bind_checked"):  # binding attributes
                        if w.attrs.get(key):  # bound
                            self._ensure_subject(w.attrs[key])  # define it
                    for e in w.events:  # events
                        if e.attrs.get("subject"):  # subject event
                            self._ensure_subject(e.attrs["subject"])  # define it
        except Exception as exc:  # parse error
            self.ctx.report("Error", f"Could not import {path.name}: {exc}", self.spec.id)  # Problems dock
            return  # stop
        self.hmi.start_screen = self.hmi.start_screen or first  # first screen starts
        self.screen_name = first or self.screen_name  # show it
        self.ctx.log(f"Touchscreen: imported {path.name}")  # console
        self._refresh()  # redraw

    def _ask_picture(self) -> None:  # file dialog for a picture
        path, _ = QFileDialog.getOpenFileName(self, "Import screen picture", str(self.ctx.project.folder), "Pictures (*.png *.jpg *.jpeg *.bmp)")  # pick
        if path:  # chosen
            self.import_picture(Path(path))  # import it

    def import_picture(self, path: Path) -> lx.UiScreen | None:  # picture to a screen with guessed buttons
        img = QImage(str(path))  # load it
        if img.isNull():  # unreadable
            self.ctx.report("Error", f"Could not read picture {path.name}", self.spec.id)  # Problems dock
            return None  # stop
        folder = self.ctx.project.path(HMI_FOLDER) / "images"  # where pictures live
        folder.mkdir(parents=True, exist_ok=True)  # make it
        target = folder / path.name  # copy target
        if target.resolve() != Path(path).resolve():  # not already there
            shutil.copyfile(path, target)  # copy into the project
        img_name = path.stem  # image name used in XML
        self.hmi.images[img_name] = f"images/{path.name}"  # register in globals
        self.images[img_name] = img  # keep for drawing
        regions = lx.find_button_regions(img.width(), img.height(), lambda x, y: (img.pixelColor(x, y).red(), img.pixelColor(x, y).green(), img.pixelColor(x, y).blue()))  # guesses
        s = lx.screen_from_picture(path.stem, img_name, img.width(), img.height(), regions)  # build the screen
        self.hmi.screens[s.name] = s  # add it
        self.hmi.start_screen = self.hmi.start_screen or s.name  # maybe first
        self.screen_name = s.name  # show it
        self.ctx.log(f"Touchscreen: {len(regions)} possible buttons found in {path.name}. Each is marked amber until you confirm it.")  # console
        self._refresh()  # redraw
        return s  # the new screen

    # ---- saving and export -----------------------------------------------------
    def save(self) -> list[Path]:  # write hmi/ (globals.xml, screens/*.xml, bindings.json)
        folder = self.ctx.project.path(HMI_FOLDER)  # target folder
        files = lx.save_folder(self.hmi, folder)  # XML files
        (folder / "bindings.json").write_text(json.dumps(self.bindings, indent=2), encoding="utf-8")  # motor bindings
        self.ctx.project.model.files["hmi"] = HMI_FOLDER  # shared model knows where the HMI lives
        self.ctx.log(f"Touchscreen: saved {len(files)} XML files to {HMI_FOLDER}/")  # console
        return files  # written files

    def export_c(self) -> Path:  # C file that loads the XML and drives motors
        folder = self.ctx.project.path("firmware") / "hmi"  # next to the firmware
        folder.mkdir(parents=True, exist_ok=True)  # make it
        out = folder / "axiom_ui.c"  # file
        out.write_text(lx.export_c_glue(self.hmi, {s: b["motor"] for s, b in self.bindings.items()}), encoding="utf-8")  # write it
        self.ctx.log(f"Touchscreen: wrote {out.relative_to(self.ctx.project.folder)} (not compiled here; build it in Firmware)")  # honest note
        return out  # path

    def check(self) -> list[tuple[str, str]]:  # run the design checks and fill the Problems dock
        rows = lx.check_design(self.hmi)  # find problems
        for severity, text in rows:  # each one
            self.ctx.report(severity, text, self.spec.id)  # Problems dock
        self.ctx.log(f"Touchscreen check: {len(rows)} problem(s)")  # console
        return rows  # for tests

    def _load_existing(self) -> None:  # open hmi/ when the project already has one
        folder = self.ctx.project.path(HMI_FOLDER)  # folder
        if (folder / "screens").exists():  # saved before
            self.hmi = lx.load_folder(folder)  # read it
            b = folder / "bindings.json"  # bindings
            self.bindings = json.loads(b.read_text(encoding="utf-8")) if b.exists() else {}  # read them
            for name, rel in self.hmi.images.items():  # pictures
                img = QImage(str(folder / rel))  # load
                if not img.isNull():  # readable
                    self.images[name] = img  # keep
            self.screen_name = self.hmi.start_screen  # show first screen
        self._refresh()  # draw

    # ---- motors ----------------------------------------------------------------
    def bind_motor(self, subject: str, motor: str, signal: str = "") -> None:  # subject drives a motor
        if not subject or not motor:  # both needed
            self.ctx.report("Warning", "Bind a subject (set 'Bound subject' first) and give a motor name", self.spec.id)  # tell the user
            return  # stop
        self._ensure_subject(subject)  # define it
        self.bindings[subject] = {"motor": motor, "signal": signal}  # store
        self._sync_signals()  # shared model
        self.ctx.log(f"Touchscreen: {subject} drives motor {motor}" + (f" through signal {signal}" if signal else ""))  # console

    def _sync_signals(self) -> None:  # make each bound motor signal exist in the System Model (one undo step)
        m = self.ctx.project.model  # shared model
        missing = [b["signal"] for b in self.bindings.values() if b.get("signal") and not m.signal_by_name(b["signal"])]  # new signals
        if not missing:  # nothing to add
            return  # done
        sigs = [Signal(new_id("sig"), n, "digital", "PWM duty driven by the touchscreen") for n in missing]  # records

        def do() -> None:  # add them
            for s in sigs:  # each one
                m.add_signal(s)  # add

        def undo() -> None:  # remove them
            for s in sigs:  # each one
                m.remove_signal(s.id)  # remove
        self.ctx.project.undo.push(Command("Add touchscreen motor signals", do, undo, self.spec.id))  # undoable

    def set_simulating(self, on: bool) -> None:  # switch between edit and simulate
        if on:  # start
            self.sim = lx.HmiSimulator(self.hmi)  # fresh values
            if self.screen_name:  # simulate from the screen being edited
                self.sim.screen = self.screen_name  # start here
            self.motors = {s: SimulatedMotor(MotorParams(b["motor"], signal=b.get("signal", ""))) for s, b in self.bindings.items()}  # one per binding
            self.sim.listeners.append(self._on_subject)  # feed motors
            self.timer.start()  # run the motor model
        else:  # stop
            self.stop_all()  # zero everything first
            self.timer.stop()  # stop the clock
            self.sim = None  # back to editing
        self.screen_canvas.sim = self.sim  # canvas shows live values
        self.screen_canvas.update()  # redraw

    def _on_subject(self, name: str, value) -> None:  # a subject changed while simulating
        if name in self.motors:  # bound to a motor
            self.motors[name].set_duty(float(value))  # simulated motor
            if self.real_link is not None:  # real hardware connected by the user
                try:  # the board may not answer
                    reply = self.real_link.send(self.bindings[name]["motor"], float(value))  # send it
                    self.log.appendPlainText(f"real motor {self.bindings[name]['motor']}: {reply or 'no reply'}")  # show the answer
                except Exception as exc:  # port error
                    self.ctx.report("Error", f"Real motor link: {exc}", self.spec.id)  # Problems dock

    def _tick(self) -> None:  # advance simulated motors
        parts = []  # status text pieces
        for subj, motor in self.motors.items():  # each motor
            motor.step(self.timer.interval() / 1000.0)  # move the model on
            parts.append(f"{motor.params.name}: {motor.duty:+.0f} % → {motor.rpm:+.0f} rpm")  # status
        self.motor_label.setText(("Motors (simulated): " + ", ".join(parts)) if parts else "Motors: none bound")  # show it
        self.motor_label.setToolTip(MOTOR_LIMITS)  # limits on hover

    def connect_real(self) -> None:  # open the serial link (explicit user button only; the assistant cannot do this)
        if not SerialMotorLink.available():  # pyserial missing
            self.ctx.report("Warning", "Real motors need the pyserial package (bundled in the installer).", self.spec.id)  # honest
            return  # stop
        if not self.port.text().strip():  # no port given
            self.ctx.report("Warning", "Type the board's serial port first, for example COM5", self.spec.id)  # ask
            return  # stop
        link = SerialMotorLink(self.port.text().strip())  # build it
        try:  # port may not exist
            link.open()  # open it
        except Exception as exc:  # failed
            self.ctx.report("Error", f"Could not open {link.port_name}: {exc}", self.spec.id)  # Problems dock
            return  # stop
        self.real_link = link  # connected
        self.ctx.log(f"Touchscreen: real motors connected on {link.port_name}. STOP ALL zeros every motor.")  # console

    def stop_all(self) -> None:  # zero every motor, simulated and real
        for m in self.motors.values():  # simulated
            m.set_duty(0)  # zero
        if self.sim:  # zero the subjects too
            for subj in self.bindings:  # each motor subject
                self.sim._set(subj, 0)  # zero (also sends to real motors)
        if self.real_link is not None:  # real hardware
            try:  # best effort
                self.real_link.stop_all([b["motor"] for b in self.bindings.values()])  # zero
            except Exception as exc:  # port error
                self.ctx.report("Error", f"STOP could not reach the board: {exc}. Cut motor power.", self.spec.id)  # urgent
        self.screen_canvas.update()  # redraw

    # ---- clicks and refresh ----------------------------------------------------
    def _on_canvas_click(self, w: lx.UiWidget | None) -> None:  # canvas click
        if self.sim and w:  # simulate mode: press it
            done = self.sim.press(w)  # run its events
            frac = getattr(self.screen_canvas, "touch_frac", None)  # touch position on a slider
            if not done and frac is not None and w.tag == "lv_slider":  # dragging a bound slider
                lo, hi = float(w.attrs.get("min_value", 0)), float(w.attrs.get("max_value", 100))  # range
                done = self.sim.drag(w, lo + frac * (hi - lo))  # set the bound subject
            if not done and w.tag in ("lv_switch", "lv_checkbox"):  # toggles flip their bound subject
                cur = self.sim.widget_value(w)  # current state
                done = self.sim.drag(w, 0 if cur else 1)  # flip
            for line in done:  # log each action
                self.log.appendPlainText(line)  # show it
            if self.sim.screen != self.screen_name:  # screen changed
                self.screen_name = self.sim.screen  # follow it
                self._refresh()  # redraw
            self.screen_canvas.update()  # redraw values
        else:  # edit mode: select it
            self._fill_inspector(w)  # show properties

    def _on_tree_click(self, item: QTreeWidgetItem) -> None:  # tree click selects screen or widget
        data = item.data(0, Qt.UserRole)  # (screen, widget name)
        if not data:  # header row
            return  # nothing to do
        self.screen_name = data[0]  # open the screen
        w = self.screen.find(data[1]) if data[1] and self.screen else None  # widget
        self.screen_canvas.current = w  # select it
        self._fill_inspector(w)  # show it
        self._refresh(rebuild_tree=False)  # redraw only

    def _refresh(self, rebuild_tree: bool = True) -> None:  # redraw canvas and tree
        s = self.screen  # current screen
        self.screen_canvas.screen = s  # draw it
        self.screen_canvas.background = self.images.get(s.background) if s else None  # its picture
        self.screen_canvas.update()  # repaint
        if not rebuild_tree:  # only the canvas
            return  # done
        self.tree.clear()  # rebuild
        for name, scr in self.hmi.screens.items():  # each screen
            top = QTreeWidgetItem([("▶ " if name == self.screen_name else "") + name])  # screen row
            top.setData(0, Qt.UserRole, (name, ""))  # remember it
            self.tree.addTopLevelItem(top)  # add
            for w in scr.all_widgets():  # each widget
                item = QTreeWidgetItem([("⚠ " if w.uncertain else "") + f"{w.name or w.tag}  ({w.tag.removeprefix('lv_')})"])  # widget row
                item.setData(0, Qt.UserRole, (name, w.name))  # remember it
                top.addChild(item)  # add
            top.setExpanded(name == self.screen_name)  # open the current screen
        if self.hmi.subjects:  # subjects section
            subs = QTreeWidgetItem(["Subjects"])  # header
            self.tree.addTopLevelItem(subs)  # add
            for sname in self.hmi.subjects:  # each subject
                motor = self.bindings.get(sname, {}).get("motor")  # bound motor
                subs.addChild(QTreeWidgetItem([sname + (f"  → motor {motor}" if motor else "")]))  # row
            subs.setExpanded(True)  # open

    def familiar_shortcuts(self) -> dict[str, str]:  # panel HMI editor style keys
        return {"F5": "Simulate", "Ctrl+S": "Save XML", "Delete": "Delete widget"}  # layout conventions only
