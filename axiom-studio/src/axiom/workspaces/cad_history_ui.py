"""Version history of the CAD part: snapshots are taken when the part changes; a dialog lists them and shows a text diff of the feature lists."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtWidgets import QComboBox, QDialog, QFormLayout, QLabel, QPlainTextEdit, QVBoxLayout  # widgets

from ..engines import part_history as ph  # snapshots and diff

CURRENT = "Current part"  # entry for the live feature list


class HistoryDialog(QDialog):  # pick two versions, read the differences
    def __init__(self, versions: list, current: list, parent=None) -> None:  # versions newest first
        super().__init__(parent)  # dialog
        self.setWindowTitle("Version history")  # title
        self.versions, self.current = versions, current  # data
        col = QVBoxLayout(self)  # stacked
        form = QFormLayout()  # pickers
        self.a, self.b = QComboBox(), QComboBox()  # old and new
        for box in (self.a, self.b):  # both lists
            box.addItem(CURRENT)  # live list
            box.addItems([v.title for v in versions])  # snapshots
        self.a.setCurrentIndex(min(1, len(versions)))  # newest snapshot
        self.b.setCurrentIndex(0)  # current part
        form.addRow("From", self.a)  # row
        form.addRow("To", self.b)  # row
        col.addLayout(form)  # pickers
        self.text = QPlainTextEdit()  # diff
        self.text.setReadOnly(True)  # no editing
        col.addWidget(self.text, 1)  # fill
        note = QLabel(ph.LIMITS)  # limits
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;")  # muted
        col.addWidget(note)  # note
        self.a.currentIndexChanged.connect(self.refresh)  # update
        self.b.currentIndexChanged.connect(self.refresh)  # update
        self.resize(640, 460)  # size
        self.refresh()  # first diff

    def _features(self, index: int) -> list:  # list for a combo index
        return self.current if index == 0 else self.versions[index - 1].features  # live or snapshot

    def refresh(self, *_args) -> None:  # show the diff
        self.text.setPlainText("\n".join(ph.diff(self._features(self.a.currentIndex()), self._features(self.b.currentIndex()))))  # lines


class HistoryMixin:  # mixed into the CAD Workspace
    def _history_folder(self):  # the project's history folder
        return self.ctx.project.path(ph.FOLDER)  # path

    def snapshot_part(self, label: str = "") -> bool:  # save a version of the feature list if it changed
        return ph.snapshot(self._history_folder(), self.features, label) is not None  # True when a new file was written

    def part_versions(self) -> list:  # saved versions, newest first
        return ph.list_versions(self._history_folder())  # list

    def version_history_tool(self) -> None:  # ribbon: Version history
        if not self.part_versions():  # nothing yet
            self.ctx.report("Warning", "CAD: Version history: no saved versions yet. They are saved when the part changes.", "cad")  # explain
            return  # nothing
        HistoryDialog(self.part_versions(), self.features, self).exec()  # show
