"""Simulate straight from the schematic in the Circuit and PCB workspace (LTspice-style run, probe and plot on the sheet).

Mixed into the Circuit and PCB workspace. The run uses the shared ngspice engine of Circuit simulation, so results are
also listed there and in the project's runs folder. Voltages are written on the nets and currents beside the parts;
the probe tool plots a net's voltage or a part's current in a pane under the sheet.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import QThread, Qt  # background runs and orientation
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,  # widgets
                               QPushButton, QSplitter, QVBoxLayout, QWidget)  # more widgets

from ..engines.eda import schsim  # netlist from the sheet and result mapping
from ..engines.eda.schematic import SchText  # directive notes on the sheet
from ..engines.spice import SimulationError  # engine errors
from .waveform_view import Trace, WaveformView  # plot widget

ANALYSIS_WORDS = (".op", ".tran", ".ac", ".dc", ".noise", ".tf")  # directives that choose an analysis


def analysis_text(kind: str, a: str = "", b: str = "", c: str = "", d: str = "") -> str:  # simulation command text from the dialog fields
    if kind == "Transient":  # time domain: stop time, max step
        return f".tran {a or '10m'}" + (f" 0 {b}" if b else "")  # ".tran 10m" or ".tran 10m 0 1u" (start 0, max step)
    if kind == "AC analysis":  # frequency sweep: points per decade, start, stop
        return f".ac dec {a or '50'} {b or '10'} {c or '1meg'}"  # ".ac dec 50 10 1meg"
    if kind == "DC sweep":  # source sweep: source, start, stop, step
        return f".dc {a or 'V1'} {b or '0'} {c or '5'} {d or '0.1'}"  # ".dc V1 0 5 0.1"
    return ".op"  # operating point


class SchematicSimMixin:  # adds Simulate menu actions to the Circuit and PCB workspace
    """Needs self.sch, self.schematic, self.ctx, self._message, self._clear_messages, self._log and self._record (from the workspace)."""  # class purpose

    def _build_sim_pane(self) -> QWidget:  # schematic over a plot pane (the pane opens on the first probe)
        self.sim_result: schsim.SchSimResult | None = None  # latest run of the drawn sheet
        self.sim_traces: list[Trace] = []  # probed curves
        self._sim_thread: QThread | None = None  # running job
        split = QSplitter(Qt.Vertical)  # schematic above, plot below
        split.addWidget(self.schematic)  # sheet
        pane = QWidget()  # plot pane
        pane.setObjectName("SchSimPane")  # name for tests
        lay = QVBoxLayout(pane)  # layout
        lay.setContentsMargins(0, 0, 0, 0)  # tight
        row = QHBoxLayout()  # pane toolbar
        self.sim_info = QLabel("No simulation yet. Simulate > Run (F9), then click wires or parts with the probe.")  # honesty line
        self.sim_info.setObjectName("SchSimInfo")  # name for tests
        self.sim_info.setWordWrap(True)  # wrap
        row.addWidget(self.sim_info, 1)  # left
        clear = QPushButton("Clear plot")  # remove curves
        clear.clicked.connect(self.sim_clear_plot)  # wire it
        close = QPushButton("Hide")  # hide the pane
        close.clicked.connect(lambda: pane.hide())  # wire it
        row.addWidget(clear)  # add
        row.addWidget(close)  # add
        lay.addLayout(row)  # top
        self.sim_plot = WaveformView()  # LTspice-style waveform pane
        self.sim_plot.setMinimumHeight(160)  # usable
        lay.addWidget(self.sim_plot, 1)  # fill
        split.addWidget(pane)  # bottom
        split.setSizes([520, 220])  # heights
        self.sim_split = split  # kept so the pane height can be set (screenshots, layouts)
        pane.hide()  # opens on the first probe
        self.sim_pane = pane  # remember
        self.schematic.probed.connect(self._sim_probed)  # probe clicks
        return split  # goes into the Schematic tab

    # ---- commands ---------------------------------------------------------------------------
    def sim_command(self) -> str:  # the analysis directive(s) written on the sheet, one per line
        return "\n".join(d for d in schsim.sheet_directives(self.sch) if d.split()[0].lower() in ANALYSIS_WORDS)  # analysis lines

    def set_sim_command(self, text: str) -> SchText:  # replace the sheet's analysis directive with this text (undoable, like editing LTspice's command)
        self.schematic.begin()  # undo step
        keep = []  # notes to keep
        old = None  # existing directive note
        for t in self.sch.texts:  # each note
            first = t.text.strip().split()[:1]  # first word
            if first and first[0].lower() in ANALYSIS_WORDS:  # an analysis directive
                old = old or t  # reuse its place
                continue  # drop it
            keep.append(t)  # keep other notes
        at = old.at if old else self._free_spot()  # where the directive goes
        note = SchText(text.strip(), at)  # new directive note
        self.sch.texts = keep + [note]  # put it on the sheet
        self.schematic.commit(f"Simulation command {text.strip().split()[0]}")  # record
        return note  # placed note

    def _free_spot(self) -> tuple[float, float]:  # bottom-left of the sheet, above the frame (where LTspice users usually keep directives)
        from .pcb_sch_view import PAPER  # sheet sizes
        _w, h = PAPER.get(self.sch.paper, PAPER["A4"])  # sheet height
        return (12.7, round(h - 15.24, 2))  # inside the frame, clear of the title block

    def sim_edit_command(self) -> str | None:  # Simulate > Edit simulation command (dialog)
        dlg = QDialog(self)  # dialog
        dlg.setWindowTitle("Edit simulation command")  # title
        form = QFormLayout(dlg)  # rows
        kind = QComboBox()  # analysis kind
        kind.addItems(["Transient", "AC analysis", "DC sweep", "DC operating point"])  # choices
        fields = [QLineEdit() for _ in range(4)]  # up to four arguments
        labels = [QLabel() for _ in range(4)]  # their names
        preview = QLabel()  # command preview
        preview.setObjectName("Mono")  # monospace
        names = {"Transient": ["Stop time", "Maximum step (optional)", "", ""], "AC analysis": ["Points per decade", "Start frequency", "Stop frequency", ""], "DC sweep": ["Source", "Start", "Stop", "Increment"], "DC operating point": ["", "", "", ""]}  # argument names
        hints = {"Transient": ["10m", "", "", ""], "AC analysis": ["50", "10", "1meg", ""], "DC sweep": ["V1", "0", "5", "0.1"], "DC operating point": ["", "", "", ""]}  # examples

        def refresh() -> None:  # show the right fields and the command text
            k = kind.currentText()  # kind
            for i in range(4):  # each field
                labels[i].setText(names[k][i])  # label
                fields[i].setPlaceholderText(hints[k][i])  # example
                labels[i].setVisible(bool(names[k][i]))  # only used ones
                fields[i].setVisible(bool(names[k][i]))  # only used ones
            preview.setText(analysis_text(k, *[f.text().strip() for f in fields]))  # command

        form.addRow("Analysis", kind)  # first row
        for lab, f in zip(labels, fields):  # argument rows
            form.addRow(lab, f)  # row
            f.textChanged.connect(lambda _t: refresh())  # live preview
        form.addRow("Command", preview)  # preview row
        kind.currentIndexChanged.connect(lambda _i: refresh())  # switch fields
        refresh()  # first fill
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK / Cancel
        buttons.accepted.connect(dlg.accept)  # OK
        buttons.rejected.connect(dlg.reject)  # Cancel
        form.addRow(buttons)  # last row
        if dlg.exec() != QDialog.Accepted:  # cancelled
            return None  # nothing changed
        text = preview.text()  # chosen command
        self.set_sim_command(text)  # write it on the sheet
        return text  # for callers

    def sim_run(self, background: bool = True) -> None:  # Simulate > Run (F9): netlist from the sheet, ngspice, results on the sheet
        from .circuit_sim import _Worker, circuit_session  # shared engine and worker
        session = circuit_session(self.ctx)  # shared circuit and engine
        title = f"{self.ctx.project.model.name or 'Axiom'} schematic"  # netlist title
        doc, engine = self.sch, session.engine  # what to run
        self._clear_messages("SIM")  # old notes
        self.sim_info.setText("Simulating…")  # status
        job = lambda: schsim.simulate(doc, engine, title)  # the work
        if not background:  # tests and the assistant: run here
            try:  # engine errors are expected
                self._sim_done(job())  # show results
            except SimulationError as exc:  # circuit or engine problem
                self._sim_failed(str(exc), exc.log)  # report
            return  # done
        if self._sim_thread is not None:  # already running
            return  # one run at a time
        thread = QThread(self)  # worker thread
        worker = _Worker(job)  # job wrapper
        worker.moveToThread(thread)  # run there
        thread.started.connect(worker.run)  # start
        worker.done.connect(self._sim_done)  # success
        worker.failed.connect(self._sim_failed)  # failure
        worker.done.connect(thread.quit)  # stop the thread
        worker.failed.connect(thread.quit)  # stop the thread
        thread.finished.connect(lambda: setattr(self, "_sim_thread", None))  # free
        self._sim_worker = worker  # keep alive
        self._sim_thread = thread  # remember
        thread.start()  # go

    def _sim_done(self, res: schsim.SchSimResult) -> None:  # results arrived: write them on the sheet
        from .circuit_sim import circuit_session  # shared session
        self.sim_result = res  # keep it
        volts = {net: schsim.format_overlay(v, "V") for net, v in res.op_voltages().items() if not net.upper() in schsim.GROUND_NAMES}  # net tags (ground is 0 by definition)
        amps = {ref: schsim.format_overlay(a, "A") for ref, a in res.part_currents().items()}  # part currents
        self.schematic.set_sim_results(volts, amps)  # draw them
        for note in res.netlist.notes:  # honest notes
            self._message("Warning" if ("Not simulated" in note or "No ground" in note) else "Info", "Simulation", "SIM", note)  # Messages panel
        self._message("Info", "Simulation", "SIM", res.label())  # engine, fidelity and limits
        session = circuit_session(self.ctx)  # shared circuit
        session.netlist = res.netlist.text  # Circuit simulation and instruments see the same circuit
        session.changed.emit()  # tell them
        session.record(res.result, f"Schematic simulation: {res.summary()}")  # project runs folder and model
        self.sim_info.setText(f"{res.summary()}. Fidelity: {res.result.fidelity}. Engineering estimate only; see Messages for limits.")  # honesty line
        self._log(res.summary())  # console
        if self.sim_traces:  # re-probe what was plotted before, with the new values
            labels = [t.label for t in self.sim_traces]  # old probes
            self.sim_traces = []  # start again
            for label in labels:  # each probe
                self._probe_label(label)  # re-add

    def _sim_failed(self, message: str, log: str = "") -> None:  # engine refused the circuit
        self.sim_info.setText(f"Simulation failed: {message.splitlines()[0][:160]}")  # status
        self._message("Error", "Simulation", "SIM", message.splitlines()[0][:300])  # Messages panel
        if log:  # engine output
            self._log("ngspice log:\n" + log[-2000:])  # console (last part)

    def sim_probe(self) -> None:  # Simulate > Probe: click wires for voltages, parts for currents
        self.show_tab("Schematic")  # on the sheet
        if self.sim_result is None:  # nothing to probe yet
            self.sim_run(background=False)  # run first (operating point is quick)
        self.schematic.set_tool("probe")  # probe cursor

    def sim_clear(self) -> None:  # Simulate > Clear results
        self.sim_result = None  # forget
        self.schematic.set_sim_results({}, {})  # remove tags
        self.sim_clear_plot()  # remove curves
        self.sim_info.setText("Results cleared.")  # status

    def sim_clear_plot(self) -> None:  # remove every curve
        self.sim_traces = []  # none
        self.sim_plot.set_traces([])  # empty plot

    def sim_toggle_values(self) -> None:  # Simulate > Show values on the sheet
        self.schematic.show_sim = not self.schematic.show_sim  # flip
        self.schematic.rebuild()  # redraw

    def _sim_probed(self, kind: str, a: str, b: str) -> None:  # the probe tool clicked something
        label = f"V({a})" if kind == "net" else f"I({a}:{b})" if kind == "pin" else f"I({a})"  # probe label
        self._probe_label(label)  # plot it

    def _probe_label(self, label: str) -> Trace | None:  # add one curve by its label: V(net), I(ref) or I(ref:pin)
        res = self.sim_result  # latest run
        if res is None:  # nothing to show
            self.sim_info.setText("Run the simulation first (Simulate > Run, F9).")  # hint
            return None  # nothing
        inner = label[2:-1]  # text inside V( ) or I( )
        try:  # probe may not exist
            if label.startswith("V("):  # voltage
                pt = res.probe_net(inner)  # curve
            elif ":" in inner:  # pin current
                ref, pin = inner.split(":", 1)  # split
                pt = res.probe_pin(ref, pin)  # curve
            else:  # part current
                pt = res.probe_pin(inner)  # curve
        except KeyError as exc:  # nothing there
            self.sim_info.setText(str(exc).strip("'\""))  # explain
            return None  # nothing
        if res.main_kind() == "op":  # one point only
            v = pt.y[0]  # value
            self.sim_info.setText(f"{pt.label} = {schsim.format_overlay(v.real if isinstance(v, complex) else v, pt.unit)} (operating point). Add .tran or .ac with Edit simulation command for waveforms.")  # value
            return None  # no curve
        trace = Trace(pt.label, pt.x, pt.y)  # curve
        self.sim_traces = [t for t in self.sim_traces if t.label != pt.label] + [trace]  # replace an older curve of the same probe
        units = {("V" if t.label.startswith("V(") else "A") for t in self.sim_traces}  # units shown
        self.sim_plot.set_traces(list(self.sim_traces), log_x=res.main_kind() in ("ac", "noise"), bode=res.main_kind() == "ac", x_unit=pt.x_unit, y_unit="/".join(sorted(units)))  # draw
        self.sim_pane.show()  # open the pane
        return trace  # for tests
