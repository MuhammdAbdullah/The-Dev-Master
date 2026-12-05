"""Circuit simulation workspace (LTspice-style layout): netlist, analyses, waveform viewer, probes, measurements, filter report."""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # run ids
import math  # number checks

from PySide6.QtCore import QObject, Qt, QThread, Signal  # threads and signals
from PySide6.QtGui import QFont, QKeySequence, QShortcut  # fonts and keys
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,  # widgets
                               QListWidget, QPlainTextEdit, QPushButton, QSpinBox, QSplitter, QTabWidget,  # more widgets
                               QTableWidget, QTableWidgetItem, QTreeWidgetItem, QWidget)  # tables and tree rows

from ..core.events import Event  # tiny event system
from ..core.model import Run, new_id  # run records
from ..engines.discovery import find_engine  # kicad-cli lookup
from ..engines.spice import (BACKENDS, MEASUREMENTS, Analysis, Netlist, SimResult, SimulationError, SpiceEngine,  # engine
                             analyse_filter, evaluate, format_value, measure, parse_value, probe_for_click)  # helpers
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .waveform_view import Trace, WaveformView  # plot widget

# Starter circuits (each has its analyses written in, like an LTspice .asc with directives).
EXAMPLES = {  # name -> netlist
    "RC low-pass filter (1.6 kHz)": "RC low-pass\nV1 in 0 DC 0 AC 1 PULSE(0 1 0 1u 1u 0.5m 1m)\nR1 in out 1k\nC1 out 0 100n\n.ac dec 50 10 1meg\n.tran 5u 3m\n.end\n",  # RC
    "RLC band-pass (5 kHz)": "RLC band-pass\nV1 in 0 DC 0 AC 1 SIN(0 1 5k)\nR1 in out 100\nL1 out mid 10m\nC1 mid 0 100n\nR2 out 0 10k\n.ac dec 100 100 100k\n.tran 2u 2m\n.end\n",  # band-pass
    "Sallen-Key low-pass (ideal op-amp)": "Sallen-Key 2nd order low-pass\nV1 in 0 DC 0 AC 1\nR1 in a 10k\nR2 a b 10k\nC1 a out 22n\nC2 b 0 10n\nEamp out 0 b out 100k\n.ac dec 50 10 100k\n.end\n",  # active filter
    "Half-wave rectifier": "Half-wave rectifier\nV1 in 0 SIN(0 10 50)\nD1 in out D1N4007\nC1 out 0 100u\nRload out 0 1k\n.model D1N4007 D(Is=7n Rs=0.04 N=1.8 Cjo=10p Bv=1000)\n.tran 50u 100m\n.end\n",  # rectifier
    "0-10 V analog input filter (FC-1)": "0-10 V PLC input filter\nV1 sig 0 DC 0 AC 1 PULSE(0 10 1m 10u 10u 5m 10m)\nR1 sig a 10k\nR2 a 0 4.7k\nC1 a 0 1u\nR3 a adc 1k\nC2 adc 0 100n\n.ac dec 50 1 100k\n.tran 10u 20m\n.end\n",  # FC-1 input
    "Motor driver current loop (RB-1)": "PWM into a DC motor winding with a flyback diode\nVbat vbat 0 DC 7.4\nVpwm g 0 PULSE(0 5 0 50n 50n 24u 50u)\nS1 vbat sw g 0 SWMOD\nRm sw m 2.5\nLm m 0 1.2m\nD1 0 sw DFLY\n.model SWMOD SW(Ron=0.1 Roff=1meg Vt=2.5)\n.model DFLY D(Is=1u Rs=0.05)\n.tran 0.5u 5m\n.end\n",  # motor driver
    "Resistor noise": "Noise of a 10k resistor with an amplifier\nV1 in 0 DC 0 AC 1\nR1 in a 10k\nEamp out 0 a 0 10\nRload out 0 1meg\n.noise v(out) V1 dec 20 10 100k\n.end\n",  # noise
}  # end of examples


class CircuitSession:  # the circuit shared by Circuit simulation and Virtual instruments
    """One per window: netlist text, the engine and the latest result."""  # class purpose

    def __init__(self, ctx) -> None:  # set up
        self.ctx = ctx  # shared app state
        self.engine = SpiceEngine("auto", ctx.project.path("cache"))  # engine with the project cache as scratch
        self.netlist = EXAMPLES["RC low-pass filter (1.6 kHz)"]  # start with a working example
        self.result: SimResult | None = None  # latest result
        self.history: list[SimResult] = []  # earlier results for comparison
        self.changed = Event()  # emitted when the netlist changes
        self.finished = Event()  # emitted with (result) after a run

    def record(self, result: SimResult, summary: str) -> None:  # keep a run in the project
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")  # time stamp
        run_id = new_id("run")  # unique id
        rel = f"runs/sim-{stamp}-{run_id[-4:]}.json"  # result file in the project
        result.save(self.ctx.project.path(rel))  # write it
        self.ctx.project.model.add_run(Run(run_id, "sim", result.engine, result.fidelity, result.limits, summary, [rel]))  # add to the model
        if self.result is not None:  # keep the previous one
            self.history = ([self.result] + self.history)[:5]  # last five
        self.result = result  # newest
        self.finished.emit(result)  # tell listeners


def circuit_session(ctx) -> CircuitSession:  # get or create the session for this window
    session = getattr(ctx, "_axiom_circuit_session", None)  # existing one
    if session is None or session.ctx.project is not ctx.project:  # none yet, or a different project was opened
        session = CircuitSession(ctx)  # new one
        setattr(ctx, "_axiom_circuit_session", session)  # keep it on the context
    return session  # shared session


class _Worker(QObject):  # runs the engine off the UI thread
    done = Signal(object)  # SimResult or list of them
    failed = Signal(str, str)  # message, engine log

    def __init__(self, fn) -> None:  # remember the job
        super().__init__()  # Qt setup
        self.fn = fn  # callable doing the work

    def run(self) -> None:  # thread entry
        try:  # engine errors are expected
            self.done.emit(self.fn())  # success
        except SimulationError as exc:  # circuit or engine problem
            self.failed.emit(str(exc), exc.log)  # report it
        except Exception as exc:  # anything else
            self.failed.emit(f"{type(exc).__name__}: {exc}", "")  # report it


class Workspace(WorkspaceWidget):  # the Circuit simulation page
    """Waveform pane over the netlist (like LTspice's plot pane over the schematic), analyses and probes on the right."""  # class purpose

    simulationFinished = Signal()  # emitted after every run (tests wait on it)

    def build(self) -> None:  # fill the skeleton
        self.session = circuit_session(self.ctx)  # shared circuit
        self._thread: QThread | None = None  # running job
        self.probes: list[str] = []  # probe expressions shown on the plot
        self.step_results: list[SimResult] = []  # .step / Monte Carlo family
        self._build_toolbar()  # run bar
        split = QSplitter(Qt.Vertical)  # plot over netlist
        self.plot = WaveformView()  # waveform pane
        self.plot.cursorsChanged.connect(self._refresh_cursors)  # cursor readout
        split.addWidget(self.plot)  # top
        self.editor = QPlainTextEdit(self.session.netlist)  # netlist editor
        self.editor.setObjectName("NetlistEditor")  # name for tests
        self.editor.setFont(QFont("Consolas", 10))  # monospace
        self.editor.textChanged.connect(self._netlist_edited)  # keep the session in step
        split.addWidget(self.editor)  # bottom
        split.setSizes([480, 220])  # starting heights
        self.canvas_layout.addWidget(split, 1)  # fill the canvas
        self.honesty = QLabel("Run a simulation to see the engine, fidelity and limits here.")  # honesty line
        self.honesty.setObjectName("Honesty")  # name for tests
        self.honesty.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.honesty)  # under the plot
        self._build_tree()  # examples, nets, parts, runs
        self._build_inspector()  # analyses, probes, measurements, filter
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.run_simulation)  # run shortcut (familiar: Alt+R also)
        QShortcut(QKeySequence("F5"), self, activated=self.run_simulation)  # run shortcut
        self._refresh_tree()  # fill lists from the netlist

    # ------------------------------------------------------------------ layout pieces

    def _build_toolbar(self) -> None:  # run controls along the top of the canvas
        bar = QHBoxLayout()  # row
        self.run_button = QPushButton("▶ Run")  # run button
        self.run_button.setObjectName("RunSim")  # name for tests
        self.run_button.clicked.connect(lambda: self.run_simulation())  # run on click
        bar.addWidget(self.run_button)  # add
        bar.addWidget(QLabel("Engine"))  # label
        self.backend = QComboBox()  # backend choice
        self.backend.addItems(BACKENDS)  # auto, ngspice modes, Xyce
        self.backend.currentTextChanged.connect(lambda b: setattr(self.session.engine, "backend", b))  # apply choice
        bar.addWidget(self.backend)  # add
        bar.addWidget(QLabel("Show"))  # label
        self.plot_choice = QComboBox()  # which analysis result to show
        self.plot_choice.currentIndexChanged.connect(lambda _i: self._redraw())  # redraw on change
        bar.addWidget(self.plot_choice)  # add
        imp = QPushButton("Import from schematic")  # KiCad netlist import
        imp.clicked.connect(self.import_schematic)  # wire it
        bar.addWidget(imp)  # add
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # add the row

    def _build_tree(self) -> None:  # left tree: examples, nets, parts, runs
        self.tree.setHeaderLabel("Circuit")  # header
        self.examples_item = QTreeWidgetItem(self.tree, ["Examples"])  # examples group
        for name in EXAMPLES:  # each example
            QTreeWidgetItem(self.examples_item, [name])  # one row
        self.nets_item = QTreeWidgetItem(self.tree, ["Nets (click to probe voltage)"])  # nets group
        self.parts_item = QTreeWidgetItem(self.tree, ["Parts (click to probe current)"])  # parts group
        self.runs_item = QTreeWidgetItem(self.tree, ["Runs"])  # runs group
        self.examples_item.setExpanded(True)  # open
        self.tree.itemClicked.connect(self._tree_clicked)  # probe or load

    def _build_inspector(self) -> None:  # right panel
        tabs = QTabWidget()  # sections
        self.inspector_layout.addWidget(tabs)  # add
        tabs.addTab(self._analysis_tab(), "Analysis")  # LTspice "Edit simulation command" equivalent
        tabs.addTab(self._probe_tab(), "Probes")  # traces and measurements
        tabs.addTab(self._sweep_tab(), "Step / MC")  # parameter steps and Monte Carlo
        self.filter_box = QPlainTextEdit()  # filter report
        self.filter_box.setReadOnly(True)  # read only
        tabs.addTab(self.filter_box, "Filter")  # filter analysis

    def _analysis_tab(self) -> QWidget:  # analysis settings
        w = QWidget()  # container
        form = QFormLayout(w)  # label: field rows
        self.use_netlist_analyses = QCheckBox("Use the analyses written in the netlist")  # LTspice style
        self.use_netlist_analyses.setChecked(True)  # default
        form.addRow(self.use_netlist_analyses)  # row
        self.analysis_kind = QComboBox()  # analysis type
        self.analysis_kind.addItems(["Transient", "AC sweep", "DC sweep", "Operating point", "Noise", "Transfer function", "Sensitivity", "Poles and zeros"])  # choices
        form.addRow("Analysis", self.analysis_kind)  # row
        self.a1, self.a2, self.a3, self.a4 = QLineEdit("1m"), QLineEdit(""), QLineEdit(""), QLineEdit("")  # generic argument fields
        self.arg_labels = [QLabel(), QLabel(), QLabel(), QLabel()]  # their labels
        for lab, fld in zip(self.arg_labels, (self.a1, self.a2, self.a3, self.a4)):  # each argument
            form.addRow(lab, fld)  # row
        self.analysis_kind.currentTextChanged.connect(self._analysis_labels)  # relabel on change
        self._analysis_labels(self.analysis_kind.currentText())  # first labels
        return w  # tab

    def _analysis_labels(self, kind: str) -> None:  # show the right argument names and defaults
        spec = {  # kind -> [(label, default) x4]
            "Transient": [("Stop time", "1m"), ("Time step (blank = auto)", ""), ("Start saving at", "0"), ("Max step", "")],  # .tran
            "AC sweep": [("Start frequency", "10"), ("Stop frequency", "1meg"), ("Points per decade", "50"), ("", "")],  # .ac
            "DC sweep": [("Source", "V1"), ("Start", "0"), ("Stop", "5"), ("Step", "0.1")],  # .dc
            "Operating point": [("", ""), ("", ""), ("", ""), ("", "")],  # .op
            "Noise": [("Output node", "out"), ("Input source", "V1"), ("Start frequency", "10"), ("Stop frequency", "100k")],  # .noise
            "Transfer function": [("Output node", "out"), ("Input source", "V1"), ("", ""), ("", "")],  # .tf
            "Sensitivity": [("Output node", "out"), ("", ""), ("", ""), ("", "")],  # .sens
            "Poles and zeros": [("Input node", "in"), ("Output node", "out"), ("", ""), ("", "")],  # .pz
        }[kind]  # pick
        for lab, fld, (text, default) in zip(self.arg_labels, (self.a1, self.a2, self.a3, self.a4), spec):  # each field
            lab.setText(text)  # label
            fld.setText(default)  # default value
            fld.setVisible(bool(text))  # hide unused
            lab.setVisible(bool(text))  # hide unused

    def _probe_tab(self) -> QWidget:  # probes, cursor readout and measurements
        w = QWidget()  # container
        form = QFormLayout(w)  # rows
        row = QHBoxLayout()  # expression entry
        self.probe_entry = QLineEdit()  # e.g. V(out)/V(in)
        self.probe_entry.setPlaceholderText("V(out), V(a,b), I(R1), db(V(out)/V(in))")  # hint
        self.probe_entry.returnPressed.connect(self._add_probe_from_entry)  # add on Enter
        add = QPushButton("Add")  # add button
        add.clicked.connect(self._add_probe_from_entry)  # wire it
        row.addWidget(self.probe_entry)  # add
        row.addWidget(add)  # add
        form.addRow(row)  # row
        self.ref_node = QComboBox()  # reference node for differential probes
        self.ref_node.addItem("0")  # ground by default
        form.addRow("Voltage reference", self.ref_node)  # row
        self.probe_list = QListWidget()  # active probes
        self.probe_list.itemDoubleClicked.connect(lambda it: self.remove_probe(it.text()))  # remove on double click
        form.addRow("On plot (double-click removes)", self.probe_list)  # row
        self.cursor_text = QLabel("Left click: cursor A. Right click: cursor B.")  # cursor readout
        self.cursor_text.setWordWrap(True)  # wrap
        form.addRow(self.cursor_text)  # row
        self.meas_table = QTableWidget(0, 2)  # measurements
        self.meas_table.setHorizontalHeaderLabels(["Measurement", "Value"])  # columns
        form.addRow(self.meas_table)  # row
        return w  # tab

    def _sweep_tab(self) -> QWidget:  # .step and Monte Carlo
        w = QWidget()  # container
        form = QFormLayout(w)  # rows
        self.step_target = QLineEdit("R1")  # element or .param name
        form.addRow("Step part or parameter", self.step_target)  # row
        self.step_values = QLineEdit("500 1k 2k")  # values
        form.addRow("Values", self.step_values)  # row
        step = QPushButton("Run step")  # button
        step.clicked.connect(lambda: self.run_step())  # wire it
        form.addRow(step)  # row
        self.mc_runs = QSpinBox()  # run count
        self.mc_runs.setRange(2, 500)  # sensible range
        self.mc_runs.setValue(10)  # default
        form.addRow("Monte Carlo runs", self.mc_runs)  # row
        self.mc_tol = QLineEdit("R=5% C=10% L=10%")  # tolerances
        form.addRow("Tolerances", self.mc_tol)  # row
        mc = QPushButton("Run Monte Carlo")  # button
        mc.clicked.connect(lambda: self.run_monte_carlo())  # wire it
        form.addRow(mc)  # row
        self.sweep_summary = QLabel("")  # spread summary
        self.sweep_summary.setWordWrap(True)  # wrap
        form.addRow(self.sweep_summary)  # row
        return w  # tab

    # ------------------------------------------------------------------ netlist and tree

    def _netlist_edited(self) -> None:  # user typed in the netlist
        self.session.netlist = self.editor.toPlainText()  # store
        self.session.changed.emit()  # tell instruments
        self._refresh_tree()  # nets and parts may have changed

    def set_netlist(self, text: str) -> None:  # replace the netlist (examples, import)
        self.editor.setPlainText(text)  # editor triggers the rest

    def _refresh_tree(self) -> None:  # rebuild nets and parts lists
        try:  # half-typed netlists may not parse
            net = Netlist(self.session.netlist)  # parse
            nodes, parts = net.nodes(), [e.name for e in net.elements()]  # lists
        except Exception:  # unparsable for now
            return  # keep the old lists
        for item, names in ((self.nets_item, nodes), (self.parts_item, parts)):  # both groups
            item.takeChildren()  # clear
            for n in names:  # each name
                QTreeWidgetItem(item, [n])  # one row
            item.setExpanded(True)  # open
        current = self.ref_node.currentText()  # keep the choice
        self.ref_node.blockSignals(True)  # no redraw while refilling
        self.ref_node.clear()  # clear
        self.ref_node.addItems(["0"] + nodes)  # ground and nets
        self.ref_node.setCurrentText(current if current in nodes else "0")  # restore
        self.ref_node.blockSignals(False)  # signals back on

    def _tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:  # load an example or probe
        parent = item.parent()  # group
        if parent is self.examples_item:  # example
            self.set_netlist(EXAMPLES[item.text(0)])  # load it
            self.probes = []  # clear probes
            self._refresh_probe_list()  # update list
        elif parent is self.nets_item:  # net: voltage probe (LTspice: click a wire)
            ref = self.ref_node.currentText()  # reference
            self.add_probe(probe_for_click("net", item.text(0), None if ref == "0" else ref))  # add V(net)
        elif parent is self.parts_item:  # part: current probe (LTspice: click a component)
            self.add_probe(probe_for_click("part", item.text(0)))  # add I(part)
        elif parent is self.runs_item:  # old run: show it again
            idx = parent.indexOfChild(item)  # which one
            if 0 <= idx < len(self.session.history):  # valid
                self.session.result = self.session.history[idx]  # show it
                self._result_ready(self.session.result, record=False)  # redraw

    # ------------------------------------------------------------------ probes

    def add_probe(self, expr: str) -> None:  # put a trace on the plot
        if expr and expr not in self.probes:  # new
            self.probes.append(expr)  # add
            self._refresh_probe_list()  # list
            self._redraw()  # plot

    def remove_probe(self, expr: str) -> None:  # take a trace off
        if expr in self.probes:  # present
            self.probes.remove(expr)  # remove
            self._refresh_probe_list()  # list
            self._redraw()  # plot

    def _add_probe_from_entry(self) -> None:  # typed expression
        self.add_probe(self.probe_entry.text().strip())  # add it
        self.probe_entry.clear()  # empty the field

    def _refresh_probe_list(self) -> None:  # list widget mirrors self.probes
        self.probe_list.clear()  # clear
        self.probe_list.addItems(self.probes)  # fill

    # ------------------------------------------------------------------ running

    def analyses(self) -> list[Analysis] | None:  # analyses from the panel, or None to use the netlist's
        if self.use_netlist_analyses.isChecked():  # LTspice style
            return None  # netlist decides
        k = self.analysis_kind.currentText()  # kind
        a1, a2, a3, a4 = (f.text().strip() for f in (self.a1, self.a2, self.a3, self.a4))  # arguments
        if k == "Transient":  # .tran
            return [Analysis.tran(parse_value(a1), parse_value(a2) if a2 else None, parse_value(a3 or 0), parse_value(a4) if a4 else None)]  # tran
        if k == "AC sweep":  # .ac
            return [Analysis.ac(parse_value(a1), parse_value(a2), int(parse_value(a3 or 50)))]  # ac
        if k == "DC sweep":  # .dc
            return [Analysis.dc(a1, parse_value(a2), parse_value(a3), parse_value(a4))]  # dc
        if k == "Noise":  # .noise
            return [Analysis.noise(a1, a2, parse_value(a3), parse_value(a4))]  # noise
        if k == "Transfer function":  # .tf
            return [Analysis.tf(a1, a2)]  # tf
        if k == "Sensitivity":  # .sens
            return [Analysis.sens(a1)]  # sens
        if k == "Poles and zeros":  # .pz
            return [Analysis.pz(a1, "0", a2, "0")]  # pz
        return [Analysis.op()]  # .op

    def _start(self, fn, on_done, background: bool) -> None:  # run a job in a thread (or now, for tests and scripts)
        if self._thread is not None:  # already running
            self.ctx.log("A simulation is already running.")  # say so
            return  # ignore
        self.run_button.setEnabled(False)  # one run at a time
        self.ctx.log("Simulation started")  # console
        if not background:  # run in this thread
            try:  # engine errors
                on_done(fn())  # success
            except SimulationError as exc:  # circuit problem
                self._failed(str(exc), exc.log)  # report
            except Exception as exc:  # anything else
                self._failed(f"{type(exc).__name__}: {exc}", "")  # report
            return  # done
        self._thread = QThread(self)  # worker thread
        self._worker = _Worker(fn)  # job
        self._worker.moveToThread(self._thread)  # run it there
        self._thread.started.connect(self._worker.run)  # start the job with the thread
        self._worker.done.connect(on_done)  # success back on the UI thread
        self._worker.failed.connect(self._failed)  # failure back on the UI thread
        self._worker.done.connect(self._thread.quit)  # stop the thread
        self._worker.failed.connect(self._thread.quit)  # stop the thread
        self._thread.finished.connect(self._thread_finished)  # tidy up
        self._thread.start()  # go

    def _thread_finished(self) -> None:  # worker thread ended
        self._thread = None  # free for the next run

    def run_simulation(self, background: bool = True) -> None:  # Run button, Ctrl+R, F5
        try:  # bad numbers in the panel
            analyses = self.analyses()  # chosen analyses
        except ValueError as exc:  # parse error
            self._failed(f"Analysis settings: {exc}", "")  # report
            return  # stop
        netlist = self.session.netlist  # circuit
        self._start(lambda: self.session.engine.simulate(netlist, analyses), self._result_ready, background)  # run

    def run_step(self, background: bool = True) -> None:  # LTspice-style .step
        target, values = self.step_target.text().strip(), self.step_values.text().split()  # inputs
        netlist, analyses = self.session.netlist, self.analyses()  # circuit and analyses
        self._start(lambda: self.session.engine.step(netlist, target, values, analyses), self._family_ready, background)  # run

    def run_monte_carlo(self, background: bool = True, seed: int | None = None) -> None:  # tolerance study
        tols = {}  # kind or part -> fraction
        for tok in self.mc_tol.text().split():  # "R=5%"
            if "=" in tok:  # well formed
                k, v = tok.split("=", 1)  # split
                tols[k.strip().upper()] = float(v.strip().rstrip("%")) / 100.0  # fraction
        netlist, analyses, runs = self.session.netlist, self.analyses(), self.mc_runs.value()  # inputs
        self._start(lambda: self.session.engine.monte_carlo(netlist, runs, tols, analyses, seed), self._family_ready, background)  # run

    def _failed(self, message: str, log: str) -> None:  # engine error
        self.run_button.setEnabled(True)  # allow another run
        for line in log.splitlines()[-30:]:  # last engine lines
            self.ctx.log(line)  # console
        self.ctx.report("Error", f"Simulation: {message}", self.spec.id)  # Problems dock
        self.honesty.setText(f"Simulation failed: {message}")  # on screen
        self.simulationFinished.emit()  # tests wait on this too

    def _result_ready(self, result: SimResult, record: bool = True, emit: bool = True) -> None:  # one result arrived
        self.run_button.setEnabled(True)  # allow another run
        self.step_results = []  # no family
        if record:  # new run
            summary = f"{', '.join(result.kinds())} in {result.elapsed:.2f} s"  # one line
            self.session.record(result, summary)  # keep it
            item = QTreeWidgetItem([f"{datetime.datetime.now():%H:%M:%S}  {summary}"])  # history row
            self.runs_item.insertChild(0, item)  # newest first
            while self.runs_item.childCount() > 6:  # keep it short
                self.runs_item.removeChild(self.runs_item.child(6))  # drop the oldest
        self.ctx.log(f"Simulation done: {', '.join(result.kinds())} ({result.engine}, {result.elapsed:.2f} s)")  # console
        self.honesty.setText(result.label())  # engine, fidelity, limits
        self.plot_choice.blockSignals(True)  # no redraw while refilling
        self.plot_choice.clear()  # clear
        for p in result.plots:  # each analysis
            self.plot_choice.addItem(p.kind)  # list it
        self.plot_choice.blockSignals(False)  # signals back on
        if not self.probes:  # nothing probed yet: pick something useful
            nodes = Netlist(self.session.netlist).nodes()  # nets
            self.probes = ["V(out)"] if "out" in nodes else ([f"V({nodes[0]})"] if nodes else [])  # default probe
            self._refresh_probe_list()  # list
        self._redraw()  # plot
        if emit:  # single run: finished now
            self.simulationFinished.emit()  # done

    def _family_ready(self, results: list[SimResult]) -> None:  # step or Monte Carlo results
        if not results:  # nothing
            self._failed("No runs", "")  # report
            return  # stop
        self._result_ready(results[0], emit=False)  # show the first as the main result
        self.step_results = results  # remember the family
        spread = self._family_spread(results)  # min/max of the first probe
        self.sweep_summary.setText(spread)  # show
        self._redraw()  # overlay all runs
        self.simulationFinished.emit()  # done

    def _family_spread(self, results: list[SimResult]) -> str:  # spread of the first probe's final value
        if not self.probes:  # nothing probed
            return f"{len(results)} runs."  # count only
        vals = []  # final values
        for r in results:  # each run
            p = r.plots[0]  # first analysis
            try:  # probe may not exist
                v = evaluate(p, self.probes[0])[-1]  # last point
                vals.append(abs(v) if isinstance(v, complex) else v)  # magnitude for AC
            except Exception:  # skip
                continue  # next
        if not vals:  # none
            return f"{len(results)} runs."  # count only
        return f"{len(results)} runs. {self.probes[0]} at the last point: {format_value(min(vals))} to {format_value(max(vals))}."  # spread

    # ------------------------------------------------------------------ drawing

    def current_plot(self):  # the analysis result being shown
        res = self.session.result  # latest
        if res is None or not res.plots:  # nothing
            return None  # nothing
        i = max(0, self.plot_choice.currentIndex())  # chosen index
        return res.plots[min(i, len(res.plots) - 1)]  # that plot

    def _redraw(self) -> None:  # put the probes on the plot
        plot = self.current_plot()  # chosen analysis
        if plot is None:  # nothing yet
            return  # wait
        if plot.scale is None:  # single-point analysis: show a table instead of a plot
            self._show_point_values(plot)  # values table
            return  # done
        traces = []  # curves
        family = self.step_results or [self.session.result]  # one run or a family
        for k, res in enumerate(family):  # each run
            try:  # same analysis in that run
                p = res.plot(plot.kind)  # matching plot
            except KeyError:  # missing
                continue  # skip
            for expr in self.probes:  # each probe
                try:  # probe may not exist in this analysis
                    y = evaluate(p, expr)  # values
                except Exception as exc:  # bad probe
                    self.ctx.report("Warning", f"Probe {expr}: {exc}", self.spec.id)  # Problems dock
                    continue  # next
                tag = "" if len(family) == 1 else "  " + ", ".join(f"{a}={format_value(v) if isinstance(v, float) else v}" for a, v in list(res.params.items())[:2])  # step label
                traces.append(Trace(expr + tag, p.x, y, dashed=k > 0 and not self.step_results))  # curve
        for old in ([] if self.step_results else self.session.history[:1]):  # previous run, dashed, for comparison
            try:  # same analysis there
                p = old.plot(plot.kind)  # matching plot
                for expr in self.probes[:2]:  # first probes only
                    traces.append(Trace(expr + " (previous run)", p.x, evaluate(p, expr), colour="#535C6B", dashed=True))  # grey dashed
            except Exception:  # not comparable
                pass  # skip
        bode = plot.kind == "ac"  # AC shows dB and phase
        x_unit = {"tran": "s", "ac": "Hz", "noise": "Hz"}.get(plot.kind, "V")  # x unit
        y_unit = "V/√Hz" if plot.kind == "noise" else ("A" if all(p.strip().upper().startswith("I(") for p in self.probes) else "V")  # y unit
        self.plot.set_traces(traces, log_x=plot.kind in ("ac", "noise"), bode=bode, x_unit=x_unit, y_unit=y_unit)  # draw
        self._refresh_measurements(plot)  # numbers
        self._refresh_filter(plot)  # filter report
        self._refresh_cursors()  # readout

    def _show_point_values(self, plot) -> None:  # .op, .tf, .sens, .pz results
        self.meas_table.setRowCount(0)  # clear
        for name, vals in plot.vectors.items():  # each value
            v = vals[0] if vals else float("nan")  # single value
            row = self.meas_table.rowCount()  # next row
            self.meas_table.insertRow(row)  # add
            self.meas_table.setItem(row, 0, QTableWidgetItem(name))  # name
            text = f"{v.real:.6g} {'+' if v.imag >= 0 else '-'} j{abs(v.imag):.6g}" if isinstance(v, complex) else format_value(v, "A" if name.startswith("i(") else ("V" if name.startswith("v(") else ""), 6)  # value text
            self.meas_table.setItem(row, 1, QTableWidgetItem(text))  # value
        self.plot.set_traces([])  # no curves
        self.plot.message = f"{plot.kind} result: values are in the Probes tab table."  # hint
        self.plot.update()  # repaint

    def _refresh_measurements(self, plot) -> None:  # standard measurements of the first probe
        self.meas_table.setRowCount(0)  # clear
        if not self.probes or plot.kind not in ("tran", "dc"):  # only time and DC sweeps
            return  # nothing
        try:  # probe may fail
            y = evaluate(plot, self.probes[0])  # values
        except Exception:  # bad probe
            return  # nothing
        unit = "A" if self.probes[0].upper().startswith("I(") else "V"  # unit
        for m in MEASUREMENTS:  # each measurement
            v = measure(plot.x, y, m)  # compute
            if not math.isfinite(v):  # not meaningful here
                continue  # skip
            u = {"freq": "Hz", "period": "s", "rise": "s", "fall": "s", "duty": "%", "overshoot": "%"}.get(m, unit)  # unit
            row = self.meas_table.rowCount()  # next row
            self.meas_table.insertRow(row)  # add
            self.meas_table.setItem(row, 0, QTableWidgetItem(f"{m} {self.probes[0]}"))  # name
            self.meas_table.setItem(row, 1, QTableWidgetItem(format_value(v, u)))  # value

    def _refresh_filter(self, plot) -> None:  # filter report for AC sweeps
        if plot.kind != "ac":  # only AC
            self.filter_box.setPlainText("Run an AC sweep to analyse a filter.")  # hint
            return  # done
        nodes = [n for n in ("out", "adc") if f"v({n})" in plot.vectors]  # usual output names
        expr = self.probes[0] if self.probes else (f"V({nodes[0]})" if nodes else "")  # response to analyse
        try:  # probe may fail
            resp = evaluate(plot, expr)  # output
            ref = plot.voltage("in") if "v(in)" in plot.vectors and "/" not in expr else None  # divide by V(in) when present
            report = analyse_filter(plot.x, resp, ref)  # analyse
            head = f"Response: {expr}" + (" / V(in)" if ref else "")  # what was analysed
            self.filter_box.setPlainText("\n".join([head] + report.lines()))  # show
        except Exception as exc:  # nothing to analyse
            self.filter_box.setPlainText(f"Filter analysis needs an output probe: {exc}")  # hint

    def _refresh_cursors(self) -> None:  # cursor readout text
        lines = self.plot.cursor_readout()  # one line per trace
        self.cursor_text.setText("\n".join(lines) if lines else "Left click: cursor A. Right click: cursor B.")  # show

    # ------------------------------------------------------------------ schematic import

    def import_schematic(self) -> None:  # KiCad schematic -> SPICE netlist through kicad-cli
        exe = find_engine("kicad-cli", self.ctx.settings.engine_paths)  # KiCad command line
        schematics = sorted(self.ctx.project.path("pcb").glob("*.kicad_sch"))  # project schematics
        if not schematics:  # none
            self.ctx.report("Warning", "No KiCad schematic in the project's pcb folder yet.", self.spec.id)  # say so
            return  # stop
        if not exe:  # KiCad missing
            self.ctx.report("Warning", "kicad-cli not found, so the schematic cannot be exported to SPICE here.", self.spec.id)  # say so
            return  # stop
        import subprocess  # run kicad-cli
        out = self.ctx.project.path("cache/schematic.cir")  # netlist file
        out.parent.mkdir(parents=True, exist_ok=True)  # folder
        proc = subprocess.run([exe, "sch", "export", "netlist", "--format", "spice", "-o", str(out), str(schematics[0])],  # export
                              capture_output=True, text=True, timeout=120)  # wait
        if proc.returncode != 0 or not out.exists():  # failed
            self.ctx.report("Error", f"kicad-cli: {proc.stderr.strip()}", self.spec.id)  # say so
            return  # stop
        self.set_netlist(out.read_text(encoding="utf-8", errors="replace"))  # load it
        self.ctx.log(f"Imported {schematics[0].name} as a SPICE netlist")  # console

    def familiar_shortcuts(self) -> dict[str, str]:  # Familiar preset keys
        return {"Run": "Ctrl+R / F5", "Cursor A": "Left click", "Cursor B": "Right click", "Zoom": "Wheel", "Reset zoom": "Double click"}  # keys

    def hideEvent(self, event) -> None:  # page hidden
        super().hideEvent(event)  # Qt default

    def closeEvent(self, event) -> None:  # window closing
        self.session.engine.close()  # stop the engine host
        super().closeEvent(event)  # Qt default
