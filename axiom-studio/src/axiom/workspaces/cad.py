"""Mechanical CAD workspace, laid out like the familiar parametric CAD tool: feature tree left, viewport centre, property panel right."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved parameters
import textwrap  # wrap long roadmap names
from dataclasses import asdict, fields  # parameter records

from PySide6.QtCore import QSize, Qt  # sizes and flags
from PySide6.QtGui import QColor  # roadmap colours
from PySide6.QtWidgets import (QButtonGroup, QScrollArea, QSizePolicy, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHeaderView,  # widgets
                               QHBoxLayout, QLabel, QCompleter, QLineEdit, QMenu, QPushButton, QStackedWidget,  # more widgets
                               QTabBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..engines import cad, kicad  # CAD engine and board reader
from ..robotics import urdf  # robot link update
from ..ui.cad_icons import make_icon  # Axiom's own ribbon icons
from ..engines import sketch as sk  # Axiom sketches and extrude
from ..engines import refgeom as rg  # reference planes
from ..engines import features as ftr  # feature-based solid modelling (OpenCASCADE)
from . import cad_features_ui as fui  # feature dialogs
from .cad_assembly import AssemblyMixin, ROLE_COMPONENT  # assembly: components, mates, interference
from .cad_drawings import DrawingMixin  # drawing options: sections, details, GD&T, sheet formats
from .cad_appearance import AppearanceMixin  # colours per part and component
from .cad_sheetmetal import SheetMetalMixin  # sheet metal: flanges, hems, flat pattern
from .cad_configurations import ConfigurationsMixin  # variants of the part
from ..engines import configurations as cfgs  # variant maths
from .cad_history_ui import HistoryMixin  # version history
from .cad_properties import PropertiesMixin  # custom properties
from .cad_camera_ui import CameraUiMixin  # perspective and camera presets
from .cad_picking import PickMixin  # click faces and edges, hide and show bodies, measure picks
from .cad_sketch_tools import SketchToolsMixin  # arc, spline, trim, extend, offset, mirror, relations
from .cad_refplanes import RefPlanesMixin  # reference planes, axes, points; sketches on any plane
from ..ui.mesh_view import MeshView  # 3D viewport
from ..ui.sketch_view import SketchView  # 2D sketch canvas
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from . import cad_roadmap as rm  # what works and what is planned

STATUS_COLOUR = {rm.DONE: "#2E9E44", rm.PARTIAL: "#C98A00", rm.PLANNED: "#8A9099"}  # roadmap colours
# Feature tree icons: a row's leading word -> icon kind (features from the history use their own kind instead)
TREE_ICONS = (("Solid bodies", "folder"), ("Material", "appearance"), ("Front plane", "plane"), ("Top plane", "plane"), ("Right plane", "plane"), ("Plane ", "plane"), ("Axis ", "constraint"), ("Point ", "constraint"), ("Origin", "constraint"),  # fixed rows
              ("Parameters", "params"), ("Extrude", "extrude"), ("Cut", "cut"), ("Holes", "hole"), ("Hole", "hole"), ("Sketch", "sketch"), ("Assembly", "component"), ("Mate", "mate"), ("PCB", "pcb"), ("Chassis", "component"))  # more rows
STANDARD_VIEWS = {"Front": (0.0, 0.0), "Back": (180.0, 0.0), "Top": (0.0, 89.0), "Bottom": (0.0, -89.0), "Right": (-90.0, 0.0), "Left": (90.0, 0.0), "Isometric": (-45.0, 35.26), "Trimetric": (-30.0, 22.0)}  # yaw, pitch per view

# Ribbon: tab -> list of (label, icon kind, method name or None when planned, roadmap note)
RIBBON = {  # command tabs in the familiar order
    "Features": [("Extrude", "extrude", "extrude_sketch", ""), ("Revolve", "revolve", "feat_revolve", ""), ("Sweep", "sweep", "feat_sweep", ""), ("Loft", "loft", "feat_loft", ""),  # add material
                 ("Extruded cut", "cut", "feat_cut", ""), ("Hole", "hole", "feat_hole", ""), ("Revolved cut", "revolve", "feat_revolved_cut", ""),  # remove material
                 ("Fillet", "fillet", "feat_fillet", ""), ("Chamfer", "chamfer", "feat_chamfer", ""), ("Linear pattern", "pattern", "feat_linear_pattern", ""), ("Circular pattern", "cpattern", "feat_circular_pattern", ""),  # finishing
                 ("Rib", "rib", "feat_rib", ""), ("Draft", "draft", "feat_draft", ""), ("Shell", "shell", "feat_shell", ""), ("Mirror", "mirror", "feat_mirror", ""),  # more
                 ("Reference plane", "plane", "ref_plane_tool", ""), ("Reference axis", "constraint", "ref_axis_tool", ""), ("Reference point", "constraint", "ref_point_tool", ""), ("Chassis parameters", "params", "show_parameters", ""), ("Rebuild", "rebuild", "rebuild", ""), ("Appearance", "appearance", "appearance_tool", "")],  # working tools
    "Sketch": [("Sketch", "sketch", "sketch_new", ""), ("Sketch on plane", "sketch", "sketch_on_plane", ""), ("Line", "line", "tool_line", ""), ("Rectangle", "rect", "tool_rect", ""), ("Circle", "circle", "tool_circle", ""),  # draw (working)
               ("Arc", "arc", "tool_arc", ""), ("3-point arc", "arc", "tool_arc3", ""), ("Spline", "spline", "tool_spline", ""),  # arcs and fit-point spline
               ("Smart dimension", "dimension", "focus_dimension", ""), ("Exit sketch", "sketch", "exit_sketch", ""),  # size and finish (working)
               ("Relations", "constraint", "tool_relation", ""),  # horizontal, vertical, coincident, equal, parallel, perpendicular, tangent, fixed
               ("Trim", "trim", "tool_trim", ""), ("Extend", "trim", "tool_extend", ""), ("Offset", "offset", "tool_offset", ""), ("Mirror entities", "mirror", "tool_mirror", "")],  # editing tools
    "Assembly": [("Insert component", "component", "insert_component", ""), ("Mate", "mate", "mate_tool", ""), ("Interference", "interference", "interference_tool", ""),  # assembly tools
                 ("Place PCB", "pcb", "place_board", ""), ("Check PCB holes", "check", "check_sync", ""), ("Exploded view", "exploded", "open_drawings", ""), ("Explode editor", "exploded", None, "Step-by-step explode"), ("Fasteners", "library", "insert_fastener", ""), ("Motion study", "robot", None, "Timeline")],  # working
    "Evaluate": [("Mass properties", "mass", "show_parameters", ""), ("Measure", "measure", "measure_tool", ""), ("Interference", "interference", "interference_tool", ""), ("Curvature", "stress", None, "Curvature display"),  # inspect
                 ("Section view", "section", "section_view", ""), ("Version history", "rebuild", "version_history_tool", ""), ("Export STEP and STL", "export", "export_files", "")],  # outputs
    "Drawing": [("Make drawing", "drawing", "open_drawings", ""), ("Standard 3 views", "views", "open_drawings", ""), ("Section (drawing)", "detail", "drawing_section_tool", ""), ("Detail view", "detail", "drawing_detail_tool", ""),  # views
                ("Auto dimensions", "dimension", "drawing_dimension_tool", ""), ("GD&T", "annotation", "drawing_gdt_tool", ""), ("Balloons", "exploded", "open_drawings", ""), ("BOM table", "params", "open_bom", ""),  # annotation
                ("Title block", "drawing", "open_drawings", ""), ("Sheet format", "drawing", "drawing_ansi_tool", "")],  # sheets
    "Sheet metal": [("Base flange", "extrude", "sm_base_flange", ""), ("Edge flange", "plane", "sm_edge_flange", ""), ("Hem", "fillet", "sm_hem", ""), ("Jog", "chamfer", None, "Two opposite bends that offset a flange"), ("Sketched bend", "sketch", None, "Bend along a sketched line"), ("Flatten", "plane", "sm_flatten", "Flat pattern and DXF"), ("Corner relief", "cut", "sm_corner_relief", "")],  # sheet metal
    "Weldments": [("Structural member", "pattern", None, "Frame profiles"), ("Trim/extend", "trim", None, ""), ("End cap", "rect", None, ""), ("Gusset", "rib", None, ""), ("Fillet bead", "fillet", None, ""), ("Cut list", "params", None, "")],  # frames
    "Surfaces": [("Extruded surface", "extrude", None, ""), ("Revolved surface", "revolve", None, ""), ("Lofted surface", "loft", None, ""), ("Boundary surface", "sweep", None, ""), ("Offset surface", "offset", None, ""), ("Knit", "mate", None, ""), ("Thicken", "shell", None, "")],  # surfaces
    "Mold tools": [("Draft analysis", "draft", None, ""), ("Parting line", "line", None, ""), ("Shut-off surfaces", "plane", None, ""), ("Parting surface", "plane", None, ""), ("Tooling split", "cut", None, ""), ("Scale", "dimension", None, "")],  # molds
    "Direct editing": [("Move face", "extrude", None, ""), ("Delete face", "cut", None, ""), ("Replace face", "plane", None, ""), ("Split", "section", None, ""), ("Combine", "mate", None, "")],  # direct edits
    "Axiom links": [("Mass to robot (URDF)", "robot", "send_to_robot_and_open", ""), ("Send to Analysis", "stress", "open_analysis", ""), ("Send to Documents", "drawing", "open_drawings", ""), ("PCB enclosure fit", "pcb", "check_sync", ""), ("Open PCB", "pcb", "open_pcb", "")],  # links to other workspaces
}  # end of ribbon

# Where a thin separator goes before the tool at this index, so related tools sit in groups as in the familiar ribbon
RIBBON_GROUPS = {"Features": (4, 7, 11, 15, 18), "Sketch": (2, 8, 10), "Assembly": (3, 6, 8), "Evaluate": (3, 4), "Drawing": (2, 4, 6, 8), "Axiom links": (2, 4)}  # tab -> indexes

RIBBON_STYLE = ("#CadRibbon{background:#F3F4F6;border-bottom:1px solid #C5CAD3;} #CadRibbon QToolButton{border:1px solid transparent;border-radius:2px;padding:2px 3px;font-size:11px;color:#1F2937;background:transparent;}"  # light ribbon, dark text
                " #CadRibbon QToolButton:hover:enabled{background:#DCE8FA;border:1px solid #9DBCE8;} #CadRibbon QToolButton:pressed{background:#C4D7F4;} #CadRibbon QToolButton:disabled{color:#8B929C;}"  # hover and pressed
                " #CadRibbon QFrame#RibbonSep{background:#C5CAD3;max-width:1px;min-width:1px;margin:4px 3px;} #CadRibbon QTabBar::tab{background:#E4E7EC;color:#374151;padding:3px 12px;border:1px solid #C5CAD3;border-bottom:none;margin-right:1px;}"  # separators and tabs
                " #CadRibbon QTabBar::tab:selected{background:#FFFFFF;color:#111827;border-top:2px solid #2F6FDE;} #CadRibbon QTabBar::tab:hover:!selected{background:#EEF2F9;} #CadRibbon QLineEdit{background:#FFFFFF;color:#111827;border:1px solid #C5CAD3;border-radius:2px;padding:2px 6px;}")  # selected tab and search box


class RibbonScroll(QScrollArea):  # one ribbon row that scrolls sideways instead of squeezing its buttons when the window is narrow
    def __init__(self, page: QWidget) -> None:  # wrap a row of buttons
        super().__init__()  # Qt setup
        self.setWidget(page)  # the row
        self.setWidgetResizable(True)  # row fills the width when there is room
        self.setFrameShape(QFrame.NoFrame)  # looks like part of the ribbon
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # one row high
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)  # bar only when the row is wider than the window
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)  # as high as the row and no higher (a scroll area normally grabs all spare height)
        self.setStyleSheet("QScrollArea{background:transparent;} QScrollArea > QWidget > QWidget{background:transparent;}")  # same colour as the ribbon

    def sizeHint(self) -> QSize:  # as high as the row (plus the bar when shown)
        bar = self.horizontalScrollBar().height() if self.horizontalScrollBar().isVisible() else 0  # bar height
        return QSize(self.widget().sizeHint().width(), self.widget().sizeHint().height() + bar)  # row size

    def minimumSizeHint(self) -> QSize:  # never force the window wider than the screen allows
        return QSize(100, self.sizeHint().height())  # narrow is fine, the row scrolls

    def wheelEvent(self, event) -> None:  # mouse wheel scrolls the row sideways
        bar = self.horizontalScrollBar()  # the bar
        bar.setValue(bar.value() - event.angleDelta().y() - event.angleDelta().x())  # move

    def resizeEvent(self, event) -> None:  # keep the height right when the bar appears or goes
        super().resizeEvent(event)  # normal
        self.updateGeometry()  # re-ask the layout


class Workspace(RefPlanesMixin, SketchToolsMixin, PickMixin, HistoryMixin, ConfigurationsMixin, PropertiesMixin, CameraUiMixin, DrawingMixin, SheetMetalMixin, AppearanceMixin, AssemblyMixin, WorkspaceWidget):  # Mechanical CAD
    """Parametric chassis for RB-1, board placed from the PCB, mass properties feed the robot model. Laid out like the familiar parametric CAD tool."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.params = self._load_params()  # chassis parameters
        self.result: cad.CadResult | None = None  # last build
        self.board_offset_z = 0.0  # where the PCB sits
        self.tool_buttons: dict[str, QToolButton] = {}  # ribbon buttons by label; the working one wins when a label repeats
        self.all_tool_buttons: list[tuple[str, QToolButton]] = []  # every ribbon button in order (plugins enable planned ones)
        self.layout().insertWidget(0, self._build_ribbon())  # command ribbon across the top
        self._base_tree, self._base_inspector = self.tree, self.inspector  # the skeleton's own panels
        self._base_tree.hide()  # replaced by the feature tree panel
        self._base_inspector.hide()  # replaced by the task pane
        self.splitter.insertWidget(0, self._build_left())  # feature tree panel on the left
        self.splitter.addWidget(self._build_right())  # task pane strip on the right
        self.canvas_layout.setContentsMargins(0, 0, 0, 0)  # viewport fills the centre
        self.canvas_layout.setSpacing(0)  # no gaps
        self.canvas_layout.addWidget(self._build_view_toolbar())  # view toolbar over the model
        self.view = MeshView()  # viewport
        self.view.light_style = True  # soft grey background with a ground shadow
        self.view.show_triad = True  # axes in the corner
        self.view.show_cube = True  # clickable view cube in the top-right corner
        self.view.show_edges = True  # dark lines on sharp edges, as CAD tools draw them
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)  # right-click menu
        self.view.customContextMenuRequested.connect(self._view_menu)  # shortcut menu
        self._install_gesture_wheel()  # right-drag radial menu
        self.view.set_view("Trimetric", *STANDARD_VIEWS["Trimetric"])  # familiar starting view
        self.sketch_view = SketchView()  # 2D sketch canvas
        self.sketch_view.changed.connect(self._sketch_changed)  # keep tree and file up to date
        self.sketch_view.selection_changed.connect(self._sketch_selected)  # fill the dimension field
        self.sketch_view.message.connect(self._sketch_message)  # hints and errors from the sketch tools
        self.view_stack = QStackedWidget()  # 3D view or sketch
        self.view_stack.addWidget(self.view)  # page 0: 3D
        self.view_stack.addWidget(self.sketch_view)  # page 1: sketch
        self.canvas_layout.addWidget(self.view_stack, 1)  # fill
        self.sketches, self.extrudes = sk.load_sketches(self._sketch_file())  # saved sketches and extrudes
        self.features = ftr.load_features(self._part_file())  # saved feature history
        self._init_refs()  # saved reference planes, axes and points
        self._init_appearance()  # saved colours
        self._init_properties()  # saved custom properties
        self._init_configurations()  # saved variants
        self._init_assembly()  # saved components and mates
        self._init_sheetmetal()  # saved sheet metal part
        self._init_picking_ui()  # click-to-select faces and edges, hidden bodies
        self.interference_result: list = []  # last interference check
        self.last_clearance = None  # last distance measurement
        self.part_shape = None  # result of the feature history
        self.rollback: int | None = None  # rollback bar: build only features up to this index (None = all)
        self.section: tuple[str, float, str] | None = None  # section view: (axis, position, side kept)
        if self.features and self._ocp_ok():  # rebuild the saved part
            self._rebuild_part(quiet=True)  # shape
        self.canvas_layout.addWidget(self._build_bottom())  # Model / Motion study tabs and status bar
        self.splitter.setSizes([260, 0, 940, 0, 350])  # starting widths (hidden skeleton panels get none)
        self._refresh_tree()  # planes and origin even before a build
        if self.part_shape is not None:  # saved part
            self._after_part_change('Loaded')  # draw it
        elif self.sm_shape is not None:  # saved sheet metal part only
            self._redraw()  # draw it

    # ---- layout pieces -------------------------------------------------------------------
    def _build_ribbon(self) -> QWidget:  # command ribbon: big buttons, tabs underneath
        box = QFrame()  # ribbon frame
        box.setObjectName("CadRibbon")  # style hook
        box.setStyleSheet(RIBBON_STYLE)  # light ribbon like the familiar tool
        box.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)  # no taller than its buttons (the viewport gets the spare height)
        self.ribbon_tabs_widget = box  # for tests
        col = QVBoxLayout(box)  # buttons over tabs
        col.setContentsMargins(4, 2, 4, 0)  # tight
        col.setSpacing(0)  # tight
        self.ribbon_pages = QStackedWidget()  # one row of buttons per tab
        self.ribbon_tabs = QTabBar()  # tabs under the buttons, as in the familiar tool
        self.ribbon_tabs.setShape(QTabBar.RoundedSouth)  # tabs hang under the buttons
        self.ribbon_tabs.setDrawBase(False)  # no extra line
        self.ribbon_tabs.setExpanding(False)  # tabs only as wide as their names
        for tab, tools in RIBBON.items():  # each tab
            page = QWidget()  # its row
            row = QHBoxLayout(page)  # buttons side by side
            row.setContentsMargins(0, 0, 0, 0)  # tight
            row.setSpacing(2)  # tight
            for n, (label, kind, method, note) in enumerate(tools):  # each tool
                if n in RIBBON_GROUPS.get(tab, ()):  # a new group starts here
                    sep = QFrame()  # thin line
                    sep.setObjectName("RibbonSep")  # style hook
                    sep.setFrameShape(QFrame.VLine)  # vertical
                    row.addWidget(sep)  # between groups
                row.addWidget(self._tool_button(label, kind, method, note))  # big button
            row.addStretch(1)  # push left
            self.ribbon_pages.addWidget(RibbonScroll(page))  # add row (scrolls sideways when narrow)
            self.ribbon_tabs.addTab(tab)  # add tab
        self.ribbon_tabs.currentChanged.connect(self.ribbon_pages.setCurrentIndex)  # switch rows
        col.addWidget(self.ribbon_pages)  # buttons
        under = QHBoxLayout()  # tabs and command search on one line
        under.addWidget(self.ribbon_tabs, 1)  # tabs
        self.command_search = QLineEdit()  # search every command
        self.command_search.setPlaceholderText("Search commands")  # hint
        self.command_search.setFixedWidth(170)  # compact
        completer = QCompleter(sorted(self.tool_buttons))  # every ribbon command
        completer.setCaseSensitivity(Qt.CaseInsensitive)  # any case
        completer.setFilterMode(Qt.MatchContains)  # match anywhere
        self.command_search.setCompleter(completer)  # suggestions
        self.command_search.returnPressed.connect(lambda: self.run_command(self.command_search.text()))  # run on Enter
        under.addWidget(self.command_search)  # right side
        col.addLayout(under)  # add
        return box  # ribbon

    def _tool_button(self, label: str, kind: str, method: str | None, note: str) -> QToolButton:  # one ribbon button
        btn = QToolButton()  # button
        btn.setIcon(make_icon(kind))  # Axiom's own icon
        btn.setIconSize(QSize(30, 30))  # big icon
        btn.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)  # label under the icon
        shown = label.replace(" ", "\n", 1) if len(label) > 9 else label  # long names on two lines, never cut off
        if method:  # works today
            btn.setText(shown)  # label
            btn.setToolTip(label)  # tooltip
            btn.clicked.connect(getattr(self, method))  # run it
        else:  # not built yet: shown greyed out and tagged, never silently missing
            btn.setText(f"{shown}\nPlanned")  # tagged
            btn.setEnabled(False)  # greyed out
            btn.setToolTip(f"Planned: {note or label}. See the Roadmap pane on the right.")  # why
        old = self.tool_buttons.get(label)  # same label on another tab (Smart dimension, Section view, ...)
        if old is None or (not old.isEnabled() and btn.isEnabled()):  # keep the working copy for command search
            self.tool_buttons[label] = btn  # remember
        self.all_tool_buttons.append((label, btn))  # every button, duplicates included
        return btn  # button

    def _build_left(self) -> QWidget:  # feature tree panel with tab icons and a filter
        panel = QWidget()  # left panel
        col = QVBoxLayout(panel)  # stacked parts
        col.setContentsMargins(0, 0, 0, 0)  # tight
        col.setSpacing(2)  # tight
        tabs = QHBoxLayout()  # icon tabs
        self.left_stack = QStackedWidget()  # pages
        group = QButtonGroup(panel)  # one tab at a time
        group.setExclusive(True)  # exclusive
        self.tree = QTreeWidget()  # feature tree (replaces the base tree)
        self.tree.setHeaderHidden(True)  # no header, like the familiar tool
        self.tree.setIndentation(16)  # room for arrows
        self.tree.setIconSize(QSize(18, 18))  # small feature icons
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)  # right-click on features
        self.tree.customContextMenuRequested.connect(self._tree_menu)  # suppress, delete
        self.tree.itemDoubleClicked.connect(lambda item, _c: self.edit_feature(item.data(0, Qt.UserRole)) if item.data(0, Qt.UserRole) is not None else None)  # double-click edits a feature
        pages = [("tree", "Feature tree", self._tree_page()), ("propman", "Properties (chassis parameters and mass)", self._scrolled(self._properties_page())),  # working pages
                 ("config", "Configurations (variants of the part)", self._config_page()),  # variants
                 ("display", "Display manager (colours)", self._display_page())]  # colours
        for i, (kind, tip, page) in enumerate(pages):  # each tab
            btn = QToolButton()  # tab button
            btn.setIcon(make_icon(kind, "#4F8EF7", 24))  # icon
            btn.setIconSize(QSize(22, 22))  # size
            btn.setCheckable(True)  # tab-like
            btn.setToolTip(tip)  # what it is
            btn.setChecked(i == 0)  # first open
            btn.clicked.connect(lambda _c=False, n=i: self.left_stack.setCurrentIndex(n))  # switch page
            group.addButton(btn, i)  # exclusive
            tabs.addWidget(btn)  # add
            self.left_stack.addWidget(page)  # page
        self.left_tabs = group  # remember
        self.left_stack.addWidget(self._scrolled(self._sketch_page()))  # page 4: sketch properties (shown while sketching)
        tabs.addStretch(1)  # push left
        col.addLayout(tabs)  # tab row
        col.addWidget(self.left_stack, 1)  # pages
        return panel  # panel

    @staticmethod
    def _scrolled(page: QWidget) -> QWidget:  # a tall panel page scrolls instead of squashing its rows when the window is short
        area = QScrollArea()  # scroll area
        area.setWidget(page)  # the page
        area.setWidgetResizable(True)  # fills the width
        area.setFrameShape(QFrame.NoFrame)  # no border
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # only up and down
        return area  # wrapped

    def _tree_page(self) -> QWidget:  # filter box, tree, rollback bar
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(0, 0, 0, 0)  # tight
        self.filter = QLineEdit()  # filter box
        self.filter.setPlaceholderText("Filter the feature tree")  # hint
        self.filter.textChanged.connect(self._apply_filter)  # live filter
        col.addWidget(self.filter)  # top
        col.addWidget(self.tree, 1)  # tree
        bar = QLabel("Rollback: right-click a feature")  # rollback marker (the draggable bar is not built)
        bar.setToolTip("Right-click a feature and choose Roll back to here or Roll forward. Dragging the bar itself is planned. See the Roadmap.")  # why
        bar.setStyleSheet("border-top:3px solid #4F8EF7;color:#7E848C;font-size:11px;padding-top:2px;")  # blue bar like the familiar tool
        col.addWidget(bar)  # bottom
        return page  # page

    def _properties_page(self) -> QWidget:  # chassis parameters and mass properties
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(4, 4, 4, 4)  # small margin
        col.addWidget(QLabel("Chassis (RB-1) parameters"))  # heading
        form = QFormLayout()  # property form
        self.inputs: dict[str, QDoubleSpinBox] = {}  # number fields
        for f in fields(cad.ChassisParams):  # each parameter
            if f.name == "hole_type":  # Hole tool style
                self.hole_type = QComboBox()  # style picker
                self.hole_type.addItems(list(cad.HOLE_TYPES))  # plain, counterbore, countersink
                self.hole_type.setCurrentText(self.params.hole_type)  # current
                form.addRow("Board hole type", self.hole_type)  # row
                continue  # next
            if f.name == "material":  # text field
                self.material = QComboBox()  # material picker
                self.material.addItems(list(cad.DENSITIES))  # materials
                self.material.setCurrentText(self.params.material)  # current
                form.addRow("Material", self.material)  # row
                continue  # next
            box = QDoubleSpinBox()  # number field
            box.setRange(0.0 if f.name in cad.OPTIONAL_PARAMS else 0.1, 2000)  # mm range; optional features may be 0 (off)
            box.setDecimals(2)  # precision
            box.setSuffix(" mm")  # unit
            box.setValue(getattr(self.params, f.name))  # current
            form.addRow(f.name.replace("_", " "), box)  # row
            self.inputs[f.name] = box  # keep it
        col.addLayout(form)  # add
        ok = QPushButton("Rebuild")  # apply
        ok.setObjectName("Primary")  # main action
        ok.clicked.connect(self.rebuild)  # wire
        col.addWidget(ok)  # add
        col.addWidget(QLabel("Mass properties"))  # heading
        self.mass_label = QLabel("Rebuild to compute.")  # mass properties text
        self.mass_label.setObjectName("Mono")  # mono numbers
        self.mass_label.setWordWrap(True)  # wrap
        col.addWidget(self.mass_label)  # add
        self.part_label = QLabel("No features yet.")  # mass of the feature part
        self.part_label.setObjectName("Mono")  # mono numbers
        self.part_label.setWordWrap(True)  # wrap
        col.addWidget(self.part_label)  # add
        col.addStretch(1)  # push up
        return page  # page

    def _sketch_page(self) -> QWidget:  # properties while sketching
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(6, 6, 6, 6)  # margin
        self.sketch_title = QLabel("Sketch")  # heading
        self.sketch_title.setStyleSheet("font-weight:600;")  # bold
        col.addWidget(self.sketch_title)  # add
        self.sel_label = QLabel("Nothing selected. Pick an entity with Select, or draw one.")  # selected entity
        self.sel_label.setWordWrap(True)  # wrap
        col.addWidget(self.sel_label)  # add
        form = QFormLayout()  # sizes
        self.dim_value = QDoubleSpinBox()  # smart dimension value
        self.dim_value.setRange(0.01, 10000)  # mm
        self.dim_value.setDecimals(2)  # precision
        self.dim_value.setSuffix(" mm")  # unit
        self.dim_which = QComboBox()  # which size of a rectangle
        self.dim_which.addItems(["width", "height"])  # choices
        form.addRow("Size", self.dim_value)  # row
        form.addRow("Rectangle side", self.dim_which)  # row
        col.addLayout(form)  # add
        apply = QPushButton("Apply dimension")  # drive the size
        apply.clicked.connect(self.apply_dimension)  # wire
        col.addWidget(apply)  # add
        self.depth = QDoubleSpinBox()  # extrude depth
        self.depth.setRange(0.1, 2000)  # mm
        self.depth.setValue(10.0)  # default
        self.depth.setSuffix(" mm")  # unit
        dform = QFormLayout()  # depth row
        dform.addRow("Extrude depth", self.depth)  # row
        col.addLayout(dform)  # add
        ext = QPushButton("Extrude")  # extrude now
        ext.setObjectName("Primary")  # main action
        ext.clicked.connect(self.extrude_sketch)  # wire
        col.addWidget(ext)  # add
        done = QPushButton("Exit sketch")  # back to 3D
        done.clicked.connect(self.exit_sketch)  # wire
        col.addWidget(done)  # add
        lim = QLabel(sk.LIMITS)  # honest limits
        lim.setWordWrap(True)  # wrap
        lim.setStyleSheet("color:#7E848C;font-size:11px;")  # muted
        col.addWidget(lim)  # add
        col.addStretch(1)  # push up
        return page  # page

    def _appearances_pane(self) -> QWidget:  # task pane: colours work today, so say how to use them
        page = QWidget()  # pane
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(8, 8, 8, 8)  # margin
        info = QLabel("Colour the part, the chassis or a component. Colour only: no textures, shine or transparency yet. The Display manager tab on the left lists every colour.")  # what works
        info.setWordWrap(True)  # wrap
        col.addWidget(info)  # text
        open_btn = QPushButton("Choose colour...")  # opens the dialog
        open_btn.clicked.connect(lambda _c=False: self.appearance_tool())  # same as the ribbon button
        col.addWidget(open_btn)  # button
        col.addStretch(1)  # push up
        return page  # pane

    def _planned_page(self, text: str) -> QWidget:  # honest empty page
        label = QLabel(text)  # message
        label.setWordWrap(True)  # wrap
        label.setAlignment(Qt.AlignTop)  # top
        label.setStyleSheet("color:#7E848C;padding:8px;")  # muted
        return label  # page

    def _build_view_toolbar(self) -> QWidget:  # heads-up view toolbar at the top of the viewport
        bar = QFrame()  # strip
        bar.setStyleSheet("QFrame{background:#F3F4F6;border-bottom:1px solid #D6D9DE;} QToolButton{border:none;padding:3px;background:transparent;} QToolButton:hover:enabled{background:#E2E8F0;} QLabel{color:#4B5563;}")  # light strip over a light viewport
        row = QHBoxLayout(bar)  # buttons
        row.setContentsMargins(6, 2, 6, 2)  # tight
        row.addStretch(1)  # centre the buttons
        fit = self._view_button("fit", "Zoom to fit (F)")  # fit
        fit.clicked.connect(self._fit)  # wire
        views = self._view_button("views3d", "View orientation")  # standard views
        menu = QMenu(views)  # list of views
        for name, (yaw, pitch) in STANDARD_VIEWS.items():  # each view
            menu.addAction(name, lambda n=name, y=yaw, p=pitch: self.view.set_view(n, y, p))  # jump to it
        views.setMenu(menu)  # attach
        views.setPopupMode(QToolButton.InstantPopup)  # open on click
        style = self._view_button("style", "Display style")  # shaded or wireframe
        smenu = QMenu(style)  # styles
        for name in ("shaded", "wireframe"):  # two styles
            smenu.addAction(name.capitalize(), lambda n=name: self._set_display(n))  # switch
        style.setMenu(smenu)  # attach
        style.setPopupMode(QToolButton.InstantPopup)  # open on click
        section = self._view_button("section", "Section view (cut the part at a plane)")  # works
        section.clicked.connect(lambda _c=False: self.section_view())  # open the dialog
        hide = self._view_button("hide", "Hide and show bodies")  # works
        hmenu = QMenu(hide)  # one entry per drawn body, filled when opened
        hmenu.aboutToShow.connect(lambda m=hmenu: self._fill_hide_menu(m))  # current bodies
        hide.setMenu(hmenu)  # attach
        hide.setPopupMode(QToolButton.InstantPopup)  # open on click
        appearance = self._view_button("appearance", "Appearance (colour of the part or a component)")  # works
        appearance.clicked.connect(lambda _c=False: self.appearance_tool())  # open the dialog
        persp = self._view_button("views3d", "Perspective")  # toggle
        self._wire_perspective(persp)  # checkable
        camera = self._view_button("fit", "Camera presets")  # menu
        self._wire_camera_menu(camera)  # presets
        for w in (fit, views, style, section, hide, appearance, persp, camera):  # order
            row.addWidget(w)  # add
        row.addStretch(1)  # centre
        return bar  # strip

    def _fill_hide_menu(self, menu: QMenu) -> None:  # entries of the hide / show button
        menu.clear()  # fresh list
        keys = self.body_keys()  # drawn bodies
        for key in keys:  # each body
            hidden = key in self.hidden_bodies  # state
            menu.addAction(f"Show '{key}'" if hidden else f"Hide '{key}'", lambda k=key, h=hidden: self.show_body(k) if h else self.hide_body(k))  # toggle
        for key in sorted(self.hidden_bodies - set(keys)):  # hidden ones are not drawn, so list them from the saved set
            menu.addAction(f"Show '{key}'", lambda k=key: self.show_body(k))  # bring back
        if not keys and not self.hidden_bodies:  # nothing to hide
            menu.addAction("No bodies yet").setEnabled(False)  # say so
        else:  # something
            menu.addSeparator()  # group
            menu.addAction("Show all bodies", self.show_all_bodies)  # reset

    def _view_button(self, kind: str, tip: str) -> QToolButton:  # small toolbar button
        btn = QToolButton()  # button
        btn.setIcon(make_icon(kind, "#374151", 22))  # icon
        btn.setIconSize(QSize(20, 20))  # size
        btn.setToolTip(tip)  # what it does
        return btn  # button

    def _build_bottom(self) -> QWidget:  # Model / Motion study tabs and the status bar
        box = QWidget()  # bottom strip
        col = QVBoxLayout(box)  # two rows
        col.setContentsMargins(0, 0, 0, 0)  # tight
        col.setSpacing(0)  # tight
        tabs = QTabBar()  # model tabs
        tabs.setExpanding(False)  # tabs only as wide as their names
        tabs.addTab("Model")  # the model
        tabs.addTab("Motion study (planned)")  # not built
        tabs.setTabEnabled(1, False)  # greyed out
        tabs.setTabToolTip(1, "Motion studies are planned; robot motion runs in the Robotics workspace.")  # why
        col.addWidget(tabs)  # add
        status = QHBoxLayout()  # status bar
        status.setContentsMargins(8, 2, 8, 2)  # small margin
        self.status = QLabel(f"Engine: {cad.backend_name() or 'none found'}")  # engine line (kept for older callers)
        self.editing = QLabel("Editing part: Chassis (RB-1)")  # what is being edited
        self.pick_status = QLabel("")  # what is picked or hovered in the 3D view (area, length, type, measurements)
        units = QLabel("MMGS (mm, g, s)")  # unit system
        for w in (self.status, self.editing, self.pick_status):  # left side
            status.addWidget(w)  # add
            status.addSpacing(12)  # gap
        status.addStretch(1)  # push units right
        status.addWidget(units)  # units
        col.addLayout(status)  # add
        return box  # strip

    def _build_right(self) -> QWidget:  # task pane: icon strip plus the Roadmap
        panel = QWidget()  # right panel
        row = QHBoxLayout(panel)  # pane | strip
        row.setContentsMargins(0, 0, 0, 0)  # tight
        row.setSpacing(0)  # tight
        pane = QWidget()  # roadmap pane
        col = QVBoxLayout(pane)  # stacked
        col.setContentsMargins(6, 6, 6, 6)  # margin
        done = sum(i.status == rm.DONE for i in rm.ROADMAP)  # counts
        part = sum(i.status == rm.PARTIAL for i in rm.ROADMAP)  # counts
        plan = len(rm.ROADMAP) - done - part  # counts
        title = QLabel(f"Roadmap: {done} work, {part} partly, {plan} planned")  # heading with counts
        title.setStyleSheet("font-weight:600;")  # bold
        title.setWordWrap(True)  # wrap
        col.addWidget(title)  # add
        self.roadmap = QTreeWidget()  # grouped list
        self.roadmap.setHeaderLabels(["Capability", "State"])  # columns
        head = self.roadmap.header()  # column header
        head.setStretchLastSection(False)  # control both columns
        head.setSectionResizeMode(0, QHeaderView.Stretch)  # names take the spare room
        head.setSectionResizeMode(1, QHeaderView.ResizeToContents)  # state always fully visible
        self.roadmap.setWordWrap(True)  # wrap long names
        self.roadmap.setTextElideMode(Qt.ElideNone)  # wrap instead of cutting names with "..."
        self.roadmap.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # names wrap, no sideways bar
        self.roadmap.setUniformRowHeights(False)  # wrapped rows are taller
        groups: dict[str, QTreeWidgetItem] = {}  # area rows
        for item in rm.ROADMAP:  # each capability
            parent = groups.get(item.area)  # its group
            if parent is None:  # first of its area
                parent = groups[item.area] = QTreeWidgetItem(self.roadmap, [item.area, ""])  # group row
            row_item = QTreeWidgetItem(parent, [textwrap.fill(item.name, 30), rm.LABEL[item.status]])  # capability row
            row_item.setToolTip(0, item.note)  # what exactly
            row_item.setToolTip(1, item.note)  # same
            row_item.setForeground(1, QColor(STATUS_COLOUR[item.status]))  # coloured state
        self.roadmap.expandAll()  # show everything
        col.addWidget(self.roadmap, 1)  # fill
        note = QLabel("Greyed-out tools in the ribbon are planned. Hover any row for details. Full list: docs/cad_todo.md")  # pointer
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;font-size:11px;")  # muted
        col.addWidget(note)  # add
        self.task_stack = QStackedWidget()  # one page per task pane tab
        self.task_stack.addWidget(pane)  # Roadmap
        self.files_list = QTreeWidget()  # File explorer: the project's CAD files
        self.files_list.setHeaderLabels(["Project CAD files", "Size"])  # columns
        self.task_stack.addWidget(self.files_list)  # File explorer page
        planned_panes = [("library", "Design library"), ("appearance", "Appearances"), ("params", "Custom properties"), ("stress", "Simulation advisor")]  # not built yet
        for _kind, name in planned_panes:  # each planned pane
            self.task_stack.addWidget(self._properties_pane() if name == "Custom properties" else self._appearances_pane() if name == "Appearances" else self._planned_page(f"{name} is planned and not built yet. See the Roadmap."))  # real pane or honest page
        row.addWidget(self.task_stack, 1)  # pane area
        strip = QVBoxLayout()  # icon strip
        strip.setContentsMargins(2, 6, 2, 6)  # margin
        group = QButtonGroup(panel)  # one pane at a time
        tabs = [("roadmap", "Roadmap (what works and what is planned)"), ("folder", "File explorer")] + [(k, "Custom properties (part number, vendor, description, cost)" if n == "Custom properties" else "Appearances (colour of the part or a component)" if n == "Appearances" else f"{n}: planned") for k, n in planned_panes]  # strip buttons
        for i, (kind, tip) in enumerate(tabs):  # each button
            btn = QToolButton()  # strip button
            btn.setIcon(make_icon(kind, "#4F8EF7" if i in (0, 1, 3, 4) else "#8A9099", 22))  # planned ones grey
            btn.setIconSize(QSize(20, 20))  # size
            btn.setToolTip(tip)  # what it is
            btn.setCheckable(True)  # tab-like
            btn.setChecked(i == 0)  # Roadmap open
            btn.clicked.connect(lambda _c=False, n=i: self._show_task_pane(n))  # switch
            group.addButton(btn, i)  # exclusive
            strip.addWidget(btn)  # add
        strip.addStretch(1)  # push up
        row.addLayout(strip)  # strip on the far right
        return panel  # panel

    # ---- small actions -------------------------------------------------------------------
    def show_parameters(self) -> None:  # open the properties tab on the left
        self.left_tabs.button(1).setChecked(True)  # tab state
        self.left_stack.setCurrentIndex(1)  # page

    # ---- sketching ------------------------------------------------------------------------
    def _sketch_file(self):  # where sketches are saved
        return self.ctx.project.path("cad/sketches.json")  # path

    def _save_sketches(self) -> None:  # write sketches and extrudes
        sk.save_sketches(self._sketch_file(), self.sketches, self.extrudes)  # save
        self.ctx.project.dirty = True  # unsaved change

    def sketch_new(self) -> None:  # start a sketch on the Top plane
        self._start_sketch(rg.STANDARD["Top plane"])  # default plane

    def _start_sketch(self, plane) -> None:  # start a sketch on any default or user plane
        sketch = sk.Sketch(name=f"Sketch {len(self.sketches) + 1}")  # new sketch
        sketch.place_on(plane)  # its plane
        self.sketches.append(sketch)  # keep it
        self.sketch_view.sketch = sketch  # edit it
        self.sketch_view.selected = None  # nothing picked
        self.sketch_view.set_tool("rect")  # start with a rectangle, the most used tool
        self.view_stack.setCurrentIndex(1)  # show the sketch
        self.left_stack.setCurrentIndex(4)  # sketch properties
        self.sketch_title.setText(f"{sketch.name} on {sketch.plane}")  # heading
        self.editing.setText(f"Editing {sketch.name}")  # status bar
        self.ribbon_tabs.setCurrentIndex(list(RIBBON).index("Sketch"))  # Sketch tab
        self._refresh_tree()  # tree
        self.ctx.log(f"{sketch.name} started on the {sketch.plane}.")  # console

    def _ensure_sketch(self) -> None:  # tools need an open sketch
        if self.view_stack.currentIndex() != 1:  # not sketching
            self.sketch_new()  # start one

    def tool_line(self) -> None:  # Line tool
        self._ensure_sketch()  # sketch open
        self.sketch_view.set_tool("line")  # tool

    def tool_rect(self) -> None:  # Rectangle tool
        self._ensure_sketch()  # sketch open
        self.sketch_view.set_tool("rect")  # tool

    def tool_circle(self) -> None:  # Circle tool
        self._ensure_sketch()  # sketch open
        self.sketch_view.set_tool("circle")  # tool

    def focus_dimension(self) -> None:  # Smart dimension: pick, then type the size
        self._ensure_sketch()  # sketch open
        self.sketch_view.set_tool("select")  # pick entities
        self.left_stack.setCurrentIndex(4)  # sketch properties
        self.dim_value.setFocus()  # type here

    def apply_dimension(self) -> None:  # drive the selected entity's size
        ent = self.sketch_view.selected  # picked entity
        if not ent:  # nothing
            self.ctx.report("Warning", "Select a sketch entity first", "cad")  # explain
            return  # stop
        if not self.apply_driving_dimension(ent, self.dim_value.value()):  # lines, circles and arcs become driving dimensions
            self.sketch_view.sketch.set_size(ent, self.dim_value.value(), self.dim_which.currentText())  # rectangles are resized directly
        self.sketch_view.update()  # repaint
        self._sketch_changed()  # save and refresh
        self._sketch_selected()  # new label

    def _sketch_selected(self) -> None:  # show the picked entity and its size
        ent = self.sketch_view.selected  # picked entity
        if not ent:  # nothing
            self.sel_label.setText("Nothing selected.")  # say so
            return  # done
        self.sel_label.setText(ent.label())  # describe it
        size = ent.length() if ent.kind == "line" else abs(ent.c) if ent.kind in ("rect", "arc") else 2 * ent.c if ent.kind == "circle" else 0.0  # current size (arc: radius)
        self.dim_value.setValue(size)  # ready to edit

    def _sketch_changed(self) -> None:  # an entity was added, removed or resized
        self._save_sketches()  # save
        self._sketch_edited()  # features that use this sketch follow it
        self._refresh_tree()  # tree

    def exit_sketch(self) -> None:  # back to the 3D view
        self.sketch_view.finish_chain()  # stop any chain
        self.view_stack.setCurrentIndex(0)  # 3D view
        self.left_tabs.button(0).setChecked(True)  # feature tree tab
        self.left_stack.setCurrentIndex(0)  # feature tree
        self.editing.setText("Editing part: Chassis (RB-1)")  # status bar

    def extrude_sketch(self) -> None:  # boss-extrude the current (or last) sketch
        sketch = self.sketch_view.sketch if self.sketch_view.sketch in self.sketches else (self.sketches[-1] if self.sketches else None)  # which sketch
        if sketch is None:  # nothing drawn
            self.ctx.report("Warning", "Draw a sketch first (Sketch tab, then Rectangle or Circle)", "cad")  # explain
            return  # stop
        depth = self.depth.value()  # depth
        if self._ocp_ok():  # exact solid with booleans
            self._extrude_as_feature(sketch, depth)  # feature history
            return  # done
        try:  # closed outline needed
            res = sk.extrude(sketch, depth)  # mesh and volume
        except ValueError as exc:  # open sketch
            self.ctx.report("Warning", f"Extrude: {exc}", "cad")  # explain
            return  # stop
        self.extrudes.append({"name": f"Extrude {len(self.extrudes) + 1}", "sketch": sketch.name, "depth": depth})  # remember the feature
        self._save_sketches()  # save
        self.exit_sketch()  # back to 3D
        self._show_extrudes()  # draw
        self._refresh_tree()  # tree
        density = cad.DENSITIES.get(self.material.currentText(), 1240.0)  # kg/m³
        self.ctx.log(f"{self.extrudes[-1]['name']}: {sketch.name}, {depth:g} mm, {res.profiles} outline(s), volume {res.volume_mm3 / 1000:.2f} cm³, mass {res.volume_mm3 * 1e-9 * density * 1000:.1f} g ({self.material.currentText()}). {res.limits}")  # result with limits

    def _show_extrudes(self) -> None:  # draw every extruded body next to the chassis
        by_name = {s.name: s for s in self.sketches}  # sketches by name
        shift = (self.params.length / 2 + 40.0) if self.result else 0.0  # beside the chassis, not inside it
        for ex in self.extrudes:  # each extrude
            sketch = by_name.get(ex["sketch"])  # its sketch
            if sketch is None:  # sketch gone
                continue  # skip
            try:  # sketch may have been opened since
                res = sk.extrude(sketch, ex["depth"])  # mesh
            except ValueError:  # no longer closed
                continue  # skip
            self.view.add_body(res.triangles, "#9AA4B1", (shift, 0.0, 0.0))  # grey body

    # ---- feature-based part (OpenCASCADE) ------------------------------------------------
    FEATURE_NAMES = {"extrude": "Extrude", "cut": "Cut", "revolve": "Revolve", "revolved_cut": "Revolved cut", "hole": "Hole", "fillet": "Fillet", "chamfer": "Chamfer",  # tree names
                     "linear_pattern": "Linear pattern", "circular_pattern": "Circular pattern", "mirror": "Mirror", "shell": "Shell", "loft": "Loft", "sweep": "Sweep", "rib": "Rib", "draft": "Draft"}  # more names
    ADDERS = ("extrude", "revolve", "hole", "loft", "sweep", "rib")  # feature kinds a pattern or mirror can repeat

    def _part_file(self):  # where the feature history is saved
        return self.ctx.project.path("cad/part.json")  # path

    @staticmethod
    def _ocp_ok() -> bool:  # the feature engine needs the OpenCASCADE wheel
        try:  # installed?
            import OCP  # noqa: F401  OpenCASCADE bindings
        except ImportError:  # missing
            return False  # no
        return True  # yes

    def _new_feature_name(self, tool: str) -> str:  # "Hole 1", "Hole 2", ...
        base, used = self.FEATURE_NAMES[tool], {f.name for f in self.features}  # taken names
        n = 1  # counter
        while f"{base} {n}" in used:  # taken
            n += 1  # next
        return f"{base} {n}"  # free name

    def _ask_params(self, tool: str) -> dict | None:  # show the tool's dialog (tests replace this); None = cancelled
        dlg = fui.FeatureDialog(tool, [s.name for s in self.sketches], [f.name for f in self.features if f.kind in self.ADDERS], self, picks=self.pick_counts())  # form
        return dlg.values() if dlg.exec() else None  # values or cancel

    def _start_feature(self, tool: str) -> bool:  # ribbon button: ask, then add the feature
        if not self._ocp_ok():  # kernel missing
            self.ctx.report("Warning", "Feature tools need the OpenCASCADE kernel (pip install cadquery-ocp); the installer includes it.", "cad")  # explain
            return False  # stop
        if fui.SPECS[tool][2][0].choices == ("@sketch",) and not self.sketches:  # needs a sketch
            self.ctx.report("Warning", f"{fui.SPECS[tool][0]}: draw a closed sketch first (Sketch tab, then Rectangle or Circle).", "cad")  # explain
            return False  # stop
        if fui.SPECS[tool][2][1:2] and fui.SPECS[tool][2][1].choices == ("@sketch",) and len(self.sketches) < 2:  # loft and sweep need two sketches
            self.ctx.report("Warning", f"{fui.SPECS[tool][0]}: draw two sketches first (for example the profile and the path).", "cad")  # explain
            return False  # stop
        if tool in ("fillet", "chamfer", "hole", "shell", "draft") and not self.features:  # needs a body
            self.ctx.report("Warning", f"{fui.SPECS[tool][0]}: build a body first (sketch, then Extrude).", "cad")  # explain
            return False  # stop
        if tool in ("linear_pattern", "circular_pattern", "mirror") and not any(f.kind in self.ADDERS for f in self.features):  # nothing to repeat
            self.ctx.report("Warning", f"{fui.SPECS[tool][0]}: add a feature to repeat first.", "cad")  # explain
            return False  # stop
        values = self._ask_params(tool)  # dialog
        return bool(values) and self.add_feature(tool, values)  # add it

    def feat_extrude(self) -> bool: return self._start_feature("extrude")  # ribbon: Extrude
    def feat_cut(self) -> bool: return self._start_feature("cut")  # ribbon: Extruded cut
    def feat_revolve(self) -> bool: return self._start_feature("revolve")  # ribbon: Revolve
    def feat_revolved_cut(self) -> bool: return self._start_feature("revolved_cut")  # ribbon: Revolved cut
    def feat_hole(self) -> bool: return self._start_feature("hole")  # ribbon: Hole
    def feat_fillet(self) -> bool: return self._start_feature("fillet")  # ribbon: Fillet
    def feat_chamfer(self) -> bool: return self._start_feature("chamfer")  # ribbon: Chamfer
    def feat_linear_pattern(self) -> bool: return self._start_feature("linear_pattern")  # ribbon: Linear pattern
    def feat_circular_pattern(self) -> bool: return self._start_feature("circular_pattern")  # ribbon: Circular pattern
    def feat_mirror(self) -> bool: return self._start_feature("mirror")  # ribbon: Mirror
    def feat_shell(self) -> bool: return self._start_feature("shell")  # ribbon: Shell
    def feat_loft(self) -> bool: return self._start_feature("loft")  # ribbon: Loft
    def feat_sweep(self) -> bool: return self._start_feature("sweep")  # ribbon: Sweep
    def feat_rib(self) -> bool: return self._start_feature("rib")  # ribbon: Rib
    def feat_draft(self) -> bool: return self._start_feature("draft")  # ribbon: Draft

    def add_feature(self, tool: str, values: dict) -> bool:  # add one feature to the history and rebuild; False when it does not build
        kind, params = fui.make_params(tool, values)  # feature kind and parameters
        if not self._freeze_sketches(params):  # the dialog gives sketch names; the feature stores the sketches themselves so they survive later edits
            return False  # a sketch is missing
        if not self._attach_picks(tool, params):  # 'picked' uses the faces and edges selected in the 3D view
            return False  # nothing selected
        if self.rollback is not None:  # new features go at the end
            self.ctx.report("Warning", "Roll forward first (right-click a feature, Roll forward): new features are added at the end of the history.", "cad")  # explain
            return False  # stop
        feature = ftr.Feature(kind, self._new_feature_name(tool), params)  # new step
        self._sync_sketches()  # other features see current sketches
        try:  # build before keeping it
            shape = ftr.build(self.features + [feature])  # whole history
        except ftr.FeatureError as exc:  # does not build
            self.ctx.report("Error", f"CAD: {exc}", "cad")  # Problems tab
            return False  # history unchanged
        self.features.append(feature)  # keep it
        self.part_shape = shape  # result
        self._after_part_change(feature.name)  # save and redraw
        return True  # done

    def section_view(self) -> bool:  # ribbon Evaluate > Section view
        if self.part_shape is None:  # needs a feature part
            self.ctx.report("Warning", "Section view: build a part first (sketch, then Extrude).", "cad")  # explain
            return False  # stop
        x0, y0, z0, x1, y1, z1 = ftr.bbox(self.part_shape)  # extent
        dlg = fui.SectionDialog({"x": (x0, x1), "y": (y0, y1), "z": (z0, z1)}, self)  # form
        return dlg.exec() and self.set_section(*dlg.values())  # apply

    def set_section(self, axis: str, at: float, keep: str) -> bool:  # cut the displayed part at a plane (display only; the part and STEP stay whole)
        if self.part_shape is None:  # nothing to cut
            return False  # stop
        try:  # check before keeping it
            ftr.section(self.part_shape, axis, at, keep)  # trial cut
        except ftr.FeatureError as exc:  # plane misses or nothing left
            self.ctx.report("Error", f"CAD: Section view: {exc}", "cad")  # Problems tab
            return False  # refused
        self.section = (axis, at, keep)  # remember
        self._redraw()  # show it
        self.ctx.log(f"Section view: {axis} = {at:g} mm, keeping the {keep} side. Display only: the part, STEP and mass are whole.")  # console
        return True  # done

    def clear_section(self) -> None:  # back to the whole part
        self.section = None  # off
        self._redraw()  # show it

    def set_suppressed(self, index: int, suppressed: bool) -> bool:  # turn a feature off or on and rebuild
        old = self.features[index].suppressed  # remember
        self.features[index].suppressed = suppressed  # change
        if not self._rebuild_part():  # does not build without/with it
            self.features[index].suppressed = old  # put it back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        self._after_part_change(self.features[index].name)  # save and redraw
        return True  # done

    def delete_feature(self, index: int) -> bool:  # remove a feature and rebuild
        gone = self.features.pop(index)  # take it out
        self.rollback = None  # indexes changed: roll forward
        if self.features and not self._rebuild_part():  # later features need it
            self.features.insert(index, gone)  # put it back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        if not self.features:  # empty part
            self.part_shape = None  # nothing to show
        self._after_part_change(gone.name)  # save and redraw
        return True  # done

    def _effective(self) -> list:  # the features that are built: all of them, or up to the rollback bar
        base = self.features if self.rollback is None else self.features[:self.rollback + 1]  # up to the rollback bar
        return cfgs.apply(base, self.active_config())  # as seen by the active configuration

    def _freeze_sketches(self, params: dict) -> bool:  # replace sketch names in a dialog result by copies of the sketches (keeping the names); False if one is missing
        for key in ("sketch", "sketch_b"):  # profile, and path or second profile
            if key not in params:  # not used by this tool
                continue  # next
            sketch = next((s for s in self.sketches if s.name == params[key]), None)  # find it
            if sketch is None:  # gone
                self.ctx.report("Warning", f"Sketch '{params[key]}' not found", "cad")  # explain
                return False  # stop
            params[key], params[key + "_name"] = sketch.to_dict(), sketch.name  # frozen copy and name
        return True  # all found

    def _sync_sketches(self) -> None:  # features follow their sketch: a changed dimension changes the part
        by_name = {s.name: s for s in self.sketches}  # current sketches
        for f in self.features:  # each feature
            for key in ("sketch", "sketch_b"):  # both sketches a feature can use
                name = f.p.get(key + "_name")  # which sketch it uses
                if name in by_name:  # still exists
                    f.p[key] = by_name[name].to_dict()  # current copy

    def sketch_users(self, sketch_name: str) -> list[str]:  # features that use a sketch
        return [f.name for f in self.features if sketch_name in (f.p.get("sketch_name"), f.p.get("sketch_b_name"))]  # names

    def edit_feature(self, index: int) -> bool:  # change a feature's numbers (double-click in the tree)
        f = self.features[index]  # feature
        tool = fui.tool_of(f.kind, f.p)  # its ribbon tool
        dlg = fui.FeatureDialog(tool, [s.name for s in self.sketches], [g.name for g in self.features[:index] if g.kind in self.ADDERS], self, fui.initial_values(tool, f.p), picks=self.pick_counts())  # form with stored values
        return dlg.exec() and self.update_feature(index, dlg.values())  # apply

    def update_feature(self, index: int, values: dict) -> bool:  # replace a feature's parameters and rebuild; refused (and undone) if it does not build
        f = self.features[index]  # feature
        tool = fui.tool_of(f.kind, f.p)  # its tool
        _kind, params = fui.make_params(tool, values)  # new parameters
        if not self._freeze_sketches(params):  # names -> stored sketches
            return False  # a sketch is missing
        if not self._attach_picks(tool, params, f.p):  # keep or replace picked descriptors
            return False  # nothing to use
        old = f.p  # keep for undo
        f.p = params  # try
        if not self._rebuild_part():  # does not build
            f.p = old  # put it back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        self._after_part_change(f.name)  # save and redraw
        return True  # done

    def set_rollback(self, index: int | None) -> None:  # move the rollback bar: build only up to this feature, or None for all
        self.rollback = index  # remember
        self._rebuild_part(quiet=True)  # shape up to the bar
        self._after_part_change("Rollback" if index is not None else "Roll forward")  # redraw

    def _sketch_edited(self) -> None:  # a sketch used by features changed: rebuild the part from it
        current = self.sketch_view.sketch  # sketch being edited
        if current is None or not self.sketch_users(current.name):  # nobody uses it
            return  # nothing to update
        self._sync_sketches()  # fresh copies
        before = self.part_shape  # keep in case the edit breaks a feature
        if self._rebuild_part(quiet=True):  # still builds
            self._after_part_change(f"Sketch '{current.name}' changed")  # redraw
        else:  # open outline or similar
            self.part_shape = before  # keep the last good shape
            self.ctx.report("Warning", f"Sketch '{current.name}' no longer builds {', '.join(self.sketch_users(current.name))} (close the outline). The part shows the last good shape.", "cad")  # explain

    def _rebuild_part(self, quiet: bool = False) -> bool:  # rebuild the shape from the history
        self._sync_sketches()  # features follow their sketches
        if not self._effective():  # nothing
            self.part_shape = None  # empty
            return True  # fine
        try:  # build
            self.part_shape = ftr.build(self._effective())  # shape
        except ftr.FeatureError as exc:  # failed
            if not quiet:  # tell the user
                self.ctx.report("Error", f"CAD: {exc}", "cad")  # Problems tab
            return False  # failed
        return True  # ok

    def _part_density(self) -> float:  # kg/m^3 of the selected material
        return cad.DENSITIES.get(self.material.currentText(), 1240.0)  # density

    def _after_part_change(self, what: str) -> None:  # save, redraw, update numbers
        ftr.save_features(self._part_file(), self.features)  # history file
        self.snapshot_part(what)  # version history
        text = "No features yet."  # label
        if self.part_shape is not None:  # a body exists
            m = ftr.mass_props(self.part_shape, self._part_density())  # volume, mass, inertia
            text = f"Part (features): volume {m.volume_mm3 / 1000:.2f} cm³, mass {m.mass_kg * 1000:.1f} g ({self.material.currentText()}), CoM {m.com_mm[0]:.1f}, {m.com_mm[1]:.1f}, {m.com_mm[2]:.1f} mm. {ftr.LIMITS}"  # numbers with limits
            out = self.ctx.project.path("cad")  # folder
            out.mkdir(parents=True, exist_ok=True)  # make it
            cad.occt_write_step(self.part_shape, out / "part.step")  # STEP for other tools
            cad.occt_write_stl(self.part_shape, out / "part.stl")  # STL for the viewport
            self.ctx.project.model.files["part_step"] = "cad/part.step"  # remember
            self.ctx.log(f"{what}: part rebuilt, {m.mass_kg * 1000:.1f} g.")  # console
        self.part_label.setText(text)  # show it
        if self.assembly.components:  # the part may be a component
            self._refresh_assembly(quiet=True)  # follow the change
        self._redraw()  # picture
        self._push_refs_to_view()  # planes scale with the part
        self._refresh_tree()  # tree
        self.ctx.project.dirty = True  # unsaved change

    def _redraw(self) -> None:  # draw the chassis (when built), the board, legacy extrudes and the feature part
        self.view.clear()  # new picture
        self._topos.clear()  # pick numbering is rebuilt below
        if self._draw_assembly():  # an assembly replaces the single-part picture
            self._prune_picks()  # picks on bodies that are gone
            return  # drawn
        if self.result is not None:  # chassis built
            self.view.add_body(cad.read_stl(self.result.stl), self.colour_of("chassis", "#F5A524"), key="chassis")  # chassis in the CAD hue or its own colour
            self.place_board(quiet=True)  # keep the board on top
        self._show_extrudes()  # bodies made by the older mesh extrude
        if self.part_shape is not None:  # feature part
            shift = (self.params.length / 2 + 40.0) if self.result is not None else 0.0  # beside the chassis, not inside it
            stl = self.ctx.project.path("cad/part.stl")  # whole part
            if self.section is not None:  # section view: show the cut solid instead
                try:  # the plane may have left the part after an edit
                    cad.occt_write_stl(ftr.section(self.part_shape, *self.section), self.ctx.project.path("cad/part_section.stl"))  # cut mesh
                    stl = self.ctx.project.path("cad/part_section.stl")  # show it
                except ftr.FeatureError as exc:  # no longer valid
                    self.section = None  # back to the whole part
                    self.ctx.report("Warning", f"Section view cleared: {exc}", "cad")  # explain
            if self.section is None:  # whole part: triangles know their B-rep face, polylines their edge, so it can be picked
                pm = self._tessellate_pick("part", self.part_shape)  # mesh with pick maps
                self.view.add_body(pm.triangles, self.colour_of("part", "#9AA4B1"), (shift, 0.0, 0.0), key="part", pick=pm)  # grey body unless coloured
            else:  # section: display only, not pickable
                self.view.add_body(cad.read_stl(stl), self.colour_of("part", "#9AA4B1"), (shift, 0.0, 0.0), key="part")  # grey body unless coloured
        self._draw_sheetmetal()  # sheet metal body
        self._prune_picks()  # picks on bodies that are gone

    def _extrude_as_feature(self, sketch, depth: float) -> None:  # the Extrude button of the sketch page, as a solid feature
        if self.add_feature("extrude", {"sketch": sketch.name, "depth": depth, "z0": 0.0}):  # build it
            self.exit_sketch()  # back to 3D

    @staticmethod
    def _feature_label(f) -> str:  # tree row text with the key size
        p = f.p  # parameters
        extra = {"extrude": f"{p.get('depth', 0):g} mm", "revolve": f"{p.get('angle', 360):g}°", "hole": f"Ø{p.get('d', 0):g}", "fillet": f"R{p.get('size', 0):g}",  # sizes
                 "chamfer": f"{p.get('size', 0):g} mm", "linear_pattern": f"{p.get('count', 0)} x {p.get('source', '')}", "circular_pattern": f"{p.get('count', 0)} x {p.get('source', '')}",  # patterns
                 "mirror": f"{p.get('source', '')}", "shell": f"{p.get('thickness', 0):g} mm", "loft": f"{p.get('height', 0):g} mm", "sweep": f"{p.get('sketch_b_name', '')}", "rib": f"{p.get('thickness', 0):g} x {p.get('depth', 0):g} mm", "draft": f"{p.get('angle', 0):g}°"}.get(f.kind, "")  # more
        return f"{f.name} ({extra})" + (" [suppressed]" if f.suppressed else "")  # row

    def _tree_menu(self, pos) -> None:  # right-click on a feature row: suppress, unsuppress, delete
        item = self.tree.itemAt(pos)  # row under the mouse
        if item is not None and item.data(0, ROLE_COMPONENT):  # an assembly component
            self._component_menu(item.data(0, ROLE_COMPONENT), self.tree.viewport().mapToGlobal(pos))  # its menu
            return  # done
        index = item.data(0, Qt.UserRole) if item is not None else None  # feature number
        if index is None:  # not a feature
            return  # nothing
        menu = QMenu(self.tree)  # menu
        f = self.features[index]  # feature
        menu.addAction("Unsuppress" if f.suppressed else "Suppress", lambda: self.set_suppressed(index, not f.suppressed))  # toggle
        menu.addAction("Edit feature...", lambda: self.edit_feature(index))  # change numbers
        menu.addAction("Roll back to here", lambda: self.set_rollback(index))  # rollback bar
        if self.rollback is not None:  # bar is up
            menu.addAction("Roll forward (build everything)", lambda: self.set_rollback(None))  # clear it
        menu.addAction("Delete", lambda: self.delete_feature(index))  # remove
        menu.popup(self.tree.viewport().mapToGlobal(pos))  # show it
        self._last_tree_menu = menu  # keep for tests

    def _show_task_pane(self, index: int) -> None:  # switch the right task pane
        if index == 1:  # File explorer
            self.refresh_files()  # current files
        if index == 4:  # Custom properties
            self._fill_properties_table()  # current targets
        self.task_stack.setCurrentIndex(index)  # show it

    def refresh_files(self) -> None:  # list the project's CAD files
        self.files_list.clear()  # empty
        folder = self.ctx.project.path("cad")  # cad folder
        for f in sorted(folder.glob("*")) if folder.exists() else []:  # each file
            if f.is_file():  # files only
                QTreeWidgetItem(self.files_list, [f.name, f"{f.stat().st_size / 1024:.0f} KB"])  # one row
        if not self.files_list.topLevelItemCount():  # nothing yet
            QTreeWidgetItem(self.files_list, ["No CAD files yet. Press Rebuild.", ""])  # hint

    def _view_menu(self, pos) -> None:  # right-click shortcut menu in the 3D view
        menu = QMenu(self.view)  # menu
        menu.addAction("Zoom to fit", self._fit)  # works
        views = menu.addMenu("View orientation")  # standard views
        for name, (yaw, pitch) in STANDARD_VIEWS.items():  # each view
            views.addAction(name, lambda n=name, y=yaw, p=pitch: self.view.set_view(n, y, p))  # jump
        style = menu.addMenu("Display style")  # styles
        style.addAction("Shaded", lambda: self._set_display("shaded"))  # works
        style.addAction("Wireframe", lambda: self._set_display("wireframe"))  # works
        menu.addAction("Rebuild", self.rebuild)  # works
        menu.addAction("Appearance...", self.appearance_tool)  # colours
        menu.addAction("Section view...", self.section_view)  # works for feature parts
        if self.section is not None:  # a section is showing
            menu.addAction("Clear section", self.clear_section)  # back to whole
        persp = menu.addAction("Perspective view")  # works
        persp.setCheckable(True)  # on / off
        persp.setChecked(self.view.perspective)  # current
        persp.toggled.connect(self.view.set_perspective)  # switch
        menu.addSeparator()  # planned below
        self._add_pick_menu_items(menu, pos)  # hide, show, clear selection, measure
        for name in ("Sketch on plane (Planned)", "Edit feature (Planned)"):  # not built
            menu.addAction(name).setEnabled(False)  # shown greyed out
        menu.popup(self.view.mapToGlobal(pos))  # show it
        self._last_menu = menu  # keep for tests

    def run_command(self, text: str) -> str:  # command search: run a ribbon command by name
        name = next((n for n in self.tool_buttons if n.lower() == text.strip().lower()), None) or next((n for n in self.tool_buttons if text.strip().lower() in n.lower()), None)  # exact, then partial match
        if not name:  # nothing found
            self.ctx.log(f"No CAD command called '{text}'")  # say so
            return "none"  # result
        btn = self.tool_buttons[name]  # its button
        if not btn.isEnabled():  # planned
            self.ctx.log(f"{name} is planned and not built yet. See the Roadmap pane.")  # honest answer
            return "planned"  # result
        btn.click()  # run it
        return "ran"  # result

    def send_to_robot_and_open(self) -> None:  # URDF link, then show the robot
        self.send_to_robot()  # update base_link
        self.ctx.open_in.emit("robotics")  # switch workspace

    def open_pcb(self) -> None:  # the board this chassis carries
        self.ctx.open_in.emit("pcb")  # switch workspace

    def open_drawings(self) -> None:  # drawings live in Documents and manufacturing
        self.ctx.open_in.emit("docs")  # switch workspace

    def open_analysis(self) -> None:  # stress studies live in Analysis
        self.ctx.open_in.emit("analysis")  # switch workspace

    def export_files(self) -> None:  # STEP and STL are written on every rebuild
        if not self.result:  # nothing built
            self.rebuild()  # build first
        if self.result:  # built
            self.ctx.log(f"Exported {self.result.step} and {self.result.stl}")  # where they are

    def _fit(self) -> None:  # zoom to fit
        self.view.zoom = 1.0  # fit
        self.view.pan = self.view.pan * 0  # and centred
        self.view.update()  # repaint

    def _set_display(self, mode: str) -> None:  # shaded or wireframe
        self.view.display = mode  # store
        self.view.update()  # repaint

    def _apply_filter(self, text: str) -> None:  # hide tree rows that do not match
        text = text.lower().strip()  # compare lower case
        root = self.tree.invisibleRootItem()  # top
        for i in range(root.childCount()):  # top rows
            top = root.child(i)  # one row
            kids = [top.child(k) for k in range(top.childCount())]  # its children
            for kid in kids:  # each child
                kid.setHidden(bool(text) and text not in kid.text(0).lower())  # hide non-matching
            top.setHidden(bool(text) and text not in top.text(0).lower() and all(k.isHidden() for k in kids))  # hide empty groups

    def familiar_shortcuts(self) -> dict[str, str]:  # keys like the familiar CAD tool
        return {"S": "shortcut bar", "Space": "view orientation", "Ctrl+1..8": "standard views", "F": "zoom to fit", "Enter": "repeat last command"}  # proposals

    def _params_file(self):  # where parameters are saved
        return self.ctx.project.path("cad/chassis_params.json")  # path

    def _load_params(self) -> cad.ChassisParams:  # saved or default parameters
        path = self._params_file()  # file
        if path.exists():  # saved before
            return cad.ChassisParams(**json.loads(path.read_text()))  # load
        return cad.ChassisParams()  # defaults

    def _read_inputs(self) -> cad.ChassisParams:  # parameters from the fields
        values = {name: box.value() for name, box in self.inputs.items()}  # numbers
        return cad.ChassisParams(**values, material=self.material.currentText(), hole_type=self.hole_type.currentText())  # record

    def _refresh_tree(self) -> None:  # feature tree in the familiar order: bodies, material, planes, origin, features
        self.tree.clear()  # empty
        root = QTreeWidgetItem(self.tree, ["Chassis (RB-1)"])  # the part
        built = self.result is not None  # features exist only after a build
        rows = [(f"Solid bodies ({int(built or getattr(self, 'part_shape', None) is not None)})", []), (f"Material <{self.material.currentText() if hasattr(self, 'material') else self.params.material}>", []),  # bodies and material
                ("Front plane", []), ("Top plane", []), ("Right plane", []), ("Origin", [])] + self._ref_rows()  # reference geometry
        if built:  # features of the chassis, in build order
            rows += [("Parameters (spreadsheet)", []), ("Extrude 1 (plate)", ["Sketch 1 (rectangle)"]), ("Cut 1 (wheel notch left)", ["Sketch 2"]), ("Cut 2 (wheel notch right)", ["Sketch 3"]), ("Holes 1 (board holes x4)", ["Sketch 4 (hole centres)"])]  # features
        used = {ex["sketch"] for ex in getattr(self, "extrudes", [])}  # sketches consumed by an extrude
        for ex in getattr(self, "extrudes", []):  # extrudes from your own sketches
            rows.append((f"{ex['name']} ({ex['depth']:g} mm)", [ex["sketch"]]))  # feature with its sketch
        feat_rows = [(self._feature_label(f), [n for n in (f.p.get("sketch_name"), f.p.get("sketch_b_name")) if n], i) for i, f in enumerate(getattr(self, "features", []))]  # feature history, in build order
        used |= {n for f in getattr(self, "features", []) for n in (f.p.get("sketch_name"), f.p.get("sketch_b_name")) if n}  # sketches consumed by a feature
        for sketch in getattr(self, "sketches", []):  # sketches not yet extruded
            if sketch.name not in used:  # free sketch
                rows.append((f"{sketch.name} ({len(sketch.entities)} {'entity' if len(sketch.entities) == 1 else 'entities'})", []))  # row
        for text, kids in rows:  # each row
            item = QTreeWidgetItem(root, [text])  # row
            for kid in kids:  # its sketch
                QTreeWidgetItem(item, [kid])  # child row
        self._add_assembly_rows(root)  # components and mates
        self._add_sheetmetal_rows(root)  # sheet metal part
        for text, kids, index in feat_rows:  # feature history rows (right-click: suppress, delete)
            item = QTreeWidgetItem(root, [text])  # row
            item.setData(0, Qt.UserRole, index)  # which feature
            if self.rollback is not None and index > self.rollback:  # beyond the rollback bar
                item.setForeground(0, QColor("#8A9099"))  # greyed out, not built
                item.setText(0, text + " [rolled back]")  # say so
            for kid in kids:  # its sketch
                QTreeWidgetItem(item, [kid])  # child row
        if self.ctx.project.model.files.get("kicad_pcb"):  # a board exists
            pcb = QTreeWidgetItem(self.tree, ["PCB (from Circuit and PCB)"])  # assembly member
            QTreeWidgetItem(pcb, ["Mates (planned)"])  # honest placeholder
        self._decorate_tree()  # icons like the familiar feature manager
        self._refresh_appearance_list()  # display manager follows the tree
        root.setExpanded(True)  # show the part's rows

    def _decorate_tree(self) -> None:  # an icon on every tree row: grey when suppressed or rolled back
        def walk(item) -> None:  # each row and its children
            index = item.data(0, Qt.UserRole)  # feature number (history rows only)
            text = item.text(0)  # row text
            kind = None  # icon kind
            grey = False  # suppressed or not built
            feats = getattr(self, "features", [])  # history
            if isinstance(index, int) and 0 <= index < len(feats):  # a history feature
                f = feats[index]  # it
                kind = "cut" if f.kind == "extrude" and f.p.get("mode") == "cut" else "revolve" if f.kind == "revolve" else f.kind  # tool icon
                kind = {"linear_pattern": "pattern", "circular_pattern": "cpattern"}.get(kind, kind)  # icon names
                grey = f.suppressed or text.endswith("[rolled back]")  # not part of the result
            else:  # fixed rows and user-made rows
                kind = next((k for lead, k in TREE_ICONS if text.startswith(lead)), None)  # by leading word
                if item.data(0, ROLE_COMPONENT):  # assembly component
                    kind = "component"  # box
            if kind:  # known row
                item.setIcon(0, make_icon(kind, "#9AA0A8" if grey else "#2F6FDE", 20))  # small icon
            for i in range(item.childCount()):  # children
                walk(item.child(i))  # recurse
        for i in range(self.tree.topLevelItemCount()):  # top rows
            walk(self.tree.topLevelItem(i))  # decorate

    def rebuild(self) -> None:  # rebuild the chassis from the parameters
        self.params = self._read_inputs()  # current values
        self._params_file().parent.mkdir(parents=True, exist_ok=True)  # folder
        self._params_file().write_text(json.dumps(asdict(self.params), indent=2))  # save parameters
        try:  # engine may be missing
            self.result = cad.build_chassis(self.params, self.ctx.project.path("cad"))  # build
        except Exception as exc:  # failure
            self.ctx.report("Error", f"CAD: {exc}", "cad")  # Problems
            return  # stop
        self.ctx.project.model.files["chassis_step"] = "cad/chassis.step"  # remember files
        self.ctx.project.model.files["chassis_stl"] = "cad/chassis.stl"  # remember files
        self.view.clear()  # new picture
        self.view.add_body(cad.read_stl(self.result.stl), self.colour_of("chassis", "#F5A524"), key="chassis")  # chassis in the CAD hue or its own colour
        self.place_board(quiet=True)  # keep the board on top
        self._show_extrudes()  # bodies made from sketches
        m = self.result.mass  # mass properties
        self.mass_label.setText(f"Volume {m.volume_mm3 / 1000:.1f} cm³\nMass {m.mass_kg * 1000:.1f} g ({self.params.material})\nCoM {m.com_mm[0]:.1f}, {m.com_mm[1]:.1f}, {m.com_mm[2]:.1f} mm\nIzz {m.inertia_kg_m2[5]:.3e} kg·m²\nEngine: {m.engine}\nLimits: {m.limits}")  # numbers with engine and limits
        self._refresh_tree()  # tree
        self.ctx.project.dirty = True  # unsaved change
        self.ctx.log(f"Chassis rebuilt: {m.mass_kg * 1000:.1f} g. Robot and analysis results that used the old shape are now out of date.")  # console

    def place_board(self, quiet: bool = False) -> None:  # show the PCB on the chassis (outline proxy, or STEP when exported)
        rel = self.ctx.project.model.files.get("kicad_pcb")  # board file
        if not rel or not self.ctx.project.path(rel).exists():  # no board
            if not quiet:  # user asked
                self.ctx.report("Warning", "No board in this project yet; import one in Circuit and PCB", "cad")  # explain
            return  # nothing
        info = kicad.read_pcb(self.ctx.project.path(rel))  # board data
        if not info.outline_mm:  # no outline
            return  # nothing to draw
        x0, y0, x1, y1 = info.outline_mm  # outline
        w, h, t = x1 - x0, y1 - y0, info.thickness_mm  # size
        z = self.params.thickness + 8.0  # 8 mm standoffs above the plate
        corners = [(-w / 2, -h / 2), (w / 2, -h / 2), (w / 2, h / 2), (-w / 2, h / 2)]  # board rectangle centred
        top = [(x, y, z + t) for x, y in corners]  # top face
        bottom = [(x, y, z) for x, y in corners]  # bottom face
        tris = [(top[0], top[1], top[2]), (top[0], top[2], top[3]), (bottom[0], bottom[2], bottom[1]), (bottom[0], bottom[3], bottom[2])]  # top and bottom
        for i in range(4):  # side walls
            j = (i + 1) % 4  # next corner
            tris += [(bottom[i], bottom[j], top[j]), (bottom[i], top[j], top[i])]  # two triangles per side
        self.view.add_body(tris, "#15803D")  # green board
        self.board_size = (w, h)  # remember for the sync check
        if not quiet:  # user asked
            self.ctx.log(f"PCB placed: {w:.1f} x {h:.1f} x {t:.1f} mm on 8 mm standoffs (outline only; export STEP from Circuit and PCB for parts)")  # console

    def check_sync(self) -> None:  # compare chassis board holes with the PCB size (two-way sync, first step)
        if not self.result:  # nothing built
            self.rebuild()  # build first
        if not self.result or not hasattr(self, "board_size"):  # still nothing
            self.ctx.report("Warning", "Build the chassis and import a board first", "cad")  # explain
            return  # stop
        w, h = self.board_size  # board size
        px, py = self.params.board_hole_pitch_x, self.params.board_hole_pitch_y  # hole pitch
        if px + 6 > w or py + 6 > h:  # holes would fall off the board (3 mm edge margin)
            self.ctx.report("Warning", f"Sync proposal: board {w:.0f} x {h:.0f} mm is too small for {px:.0f} x {py:.0f} mm mounting holes. Accept by changing the pitch in CAD or the outline in PCB.", "cad")  # proposal
        else:  # fits
            self.ctx.log(f"Sync check OK: {px:.0f} x {py:.0f} mm holes fit the {w:.0f} x {h:.0f} mm board")  # console

    def send_to_robot(self) -> None:  # CAD mass properties -> robot base_link
        if not self.result:  # nothing built
            self.rebuild()  # build first
        if not self.result or "base_link" not in self.ctx.project.model.robot_links:  # nothing to update
            self.ctx.report("Warning", "Load the RB-1 template or add a base_link first", "cad")  # explain
            return  # stop
        m = self.result.mass  # mass properties
        urdf.update_link_from_cad(self.ctx.project.model, "base_link", m.mass_kg, tuple(c / 1000 for c in m.com_mm), m.inertia_kg_m2, str(self.ctx.project.path("cad/chassis.stl")))  # update link
        self.ctx.log(f"base_link updated from CAD: {m.mass_kg * 1000:.1f} g, mesh chassis.stl")  # console
