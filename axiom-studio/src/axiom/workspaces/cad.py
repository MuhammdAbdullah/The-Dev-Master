"""Mechanical CAD workspace, laid out like the familiar parametric CAD tool: feature tree left, viewport centre, property panel right."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved parameters
from dataclasses import asdict, fields  # parameter records

from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout,  # widgets
                               QHBoxLayout, QLabel, QPushButton,  # more widgets
                               QTreeWidgetItem)  # tree rows

from ..engines import cad, kicad  # CAD engine and board reader
from ..robotics import urdf  # robot link update
from ..ui.mesh_view import MeshView  # 3D viewport
from ..ui.workspace_base import WorkspaceWidget  # skeleton


class Workspace(WorkspaceWidget):  # Mechanical CAD
    """Parametric chassis for RB-1, board placed from the PCB, mass properties feed the robot model."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        bar = QHBoxLayout()  # ribbon row (Features / Evaluate)
        for text, slot in (("Rebuild", self.rebuild), ("Place PCB", self.place_board), ("Mass properties to robot", self.send_to_robot), ("Check PCB holes", self.check_sync)):  # actions
            btn = QPushButton(text)  # button
            btn.clicked.connect(slot)  # wire
            bar.addWidget(btn)  # add
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # top of the canvas
        self.view = MeshView()  # viewport
        self.canvas_layout.addWidget(self.view, 1)  # fill
        self.status = QLabel(f"Engine: {cad.backend_name() or 'none found'}")  # engine line
        self.status.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.status)  # add
        self.params = self._load_params()  # chassis parameters
        form = QFormLayout()  # property panel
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
        self.inspector_layout.addLayout(form)  # add to the right panel
        self.mass_label = QLabel("")  # mass properties text
        self.mass_label.setObjectName("Mono")  # mono numbers
        self.mass_label.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.mass_label)  # add
        self.result: cad.CadResult | None = None  # last build
        self.board_offset_z = 0.0  # where the PCB sits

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

    def _refresh_tree(self) -> None:  # feature tree
        self.tree.clear()  # empty
        root = QTreeWidgetItem(self.tree, ["Chassis (RB-1)"])  # part
        for feature in ("Params (spreadsheet)", "Plate (box)", "Wheel notch L", "Wheel notch R", "Board holes x4", "Cut"):  # features in order
            QTreeWidgetItem(root, [feature])  # one row
        if self.ctx.project.model.files.get("kicad_pcb"):  # a board exists
            QTreeWidgetItem(self.tree, ["PCB (from Circuit and PCB)"])  # assembly member
        self.tree.expandAll()  # show all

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
