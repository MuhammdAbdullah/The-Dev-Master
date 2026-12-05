"""The common workspace skeleton: left tree, centre canvas, right inspector. Only the canvas changes."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import Qt  # alignment flags
from PySide6.QtWidgets import (QLabel, QSplitter, QTreeWidget, QVBoxLayout,  # widgets
                               QWidget)  # base widget

from ..core.navigation import SelectionItem  # carried selection
from ..workspaces.registry import WorkspaceSpec  # workspace description
from .context import AppContext  # shared state


class WorkspaceWidget(QWidget):  # base class for every workspace
    """Subclasses fill self.tree, self.canvas and self.inspector."""  # class purpose

    def __init__(self, spec: WorkspaceSpec, ctx: AppContext) -> None:  # build the skeleton
        super().__init__()  # Qt widget setup
        self.spec = spec  # which workspace this is
        self.ctx = ctx  # shared state
        self.setObjectName(f"ws_{spec.id}")  # name for tests and styling
        outer = QVBoxLayout(self)  # one layout filling the widget
        outer.setContentsMargins(0, 0, 0, 0)  # no outer margin
        self.splitter = QSplitter(Qt.Horizontal)  # tree | canvas | inspector
        outer.addWidget(self.splitter)  # fill the widget
        self.tree = QTreeWidget()  # left tree or library
        self.tree.setHeaderLabel(spec.title)  # header shows the workspace name
        self.canvas = QWidget()  # centre editor area
        self.canvas.setObjectName("Canvas")  # dark canvas style
        self.canvas_layout = QVBoxLayout(self.canvas)  # canvas content layout
        self.inspector = QWidget()  # right properties panel
        self.inspector_layout = QVBoxLayout(self.inspector)  # inspector content layout
        self.inspector_layout.setAlignment(Qt.AlignTop)  # stack properties from the top
        self.inspector_layout.addWidget(QLabel("Properties"))  # inspector title
        self.splitter.addWidget(self.tree)  # left
        self.splitter.addWidget(self.canvas)  # centre
        self.splitter.addWidget(self.inspector)  # right
        self.splitter.setSizes([240, 900, 280])  # starting widths
        self.build()  # let the subclass fill the panels

    def build(self) -> None:  # override in subclasses
        pass  # base skeleton has nothing extra

    def activated(self, carried: SelectionItem | None) -> None:  # called when the user switches here
        pass  # override to highlight the carried item

    def familiar_shortcuts(self) -> dict[str, str]:  # shortcut set for the "Familiar" preset
        return {}  # override per workspace


class PlaceholderWorkspace(WorkspaceWidget):  # shown for workspaces that are not built yet
    """Says plainly that this workspace is planned and which engines it will use."""  # class purpose

    def build(self) -> None:  # fill the canvas with an honest status
        title = QLabel(self.spec.title)  # big title
        title.setStyleSheet("font-size: 22px; font-weight: 600;")  # title style
        status = QLabel("Not built yet. Planned engines: " + ", ".join(self.spec.engines))  # plain status
        status.setWordWrap(True)  # wrap long engine lists
        hint = QLabel(f"Layout will follow: {self.spec.feels_like}" if self.spec.feels_like else "")  # familiar layout note
        for w in (title, status, hint):  # add each label
            w.setAlignment(Qt.AlignCenter)  # centre it
            self.canvas_layout.addWidget(w)  # put it on the canvas
        self.canvas_layout.addStretch(1)  # push labels up
