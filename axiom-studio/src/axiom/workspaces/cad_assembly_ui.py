"""Assembly screens inside the Mechanical CAD workspace: components, mates, exploded-view editor, fasteners library (task pane) and the motion study timeline (bottom panel). Laid out like the familiar CAD tool's assembly mode."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import Qt, QTimer  # flags and playback timer
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,  # widgets
                               QSlider, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..engines import cad_assembly as ca  # assemblies and mates
from ..engines import cad_fasteners as fl  # fastener library
from ..engines import cad_geom as g  # placements and meshing
from ..engines import cad_motion as cm  # motion studies

DIRECTIONS = {"+X": (1.0, 0.0, 0.0), "-X": (-1.0, 0.0, 0.0), "+Y": (0.0, 1.0, 0.0), "-Y": (0.0, -1.0, 0.0), "+Z": (0.0, 0.0, 1.0), "-Z": (0.0, 0.0, -1.0)}  # explode directions
VALUE_UNITS = {"distance": "mm", "angle": "°", "gear": "ratio", "rotation": "°"}  # what the value box means per mate


def _button(text: str, slot, tip: str = "") -> QPushButton:  # small helper for a push button
    b = QPushButton(text)  # button
    b.clicked.connect(lambda _c=False: slot())  # run the slot without the checked flag
    if tip:  # tooltip given
        b.setToolTip(tip)  # tooltip
    return b  # button


class AssemblyController:  # owns the assembly, its task pane and its motion panel; draws into the workspace's 3D view
    def __init__(self, ws) -> None:  # ws is the Mechanical CAD workspace
        self.ws = ws  # workspace
        self.file = ws.ctx.project.path(ca.ASSEMBLY_FILE)  # where the assembly is saved
        self.motion_file = ws.ctx.project.path(cm.MOTION_FILE)  # where the motion study is saved
        self.asm: ca.Assembly | None = ca.Assembly.load(self.file, ws.ctx.project.folder) if self.file.exists() else None  # saved assembly, if any
        self.study = cm.MotionStudy.load(self.motion_file) if self.motion_file.exists() else cm.MotionStudy()  # saved motion study
        self.result: cm.MotionResult | None = None  # last motion run
        self.report: ca.SolveReport | None = None  # last solve
        self.explode = 0.0  # explode slider (0..1)
        self._mesh_cache: dict[str, list] = {}  # component source -> local triangles
        self.pane = self._build_pane()  # task pane page
        self.motion_panel = self._build_motion()  # bottom panel
        self.timer = QTimer()  # playback
        self.timer.timeout.connect(self._tick)  # next frame
        self.refresh_lists()  # fill the lists

    # ---- helpers -------------------------------------------------------------------------
    def ensure(self) -> ca.Assembly:  # an assembly to work on (new and empty if none yet)
        if self.asm is None:  # none yet
            self.asm = ca.Assembly(f"{self.ws.ctx.project.model.name or 'Project'} assembly", project_root=self.ws.ctx.project.folder)  # empty
        return self.asm  # assembly

    def save(self) -> None:  # write assembly and motion study
        if self.asm is not None:  # something to save
            self.asm.save(self.file)  # assembly
        self.study.save(self.motion_file)  # motion
        self.ws.ctx.project.dirty = True  # unsaved project change

    def log(self, text: str) -> None:  # status bar and console
        self.ws.editing.setText(text)  # status bar
        self.ws.ctx.log(f"CAD assembly: {text}")  # console

    # ---- task pane ---------------------------------------------------------------------------
    def _build_pane(self) -> QWidget:  # Components, Mates, Explode and Fasteners tabs
        box = QWidget()  # page
        col = QVBoxLayout(box)  # stacked
        col.setContentsMargins(6, 6, 6, 6)  # margin
        title = QLabel("Assembly")  # heading
        title.setStyleSheet("font-weight:600;")  # bold
        col.addWidget(title)  # add
        self.summary = QLabel("No assembly yet. Insert the RB-1 assembly or a component.")  # solve summary
        self.summary.setWordWrap(True)  # wrap
        col.addWidget(self.summary)  # add
        self.tabs = QTabWidget()  # four tabs
        self.tabs.addTab(self._components_tab(), "Components")  # parts
        self.tabs.addTab(self._mates_tab(), "Mates")  # mates
        self.tabs.addTab(self._explode_tab(), "Explode")  # exploded view
        self.tabs.addTab(self._fasteners_tab(), "Fasteners")  # library
        col.addWidget(self.tabs, 1)  # fill
        limits = QLabel(ca.LIMITS)  # honest limits
        limits.setWordWrap(True)  # wrap
        limits.setStyleSheet("color:#7E848C;font-size:10px;")  # muted
        col.addWidget(limits)  # add
        return box  # page

    def _components_tab(self) -> QWidget:  # component list and actions
        w = QWidget()  # tab
        col = QVBoxLayout(w)  # stacked
        self.comp_tree = QTreeWidget()  # parts
        self.comp_tree.setHeaderLabels(["Component", "State", "Part number"])  # columns
        self.comp_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)  # several at once (explode steps)
        col.addWidget(self.comp_tree, 1)  # fill
        row = QHBoxLayout()  # insert row
        self.insert_kind = QComboBox()  # what to insert
        self.insert_kind.addItems(["Block 40 x 30 x 10", "Cylinder Ø20 x 30", "Chassis part (from Rebuild)"])  # simple parts
        row.addWidget(self.insert_kind, 1)  # add
        row.addWidget(_button("Insert", self.insert_component, "Insert component"))  # insert
        col.addLayout(row)  # add
        row = QHBoxLayout()  # action row
        row.addWidget(_button("RB-1 assembly", self.load_rb1, "Build the buggy's assembly from mates"))  # template
        row.addWidget(_button("Fix / float", self.toggle_fixed))  # fixed or free
        row.addWidget(_button("Delete", self.delete_component))  # remove
        col.addLayout(row)  # add
        row = QHBoxLayout()  # solve row
        row.addWidget(_button("Solve mates", self.solve))  # solve
        row.addWidget(_button("Interference", self.check_interference, "Exact overlap volumes between parts"))  # clash check
        row.addWidget(_button("Export STEP", self.export_step))  # STEP
        col.addLayout(row)  # add
        self.clash_list = QTreeWidget()  # clash results
        self.clash_list.setHeaderLabels(["Interference", "Volume mm³", "Note"])  # columns
        self.clash_list.setMaximumHeight(110)  # compact
        col.addWidget(self.clash_list)  # add
        return w  # tab

    def _mates_tab(self) -> QWidget:  # mate editor and list
        w = QWidget()  # tab
        col = QVBoxLayout(w)  # stacked
        form = QFormLayout()  # mate editor
        self.mate_kind = QComboBox()  # kind
        self.mate_kind.addItems(ca.MATE_KINDS)  # every kind
        self.mate_kind.currentTextChanged.connect(self._mate_kind_changed)  # value label
        form.addRow("Mate", self.mate_kind)  # row
        self.part_a, self.ref_a, self.part_b, self.ref_b = QComboBox(), QComboBox(), QComboBox(), QComboBox()  # reference pickers
        self.part_a.currentTextChanged.connect(lambda t: self._fill_refs(self.ref_a, t))  # refresh references
        self.part_b.currentTextChanged.connect(lambda t: self._fill_refs(self.ref_b, t))  # refresh references
        form.addRow("Part A", self.part_a)  # row
        form.addRow("Entity A", self.ref_a)  # row
        form.addRow("Part B", self.part_b)  # row
        form.addRow("Entity B", self.ref_b)  # row
        self.mate_value = QDoubleSpinBox()  # value
        self.mate_value.setRange(-100000.0, 100000.0)  # wide range
        self.mate_value.setDecimals(3)  # precision
        self.value_label = QLabel("Value")  # label changes with the kind
        form.addRow(self.value_label, self.mate_value)  # row
        self.mate_align = QComboBox()  # direction sense
        self.mate_align.addItems(["Default", "Aligned", "Anti-aligned"])  # options
        form.addRow("Alignment", self.mate_align)  # row
        col.addLayout(form)  # add
        row = QHBoxLayout()  # buttons
        row.addWidget(_button("Add mate", self.add_mate))  # add
        row.addWidget(_button("Suppress", self.toggle_suppress))  # on/off
        row.addWidget(_button("Delete mate", self.delete_mate))  # remove
        col.addLayout(row)  # add
        self.mate_tree = QTreeWidget()  # mates
        self.mate_tree.setHeaderLabels(["Mate", "Kind", "Value", "Error"])  # columns
        col.addWidget(self.mate_tree, 1)  # fill
        self.mate_error = QLabel("")  # last error
        self.mate_error.setWordWrap(True)  # wrap
        self.mate_error.setStyleSheet("color:#C0392B;")  # red
        col.addWidget(self.mate_error)  # add
        self._mate_kind_changed(self.mate_kind.currentText())  # label
        return w  # tab

    def _explode_tab(self) -> QWidget:  # step-by-step explode editor
        w = QWidget()  # tab
        col = QVBoxLayout(w)  # stacked
        form = QFormLayout()  # step editor
        self.explode_dir = QComboBox()  # direction
        self.explode_dir.addItems(list(DIRECTIONS))  # axis directions
        self.explode_dir.setCurrentText("+Z")  # up
        form.addRow("Direction", self.explode_dir)  # row
        self.explode_dist = QDoubleSpinBox()  # distance
        self.explode_dist.setRange(0.0, 10000.0)  # range
        self.explode_dist.setValue(40.0)  # default
        self.explode_dist.setSuffix(" mm")  # unit
        form.addRow("Distance", self.explode_dist)  # row
        col.addLayout(form)  # add
        hint = QLabel("Select parts in the Components tab, then add a step.")  # how
        hint.setWordWrap(True)  # wrap
        col.addWidget(hint)  # add
        row = QHBoxLayout()  # buttons
        row.addWidget(_button("Add step", self.add_explode_step))  # add
        row.addWidget(_button("Delete step", self.delete_explode_step))  # remove
        row.addWidget(_button("Auto explode", self.auto_explode))  # automatic
        col.addLayout(row)  # add
        self.step_tree = QTreeWidget()  # steps
        self.step_tree.setHeaderLabels(["Step", "Parts", "Direction", "Distance"])  # columns
        col.addWidget(self.step_tree, 1)  # fill
        self.explode_slider = QSlider(Qt.Horizontal)  # collapse / explode
        self.explode_slider.setRange(0, 100)  # percent
        self.explode_slider.valueChanged.connect(self._explode_changed)  # redraw
        col.addWidget(QLabel("Collapse ⟷ explode (plays the steps in order)"))  # label
        col.addWidget(self.explode_slider)  # add
        return w  # tab

    def _fasteners_tab(self) -> QWidget:  # fasteners library and smart insert on a hole
        w = QWidget()  # tab
        col = QVBoxLayout(w)  # stacked
        form = QFormLayout()  # picker
        self.f_type = QComboBox()  # type
        for key, (label, std, _sizes) in fl.TYPES.items():  # each type
            self.f_type.addItem(f"{label} ({std})", key)  # label with standard
        self.f_type.currentIndexChanged.connect(self._fastener_type_changed)  # sizes follow the type
        form.addRow("Type", self.f_type)  # row
        self.f_size = QComboBox()  # size
        self.f_size.currentTextChanged.connect(self._fastener_info)  # info follows the size
        form.addRow("Size", self.f_size)  # row
        self.f_len = QComboBox()  # length
        self.f_len.addItems([str(v) for v in fl.LENGTHS])  # preferred lengths
        self.f_len.setCurrentText("8")  # default
        form.addRow("Length (mm)", self.f_len)  # row
        self.f_part = QComboBox()  # part with the hole
        self.f_part.currentTextChanged.connect(lambda t: self._fill_refs(self.f_hole, t, "axis") or self._fill_refs(self.f_seat, t, "plane"))  # references follow the part
        form.addRow("Into part", self.f_part)  # row
        self.f_hole, self.f_seat = QComboBox(), QComboBox()  # hole axis and seat face
        form.addRow("Hole", self.f_hole)  # row
        form.addRow("Seat face", self.f_seat)  # row
        col.addLayout(form)  # add
        self.f_info = QLabel("")  # sizes
        self.f_info.setWordWrap(True)  # wrap
        col.addWidget(self.f_info)  # add
        row = QHBoxLayout()  # buttons
        row.addWidget(_button("Insert on hole", self.insert_fastener, "Concentric with the hole and seated on the face"))  # smart insert
        row.addWidget(_button("Insert loose", lambda: self.insert_fastener(loose=True)))  # without mates
        col.addLayout(row)  # add
        lim = QLabel(fl.LIMITS)  # honest limits
        lim.setWordWrap(True)  # wrap
        lim.setStyleSheet("color:#7E848C;font-size:10px;")  # muted
        col.addWidget(lim)  # add
        col.addStretch(1)  # push up
        self._fastener_type_changed()  # fill sizes
        return w  # tab

    # ---- list refresh ------------------------------------------------------------------------
    def refresh_lists(self) -> None:  # fill every list from the assembly
        asm = self.asm  # shorthand
        names = [c.name for c in asm.components] if asm else []  # parts
        self.comp_tree.clear()  # components
        status = self.report.status if self.report else {}  # last solve
        for c in asm.components if asm else []:  # each part
            QTreeWidgetItem(self.comp_tree, [("(f) " if c.fixed else "") + c.name, status.get(c.name, "fixed" if c.fixed else "not solved"), c.part_no])  # row
        for combo, extra in ((self.part_a, [ca.GROUND]), (self.part_b, [ca.GROUND]), (self.f_part, [])):  # part pickers
            cur = combo.currentText()  # keep the choice
            combo.blockSignals(True)  # no refresh storm
            combo.clear()  # empty
            combo.addItems(names + extra)  # parts
            if cur in names + extra:  # still there
                combo.setCurrentText(cur)  # restore
            combo.blockSignals(False)  # signals back
        self._fill_refs(self.ref_a, self.part_a.currentText())  # references A
        self._fill_refs(self.ref_b, self.part_b.currentText())  # references B
        self._fill_refs(self.f_hole, self.f_part.currentText(), "axis")  # hole axes
        self._fill_refs(self.f_seat, self.f_part.currentText(), "plane")  # seat faces
        self.mate_tree.clear()  # mates
        errors = self.report.mate_errors if self.report else {}  # last solve
        for m in asm.mates if asm else []:  # each mate
            err = errors.get(m.name)  # its error
            state = "suppressed" if m.suppressed else ("—" if err is None else ("OK" if err < 1e-3 else f"{err:.3g}"))  # shown state
            unit = VALUE_UNITS.get(m.kind, "")  # value unit
            QTreeWidgetItem(self.mate_tree, [m.name, m.kind, f"{m.value:g} {unit}".strip() if unit else "", state])  # row
        self.step_tree.clear()  # explode steps
        for st in asm.explode_steps if asm else []:  # each step
            QTreeWidgetItem(self.step_tree, [st.name, ", ".join(st.components), ", ".join(f"{v:g}" for v in st.direction), f"{st.distance:g} mm"])  # row
        self._fill_motion_mates()  # motion drivers
        if self.report:  # solved before
            self.summary.setText(f"{asm.name if asm else ''}: {self.report.summary()} ({len(names)} parts, {len(asm.mates) if asm else 0} mates)")  # status
        elif asm:  # not solved yet
            self.summary.setText(f"{asm.name}: {len(names)} parts, {len(asm.mates)} mates. Press Solve mates.")  # status

    def _fill_refs(self, combo: QComboBox, part: str, only: str = "") -> None:  # references of a part into a picker
        combo.clear()  # empty
        if not part or self.asm is None:  # nothing
            return  # done
        try:  # geometry may fail to load
            refs = self.asm.refs(part)  # references
        except Exception as exc:  # noqa: BLE001  show the problem instead of crashing the screen
            combo.addItem(f"(cannot read geometry: {exc})")  # message
            return  # done
        for r in refs:  # each reference
            if not only or r.kind == only:  # filter
                combo.addItem(r.name, r)  # name with the record

    def _mate_kind_changed(self, kind: str) -> None:  # value label follows the mate kind
        unit = VALUE_UNITS.get(kind)  # unit
        self.value_label.setText(f"Value ({unit})" if unit else "Value (unused)")  # label
        self.mate_value.setEnabled(bool(unit))  # only when used
        if kind == "gear" and self.mate_value.value() == 0:  # gears need a ratio
            self.mate_value.setValue(1.0)  # 1:1

    def _fastener_type_changed(self) -> None:  # sizes follow the type
        kind = self.f_type.currentData()  # type key
        self.f_size.clear()  # empty
        self.f_size.addItems(fl.TYPES[kind][2])  # sizes
        if "M3" in fl.TYPES[kind][2]:  # common default
            self.f_size.setCurrentText("M3")  # M3
        self.f_len.setEnabled(kind in ("shcs", "hex_bolt", "csk", "standoff"))  # length only where it applies

    def _fastener_info(self, size: str) -> None:  # clearance and tap drill for the size
        if size in fl.PITCH:  # known size
            self.f_info.setText(f"{size}: pitch {fl.PITCH[size]} mm, clearance hole Ø{fl.clearance_hole(size, 'fine')} (fine) / Ø{fl.clearance_hole(size)} (medium) ISO 273, tap drill Ø{fl.tap_drill(size)}")  # info

    # ---- actions -----------------------------------------------------------------------------
    def load_rb1(self) -> None:  # the buggy's assembly from the chassis parameters
        self.asm = ca.rb1_demo(self.ws.params)  # built from mates
        self.asm.project_root = self.ws.ctx.project.folder  # project files
        self.solve()  # place everything
        self.log("RB-1 assembly built from mates")  # status

    def insert_component(self) -> None:  # simple parts or the chassis STEP
        asm = self.ensure()  # assembly
        text = self.insert_kind.currentText()  # choice
        if text.startswith("Block"):  # block
            comp = ca.Component(asm.unique_name("Block"), {"kind": "box", "size": [40.0, 30.0, 10.0]}, g.Placement(translation=(0.0, 0.0, 30.0 * len(asm.components))), part_no="BLOCK-40x30x10", description="Block 40 x 30 x 10")  # block
        elif text.startswith("Cylinder"):  # cylinder
            comp = ca.Component(asm.unique_name("Cylinder"), {"kind": "cylinder", "radius": 10.0, "height": 30.0}, g.Placement(translation=(60.0, 0.0, 30.0 * len(asm.components))), part_no="CYL-20x30", description="Cylinder Ø20 x 30")  # cylinder
        else:  # chassis part
            if not self.ws.result:  # not built yet
                self.ws.rebuild()  # build the chassis
            if not self.ws.result:  # still nothing
                self.log("Rebuild the chassis first")  # explain
                return  # stop
            comp = ca.Component(asm.unique_name("Chassis"), {"kind": "step", "path": str(self.ws.result.step)}, part_no="RB1-CH-001", description="Chassis plate", material=self.ws.params.material, colour="#F5A524")  # STEP part
        asm.add(comp)  # insert (the first part is fixed)
        self.report = None  # not solved yet
        self.after_change(f"Inserted {comp.name}")  # refresh

    def toggle_fixed(self) -> None:  # fix or float the selected parts
        for name in self._selected_components():  # each selected part
            c = self.asm.component(name)  # part
            c.fixed = not c.fixed  # toggle
        self.solve()  # re-solve

    def delete_component(self) -> None:  # remove the selected parts and their mates
        for name in self._selected_components():  # each selected part
            self.asm.remove(name)  # remove
        self.after_change("Deleted parts")  # refresh

    def _selected_components(self) -> list[str]:  # names picked in the component list
        return [it.text(0).replace("(f) ", "") for it in self.comp_tree.selectedItems()]  # without the fixed marker

    def add_mate(self) -> None:  # add the mate described in the editor
        if self.asm is None:  # nothing to mate
            return  # done
        ra, rb = self.ref_a.currentData(), self.ref_b.currentData()  # references
        if ra is None or rb is None:  # not picked
            self.mate_error.setText("Pick an entity on both parts")  # explain
            return  # stop
        aligned = {"Default": None, "Aligned": True, "Anti-aligned": False}[self.mate_align.currentText()]  # sense
        try:  # the engine checks the references
            self.asm.add_mate(self.mate_kind.currentText(), ra, rb, self.mate_value.value(), aligned)  # add
        except ValueError as exc:  # wrong kinds of reference
            self.mate_error.setText(str(exc))  # explain
            return  # stop
        self.mate_error.setText("")  # clear
        self.solve()  # place parts

    def toggle_suppress(self) -> None:  # switch the selected mate on or off
        item = self.mate_tree.currentItem()  # selected row
        if item and self.asm:  # something selected
            for m in self.asm.mates:  # find it
                if m.name == item.text(0):  # match
                    m.suppressed = not m.suppressed  # toggle
            self.solve()  # re-solve

    def delete_mate(self) -> None:  # remove the selected mate
        item = self.mate_tree.currentItem()  # selected row
        if item and self.asm:  # something selected
            self.asm.mates = [m for m in self.asm.mates if m.name != item.text(0)]  # drop it
            self.solve()  # re-solve

    def solve(self) -> None:  # run the mate solver and redraw
        if self.asm is None:  # nothing to solve
            return  # done
        self.report = self.asm.solve()  # solve
        self.after_change(self.report.summary())  # refresh
        if self.report.conflicts:  # over-defined
            self.ws.ctx.report("Warning", f"Assembly: {self.report.summary()}", "cad")  # Problems tab

    def check_interference(self) -> None:  # exact overlap check
        if self.asm is None:  # nothing to check
            return  # done
        self.clash_list.clear()  # empty
        clashes = self.asm.interference()  # check
        for a, b, vol, note in clashes:  # each overlap
            QTreeWidgetItem(self.clash_list, [f"{a} ↔ {b}", f"{vol:.2f}", note])  # row
        real = [c for c in clashes if c[3] == "Clash"]  # real clashes
        if not clashes:  # clean
            QTreeWidgetItem(self.clash_list, ["No interference", "", ""])  # row
        self.log(f"Interference: {len(real)} clash(es), {len(clashes) - len(real)} expected thread overlap(s)")  # status

    def export_step(self) -> None:  # assembly STEP (exploded when the slider is up)
        if self.asm is None:  # nothing to export
            return  # done
        path = self.asm.export_step(self.ws.ctx.project.path("cad/assembly.step"), self.explode)  # write
        self.log(f"Wrote {path.name}")  # status

    def add_explode_step(self) -> None:  # one step for the selected parts
        names = self._selected_components()  # parts
        if not names or self.asm is None:  # nothing selected
            self.log("Select parts in the Components tab first")  # explain
            return  # stop
        self.asm.explode_steps.append(ca.ExplodeStep(f"Explode step {len(self.asm.explode_steps) + 1}", names, DIRECTIONS[self.explode_dir.currentText()], self.explode_dist.value()))  # add
        self.explode_slider.setValue(100)  # show it exploded
        self.after_change("Explode step added")  # refresh

    def delete_explode_step(self) -> None:  # remove the selected step
        item = self.step_tree.currentItem()  # selected
        if item and self.asm:  # something selected
            self.asm.explode_steps = [s for s in self.asm.explode_steps if s.name != item.text(0)]  # drop it
            self.after_change("Explode step deleted")  # refresh

    def auto_explode(self) -> None:  # one step per part
        if self.asm is None:  # nothing to explode
            return  # done
        self.asm.auto_explode(self.explode_dist.value())  # steps
        self.explode_slider.setValue(100)  # show exploded
        self.after_change("Auto explode")  # refresh

    def _explode_changed(self, value: int) -> None:  # slider moved
        self.explode = value / 100.0  # fraction
        self.show()  # redraw

    def insert_fastener(self, loose: bool = False) -> None:  # fastener from the library
        asm = self.ensure()  # assembly
        kind, size = self.f_type.currentData(), self.f_size.currentText()  # choice
        length = float(self.f_len.currentText()) if self.f_len.isEnabled() else 0.0  # length
        try:  # library checks the size
            if loose or not self.f_hole.currentData() or not self.f_seat.currentData():  # no hole picked
                comp = fl.make_component(asm, kind, size, length)  # loose part
                comp.placement = g.Placement(translation=(0.0, 0.0, 60.0))  # above the assembly
            else:  # smart insert
                comp = fl.insert_on_hole(asm, kind, size, length, self.f_hole.currentData(), self.f_seat.currentData())  # mated
        except ValueError as exc:  # not in the library
            self.log(str(exc))  # explain
            return  # stop
        if loose:  # nothing to solve
            self.after_change(f"Inserted {comp.name}")  # refresh
        else:  # mated
            self.solve()  # place it

    def after_change(self, text: str) -> None:  # save, refresh lists and the 3D view
        self.save()  # write files
        self.refresh_lists()  # lists
        self.show()  # 3D view
        self.log(text)  # status

    # ---- 3D view -----------------------------------------------------------------------------
    def show(self, placements: dict | None = None) -> None:  # draw the assembly in the workspace's 3D view
        if self.asm is None:  # nothing to show
            return  # done
        view = self.ws.view  # 3D view
        view.clear()  # remove bodies
        places = placements or self.asm.exploded_placements(self.explode)  # where parts are
        for comp in self.asm.components:  # each part
            if comp.hidden:  # hidden
                continue  # skip
            key = repr(sorted(comp.source.items()))  # cache key
            if key not in self._mesh_cache:  # not meshed yet
                self._mesh_cache[key] = g.occt_triangles(ca.component_shape(comp, self.asm.project_root), 0.3)  # local mesh
            p = places.get(comp.name, comp.placement)  # placement
            view.add_body([tuple(p.point(v) for v in t) for t in self._mesh_cache[key]], comp.colour)  # moved mesh
        self.ws.view_stack.setCurrentIndex(0)  # 3D page
        view.update()  # repaint
        self.ws.editing.setText(f"Editing assembly: {self.asm.name}")  # status bar

    # ---- motion study ------------------------------------------------------------------------
    def _build_motion(self) -> QWidget:  # timeline panel under the 3D view
        w = QWidget()  # panel
        row = QHBoxLayout(w)  # side by side
        row.setContentsMargins(6, 4, 6, 4)  # margin
        left = QFormLayout()  # driver settings
        self.m_mate = QComboBox()  # driven mate
        left.addRow("Driven mate", self.m_mate)  # row
        self.m_duration = QDoubleSpinBox()  # length
        self.m_duration.setRange(0.1, 600.0)  # seconds
        self.m_duration.setValue(self.study.duration)  # saved
        self.m_duration.setSuffix(" s")  # unit
        left.addRow("Duration", self.m_duration)  # row
        self.m_fps = QSpinBox()  # frames per second
        self.m_fps.setRange(1, 120)  # range
        self.m_fps.setValue(self.study.fps)  # saved
        left.addRow("Frames / s", self.m_fps)  # row
        self.m_clash = QCheckBox("Check interference every frame")  # optional clash check
        left.addRow(self.m_clash)  # row
        row.addLayout(left)  # add
        mid = QVBoxLayout()  # key points
        self.m_keys = QTableWidget(0, 2)  # time, value
        self.m_keys.setHorizontalHeaderLabels(["Time (s)", "Value"])  # header
        self.m_keys.setMaximumHeight(120)  # compact
        mid.addWidget(self.m_keys)  # add
        keys_row = QHBoxLayout()  # buttons
        keys_row.addWidget(_button("Add key", self.add_key, "Key point at the end of the timeline"))  # add
        keys_row.addWidget(_button("Clear keys", self.clear_keys))  # clear
        mid.addLayout(keys_row)  # add
        row.addLayout(mid, 1)  # add
        right = QVBoxLayout()  # run and scrub
        run_row = QHBoxLayout()  # buttons
        run_row.addWidget(_button("Calculate", self.run_motion))  # solve every frame
        self.m_play = _button("Play", self.play)  # playback
        run_row.addWidget(self.m_play)  # add
        run_row.addWidget(_button("Export CSV", self.export_motion))  # results
        right.addLayout(run_row)  # add
        self.m_time = QSlider(Qt.Horizontal)  # timeline scrubber
        self.m_time.setRange(0, 0)  # no frames yet
        self.m_time.valueChanged.connect(self.show_frame)  # scrub
        right.addWidget(self.m_time)  # add
        self.m_status = QLabel(cm.LIMITS)  # status and limits
        self.m_status.setWordWrap(True)  # wrap
        self.m_status.setStyleSheet("font-size:11px;")  # small
        right.addWidget(self.m_status)  # add
        row.addLayout(right, 1)  # add
        self.m_mate.currentTextChanged.connect(self._show_keys)  # keys follow the mate
        return w  # panel

    def _fill_motion_mates(self) -> None:  # mates that can be driven
        cur = self.m_mate.currentText()  # keep the choice
        self.m_mate.blockSignals(True)  # no refresh storm
        self.m_mate.clear()  # empty
        for m in self.asm.mates if self.asm else []:  # each mate
            if m.kind in ("rotation", "distance", "angle"):  # drivable
                self.m_mate.addItem(m.name)  # add
        if cur:  # restore
            self.m_mate.setCurrentText(cur)  # previous
        self.m_mate.blockSignals(False)  # signals back
        self._show_keys(self.m_mate.currentText())  # its keys

    def _show_keys(self, mate: str) -> None:  # key table for the chosen mate
        tr = next((t for t in self.study.tracks if t.mate == mate), None)  # its track
        keys = tr.keys if tr else []  # key points
        self.m_keys.setRowCount(len(keys))  # rows
        for i, (t, v) in enumerate(keys):  # each key
            self.m_keys.setItem(i, 0, QTableWidgetItem(f"{t:g}"))  # time
            self.m_keys.setItem(i, 1, QTableWidgetItem(f"{v:g}"))  # value

    def _read_keys(self) -> None:  # table edits back into the study
        mate = self.m_mate.currentText()  # chosen mate
        if not mate:  # none
            return  # done
        keys = []  # key points
        for i in range(self.m_keys.rowCount()):  # each row
            try:  # numbers only
                keys.append((float(self.m_keys.item(i, 0).text()), float(self.m_keys.item(i, 1).text())))  # key
            except (AttributeError, ValueError):  # empty or text
                continue  # skip
        self.study.track(mate).keys = sorted(keys)  # store

    def add_key(self, time: float | None = None, value: float | None = None) -> None:  # key at the end of the timeline (or given)
        mate = self.m_mate.currentText()  # chosen mate
        if not mate or self.asm is None:  # nothing to drive
            return  # done
        self._read_keys()  # keep edits
        tr = self.study.track(mate)  # its track
        if not tr.keys:  # first key: start from the mate's value
            tr.set_key(0.0, next(m.value for m in self.asm.mates if m.name == mate))  # start key
        t = self.m_duration.value() if time is None else time  # end of the timeline
        v = (tr.keys[-1][1] + 360.0 if value is None else value)  # one more turn by default
        tr.set_key(t, v)  # add
        self._show_keys(mate)  # refresh

    def clear_keys(self) -> None:  # remove the chosen mate's keys
        self.study.tracks = [t for t in self.study.tracks if t.mate != self.m_mate.currentText()]  # drop the track
        self._show_keys(self.m_mate.currentText())  # refresh

    def run_motion(self) -> None:  # solve every frame
        if self.asm is None:  # nothing to run
            return  # done
        self._read_keys()  # keep edits
        self.study.duration, self.study.fps = self.m_duration.value(), self.m_fps.value()  # settings
        self.study.tracks = [t for t in self.study.tracks if t.keys]  # only tracks with keys
        try:  # missing mates are reported
            self.result = cm.run(self.asm, self.study, self.m_clash.isChecked())  # run
        except KeyError as exc:  # a track points at a deleted mate
            self.m_status.setText(str(exc))  # explain
            return  # stop
        bad = sum(not f.ok for f in self.result.frames)  # frames where a mate failed
        clashes = sum(bool(f.clashes) for f in self.result.frames)  # frames with clashes
        self.m_status.setText(f"{len(self.result.frames)} frames solved; {bad} with unmet mates; {clashes} with clashes. {cm.LIMITS}")  # summary
        self.m_time.setRange(0, len(self.result.frames) - 1)  # scrubber
        self.m_time.setValue(0)  # start
        self.save()  # keep the study
        self.show_frame(0)  # first frame

    def show_frame(self, index: int) -> None:  # draw one frame
        if self.result and 0 <= index < len(self.result.frames):  # valid frame
            self.show(self.result.frames[index].placements)  # draw

    def play(self) -> None:  # play or pause
        if self.timer.isActive():  # playing
            self.timer.stop()  # pause
            self.m_play.setText("Play")  # label
            return  # done
        if not self.result:  # not calculated yet
            self.run_motion()  # calculate first
        if self.result:  # something to play
            self.timer.start(int(1000 / max(1, self.study.fps)))  # frame interval
            self.m_play.setText("Pause")  # label

    def _tick(self) -> None:  # next frame
        n = self.m_time.maximum()  # last frame
        self.m_time.setValue(0 if self.m_time.value() >= n else self.m_time.value() + 1)  # loop

    def export_motion(self) -> None:  # positions over time as CSV
        if not self.result:  # nothing yet
            self.run_motion()  # calculate
        if self.result:  # results
            path = self.ws.ctx.project.path("outputs/motion_study.csv")  # file
            path.parent.mkdir(parents=True, exist_ok=True)  # folder
            path.write_text(self.result.csv(), encoding="utf-8")  # write
            self.log(f"Wrote {path.name}")  # status


def turn_degrees(result: cm.MotionResult, component: str, axis: g.Vec) -> float:  # total turn of a part over a run (tests and the assistant)
    angles = result.angle_of(component, axis)  # per frame
    return angles[-1] - angles[0] if angles else 0.0  # total
