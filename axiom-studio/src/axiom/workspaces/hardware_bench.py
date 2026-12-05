"""Hardware bench: the real-board panels under the Firmware editor (probe, live watch, registers, pins, comms, motor test, ROS 2, HIL compare).

Every panel also works with no hardware through the fake probe and fake board, and says so on screen when it does.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import sys  # python executable for the fake OpenOCD
import time  # timer deltas
from pathlib import Path  # file paths

from PySide6.QtCore import QRectF, Qt, QTimer  # geometry, flags, timers
from PySide6.QtGui import QColor, QFont, QPainter, QPen  # drawing
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,  # widgets
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit,  # more widgets
                               QPlainTextEdit, QPushButton, QSlider, QSpinBox,  # more widgets
                               QTableWidget, QTableWidgetItem, QTabWidget,  # more widgets
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..engines import hil, live_watch, motor_bench, probe, ros_bridge, svd  # hardware engines
from ..engines.elf_symbols import ram_symbols, read_symbols  # ELF variables
from ..engines.fake_openocd import FakeTclServer  # pretend OpenOCD
from ..engines.live_pins import read_pin_states  # pin levels
from ..engines.motor_drive import MotorParams  # motor model for HIL
from ..engines.openocd import OpenOcd, OpenOcdConfig, OpenOcdError, TclClient  # OpenOCD
from ..engines.serial_monitor import LINE_ENDINGS, SerialMonitor, list_port_details  # comms
from .analysis_plots import LinePlot  # simple plot

FAKE_PORT = "Fake board (no hardware)"  # port list entry for the pretend board
FAKE_OPENOCD = [sys.executable, "-m", "axiom.engines.fake_openocd"]  # launcher for the pretend OpenOCD


def _table(headers: list[str]) -> QTableWidget:  # helper: empty table with headers
    t = QTableWidget(0, len(headers))  # table
    t.setHorizontalHeaderLabels(headers)  # headers
    t.horizontalHeader().setStretchLastSection(True)  # last column fills
    return t  # finished


def _fill(table: QTableWidget, rows: list[tuple]) -> None:  # helper: replace all rows
    table.setRowCount(len(rows))  # size
    for r, row in enumerate(rows):  # each row
        for c, value in enumerate(row):  # each cell
            table.setItem(r, c, QTableWidgetItem(str(value)))  # set it


def _note(text: str) -> QLabel:  # small wrapped grey note (limits and fidelity)
    lab = QLabel(text)  # label
    lab.setWordWrap(True)  # wrap
    lab.setStyleSheet("color: #9aa3b2; font-size: 11px;")  # quiet
    return lab  # finished


class PinDiagram(QWidget):  # MCU drawn as a chip with each assigned pin, its signal and its live level
    def __init__(self) -> None:  # empty
        super().__init__()  # Qt setup
        self.setMinimumSize(420, 220)  # usable size
        self.pins: list[tuple[str, str]] = []  # (pin, signal)
        self.levels: dict[str, tuple[int, int]] = {}  # signal -> (input level, output level)
        self.title = "MCU"  # chip text
        self.source = "no live data yet"  # where the levels came from

    def set_pins(self, title: str, pins: list[tuple[str, str]]) -> None:  # assigned pins from the model
        self.title, self.pins = title, sorted(pins)  # store
        self.update()  # repaint

    def set_levels(self, levels: dict[str, tuple[int, int]], source: str) -> None:  # new live levels
        self.levels, self.source = dict(levels), source  # store
        self.update()  # repaint

    def paintEvent(self, _event) -> None:  # draw
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#11151c"))  # dark canvas
        half = (len(self.pins) + 1) // 2  # pins per side
        row_h = 20  # pin spacing
        body = QRectF(self.width() / 2 - 70, 30, 140, max(60, half * row_h + 20))  # chip body
        p.setPen(QPen(QColor("#9aa3b2"), 1.5))  # outline
        p.setBrush(QColor("#1c2230"))  # body fill
        p.drawRoundedRect(body, 6, 6)  # chip
        p.setPen(QColor("#d0d6e0"))  # text
        p.drawText(body, Qt.AlignCenter, self.title)  # part number
        p.setFont(QFont("Consolas", 8))  # small mono text
        for i, (pin, signal) in enumerate(self.pins):  # each pin
            left = i < half  # side
            y = body.top() + 20 + (i if left else i - half) * row_h  # row
            x0 = body.left() if left else body.right()  # body edge
            x1 = x0 - 24 if left else x0 + 24  # pin end
            level = self.levels.get(signal)  # live level
            high = bool(level and (level[0] or level[1]))  # driven or read high
            colour = QColor("#4ADE80") if high else QColor("#5b6472")  # green when high
            p.setPen(QPen(colour, 3))  # pin stroke
            p.drawLine(x0, y, x1, y)  # pin
            word = "" if level is None else ("● HIGH" if high else "○ low")  # shape plus word, never colour alone
            text = f"{pin} {signal} {word}" if left else f"{word} {signal} {pin}"  # label
            p.setPen(QColor("#d0d6e0"))  # text colour
            rect = QRectF(4, y - 8, x1 - 8, 16) if left else QRectF(x1 + 4, y - 8, self.width() - x1 - 8, 16)  # label box
            p.drawText(rect, (Qt.AlignRight if left else Qt.AlignLeft) | Qt.AlignVCenter, text)  # label
        p.setPen(QColor("#9aa3b2"))  # footer colour
        p.drawText(8, self.height() - 8, f"Levels: {self.source}")  # where the data came from
        p.end()  # finish


class HardwareBench(QTabWidget):  # all real-hardware panels in one tab widget
    def __init__(self, ctx, firmware_page) -> None:  # build every tab
        super().__init__()  # Qt setup
        self.ctx = ctx  # shared state
        self.fw = firmware_page  # the Firmware workspace (MCU, folder, debug session)
        self.tcl: TclClient | None = None  # live memory connection
        self.fake_server: FakeTclServer | None = None  # pretend OpenOCD when no probe
        self.live_ocd: OpenOcd | None = None  # OpenOCD started by this panel (not by the debugger)
        self.watch = live_watch.LiveWatch()  # watched variables
        self.bench = motor_bench.MotorBench()  # motor test logic
        self.bridge: ros_bridge.SerialRosBridge | None = None  # ROS 2 link
        self.monitor: SerialMonitor | None = None  # comms monitor
        self.last_hil: hil.HilRun | None = None  # last comparison
        self._last_t = time.monotonic()  # timer reference
        self.addTab(self._probe_tab(), "Probe")  # tab
        self.addTab(self._watch_tab(), "Live watch")  # tab
        self.addTab(self._regs_tab(), "Registers")  # tab
        self.addTab(self._pins_tab(), "Pins")  # tab
        self.addTab(self._comms_tab(), "Comms")  # tab
        self.addTab(self._motor_tab(), "Motor test")  # tab
        self.addTab(self._ros_tab(), "ROS 2")  # tab
        self.addTab(self._hil_tab(), "HIL compare")  # tab
        self.live_timer = QTimer(self)  # live watch and pins sampling
        self.live_timer.setInterval(100)  # 10 Hz
        self.live_timer.timeout.connect(self.sample_live)  # handler
        self.motor_timer = QTimer(self)  # motor bench, ROS bridge
        self.motor_timer.setInterval(20)  # 50 Hz
        self.motor_timer.timeout.connect(self._motor_tick)  # handler
        self.motor_timer.start()  # always running (it does nothing while disconnected)
        self.comms_timer = QTimer(self)  # comms monitor
        self.comms_timer.setInterval(50)  # 20 Hz
        self.comms_timer.timeout.connect(self._drain_comms)  # handler
        ctx.live_pins.connect(lambda levels: None if self.tcl else self.pins_view.set_levels(levels, "debugger stop"))  # levels read when the debugger halts (live link has its own label)
        if hasattr(ctx, "stop_all"):  # app-wide STOP ALL in the top bar
            ctx.stop_all.connect(lambda: self.stop_all("top bar STOP ALL"))  # listen

    # ==== Probe ==================================================================
    def _probe_tab(self) -> QWidget:  # detect, test, connect live
        w = QWidget()  # page
        lay = QVBoxLayout(w)  # layout
        row = QHBoxLayout()  # buttons
        self.fake_probe = QCheckBox("Use fake probe (no hardware)")  # demo / test mode
        detect = QPushButton("Detect probes")  # USB scan
        detect.clicked.connect(self.detect_probes)  # wire
        test = QPushButton("Test connection")  # connect and exit
        test.clicked.connect(self.test_connection)  # wire
        self.live_btn = QPushButton("Connect live")  # start live memory access
        self.live_btn.clicked.connect(self.toggle_live)  # wire
        self.under_reset = QCheckBox("Connect under reset")  # NRST held while connecting
        for x in (detect, test, self.live_btn, self.under_reset, self.fake_probe):  # each control
            row.addWidget(x)  # add
        row.addStretch(1)  # push left
        lay.addLayout(row)  # add row
        self.probe_table = _table(["Type", "Model", "Serial", "COM port"])  # probes found
        lay.addWidget(self.probe_table, 1)  # add
        self.probe_status = QLabel("Not connected")  # status line
        self.probe_status.setObjectName("Mono")  # mono font
        lay.addWidget(self.probe_status)  # add
        self.advice = QPlainTextEdit()  # plain advice after a failure
        self.advice.setReadOnly(True)  # read only
        self.advice.setMaximumHeight(110)  # compact
        self.advice.setPlaceholderText("If something goes wrong, the reason and what to try appear here.")  # hint
        lay.addWidget(self.advice)  # add
        lay.addWidget(_note("Engine: OpenOCD. Untested on real hardware so far: everything here is tested against a fake OpenOCD and fake target."))  # honest note
        return w  # page

    def _config(self) -> OpenOcdConfig:  # OpenOCD settings from the firmware page
        serial = ""  # chosen probe
        row = self.probe_table.currentRow()  # selected probe
        if row >= 0 and self.probe_table.item(row, 2):  # a probe is selected
            serial = self.probe_table.item(row, 2).text()  # its serial
        return OpenOcdConfig(self.fw.mcu(), self.fw.probe.currentText(), serial=serial, connect_under_reset=self.under_reset.isChecked())  # settings

    def _ocd_exe(self):  # real OpenOCD or the fake
        return FAKE_OPENOCD if self.fake_probe.isChecked() else self.ctx.settings.engine_paths.get("openocd")  # launcher

    def detect_probes(self) -> list[probe.ProbeInfo]:  # USB scan
        found = probe.detect_probes()  # real scan
        _fill(self.probe_table, [(p.kind, p.model, p.serial, p.com_port) for p in found])  # show
        self.advice.setPlainText("" if found else probe.NO_PROBE_FALLBACK)  # fallback when none
        self.ctx.log(f"Probe scan: {len(found)} probe(s) found")  # console
        return found  # for tests

    def _explain(self, exc: Exception) -> None:  # show a failure in plain words
        diag = exc.diagnosis if isinstance(exc, OpenOcdError) else probe.Diagnosis("error", str(exc))  # advice
        self.advice.setPlainText(probe.format_diagnosis(diag))  # show
        self.ctx.report("Error", diag.title, "firmware")  # Problems dock
        if diag.code == "no_probe":  # nothing plugged in
            self.fake_probe.setStyleSheet("font-weight: 600;")  # point at the fallback

    def test_connection(self) -> bool:  # connect, list targets, exit
        try:  # may fail
            log = OpenOcd(self._config(), self._ocd_exe()).check()  # run
        except Exception as exc:  # failure
            self._explain(exc)  # explain
            self.probe_status.setText("✕ Connection test failed")  # status
            return False  # failed
        self.advice.setPlainText("")  # clear
        self.probe_status.setText("✓ Probe and target answer" + (" (fake probe)" if self.fake_probe.isChecked() else ""))  # status
        self.ctx.log(log[-800:])  # console
        return True  # ok

    def toggle_live(self) -> None:  # start or stop live memory access
        if self.tcl:  # connected
            self.disconnect_live()  # stop
        else:  # not connected
            self.connect_live()  # start

    def connect_live(self) -> bool:  # Tcl connection for live watch, registers and pins
        try:  # may fail
            if self.fake_probe.isChecked():  # pretend target
                self.fake_server = FakeTclServer()  # serve fake memory
                port = self.fake_server.port  # its port
            elif self.fw.ocd is not None:  # the debugger already runs OpenOCD
                port = self.fw.ocd.config.tcl_port  # share it
            else:  # start OpenOCD without halting the CPU
                self.live_ocd = OpenOcd(self._config(), self._ocd_exe())  # server
                self.live_ocd.start_server()  # start
                port = self.live_ocd.config.tcl_port  # its port
            self.tcl = TclClient(port=port)  # connect
        except Exception as exc:  # failure
            self._explain(exc)  # explain
            self.disconnect_live()  # clean up
            return False  # failed
        self.watch.reader = self.tcl  # live watch reads through it
        self.live_timer.start()  # sample
        self.live_btn.setText("Disconnect live")  # label
        self.probe_status.setText("● Live (CPU keeps running)" + (" — fake target, values are made up" if self.fake_server else ""))  # status
        self.ctx.log("Live memory access connected. " + live_watch.LIMITS)  # console with limits
        return True  # ok

    def disconnect_live(self) -> None:  # stop live access
        self.live_timer.stop()  # stop sampling
        if self.tcl:  # connected
            try:  # socket may be gone
                self.tcl.close()  # close
            except OSError:  # already closed
                pass  # fine
        if self.fake_server:  # fake running
            self.fake_server.close()  # stop it
        if self.live_ocd:  # our OpenOCD
            self.live_ocd.stop_server()  # stop it
        self.tcl = self.fake_server = self.live_ocd = None  # forget
        self.watch.reader = None  # no reader
        self.live_btn.setText("Connect live")  # label
        self.probe_status.setText("Not connected")  # status

    # ==== Live watch =============================================================
    def _watch_tab(self) -> QWidget:  # variables and addresses while running
        w = QWidget()  # page
        lay = QVBoxLayout(w)  # layout
        row = QHBoxLayout()  # add controls
        self.sym_combo = QComboBox()  # variables from the ELF
        self.sym_combo.setEditable(True)  # filterable
        self.sym_combo.setMinimumWidth(180)  # room for names
        load = QPushButton("Load symbols")  # read the ELF
        load.clicked.connect(self.load_symbols)  # wire
        self.type_combo = QComboBox()  # decode type
        self.type_combo.addItems(["auto", *live_watch.TYPES])  # types
        add = QPushButton("Watch")  # add item
        add.clicked.connect(self.add_watch_item)  # wire
        self.addr_edit = QLineEdit()  # raw address
        self.addr_edit.setPlaceholderText("or address, e.g. 0x40020010")  # hint
        export = QPushButton("Export CSV")  # export
        export.clicked.connect(lambda: self.ctx.log(f"Live watch saved to {self.watch.export_csv(self.ctx.project.path('runs/live_watch.csv'))}"))  # wire
        for x in (load, self.sym_combo, self.addr_edit, self.type_combo, add, export):  # each control
            row.addWidget(x)  # add
        lay.addLayout(row)  # add row
        self.watch_table = _table(["Name", "Address", "Type", "Value", "Error"])  # values
        self.watch_plot = LinePlot()  # history
        split = QHBoxLayout()  # table | plot
        split.addWidget(self.watch_table, 1)  # table
        split.addWidget(self.watch_plot, 1)  # plot
        lay.addLayout(split, 1)  # add
        lay.addWidget(_note(f"Engine: {live_watch.ENGINE}. Limits: {live_watch.LIMITS}"))  # limits
        return w  # page

    def load_symbols(self) -> int:  # variables from the built ELF
        elf = self.fw.folder / "build" / "firmware.elf"  # program
        if not elf.exists():  # not built
            self.ctx.report("Warning", "Build the firmware first (Ctrl B) so the live watch can find its variables", "firmware")  # hint
            return 0  # nothing
        self.symbols = {s.name: s for s in ram_symbols(read_symbols(elf))}  # RAM variables
        self.sym_combo.clear()  # empty
        self.sym_combo.addItems(sorted(self.symbols))  # names
        return len(self.symbols)  # count

    def add_watch_item(self) -> None:  # add the chosen variable or address
        t = self.type_combo.currentText()  # type
        addr = self.addr_edit.text().strip()  # raw address
        try:  # bad input
            if addr:  # address wins
                self.watch.add_address(addr, int(addr, 0), "uint32" if t == "auto" else t)  # raw
                self.addr_edit.clear()  # clear
            else:  # symbol
                sym = getattr(self, "symbols", {}).get(self.sym_combo.currentText())  # chosen
                if sym is None:  # unknown
                    raise ValueError("Pick a variable after Load symbols, or type an address")  # hint
                self.watch.add_symbol(sym, None if t == "auto" else t)  # add
        except ValueError as exc:  # refuse
            self.ctx.report("Warning", str(exc), "firmware")  # tell
        self._show_watch()  # refresh

    def _show_watch(self) -> None:  # table and plot
        _fill(self.watch_table, [(i.name, f"0x{i.address:08X}", i.type, "" if i.value is None else f"{i.value:g}", i.error) for i in self.watch.items])  # rows
        series = {i.name: ([t for t, _ in i.history[-300:]], [v for _, v in i.history[-300:]]) for i in self.watch.items[:5] if i.history}  # newest points
        self.watch_plot.set_series("Live watch", series)  # plot

    def sample_live(self) -> None:  # one live round: watch, pins, open register page
        if not self.tcl:  # not connected
            return  # nothing
        try:  # probe may be unplugged
            if self.watch.items:  # something to read
                self.watch.sample()  # read
                self._show_watch()  # show
            if self.currentWidget() is self.pins_page:  # pins tab open
                self.read_pins()  # update
            if self.currentWidget() is self.regs_page and self.regs_auto.isChecked():  # registers on auto
                self.read_registers()  # update
        except ConnectionError as exc:  # link lost
            self.ctx.report("Error", f"Live link lost: {exc}", "firmware")  # tell
            self.disconnect_live()  # stop

    # ==== Registers ==============================================================
    def _regs_tab(self) -> QWidget:  # SVD peripheral view
        self.regs_page = QWidget()  # page
        lay = QVBoxLayout(self.regs_page)  # layout
        row = QHBoxLayout()  # controls
        self.periph_combo = QComboBox()  # peripheral picker
        reload_btn = QPushButton("Load register map")  # read SVD
        reload_btn.clicked.connect(self.load_peripherals)  # wire
        read = QPushButton("Read")  # read once
        read.clicked.connect(self.read_registers)  # wire
        self.regs_auto = QCheckBox("Auto refresh")  # follow live
        for x in (reload_btn, self.periph_combo, read, self.regs_auto):  # each control
            row.addWidget(x)  # add
        row.addStretch(1)  # push left
        lay.addLayout(row)  # add row
        self.regs_tree = QTreeWidget()  # register -> fields
        self.regs_tree.setHeaderLabels(["Register / field", "Address / bits", "Value", "Description"])  # columns
        lay.addWidget(self.regs_tree, 1)  # add
        self.regs_source = _note("No register map loaded")  # source note
        lay.addWidget(self.regs_source)  # add
        return self.regs_page  # page

    def load_peripherals(self) -> int:  # built-in subset or the project's SVD
        self.peripherals, source = svd.peripherals_for(self.fw.mcu(), self.fw.folder)  # load
        self.periph_combo.clear()  # empty
        self.periph_combo.addItems([p.name for p in self.peripherals])  # names
        self.regs_source.setText(f"Register map: {source}. Reading a register while the CPU runs is safe for most registers; clear-on-read registers (for example USART DR) lose data.")  # honest note
        return len(self.peripherals)  # count

    def read_registers(self) -> None:  # read every register of the chosen peripheral
        if not getattr(self, "peripherals", None):  # not loaded
            self.load_peripherals()  # load now
        periph = next((p for p in self.peripherals if p.name == self.periph_combo.currentText()), None)  # chosen
        if periph is None or not self.tcl:  # nothing to read
            return  # skip
        self.regs_tree.clear()  # empty
        for reg in periph.registers:  # each register
            if periph.name.startswith("USART") and reg.name == "DR":  # clear-on-read
                QTreeWidgetItem(self.regs_tree, [reg.name, f"0x{periph.base + reg.offset:08X}", "not read", "reading would drop a received byte"])  # skip it
                continue  # next
            value = self.tcl.read_word(periph.base + reg.offset)  # read
            item = QTreeWidgetItem(self.regs_tree, [reg.name, f"0x{periph.base + reg.offset:08X}", f"0x{value:08X}", reg.description])  # register row
            for name, v, desc in svd.decode(reg, value):  # each field
                f = next(x for x in reg.fields if x.name == name)  # field info
                QTreeWidgetItem(item, [name, f"[{f.offset + f.width - 1}:{f.offset}]", str(v), desc])  # field row

    # ==== Pins ===================================================================
    def _pins_tab(self) -> QWidget:  # chip picture with live levels
        self.pins_page = QWidget()  # page
        lay = QVBoxLayout(self.pins_page)  # layout
        self.pins_view = PinDiagram()  # drawing
        lay.addWidget(self.pins_view, 1)  # add
        lay.addWidget(_note("Pin levels come from the GPIO input/output registers: while running (live link) or at each debugger stop. "  # honest note, part 1
                            "They are the MCU's view of the pin, not a voltage measurement. Also shown in Circuit and PCB > Pin map."))  # part 2
        self.refresh_pins()  # first fill
        return self.pins_page  # page

    def refresh_pins(self) -> None:  # pins from the model
        m = self.ctx.project.model  # model
        part = m.part_by_designator("U1")  # MCU
        pins = [(p.pin, m.signals[p.signal_id].name) for p in (m.pins_for_part(part.id) if part else []) if p.signal_id in m.signals]  # assigned pins
        self.pins_view.set_pins(self.fw.mcu(), pins)  # draw

    def read_pins(self) -> None:  # live levels through the Tcl link
        self.refresh_pins()  # model may have changed
        try:  # unsupported family
            states = read_pin_states(self.ctx.project.model, self.fw.mcu(), self.tcl.read_word)  # read
        except ValueError as exc:  # family not supported
            self.pins_view.set_levels({}, str(exc))  # say so
            return  # done
        levels = {s.signal: (s.level, s.output) for s in states}  # by signal
        self.pins_view.set_levels(levels, "live, CPU running" + (" (fake target)" if self.fake_server else ""))  # draw
        self.ctx.live_pins.emit(levels)  # Circuit and PCB pin map too

    # ==== Comms ==================================================================
    def _comms_tab(self) -> QWidget:  # serial / USB CDC monitor with send box and hex view
        w = QWidget()  # page
        lay = QVBoxLayout(w)  # layout
        row = QHBoxLayout()  # port row
        self.comms_port = QComboBox()  # ports
        self.comms_port.setEditable(True)  # typing allowed (COM7, loop://)
        refresh = QPushButton("Ports")  # rescan
        refresh.clicked.connect(self.refresh_ports)  # wire
        self.comms_baud = QComboBox()  # baud
        self.comms_baud.addItems(["115200", "9600", "57600", "230400", "460800", "921600"])  # rates
        self.comms_btn = QPushButton("Open")  # open/close
        self.comms_btn.clicked.connect(self.toggle_comms)  # wire
        self.comms_hex = QCheckBox("Hex")  # hex view
        for x in (refresh, self.comms_port, self.comms_baud, self.comms_btn, self.comms_hex):  # each control
            row.addWidget(x)  # add
        row.addStretch(1)  # push left
        lay.addLayout(row)  # add row
        self.comms_text = QPlainTextEdit()  # received text
        self.comms_text.setReadOnly(True)  # read only
        self.comms_text.setMaximumBlockCount(5000)  # bounded
        self.comms_text.setFont(QFont("Consolas", 9))  # mono
        self.comms_plot = LinePlot()  # numbers found in lines
        split = QHBoxLayout()  # text | plot
        split.addWidget(self.comms_text, 1)  # text
        split.addWidget(self.comms_plot, 1)  # plot
        lay.addLayout(split, 1)  # add
        send_row = QHBoxLayout()  # send row
        self.comms_send = QLineEdit()  # text to send
        self.comms_send.setPlaceholderText("Text to send")  # hint
        self.comms_send.returnPressed.connect(self.send_comms)  # Enter sends
        self.comms_ending = QComboBox()  # line ending
        self.comms_ending.addItems(list(LINE_ENDINGS))  # choices
        send = QPushButton("Send")  # send
        send.clicked.connect(self.send_comms)  # wire
        for x in (self.comms_send, self.comms_ending, send):  # each control
            send_row.addWidget(x)  # add
        lay.addLayout(send_row)  # add
        self.comms_status = _note("Closed. Lines are logged to runs/serial.log; name=value pairs are plotted.")  # status
        lay.addWidget(self.comms_status)  # add
        self.refresh_ports()  # first scan
        return w  # page

    def refresh_ports(self) -> None:  # list ports with USB ids
        self.comms_port.clear()  # empty
        for d in list_port_details():  # each port
            self.comms_port.addItem(f"{d['port']}", d["port"])  # entry
            self.comms_port.setItemData(self.comms_port.count() - 1, f"{d['description']} {d['usb']}", Qt.ToolTipRole)  # tooltip with USB id
        self.comms_port.addItem("loop://", "loop://")  # loopback for trying it out

    def toggle_comms(self) -> None:  # open or close
        if self.monitor:  # open
            self.comms_timer.stop()  # stop draining
            self.monitor.close()  # close
            self.monitor = None  # forget
            self.comms_btn.setText("Open")  # label
            self.comms_status.setText("Closed")  # status
            return  # done
        port = self.comms_port.currentText().strip()  # chosen
        try:  # port may not exist or be busy
            self.monitor = SerialMonitor(port, int(self.comms_baud.currentText()), self.ctx.project.path("runs/serial.log"))  # open with logging
        except Exception as exc:  # failure
            self.ctx.report("Error", f"Comms: could not open {port}: {exc}. Close other programs using it, or check the cable.", "firmware")  # plain message
            return  # stop
        self.comms_btn.setText("Close")  # label
        self.comms_timer.start()  # drain
        self.comms_status.setText(f"Open: {port} at {self.comms_baud.currentText()} baud")  # status

    def send_comms(self) -> None:  # send the typed line
        if self.monitor and self.comms_send.text():  # open with text
            self.monitor.send_line(self.comms_send.text(), self.comms_ending.currentText())  # send
            self.comms_text.appendPlainText(f"→ {self.comms_send.text()}")  # echo
            self.comms_send.clear()  # clear

    def _drain_comms(self) -> None:  # move received data to the screen
        if not self.monitor:  # closed
            return  # nothing
        if self.comms_hex.isChecked():  # hex view
            self.comms_text.setPlainText(self.monitor.hex_view("rx"))  # newest bytes
        else:  # text view
            while not self.monitor.lines.empty():  # each line
                self.comms_text.appendPlainText(self.monitor.lines.get_nowait()[1])  # show
        series = {k: ([t for t, _ in v[-300:]], [y for _, y in v[-300:]]) for k, v in list(self.monitor.series.items())[:5]}  # newest numbers
        if series:  # any
            self.comms_plot.set_series("Numbers in received lines", series)  # plot
        self.comms_status.setText(f"Open. RX {self.monitor.rx_bytes} B, TX {self.monitor.tx_bytes} B")  # counters

    # ==== Motor test =============================================================
    def _motor_tab(self) -> QWidget:  # arm, sliders, limits, STOP ALL
        w = QWidget()  # page
        lay = QVBoxLayout(w)  # layout
        row = QHBoxLayout()  # connection row
        self.motor_port = QComboBox()  # port or fake
        self.motor_port.setEditable(True)  # typing allowed
        self.motor_port.addItem(FAKE_PORT)  # fake first: safe default
        self.motor_port.addItems([d["port"] for d in list_port_details()])  # real ports
        self.motor_connect_btn = QPushButton("Connect")  # connect
        self.motor_connect_btn.clicked.connect(self.toggle_motor_link)  # wire
        self.arm_btn = QPushButton("Arm")  # arm
        self.arm_btn.clicked.connect(self.arm_motors)  # wire
        self.stop_btn = QPushButton("■ STOP ALL")  # always visible here and in the toolbar
        self.stop_btn.setObjectName("Danger")  # red
        self.stop_btn.setMinimumHeight(36)  # big target
        self.stop_btn.clicked.connect(lambda: self.stop_all("user"))  # wire
        for x in (self.motor_port, self.motor_connect_btn, self.arm_btn, self.stop_btn):  # each control
            row.addWidget(x)  # add
        lay.addLayout(row)  # add row
        settings = QHBoxLayout()  # ramp and cap
        self.ramp_spin = QDoubleSpinBox()  # ramp rate
        self.ramp_spin.setRange(5, 500)  # %/s
        self.ramp_spin.setValue(self.bench.ramp_pct_per_s)  # default
        self.ramp_spin.setSuffix(" %/s ramp")  # unit
        self.ramp_spin.valueChanged.connect(lambda v: setattr(self.bench, "ramp_pct_per_s", v))  # wire
        self.cap_spin = QDoubleSpinBox()  # duty cap
        self.cap_spin.setRange(5, 100)  # percent
        self.cap_spin.setValue(self.bench.max_duty)  # default
        self.cap_spin.setSuffix(" % duty cap")  # unit
        self.cap_spin.valueChanged.connect(lambda v: setattr(self.bench, "max_duty", v))  # wire
        settings.addWidget(self.ramp_spin)  # add
        settings.addWidget(self.cap_spin)  # add
        settings.addStretch(1)  # push left
        lay.addLayout(settings)  # add
        grid = QGridLayout()  # one row per motor
        self.sliders: dict[str, QSlider] = {}  # duty sliders
        self.limits: dict[str, QSpinBox] = {}  # current limits
        self.readouts: dict[str, QLabel] = {}  # live values
        for r, name in enumerate(self.bench.channels):  # each motor
            grid.addWidget(QLabel(name), r, 0)  # name
            s = QSlider(Qt.Horizontal)  # duty
            s.setRange(-100, 100)  # percent
            s.valueChanged.connect(lambda v, n=name: self.set_motor(n, v))  # wire
            grid.addWidget(s, r, 1)  # add
            lim = QSpinBox()  # current limit
            lim.setRange(50, 5000)  # mA
            lim.setValue(int(self.bench.channels[name].limit_ma))  # default
            lim.setSuffix(" mA limit")  # unit
            lim.valueChanged.connect(lambda v, n=name: self.bench.set_limit(n, v))  # wire
            grid.addWidget(lim, r, 2)  # add
            out = QLabel("-")  # readout
            out.setObjectName("Mono")  # mono
            grid.addWidget(out, r, 3)  # add
            self.sliders[name], self.limits[name], self.readouts[name] = s, lim, out  # keep
        lay.addLayout(grid)  # add
        fault_row = QHBoxLayout()  # fault line
        self.fault_label = QLabel("No fault")  # status
        clear = QPushButton("Clear fault")  # acknowledge
        clear.clicked.connect(self.clear_motor_fault)  # wire
        fault_row.addWidget(self.fault_label, 1)  # add
        fault_row.addWidget(clear)  # add
        lay.addLayout(fault_row)  # add
        self.motor_plot = LinePlot()  # rpm and current
        lay.addWidget(self.motor_plot, 1)  # add
        self.motor_log = QPlainTextEdit()  # events
        self.motor_log.setReadOnly(True)  # read only
        self.motor_log.setMaximumHeight(90)  # compact
        lay.addWidget(self.motor_log)  # add
        gen = QPushButton("Add board-side C code (protocol, watchdog, current limit)")  # firmware side
        gen.clicked.connect(self.write_board_code)  # wire
        lay.addWidget(gen)  # add
        lay.addWidget(_note(motor_bench.LIMITS))  # honest limits
        return w  # page

    def toggle_motor_link(self) -> None:  # connect or disconnect the motor board
        if self.bench.connected:  # connected
            self.bench.disconnect()  # stops motors first
            self.motor_connect_btn.setText("Connect")  # label
            self._reset_sliders()  # zero sliders
            return  # done
        name = self.motor_port.currentText().strip()  # chosen port
        try:  # port may fail
            self.bench.connect(motor_bench.FakeMotorBoard(tuple(self.bench.channels)) if name == FAKE_PORT else motor_bench.SerialTransport(name))  # fake or real
        except Exception as exc:  # failure
            self.ctx.report("Error", f"Motor test: could not open {name}: {exc}", "firmware")  # plain message
            return  # stop
        self.motor_connect_btn.setText("Disconnect")  # label

    def arm_motors(self) -> bool:  # user presses Arm
        try:  # may be refused
            self.bench.arm()  # arm
        except RuntimeError as exc:  # refused
            self.ctx.report("Warning", f"Motor test: {exc}", "firmware")  # tell
            return False  # not armed
        return True  # armed

    def set_motor(self, name: str, value: int) -> None:  # slider moved
        if not self.bench.armed:  # disarmed: the slider must not show a speed that is not being driven
            if value:  # moved away from zero
                self._reset_sliders()  # snap back to 0
                self.fault_label.setText("Press Arm first: motors do not move while disarmed")  # say why
            return  # nothing is sent
        clamped = self.bench.set_target(name, value)  # target (clamped to the cap)
        if clamped != value:  # cap applied
            self.sliders[name].blockSignals(True)  # avoid a loop
            self.sliders[name].setValue(int(clamped))  # show the real target
            self.sliders[name].blockSignals(False)  # restore

    def _reset_sliders(self) -> None:  # every slider to zero without sending
        for s in self.sliders.values():  # each slider
            s.blockSignals(True)  # quiet
            s.setValue(0)  # zero
            s.blockSignals(False)  # restore

    def stop_all(self, reason: str = "user") -> None:  # STOP ALL from any button
        self.bench.stop_all(reason)  # bench first
        self._reset_sliders()  # sliders show zero
        self.bench.tick(0.0)  # deliver the stop to a fake board at once
        self.ctx.log(f"STOP ALL ({reason}): stop sent to every motor")  # console

    def clear_motor_fault(self) -> None:  # user acknowledges the fault
        if self.bench.fault:  # something latched
            self.bench.clear_fault()  # clear

    def write_board_code(self) -> Path:  # add the C protocol code to the firmware project
        path = self.fw.folder / "axiom_motor.c"  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        if not path.exists():  # never overwrite user code
            path.write_text(motor_bench.board_snippet(), encoding="utf-8")  # write
        self.fw.refresh_tree()  # show it
        self.ctx.log(f"Added {path.name}: fill in axiom_pwm_set, axiom_current_ma, axiom_ticks and axiom_rpm for your board")  # hint
        return path  # path

    def _motor_tick(self) -> None:  # 50 Hz: bench, ROS bridge, readouts
        now = time.monotonic()  # time
        dt, self._last_t = min(0.1, now - self._last_t), now  # step (capped after a pause)
        if not self.bench.connected:  # idle
            return  # nothing
        self.bench.tick(dt)  # run
        if self.bridge:  # ROS link running
            self.bridge.tick(dt)  # run
            self._show_ros()  # update
        self._show_motors()  # update

    def _show_motors(self) -> None:  # readouts, fault, plot, log
        for name, ch in self.bench.channels.items():  # each motor
            self.readouts[name].setText(f"duty {ch.output:+5.0f} %   {ch.rpm:7.1f} rpm   {ch.ma:6.0f} mA   ticks {ch.ticks}")  # values
        self.arm_btn.setText("● Armed" if self.bench.armed else "Arm")  # shape plus word
        self.fault_label.setText(f"✕ FAULT: {self.bench.fault}" if self.bench.fault else "No fault")  # fault
        self.fault_label.setStyleSheet("color: #F87171; font-weight: 600;" if self.bench.fault else "")  # red when faulted
        series = {}  # plot data
        for name, ch in self.bench.channels.items():  # each motor
            h = ch.history[-250:]  # newest
            series[f"{name} rpm"] = ([x[0] for x in h], [x[2] for x in h])  # speed
        self.motor_plot.set_series("Measured speed (from board telemetry)" + (" — FAKE BOARD" if isinstance(self.bench.transport, motor_bench.FakeMotorBoard) else ""), series)  # plot
        if self.motor_log.blockCount() - 1 != len(self.bench.log):  # new events
            self.motor_log.setPlainText("\n".join(self.bench.log[-50:]))  # show

    # ==== ROS 2 ==================================================================
    def _ros_tab(self) -> QWidget:  # serial bridge or micro-ROS agent
        w = QWidget()  # page
        lay = QVBoxLayout(w)  # layout
        form = QFormLayout()  # settings
        self.ros_mode = QComboBox()  # how the board talks ROS
        self.ros_mode.addItems(["Serial bridge (board runs the motor test protocol)", "micro-ROS agent (board runs micro-ROS)"])  # modes
        form.addRow("Link", self.ros_mode)  # add
        self.ros_port = QLineEdit("COM5")  # agent port
        form.addRow("micro-ROS serial port", self.ros_port)  # add
        lay.addLayout(form)  # add
        row = QHBoxLayout()  # buttons
        self.ros_btn = QPushButton("Start link")  # start/stop
        self.ros_btn.clicked.connect(self.toggle_ros)  # wire
        fwd = QPushButton("Test: cmd_vel forward")  # test command
        fwd.clicked.connect(lambda: self.publish_cmd(0.1, 0.0))  # wire
        turn = QPushButton("Test: cmd_vel turn")  # test command
        turn.clicked.connect(lambda: self.publish_cmd(0.0, 1.0))  # wire
        for x in (self.ros_btn, fwd, turn):  # each button
            row.addWidget(x)  # add
        row.addStretch(1)  # push left
        lay.addLayout(row)  # add
        self.ros_status = QLabel("Stopped")  # status
        self.ros_status.setObjectName("Mono")  # mono
        self.ros_status.setWordWrap(True)  # wrap
        lay.addWidget(self.ros_status)  # add
        lay.addWidget(_note(ros_bridge.LIMITS + " ROS 2 cannot arm the motors: cmd_vel is ignored until you press Arm in Motor test."))  # limits
        lay.addStretch(1)  # push up
        return w  # page

    def toggle_ros(self) -> None:  # start or stop the ROS 2 link
        if self.bridge:  # running
            self.bridge.bus.close()  # stop
            self.bridge = None  # forget
            self.ros_btn.setText("Start link")  # label
            self.ros_status.setText("Stopped")  # status
            return  # done
        if self.ros_mode.currentIndex() == 1:  # micro-ROS agent
            cmd = ros_bridge.micro_ros_agent_command(self.ros_port.text().strip())  # command
            self.ros_status.setText("Run in the ROS 2 environment: " + " ".join(cmd) + ("" if ros_bridge.ros2_available() else "\nROS 2 is not installed in this Python, so Axiom cannot start the agent here (untested path)."))  # honest
            return  # nothing started
        bus = ros_bridge.RclpyBus() if ros_bridge.ros2_available() else ros_bridge.FakeRosBus()  # real ROS 2 when present
        self.bridge = ros_bridge.SerialRosBridge(self.bench, bus, ros_bridge.geometry_from_model(self.ctx.project.model))  # bridge
        self.ros_btn.setText("Stop link")  # label
        self._show_ros()  # status

    def publish_cmd(self, v: float, w: float) -> None:  # test command on the bus
        if self.bridge:  # running
            self.bridge.bus.publish("/cmd_vel", {"linear_x": v, "angular_z": w})  # send (rclpy bus: goes to its own subscription only through ROS)
            self._show_ros()  # update

    def _show_ros(self) -> None:  # status text
        b = self.bridge  # short name
        if not b:  # stopped
            return  # nothing
        bus = "ROS 2 (rclpy)" if isinstance(b.bus, ros_bridge.RclpyBus) else "in-app test bus (ROS 2 not installed here)"  # which bus
        o = b.odom  # pose
        self.ros_status.setText(f"Running on {bus}. /odom x={o.x:.3f} m y={o.y:.3f} m heading={o.theta:.2f} rad; cmd_vel ignored while disarmed: {b.ignored}")  # status

    # ==== HIL compare ============================================================
    def _hil_tab(self) -> QWidget:  # measured vs simulated
        w = QWidget()  # page
        lay = QVBoxLayout(w)  # layout
        form = QHBoxLayout()  # settings
        self.hil_motor = QComboBox()  # which motor
        self.hil_motor.addItems(list(self.bench.channels))  # names
        self.hil_rpm = QDoubleSpinBox()  # model no-load speed
        self.hil_rpm.setRange(1, 100000)  # rpm
        self.hil_rpm.setValue(300)  # RB-1 placeholder
        self.hil_rpm.setSuffix(" rpm no-load")  # unit
        self.hil_tau = QDoubleSpinBox()  # model time constant
        self.hil_tau.setDecimals(3)  # ms resolution
        self.hil_tau.setRange(0.001, 10)  # seconds
        self.hil_tau.setValue(0.15)  # default
        self.hil_tau.setSuffix(" s τ")  # unit
        self.hil_tol = QDoubleSpinBox()  # tolerance
        self.hil_tol.setRange(0.1, 10000)  # rpm
        self.hil_tol.setValue(10)  # default
        self.hil_tol.setSuffix(" rpm RMS tolerance")  # unit
        run = QPushButton("Compare last recording")  # compare
        run.clicked.connect(self.run_hil)  # wire
        for x in (self.hil_motor, self.hil_rpm, self.hil_tau, self.hil_tol, run):  # each control
            form.addWidget(x)  # add
        lay.addLayout(form)  # add
        self.hil_plot = LinePlot()  # both curves
        lay.addWidget(self.hil_plot, 1)  # add
        self.hil_result = QLabel("Drive a motor in Motor test (a step works best), then compare.")  # result
        self.hil_result.setWordWrap(True)  # wrap
        lay.addWidget(self.hil_result)  # add
        lay.addWidget(_note(hil.DISCLAIMER))  # limits
        return w  # page

    def run_hil(self) -> hil.HilRun | None:  # compare the recorded telemetry with the model
        name = self.hil_motor.currentText()  # motor
        source = "measured (fake board)" if isinstance(self.bench.transport, motor_bench.FakeMotorBoard) else "measured (real board)"  # honest source
        try:  # not enough data
            run = hil.motor_step_run(self.bench.channels[name].history, MotorParams(name, self.hil_rpm.value(), self.hil_tau.value()), self.hil_tol.value(), source)  # compare
        except ValueError as exc:  # refuse
            self.hil_result.setText(str(exc))  # tell
            return None  # nothing
        path = run.save(self.ctx.project.path("runs"))  # keep it with the other runs
        self.hil_plot.set_series(f"{name}: {source} vs simulated", {"measured": (run.measured.t, run.measured.y), "simulated": (run.simulated.t, run.simulated.y)}, limit_lines=[(run.result.final_measured, "measured final")])  # plot
        self.hil_result.setText(run.result.summary("rpm") + "\n" + " ".join(run.notes) + f"\nSaved {path.name}")  # numbers and notes
        self.last_hil = run  # keep
        return run  # for tests

    def shutdown(self) -> None:  # stop everything (workspace closing)
        self.stop_all("closing")  # motors off
        self.disconnect_live()  # live link
        if self.monitor:  # comms open
            self.toggle_comms()  # close
