"""Analysis workspace: structural FEM, thermal and air-flow CFD studies in a study-tree layout.

Left: study tree (part, material, fixtures, loads, mesh, results). Top: ribbon (new study, add, mesh check, run, stop,
convergence). Centre: fixed limits banner, colour result map with legend and probe, residual/curve plot, results table.
Right: properties of the selected tree item. Studies are saved in analysis/studies.json in the project folder.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # snapshots for undo
import time  # run ids
from pathlib import Path  # file paths

from PySide6.QtCore import QThread, Qt, Signal  # threads and signals
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,  # widgets
                               QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QSpinBox, QSplitter,  # more widgets
                               QTableWidget, QTableWidgetItem, QToolButton, QTreeWidgetItem, QWidget)  # tables and tree

from ..core.model import Run, new_id  # run records
from ..core.undo import Command  # undoable edits
from ..engines import calculix, studies  # engines and study records
from ..engines.discovery import find_engine  # engine paths
from ..engines.gmsh import BOX_FACES  # named faces
from ..engines.solver import DISCLAIMER, StudyResult  # honest labels
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .analysis_plots import VIEWS, LinePlot, ResultMap  # plots

ROLE = Qt.UserRole  # where tree items keep (kind, index)
FIELD_TITLES = {"von_mises": "von Mises stress (MPa)", "displacement": "Displacement magnitude (mm)",  # result map titles
                "temperature": "Temperature (°C)", "speed_mid_plane": "Air speed on the middle plane (m/s)"}  # more titles


_RUNNING: set[QThread] = set()  # running solver threads, kept alive even if their page is closed


def keep_alive(worker: QThread) -> None:  # hold a reference until the thread ends
    _RUNNING.add(worker)  # keep
    worker.finished.connect(lambda: _RUNNING.discard(worker))  # release when done


class StudyWorker(QThread):  # runs a study (or a convergence check) off the UI thread
    line = Signal(str)  # one log line
    done = Signal(object, object)  # (StudyResult or None, convergence tuple or None)

    def __init__(self, study: studies.Study, engines: studies.EngineSet, workdir: Path, memory_gb: float,  # inputs
                 convergence: bool, project_root: Path) -> None:  # mode and project folder
        super().__init__()  # Qt setup
        self.study, self.engines, self.workdir = study, engines, workdir  # inputs
        self.memory_gb, self.convergence, self.project_root = memory_gb, convergence, project_root  # options
        self.stop_requested = False  # set by the Stop button

    def run(self) -> None:  # thread body
        stop = lambda: self.stop_requested  # stop flag reader  # noqa: E731
        if self.convergence:  # three mesh levels
            values, verdict, res = studies.run_convergence(self.study, self.engines, self.workdir, 3, self.memory_gb,  # run
                                                           stop, self.line.emit, self.project_root)  # callbacks
            self.done.emit(res, (values, verdict))  # report
        else:  # one run
            res = studies.run_study(self.study, self.engines, self.workdir, self.memory_gb, stop, self.line.emit,  # run
                                    project_root=self.project_root)  # project folder
            self.done.emit(res, None)  # report


class Workspace(WorkspaceWidget):  # the Analysis workspace
    """Study tree, ribbon, result map and properties, following simulation study-tree layout conventions."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.studies: list[studies.Study] = studies.load_studies(self.store_path)  # saved studies
        if not self.studies:  # first visit
            self.studies = [studies.default_study("static")]  # one ready-to-run example
        self.current = 0  # active study index
        self.worker: StudyWorker | None = None  # running solver
        self.last_result: StudyResult | None = None  # last result shown
        self._build_ribbon()  # top buttons
        banner = QLabel(DISCLAIMER)  # fixed honesty line
        banner.setObjectName("LimitsBanner")  # style hook
        banner.setWordWrap(True)  # wrap
        banner.setStyleSheet("background:#3a2a12; color:#F5D9A8; padding:6px; border-radius:4px;")  # amber note
        self.canvas_layout.addWidget(banner)  # show it always
        self.status = QLabel("")  # engine, fidelity, out-of-date state
        self.status.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.status)  # add
        split = QSplitter(Qt.Vertical)  # map over plots
        top = QWidget()  # map area
        tl = QHBoxLayout(top)  # map plus view picker
        tl.setContentsMargins(0, 0, 0, 0)  # tight
        self.map = ResultMap()  # colour map
        tl.addWidget(self.map, 1)  # add
        side = QWidget()  # field and view pickers
        sl = QFormLayout(side)  # form
        self.field_pick = QComboBox()  # which field to show
        self.field_pick.currentTextChanged.connect(self._show_field)  # redraw
        self.view_pick = QComboBox()  # projection
        self.view_pick.addItems(list(VIEWS))  # views
        self.view_pick.currentTextChanged.connect(self.map.set_view)  # redraw
        sl.addRow("Show", self.field_pick)  # row
        sl.addRow("View", self.view_pick)  # row
        tl.addWidget(side)  # add
        split.addWidget(top)  # add
        self.curve = LinePlot()  # residuals or curves
        split.addWidget(self.curve)  # add
        self.table = QTableWidget(0, 4)  # results table
        self.table.setHorizontalHeaderLabels(["Result", "Value", "Hand check", "Unit"])  # columns
        split.addWidget(self.table)  # add
        self.log = QPlainTextEdit()  # solver log
        self.log.setReadOnly(True)  # read only
        self.log.setMaximumBlockCount(2000)  # bounded
        split.addWidget(self.log)  # add
        split.setSizes([420, 160, 150, 110])  # map gets most of the room
        self.canvas_layout.addWidget(split, 1)  # fill
        self.tree.setHeaderLabel("Studies")  # tree title
        self.tree.currentItemChanged.connect(lambda cur, _prev: self._show_inspector(cur))  # select -> properties
        self.inspector_body = QWidget()  # replaced on every selection
        self.inspector_layout.addWidget(self.inspector_body)  # add
        self._refresh_tree()  # fill the tree

    def activated(self, carried) -> None:  # studies sent from CAD (Send to Analysis) appear without a restart
        saved = studies.load_studies(self.store_path)  # what is on disk
        if saved and json.dumps([s.to_dict() for s in saved]) != self._snapshot():  # changed elsewhere
            names = [s.name for s in saved]  # new order
            fresh = [i for i, n in enumerate(names) if n not in {s.name for s in self.studies}]  # studies this page did not have
            self.studies = saved  # take them
            self.current = fresh[-1] if fresh else min(self.current, len(saved) - 1)  # show the new one
            self._refresh_tree()  # redraw

    # ---- paths and engines -----------------------------------------------------------------------------
    @property  # computed
    def store_path(self) -> Path:  # analysis/studies.json in the project
        return self.ctx.project.folder / "analysis" / "studies.json"  # file

    def engines(self) -> studies.EngineSet:  # find every engine the studies use
        ov = self.ctx.settings.engine_paths  # user overrides
        foam = {n: p for n in ("blockMesh", "topoSet", "createPatch", "simpleFoam") if (p := find_engine(n, ov))}  # OpenFOAM tools
        return studies.EngineSet(find_engine("gmsh", ov), find_engine("ccx", ov), find_engine("elmer", ov), foam)  # set

    @property  # computed
    def study(self) -> studies.Study:  # active study
        return self.studies[self.current]  # record

    # ---- ribbon ------------------------------------------------------------------------------------------
    def _build_ribbon(self) -> None:  # buttons across the top of the canvas
        bar = QWidget()  # ribbon
        row = QHBoxLayout(bar)  # one row
        row.setContentsMargins(0, 0, 0, 0)  # tight
        new_btn = QToolButton()  # new study menu
        new_btn.setText("New study")  # label
        new_btn.setPopupMode(QToolButton.InstantPopup)  # menu on click
        menu = QMenu(new_btn)  # kinds
        for kind in studies.STUDY_KINDS:  # each kind
            menu.addAction(studies.KIND_TITLES[kind], lambda k=kind: self.new_study(k))  # entry
        new_btn.setMenu(menu)  # attach
        row.addWidget(new_btn)  # add
        self.add_btn = QToolButton()  # add fixture/load/condition
        self.add_btn.setText("Add")  # label
        self.add_btn.setPopupMode(QToolButton.InstantPopup)  # menu on click
        self.add_menu = QMenu(self.add_btn)  # filled per study kind
        self.add_btn.setMenu(self.add_menu)  # attach
        row.addWidget(self.add_btn)  # add
        self.run_btn = QPushButton("Run")  # solve
        self.run_btn.setShortcut("Ctrl+R")  # familiar run key
        self.run_btn.clicked.connect(lambda: self.run(False))  # wire
        row.addWidget(self.run_btn)  # add
        self.conv_btn = QPushButton("Check mesh convergence")  # three mesh levels
        self.conv_btn.clicked.connect(lambda: self.run(True))  # wire
        row.addWidget(self.conv_btn)  # add
        self.stop_btn = QPushButton("Stop")  # cancel
        self.stop_btn.setEnabled(False)  # only while running
        self.stop_btn.clicked.connect(self.stop)  # wire
        row.addWidget(self.stop_btn)  # add
        self.delete_btn = QPushButton("Delete study")  # remove the active study
        self.delete_btn.clicked.connect(self.delete_study)  # wire
        row.addWidget(self.delete_btn)  # add
        row.addStretch(1)  # push left
        self.canvas_layout.addWidget(bar)  # put on the canvas

    def _fill_add_menu(self) -> None:  # entries depend on the study kind
        self.add_menu.clear()  # empty
        if self.study.kind == "static":  # structural
            self.add_menu.addAction("Fixed support", lambda: self._add("fixtures", {"face": "xmin", "kind": "fixed"}))  # support
            self.add_menu.addAction("Roller support", lambda: self._add("fixtures", {"face": "ymin", "kind": "roller_y"}))  # roller
            self.add_menu.addAction("Force", lambda: self._add("loads", {"kind": "force", "face": "xmax", "vector": [0.0, 0.0, -100.0], "magnitude": 0.0}))  # force
            self.add_menu.addAction("Pressure", lambda: self._add("loads", {"kind": "pressure", "face": "zmax", "vector": [0, 0, -1], "magnitude": 0.1}))  # pressure
            self.add_menu.addAction("Gravity", lambda: self._add("loads", {"kind": "gravity", "face": "", "vector": [0, 0, -1], "magnitude": 9.81}))  # gravity
        elif self.study.kind == "thermal":  # heat
            self.add_menu.addAction("Heat power", lambda: self._add("thermal_bcs", {"kind": "heat", "face": "zmin", "value": 1.0, "ambient_c": 25.0}))  # source
            self.add_menu.addAction("Convection", lambda: self._add("thermal_bcs", {"kind": "convection", "face": "zmax", "value": 10.0, "ambient_c": 25.0}))  # sink
            self.add_menu.addAction("Fixed temperature", lambda: self._add("thermal_bcs", {"kind": "temperature", "face": "xmin", "value": 25.0, "ambient_c": 25.0}))  # fixed
        self.add_btn.setEnabled(self.study.kind != "cfd")  # CFD edits vents in the Mesh/Flow item

    # ---- undoable edits ----------------------------------------------------------------------------------
    def _snapshot(self) -> str:  # all studies as JSON
        return json.dumps([s.to_dict() for s in self.studies])  # text

    def _restore(self, snap: str, current: int) -> None:  # put studies back from a snapshot
        self.studies = [studies.Study.from_dict(d) for d in json.loads(snap)]  # records
        self.current = min(current, len(self.studies) - 1)  # keep a valid index
        studies.save_studies(self.studies, self.store_path)  # persist
        self._refresh_tree()  # redraw

    def commit(self, name: str, mutate) -> None:  # apply an edit as one undo step
        before, cur_before = self._snapshot(), self.current  # state before
        mutate()  # change the records
        after, cur_after = self._snapshot(), self.current  # state after
        self._restore(before, cur_before)  # rewind so the command can apply it
        self.ctx.project.undo.push(Command(name, lambda: self._restore(after, cur_after),  # do
                                           lambda: self._restore(before, cur_before), "analysis"))  # undo

    def new_study(self, kind: str) -> None:  # add a study of a kind
        def mutate() -> None:  # change
            self.studies.append(studies.default_study(kind, len(self.studies) + 1))  # example set-up
            self.current = len(self.studies) - 1  # select it
        self.commit(f"New {studies.KIND_TITLES[kind]} study", mutate)  # one undo step

    def delete_study(self) -> None:  # remove the active study
        if len(self.studies) <= 1:  # keep at least one
            return  # nothing to do
        def mutate() -> None:  # change
            self.studies.pop(self.current)  # remove
            self.current = max(0, self.current - 1)  # select a neighbour
        self.commit("Delete study", mutate)  # one undo step

    def _add(self, listname: str, item: dict) -> None:  # add a fixture, load or condition
        self.commit("Add " + item.get("kind", "item"), lambda: getattr(self.study, listname).append(dict(item)))  # one undo step

    def set_value(self, label: str, apply) -> None:  # change one property
        self.commit(f"Change {label}", apply)  # one undo step

    # ---- tree --------------------------------------------------------------------------------------------
    def _refresh_tree(self) -> None:  # rebuild the study tree
        self.tree.blockSignals(True)  # no selection churn while rebuilding
        self.tree.clear()  # empty
        root_dir = self.ctx.project.folder  # project folder
        for si, st in enumerate(self.studies):  # each study
            stale = " (out of date)" if studies.is_out_of_date(st, root_dir) else ""  # CAD changed?
            top = QTreeWidgetItem(self.tree, [f"{st.name} · {studies.KIND_TITLES[st.kind]}{stale}"])  # root
            top.setData(0, ROLE, ("study", si))  # tag
            part = QTreeWidgetItem(top, ["Part: " + (Path(st.step_file).name if st.geometry == "step" else "Box %g x %g x %g mm" % st.size_mm)])  # geometry
            part.setData(0, ROLE, ("study", si))  # same properties as the root
            if st.kind != "cfd":  # solids have a material
                QTreeWidgetItem(top, ["Material: " + st.material]).setData(0, ROLE, ("material", si))  # material
            if st.kind == "static":  # supports and loads
                fx = QTreeWidgetItem(top, ["Fixtures"])  # group
                fx.setData(0, ROLE, ("group", si))  # tag
                for i, f in enumerate(st.fixtures):  # each support
                    QTreeWidgetItem(fx, [f"{f['kind']} on {f['face']}"]).setData(0, ROLE, ("fixture", si, i))  # row
                ld = QTreeWidgetItem(top, ["External loads"])  # group
                ld.setData(0, ROLE, ("group", si))  # tag
                for i, d in enumerate(st.loads):  # each load
                    QTreeWidgetItem(ld, [f"{d['kind']} on {d.get('face') or 'body'}"]).setData(0, ROLE, ("load", si, i))  # row
            if st.kind == "thermal":  # thermal conditions
                th = QTreeWidgetItem(top, ["Thermal loads"])  # group
                th.setData(0, ROLE, ("group", si))  # tag
                for i, b in enumerate(st.thermal_bcs):  # each condition
                    QTreeWidgetItem(th, [f"{b['kind']} on {b['face']}"]).setData(0, ROLE, ("thermal", si, i))  # row
            QTreeWidgetItem(top, ["Mesh" if st.kind != "cfd" else "Mesh and flow"]).setData(0, ROLE, ("mesh", si))  # mesh
            res = QTreeWidgetItem(top, ["Results" + (" ✓" if st.last_values else "")])  # results
            res.setData(0, ROLE, ("results", si))  # tag
            top.setExpanded(si == self.current)  # open the active one
            if si == self.current:  # active study
                self.tree.setCurrentItem(top)  # select it
        self.tree.blockSignals(False)  # back to normal
        self._fill_add_menu()  # ribbon entries
        self._show_inspector(self.tree.currentItem())  # properties
        self._show_saved_results()  # table from the last run

    # ---- inspector ---------------------------------------------------------------------------------------
    def _show_inspector(self, item: QTreeWidgetItem | None) -> None:  # properties for the selected item
        old = self.inspector_body  # current form
        self.inspector_body = QWidget()  # new form
        form = QFormLayout(self.inspector_body)  # layout
        self.inspector_layout.replaceWidget(old, self.inspector_body)  # swap
        old.hide()  # hide at once (deletion waits for the event loop)
        old.deleteLater()  # free the old form
        if item is None:  # nothing selected
            return  # empty form
        tag = item.data(0, ROLE) or ("group", self.current)  # what it is
        if tag[1] != self.current:  # another study picked
            self.current = tag[1]  # make it active
            self._fill_add_menu()  # ribbon entries
            self._show_saved_results()  # its results
        st = self.study  # active study
        kind = tag[0]  # item type
        faces = list(BOX_FACES) if st.geometry == "box" else sorted({*(f["face"] for f in st.fixtures), *(d.get("face", "") for d in st.loads)} - {""})  # face names
        if kind == "study":  # study and part
            name = QLineEdit(st.name)  # name
            name.editingFinished.connect(lambda: self.set_value("study name", lambda: setattr(self.study, "name", name.text())))  # save
            form.addRow("Name", name)  # row
            geo = QComboBox()  # geometry source
            geo.addItems(["box", "step"])  # options
            geo.setCurrentText(st.geometry)  # value
            geo.setEnabled(st.kind != "cfd")  # CFD uses the box domain
            geo.currentTextChanged.connect(lambda v: self.set_value("geometry", lambda: setattr(self.study, "geometry", v)))  # save
            form.addRow("Geometry", geo)  # row
            for axis, label in enumerate(("Length X (mm)", "Width Y (mm)", "Height Z (mm)")):  # box size
                form.addRow(label, self._spin(st.size_mm[axis], 0.1, 1e5, lambda v, a=axis: self._set_size(a, v)))  # row
            if st.geometry == "step":  # imported part
                pick = QPushButton(Path(st.step_file).name or "Choose STEP file…")  # file button
                pick.clicked.connect(self._choose_step)  # wire
                form.addRow("STEP file", pick)  # row
                form.addRow(QLabel("Faces of a STEP part are named face_<n> by Gmsh; type the name in fixtures and loads."))  # hint
        elif kind == "material":  # material picker
            combo = QComboBox()  # materials
            combo.addItems(list(calculix.MATERIALS))  # names
            combo.setCurrentText(st.material)  # value
            combo.currentTextChanged.connect(lambda v: self.set_value("material", lambda: setattr(self.study, "material", v)))  # save
            form.addRow("Material", combo)  # row
            m = calculix.MATERIALS[st.material]  # properties
            for label, value in (("Young's modulus", f"{m.youngs_mpa:g} MPa"), ("Poisson's ratio", f"{m.poisson:g}"),  # properties
                                 ("Density", f"{m.density_kg_m3:g} kg/m³"), ("Yield strength", f"{m.yield_mpa:g} MPa" if m.yield_mpa else "not used"),  # more
                                 ("Conductivity", f"{m.conductivity_w_mk:g} W/(m·K)"), ("Source", m.note)):  # more
                form.addRow(label, QLabel(value))  # row
        elif kind == "fixture":  # one support
            f = st.fixtures[tag[2]]  # record
            form.addRow("Face", self._face_combo(faces, f["face"], lambda v, i=tag[2]: self._set_item("fixtures", i, "face", v)))  # face
            kinds = QComboBox()  # support kind
            kinds.addItems(["fixed", "roller_x", "roller_y", "roller_z"])  # options
            kinds.setCurrentText(f["kind"])  # value
            kinds.currentTextChanged.connect(lambda v, i=tag[2]: self._set_item("fixtures", i, "kind", v))  # save
            form.addRow("Type", kinds)  # row
            form.addRow(self._remove_button("fixtures", tag[2]))  # remove
        elif kind == "load":  # one load
            d = st.loads[tag[2]]  # record
            form.addRow("Type", QLabel(d["kind"]))  # read-only kind
            if d["kind"] != "gravity":  # face loads
                form.addRow("Face", self._face_combo(faces, d["face"], lambda v, i=tag[2]: self._set_item("loads", i, "face", v)))  # face
            if d["kind"] == "force":  # vector force
                for axis, label in enumerate(("Fx (N)", "Fy (N)", "Fz (N)")):  # components
                    form.addRow(label, self._spin(d["vector"][axis], -1e9, 1e9, lambda v, i=tag[2], a=axis: self._set_vec("loads", i, a, v)))  # row
            else:  # pressure or gravity
                unit = "MPa" if d["kind"] == "pressure" else "m/s²"  # unit
                form.addRow(f"Magnitude ({unit})", self._spin(d["magnitude"], -1e6, 1e6, lambda v, i=tag[2]: self._set_item("loads", i, "magnitude", v)))  # row
            form.addRow(self._remove_button("loads", tag[2]))  # remove
        elif kind == "thermal":  # one thermal condition
            b = st.thermal_bcs[tag[2]]  # record
            form.addRow("Type", QLabel(b["kind"]))  # read-only kind
            form.addRow("Face", self._face_combo(faces, b["face"], lambda v, i=tag[2]: self._set_item("thermal_bcs", i, "face", v)))  # face
            label = {"heat": "Power (W)", "convection": "h (W/(m²·K))", "temperature": "Temperature (°C)"}[b["kind"]]  # value label
            form.addRow(label, self._spin(b["value"], -1e6, 1e6, lambda v, i=tag[2]: self._set_item("thermal_bcs", i, "value", v)))  # value
            if b["kind"] == "convection":  # ambient
                form.addRow("Ambient (°C)", self._spin(b["ambient_c"], -100, 1000, lambda v, i=tag[2]: self._set_item("thermal_bcs", i, "ambient_c", v)))  # row
            form.addRow(self._remove_button("thermal_bcs", tag[2]))  # remove
        elif kind == "mesh":  # mesh and flow settings
            if st.kind == "cfd":  # CFD
                for axis, label in enumerate(("Cells X", "Cells Y", "Cells Z")):  # cells
                    spin = QSpinBox()  # integer
                    spin.setRange(2, 1000)  # range
                    spin.setValue(st.cfd_cells[axis])  # value
                    spin.editingFinished.connect(lambda s=spin, a=axis: self._set_cells(a, s.value()))  # save
                    form.addRow(label, spin)  # row
                total = st.cfd_cells[0] * st.cfd_cells[1] * st.cfd_cells[2]  # cell count
                form.addRow(QLabel(f"{total:,} cells (limit 3,000,000 for the 16 GB budget)"))  # note
                form.addRow("Inlet speed (m/s)", self._spin(st.inlet_velocity_m_s, 0.0, 200.0, lambda v: self.set_value("inlet speed", lambda: setattr(self.study, "inlet_velocity_m_s", v))))  # speed
                iters = QSpinBox()  # iterations
                iters.setRange(10, 20000)  # range
                iters.setValue(st.iterations)  # value
                iters.editingFinished.connect(lambda: self.set_value("iterations", lambda: setattr(self.study, "iterations", iters.value())))  # save
                form.addRow("Iterations", iters)  # row
                for which in ("inlet", "outlet"):  # vents
                    v = getattr(st, which)  # record
                    form.addRow(QLabel(f"{which.title()} vent (lo = hi means the whole face)"))  # heading
                    form.addRow("Face", self._face_combo(list(BOX_FACES), v["face"], lambda val, w=which: self._set_vent(w, "face", None, val)))  # face
                    for j, lab in enumerate(("lo 1 (mm)", "lo 2 (mm)")):  # lower corner
                        form.addRow(lab, self._spin(v["lo"][j], 0, 1e5, lambda val, w=which, k=j: self._set_vent(w, "lo", k, val)))  # row
                    for j, lab in enumerate(("hi 1 (mm)", "hi 2 (mm)")):  # upper corner
                        form.addRow(lab, self._spin(v["hi"][j], 0, 1e5, lambda val, w=which, k=j: self._set_vent(w, "hi", k, val)))  # row
            else:  # FEM mesh
                form.addRow("Element size (mm)", self._spin(st.mesh_size_mm, 0.01, 1e4, lambda v: self.set_value("mesh size", lambda: setattr(self.study, "mesh_size_mm", v))))  # size
                order = QComboBox()  # order
                order.addItems(["1 (linear)", "2 (quadratic, recommended)"])  # options
                order.setCurrentIndex(st.mesh_order - 1)  # value
                order.currentIndexChanged.connect(lambda i: self.set_value("mesh order", lambda: setattr(self.study, "mesh_order", i + 1)))  # save
                form.addRow("Order", order)  # row
                mesher = QComboBox()  # mesher
                mesher.addItems(["auto", "gmsh", "netgen", "builtin"])  # options
                mesher.setCurrentText(st.mesher)  # value
                mesher.currentTextChanged.connect(lambda v: self.set_value("mesher", lambda: setattr(self.study, "mesher", v)))  # save
                form.addRow("Mesher", mesher)  # row
                if st.kind == "thermal":  # transient options
                    tr = QCheckBox("Transient (needs Elmer)")  # time-dependent
                    tr.setChecked(st.transient)  # value
                    tr.toggled.connect(lambda on: self.set_value("transient", lambda: setattr(self.study, "transient", on)))  # save
                    form.addRow(tr)  # row
                    form.addRow("Time step (s)", self._spin(st.time_step_s, 0.001, 1e5, lambda v: self.set_value("time step", lambda: setattr(self.study, "time_step_s", v))))  # step
            if st.convergence_note:  # last convergence check
                form.addRow(QLabel("Convergence: " + st.convergence_note))  # verdict
        elif kind == "results":  # results summary
            for k, v in st.last_values.items():  # each value
                form.addRow(k, QLabel(f"{v:.4g}"))  # row
            for lim in st.last_limits:  # limits
                lab = QLabel("• " + lim)  # bullet
                lab.setWordWrap(True)  # wrap
                form.addRow(lab)  # row

    def _spin(self, value: float, lo: float, hi: float, on_set) -> QDoubleSpinBox:  # numeric field that commits on finish
        spin = QDoubleSpinBox()  # field
        spin.setDecimals(4)  # precision
        spin.setRange(lo, hi)  # range
        spin.setValue(value)  # value
        spin.editingFinished.connect(lambda: on_set(spin.value()) if spin.value() != value else None)  # commit only real changes
        return spin  # widget

    def _face_combo(self, faces: list[str], current: str, on_set) -> QComboBox:  # editable face picker
        combo = QComboBox()  # picker
        combo.setEditable(True)  # STEP faces can be typed
        combo.addItems(faces)  # known faces
        combo.setCurrentText(current)  # value
        combo.currentTextChanged.connect(lambda v: on_set(v) if v and v != current else None)  # commit
        return combo  # widget

    def _remove_button(self, listname: str, index: int) -> QPushButton:  # delete one item
        btn = QPushButton("Remove")  # button
        btn.clicked.connect(lambda: self.commit("Remove item", lambda: getattr(self.study, listname).pop(index)))  # one undo step
        return btn  # widget

    def _set_item(self, listname: str, index: int, key: str, value) -> None:  # change one field of a list item
        self.set_value(key, lambda: getattr(self.study, listname)[index].__setitem__(key, value))  # commit

    def _set_vec(self, listname: str, index: int, axis: int, value: float) -> None:  # change one vector component
        def apply() -> None:  # change
            vec = list(getattr(self.study, listname)[index]["vector"])  # copy
            vec[axis] = value  # set
            getattr(self.study, listname)[index]["vector"] = vec  # store
        self.set_value("load", apply)  # commit

    def _set_size(self, axis: int, value: float) -> None:  # change one box dimension
        def apply() -> None:  # change
            size = list(self.study.size_mm)  # copy
            size[axis] = value  # set
            self.study.size_mm = tuple(size)  # type: ignore[assignment]  # store
        self.set_value("size", apply)  # commit

    def _set_cells(self, axis: int, value: int) -> None:  # change one CFD cell count
        def apply() -> None:  # change
            cells = list(self.study.cfd_cells)  # copy
            cells[axis] = value  # set
            self.study.cfd_cells = tuple(cells)  # type: ignore[assignment]  # store
        if value != self.study.cfd_cells[axis]:  # real change
            self.set_value("cells", apply)  # commit

    def _set_vent(self, which: str, key: str, index: int | None, value) -> None:  # change a vent field
        def apply() -> None:  # change
            vent = getattr(self.study, which)  # record
            if index is None:  # face
                vent[key] = value  # set
            else:  # corner component
                vent[key] = list(vent[key])  # copy
                vent[key][index] = value  # set
        self.set_value(which, apply)  # commit

    def _choose_step(self) -> None:  # pick a STEP file inside the project
        start = str(self.ctx.project.folder / "cad")  # CAD folder
        path, _ = QFileDialog.getOpenFileName(self, "Choose STEP file", start, "STEP files (*.step *.stp)")  # dialog
        if not path:  # cancelled
            return  # nothing
        try:  # keep it project-relative when possible
            rel = str(Path(path).resolve().relative_to(self.ctx.project.folder.resolve()))  # relative path
        except ValueError:  # outside the project
            rel = path  # absolute
        self.set_value("STEP file", lambda: setattr(self.study, "step_file", rel))  # commit

    # ---- running -----------------------------------------------------------------------------------------
    def run(self, convergence: bool) -> None:  # start the solver in the background
        if self.worker is not None:  # already running
            return  # one heavy solver at a time
        st = studies.Study.from_dict(self.study.to_dict())  # frozen copy for the thread
        stamp = time.strftime("%Y%m%d-%H%M%S")  # run folder name
        workdir = self.ctx.project.folder / "runs" / "analysis" / f"{st.name.replace(' ', '_')}-{stamp}"  # runs/ keeps every run
        mem = float(self.ctx.settings.solver_ram_gb)  # solver memory share
        self.worker = StudyWorker(st, self.engines(), workdir, mem, convergence, self.ctx.project.folder)  # thread
        self.worker.line.connect(self.log.appendPlainText)  # live log
        self.worker.done.connect(self._finished)  # result
        self.run_btn.setEnabled(False)  # lock
        self.conv_btn.setEnabled(False)  # lock
        self.stop_btn.setEnabled(True)  # allow stop
        keep_alive(self.worker)  # the thread outlives the page if the page closes
        self.log.appendPlainText(f"Running {st.name} ({'convergence check' if convergence else 'single run'}) in {workdir}")  # note
        self.ctx.log(f"Analysis: started {st.name}")  # console
        self.worker.start()  # go

    def stop(self) -> None:  # ask the solver to stop
        if self.worker is not None:  # running
            self.worker.stop_requested = True  # flag
            self.log.appendPlainText("Stopping…")  # note

    def wait_for_run(self, timeout_ms: int = 600000) -> None:  # used by tests: block until the run ends
        if self.worker is not None:  # running
            self.worker.wait(timeout_ms)  # join the thread

    def _finished(self, result: StudyResult | None, conv) -> None:  # solver finished (UI thread)
        self.worker = None  # free
        self.run_btn.setEnabled(True)  # unlock
        self.conv_btn.setEnabled(True)  # unlock
        self.stop_btn.setEnabled(False)  # nothing to stop
        if conv is not None:  # convergence check
            values, verdict = conv  # outcome
            self.log.appendPlainText("Convergence: " + verdict)  # note
            def apply_conv() -> None:  # store on the study
                self.study.convergence = list(values)  # values
                self.study.convergence_note = verdict  # verdict
            self.set_value("convergence result", apply_conv)  # commit (undoable like any edit)
            self.curve.set_series("Key result per mesh level", {"value": (list(range(1, len(values) + 1)), values)})  # plot
        if result is None:  # nothing to show
            return  # done
        self.show_result(result)  # draw it

    def show_result(self, result: StudyResult) -> None:  # put a result on screen and in the project
        self.last_result = result  # keep
        self.log.appendPlainText(result.log[-4000:] if result.log else "")  # solver tail
        if not result.ok:  # failed
            self.status.setText(f"Run failed: {result.message}")  # say why
            self.ctx.report("Warning", f"Analysis: {result.message}", "analysis")  # Problems dock
            return  # nothing more
        st = self.study  # active study
        src = self.ctx.project.folder / st.step_file if st.geometry == "step" else None  # linked CAD
        def apply() -> None:  # store headline values on the study
            self.study.last_values = dict(result.values)  # values
            self.study.last_units = dict(result.units)  # units
            self.study.last_engine = result.engine  # engine
            self.study.last_limits = list(result.limits)  # limits
            self.study.step_hash = studies.file_hash(src) if src else ""  # CAD state when solved
        self.set_value("results", apply)  # commit
        run = Run(new_id("run"), "analysis", result.engine, result.fidelity, " | ".join(result.limits), result.summary(), result.files)  # run record
        self.ctx.project.model.add_run(run)  # shared model
        self.ctx.log(f"Analysis: {st.name} solved with {result.engine}: {result.summary()}")  # console
        self.field_pick.blockSignals(True)  # refill quietly
        self.field_pick.clear()  # empty
        self.field_pick.addItems(list(result.field_data))  # fields
        self.field_pick.blockSignals(False)  # back to normal
        self._show_field(self.field_pick.currentText())  # draw the first
        if result.history:  # residuals or curves
            log_y = st.kind == "cfd"  # residuals on a log scale
            series = {k: (list(range(1, len(v) + 1)), v) for k, v in result.history.items()}  # per field
            self.curve.set_series("Residuals" if log_y else "History", series, log_y)  # plot

    def _show_field(self, name: str) -> None:  # draw one result field
        r = self.last_result  # current result
        if not r or name not in r.field_data:  # nothing
            self.map.set_data("", {})  # clear
            return  # done
        self.map.set_data(FIELD_TITLES.get(name, name), r.field_data[name], r.points, r.grid)  # draw

    def _show_saved_results(self) -> None:  # results table and status line for the active study
        st = self.study  # active study
        hand = studies.hand_check(st)  # closed-form numbers
        hand_map = {"max_displacement_mm": hand.get("tip_deflection_mm"), "p99_von_mises_mpa": hand.get("root_stress_mpa"),  # matching names
                    "max_temperature_c": hand.get("max_temperature_c"), "pressure_drop_pa": hand.get("pressure_drop_pa")}  # more
        self.table.setRowCount(len(st.last_values))  # rows
        for row, (k, v) in enumerate(st.last_values.items()):  # each value
            h = hand_map.get(k)  # hand value
            unit = st.last_units.get(k, "")  # unit saved with the result
            for col, text in enumerate((k, f"{v:.4g}", f"{h:.4g}" if h is not None else "", unit)):  # cells
                self.table.setItem(row, col, QTableWidgetItem(text))  # cell
        stale = studies.is_out_of_date(st, self.ctx.project.folder)  # CAD changed?
        if st.last_values:  # solved before
            self.status.setText(f"Engine: {st.last_engine}. " + ("OUT OF DATE: the CAD file changed since this result. Run again. " if stale else "")  # state
                                + (f"Convergence: {st.convergence_note}" if st.convergence_note else "Mesh convergence not checked yet."))  # convergence
        else:  # never solved
            eng = self.engines()  # what is installed
            found = [n for n, p in (("Gmsh", eng.gmsh), ("CalculiX", eng.ccx), ("Elmer", eng.elmer), ("OpenFOAM", eng.foam.get("simpleFoam"))) if p]  # found engines
            self.status.setText("Not solved yet. Engines found: " + (", ".join(found) or "none (set paths in Settings)"))  # state

