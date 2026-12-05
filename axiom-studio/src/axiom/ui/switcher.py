"""Ctrl Tab workspace switcher and Ctrl M workspace map."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import Qt  # flags and item roles
from PySide6.QtWidgets import (QDialog, QLabel, QLineEdit, QListWidget,  # widgets
                               QListWidgetItem, QVBoxLayout)  # list item and layout

from ..workspaces.registry import GROUPS, filter_workspaces  # workspace list


class WorkspaceSwitcher(QDialog):  # type-to-filter list of every workspace, grouped
    """Returns the chosen workspace id in self.chosen."""  # class purpose

    def __init__(self, parent=None) -> None:  # build the dialog
        super().__init__(parent)  # Qt dialog setup
        self.setWindowTitle("Switch workspace")  # title bar text
        self.resize(420, 520)  # starting size
        self.chosen: str | None = None  # result
        layout = QVBoxLayout(self)  # vertical layout
        self.filter = QLineEdit()  # type to filter
        self.filter.setPlaceholderText("Type to filter workspaces")  # hint text
        self.list = QListWidget()  # grouped list
        layout.addWidget(self.filter)  # filter on top
        layout.addWidget(self.list)  # list below
        self.filter.textChanged.connect(self.refill)  # refilter on typing
        self.filter.returnPressed.connect(self.accept_first)  # Enter picks the first match
        self.list.itemActivated.connect(self.accept_item)  # double-click or Enter on a row
        self.refill("")  # show everything

    def refill(self, text: str) -> None:  # rebuild the list for the filter text
        self.list.clear()  # start empty
        matches = filter_workspaces(text)  # matching workspaces
        for group in GROUPS:  # keep group order
            members = [w for w in matches if w.group == group]  # workspaces in this group
            if not members:  # nothing to show
                continue  # skip the heading
            heading = QListWidgetItem(group.upper())  # group heading row
            heading.setFlags(Qt.NoItemFlags)  # headings cannot be chosen
            self.list.addItem(heading)  # add heading
            for spec in members:  # each workspace
                item = QListWidgetItem(f"  {spec.icon}  {spec.title}")  # row text
                item.setData(Qt.UserRole, spec.id)  # remember the id
                self.list.addItem(item)  # add row
        for i in range(self.list.count()):  # select the first real row
            if self.list.item(i).data(Qt.UserRole):  # a workspace row
                self.list.setCurrentRow(i)  # select it
                break  # only the first

    def accept_first(self) -> None:  # Enter in the filter box
        item = self.list.currentItem()  # selected row
        if item and item.data(Qt.UserRole):  # a workspace row
            self.accept_item(item)  # choose it

    def accept_item(self, item: QListWidgetItem) -> None:  # a row was chosen
        if item.data(Qt.UserRole):  # ignore headings
            self.chosen = item.data(Qt.UserRole)  # store the id
            self.accept()  # close the dialog


class WorkspaceMap(QDialog):  # Ctrl M: how workspaces connect and what travels between them
    """Lists every link in the System Model, grouped as shared model or live data."""  # class purpose

    def __init__(self, links, parent=None) -> None:  # links from the System Model
        super().__init__(parent)  # Qt dialog setup
        self.setWindowTitle("Workspace map")  # title bar text
        self.resize(560, 420)  # starting size
        layout = QVBoxLayout(self)  # vertical layout
        layout.addWidget(QLabel("Shared model: one object seen in several views. Live data: values that flow while running."))  # explanation
        self.list = QListWidget()  # link list
        layout.addWidget(self.list)  # add it
        for link in links:  # each link
            self.list.addItem(f"{'Shared' if link.kind == 'shared' else 'Live'} · {link.source} → {link.target} · {link.carrier}")  # one row
        if not links:  # nothing linked yet
            self.list.addItem("No links yet. Links appear as you connect workspaces.")  # empty state
