"""Firmware and MCU workspace, laid out like STM32CubeIDE: explorer left, editor centre, debug views right, console below."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # firmware settings file
import queue  # stop events from the debugger
from pathlib import Path  # file paths

from PySide6.QtCore import Qt, QTimer  # flags and polling timer
from PySide6.QtGui import QFont, QKeySequence, QShortcut  # editor font and shortcuts
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QMessageBox, QSplitter,  # widgets
                               QPlainTextEdit, QPushButton, QTableWidget,  # more widgets
                               QTableWidgetItem, QTabWidget, QTreeWidgetItem)  # more widgets

from ..engines import firmware as fw  # build and project files
from ..engines.gdb import GdbSession  # debugger
from ..engines.live_pins import gdb_word_reader, read_pin_states  # live pins
from ..engines.microros import write_microros_template  # micro-ROS node
from ..engines.openocd import PROBES, OpenOcd  # real board
from ..engines.virtual_board import FIDELITY_NOTE, QemuBoard  # virtual board
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .hardware_bench import FAKE_OPENOCD, HardwareBench  # real-hardware panels


class Workspace(WorkspaceWidget):  # Firmware and MCU
    """Build (Ctrl B), debug (F11), resume F8, step into F5, over F6, return F7, like the familiar tool."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.gdb: GdbSession | None = None  # live debug session
        self.board: QemuBoard | None = None  # virtual board, if used
        self.ocd: OpenOcd | None = None  # OpenOCD server, if used
        self.current_file: Path | None = None  # file in the editor
        bar = QHBoxLayout()  # toolbar row 1: build and debug
        bar2 = QHBoxLayout()  # toolbar row 2: target, probe, flash, STOP ALL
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
            (bar2 if text in ("Add micro-ROS node", "Flash real board") else bar).addWidget(btn)  # debug controls on row 1, board actions on row 2
        bar.addStretch(1)  # push left
        bar2.addWidget(QLabel("Target"))  # label
        bar2.addWidget(self.target)  # target picker
        bar2.addWidget(QLabel("Probe"))  # label
        bar2.addWidget(self.probe)  # probe picker
        bar2.addStretch(1)  # push left
        self.stop_all_btn = QPushButton("■ STOP ALL")  # always visible while this workspace is open
        self.stop_all_btn.setObjectName("Danger")  # red
        self.stop_all_btn.setToolTip("Stop every motor at once (no ramp). Works whether or not the motors are armed.")  # hint
        bar2.addWidget(self.stop_all_btn)  # right end of the second toolbar row
        self.canvas_layout.addLayout(bar)  # toolbar row 1 on top
        self.canvas_layout.addLayout(bar2)  # toolbar row 2
        self.editor = QPlainTextEdit()  # source editor
        self.editor.setFont(QFont("JetBrains Mono, Consolas, monospace", 10))  # mono font
        split = QSplitter(Qt.Vertical)  # editor above, hardware bench below
        split.addWidget(self.editor)  # editor
        self.bench = HardwareBench(self.ctx, self)  # probe, live watch, registers, pins, comms, motor test, ROS 2, HIL
        split.addWidget(self.bench)  # bench
        split.setSizes([420, 320])  # starting heights
        self.canvas_layout.addWidget(split, 1)  # fill the canvas
        self.stop_all_btn.clicked.connect(lambda: self.bench.stop_all("toolbar STOP ALL"))  # wire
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
                self.ocd = OpenOcd(self.bench._config(), self.ctx.settings.engine_paths.get("openocd"))  # OpenOCD (probe serial and connect-under-reset from the Probe tab)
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
            if self.target.currentText() != "Virtual board":  # real board failed
                self.bench._explain(exc)  # plain advice (and the virtual-board fallback) in the Probe tab
                self.bench.setCurrentIndex(0)  # show it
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
            fake = self.bench.fake_probe.isChecked()  # demo mode with no hardware
            log = OpenOcd(self.bench._config(), FAKE_OPENOCD if fake else self.ctx.settings.engine_paths.get("openocd")).flash(fw.FirmwareBuilder(self.folder, self.mcu()).elf)  # flash and verify
            self.ctx.log("Flash verified OK. Engine: OpenOCD." + (" FAKE PROBE: nothing was written to a real chip." if fake else ""))  # console
            self.ctx.log(log[-1500:])  # tail of OpenOCD's log
        except Exception as exc:  # failure
            self.ctx.report("Error", str(exc), "firmware")  # Problems
            self.bench._explain(exc)  # plain advice in the Probe tab
            self.bench.setCurrentIndex(0)  # show it
