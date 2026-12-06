"""Assembly part 2 of the Mechanical CAD workspace: geometric mates between picked faces and edges, joints with a drive slider and collision sweep, explode steps, patterns, mirror, replace, sub-assemblies and lightweight mode. Mixed into the CAD workspace; the geometry lives in engines/assembly_mates.py, assembly_structure.py and assembly_view.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # snapshots for rollback
from pathlib import Path  # files

from PySide6.QtCore import Qt  # slider orientation
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget,
                               QCheckBox)  # panel and generic form

from ..engines import assembly as asm  # data model
from ..engines import assembly_mates as am  # mate solver
from ..engines import assembly_structure as ast  # sub-assemblies, patterns
from ..engines import assembly_view as av  # explode, cache
from ..engines import features as ftr  # errors

MATE_CHOICES = ["coincident", "concentric", "parallel", "perpendicular", "angle", "distance", "lock", "hinge", "slider"]  # shown in the mate form


class AssemblyMotionMixin:  # methods added to the CAD workspace
    # ---- state ---------------------------------------------------------------------------
    def _init_assembly_motion(self) -> None:  # runtime state
        self._asm_cache = av.ComponentCache()  # placed shapes and meshes per component
        self._asm_shapes: dict = {}  # source key -> (signature, shape)
        self.assembly_report = am.SolveReport()  # last solve
        self.explode_progress = 0.0  # 0 = assembled, n = all n steps done
        self.last_motion = None  # last sweep result
        self.last_path = None  # last continuous sweep result
        self.lod_eye = None  # camera position for level of detail (None = every component at full detail)
        self._asm_panel = None  # created on first use

    def assembly_cost_text(self) -> str:  # numbers of the last redraw
        return self._asm_cache.stats.text() + ". " + av.LIMITS  # with limits

    # ---- helpers -------------------------------------------------------------------------
    def _asm_edit(self, what: str, change) -> bool:  # run a change on the assembly; undo it completely when the solve fails
        snap = copy.deepcopy(self.assembly)  # for rollback
        try:  # report, do not raise
            change()  # edit
            ok = self._refresh_assembly()  # solve and place
        except ftr.FeatureError as exc:  # clear message from the engines
            self.ctx.report("Error", f"CAD: Assembly: {exc}", "cad")  # Problems tab
            ok = False  # failed
        if not ok:  # put back
            self.assembly = snap  # old state
            self._refresh_assembly(quiet=True)  # solve it again
            return False  # refused
        self._after_assembly_change(what)  # save and redraw
        for note in self.assembly_report.redundant:  # over-defined but consistent
            self.ctx.report("Warning", f"Assembly: {note}", "cad")  # Problems tab
        return True  # done

    def _ref_from_pick(self, pick) -> tuple[str, dict]:  # (component, mate reference) of a viewport pick; the pick is on the placed shape, the reference is stored on the unplaced shape
        if pick.key not in self._asm_local:  # not a component
            raise ftr.FeatureError("Pick faces or edges on assembly components (the chassis and the board cannot be mated)")  # clear error
        topo = am.topology_of(self._asm_local[pick.key])  # unplaced numbering (a rigid move keeps the order)
        placed = self._topos.get(pick.key)  # numbering of what is drawn
        items = topo.faces if pick.kind == "face" else topo.edges  # candidates
        if pick.index >= len(items) or (placed is not None and (placed.faces if pick.kind == "face" else placed.edges)[pick.index].type != items[pick.index].type):  # numbering differs
            raise ftr.FeatureError(f"Could not match the picked {pick.kind} to the component's own geometry; pick it again")  # clear error
        return pick.key, am.pick_ref(topo, pick.kind, pick.index)  # reference

    def _ask_values(self, title: str, fields: list) -> dict | None:  # small form; fields are (key, label, kind, default, choices): kind "choice", "float" or "bool". Tests replace this.
        dlg = QDialog(self)  # dialog
        dlg.setWindowTitle(title)  # title
        form = QFormLayout(dlg)  # rows
        widgets = {}  # key -> widget
        for key, label, kind, default, choices in fields:  # each field
            if kind == "choice":  # list
                w = QComboBox()  # combo
                w.addItems(list(choices))  # items
                w.setCurrentText(str(default))  # default
            elif kind == "bool":  # tick
                w = QCheckBox()  # box
                w.setChecked(bool(default))  # default
            else:  # number
                w = QDoubleSpinBox()  # spin
                w.setRange(-1e6, 1e6)  # wide
                w.setDecimals(4)  # precise
                w.setValue(float(default))  # default
            widgets[key] = (kind, w)  # keep
            form.addRow(label, w)  # row
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        bb.accepted.connect(dlg.accept)  # ok
        bb.rejected.connect(dlg.reject)  # cancel
        form.addRow(bb)  # add
        if not dlg.exec():  # cancelled
            return None  # nothing
        return {k: (w.currentText() if kind == "choice" else w.isChecked() if kind == "bool" else w.value()) for k, (kind, w) in widgets.items()}  # values

    # ---- geometric mates -----------------------------------------------------------------
    def geo_mate_tool(self) -> bool:  # ribbon Assembly > Geometric mate: pick two faces or edges first
        sel = self.view.selection  # picks
        if len(sel) < 2:  # need two
            self.ctx.report("Warning", "Geometric mate: pick a face or edge on each of two components first (Ctrl+click for the second).", "cad")  # explain
            return False  # stop
        v = self._ask_values("Geometric mate", [("kind", "Mate", "choice", "coincident", MATE_CHOICES), ("value", "Distance (mm) or angle (deg)", "float", 0.0, None), ("flip", "Faces face the same way", "bool", False, None)])  # form
        return bool(v) and self.add_mate_from_picks(v["kind"], value=v["value"], flip=v["flip"])  # add

    def add_mate_from_picks(self, kind: str, **kw) -> bool:  # mate between the first two picks (the first component stays, the second moves)
        sel = self.view.selection  # picks
        if len(sel) < 2:  # need two
            self.ctx.report("Warning", "Mate: pick two faces or edges first.", "cad")  # explain
            return False  # stop
        try:  # references
            a, ra = self._ref_from_pick(sel[0])  # first
            b, rb = self._ref_from_pick(sel[1])  # second
        except ftr.FeatureError as exc:  # not mateable
            self.ctx.report("Error", f"CAD: Mate: {exc}", "cad")  # Problems tab
            return False  # refused
        return self.add_geo_mate(kind, a, b, ra, rb, **kw)  # add

    def add_rule_mate(self, kind: str, a: str, b: str, rule_a: str, rule_b: str, **kw) -> bool:  # mate by rule (top, bottom, axis_z, centre, ...), no picking
        try:  # rules may be unknown
            ra, rb = am.rule_ref(rule_a), am.rule_ref(rule_b)  # references
        except ftr.FeatureError as exc:  # unknown rule
            self.ctx.report("Error", f"CAD: Mate: {exc}", "cad")  # Problems tab
            return False  # refused
        return self.add_geo_mate(kind, a, b, ra, rb, **kw)  # add

    def add_geo_mate(self, kind: str, a: str, b: str, ref_a: dict | None, ref_b: dict | None, value: float = 0.0, flip: bool = False, name: str = "", lo: float | None = None, hi: float | None = None) -> bool:  # add one geometric mate and solve; refused (and undone) when it conflicts
        if kind not in am.GEOMETRIC_KINDS or kind in am.LINK_KINDS:  # not a geometric kind
            self.ctx.report("Error", f"CAD: Mate: '{kind}' is not a geometric mate", "cad")  # Problems tab
            return False  # refused
        mate = asm.Mate(kind, a, b, ref_a=ref_a, ref_b=ref_b, value=value, flip=flip, name=name, lo=lo, hi=hi)  # new mate
        n = len(self.assembly.mates) + 1  # its number
        ok = self._asm_edit(f"Mate {kind}: {b} to {a}", lambda: self.assembly.mates.append(mate))  # solve
        if ok:  # tell the freedom left
            self.ctx.log(f"Assembly: mate {n}. {self.assembly_report.text()}. {asm.LIMITS}")  # console
        return ok  # result

    def add_link(self, kind: str, joint_a: str, joint_b: str, ratio: float) -> bool:  # gear or rack-pinion between two named joints
        if kind not in am.LINK_KINDS:  # unknown
            self.ctx.report("Error", f"CAD: Mate: '{kind}' is not a gear or rack-pinion link", "cad")  # Problems tab
            return False  # refused
        comp = self.assembly.find(am.joint(self.assembly, joint_a).b)  # any component for the record
        link = asm.Mate(kind, am.joint(self.assembly, joint_a).a, comp.name, link_a=joint_a, link_b=joint_b, ratio=ratio)  # link record
        return self._asm_edit(f"{kind.replace('_', ' ').capitalize()} {joint_a} -> {joint_b} (ratio {ratio:g})", lambda: self.assembly.mates.append(link))  # solve

    def suppress_mate(self, index: int, suppressed: bool = True) -> bool:  # switch a mate off or on without deleting it
        def change() -> None:  # edit
            self.assembly.mates[index].suppressed = suppressed  # flag
        return self._asm_edit(f"Mate {index + 1} {'suppressed' if suppressed else 'restored'}", change)  # solve

    # ---- joints: drive and sweep ---------------------------------------------------------------
    def joints(self) -> list:  # named hinges and sliders
        return [m for m in self.assembly.mates if m.kind in am.JOINT_KINDS and m.name and not m.suppressed]  # joints

    def drive_joint(self, name: str, value: float, save: bool = True) -> float:  # move a joint to a value (limits and links apply); returns the value used
        snap = copy.deepcopy(self.assembly)  # for rollback
        try:  # solve may fail
            used, clamped, rep = am.drive(self.assembly, self._asm_local, name, value)  # move in safe steps
            self._asm_placed = self._asm_cache.placed(self.assembly, self._asm_local)  # place changed components only
        except ftr.FeatureError as exc:  # failed
            self.assembly = snap  # old state
            self._refresh_assembly(quiet=True)  # restore
            self.ctx.report("Error", f"CAD: Drive: {exc}", "cad")  # Problems tab
            return am.joint(self.assembly, name).value  # unchanged
        self.assembly_report = rep  # freedom
        if clamped:  # stopped at a limit
            self.ctx.log(f"Assembly: {name} stopped at its limit, value {used:g}.")  # console
        if save:  # write the file
            self._after_assembly_change(f"{name} = {used:g}")  # save and redraw
        else:  # dragging: redraw only
            self._redraw()  # picture
        return used  # value

    def sweep_motion(self, name: str, v0: float, v1: float, steps: int = 20, ignore: list | None = None) -> am.MotionResult:  # move a joint between two values and check interference at every stop
        res = am.sweep(self.assembly, self._asm_local, name, v0, v1, steps, set(tuple(p) for p in (ignore or [])))  # sweep (state restored)
        self.last_motion = res  # for tests and the panel
        self._refresh_assembly(quiet=True)  # back to the saved state
        if res.first_collision is None:  # clear
            self.ctx.log(f"Motion: {name} {v0:g} to {v1:g} in {steps} steps: no interference. {res.note}")  # console
        else:  # clash
            pairs = sorted({f"{h.a}/{h.b}" for s in res.samples for h in s.overlaps})  # which
            self.ctx.report("Warning", f"Motion: {name} first collides at {res.first_collision:g} ({', '.join(pairs)}). {res.note}", "cad")  # Problems tab
        return res  # result

    def sweep_continuous(self, name: str, v0: float, v1: float, coarse_steps: int = 12, ignore: list | None = None):  # sweep with adaptive steps and swept boxes; finds the first contact value to 0.1 (degree or mm)
        from ..engines import assembly_sweep as sw  # continuous check
        res = sw.sweep_path(self.assembly, self._asm_local, name, v0, v1, coarse_steps, set(tuple(p) for p in (ignore or [])))  # state restored
        self.last_path = res  # for tests and the panel
        self._refresh_assembly(quiet=True)  # back to the saved state
        if res.first_contact is None:  # clear
            self.ctx.log(f"Motion: {res.text()}. {res.note}")  # console
        else:  # contact
            self.ctx.report("Warning", f"Motion: {res.text()}. {res.note}", "cad")  # Problems tab
        return res  # result

    # ---- explode ---------------------------------------------------------------------------
    def explode_editor(self) -> bool:  # ribbon Assembly > Explode editor: show the panel
        return self.motion_panel_tool()  # same panel

    def add_explode_step(self, name: str, components: list[str], direction, distance: float) -> bool:  # append an explode step
        try:  # validate
            av.add_explode_step(self.assembly, name, components, direction, distance)  # engine
        except ftr.FeatureError as exc:  # bad input
            self.ctx.report("Error", f"CAD: Explode: {exc}", "cad")  # Problems tab
            return False  # refused
        self._after_assembly_change(f"Explode step '{name}'")  # save and redraw
        self._sync_panel()  # slider range
        return True  # done

    def remove_explode_step(self, index: int) -> bool:  # delete a step
        if not 0 <= index < len(self.assembly.explode_steps):  # outside
            return False  # nothing
        gone = self.assembly.explode_steps.pop(index)  # remove
        self.explode_progress = min(self.explode_progress, float(len(self.assembly.explode_steps)))  # keep in range
        self._after_assembly_change(f"Removed explode step '{gone.name}'")  # save and redraw
        self._sync_panel()  # slider range
        return True  # done

    def set_explode_progress(self, t: float) -> None:  # show the assembly exploded by t steps (animation slider)
        self.explode_progress = max(0.0, min(float(len(self.assembly.explode_steps)), t))  # clamped
        self._redraw()  # picture (meshes come from the cache)

    # ---- patterns, mirror, replace -----------------------------------------------------------------
    def add_linear_pattern(self, seed: str, count: int, dx: float, dy: float, dz: float) -> bool:  # repeat a component along a vector
        return self._asm_edit(f"Linear pattern of {seed} x{count}", lambda: ast.add_linear_pattern(self.assembly, seed, count, dx, dy, dz))  # solve

    def add_circular_pattern(self, seed: str, count: int, axis=(0.0, 0.0, 1.0), centre=(0.0, 0.0, 0.0), angle: float = 360.0) -> bool:  # repeat a component round an axis
        return self._asm_edit(f"Circular pattern of {seed} x{count}", lambda: ast.add_circular_pattern(self.assembly, seed, count, axis, centre, angle))  # solve

    def component_pattern_tool(self) -> bool:  # ribbon Assembly > Pattern
        names = [c.name for c in self.assembly.components if not c.mirror_of and not c.group]  # seeds
        if not names:  # nothing
            self.ctx.report("Warning", "Pattern: insert a component first.", "cad")  # explain
            return False  # stop
        v = self._ask_values("Component pattern", [("seed", "Component", "choice", names[0], names), ("kind", "Pattern", "choice", "linear", ["linear", "circular"]), ("count", "Instances (with the seed)", "float", 3, None),
                                                   ("dx", "Linear: spacing x (mm)", "float", 20.0, None), ("dy", "Linear: spacing y (mm)", "float", 0.0, None), ("dz", "Linear: spacing z (mm)", "float", 0.0, None),
                                                   ("angle", "Circular: total angle (deg), about the z axis through the origin", "float", 360.0, None)])  # form
        if not v:  # cancelled
            return False  # nothing
        if v["kind"] == "linear":  # shifted
            return self.add_linear_pattern(v["seed"], int(v["count"]), v["dx"], v["dy"], v["dz"])  # add
        return self.add_circular_pattern(v["seed"], int(v["count"]), angle=v["angle"])  # add

    def mirror_component_tool(self) -> bool:  # ribbon Assembly > Mirror component
        names = [c.name for c in self.assembly.components if not c.mirror_of]  # sources
        if not names:  # nothing
            self.ctx.report("Warning", "Mirror: insert a component first.", "cad")  # explain
            return False  # stop
        v = self._ask_values("Mirror component", [("name", "Component", "choice", names[0], names), ("plane", "Mirror plane", "choice", "yz", ["yz", "xz", "xy"]), ("offset", "Plane position along its normal (mm)", "float", 0.0, None)])  # form
        return bool(v) and self.mirror_component(v["name"], v["plane"], v["offset"])  # add

    def mirror_component(self, name: str, plane: str, offset: float = 0.0) -> bool:  # add a mirror image of a component
        return self._asm_edit(f"Mirrored {name} in the {plane} plane", lambda: ast.mirror_component(self.assembly, name, plane, offset))  # solve

    def replace_component_tool(self) -> bool:  # ribbon Assembly > Replace component
        names = [c.name for c in self.assembly.components if not c.mirror_of]  # candidates
        sources = self._component_sources()  # choices
        if not names or not sources:  # nothing
            self.ctx.report("Warning", "Replace: insert a component and make another part to replace it with first.", "cad")  # explain
            return False  # stop
        v = self._ask_values("Replace component", [("name", "Component", "choice", names[0], names), ("source", "New part", "choice", next(iter(sources)), list(sources))])  # form
        return bool(v) and self.replace_component(v["name"], v["source"])  # replace

    def replace_component(self, name: str, source_label: str) -> bool:  # swap the part behind a component; refused when its mates cannot find their faces on the new part
        sources = self._component_sources()  # choices
        if source_label not in sources:  # unknown
            self.ctx.report("Warning", f"Replace: '{source_label}' is not available", "cad")  # explain
            return False  # stop
        try:  # load the new part
            shape = self._local_shape(sources[source_label])  # shape
        except ftr.FeatureError as exc:  # missing file
            self.ctx.report("Error", f"CAD: Replace: {exc}", "cad")  # Problems tab
            return False  # refused
        def change() -> None:  # edit
            problems = ast.replace_component(self.assembly, name, sources[source_label], shape, self._asm_local)  # swap
            if problems:  # picks lost
                raise ftr.FeatureError("the new part does not have what these mates were attached to: " + "; ".join(problems))  # refused
        return self._asm_edit(f"Replaced {name} by {source_label}", change)  # solve

    # ---- sub-assemblies and lightweight --------------------------------------------------------------
    def sub_assembly_tool(self) -> bool:  # ribbon Assembly > Sub-assembly: save the current assembly as a sub-assembly file and insert it
        if not self.assembly.components:  # nothing
            self.ctx.report("Warning", "Sub-assembly: insert components first.", "cad")  # explain
            return False  # stop
        v = self._ask_values("Sub-assembly", [("name", "Save the current assembly as (file name)", "choice", "sub1", ["sub1", "sub2", "sub3"])])  # form
        return bool(v) and self.save_as_sub_assembly(v["name"])  # save

    def save_as_sub_assembly(self, name: str) -> bool:  # write the current assembly to cad/<name>.asm.json so it can be inserted into other assemblies
        rel = f"cad/{name}.asm.json"  # file
        asm.save_assembly(self.ctx.project.path(rel), self.assembly)  # copy
        self.ctx.log(f"Assembly: saved {len(self.assembly.components)} components as sub-assembly {rel}.")  # console
        return True  # done

    def insert_sub_assembly(self, rel: str, x: float = 0.0, y: float = 0.0, z: float = 0.0) -> bool:  # use a saved assembly as one component; cycles are refused
        host = "cad/assembly.json"  # this assembly's file
        try:  # cycle check
            ast.check_insert(host, rel, lambda r: self.ctx.project.path(r))  # engine
        except ftr.FeatureError as exc:  # cycle or missing
            self.ctx.report("Error", f"CAD: Sub-assembly: {exc}", "cad")  # Problems tab
            return False  # refused
        base = Path(rel).name.replace(".asm.json", "").replace(".json", "")  # short name
        comp = asm.Component(self.assembly.unique_name(base), ast.sub_key(rel), x, y, z)  # component
        return self._asm_edit(f"Inserted sub-assembly {rel} as {comp.name}", lambda: self.assembly.components.append(comp))  # solve

    def lightweight_tool(self) -> bool:  # ribbon Assembly > Lightweight: toggle box display for all components
        on = not all(c.lightweight for c in self.assembly.components)  # switch everyone
        return self.set_lightweight(on)  # apply

    def set_level_of_detail(self, eye) -> bool:  # draw far components with a coarse mesh or a box by their apparent size seen from eye (x, y, z mm); None switches it off
        self.lod_eye = None if eye is None else tuple(float(v) for v in eye)  # remember
        self._after_assembly_change("Level of detail " + ("off" if eye is None else f"from {self.lod_eye}"))  # redraw
        self.ctx.log("Assembly cost: " + self.assembly_cost_text())  # numbers
        return True  # done

    def set_lightweight(self, on: bool, names: list[str] | None = None) -> bool:  # draw components as boxes (True) or resolve their meshes (False)
        for c in self.assembly.components:  # each
            if names is None or c.name in names:  # chosen
                c.lightweight = on  # flag
        self._after_assembly_change("Lightweight display " + ("on" if on else "off"))  # save and redraw
        self.ctx.log("Assembly cost: " + self.assembly_cost_text())  # numbers
        return True  # done

    # ---- panel -----------------------------------------------------------------------------------
    def motion_panel_tool(self) -> bool:  # ribbon Assembly > Drive joints / Explode editor: show or hide the panel under the view
        if self._asm_panel is None:  # build once
            self._asm_panel = self._build_asm_panel()  # widgets
            self.canvas_layout.addWidget(self._asm_panel)  # under the viewport
        self._asm_panel.setVisible(not self._asm_panel.isVisible())  # toggle
        self._sync_panel()  # current values
        return True  # done

    def _build_asm_panel(self) -> QWidget:  # joint drive and explode controls
        box = QWidget()  # container
        col = QVBoxLayout(box)  # rows
        col.setContentsMargins(6, 2, 6, 2)  # tight
        row = QHBoxLayout()  # joint row
        self.joint_combo = QComboBox()  # joints
        self.joint_slider = QSlider(Qt.Horizontal)  # drive slider, tenths of a degree or mm
        self.joint_label = QLabel("")  # value
        self.sweep_button = QPushButton("Check motion")  # sweep over the full range
        self.joint_combo.currentTextChanged.connect(lambda _t: self._sync_joint_slider())  # follow the choice
        self.joint_slider.valueChanged.connect(self._joint_slider_moved)  # drive
        self.sweep_button.clicked.connect(self._sweep_clicked)  # sweep
        for w in (QLabel("Joint"), self.joint_combo, self.joint_slider, self.joint_label, self.sweep_button):  # lay out
            row.addWidget(w, 1 if w is self.joint_slider else 0)  # slider stretches
        col.addLayout(row)  # add
        row2 = QHBoxLayout()  # explode row
        self.explode_slider = QSlider(Qt.Horizontal)  # hundredths of a step
        self.explode_label = QLabel("")  # which step
        self.explode_slider.valueChanged.connect(lambda v: self.set_explode_progress(v / 100.0))  # animate
        for w in (QLabel("Explode"), self.explode_slider, self.explode_label):  # lay out
            row2.addWidget(w, 1 if w is self.explode_slider else 0)  # slider stretches
        col.addLayout(row2)  # add
        self.cost_label = QLabel("")  # cost numbers
        col.addWidget(self.cost_label)  # add
        return box  # panel

    def _sync_panel(self) -> None:  # refresh panel contents after the assembly changed
        if self._asm_panel is None:  # not built
            return  # nothing
        names = [m.name for m in self.joints()]  # joints
        if names != [self.joint_combo.itemText(i) for i in range(self.joint_combo.count())]:  # changed
            self.joint_combo.blockSignals(True)  # no drive
            self.joint_combo.clear()  # reset
            self.joint_combo.addItems(names)  # fill
            self.joint_combo.blockSignals(False)  # listen again
        self._sync_joint_slider()  # range and value
        n = len(self.assembly.explode_steps)  # steps
        self.explode_slider.blockSignals(True)  # no redraw
        self.explode_slider.setRange(0, n * 100)  # hundredths of a step
        self.explode_slider.setValue(int(self.explode_progress * 100))  # position
        self.explode_slider.blockSignals(False)  # listen again
        self.explode_label.setText(f"{n} steps: " + ", ".join(s.name for s in self.assembly.explode_steps) if n else "no explode steps")  # text
        self.cost_label.setText(self._asm_cache.stats.text())  # cost numbers

    def _sync_joint_slider(self) -> None:  # range of the slider from the joint's limits
        names = [m.name for m in self.joints()]  # joints
        name = self.joint_combo.currentText()  # chosen
        self.joint_slider.setEnabled(name in names)  # nothing to drive
        if name not in names:  # none
            self.joint_label.setText("no named hinge or slider")  # text
            return  # done
        j = am.joint(self.assembly, name)  # joint
        lo = j.lo if j.lo is not None else (-180.0 if j.kind == "hinge" else -100.0)  # shown range
        hi = j.hi if j.hi is not None else (180.0 if j.kind == "hinge" else 100.0)  # shown range
        self.joint_slider.blockSignals(True)  # no drive
        self.joint_slider.setRange(int(lo * 10), int(hi * 10))  # tenths
        self.joint_slider.setValue(int(round(j.value * 10)))  # position
        self.joint_slider.blockSignals(False)  # listen again
        self.joint_label.setText(f"{j.value:.1f} {'deg' if j.kind == 'hinge' else 'mm'}")  # value

    def _joint_slider_moved(self, v: int) -> None:  # the user drags the slider
        name = self.joint_combo.currentText()  # chosen joint
        if not name:  # none
            return  # nothing
        used = self.drive_joint(name, v / 10.0, save=False)  # drive
        j = am.joint(self.assembly, name)  # joint
        self.joint_label.setText(f"{used:.1f} {'deg' if j.kind == 'hinge' else 'mm'}")  # value
        self.cost_label.setText(self._asm_cache.stats.text())  # numbers

    def _sweep_clicked(self) -> None:  # run a collision sweep over the whole range of the chosen joint
        name = self.joint_combo.currentText()  # chosen joint
        if not name:  # none
            return  # nothing
        j = am.joint(self.assembly, name)  # joint
        lo = j.lo if j.lo is not None else (-180.0 if j.kind == "hinge" else 0.0)  # start
        hi = j.hi if j.hi is not None else (180.0 if j.kind == "hinge" else 100.0)  # end
        self.sweep_continuous(name, lo, hi, 12)  # check along the whole path, not only at stops
