"""Widgets for the CAD platform features: the tools panel (macro console, design checks, help), the getting-started tour and the Customize dialog."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtCore import Qt  # flags
from PySide6.QtGui import QFont  # monospace
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,  # widgets
                               QListWidgetItem, QPlainTextEdit, QPushButton, QTabWidget, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)  # more widgets

from ..core.shortcuts import normalize  # key spelling
from ..engines import cad_rules as rules_mod  # design rules
from . import cad_help as helpmod  # help topics
from . import cad_macros as macros  # macros
from . import cad_roadmap as rm  # roadmap rows for the help limits

TAB_ORDER = ("macros", "checks", "help")  # tab keys in order


def _muted(text: str) -> QLabel:  # small grey wrapped note
    label = QLabel(text)  # label
    label.setWordWrap(True)  # wrap
    label.setStyleSheet("color:#7E848C;font-size:11px;")  # muted
    return label  # label


class MacroTab(QWidget):  # code box, output, run / record / save / load
    def __init__(self, page) -> None:  # build
        super().__init__()  # base
        self.page = page  # workspace
        col = QVBoxLayout(self)  # stacked
        col.setContentsMargins(4, 4, 4, 4)  # tight
        warn = QLabel(macros.WARNING)  # the sandbox warning, always visible
        warn.setWordWrap(True)  # wrap
        warn.setStyleSheet("color:#9A4B00;background:#FFF4E0;border:1px solid #E7C27D;padding:3px;font-size:11px;")  # amber
        col.addWidget(warn)  # add
        row = QHBoxLayout()  # buttons
        self.run_btn = QPushButton("Run")  # run
        self.run_btn.setToolTip("Run the script as one undo step. A failing macro is rolled back.")  # tip
        self.record_btn = QPushButton("Record")  # record
        self.record_btn.setCheckable(True)  # toggle
        self.record_btn.setToolTip("Record what you do in the CAD workspace as cad.* calls")  # tip
        self.save_btn = QPushButton("Save as...")  # save
        self.pick = QComboBox()  # saved macros
        self.load_btn = QPushButton("Load")  # load
        self.del_btn = QPushButton("Delete")  # delete
        for w in (self.run_btn, self.record_btn, self.save_btn, self.pick, self.load_btn, self.del_btn):  # order
            row.addWidget(w)  # add
        row.addStretch(1)  # push left
        col.addLayout(row)  # add
        self.code = QPlainTextEdit()  # script
        self.code.setFont(QFont("Consolas", 10))  # monospace
        self.code.setPlaceholderText("cad.set_units('MMGS')\ns = cad.new_sketch('Top plane')\ncad.add_rect(s, -20, -15, 40, 30)\ncad.extrude(s, 10)\nprint(cad.volume())")  # example
        col.addWidget(self.code, 2)  # fill
        self.out = QPlainTextEdit()  # output
        self.out.setReadOnly(True)  # no typing
        self.out.setMaximumBlockCount(500)  # keep short
        self.out.setFont(QFont("Consolas", 9))  # monospace
        col.addWidget(self.out, 1)  # fill
        col.addWidget(_muted("API: see axiom/cad_api.py and docs/help/cad/macros.md. Macros live in the project folder cad/macros/."))  # pointer
        self.run_btn.clicked.connect(self.run)  # wire
        self.record_btn.clicked.connect(self.toggle_record)  # wire
        self.save_btn.clicked.connect(self.save)  # wire
        self.load_btn.clicked.connect(self.load)  # wire
        self.del_btn.clicked.connect(self.delete)  # wire
        self.refresh_list()  # fill the picker

    def refresh_list(self) -> None:  # saved macro names
        self.pick.clear()  # empty
        self.pick.addItems(self.page.macro_names())  # fill

    def run(self) -> None:  # run the script
        ok, text = self.page.run_macro(self.code.toPlainText(), self.pick.currentText() or "script")  # run
        self.out.appendPlainText(("OK" if ok else "FAILED") + (": " + text.strip() if text.strip() else ""))  # show

    def toggle_record(self) -> None:  # start or stop recording
        if self.page.macro_recorder is None:  # start
            self.page.macro_start_recording()  # begin
            self.record_btn.setChecked(True)  # shown pressed
            self.record_btn.setText("Stop")  # label
        else:  # stop
            self.code.setPlainText(self.page.macro_stop_recording())  # script
            self.record_btn.setChecked(False)  # released
            self.record_btn.setText("Record")  # label

    def _ask_name(self) -> str | None:  # name prompt (tests replace this)
        text, ok = QInputDialog.getText(self, "Save macro", "Macro name", text=self.pick.currentText())  # dialog
        return text if ok else None  # value or cancel

    def save(self) -> None:  # write the macro into the project
        name = self._ask_name()  # which name
        if name and self.page.save_macro(name, self.code.toPlainText()):  # saved
            self.refresh_list()  # new entry
            self.pick.setCurrentText(macros.safe_name(name))  # select it
            self.out.appendPlainText(f"Saved cad/macros/{macros.safe_name(name)}.py")  # note

    def load(self) -> None:  # read a saved macro
        if self.pick.currentText():  # something chosen
            self.code.setPlainText(self.page.load_macro(self.pick.currentText()))  # text

    def delete(self) -> None:  # remove a saved macro
        if self.pick.currentText():  # something chosen
            macros.delete_macro(self.page.ctx.project.folder, self.pick.currentText())  # remove
            self.refresh_list()  # list


class ChecksTab(QWidget):  # rule numbers, run button, findings
    def __init__(self, page) -> None:  # build
        super().__init__()  # base
        self.page = page  # workspace
        col = QVBoxLayout(self)  # stacked
        col.setContentsMargins(4, 4, 4, 4)  # tight
        form = QFormLayout()  # rules
        self.boxes: dict[str, QDoubleSpinBox] = {}  # numbers
        for key, label in rules_mod.Rules.LABELS.items():  # each number rule
            box = QDoubleSpinBox()  # number (always mm: rules are stored in mm)
            box.setRange(0.0, 1000.0)  # limits
            box.setDecimals(3)  # digits
            box.setSpecialValueText("off")  # 0 = off
            box.setValue(getattr(page.design_rules, key))  # current
            form.addRow(label + " (0 = off)", box)  # row
            self.boxes[key] = box  # keep
        self.dims = QCheckBox("Drawing must show dimensions")  # drawing rule
        self.dims.setChecked(page.design_rules.drawing_dimensions)  # current
        self.fields = QLineEdit(", ".join(page.design_rules.title_fields))  # required title fields
        form.addRow(self.dims)  # row
        form.addRow("Title block fields that must be filled", self.fields)  # row
        col.addLayout(form)  # add
        row = QHBoxLayout()  # buttons
        save = QPushButton("Save rules")  # save
        run = QPushButton("Run checks")  # run
        run.setObjectName("Primary")  # main action
        save.clicked.connect(self.save)  # wire
        run.clicked.connect(lambda: (self.save(), page.run_design_checks()))  # save then run
        row.addWidget(save)  # add
        row.addWidget(run)  # add
        row.addStretch(1)  # push left
        col.addLayout(row)  # add
        self.table = QTableWidget(0, 2)  # findings
        self.table.setHorizontalHeaderLabels(["Rule", "Finding"])  # header
        self.table.horizontalHeader().setStretchLastSection(True)  # last column fills
        col.addWidget(self.table, 1)  # fill
        col.addWidget(_muted(rules_mod.LIMITS + " Findings are also listed in the Problems tab."))  # limits

    def current_rules(self) -> rules_mod.Rules:  # rules as typed
        return rules_mod.Rules(**{k: b.value() for k, b in self.boxes.items()}, drawing_dimensions=self.dims.isChecked(), title_fields=[t.strip() for t in self.fields.text().split(",") if t.strip()])  # record

    def save(self) -> None:  # keep the rules in the project
        self.page.save_design_rules(self.current_rules())  # file

    def show_results(self, found: list) -> None:  # fill the table
        self.table.setRowCount(len(found))  # rows
        for i, v in enumerate(found):  # each finding
            self.table.setItem(i, 0, QTableWidgetItem(v.rule))  # rule
            self.table.setItem(i, 1, QTableWidgetItem(v.message))  # text
        if not found:  # clean
            self.table.setRowCount(1)  # one row
            self.table.setItem(0, 0, QTableWidgetItem("ok"))  # marker
            self.table.setItem(0, 1, QTableWidgetItem("No findings for the current rules."))  # text


class HelpTab(QWidget):  # search box, topic list, page
    def __init__(self, page) -> None:  # build
        super().__init__()  # base
        self.page = page  # workspace
        col = QVBoxLayout(self)  # stacked
        col.setContentsMargins(4, 4, 4, 4)  # tight
        top = QHBoxLayout()  # search row
        self.search = QLineEdit()  # query
        self.search.setPlaceholderText("Search help topics")  # hint
        tour = QPushButton("Getting-started tour")  # tour
        tour.clicked.connect(page.start_tour)  # wire
        top.addWidget(self.search, 1)  # add
        top.addWidget(tour)  # add
        col.addLayout(top)  # add
        row = QHBoxLayout()  # list and page
        self.list = QListWidget()  # topics
        self.list.setMaximumWidth(220)  # narrow
        self.view = QTextBrowser()  # page
        row.addWidget(self.list)  # add
        row.addWidget(self.view, 1)  # add
        col.addLayout(row, 1)  # add
        self.search.textChanged.connect(self.refresh_list)  # live search
        self.list.currentItemChanged.connect(lambda cur, _prev: cur and self.show_topic(self.page.help_topics[cur.data(Qt.UserRole)]))  # open
        self.refresh_list("")  # fill

    def refresh_list(self, query: str = "") -> None:  # topics that match
        self.list.blockSignals(True)  # no page switch while filling
        self.list.clear()  # empty
        for t in helpmod.search(self.page.help_topics, query):  # matches
            item = QListWidgetItem(t.title)  # row
            item.setData(Qt.UserRole, t.id)  # topic id
            self.list.addItem(item)  # add
        self.list.blockSignals(False)  # back on

    def show_topic(self, topic: helpmod.Topic) -> None:  # show one page
        self.shown = topic  # for tests
        self.view.setMarkdown(helpmod.render(topic, rm.ROADMAP))  # page and its live Known limits

    def open_topic(self, topic_id: str) -> None:  # open by id
        topic = self.page.help_topics.get(topic_id)  # page
        if topic is None:  # missing file
            topic = helpmod.fallback(topic_id)  # honest page
        self.show_topic(topic)  # show


class ToolsPanel(QTabWidget):  # bottom panel above the status bar
    def __init__(self, page) -> None:  # build
        super().__init__()  # base
        self.page = page  # workspace
        self.setMaximumHeight(300)  # keep the viewport big
        self.macro_tab, self.checks_tab, self.help_tab = MacroTab(page), ChecksTab(page), HelpTab(page)  # tabs
        self.addTab(self.macro_tab, "Macro console")  # tab
        self.addTab(self.checks_tab, "Design checks")  # tab
        self.addTab(self.help_tab, "Help")  # tab
        close = QPushButton("Close")  # hide the panel
        close.clicked.connect(self.hide)  # wire
        self.setCornerWidget(close)  # corner

    def show_tab(self, key: str) -> None:  # open one tab
        self.setCurrentIndex(TAB_ORDER.index(key))  # switch
        self.show()  # visible


TOUR = [  # (title, text, ribbon tab, ribbon button)
    ("Welcome", "This short tour shows where things are. Every step highlights a button; press Next to move on. You can leave at any time.", "Features", ""),  # intro
    ("1. Sketch", "Start on the Sketch tab: draw a closed outline with Rectangle or Circle, then type its size with Smart dimension.", "Sketch", "Rectangle"),  # sketch
    ("2. Make a solid", "Extrude turns the closed sketch into a solid. Features are listed in order in the tree on the left; double-click one to edit it.", "Features", "Extrude"),  # extrude
    ("3. Refine", "Hole, Fillet and Chamfer work on the solid. Right-click a feature in the tree to suppress it, roll back to it or delete it.", "Features", "Fillet"),  # refine
    ("4. Undo anything", "Ctrl+Z and Ctrl+Y (or the arrows in the quick-access bar) undo and redo every CAD edit: features, sketches, assembly, units.", "Tools", "Customize"),  # undo
    ("5. Assemble", "Insert component places the part (or a fastener); Mate positions one component on another; Interference reports overlaps.", "Assembly", "Mate"),  # assembly
    ("6. Draw", "Make drawing opens the sheet in Documents. Set the sheet format and Auto dimensions first.", "Drawing", "Make drawing"),  # drawing
    ("7. Check", "Design checks compares the part and drawing with your minimum wall, hole, fillet and title-block rules.", "Tools", "Design checks"),  # checks
    ("8. Script and learn", "The Macro console records what you do as Python and replays it. Press F1 over any button, or use What's this, to read about it.", "Tools", "Macro console"),  # macros
]  # end of tour


class TourDialog(QDialog):  # step through the tour, highlighting buttons
    def __init__(self, page) -> None:  # build
        super().__init__(page)  # parent
        self.page = page  # workspace
        self.setWindowTitle("Getting started")  # title
        self.step = 0  # current step
        col = QVBoxLayout(self)  # stacked
        self.title = QLabel()  # heading
        self.title.setStyleSheet("font-weight:600;font-size:14px;")  # bold
        self.text = QLabel()  # body
        self.text.setWordWrap(True)  # wrap
        col.addWidget(self.title)  # add
        col.addWidget(self.text)  # add
        row = QHBoxLayout()  # buttons
        self.back, self.next = QPushButton("Back"), QPushButton("Next")  # navigation
        close = QPushButton("Close")  # close
        self.back.clicked.connect(lambda: self.go(self.step - 1))  # wire
        self.next.clicked.connect(lambda: self.go(self.step + 1))  # wire
        close.clicked.connect(self.accept)  # wire
        for w in (self.back, self.next, close):  # order
            row.addWidget(w)  # add
        col.addLayout(row)  # add
        self._lit = None  # highlighted button
        self.finished.connect(lambda _r: self._unlight())  # clean up
        self.go(0)  # first step

    def _unlight(self) -> None:  # remove the highlight
        if self._lit is not None:  # something lit
            self._lit.setStyleSheet("")  # back to the ribbon style
            self._lit = None  # none

    def go(self, n: int) -> None:  # show step n
        self.step = max(0, min(n, len(TOUR) - 1))  # clamp
        title, text, tab, button = TOUR[self.step]  # step
        self.title.setText(title)  # heading
        self.text.setText(text)  # body
        self.back.setEnabled(self.step > 0)  # first step
        self.next.setEnabled(self.step < len(TOUR) - 1)  # last step
        self._unlight()  # clear
        tabs = list(self.page._ribbon_spec())  # tab names
        if tab in tabs:  # known tab
            self.page.ribbon_tabs.setCurrentIndex(tabs.index(tab))  # show it
        btn = self.page.tool_buttons.get(button)  # the button
        if btn is not None:  # exists
            btn.setStyleSheet("QToolButton{border:2px solid #E5484D;border-radius:3px;}")  # red outline
            self._lit = btn  # remember


class CustomizeDialog(QDialog):  # hide ribbon tools, pick quick-access tools, set CAD keys
    def __init__(self, page) -> None:  # build
        super().__init__(page)  # parent
        self.page = page  # workspace
        self.setWindowTitle("Customize the CAD ribbon, quick-access toolbar and keys")  # title
        self.resize(760, 480)  # size
        col = QVBoxLayout(self)  # stacked
        tabs = QTabWidget()  # three pages
        col.addWidget(tabs, 1)  # fill
        # ribbon tools: shown / quick access
        self.tools = QTableWidget(0, 3)  # table
        self.tools.setHorizontalHeaderLabels(["Tool", "Shown in ribbon", "Quick-access toolbar"])  # header
        self.tools.horizontalHeader().setStretchLastSection(True)  # fill
        names = sorted(page.tool_buttons)  # one row per tool name
        self.tools.setRowCount(len(names))  # rows
        for i, name in enumerate(names):  # each tool
            item = QTableWidgetItem(name)  # name
            item.setFlags(Qt.ItemIsEnabled)  # read only
            self.tools.setItem(i, 0, item)  # add
            shown = QCheckBox()  # shown
            shown.setChecked(name not in page.ui_prefs["hidden"])  # state
            shown.setEnabled(name not in macros_never_hide())  # the way back stays
            quick = QCheckBox()  # quick access
            quick.setChecked(name in page.ui_prefs["quick"])  # state
            quick.setEnabled(page.tool_buttons[name].isEnabled())  # planned tools cannot be added
            self.tools.setCellWidget(i, 1, shown)  # add
            self.tools.setCellWidget(i, 2, quick)  # add
        tabs.addTab(self.tools, "Ribbon and quick access")  # page
        # keys
        self.keys = QTableWidget(0, 3)  # table
        self.keys.setHorizontalHeaderLabels(["Command", "Keys (comma-separated alternatives)", "Registry id"])  # header
        self.keys.horizontalHeader().setStretchLastSection(True)  # fill
        reg = page.ctx.shortcuts  # central registry
        defs = [d for d in reg.for_scope("cad") if d.bindable and d.method]  # commands with a handler
        self.keys.setRowCount(len(defs))  # rows
        for i, d in enumerate(defs):  # each command
            a = QTableWidgetItem(d.label)  # name
            a.setFlags(Qt.ItemIsEnabled)  # read only
            self.keys.setItem(i, 0, a)  # add
            self.keys.setItem(i, 1, QTableWidgetItem(" | ".join(reg.keys(d.id))))  # keys
            b = QTableWidgetItem(d.id)  # id
            b.setFlags(Qt.ItemIsEnabled)  # read only
            self.keys.setItem(i, 2, b)  # add
        tabs.addTab(self.keys, "Keyboard shortcuts")  # page
        self.note = _muted("Keys are stored in the central shortcut registry (Settings > Keyboard shortcuts shows the same list). A key that clashes with another CAD command is refused. Separate alternatives with |, for example F9 | Ctrl+Shift+B.")  # help
        col.addWidget(self.note)  # add
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        reset = buttons.addButton("Reset ribbon", QDialogButtonBox.ResetRole)  # reset
        reset.clicked.connect(lambda: (page.reset_ribbon_prefs(), self.reject()))  # reset and close
        buttons.accepted.connect(self.apply)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        col.addWidget(buttons)  # add

    def apply(self) -> None:  # keep the choices
        page = self.page  # workspace
        quick = []  # quick-access names
        for i in range(self.tools.rowCount()):  # each tool
            name = self.tools.item(i, 0).text()  # name
            page.set_tool_visible(name, self.tools.cellWidget(i, 1).isChecked())  # shown or hidden
            if self.tools.cellWidget(i, 2).isChecked():  # on the bar
                quick.append(name)  # keep
        page.set_quick_tools(quick)  # bar
        problems = []  # refused keys
        reg = page.ctx.shortcuts  # central registry
        for i in range(self.keys.rowCount()):  # each command
            action_id = self.keys.item(i, 2).text()  # id
            keys = [k.strip() for k in self.keys.item(i, 1).text().split("|") if k.strip()]  # typed keys
            if tuple(reg.keys(action_id)) != tuple(normalize(k) for k in keys):  # changed
                problems += page.set_shortcut(action_id, keys)  # through the registry
        if problems:  # some refused
            self.note.setText("Some keys were not changed: " + "; ".join(problems))  # say why
            return  # stay open
        self.accept()  # done


def macros_never_hide() -> tuple:  # tool names that cannot be hidden
    from .cad_platform import NEVER_HIDE  # list
    return NEVER_HIDE  # names
