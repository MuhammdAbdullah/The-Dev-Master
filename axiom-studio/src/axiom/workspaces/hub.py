"""Project hub: project brief, readiness of each workspace, and engine status."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtWidgets import (QLabel, QListWidget, QPlainTextEdit, QPushButton,  # widgets
                               QTableWidget, QTableWidgetItem, QTreeWidgetItem)  # table and tree rows

from ..core.editing import existing_recent  # recent projects that still exist

from ..engines.discovery import discover_engines  # engine status
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .registry import WORKSPACES  # workspace list
from .templates import load_robot_buggy  # starter template


class Workspace(WorkspaceWidget):  # the hub page
    """Brief on the canvas, workspace readiness in the tree, engine status in the inspector."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        m = self.ctx.project.model  # short name
        title = QLabel(m.name)  # project name
        title.setStyleSheet("font-size: 22px; font-weight: 600;")  # title style
        self.canvas_layout.addWidget(title)  # add it
        self.canvas_layout.addWidget(QLabel("Project brief (plain language)"))  # brief label
        self.brief = QPlainTextEdit(m.brief)  # brief editor
        self.brief.textChanged.connect(self._save_brief)  # keep the model in step
        self.canvas_layout.addWidget(self.brief)  # add it
        template = QPushButton("Load template: Robot buggy RB-1")  # starter template button
        template.clicked.connect(self._load_buggy)  # wire it
        self.canvas_layout.addWidget(template)  # add it
        self.canvas_layout.addWidget(QLabel("Recent projects (double-click to open)"))  # recent heading
        self.recent = QListWidget()  # most recent first
        self.recent.setObjectName("RecentProjects")  # name for tests
        self.recent.setMaximumHeight(110)  # compact
        self.recent.itemDoubleClicked.connect(self._open_recent)  # open on double-click
        self.canvas_layout.addWidget(self.recent)  # add it
        self.refresh_recent()  # fill it
        self.status = QTableWidget(len(WORKSPACES), 3)  # readiness table
        self.status.setHorizontalHeaderLabels(["Workspace", "Built so far", "Engines"])  # columns
        for row, spec in enumerate(WORKSPACES):  # each workspace
            self.status.setItem(row, 0, QTableWidgetItem(spec.title))  # name
            self.status.setItem(row, 1, QTableWidgetItem(spec.status))  # planned / skeleton / partial / working
            self.status.setItem(row, 2, QTableWidgetItem(", ".join(spec.engines)))  # engines
        self.status.resizeColumnsToContents()  # fit text
        self.canvas_layout.addWidget(self.status, 1)  # add it
        for spec in WORKSPACES:  # tree mirrors the rail
            QTreeWidgetItem(self.tree, [f"{spec.icon}  {spec.title}"])  # one row
        self.tree.itemDoubleClicked.connect(lambda item, _c: self.ctx.open_in.emit(WORKSPACES[self.tree.indexOfTopLevelItem(item)].id))  # open on double-click
        self.inspector_layout.addWidget(QLabel("Engines on this computer"))  # inspector title
        for info in discover_engines(self.ctx.settings.engine_paths):  # each engine
            mark = "● found" if info.path else "○ not found"  # shape plus word
            self.inspector_layout.addWidget(QLabel(f"{mark}  {info.title}"))  # one line

    def refresh_recent(self) -> None:  # fill the recent list from Settings
        self.recent.clear()  # old rows
        for folder in existing_recent(self.ctx.settings.recent_projects):  # still on disk
            self.recent.addItem(folder)  # one row

    def activated(self, carried) -> None:  # shown again: the list may have changed
        self.refresh_recent()  # refill

    def _open_recent(self, item) -> None:  # double-click
        win = self.window()  # main window
        if hasattr(win, "open_recent"):  # it can open projects
            win.open_recent(item.text())  # open it

    def _save_brief(self) -> None:  # copy the brief into the model
        self.ctx.project.model.brief = self.brief.toPlainText()  # store it
        self.ctx.project.dirty = True  # unsaved change

    def _load_buggy(self) -> None:  # fill the project with the RB-1 starter data
        load_robot_buggy(self.ctx.project)  # add parts, signals, pins and robot
        self.brief.setPlainText(self.ctx.project.model.brief)  # show the template brief
        self.ctx.log("Loaded the Robot buggy RB-1 template")  # console note
