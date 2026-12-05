"""Fluid power workspace: brief to sizing, hydraulic circuit, simulation (Hopsan or quick solver) and pneumatics."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # plot scaling
from pathlib import Path  # file paths

from PySide6.QtCore import QPointF, QRectF, Qt  # geometry
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen  # drawing
from PySide6.QtWidgets import (QDoubleSpinBox, QFormLayout, QGraphicsScene,  # widgets
                               QGraphicsView, QHBoxLayout, QLabel, QPlainTextEdit,  # widgets
                               QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,  # widgets
                               QTreeWidgetItem, QVBoxLayout, QWidget)  # widgets

from ..core.model import Run, new_id  # run records
from ..engines import fluid, hopsan, press  # fluid engines
from ..engines import wiring as wr  # wiring model (send the press wiring to Electrical)
from ..ui.workspace_base import WorkspaceWidget  # skeleton

PLOT_COLOURS = ("#4CC9F0", "#F5A524", "#4ADE80", "#F472B6", "#A78BFA", "#F87171")  # our own series colours


class Plot(QWidget):  # small line plot (no extra plotting library needed)
    """Draws several series against time, each scaled to its own range, with a legend."""  # class purpose

    def __init__(self) -> None:  # empty plot
        super().__init__()  # Qt setup
        self.t: list[float] = []  # time values
        self.series: list[tuple[str, list[float], str]] = []  # (name, values, unit)
        self.setMinimumHeight(220)  # room for the curves

    def set_data(self, t: list[float], series: list[tuple[str, list[float], str]]) -> None:  # new data
        self.t, self.series = t, series  # keep it
        self.update()  # repaint

    def paintEvent(self, _ev) -> None:  # draw the plot
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        r = QRectF(50, 10, self.width() - 60, self.height() - 40)  # plot area
        p.fillRect(self.rect(), QColor("#0F172A"))  # background
        p.setPen(QPen(QColor("#475569")))  # axis colour
        p.drawRect(r)  # frame
        if not self.t:  # nothing yet
            p.setPen(QColor("#CBD5E1"))  # text colour
            p.drawText(r, Qt.AlignCenter, "Run a simulation to see pressure, position and force")  # hint
            return  # done
        t0, t1 = self.t[0], self.t[-1] or 1.0  # time range
        for i in range(6):  # time ticks
            tx = t0 + (t1 - t0) * i / 5  # tick time
            x = r.left() + r.width() * i / 5  # tick x
            p.drawText(QPointF(x - 10, r.bottom() + 15), f"{tx:.1f}s")  # label
        for k, (name, vals, unit) in enumerate(self.series):  # each series
            if not vals:  # empty
                continue  # skip
            lo, hi = min(vals), max(vals)  # range
            span = (hi - lo) or 1.0  # avoid zero
            pen = QPen(QColor(PLOT_COLOURS[k % len(PLOT_COLOURS)]), 1.5)  # series colour
            p.setPen(pen)  # use it
            pts = [QPointF(r.left() + r.width() * (tt - t0) / ((t1 - t0) or 1), r.bottom() - r.height() * (v - lo) / span) for tt, v in zip(self.t, vals)]  # scaled points
            for a, b in zip(pts, pts[1:]):  # line segments
                p.drawLine(a, b)  # draw
            p.drawText(QPointF(r.left() + 6, r.top() + 14 + 14 * k), f"{name} ({lo:.3g} to {hi:.3g} {unit})")  # legend
        p.end()  # finish


class Workspace(WorkspaceWidget):  # the Fluid power workspace
    """Brief and sizing, circuit, simulation and pneumatics tabs (circuit-simulator style layout, our own look)."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.sizing: fluid.HydraulicSizing | None = None  # current press sizing
        self.model: hopsan.HModel | None = None  # current Hopsan model
        self.result: fluid.SimResult | hopsan.HResult | None = None  # last result
        self.tabs = QTabWidget()  # canvas tabs
        self.canvas_layout.addWidget(self.tabs, 1)  # fill the canvas
        brief = QWidget()  # brief tab
        bl = QVBoxLayout(brief)  # layout
        bl.addWidget(QLabel("Brief (plain language), for example: 50 t press, 300 mm stroke, 8 s cycle, two-hand start"))  # hint
        saved = press.load_press(self.ctx.project)  # brief saved in the project
        self.brief_edit = QPlainTextEdit(saved.text if saved else "50 t press, 300 mm stroke, 8 s cycle, two-hand start")  # editor
        self.brief_edit.setMaximumHeight(80)  # compact
        bl.addWidget(self.brief_edit)  # add it
        row = QHBoxLayout()  # buttons
        for text, slot in (("Size it", lambda: self.size_from_brief(save=True)), ("Add parts and signals to project", self.add_to_project), ("Send wiring to Electrical", self.send_wiring), ("Save Hopsan model", self.save_hmf)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(slot)  # wire it
            row.addWidget(b)  # add it
        bl.addLayout(row)  # add the row
        self.steps = QTableWidget(0, 5)  # sizing steps
        self.steps.setHorizontalHeaderLabels(["Step", "Formula", "Value", "Unit", "Note"])  # columns
        bl.addWidget(self.steps, 1)  # add it
        self.notes = QLabel("")  # warnings and limits
        self.notes.setWordWrap(True)  # wrap
        bl.addWidget(self.notes)  # add it
        self.tabs.addTab(brief, "Brief and sizing")  # tab
        self.circuit_scene = QGraphicsScene()  # circuit drawing
        cv = QGraphicsView(self.circuit_scene)  # view
        cv.setRenderHint(QPainter.Antialiasing)  # smooth
        cv.setDragMode(QGraphicsView.ScrollHandDrag)  # pan
        self.tabs.addTab(cv, "Circuit")  # tab
        sim = QWidget()  # simulation tab
        sl = QVBoxLayout(sim)  # layout
        srow = QHBoxLayout()  # buttons
        self.run_quick_btn = QPushButton("Run quick solver (Low fidelity)")  # Axiom solver
        self.run_quick_btn.clicked.connect(self.run_quick)  # wire it
        self.run_hopsan_btn = QPushButton("Run Hopsan (Medium fidelity)")  # Hopsan
        self.run_hopsan_btn.clicked.connect(self.run_hopsan)  # wire it
        srow.addWidget(self.run_quick_btn)  # add
        srow.addWidget(self.run_hopsan_btn)  # add
        sl.addLayout(srow)  # add the row
        self.plot = Plot()  # plot
        sl.addWidget(self.plot, 1)  # add it
        self.sim_text = QLabel("")  # summary and limits
        self.sim_text.setWordWrap(True)  # wrap
        sl.addWidget(self.sim_text)  # add it
        self.tabs.addTab(sim, "Simulate")  # tab
        pneu = QWidget()  # pneumatics tab
        pl = QVBoxLayout(pneu)  # layout
        form = QFormLayout()  # inputs
        self.p_force = QDoubleSpinBox(maximum=100000, value=500, suffix=" N")  # force
        self.p_stroke = QDoubleSpinBox(maximum=3000, value=200, suffix=" mm")  # stroke
        self.p_supply = QDoubleSpinBox(maximum=16, value=6, suffix=" bar")  # supply pressure
        self.p_mass = QDoubleSpinBox(maximum=1000, value=5, suffix=" kg")  # moving load
        for label, w in (("Force", self.p_force), ("Stroke", self.p_stroke), ("Supply", self.p_supply), ("Moving load", self.p_mass)):  # each input
            form.addRow(label, w)  # add it
        pl.addLayout(form)  # add the form
        pb = QPushButton("Size and simulate air cylinder")  # action
        pb.clicked.connect(self.run_pneumatic)  # wire it
        pl.addWidget(pb)  # add it
        self.p_plot = Plot()  # plot
        pl.addWidget(self.p_plot, 1)  # add it
        self.p_text = QLabel("")  # result
        self.p_text.setWordWrap(True)  # wrap
        pl.addWidget(self.p_text)  # add it
        self.tabs.addTab(pneu, "Pneumatics")  # tab
        for name, i in (("Brief and sizing", 0), ("Circuit", 1), ("Simulate", 2), ("Pneumatics", 3)):  # tree mirrors the tabs
            QTreeWidgetItem(self.tree, [name]).setData(0, Qt.UserRole, i)  # row
        self.tree.itemClicked.connect(lambda item, _c: self.tabs.setCurrentIndex(item.data(0, Qt.UserRole)))  # open the tab
        self.inspector_layout.addWidget(QLabel("Engines"))  # inspector title
        self.engine_label = QLabel("")  # engine status
        self.engine_label.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.engine_label)  # add it
        self.size_label = QLabel("")  # key sizes
        self.size_label.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.size_label)  # add it
        self._update_engine_label()  # show engine status
        self.size_from_brief()  # size the default or saved brief

    def _update_engine_label(self) -> None:  # say which engines are present
        exe = hopsan.find_hopsancli()  # Hopsan CLI path
        self.run_hopsan_btn.setEnabled(bool(exe))  # only when installed
        self.engine_label.setText(("● Hopsan found: " + exe) if exe else "○ Hopsan not found on this computer. The quick solver (Low fidelity) still runs; the .hmf model is saved for Hopsan.")  # status

    # ---- actions -----------------------------------------------------------
    def size_from_brief(self, save: bool = False) -> fluid.HydraulicSizing:  # parse the brief and size the press (save=True keeps the brief in the project)
        b = fluid.parse_brief(self.brief_edit.toPlainText())  # read the brief
        self.sizing = fluid.size_hydraulic_press(b)  # size it
        self.model = press.hopsan_model(self.sizing)  # build the circuit
        if save:  # user pressed Size it
            press.save_press(self.ctx.project, b)  # remember the brief
        s = self.sizing  # short name
        self.steps.setRowCount(len(s.steps))  # one row per step
        for r, st in enumerate(s.steps):  # each step
            for c, v in enumerate((st.name, st.formula, f"{st.value:.4g}", st.unit, st.note)):  # columns
                self.steps.setItem(r, c, QTableWidgetItem(v))  # cell
        self.steps.resizeColumnsToContents()  # fit
        self.notes.setText("\n".join(["⚠ " + w for w in s.warnings] + ["Limits: " + s.limits]))  # warnings and limits
        self.size_label.setText(f"Cylinder {s.bore_mm:g}/{s.rod_mm:g} x {b.stroke_mm:g} mm\nPump {s.pump_cc:g} cm3/rev, {s.pump_lpm:.1f} L/min\nMotor {s.motor_kw:g} kW\nRelief {s.relief_bar:g} bar\nValve {s.valve}\nTank {s.tank_l:g} L")  # key sizes
        self.draw_circuit()  # redraw
        self.ctx.log(f"Fluid power: sized press for {b.force_kn:.0f} kN, {b.stroke_mm:g} mm, {b.cycle_s:g} s")  # console
        return s  # the sizing

    def add_to_project(self) -> dict:  # parts and shared signals into the System Model (one undo step)
        rep = press.add_press_to_project(self.ctx.project, self.sizing or self.size_from_brief())  # add them
        self.ctx.log(f"Fluid power: added {len(rep['parts'])} parts and {len(rep['signals'])} signals")  # console
        return rep  # report

    def send_wiring(self) -> wr.Wiring:  # the press wiring goes into the project's wiring for the Electrical workspace
        w = wr.load_project_wiring(self.ctx.project)  # current wiring
        if any(d.tag == "-Y1" for d in w.devices.values()):  # already sent
            self.ctx.log("Press wiring is already in the Electrical drawing")  # say so
            return w  # unchanged
        press.press_wiring(self.sizing or self.size_from_brief(), w)  # add the press devices and wires
        wr.save_project_wiring(self.ctx.project, w)  # save it
        self.add_to_project()  # signals exist for the wires and PLC tags
        wr.sync_to_model(self.ctx.project, w, "fluid")  # parts and PLC links
        self.ctx.log(f"Press wiring sent to Electrical: {len(w.devices)} devices, {len(w.wires)} wires")  # console
        return w  # the wiring

    def save_hmf(self) -> Path:  # write the Hopsan model into the project
        path = hopsan.write_hmf(self.model or press.hopsan_model(self.sizing or self.size_from_brief()), self.ctx.project.path(press.HMF_FILE))  # write it
        self.ctx.project.model.files["hopsan"] = press.HMF_FILE  # the model knows the file
        self.ctx.log(f"Saved Hopsan model {path}")  # console
        return path  # where it went

    def run_quick(self) -> fluid.SimResult:  # Axiom quick solver
        s = self.sizing or self.size_from_brief()  # sizing
        res = fluid.simulate_press(s)  # simulate one cycle
        self.result = res  # keep it
        self.plot.set_data(res.t, [("position", res.series["x"], "mm"), ("p_A", res.series["p_a"], "bar"), ("force", res.series["force"], "kN"), ("spool", res.series["spool"], "")])  # plot
        sm = res.summary  # key numbers
        ok = lambda v: "met" if v else "NOT met"  # wording
        self.sim_text.setText(f"Max force {sm['max_force_kN']:.0f} kN (target {sm['target_force_kN']:.0f}, {ok(sm['force_ok'])}). Cycle {sm['cycle_s']:.2f} s (target {sm['target_cycle_s']:g}, {ok(sm['cycle_ok'])}). Peak pump pressure {sm['max_pressure_bar']:.0f} bar.\nEngine: {res.engine}, fidelity {res.fidelity}. Limits: {res.limits}")  # summary with limits
        self._record_run(res.engine, res.fidelity, res.limits, f"force {sm['max_force_kN']:.0f} kN, cycle {sm['cycle_s']:.2f} s")  # keep the run
        self.tabs.setCurrentIndex(2)  # show it
        return res  # result

    def run_hopsan(self) -> hopsan.HResult | None:  # Hopsan in the background
        exe = hopsan.find_hopsancli()  # path
        if not exe:  # not installed
            self.sim_text.setText("Hopsan is not installed on this computer; use the quick solver.")  # explain
            return None  # nothing
        hmf = self.save_hmf()  # write the model
        run_dir = self.ctx.project.path(f"runs/{new_id('hopsan')}")  # result folder
        try:  # Hopsan may fail
            res = hopsan.run(exe, hmf, run_dir)  # simulate
        except Exception as exc:  # report it
            self.ctx.report("Error", f"Hopsan run failed: {exc}", self.spec.id)  # Problems dock
            return None  # nothing
        self.result = res  # keep it
        pick = [(k, v, res.units.get(k, "")) for k, v in res.series.items() if k.startswith(("Cylinder#P1#Pressure", "Ram#P2#Position", "Cylinder#P3#Force", "PumpLine#P1#Pressure"))]  # interesting variables
        self.plot.set_data(res.time, pick)  # plot them
        self.sim_text.setText(f"Engine: Hopsan, fidelity Medium. Limits: {res.limits}")  # limits
        self._record_run("Hopsan", "Medium", res.limits, "press cycle", [str(run_dir)])  # keep the run
        return res  # result

    def run_pneumatic(self) -> fluid.SimResult:  # air cylinder sizing and quick simulation
        s = fluid.size_pneumatic(self.p_force.value(), self.p_stroke.value(), self.p_supply.value())  # size it
        res = fluid.simulate_pneumatic(s, load_kg=self.p_mass.value())  # simulate
        self.p_plot.set_data(res.t, [("position", res.series["x"], "mm"), ("p_A", res.series["p_a"], "bar"), ("p_B", res.series["p_b"], "bar")])  # plot
        self.p_text.setText(f"Bore {s.bore_mm:g} mm, rod {s.rod_mm:g} mm, air {s.air_nl_per_cycle:.2f} NL per double stroke. Extend {res.summary['extend_s']:.2f} s, retract {res.summary['retract_s']:.2f} s.\nEngine: {res.engine}, fidelity {res.fidelity}. Limits: {res.limits} {s.limits}")  # result with limits
        self._record_run(res.engine, res.fidelity, res.limits, f"air cylinder {s.bore_mm:g} mm")  # keep the run
        return res  # result

    def _record_run(self, engine: str, fidelity: str, limits: str, summary: str, files: list[str] | None = None) -> None:  # every run is kept with engine, fidelity and limits
        self.ctx.project.model.add_run(Run(new_id("run"), self.spec.id, engine, fidelity, limits, summary, files or []))  # add it

    # ---- drawing -------------------------------------------------------------
    def draw_circuit(self) -> None:  # circuit diagram from the Hopsan model (simple boxes; ISO 1219 symbols later)
        sc = self.circuit_scene  # short name
        sc.clear()  # start again
        if not self.model:  # nothing to draw
            return  # done
        font = QFont()  # label font
        font.setPointSize(7)  # small
        pos = {n: (c.x * 1.4, -c.y * 1.0) for n, c in self.model.components.items()}  # positions (flip y so the tank is at the bottom)
        for c in self.model.connections:  # connections first (under the boxes)
            (x1, y1), (x2, y2) = pos[c.a], pos[c.b]  # ends
            signal = self.model.components[c.a].cqs == "S" or self.model.components[c.b].cqs == "S"  # signal line
            pen = QPen(QColor("#94A3B8" if signal else "#38BDF8"), 1 if signal else 2, Qt.DashLine if signal else Qt.SolidLine)  # line style
            sc.addLine(x1, y1, x1, y2, pen)  # vertical
            sc.addLine(x1, y2, x2, y2, pen)  # horizontal
        for n, c in self.model.components.items():  # each component
            x, y = pos[n]  # position
            colour = {"C": "#1E3A5F", "Q": "#3B2F1E", "S": "#1F2937"}.get(c.cqs, "#1F2937")  # C, Q or signal colour
            sc.addRect(x - 45, y - 14, 90, 28, QPen(QColor("#CBD5E1")), QBrush(QColor(colour)))  # box
            t = sc.addText(f"{n}\n{c.typename.replace('Hydraulic', '').replace('Mechanic', '')}", font)  # label
            t.setDefaultTextColor(QColor("#E2E8F0"))  # light text
            t.setPos(x - 43, y - 15)  # inside the box

    def familiar_shortcuts(self) -> dict[str, str]:  # Familiar preset (layout and keys only)
        return {"Simulate": "F9", "Stop": "Shift+F9", "Size from brief": "Ctrl+Shift+S"}  # common simulator keys
