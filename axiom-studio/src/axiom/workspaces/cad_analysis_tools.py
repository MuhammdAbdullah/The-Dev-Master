"""Engineering analysis hooks of the Mechanical CAD workspace: simulation advisor (pre-filled Analysis study), motion study timeline with a play/scrub slider, and the Evaluate extras (section properties, wall thickness, draft and undercut, mass table, model check). Mixed into the CAD workspace; the maths lives in engines/sim_advisor.py, engines/motion.py and engines/evaluate.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles
from pathlib import Path  # files

from PySide6.QtCore import Qt, QTimer  # slider and play timer
from PySide6.QtGui import QColor  # table colours
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QInputDialog, QLabel, QPushButton, QSlider, QTableWidget, QTableWidgetItem,  # widgets
                               QVBoxLayout, QWidget)  # more widgets

from ..engines import assembly as asm  # components
from ..engines import cad  # STEP export and densities
from ..engines import evaluate as ev  # evaluate tools
from ..engines import features as ftr  # errors
from ..engines import motion as mo  # motion study
from ..engines import sim_advisor as adv  # simulation advisor
from ..engines import studies  # analysis studies

ADVISOR_STUDY = "CAD part static"  # name of the study the advisor writes (replaced on every run, never duplicated)
BAND_COLOURS = ["#D64545", "#E8923B", "#E3C94A", "#6FBF73", "#4C9BD6", "#B0B6BF"]  # thin to thick, then not measured


class AnalysisToolsMixin:  # methods added to the CAD workspace
    # ---- state ---------------------------------------------------------------------------
    def _init_analysis_tools(self) -> None:  # saved motion timeline and panel state
        self.timeline = mo.load_timeline(self.ctx.project.path("cad/motion.json"))  # keyframes
        self.motion_result: mo.MotionResult | None = None  # last interference run
        self.last_proposal: adv.Proposal | None = None  # last advisor proposal
        self.last_report: dict | None = None  # last Evaluate report (title, headers, rows, notes)
        self._motion_panel: QWidget | None = None  # slider panel, built on first use
        self._motion_timer = QTimer(self)  # play timer
        self._motion_timer.timeout.connect(self._motion_tick)  # advance one frame
        self._report_dialog: QDialog | None = None  # open report window

    # ---- shared helpers ------------------------------------------------------------------
    def _need_part(self, tool: str):  # the feature part, or None with a message
        if self.part_shape is None:  # nothing modelled
            self.ctx.report("Warning", f"{tool}: build a part first (sketch, Extrude).", "cad")  # explain
            return None  # stop
        return self.part_shape  # shape

    def _part_density(self) -> float:  # kg/m3 of the part's material
        return cad.DENSITIES.get(getattr(self.params, "material", "PLA"), 1240.0)  # density

    def _part_shift(self) -> tuple[float, float, float]:  # where _redraw draws the part (beside the chassis when there is one)
        return ((self.params.length / 2 + 40.0) if self.result is not None else 0.0, 0.0, 0.0)  # offset

    def _ask_number(self, title: str, label: str, value: float, lo: float = -1e6, hi: float = 1e6) -> float | None:  # a number dialog (tests replace this)
        v, ok = QInputDialog.getDouble(self, title, label, value, lo, hi, 3)  # ask
        return v if ok else None  # value or cancel

    def _show_report(self, title: str, headers: list[str], rows: list[list], notes: list[str]) -> None:  # table window with notes (kept in last_report for tests)
        self.last_report = {"title": title, "headers": headers, "rows": rows, "notes": notes}  # remember
        dlg = QDialog(self)  # non-modal window
        dlg.setWindowTitle(title)  # title
        lay = QVBoxLayout(dlg)  # layout
        table = QTableWidget(len(rows), len(headers))  # table
        table.setHorizontalHeaderLabels(headers)  # columns
        for r, row in enumerate(rows):  # each row
            for c, cell in enumerate(row):  # each cell
                table.setItem(r, c, QTableWidgetItem(str(cell)))  # text
        table.resizeColumnsToContents()  # fit
        lay.addWidget(table)  # add
        note = QLabel("\n".join(notes))  # limits and remarks
        note.setWordWrap(True)  # wrap
        lay.addWidget(note)  # add
        dlg.resize(760, 380)  # size
        dlg.show()  # not modal
        self._report_dialog = dlg  # keep alive

    # ---- simulation advisor ----------------------------------------------------------------
    def simulation_advisor_tool(self) -> adv.Proposal | None:  # ribbon Evaluate > Simulation advisor
        return self.advise_simulation(open_analysis=False)  # prepare the study

    def advise_simulation(self, force_n: float = adv.DEFAULT_FORCE_N, open_analysis: bool = False, quiet: bool = False) -> adv.Proposal | None:  # propose supports, loads, material and mesh, and write the study into the project's Analysis studies
        shape = self._need_part("Simulation advisor")  # part
        if shape is None:  # nothing
            return None  # stop
        topo = self._topos.get("part")  # numbering used by the viewport (same as the engine's)
        picks = {"fixed": [], "load": []}  # user choice from the clicked faces: first is fixed, the rest are loaded
        faces = [p.index for p in self.view.selection if p.key == "part" and p.kind == "face"]  # clicked faces
        if len(faces) >= 2:  # support and load picked
            picks = {"fixed": faces[:1], "load": faces[1:]}  # first fixed, others loaded
        p = adv.propose_static(shape, getattr(self.params, "material", "Steel"), picks, force_n, topo)  # proposal
        step = self.ctx.project.path("cad/part.step")  # linked CAD file
        step.parent.mkdir(parents=True, exist_ok=True)  # folder
        cad.occt_write_step(shape, step)  # export for Gmsh
        st = adv.to_study(p, "cad/part.step", ADVISOR_STUDY)  # pre-filled study
        store = self.ctx.project.path("analysis/studies.json")  # Analysis studies
        saved = [s for s in studies.load_studies(store) if s.name != ADVISOR_STUDY]  # keep the others, replace ours
        studies.save_studies(saved + [st], store)  # write
        self.last_proposal, self.advisor_study = p, st  # for tests and the status line
        if not quiet:  # tell the user
            for f in p.fixtures:  # supports
                self.ctx.log(f"Simulation advisor: fixed face {f.face + 1}: {f.why}.")  # console
            for ld in p.loads:  # loads
                self.ctx.log(f"Simulation advisor: {ld.kind} load: {ld.why}.")  # console
            for h in p.hints + ([p.material_note] if p.material_note else []):  # hints
                self.ctx.log(f"Simulation advisor: {h}")  # console
            self.ctx.log(f"Simulation advisor: study '{ADVISOR_STUDY}' ({p.rule} rule, {p.material}, {p.mesh_size_mm:g} mm elements) is in Analysis. " + " ".join(p.limits))  # limits on every number
            if not p.complete:  # missing pieces
                self.ctx.report("Warning", "Simulation advisor: could not guess both a support and a load; pick two faces (first the fixed one, then the loaded one) and run it again.", "cad")  # explain
        if open_analysis:  # go there
            self.ctx.open_in.emit("analysis")  # switch workspace
        return p  # proposal

    # ---- evaluate extras -------------------------------------------------------------------
    def section_properties_tool(self) -> ev.SectionProps | None:  # ribbon Evaluate > Section properties
        shape = self._need_part("Section properties")  # part
        if shape is None:  # nothing
            return None  # stop
        z0, z1 = ftr.bbox(shape)[2], ftr.bbox(shape)[5]  # height range
        at = self._ask_number("Section properties", "Cut by the plane z = (mm)", (z0 + z1) / 2.0, z0 - 1e-6, z1 + 1e-6)  # ask
        return None if at is None else self.section_properties("z", at)  # compute

    def section_properties(self, axis: str = "z", at: float = 0.0) -> ev.SectionProps | None:  # area, centroid and second moments of the cut
        shape = self._need_part("Section properties")  # part
        if shape is None:  # nothing
            return None  # stop
        try:  # kernel may refuse
            s = ev.section_properties(shape, axis, at)  # compute
        except ftr.FeatureError as exc:  # bad plane
            self.ctx.report("Error", f"CAD: Section properties: {exc}", "cad")  # Problems tab
            return None  # failed
        rows = [["Area", f"{s.area:.4f}", "mm²"], ["Centroid", f"({s.centroid[0]:.4f}, {s.centroid[1]:.4f}, {s.centroid[2]:.4f})", "mm"],  # table
                [f"I about {s.u_axis}-parallel axis (through centroid)", f"{s.iu:.4f}", "mm⁴"], [f"I about {s.v_axis}-parallel axis (through centroid)", f"{s.iv:.4f}", "mm⁴"],
                ["Product of inertia", f"{s.iuv:.4f}", "mm⁴"], ["Principal moments", f"{s.principal[0]:.4f} and {s.principal[1]:.4f}", "mm⁴"],
                ["Angle of the axis of the larger moment", f"{s.principal_angle_deg:.2f}", f"deg from the {s.u_axis} axis"], ["Polar moment J", f"{s.polar:.4f}", "mm⁴"],
                ["Radii of gyration", f"{s.radius_gyration[0]:.4f} and {s.radius_gyration[1]:.4f}", "mm"]]  # rows
        self._show_report(f"Section properties, plane {axis} = {at:g} mm", ["Property", "Value", "Unit"], rows, [s.limits])  # window
        self.ctx.log(f"Section {axis} = {at:g} mm: area {s.area:.3f} mm², centroid ({s.centroid[0]:.3f}, {s.centroid[1]:.3f}, {s.centroid[2]:.3f}). {s.limits}")  # console with limits
        self.last_section = s  # for tests
        return s  # result

    def thickness_tool(self, show: bool = True, thin_below_mm: float | None = None) -> ev.ThicknessResult | None:  # ribbon Evaluate > Thickness
        shape = self._need_part("Thickness analysis")  # part
        if shape is None:  # nothing
            return None  # stop
        try:  # may fail on open surfaces
            r = ev.thickness_analysis(shape)  # estimate
        except ftr.FeatureError as exc:  # no wall
            self.ctx.report("Error", f"CAD: Thickness analysis: {exc}", "cad")  # Problems tab
            return None  # failed
        edges = [r.min_mm * 1.25, r.min_mm * 2.0, r.min_mm * 4.0, r.min_mm * 8.0] if thin_below_mm is None else [thin_below_mm, thin_below_mm * 2, thin_below_mm * 4, thin_below_mm * 8]  # colour bands
        if show:  # coloured display
            self.view.clear()  # replace the picture (Clear analysis display or a rebuild brings it back)
            shift = self._part_shift()  # same offset as the normal drawing
            for k, tris in enumerate(ev.thickness_bands(r, edges)):  # one body per band
                if tris:  # not empty
                    self.view.add_body(tris, BAND_COLOURS[k], shift)  # coloured patch
        legend = [f"red: thinner than {edges[0]:.2f} mm", f"orange: up to {edges[1]:.2f} mm", f"yellow: up to {edges[2]:.2f} mm", f"green: up to {edges[3]:.2f} mm", "blue: thicker", "grey: not measured"]  # legend
        rows = [["Thinnest wall", f"{r.min_mm:.3f}", "mm"], ["Where", f"({r.min_point[0]:.2f}, {r.min_point[1]:.2f}, {r.min_point[2]:.2f}), face {r.min_face + 1}", "mm"],  # table
                ["Largest measurement", f"{r.max_mm:.3f}", "mm"], ["Triangles measured", f"{r.sampled}", ""]]  # rows
        self._show_report("Wall thickness (ray estimate)", ["Result", "Value", "Unit"], rows, ["Colours: " + "; ".join(legend), r.limits])  # window
        self.ctx.log(f"Thickness: thinnest wall about {r.min_mm:.3f} mm near ({r.min_point[0]:.1f}, {r.min_point[1]:.1f}, {r.min_point[2]:.1f}). {r.limits}")  # console with limits
        self.last_thickness = r  # for tests
        return r  # result

    def draft_tool(self, direction: tuple[float, float, float] = (0.0, 0.0, 1.0), min_draft_deg: float = 1.0, show: bool = True) -> ev.DraftResult | None:  # ribbon Evaluate > Draft and undercut
        shape = self._need_part("Draft analysis")  # part
        if shape is None:  # nothing
            return None  # stop
        try:  # may fail
            d = ev.draft_analysis(shape, direction, min_draft_deg)  # analyse
        except ftr.FeatureError as exc:  # bad direction
            self.ctx.report("Error", f"CAD: Draft analysis: {exc}", "cad")  # Problems tab
            return None  # failed
        colours = {"ok_upper": "#6FBF73", "ok_lower": "#4C9BD6", "needs_draft": "#E3C94A", "straddles": "#E8923B", "undercut": "#D64545"}  # status colours
        if show:  # coloured display
            from ..engines import picking as pk  # display triangles per face
            mesh = pk.tessellate(shape, 0.2)  # triangles with their face
            by_status = {f.index: f.status for f in d.faces}  # verdict per face
            groups: dict[str, list] = {}  # status -> triangles
            for tri, fi in zip(mesh.triangles, mesh.tri_face):  # each triangle
                groups.setdefault(by_status.get(fi, "ok_upper"), []).append(tri)  # sort
            self.view.clear()  # replace the picture
            for status, tris in groups.items():  # one body each
                self.view.add_body(tris, colours[status], self._part_shift())  # coloured patch
        rows = [[f.index + 1, f.type, f"{f.area:.2f}", f"{f.draft_min:.1f} to {f.draft_max:.1f}", f.status, f.note] for f in d.faces]  # table
        self._show_report(f"Draft and undercut, pull along ({d.direction[0]:.2f}, {d.direction[1]:.2f}, {d.direction[2]:.2f})", ["Face", "Type", "Area mm²", "Angle deg", "Verdict", "Note"], rows,  # window
                          ["Colours: green clear upward, blue clear downward, yellow needs draft, orange straddles the parting plane, red undercut.", d.limits])  # notes
        self.ctx.log(f"Draft: {len(d.of('needs_draft'))} face(s) need draft, {len(d.of('undercut'))} undercut, {len(d.of('straddles'))} straddle the parting plane (min draft {min_draft_deg:g} deg). {d.limits}")  # console with limits
        self.last_draft = d  # for tests
        return d  # result

    def mass_table_tool(self, densities: dict | None = None) -> ev.MassTable | None:  # ribbon Evaluate > Mass table
        bodies = []  # (name, shape, density)
        dens = self._part_density()  # the part's material
        if self.assembly.components and self._asm_placed:  # assembly: each placed component
            for c in self.assembly.components:  # each
                if c.name in self._asm_placed:  # built
                    bodies.append((c.name, self._asm_placed[c.name], (densities or {}).get(c.name, dens)))  # row
        elif self.part_shape is not None:  # single part
            bodies.append(("Part", self.part_shape, (densities or {}).get("Part", dens)))  # row
        if not bodies:  # nothing
            self.ctx.report("Warning", "Mass table: there are no bodies yet (build a part or insert components).", "cad")  # explain
            return None  # stop
        t = ev.mass_table(bodies)  # compute
        rows = [[r.name, f"{r.volume_mm3 / 1000.0:.3f}", f"{r.density_kg_m3:g}", f"{r.mass_kg * 1000.0:.3f}", f"({r.com[0]:.2f}, {r.com[1]:.2f}, {r.com[2]:.2f})"] for r in t.rows]  # one per body
        rows.append(["Total", f"{t.total_volume_mm3 / 1000.0:.3f}", "", f"{t.total_mass_kg * 1000.0:.3f}", f"({t.com[0]:.2f}, {t.com[1]:.2f}, {t.com[2]:.2f})"])  # total with combined centre
        self._show_report("Mass table", ["Body", "Volume cm³", "Density kg/m³", "Mass g", "Centre of mass mm"], rows, [t.limits, "Every body uses the part's material density unless you pass its own."])  # window
        bb = [ftr.bbox(s) for _n, s, _d in bodies]  # extents
        size = 0.04 * max(max(b[3] - b[0], b[4] - b[1], b[5] - b[2]) for b in bb)  # marker size
        self.view.add_body(ev.marker_triangles(t.com, max(size, 1.0)), "#D64545", (self._part_shift() if not self.assembly.components else (0, 0, 0)))  # centre-of-mass marker
        self.ctx.log(f"Mass table: {len(t.rows)} body(ies), total {t.total_mass_kg * 1000.0:.2f} g, centre of mass ({t.com[0]:.2f}, {t.com[1]:.2f}, {t.com[2]:.2f}) mm. {t.limits}")  # console with limits
        self.last_mass_table = t  # for tests
        return t  # result

    def check_model_tool(self, small_edge_mm: float = 0.05, tiny_face_mm2: float = 0.05) -> ev.CheckReport | None:  # ribbon Evaluate > Check model
        shape = self._need_part("Check model")  # part
        if shape is None:  # nothing
            return None  # stop
        rep = ev.check_model(shape, small_edge_mm, tiny_face_mm2)  # run the checks
        rows = [[i.severity, i.kind, i.where, i.detail] for i in rep.issues] or [["ok", "-", "Part", f"No problems found ({rep.counts['faces']} faces, {rep.counts['edges']} edges)."]]  # table
        self._show_report("Check model", ["Severity", "Kind", "Where", "Detail"], rows, [rep.limits, f"Thresholds: edges under {small_edge_mm:g} mm, faces under {tiny_face_mm2:g} mm²."])  # window
        for i in rep.issues:  # Problems tab
            self.ctx.report("Error" if i.severity == "error" else "Warning", f"CAD: Check model: {i.where}: {i.detail}", "cad")  # report
        self.ctx.log(f"Check model: {'OK' if rep.ok else 'ERRORS'}, {len(rep.issues)} finding(s). {rep.limits}")  # console with limits
        self.last_check = rep  # for tests
        return rep  # result

    def clear_analysis_display(self) -> None:  # ribbon Evaluate > Clear colours
        self._redraw()  # normal picture

    # ---- motion study ----------------------------------------------------------------------
    def motion_study_tool(self) -> None:  # ribbon Assembly > Motion study: show or hide the timeline panel under the viewport
        if len(self.assembly.components) < 1:  # nothing to animate
            self.ctx.report("Warning", "Motion study: insert components first (Assembly > Insert component).", "cad")  # explain
            return  # stop
        if self._motion_panel is None:  # first use
            self._motion_panel = self._build_motion_panel()  # build it
            self.canvas_layout.addWidget(self._motion_panel)  # under the viewport
            self.motion_open = False  # closed until toggled below
        self.motion_open = not self.motion_open  # toggle
        self._motion_panel.setVisible(self.motion_open)  # show or hide
        if not self.motion_open:  # closed: back to the solved assembly
            self.motion_stop(restore=True)  # restore

    def _build_motion_panel(self) -> QWidget:  # slider, buttons and the result table
        panel = QWidget()  # container
        lay = QVBoxLayout(panel)  # layout
        lay.setContentsMargins(4, 2, 4, 2)  # tight
        row = QHBoxLayout()  # controls
        self.motion_play_btn = QPushButton("Play")  # play and pause
        self.motion_play_btn.clicked.connect(self.motion_toggle_play)  # click
        self.motion_slider = QSlider(Qt.Horizontal)  # scrub
        self.motion_slider.setMinimum(0)  # first frame
        self.motion_slider.valueChanged.connect(self.motion_set_frame)  # move
        self.motion_time = QLabel("t = 0.00 s")  # time label
        row.addWidget(self.motion_play_btn)  # add
        row.addWidget(self.motion_slider, 1)  # fill
        row.addWidget(self.motion_time)  # add
        for text, fn in (("Key here", lambda: self.motion_add_keyframe(self._motion_current_time())), ("Check interference", self.motion_check), ("Export frames...", lambda: self.motion_export_frames()), ("Robot joints", self.motion_from_robot)):  # buttons
            b = QPushButton(text)  # button
            b.clicked.connect(lambda _c=False, f=fn: f())  # call
            row.addWidget(b)  # add
        lay.addLayout(row)  # controls
        self.motion_table = QTableWidget(0, 4)  # per-frame interference table
        self.motion_table.setHorizontalHeaderLabels(["Frame", "Time s", "Overlap mm³", "Pairs"])  # columns
        self.motion_table.setMaximumHeight(130)  # compact
        self.motion_table.cellClicked.connect(lambda r, _c: self.motion_slider.setValue(r))  # click a row to see that frame
        lay.addWidget(self.motion_table)  # add
        self.motion_status = QLabel(mo.LIMITS)  # limits always visible
        self.motion_status.setWordWrap(True)  # wrap
        lay.addWidget(self.motion_status)  # add
        self._motion_sync()  # slider range
        return panel  # panel

    def _motion_sync(self) -> None:  # slider range from the timeline
        if self._motion_panel is not None:  # panel exists
            self.motion_slider.setMaximum(max(0, self.timeline.frame_count() - 1))  # last frame

    def _motion_current_time(self) -> float:  # time of the slider position
        if self._motion_panel is None:  # no panel
            return 0.0  # start
        times = self.timeline.times()  # frame times
        return times[min(self.motion_slider.value(), len(times) - 1)]  # selected

    def motion_add_keyframe(self, t: float, names: list[str] | None = None) -> None:  # record the current position and angles of components at time t
        for c in self.assembly.components:  # each
            if names is None or c.name in names:  # chosen
                self.timeline.add(t, c.name, x=c.x, y=c.y, z=c.z, rx=c.rx, ry=c.ry, rz=c.rz)  # all six values
        mo.save_timeline(self.ctx.project.path("cad/motion.json"), self.timeline)  # file
        self._motion_sync()  # slider range
        self.ctx.log(f"Motion study: keyframe at {t:g} s ({len(self.timeline.keyframes)} keyframes, {self.timeline.duration:g} s). {mo.LIMITS}")  # console with limits

    def motion_set_frame(self, index: int) -> mo.Timeline | None:  # show the assembly as it is at one frame
        if not self.assembly.components:  # nothing
            return None  # stop
        times = self.timeline.times()  # frame times
        t = times[max(0, min(index, len(times) - 1))]  # time
        posed = self.timeline.apply(self.assembly, t)  # moved copy
        try:  # shapes may fail on a bad pose
            placed = asm.placed_shapes(posed, self._asm_local)  # place
        except Exception as exc:  # kernel error
            self.ctx.report("Error", f"CAD: Motion study: {exc}", "cad")  # Problems tab
            return None  # failed
        self.view.clear()  # new picture
        for i, c in enumerate(posed.components):  # each component
            shape = placed.get(c.name)  # placed shape
            if shape is not None and c.name not in self.hidden_bodies:  # shown
                self.view.add_body(self._tessellate_pick(c.name, shape).triangles, self.colour_of(c.name, ["#9AA4B1", "#E0A030", "#5FA8D3", "#7BC47F", "#C97B84", "#B59AD8"][i % 6]), key=c.name)  # display only
        self.motion_frame, self.motion_frame_placed = index, placed  # for tests
        if self._motion_panel is not None:  # label
            self.motion_time.setText(f"t = {t:.2f} s (frame {index + 1} of {len(times)})")  # text
        return self.timeline  # ok

    def motion_toggle_play(self) -> None:  # play or pause
        if self._motion_timer.isActive():  # playing
            self._motion_timer.stop()  # pause
            self.motion_play_btn.setText("Play")  # label
        else:  # start
            if self.motion_slider.value() >= self.motion_slider.maximum():  # at the end
                self.motion_slider.setValue(0)  # rewind
            self._motion_timer.start(max(20, int(1000.0 / max(self.timeline.fps, 1.0))))  # one frame per tick
            self.motion_play_btn.setText("Pause")  # label

    def _motion_tick(self) -> None:  # next frame while playing
        if self.motion_slider.value() >= self.motion_slider.maximum():  # end
            self.motion_toggle_play()  # stop
        else:  # advance
            self.motion_slider.setValue(self.motion_slider.value() + 1)  # frame

    def motion_stop(self, restore: bool = False) -> None:  # stop playing; optionally show the solved assembly again
        self._motion_timer.stop()  # stop
        if self._motion_panel is not None:  # panel exists
            self.motion_play_btn.setText("Play")  # label
        if restore:  # back to the mated positions
            self._redraw()  # normal picture

    def motion_check(self, frames: int | None = None) -> mo.MotionResult | None:  # interference on every frame, with a result table
        if len(self.assembly.components) < 2 or not self.timeline.keyframes:  # need something to check
            self.ctx.report("Warning", "Motion study: add keyframes (Key here) and at least two components first.", "cad")  # explain
            return None  # stop
        try:  # kernel may fail
            res = mo.run_motion(self.assembly, self._asm_local, self.timeline, frames)  # check
        except ftr.FeatureError as exc:  # clear error
            self.ctx.report("Error", f"CAD: Motion study: {exc}", "cad")  # Problems tab
            return None  # failed
        self.motion_result = res  # keep
        if self._motion_panel is not None:  # fill the table
            self.motion_table.setRowCount(len(res.rows))  # rows
            for r in res.rows:  # each frame
                for c, text in enumerate([r.index + 1, f"{r.t:.2f}", f"{r.total_mm3:.2f}", r.text]):  # cells
                    item = QTableWidgetItem(str(text))  # cell
                    if r.overlaps:  # clash: red
                        item.setBackground(QColor("#F6C9C9"))  # tint
                        item.setForeground(QColor("#7A1F1F"))  # dark text
                    self.motion_table.setItem(r.index, c, item)  # place
        bad = res.clashing_frames  # frames with a clash
        self.ctx.log(f"Motion study: {len(res.rows)} frames checked, {len(bad)} with interference" + (f" (first at frame {bad[0] + 1}, t = {res.rows[bad[0]].t:.2f} s)" if bad else "") + f". {res.limits}")  # console with limits
        for i in bad[:5]:  # first few in the Problems tab
            self.ctx.report("Warning", f"Motion study: frame {i + 1} (t = {res.rows[i].t:.2f} s): {res.rows[i].text}", "cad")  # report
        return res  # result

    def motion_export_frames(self, folder: str | Path | None = None, frames: int | None = None) -> list[Path]:  # save the viewport at every frame as PNG
        out = Path(folder) if folder else self.ctx.project.path("cad/motion_frames")  # target folder
        out.mkdir(parents=True, exist_ok=True)  # make it
        paths = []  # result
        for i, _t in enumerate(self.timeline.times(frames)):  # each frame
            self.motion_set_frame(i)  # draw it
            path = out / f"frame_{i + 1:04d}.png"  # file
            self.view.grab().save(str(path), "PNG")  # picture of the viewport
            paths.append(path)  # keep
        self.ctx.log(f"Motion study: {len(paths)} frame image(s) written to {out}. They show the viewport as drawn on this screen; no video encoding.")  # console
        return paths  # files

    def motion_from_robot(self, link_to_component: dict | None = None, trajectory: dict | None = None, step_s: float = 0.1) -> mo.Timeline | None:  # preview a robot joint trajectory on the CAD components
        joints = dict(self.ctx.project.model.robot_joints)  # robot model joints
        if not joints:  # none defined
            self.ctx.report("Warning", "Motion study: the robot model has no joints yet (define them in Robotics).", "cad")  # explain
            return None  # stop
        names = {c.name.lower(): c.name for c in self.assembly.components}  # component names
        link_to_component = link_to_component or {l: names[l.lower()] for l in {j.child for j in joints.values()} | {j.parent for j in joints.values()} if l.lower() in names}  # links that have a component of the same name
        if not link_to_component:  # nothing to move
            self.ctx.report("Warning", "Motion study: no component has the name of a robot link; name components after links (for example base_link).", "cad")  # explain
            return None  # stop
        if trajectory is None:  # default: each moving joint sweeps its limits in turn, 1 s each
            trajectory, t0 = {}, 0.0  # start
            for n, j in joints.items():  # each joint
                if j.type == "fixed":  # not moving
                    continue  # skip
                lo, hi = (j.lower, j.upper) if j.upper > j.lower else (0.0, math.pi / 2)  # range
                trajectory[n] = [(0.0, 0.0), (t0, 0.0), (t0 + 1.0, hi), (t0 + 2.0, lo), (t0 + 3.0, 0.0)] if t0 else [(0.0, 0.0), (1.0, hi), (2.0, lo), (3.0, 0.0)]  # sweep up, down, home
                t0 += 3.0  # next joint starts after
            if not trajectory:  # all fixed
                self.ctx.report("Warning", "Motion study: every joint is fixed, so nothing moves.", "cad")  # explain
                return None  # stop
        try:  # trajectory may be bad
            self.timeline = mo.timeline_from_trajectory(joints, link_to_component, trajectory, step_s, self.timeline.fps)  # keyframes
        except ftr.FeatureError as exc:  # clear error
            self.ctx.report("Error", f"CAD: Motion study: {exc}", "cad")  # Problems tab
            return None  # failed
        for w in mo.limit_warnings(joints, trajectory):  # outside the limits
            self.ctx.report("Warning", f"Motion study: {w}", "cad")  # report
        mo.save_timeline(self.ctx.project.path("cad/motion.json"), self.timeline)  # file
        self._motion_sync()  # slider range
        self.ctx.log(f"Motion study: robot trajectory loaded as {len(self.timeline.keyframes)} keyframes over {self.timeline.duration:g} s for {', '.join(sorted(link_to_component.values()))}. CAD components are assumed modelled in their link frames. {mo.LIMITS}")  # console with limits
        return self.timeline  # timeline
