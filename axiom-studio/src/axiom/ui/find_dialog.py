"""Find and replace window (Ctrl+F finds, Ctrl+H opens it with Replace): searches the whole project or the open workspace."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import Qt  # flags
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,  # widgets
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)  # more widgets

from ..core.find import FindEngine, FindHit, FindOptions  # search engine


class FindDialog(QDialog):  # stays open beside the work (not modal)
    """Results list: double-click jumps to the object. Replace all is one undo step (Ctrl+Z undoes it)."""  # class purpose

    def __init__(self, window) -> None:  # build it
        super().__init__(window)  # Qt setup
        self.window_ = window  # main window
        self.setWindowTitle("Find and replace")  # title
        self.setModal(False)  # keep working while it is open
        self.resize(640, 460)  # size
        lay = QVBoxLayout(self)  # layout
        form = QFormLayout()  # inputs
        self.query = QLineEdit()  # what to find
        self.query.setPlaceholderText("Text to find (part, value, net label, signal, code ...)")  # hint
        self.query.returnPressed.connect(self.run_find)  # Enter searches
        self.replace_with = QLineEdit()  # replacement
        self.replace_with.setPlaceholderText("Replace with")  # hint
        form.addRow("Find", self.query)  # row
        form.addRow("Replace", self.replace_with)  # row
        lay.addLayout(form)  # add
        opts = QHBoxLayout()  # options row
        self.case = QCheckBox("Match case")  # option
        self.whole = QCheckBox("Whole word")  # option
        self.regex = QCheckBox("Regular expression")  # option
        self.scope = QComboBox()  # where to look
        self.scope.addItems(["Whole project", "This workspace"])  # choices
        for w in (self.case, self.whole, self.regex, QLabel("Look in"), self.scope):  # add them
            opts.addWidget(w)  # in order
        opts.addStretch(1)  # push left
        lay.addLayout(opts)  # add
        buttons = QHBoxLayout()  # actions
        self.find_btn = QPushButton("Find all")  # search
        self.find_btn.clicked.connect(self.run_find)  # wire
        self.replace_btn = QPushButton("Replace all")  # replace
        self.replace_btn.clicked.connect(self.run_replace)  # wire
        buttons.addWidget(self.find_btn)  # add
        buttons.addWidget(self.replace_btn)  # add
        buttons.addStretch(1)  # push left
        lay.addLayout(buttons)  # add
        self.results = QListWidget()  # matches
        self.results.itemDoubleClicked.connect(self._open)  # jump
        lay.addWidget(self.results, 1)  # fill
        self.status = QLabel("")  # counts and errors
        self.status.setWordWrap(True)  # wrap
        lay.addWidget(self.status)  # bottom
        self.hits: list[FindHit] = []  # last results

    def options(self) -> FindOptions:  # chosen options
        return FindOptions(self.case.isChecked(), self.whole.isChecked(), self.regex.isChecked())  # record

    def engine(self) -> FindEngine:  # search engine over the open project and pages
        providers = [p for p in self.window_.pages.values() if hasattr(p, "find_items")]  # open workspaces that can be searched
        return FindEngine(self.window_.ctx.project, providers)  # engine

    def run_find(self) -> list[FindHit]:  # Find all
        scope = "workspace" if self.scope.currentIndex() == 1 else "project"  # where
        try:  # bad patterns are reported, not raised
            self.hits = self.engine().find(self.query.text(), self.options(), scope, self.window_.current_workspace_id())  # search
        except ValueError as exc:  # bad pattern
            self.status.setText(str(exc))  # explain
            return []  # nothing
        self.results.clear()  # old results
        for hit in self.hits:  # each match
            item = QListWidgetItem(hit.label)  # row
            item.setData(Qt.UserRole, hit)  # the hit
            if not hit.replaceable:  # read-only here
                item.setToolTip("Change this in its own editor (Replace skips it)")  # why
            self.results.addItem(item)  # add
        self.status.setText(f"{len(self.hits)} match(es)." + ("" if self.hits else " Nothing found."))  # count
        return self.hits  # for tests

    def run_replace(self) -> int:  # Replace all (one undo step)
        hits = self.run_find()  # fresh results
        if not hits:  # nothing
            return 0  # none
        n = self.engine().replace(hits, self.query.text(), self.replace_with.text(), self.options())  # replace
        self.status.setText(f"Replaced in {n} place(s). Ctrl+Z undoes it.")  # result
        self.window_.ctx.log(f"Replace '{self.query.text()}' -> '{self.replace_with.text()}': {n} place(s)")  # console
        self.run_find()  # refresh the list
        self.status.setText(f"Replaced in {n} place(s). Ctrl+Z undoes it.")  # keep the message
        return n  # count

    def _open(self, item: QListWidgetItem) -> None:  # jump to a match
        self.window_.goto_hit(item.data(Qt.UserRole))  # the window knows how
