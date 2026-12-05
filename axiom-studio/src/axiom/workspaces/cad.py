"""Mechanical CAD workspace, laid out like the familiar parametric CAD tool: feature tree left, viewport centre, property panel right."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved parameters
from dataclasses import asdict, fields  # parameter records

from PySide6.QtCore import QSize, Qt  # sizes and flags
from PySide6.QtGui import QColor  # roadmap colours
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHeaderView,  # widgets
                               QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QStackedWidget,  # more widgets
                               QTabBar, QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..engines import cad, kicad  # CAD engine and board reader
from ..robotics import urdf  # robot link update
from ..ui.cad_icons import make_icon  # Axiom's own ribbon icons
from ..ui.mesh_view import MeshView  # 3D viewport
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from . import cad_roadmap as rm  # what works and what is planned

STATUS_COLOUR = {rm.DONE: "#2E9E44", rm.PARTIAL: "#C98A00", rm.PLANNED: "#8A9099"}  # roadmap colours
STANDARD_VIEWS = {"Front": (0.0, 0.0), "Back": (180.0, 0.0), "Top": (0.0, 89.0), "Bottom": (0.0, -89.0), "Right": (-90.0, 0.0), "Left": (90.0, 0.0), "Isometric": (-45.0, 35.26), "Trimetric": (-30.0, 22.0)}  # yaw, pitch per view

# Ribbon: tab -> list of (label, icon kind, method name or None when planned, roadmap note)
RIBBON = {  # command tabs in the familiar order
    "Features": [("Extrude", "extrude", None, "Extrude from your own sketch"), ("Revolve", "revolve", None, "Revolve a sketch"), ("Sweep", "sweep", None, "Sweep along a path"), ("Loft", "loft", None, "Loft between profiles"),  # add material
                 ("Extruded cut", "cut", None, "Cut with a sketch"), ("Hole", "hole", None, "Tapped, counterbore and countersink holes"), ("Revolved cut", "revolve", None, "Revolve a cut"),  # remove material
                 ("Fillet", "fillet", None, "Round edges"), ("Chamfer", "chamfer", None, "Bevel edges"), ("Linear pattern", "pattern", None, "Copy in rows"), ("Circular pattern", "cpattern", None, "Copy round an axis"),  # finishing
                 ("Rib", "rib", None, "Add a rib"), ("Draft", "draft", None, "Add draft"), ("Shell", "shell", None, "Hollow out"), ("Mirror", "mirror", None, "Mirror features"),  # more
                 ("Reference plane", "plane", None, "Planes, axes and points"), ("Chassis parameters", "params", "show_parameters", ""), ("Rebuild", "rebuild", "rebuild", "")],  # working tools
    "Sketch": [("Sketch", "sketch", None, "2D sketcher"), ("Line", "line", None, ""), ("Rectangle", "rect", None, ""), ("Circle", "circle", None, ""), ("Arc", "arc", None, ""), ("Spline", "spline", None, ""),  # draw
               ("Dimension", "dimension", None, "Driving dimensions"), ("Constraints", "constraint", None, "Relations between sketch entities"), ("Trim", "trim", None, ""), ("Offset", "offset", None, ""), ("Mirror entities", "mirror", None, "")],  # edit
    "Assembly": [("Insert component", "component", None, "Add more parts"), ("Mate", "mate", None, "Coincident, concentric, distance, angle"),  # planned
                 ("Place PCB", "pcb", "place_board", ""), ("Check PCB holes", "check", "check_sync", ""), ("Interference", "interference", None, "Clash check"), ("Exploded view", "exploded", "open_drawings", "")],  # working
    "Evaluate": [("Mass properties", "mass", "show_parameters", ""), ("Mass to robot", "robot", "send_to_robot", ""), ("Measure", "measure", None, "Distances and angles"), ("Section view", "section", None, "Clipping plane"),  # inspect
                 ("Export STEP and STL", "export", "export_files", ""), ("Stress study", "stress", "open_analysis", "")],  # outputs
    "Drawing": [("Make drawing", "drawing", "open_drawings", ""), ("Standard 3 views", "views", "open_drawings", ""), ("Model dimensions", "annotation", None, "Dimensions from the model"),  # sheets
                ("Section and detail views", "detail", None, "FreeCAD TechDraw"), ("Exploded view", "exploded", "open_drawings", "")],  # views
}  # end of ribbon


class Workspace(WorkspaceWidget):  # Mechanical CAD
    """Parametric chassis for RB-1, board placed from the PCB, mass properties feed the robot model. Laid out like the familiar parametric CAD tool."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.params = self._load_params()  # chassis parameters
        self.result: cad.CadResult | None = None  # last build
        self.board_offset_z = 0.0  # where the PCB sits
        self.tool_buttons: dict[str, QToolButton] = {}  # ribbon buttons by label (tests and screenshots)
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
        self.view.set_view("Trimetric", *STANDARD_VIEWS["Trimetric"])  # familiar starting view
        self.canvas_layout.addWidget(self.view, 1)  # fill
        self.canvas_layout.addWidget(self._build_bottom())  # Model / Motion study tabs and status bar
        self.splitter.setSizes([260, 0, 940, 0, 350])  # starting widths (hidden skeleton panels get none)
        self._refresh_tree()  # planes and origin even before a build

    # ---- layout pieces -------------------------------------------------------------------
    def _build_ribbon(self) -> QWidget:  # command ribbon: big buttons, tabs underneath
        box = QFrame()  # ribbon frame
        box.setObjectName("CadRibbon")  # style hook
        box.setStyleSheet("#CadRibbon{border-bottom:1px solid rgba(128,128,128,0.35);} QToolButton{border:none;padding:2px 3px;font-size:11px;background:transparent;} QToolButton:hover:enabled{background:rgba(79,142,247,0.18);} QToolButton:disabled{color:#7E848C;}")  # flat buttons like a ribbon
        col = QVBoxLayout(box)  # buttons over tabs
        col.setContentsMargins(4, 2, 4, 0)  # tight
        col.setSpacing(0)  # tight
        self.ribbon_pages = QStackedWidget()  # one row of buttons per tab
        self.ribbon_tabs = QTabBar()  # tabs under the buttons, as in the familiar tool
        self.ribbon_tabs.setDrawBase(False)  # no extra line
        self.ribbon_tabs.setExpanding(False)  # tabs only as wide as their names
        for tab, tools in RIBBON.items():  # each tab
            page = QWidget()  # its row
            row = QHBoxLayout(page)  # buttons side by side
            row.setContentsMargins(0, 0, 0, 0)  # tight
            row.setSpacing(2)  # tight
            for label, kind, method, note in tools:  # each tool
                row.addWidget(self._tool_button(label, kind, method, note))  # big button
            row.addStretch(1)  # push left
            self.ribbon_pages.addWidget(page)  # add row
            self.ribbon_tabs.addTab(tab)  # add tab
        self.ribbon_tabs.currentChanged.connect(self.ribbon_pages.setCurrentIndex)  # switch rows
        col.addWidget(self.ribbon_pages)  # buttons
        col.addWidget(self.ribbon_tabs)  # tabs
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
        self.tool_buttons[label] = btn  # remember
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
        pages = [("tree", "Feature tree", self._tree_page()), ("propman", "Properties (chassis parameters and mass)", self._properties_page()),  # working pages
                 ("config", "Configurations: planned", self._planned_page("Configurations (variants of one part) are planned. See the Roadmap.")),  # planned
                 ("display", "Display manager: planned", self._planned_page("Display manager (appearances and decals) is planned. See the Roadmap."))]  # planned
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
        tabs.addStretch(1)  # push left
        col.addLayout(tabs)  # tab row
        col.addWidget(self.left_stack, 1)  # pages
        return panel  # panel

    def _tree_page(self) -> QWidget:  # filter box, tree, rollback bar
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(0, 0, 0, 0)  # tight
        self.filter = QLineEdit()  # filter box
        self.filter.setPlaceholderText("Filter the feature tree")  # hint
        self.filter.textChanged.connect(self._apply_filter)  # live filter
        col.addWidget(self.filter)  # top
        col.addWidget(self.tree, 1)  # tree
        bar = QLabel("Rollback bar (planned)")  # rollback marker
        bar.setToolTip("Dragging the rollback bar to edit earlier features is planned. See the Roadmap.")  # why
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
            if f.name == "material":  # text field
                self.material = QComboBox()  # material picker
                self.material.addItems(list(cad.DENSITIES))  # materials
                self.material.setCurrentText(self.params.material)  # current
                form.addRow("Material", self.material)  # row
                continue  # next
            box = QDoubleSpinBox()  # number field
            box.setRange(0.1, 2000)  # mm range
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
        col.addStretch(1)  # push up
        return page  # page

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
        section = self._view_button("section", "Section view: planned (see Roadmap)")  # planned
        section.setEnabled(False)  # greyed out
        hide = self._view_button("hide", "Hide and show bodies: planned (see Roadmap)")  # planned
        hide.setEnabled(False)  # greyed out
        appearance = self._view_button("appearance", "Appearances: planned (see Roadmap)")  # planned
        appearance.setEnabled(False)  # greyed out
        for w in (fit, views, style, section, hide, appearance):  # order
            row.addWidget(w)  # add
        row.addStretch(1)  # centre
        return bar  # strip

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
        units = QLabel("MMGS (mm, g, s)")  # unit system
        for w in (self.status, self.editing):  # left side
            status.addWidget(w)  # add
            status.addSpacing(24)  # gap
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
        groups: dict[str, QTreeWidgetItem] = {}  # area rows
        for item in rm.ROADMAP:  # each capability
            parent = groups.get(item.area)  # its group
            if parent is None:  # first of its area
                parent = groups[item.area] = QTreeWidgetItem(self.roadmap, [item.area, ""])  # group row
            row_item = QTreeWidgetItem(parent, [item.name, rm.LABEL[item.status]])  # capability row
            row_item.setToolTip(0, item.note)  # what exactly
            row_item.setToolTip(1, item.note)  # same
            row_item.setForeground(1, QColor(STATUS_COLOUR[item.status]))  # coloured state
        self.roadmap.expandAll()  # show everything
        col.addWidget(self.roadmap, 1)  # fill
        note = QLabel("Greyed-out tools in the ribbon are planned. Hover any row for details. Full list: docs/cad_todo.md")  # pointer
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;font-size:11px;")  # muted
        col.addWidget(note)  # add
        row.addWidget(pane, 1)  # pane
        strip = QVBoxLayout()  # icon strip
        strip.setContentsMargins(2, 6, 2, 6)  # margin
        for kind, tip, works in (("roadmap", "Roadmap (what works and what is planned)", True), ("library", "Design library: planned", False), ("folder", "File explorer: planned", False), ("appearance", "Appearances: planned", False), ("params", "Custom properties: planned", False)):  # task pane tabs
            btn = QToolButton()  # strip button
            btn.setIcon(make_icon(kind, "#4F8EF7", 22))  # icon
            btn.setIconSize(QSize(20, 20))  # size
            btn.setToolTip(tip)  # what it is
            btn.setEnabled(works)  # planned ones greyed out
            if works:  # roadmap toggles the pane
                btn.setCheckable(True)  # toggle
                btn.setChecked(True)  # open
                btn.toggled.connect(pane.setVisible)  # show or hide
            strip.addWidget(btn)  # add
        strip.addStretch(1)  # push up
        row.addLayout(strip)  # strip on the far right
        return panel  # panel

    # ---- small actions -------------------------------------------------------------------
    def show_parameters(self) -> None:  # open the properties tab on the left
        self.left_tabs.button(1).setChecked(True)  # tab state
        self.left_stack.setCurrentIndex(1)  # page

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
        return cad.ChassisParams(**values, material=self.material.currentText())  # record

    def _refresh_tree(self) -> None:  # feature tree in the familiar order: bodies, material, planes, origin, features
        self.tree.clear()  # empty
        root = QTreeWidgetItem(self.tree, ["Chassis (RB-1)"])  # the part
        built = self.result is not None  # features exist only after a build
        rows = [("Solid bodies (1)" if built else "Solid bodies (0)", []), (f"Material <{self.material.currentText() if hasattr(self, 'material') else self.params.material}>", []),  # bodies and material
                ("Front plane", []), ("Top plane", []), ("Right plane", []), ("Origin", [])]  # reference geometry
        if built:  # features of the chassis, in build order
            rows += [("Parameters (spreadsheet)", []), ("Extrude 1 (plate)", ["Sketch 1 (rectangle)"]), ("Cut 1 (wheel notch left)", ["Sketch 2"]), ("Cut 2 (wheel notch right)", ["Sketch 3"]), ("Holes 1 (board holes x4)", ["Sketch 4 (hole centres)"])]  # features
        for text, kids in rows:  # each row
            item = QTreeWidgetItem(root, [text])  # row
            for kid in kids:  # its sketch
                QTreeWidgetItem(item, [kid])  # child row
        if self.ctx.project.model.files.get("kicad_pcb"):  # a board exists
            pcb = QTreeWidgetItem(self.tree, ["PCB (from Circuit and PCB)"])  # assembly member
            QTreeWidgetItem(pcb, ["Mates (planned)"])  # honest placeholder
        root.setExpanded(True)  # show the part's rows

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
        self.view.add_body(cad.read_stl(self.result.stl), "#F5A524")  # chassis in the CAD hue
        self.place_board(quiet=True)  # keep the board on top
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
