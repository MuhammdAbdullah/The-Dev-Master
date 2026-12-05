"""Firmware and MCU workspace, laid out like STM32CubeIDE: explorer left, editor centre, debug views right, console below."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # firmware settings file
import queue  # stop events from the debugger
from pathlib import Path  # file paths

from PySide6.QtCore import Qt, QTimer  # flags and polling timer
from PySide6.QtGui import QFont, QKeySequence, QShortcut  # editor font and shortcuts
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMessageBox,  # widgets
                               QPlainTextEdit, QPushButton, QTableWidget,  # more widgets
                               QTableWidgetItem, QTabWidget, QTreeWidgetItem)  # more widgets

from ..engines import firmware as fw  # build and project files
from ..engines.gdb import GdbSession  # debugger
from ..engines.live_pins import gdb_word_reader, read_pin_states  # live pins
from ..engines.microros import write_microros_template  # micro-ROS node
from ..engines.serial_monitor import SerialMonitor, list_ports  # serial monitor
from ..engines.openocd import PROBES, OpenOcd, OpenOcdConfig  # real board
from ..engines.virtual_board import FIDELITY_NOTE, QemuBoard  # virtual board
from ..ui.workspace_base import WorkspaceWidget  # skeleton


class Workspace(WorkspaceWidget):  # Firmware and MCU
    """Build (Ctrl B), debug (F11), resume F8, step into F5, over F6, return F7, like the familiar tool."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.gdb: GdbSession | None = None  # live debug session
        self.board: QemuBoard | None = None  # virtual board, if used
        self.ocd: OpenOcd | None = None  # OpenOCD server, if used
        self.current_file: Path | None = None  # file in the editor
        bar = QHBoxLayout()  # toolbar
        self.target = QComboBox()  # where to run
        self.target.addItems(["Virtual board", "Real board (USB)"])  # choices
        self.target.setCurrentIndex(0 if self.ctx.bridge.mode("mcu:U1") == "virtual" else 1)  # follow the Device Bridge
        self.ctx.bridge.changed.connect(lambda e: self.target.setCurrentIndex(0 if e.mode == "virtual" else 1) if e.id == "mcu:U1" else None)  # stay in step
        self.target.currentIndexChanged.connect(lambda i: self.ctx.bridge.set_mode("mcu:U1", "virtual" if i == 0 else "real") if self.ctx.bridge.mode("mcu:U1") != ("virtual" if i == 0 else "real") else None)  # and the other way
        self.probe = QComboBox()  # probe type for the real board
        self.probe.addItems(list(PROBES))  # ST-LINK, CMSIS-DAP, J-Link
        for text, slot in (("New project", self.new_project), ("Update pins.h", self.update_pins), ("Build", self.build_fw), ("Debug", self.start_debug), ("Resume", self.resume), ("Step into", self.step_into), ("Step over", self.step_over), ("Step return", self.step_return), ("Stop", self.stop_debug), ("Add micro-ROS node", self.add_microros), ("Flash real board", self.flash)):  # actions
            btn = QPushButton(text)  # button
            btn.clicked.connect(slot)  # wire
            if text == "Flash real board":  # hardware action
                btn.setObjectName("Danger")  # stands out; always the user's own click
            bar.addWidget(btn)  # add
        bar.addWidget(self.target)  # target picker
        bar.addWidget(self.probe)  # probe picker
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # toolbar on top
        self.editor = QPlainTextEdit()  # source editor
        self.editor.setFont(QFont("JetBrains Mono, Consolas, monospace", 10))  # mono font
        self.canvas_layout.addWidget(self.editor, 1)  # fill the canvas
        self.where = QLabel("Not debugging")  # current position line
        self.where.setObjectName("Mono")  # mono font
        self.canvas_layout.addWidget(self.where)  # add it
        self.debug_tabs = QTabWidget()  # Variables, Expressions, Registers, Breakpoints, Call stack
        self.vars_table = self._table(["Name", "Type", "Value"])  # variables
        self.watch_table = self._table(["Expression", "Value"])  # live expressions
        self.regs_table = self._table(["Register", "Value"])  # registers
        self.bp_table = self._table(["#", "Where", "Hits"])  # breakpoints
        self.stack_table = self._table(["Level", "Function", "Line"])  # call stack
        for widget, name in ((self.vars_table, "Variables"), (self.watch_table, "Live expressions"), (self.regs_table, "Registers"), (self.bp_table, "Breakpoints"), (self.stack_table, "Call stack")):  # each view
            self.debug_tabs.addTab(widget, name)  # add tab
        self.inspector_layout.addWidget(self.debug_tabs, 1)  # right side
        self._build_serial_tab()  # Serial monitor tab
        self.watch_input = QComboBox()  # expression entry
        self.watch_input.setEditable(True)  # type expressions
        self.watch_input.addItems(["loop_count", "speed_left"])  # starter expressions
        add_watch = QPushButton("Add expression")  # button
        add_watch.clicked.connect(self.add_watch)  # wire
        self.inspector_layout.addWidget(self.watch_input)  # add entry
        self.inspector_layout.addWidget(add_watch)  # add button
        self.bp_line = QPushButton("Toggle breakpoint at cursor")  # breakpoint button
        self.bp_line.clicked.connect(self.toggle_breakpoint)  # wire
        self.inspector_layout.addWidget(self.bp_line)  # add it
        self.watches: list[str] = []  # live expressions
        self.timer = QTimer(self)  # polls the debugger for stop events
        self.timer.setInterval(50)  # every 50 ms
        self.timer.timeout.connect(self._poll)  # handler
        for keys, slot in (("Ctrl+B", self.build_fw), ("F11", self.start_debug), ("F8", self.resume), ("F5", self.step_into), ("F6", self.step_over), ("F7", self.step_return), ("Ctrl+S", self.save_file)):  # familiar keys
            QShortcut(QKeySequence(keys), self, activated=slot, context=Qt.WidgetWithChildrenShortcut)  # active while this workspace has focus
        self.tree.itemDoubleClicked.connect(self._open_item)  # open files from the explorer
        self.refresh_tree()  # fill the explorer

    def _table(self, headers: list[str]) -> QTableWidget:  # helper: empty table with headers
        t = QTableWidget(0, len(headers))  # table
        t.setHorizontalHeaderLabels(headers)  # headers
        return t  # finished

    def familiar_shortcuts(self) -> dict[str, str]:  # STM32CubeIDE-style keys
        return {"Ctrl+B": "build", "F11": "debug", "F8": "resume", "F5": "step into", "F6": "step over", "F7": "step return"}  # key map

    # ---- files ---------------------------------------------------------------
    @property  # read-only helper
    def folder(self) -> Path:  # firmware folder of the project
        return self.ctx.project.path("firmware")  # path

    def mcu(self) -> str:  # MCU part number from the firmware settings or the schematic
        cfg = self.folder / "axiom-firmware.json"  # settings file
        if cfg.exists():  # saved
            return json.loads(cfg.read_text()).get("mcu", "STM32F411CEU6")  # stored MCU
        part = self.ctx.project.model.part_by_designator("U1")  # MCU from the schematic
        return part.value if part and part.value.upper().startswith("STM32") else "STM32F411CEU6"  # default

    def refresh_tree(self) -> None:  # list firmware files
        self.tree.clear()  # empty
        root = QTreeWidgetItem(self.tree, [f"firmware ({self.mcu()})"])  # project node
        for path in sorted(self.folder.glob("*")) if self.folder.exists() else []:  # each file
            if path.is_file():  # skip folders
                item = QTreeWidgetItem(root, [path.name])  # row
                item.setData(0, Qt.UserRole, str(path))  # remember path
        self.tree.expandAll()  # show all

    def _open_item(self, item: QTreeWidgetItem) -> None:  # open a file in the editor
        path = item.data(0, Qt.UserRole)  # stored path
        if path:  # a file row
            self.open_file(Path(path))  # open it

    def open_file(self, path: Path) -> None:  # show a file
        self.save_file()  # keep edits to the previous file
        self.current_file = path  # remember
        self.editor.setPlainText(path.read_text(encoding="utf-8", errors="replace"))  # load text

    def save_file(self) -> None:  # write the editor back
        if self.current_file:  # a file is open
            self.current_file.write_text(self.editor.toPlainText(), encoding="utf-8")  # save

    def new_project(self) -> None:  # starter firmware from the schematic
        files = fw.new_firmware_project(self.folder, self.mcu(), self.ctx.project.model)  # write files
        self.refresh_tree()  # show them
        self.open_file(self.folder / "main.c")  # open main.c
        self.ctx.log(f"Firmware project for {self.mcu()}: {', '.join(p.name for p in files)}")  # console

    def update_pins(self) -> None:  # regenerate pins.h after schematic changes
        (self.folder / "pins.h").write_text(fw.pins_header(self.ctx.project.model), encoding="utf-8")  # write
        self.ctx.log("pins.h updated from the schematic pin map")  # console

    # ---- build -----------------------------------------------------------------
    def build_fw(self) -> bool:  # Ctrl B
        self.save_file()  # save edits first
        try:  # compiler may be missing
            ok, log, diags = fw.FirmwareBuilder(self.folder, self.mcu(), self.ctx.settings.engine_paths.get("gcc")).build()  # build
        except Exception as exc:  # failure
            self.ctx.report("Error", str(exc), "firmware")  # Problems
            return False  # failed
        for d in diags:  # each compiler message
            self.ctx.report(d.severity.capitalize(), f"{d.file}:{d.line} {d.message}", "firmware")  # Problems row
        self.ctx.log(("Build finished" if ok else "Build FAILED") + f" ({len(diags)} message(s)). Engine: Arm GCC.")  # console
        return ok  # result

    # ---- debug -----------------------------------------------------------------
    def start_debug(self) -> None:  # F11
        if self.gdb:  # already debugging
            return  # nothing
        if not self.build_fw():  # build first
            return  # stop on errors
        elf = fw.FirmwareBuilder(self.folder, self.mcu()).elf  # program
        try:  # tools may be missing or the probe absent
            if self.target.currentText() == "Virtual board":  # no hardware
                self.board = QemuBoard(elf, self.mcu())  # emulator
                self.board.start()  # start halted
                port = self.board.gdb_port  # its GDB port
                self.ctx.log(f"Virtual board ({self.board.machine}). Limits: {FIDELITY_NOTE}")  # honest note
            else:  # real board over USB
                self.ocd = OpenOcd(OpenOcdConfig(self.mcu(), self.probe.currentText()), self.ctx.settings.engine_paths.get("openocd"))  # OpenOCD
                self.ocd.start_server()  # GDB server
                port = self.ocd.config.gdb_port  # its port
            self.gdb = GdbSession(str(elf), self.ctx.settings.engine_paths.get("gdb"), on_output=lambda t: self.ctx.log(t.rstrip()))  # debugger
            self.gdb.connect(f"localhost:{port}")  # attach
            if self.ocd:  # real board
                self.gdb.reset_halt()  # reset and halt
                self.gdb.load()  # write the program
            self.gdb.break_insert("main")  # stop at main like the familiar tool
            self.gdb.resume()  # run to main
            self.timer.start()  # watch for stops
        except Exception as exc:  # any failure
            self.ctx.report("Error", f"Debug: {exc}", "firmware")  # Problems
            self.stop_debug()  # clean up

    def _poll(self) -> None:  # check for stop events from the debugger
        if not self.gdb:  # no session
            return  # nothing
        try:  # non-blocking
            stop = self.gdb.stops.get_nowait()  # next event
        except queue.Empty:  # none
            return  # nothing
        if stop.reason.startswith("exited"):  # program ended
            self.ctx.log("Program exited")  # console
            self.stop_debug()  # clean up
            return  # done
        self.where.setText(f"Stopped ({stop.reason or 'halted'}) in {stop.func} at {Path(stop.file).name}:{stop.line}")  # position line
        if stop.file and (self.folder / Path(stop.file).name).exists():  # our source
            self.open_file(self.folder / Path(stop.file).name)  # show it
            block = self.editor.document().findBlockByLineNumber(max(stop.line - 1, 0))  # that line
            cursor = self.editor.textCursor()  # cursor
            cursor.setPosition(block.position())  # move to the line
            self.editor.setTextCursor(cursor)  # show it
        self.refresh_views()  # update debug views
        self.publish_live_pins()  # pin levels to the schematic views

    def publish_live_pins(self) -> None:  # read GPIO registers and share them
        try:  # unsupported MCU or unreadable memory
            states = read_pin_states(self.ctx.project.model, self.mcu(), gdb_word_reader(self.gdb))  # levels
        except Exception as exc:  # any failure
            self.ctx.log(f"Live pins unavailable: {exc}")  # say so once per stop
            return  # nothing to show
        self.ctx.live_pins.emit({s.signal: (s.level, s.output) for s in states})  # share
        self.ctx.log("Live pins read from GPIO registers (virtual board: QEMU does not model STM32 GPIO, values may read 0)" if self.board else "Live pins read from GPIO registers")  # honest note

    def _build_serial_tab(self) -> None:  # Serial / USB CDC monitor
        from PySide6.QtWidgets import QVBoxLayout, QWidget  # local widgets
        tab = QWidget()  # tab page
        lay = QVBoxLayout(tab)  # layout
        row = QHBoxLayout()  # port row
        self.serial_port = QComboBox()  # port picker
        self.serial_port.setEditable(True)  # allow typing (e.g. COM7 or loop://)
        self.serial_port.addItems(list_ports())  # detected ports
        self.serial_baud = QComboBox()  # baud picker
        self.serial_baud.addItems(["115200", "9600", "57600", "230400", "921600"])  # common rates
        self.serial_btn = QPushButton("Connect")  # open/close
        self.serial_btn.clicked.connect(self.toggle_serial)  # wire
        for w in (self.serial_port, self.serial_baud, self.serial_btn):  # each control
            row.addWidget(w)  # add
        lay.addLayout(row)  # add row
        self.serial_text = QPlainTextEdit()  # incoming lines
        self.serial_text.setReadOnly(True)  # read only
        self.serial_text.setMaximumBlockCount(5000)  # keep memory bounded
        lay.addWidget(self.serial_text, 1)  # add
        self.serial_values = QLabel("Values: -")  # latest numbers (plot comes with the instruments workspace)
        self.serial_values.setObjectName("Mono")  # mono
        lay.addWidget(self.serial_values)  # add
        self.debug_tabs.addTab(tab, "Serial")  # add tab
        self.serial: SerialMonitor | None = None  # open monitor
        self.serial_timer = QTimer(self)  # moves lines to the UI
        self.serial_timer.setInterval(50)  # every 50 ms
        self.serial_timer.timeout.connect(self._drain_serial)  # handler

    def toggle_serial(self) -> None:  # open or close the port
        if self.serial:  # open
            self.serial_timer.stop()  # stop draining
            self.serial.close()  # close
            self.serial = None  # forget
            self.serial_btn.setText("Connect")  # label
            return  # done
        try:  # port may not exist
            self.serial = SerialMonitor(self.serial_port.currentText(), int(self.serial_baud.currentText()), self.ctx.project.path("runs/serial.log"))  # open with logging
        except Exception as exc:  # failure
            self.ctx.report("Error", f"Serial: {exc}", "firmware")  # Problems
            return  # stop
        self.serial_btn.setText("Disconnect")  # label
        self.serial_timer.start()  # start draining

    def _drain_serial(self) -> None:  # move received lines into the view
        if not self.serial:  # closed
            return  # nothing
        while not self.serial.lines.empty():  # every waiting line
            _t, line = self.serial.lines.get_nowait()  # next line
            self.serial_text.appendPlainText(line)  # show it
        latest = {k: v[-1][1] for k, v in self.serial.series.items()}  # newest numbers
        if latest:  # any numbers
            self.serial_values.setText("Values: " + "  ".join(f"{k}={v:g}" for k, v in latest.items()))  # show them

    def add_microros(self) -> None:  # add the micro-ROS node template
        path = write_microros_template(self.folder)  # write it
        self.refresh_tree()  # show it
        self.ctx.log(f"Added {path.name}. It builds once the micro-ROS static library is in firmware/microros/ (bundled with the full installer).")  # honest note

    def refresh_views(self) -> None:  # fill Variables, Registers, Breakpoints, Call stack, Live expressions
        g = self.gdb  # short name
        if not g or g.running:  # nothing to read while running
            return  # skip
        self._fill(self.vars_table, [(v.get("name", ""), v.get("type", ""), v.get("value", "")) for v in g.locals()])  # locals
        self._fill(self.stack_table, [(f.get("level", ""), f.get("func", ""), f.get("line", "")) for f in g.stack()])  # stack
        self._fill(self.regs_table, list(g.registers().items())[:20])  # core registers
        self._fill(self.bp_table, [(b.get("number", ""), f"{b.get('func', '')} {b.get('file', '')}:{b.get('line', '')}", b.get("times", "")) for b in g.breakpoints()])  # breakpoints
        self._fill(self.watch_table, [(w, self._safe_eval(w)) for w in self.watches])  # expressions

    def _safe_eval(self, expr: str) -> str:  # evaluate without raising
        try:  # GDB may refuse
            return self.gdb.evaluate(expr)  # value
        except Exception as exc:  # error
            return f"<{exc}>"  # show the reason

    def _fill(self, table: QTableWidget, rows: list[tuple]) -> None:  # helper: replace table rows
        table.setRowCount(0)  # empty
        for row in rows:  # each row
            r = table.rowCount()  # next index
            table.insertRow(r)  # add
            for c, value in enumerate(row):  # each cell
                table.setItem(r, c, QTableWidgetItem(str(value)))  # set it

    def add_watch(self) -> None:  # add a live expression
        expr = self.watch_input.currentText().strip()  # typed text
        if expr and expr not in self.watches:  # new
            self.watches.append(expr)  # keep it
            self.refresh_views()  # show value

    def toggle_breakpoint(self) -> None:  # breakpoint at the editor cursor
        if not (self.gdb and self.current_file):  # needs a session and a file
            return  # nothing
        line = self.editor.textCursor().blockNumber() + 1  # 1-based line
        self.gdb.break_insert(f"{self.current_file.name}:{line}")  # set it
        self.refresh_views()  # update list

    def _run_control(self, action: str) -> None:  # resume or step if paused
        if self.gdb and not self.gdb.running:  # paused
            getattr(self.gdb, action)()  # run it

    def resume(self) -> None:  # F8
        self._run_control("resume")  # continue

    def step_into(self) -> None:  # F5
        self._run_control("step_into")  # step

    def step_over(self) -> None:  # F6
        self._run_control("step_over")  # next

    def step_return(self) -> None:  # F7
        self._run_control("step_return")  # finish

    def stop_debug(self) -> None:  # end the session
        self.timer.stop()  # stop polling
        if self.gdb:  # session open
            self.gdb.close()  # end gdb
        if self.board:  # emulator running
            self.board.stop()  # stop it
        if self.ocd:  # OpenOCD running
            self.ocd.stop_server()  # stop it
        self.gdb = self.board = self.ocd = None  # forget them
        self.where.setText("Not debugging")  # status

    def flash(self) -> None:  # write firmware to the real board (always the user's own click)
        answer = QMessageBox.question(self, "Flash real board", f"Write firmware to the {self.mcu()} over {self.probe.currentText()} and verify?")  # confirm
        if answer != QMessageBox.Yes:  # cancelled
            return  # nothing
        if not self.build_fw():  # build first
            return  # stop
        try:  # probe may be missing
            log = OpenOcd(OpenOcdConfig(self.mcu(), self.probe.currentText()), self.ctx.settings.engine_paths.get("openocd")).flash(fw.FirmwareBuilder(self.folder, self.mcu()).elf)  # flash and verify
            self.ctx.log("Flash verified OK. Engine: OpenOCD.")  # console
            self.ctx.log(log[-1500:])  # tail of OpenOCD's log
        except Exception as exc:  # failure
            self.ctx.report("Error", str(exc), "firmware")  # Problems
