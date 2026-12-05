"""PLC programming workspace: project tree, block editors for all five IEC languages, tag table, online mode.

Layout follows the TIA Portal / Studio 5000 conventions (layout and shortcuts only): project tree
left, numbered and titled networks in the centre, instruction palette right, tag table below,
online mode shows power flow in green. Ctrl+F7 compiles, Ins adds a network, F2 renames a tag.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # graphical bodies edited as text
import threading  # downloads run off the UI thread
from pathlib import Path  # file paths

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer  # geometry, flags, timer
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen, QShortcut  # drawing and keys
from PySide6.QtWidgets import (QComboBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel,  # widgets
                               QLineEdit, QListWidget, QPlainTextEdit, QPushButton,  # more widgets
                               QSplitter, QStackedWidget, QTableWidget, QTabWidget,  # containers
                               QTableWidgetItem, QTreeWidgetItem, QVBoxLayout, QWidget)  # more

from ..engines import iec_st  # ST errors
from ..engines.iec_langs import LANGUAGE_NAMES, LANGUAGES  # language names
from ..engines.plc_project import PouSource, Tag  # records
from ..engines import mcu_plc  # STM32 board as a PLC
from ..engines.openplc_client import OpenPlcClient, OpenPlcError, openplc_program_text  # OpenPLC download
from ..engines.plc_runtime import TARGETS, compile_with_matiec, find_iec2c  # targets and MatIEC
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .factory_cell import load_factory_cell, session_for  # shared session and FC-1

SPEEDS = [("Real time (1x)", 1.0), ("Half speed (0.5x)", 0.5), ("Double speed (2x)", 2.0), ("Fast (not paced)", 0.0)]  # clock choices
GREEN = QColor("#3DDC84")  # power flow colour (online mode)
DIM = QColor("#A9B1BF")  # unpowered lines
TEXT = QColor("#E6E9EF")  # labels

STARTERS = {  # empty body per language
    "ST": "(* Structured Text *)\n",  # ST
    "IL": "(* Instruction List *)\nLD FALSE\n",  # IL
    "LD": [{"title": "", "elements": []}],  # one empty network
    "FBD": [{"title": "", "blocks": []}],  # one empty network
    "SFC": {"steps": [{"name": "Init", "initial": True}], "transitions": []},  # one step
}  # end starters

PALETTE = [  # instruction palette (TIA-style favourites)
    ("NO", "-| |-  Normally open contact"), ("NC", "-|/|-  Normally closed contact"),  # contacts
    ("P", "-|P|-  Rising edge"), ("N", "-|N|-  Falling edge"),  # edges
    ("COIL", "-( )-  Coil"), ("SET", "-(S)-  Set coil"), ("RESET", "-(R)-  Reset coil"), ("NCOIL", "-(/)-  Negated coil"),  # coils
    ("TON", "[TON]  On-delay timer"), ("TOF", "[TOF]  Off-delay timer"), ("CTU", "[CTU]  Up counter"),  # boxes
    ("CMP", "[CMP]  Compare"), ("MOVE", "[MOVE] Move"),  # compare and move
]  # end palette


class DiagramView(QWidget):  # draws LD networks, FBD blocks or an SFC chart, with online power flow
    """Read-only drawing of the selected graphical block; edit through the palette or as text."""  # class purpose

    def __init__(self, ws: "Workspace") -> None:  # build
        super().__init__()  # Qt setup
        self.ws = ws  # owning workspace
        self.pou: PouSource | None = None  # block shown
        self.selected = 0  # selected network
        self.setMinimumHeight(260)  # room to draw
        self.setFocusPolicy(Qt.StrongFocus)  # receives Ins

    def show_pou(self, pou: PouSource | None) -> None:  # change the block
        self.pou = pou  # store
        self.selected = 0  # first network
        self._resize()  # fit height
        self.update()  # redraw

    def _resize(self) -> None:  # height for all networks
        n = len(self.pou.body) if self.pou and isinstance(self.pou.body, list) else 6  # rows
        self.setMinimumHeight(max(260, 40 + 90 * n))  # grow with content

    def _value(self, tag: str) -> bool | None:  # online value of a tag, or None offline
        rt = self.ws.session.runtime  # simulator
        if rt.state != "running":  # offline
            return None  # no value
        for path in (tag, f"{self.pou.name}.{tag}"):  # global, then block local
            try:  # tag may not exist
                return bool(rt.read(path))  # value
            except (iec_st.StError, KeyError, TypeError, ValueError):  # not found
                continue  # try the next
        return None  # unknown

    def mousePressEvent(self, ev) -> None:  # select a network
        if self.pou and self.pou.language == "LD":  # ladder only
            self.selected = max(0, min(len(self.pou.body) - 1, int((ev.position().y() - 10) // 90)))  # row clicked
            self.update()  # redraw

    def paintEvent(self, _ev) -> None:  # draw the block
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#15181E"))  # canvas background
        p.setFont(QFont("Consolas", 9))  # monospace labels
        if self.pou is None:  # nothing selected
            p.setPen(DIM)  # grey
            p.drawText(20, 30, "Pick a program block in the tree")  # hint
            return  # done
        lang = self.pou.language  # language
        if lang == "LD":  # ladder
            self._paint_ladder(p)  # draw rungs
        elif lang == "FBD":  # function blocks
            self._paint_fbd(p)  # draw blocks
        elif lang == "SFC":  # chart
            self._paint_sfc(p)  # draw steps
        p.end()  # finish

    def _paint_ladder(self, p: QPainter) -> None:  # numbered networks with rails, contacts and coils
        for i, rung in enumerate(self.pou.body):  # each network
            top = 10 + i * 90  # row top
            if i == self.selected:  # selected network
                p.fillRect(QRectF(0, top, self.width(), 88), QColor("#1F2530"))  # highlight
            p.setPen(TEXT)  # label colour
            p.drawText(10, top + 14, f"Network {i + 1}: {rung.get('title', '')}")  # TIA-style title
            y = top + 50  # rung line height
            p.setPen(QPen(DIM, 2))  # rail pen
            p.drawLine(20, top + 22, 20, top + 80)  # left rail
            p.drawLine(self.width() - 20, top + 22, self.width() - 20, top + 80)  # right rail
            x = 30.0  # drawing position
            power = True  # online power so far (left rail is live)
            online = self.ws.session.runtime.state == "running"  # online mode
            for el in rung.get("elements", []):  # each element
                x, power = self._ladder_el(p, el, x, y, power, online)  # draw it
            p.setPen(QPen(GREEN if (online and power) else DIM, 2))  # wire to the right rail
            p.drawLine(QPointF(x, y), QPointF(self.width() - 20, y))  # finish the rung

    def _ladder_el(self, p: QPainter, el: dict, x: float, y: float, power: bool, online: bool) -> tuple[float, bool]:  # one element
        t = el.get("t", "")  # type
        label = el.get("tag") or el.get("inst") or el.get("expr") or el.get("dst", "")  # text under it
        if t == "BRANCH":  # parallel paths: the first is drawn, the others are listed under it
            paths = el.get("paths", []) or [[]]  # paths
            nx, out = x, power  # drawing position and power of the first path
            for sub in paths[0]:  # first path elements
                nx, out = self._ladder_el(p, sub, nx, y, out, online)  # draw
            for path in paths[1:]:  # other paths (power only)
                out = out or self._path_power(path, power)  # OR
            if len(paths) > 1:  # mark the parallel part
                p.setPen(DIM)  # grey
                p.drawText(QPointF(x, y + 28), "OR " + " / ".join(s.get("tag", "?") for path in paths[1:] for s in path))  # list them
            return max(nx, x + 60), out  # position and power
        state = self._value(el.get("tag", "")) if el.get("tag") else None  # tag value
        if t == "NO":  # normally open
            passed = power and bool(state)  # conducts when TRUE
        elif t == "NC":  # normally closed
            passed = power and not bool(state)  # conducts when FALSE
        elif t in ("BOX", "CMP", "P", "N"):  # boxes and edges: show the output value when known
            passed = power  # assume power passes (value shown by colour of the next wire)
        else:  # coils and moves pass power
            passed = power  # unchanged
        pen = QPen(GREEN if (online and power) else DIM, 2)  # wire into the element
        p.setPen(pen)  # set
        p.drawLine(QPointF(x, y), QPointF(x + 15, y))  # lead-in
        p.setPen(QPen(GREEN if (online and passed) else TEXT, 2))  # symbol colour
        if t in ("NO", "NC", "P", "N"):  # contact symbol
            p.drawLine(QPointF(x + 15, y - 10), QPointF(x + 15, y + 10))  # left plate
            p.drawLine(QPointF(x + 30, y - 10), QPointF(x + 30, y + 10))  # right plate
            if t == "NC":  # slash
                p.drawLine(QPointF(x + 15, y + 10), QPointF(x + 30, y - 10))  # diagonal
            if t in ("P", "N"):  # edge letter
                p.drawText(QPointF(x + 19, y + 4), t)  # letter
        elif t in ("COIL", "SET", "RESET", "NCOIL"):  # coil symbol
            p.drawArc(QRectF(x + 12, y - 10, 20, 20), 0, 360 * 16)  # circle
            letter = {"SET": "S", "RESET": "R", "NCOIL": "/"}.get(t, "")  # inner letter
            if letter:  # has one
                p.drawText(QPointF(x + 18, y + 4), letter)  # letter
        else:  # box (TON, CMP, MOVE ...)
            p.drawRect(QRectF(x + 12, y - 14, 36, 28))  # box
            p.drawText(QPointF(x + 14, y + 4), (el.get("fb") or t)[:5])  # type
        p.setPen(TEXT)  # label colour
        p.drawText(QPointF(x + 5, y - 16), str(label)[:12])  # tag name above
        p.setPen(QPen(GREEN if (online and passed) else DIM, 2))  # lead-out
        p.drawLine(QPointF(x + 45, y), QPointF(x + 60, y))  # wire
        return x + 60, passed  # next position and power

    def _path_power(self, path: list, power: bool) -> bool:  # power through a path without drawing it
        for el in path:  # each element
            v = bool(self._value(el.get("tag", ""))) if el.get("tag") else True  # value
            if el.get("t") == "NO":  # open contact
                power = power and v  # AND
            elif el.get("t") == "NC":  # closed contact
                power = power and not v  # AND NOT
        return power  # result

    def _paint_fbd(self, p: QPainter) -> None:  # blocks left to right per network
        for i, net in enumerate(self.pou.body):  # each network
            top = 10 + i * 90  # row top
            p.setPen(TEXT)  # label colour
            p.drawText(10, top + 14, f"Network {i + 1}: {net.get('title', '')}")  # title
            x = 30  # start
            for blk in net.get("blocks", []):  # each block
                p.setPen(QPen(TEXT, 1.5))  # outline
                p.drawRect(QRectF(x, top + 24, 90, 50))  # block body
                p.drawText(QPointF(x + 6, top + 40), blk.get("type", "?"))  # type
                ins = blk.get("in", [])  # inputs
                names = ins if isinstance(ins, list) else [f"{k}:{v}" for k, v in ins.items()]  # input labels
                p.setPen(DIM)  # grey
                for k, name in enumerate(names[:3]):  # first inputs
                    p.drawText(QPointF(x + 4, top + 54 + k * 10), str(name)[:14])  # label
                if blk.get("out"):  # output variable
                    on = self._value(blk["out"])  # online value
                    p.setPen(GREEN if on else TEXT)  # colour
                    p.drawText(QPointF(x + 95, top + 50), f"→ {blk['out']}")  # output
                x += 170  # next block

    def _paint_sfc(self, p: QPainter) -> None:  # steps top to bottom with transitions
        chart = self.pou.body or {}  # chart data
        y = 20  # start
        for s in chart.get("steps", []):  # each step
            active = self._value(f"{s['name']}_X")  # online state
            p.setPen(QPen(GREEN if active else TEXT, 3 if s.get("initial") else 1.5))  # double-ish border for initial
            p.drawRect(QRectF(40, y, 120, 34))  # step box
            p.drawText(QPointF(50, y + 22), s["name"])  # name
            acts = ", ".join(f"{a.get('q', 'N')}: {a.get('var') or a.get('code', '')}" for a in s.get("actions", []))  # actions
            p.setPen(DIM)  # grey
            p.drawText(QPointF(175, y + 22), acts[:70])  # action text
            outs = [t for t in chart.get("transitions", []) if s["name"] in (t["from"] if isinstance(t["from"], list) else [t["from"]])]  # leaving transitions
            for k, t in enumerate(outs):  # each transition
                p.setPen(QPen(DIM, 1.5))  # line
                p.drawLine(QPointF(100, y + 34), QPointF(100, y + 60))  # link down
                p.drawLine(QPointF(90, y + 47), QPointF(110, y + 47))  # transition bar
                p.drawText(QPointF(118, y + 51 + 12 * k), f"{t.get('cond', '')}  → {t['to']}")  # condition
            y += 70  # next step
        self.setMinimumHeight(max(260, y + 20))  # fit


class Workspace(WorkspaceWidget):  # the PLC workspace
    """Tree of blocks and tags; editor; tag table; palette; compile, run and online mode."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.session = session_for(self.ctx.project)  # shared PLC, scene and comms
        self.session.listeners.append(self.refresh)  # reload when files change
        self.current: PouSource | None = None  # block being edited
        self._loading = False  # suppress change handlers while filling widgets
        bar = QHBoxLayout()  # toolbar
        self.target = QComboBox()  # target picker
        for t in TARGETS:  # each target
            self.target.addItem(t.title, t.id)  # entry
        self.target.currentIndexChanged.connect(self._target_changed)  # store choice
        bar.addWidget(QLabel("Target"))  # label
        bar.addWidget(self.target)  # picker
        for text, slot in (("Compile (Ctrl+F7)", self.compile), ("Run", self.run), ("Stop", self.stop),  # main actions
                           ("Add block", self.add_block), ("Export PLCopen XML", self.export_xml),  # more
                           ("Build with MatIEC", self.build_matiec), ("Download", self.download), ("Load FC-1 template", self.load_fc1)):  # more
            b = QPushButton(text)  # button
            b.clicked.connect(slot)  # action
            bar.addWidget(b)  # add
        bar.addWidget(QLabel("Clock"))  # pacing label
        self.speed = QComboBox()  # real-time pacing
        for text, val in SPEEDS:  # each choice
            self.speed.addItem(text, val)  # entry
        self.speed.currentIndexChanged.connect(lambda _i: self.session.set_speed(self.speed.currentData()))  # change pacing
        bar.addWidget(self.speed)  # add
        bar.addStretch(1)  # push left
        from .hardware_link import IoMapTable, LinkBadge  # hardware link widgets (late import: same session module)
        self.link_badge = LinkBadge(self.session)  # hardware status + always-visible Disconnect
        bar.addWidget(self.link_badge)  # right end of the toolbar
        self.canvas_layout.addLayout(bar)  # toolbar on top
        self.status = QLabel("Offline")  # online/offline and scan info
        self.canvas_layout.addWidget(self.status)  # under the toolbar
        split = QSplitter(Qt.Vertical)  # editor above, tag table below
        editor = QWidget()  # editor area
        ev = QVBoxLayout(editor)  # editor layout
        ev.setContentsMargins(0, 0, 0, 0)  # tight
        self.block_title = QLabel("")  # block name and language
        ev.addWidget(self.block_title)  # add
        self.decl = QPlainTextEdit()  # local declarations
        self.decl.setPlaceholderText("VAR\n  name : TYPE;\nEND_VAR")  # hint
        self.decl.setMaximumHeight(90)  # small
        self.decl.textChanged.connect(self._decl_changed)  # keep in step
        ev.addWidget(self.decl)  # add
        self.stack = QStackedWidget()  # text editor or diagram
        self.text = QPlainTextEdit()  # ST / IL / JSON editor
        self.text.setFont(QFont("Consolas", 10))  # monospace
        self.text.textChanged.connect(self._text_changed)  # keep in step
        self.diagram = DiagramView(self)  # drawing
        self.stack.addWidget(self.text)  # page 0
        self.stack.addWidget(self.diagram)  # page 1
        ev.addWidget(self.stack, 1)  # add
        self.as_text = QPushButton("Edit as text")  # toggle for graphical blocks
        self.as_text.setCheckable(True)  # toggle
        self.as_text.toggled.connect(self._toggle_text)  # switch
        ev.addWidget(self.as_text)  # add
        split.addWidget(editor)  # top
        self.tags = QTableWidget(0, 5)  # tag table
        self.tags.setHorizontalHeaderLabels(["Name", "Type", "Address", "Comment", "Monitor value"])  # columns
        self.tags.itemChanged.connect(self._tag_edited)  # edits
        self.bottom = QTabWidget()  # TIA-style bottom tabs
        self.bottom.addTab(self.tags, "PLC tags")  # tag table
        self.io_table = IoMapTable(self.session, editable=False)  # hardware I/O mapping (edited in Hardware link)
        self.bottom.addTab(self.io_table, "Hardware I/O")  # mapping to the real PLC / I/O module
        self.bottom.currentChanged.connect(lambda i: i == 1 and self.io_table.fill())  # fresh when shown
        split.addWidget(self.bottom)  # bottom
        split.setSizes([420, 220])  # starting heights
        self.canvas_layout.addWidget(split, 1)  # fill
        self.inspector_layout.addWidget(QLabel("Instructions"))  # palette title
        self.palette = QListWidget()  # palette list
        for key, label in PALETTE:  # each instruction
            self.palette.addItem(label)  # entry
        self.palette.itemDoubleClicked.connect(lambda _i: self.insert_instruction(PALETTE[self.palette.currentRow()][0]))  # insert on double-click
        self.inspector_layout.addWidget(self.palette)  # add
        self.operand = QLineEdit()  # operand for the next instruction
        self.operand.setPlaceholderText("Tag or operand, e.g. Start_PB")  # hint
        self.inspector_layout.addWidget(self.operand)  # add
        self.inspector_layout.addWidget(QLabel("Compile results"))  # results title
        self.results = QListWidget()  # problems
        self.inspector_layout.addWidget(self.results)  # add
        self.target_note = QLabel("")  # what the target can do
        self.target_note.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.target_note)  # add
        self.dl_box = QWidget()  # download settings (OpenPLC address or board type)
        form = QFormLayout(self.dl_box)  # form
        self.dl_url = QLineEdit("http://127.0.0.1:8080")  # OpenPLC web address
        self.dl_user = QLineEdit("openplc")  # OpenPLC user
        self.dl_pass = QLineEdit("openplc")  # OpenPLC password (kept in memory only, never saved)
        self.dl_pass.setEchoMode(QLineEdit.Password)  # hidden
        self.dl_mcu = QLineEdit("STM32F411CEU6")  # board MCU
        form.addRow("OpenPLC address", self.dl_url)  # row
        form.addRow("User", self.dl_user)  # row
        form.addRow("Password", self.dl_pass)  # row
        form.addRow("Board MCU", self.dl_mcu)  # row
        self.inspector_layout.addWidget(self.dl_box)  # add
        self.dl_log = QPlainTextEdit()  # download log (the runtime's or compiler's words)
        self.dl_log.setReadOnly(True)  # view only
        self.dl_log.setMaximumHeight(160)  # small
        self.inspector_layout.addWidget(self.dl_log)  # add
        self._dl_thread: threading.Thread | None = None  # running download
        self._dl_result = None  # finished download result for the UI thread
        self._dl_timer = QTimer(self)  # polls the download thread
        self._dl_timer.setInterval(300)  # 3 times a second
        self._dl_timer.timeout.connect(self._download_poll)  # check
        self.tree.itemClicked.connect(self._tree_clicked)  # open blocks
        self.timer = QTimer(self)  # online refresh
        self.timer.setInterval(200)  # 5 times a second
        self.timer.timeout.connect(self._online_tick)  # refresh values
        self.refresh()  # fill everything

    def familiar_shortcuts(self) -> dict[str, str]:  # TIA / Studio 5000 style keys
        return {"Ctrl+F7": "Compile", "Insert": "New network", "F2": "Rename tag"}  # shortcuts

    def keyPressEvent(self, ev) -> None:  # workspace keys (only while this page has focus)
        if ev.key() == Qt.Key_F7 and ev.modifiers() & Qt.ControlModifier:  # Ctrl+F7
            self.compile()  # compile
        elif ev.key() == Qt.Key_Insert:  # Ins
            self.add_network()  # new network
        elif ev.key() == Qt.Key_F2:  # F2
            self.rename_tag()  # rename
        else:  # anything else
            super().keyPressEvent(ev)  # default

    # ---- filling widgets --------------------------------------------------
    @property  # current PLC project
    def plc(self):  # shortcut
        return self.session.plc  # shared project

    def refresh(self) -> None:  # rebuild the tree and tables from the project
        self._loading = True  # no change handlers
        self.tree.clear()  # empty
        dev = QTreeWidgetItem(self.tree, [f"PLC  {self.plc.name}"])  # device
        blocks = QTreeWidgetItem(dev, ["Program blocks"])  # folder
        for pou in self.plc.pous:  # each block
            QTreeWidgetItem(blocks, [f"{pou.name}  [{pou.language}]"]).setData(0, Qt.UserRole, ("pou", pou.name))  # block row
        tags = QTreeWidgetItem(dev, [f"PLC tags ({len(self.plc.tags)})"])  # tag folder
        tags.setData(0, Qt.UserRole, ("tags", ""))  # role
        tasks = QTreeWidgetItem(dev, ["Tasks"])  # task folder
        for t in self.plc.tasks:  # each task
            QTreeWidgetItem(tasks, [f"{t.name}  every {t.interval_ms} ms: {', '.join(t.programs)}"])  # task row
        self.tree.expandAll()  # show all
        idx = max(0, self.target.findData(self.plc.target))  # chosen target
        self.target.setCurrentIndex(idx)  # select it
        self._fill_tags()  # tag table
        self._loading = False  # handlers back on
        self._target_changed()  # note text
        if self.plc.pous and (self.current is None or self.plc.pou(self.current.name) is None):  # nothing open
            self.open_pou(self.plc.pous[0].name)  # open the first block
        elif self.current is not None:  # keep the open block
            self.open_pou(self.current.name)  # reload it
        else:  # empty project
            self.diagram.show_pou(None)  # hint

    def _fill_tags(self) -> None:  # tag table rows
        self._loading = True  # no change handlers
        self.tags.setRowCount(len(self.plc.tags))  # rows
        for r, t in enumerate(self.plc.tags):  # each tag
            for c, v in enumerate((t.name, t.type, t.address, t.comment, "")):  # columns
                item = QTableWidgetItem(v)  # cell
                if c in (0, 4):  # name (use F2) and monitor value are read-only
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)  # read-only
                self.tags.setItem(r, c, item)  # place
        self._loading = False  # handlers back on

    def open_pou(self, name: str) -> None:  # show a block in the editor
        pou = self.plc.pou(name)  # find it
        if pou is None:  # missing
            return  # nothing
        self._loading = True  # no change handlers
        self.current = pou  # remember
        self.block_title.setText(f"{pou.name}  ({pou.kind}, {LANGUAGE_NAMES.get(pou.language, pou.language)})")  # title
        self.decl.setPlainText(pou.declarations)  # declarations
        graphical = pou.language in ("LD", "FBD", "SFC")  # drawn languages
        self.as_text.setVisible(graphical)  # toggle only for drawings
        self.as_text.setChecked(False)  # drawing first
        self.text.setPlainText(pou.body if isinstance(pou.body, str) else json.dumps(pou.body, indent=2))  # text form
        self.stack.setCurrentIndex(1 if graphical else 0)  # drawing or text
        self.diagram.show_pou(pou)  # drawing
        self._loading = False  # handlers back on

    # ---- editing ----------------------------------------------------------
    def _tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:  # open what was clicked
        role = item.data(0, Qt.UserRole)  # stored role
        if role and role[0] == "pou":  # a block
            self.open_pou(role[1])  # open it

    def _decl_changed(self) -> None:  # declarations edited
        if not self._loading and self.current is not None:  # real edit
            self.current.declarations = self.decl.toPlainText()  # store
            self.ctx.project.dirty = True  # unsaved

    def _text_changed(self) -> None:  # body edited as text
        if self._loading or self.current is None:  # filling widgets
            return  # ignore
        txt = self.text.toPlainText()  # text
        if self.current.language in ("ST", "IL"):  # text languages
            self.current.body = txt  # store
        else:  # graphical as JSON
            try:  # only store valid JSON
                self.current.body = json.loads(txt)  # store
                self.diagram.show_pou(self.current)  # redraw
            except json.JSONDecodeError:  # half-typed
                return  # wait for valid text
        self.ctx.project.dirty = True  # unsaved

    def _toggle_text(self, on: bool) -> None:  # drawing <-> text for graphical blocks
        if self.current is not None:  # a block is open
            self._loading = True  # no handler while filling
            self.text.setPlainText(json.dumps(self.current.body, indent=2) if not isinstance(self.current.body, str) else self.current.body)  # fresh text
            self._loading = False  # handlers back on
        self.stack.setCurrentIndex(0 if on else 1)  # switch

    def _tag_edited(self, item: QTableWidgetItem) -> None:  # tag table cell edited
        if self._loading:  # filling
            return  # ignore
        tag = self.plc.tags[item.row()]  # tag
        value = item.text().strip()  # new text
        try:  # validate
            if item.column() == 1:  # type
                tag.type = value.upper()  # store
            elif item.column() == 2:  # address
                from ..engines.plc_project import check_address  # validator
                tag.address = check_address(value)  # store normalised
            elif item.column() == 3:  # comment
                tag.comment = value  # store
            self.ctx.project.dirty = True  # unsaved
        except ValueError as err:  # bad address
            self.ctx.report("Error", str(err), "plc")  # Problems dock
            self._fill_tags()  # restore

    def add_tag(self, name: str, type_: str = "BOOL", address: str = "", comment: str = "") -> Tag:  # add a tag (also used by tests)
        tag = self.plc.add_tag(Tag(name, type_, address, comment))  # validated add
        self._fill_tags()  # refresh
        self.ctx.project.dirty = True  # unsaved
        return tag  # the tag

    def rename_tag(self, new: str | None = None) -> None:  # F2: rename the selected tag everywhere
        row = self.tags.currentRow()  # selected tag
        if row < 0:  # nothing selected
            return  # nothing
        old = self.plc.tags[row].name  # current name
        if new is None:  # ask
            new, ok = QInputDialog.getText(self, "Rename tag", f"New name for {old}", text=old)  # dialog
            if not ok or not new.strip():  # cancelled
                return  # nothing
        uses = self.plc.rename_tag(old, new.strip())  # rename everywhere
        sig = self.ctx.project.model.signal_by_name(old)  # linked shared signal
        if sig is not None:  # rename it too (one object, every view)
            self.ctx.project.cmd_rename_signal(sig.id, new.strip(), "plc")  # undoable rename
        self.ctx.log(f"Renamed {old} to {new} ({uses} uses updated)")  # console
        self.refresh()  # redraw

    def add_block(self, name: str | None = None, language: str | None = None) -> PouSource | None:  # new program block
        if name is None:  # ask
            name, ok = QInputDialog.getText(self, "Add block", "Block name")  # name
            if not ok or not name.strip():  # cancelled
                return None  # nothing
            language, ok = QInputDialog.getItem(self, "Add block", "Language", list(LANGUAGES), 0, False)  # language
            if not ok:  # cancelled
                return None  # nothing
        if self.plc.pou(name):  # duplicate
            self.ctx.report("Error", f"A block called {name} already exists", "plc")  # report
            return None  # nothing
        body = STARTERS[language]  # starter body
        pou = PouSource(name.strip(), "PROGRAM", language, "", json.loads(json.dumps(body)) if not isinstance(body, str) else body)  # new block
        self.plc.pous.append(pou)  # store
        if self.plc.tasks and name not in self.plc.tasks[0].programs:  # run it in the main task
            self.plc.tasks[0].programs.append(pou.name)  # add
        self.current = pou  # open it
        self.refresh()  # redraw
        return pou  # the block

    def add_network(self) -> None:  # Ins: new network in a ladder or FBD block
        if self.current is not None and self.current.language in ("LD", "FBD"):  # graphical with networks
            self.current.body.append({"title": "", "elements": []} if self.current.language == "LD" else {"title": "", "blocks": []})  # empty network
            self.diagram.selected = len(self.current.body) - 1  # select it
            self.diagram.show_pou(self.current)  # redraw
            self.diagram.selected = len(self.current.body) - 1  # keep the selection

    def insert_instruction(self, key: str, operand: str | None = None) -> None:  # palette item into the selected network
        if self.current is None or self.current.language != "LD":  # palette builds ladder
            self.ctx.report("Warning", "The instruction palette adds to Ladder blocks; type ST, IL or edit as text for others", "plc")  # explain
            return  # nothing
        op = (operand if operand is not None else self.operand.text()).strip()  # operand
        if key in ("TON", "TOF", "CTU"):  # function block box
            el = {"t": "BOX", "fb": key, "inst": op or f"{key}_{len(self.current.body)}", "params": {"PT": "T#1s"} if key != "CTU" else {"PV": "10"}}  # box
        elif key == "CMP":  # compare
            el = {"t": "CMP", "expr": op or "Count >= 10"}  # comparison
        elif key == "MOVE":  # move
            src, _, dst = op.partition("->")  # "5 -> Speed"
            el = {"t": "MOVE", "src": src.strip() or "0", "dst": dst.strip() or "Value"}  # move
        else:  # contacts and coils
            el = {"t": key, "tag": op or "Tag"}  # element
        rung = self.current.body[self.diagram.selected]  # selected network
        elements = rung.setdefault("elements", [])  # its elements
        outputs = [i for i, e in enumerate(elements) if e.get("t") in ("COIL", "SET", "RESET", "NCOIL", "MOVE")]  # coils at the end
        if key in ("COIL", "SET", "RESET", "NCOIL", "MOVE") or not outputs:  # outputs go last
            elements.append(el)  # append
        else:  # conditions go before the first coil
            elements.insert(outputs[0], el)  # insert
        self.diagram.show_pou(self.current)  # redraw
        self.ctx.project.dirty = True  # unsaved

    def _target_changed(self) -> None:  # target picker changed
        tid = self.target.currentData()  # target id
        if tid is None:  # empty
            return  # nothing
        if not self._loading:  # user choice
            self.plc.target = tid  # store
        t = next(x for x in TARGETS if x.id == tid)  # target record
        self.target_note.setText(f"{t.title}\nLive tags: {'yes' if t.live_tags else 'no'}. Download from Axiom: {'yes' if t.download else 'no'}.\nDriver: {t.driver}\n{t.note}")  # plain note

    # ---- compile, run, online ---------------------------------------------
    def compile(self) -> bool:  # Ctrl+F7
        result = self.plc.compile()  # check and translate
        self.results.clear()  # old results
        for pr in result.problems:  # each problem
            where = f"{pr.pou} line {pr.line}: " if pr.pou and pr.line else (f"{pr.pou}: " if pr.pou else "")  # location
            self.results.addItem(f"{pr.severity}: {where}{pr.message}")  # row
            self.ctx.report(pr.severity, f"PLC {where}{pr.message}", "plc")  # Problems dock
        if result.ok:  # clean
            self.results.addItem(f"Compiled: {len(self.plc.pous)} blocks, {len(self.plc.tags)} tags, no errors")  # summary
        self.ctx.log(f"PLC compile: {'ok' if result.ok else 'errors'}")  # console
        return result.ok  # success

    def run(self) -> bool:  # start the simulator (and the factory link)
        if self.plc.target != "sim":  # real targets cannot be started from here
            self.ctx.report("Warning", "Run starts the Axiom PLC simulator. Pick 'Axiom PLC simulator' as the target.", "plc")  # explain
            return False  # nothing
        if not self.compile():  # errors
            return False  # stay offline
        result = self.session.start_cosim()  # PLC + scene + driver
        if not result.ok:  # should not happen after compile
            return False  # stay offline
        self.timer.start()  # online refresh
        self.ctx.log("PLC simulator in RUN (simulated clock)")  # console
        self._online_tick()  # first refresh
        return True  # running

    def stop(self) -> None:  # STOP
        self.session.stop_cosim()  # stop
        self.timer.stop()  # no refresh
        self.status.setText("Offline (STOP)")  # status
        self.diagram.update()  # grey drawing

    def _online_tick(self) -> None:  # refresh monitor values (the factory workspace advances time)
        rt = self.session.runtime  # simulator
        if self.session.cosim is not None and not self.session.animating:  # no factory view is driving the clock
            self.session.advance(self.timer.interval() / 1000.0)  # advance: paced to the wall clock, or fast
        if rt.state == "fault":  # fault
            self.status.setText(f"FAULT: {rt.fault}")  # show
            self.ctx.report("Error", f"PLC fault: {rt.fault}", "plc")  # report
            self.timer.stop()  # stop refresh
            return  # done
        pace = self.session.pacer.stats.summary() if self.session.pacer is not None else "Fast mode: not paced to the wall clock."  # timing line
        self.status.setText(f"Online ({rt.state.upper()}): {rt.scans} scans, simulated time {rt.now_ms / 1000:.1f} s, last scan {rt.last_scan_us:.0f} µs. {pace}")  # status
        self._loading = True  # no change handlers
        for r, t in enumerate(self.plc.tags):  # monitor column
            try:  # value may be missing
                v = rt.read(t.name)  # value
            except iec_st.StError:  # not running
                v = ""  # blank
            if self.tags.item(r, 4) is not None:  # row exists
                self.tags.item(r, 4).setText(str(v))  # show
        self._loading = False  # handlers back on
        self.diagram.update()  # power flow

    def export_xml(self) -> Path:  # PLCopen XML into the project folder
        path = self.ctx.project.path("plc/plc_program.plcopen.xml")  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(self.plc.export_plcopen(), encoding="utf-8")  # write
        self.ctx.log(f"Exported PLCopen XML (TC6 v2.01) to {path}. Ladder, FBD and SFC are exported as their ST translation.")  # console
        return path  # where

    def build_matiec(self) -> None:  # compile to C with MatIEC (OpenPLC / board targets)
        if find_iec2c() is None:  # not installed
            self.ctx.report("Warning", "MatIEC (iec2c) was not found. It ships with the full install; set AXIOM_MATIEC to its folder.", "plc")  # explain
            return  # nothing
        res = compile_with_matiec(self.plc, self.ctx.project.path("plc/build"))  # run it
        self.ctx.log(f"MatIEC: {'ok' if res.ok else 'failed'}; files: {', '.join(res.files)}")  # console
        for e in res.errors:  # errors
            self.ctx.report("Error", f"MatIEC: {e}", "plc")  # Problems dock

    def save(self) -> None:  # write the PLC file
        self.session.save()  # PLC and scene

    # ---- download to a real target ----------------------------------------
    def download(self, blocking: bool = False):  # send the program to the chosen target
        tid = self.plc.target  # target id
        if tid not in ("openplc", "stm32"):  # only these two can be downloaded from Axiom
            t = next(x for x in TARGETS if x.id == tid)  # record
            self.ctx.report("Warning", f"Download to {t.title} is not possible from Axiom: {t.note}", "plc")  # explain
            return None  # nothing
        if not self.compile():  # Axiom's own check first
            return None  # stop on errors
        if self._dl_thread is not None and self._dl_thread.is_alive():  # one at a time
            self.ctx.report("Warning", "A download is already running", "plc")  # explain
            return None  # nothing
        self.dl_log.setPlainText(f"Downloading to {self.target.currentText()}...")  # first line
        job = self._openplc_job if tid == "openplc" else self._board_job  # what to do
        if blocking:  # tests and scripts
            self._dl_result = job()  # run here
            self._download_done()  # show
            return self._dl_result  # result
        self._dl_thread = threading.Thread(target=lambda: setattr(self, "_dl_result", job()), daemon=True)  # background
        self._dl_thread.start()  # go
        self._dl_timer.start()  # poll
        return None  # result arrives later

    def _openplc_job(self) -> tuple[bool, str]:  # runs off the UI thread
        client = OpenPlcClient(self.dl_url.text().strip(), self.dl_user.text(), self.dl_pass.text())  # session
        try:  # network errors become messages
            r = client.download(openplc_program_text(self.plc), self.plc.name, "Downloaded from Axiom Studio")  # all steps
        except OpenPlcError as err:  # failed step
            return False, str(err)  # message
        return r.ok, "\n".join(r.steps) + f"\nRuntime status: {r.status}\n\n--- runtime compile log ---\n{r.log}"  # steps and log

    def _board_job(self) -> tuple[bool, str]:  # runs off the UI thread
        folder = self.ctx.project.path("firmware_plc")  # board project folder
        try:  # missing tools become messages
            r = mcu_plc.build_board_plc(self.plc, folder, self.dl_mcu.text().strip() or "STM32F411CEU6")  # MatIEC + gcc
        except (ValueError, FileNotFoundError) as err:  # bad MCU or no MatIEC
            return False, str(err)  # message
        pins = ", ".join(f"{a}={p}" for a, p in r.pins.items())  # pin list
        text = (f"Built {r.elf}\nPins: {pins}\nNot on a pin (RAM only): {', '.join(r.unmapped) or 'none'}\n"  # summary
                f"Flash it from the Firmware workspace (ST-LINK through OpenOCD) or run it on the virtual board.\nLimits: {mcu_plc.LIMITS}") if r.ok else r.log  # or the errors
        return r.ok, text  # result

    def _download_poll(self) -> None:  # UI thread: has the background download finished?
        if self._dl_thread is not None and not self._dl_thread.is_alive():  # finished
            self._dl_timer.stop()  # stop polling
            self._dl_thread = None  # forget
            self._download_done()  # show

    def _download_done(self) -> None:  # show the outcome
        ok, text = self._dl_result or (False, "No result")  # outcome
        self.dl_log.setPlainText(text)  # full text
        self.ctx.log(f"PLC download to {self.target.currentText()}: {'done' if ok else 'failed'}")  # console
        if not ok:  # failure
            self.ctx.report("Error", "PLC download failed: " + text.splitlines()[0] if text else "PLC download failed", "plc")  # Problems dock

    def load_fc1(self) -> None:  # FC-1 template
        load_factory_cell(self.ctx.project)  # model, PLC and scene (session reloads)
        self.ctx.log("Loaded the Factory test cell FC-1 template")  # console
