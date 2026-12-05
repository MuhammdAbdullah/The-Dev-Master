"""Virtual instruments workspace: one bench with eight instruments; drag a net or part onto a probe field to attach it."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # number checks

from PySide6.QtCore import QMimeData, Qt  # drag data and flags
from PySide6.QtGui import QFont  # big readouts
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFormLayout, QGridLayout, QHBoxLayout,  # widgets
                               QLabel, QLineEdit, QListWidget, QPushButton, QTableWidget, QTableWidgetItem,  # more widgets
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # containers

from ..core.model import Run, new_id  # run records
from ..engines import instruments as inst  # instrument models
from ..engines.spice import SimulationError, format_value, parse_value  # engine helpers
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .circuit_sim import circuit_session  # shared circuit
from .waveform_view import Trace, WaveformView  # plot widget


class ProbeTree(QTreeWidget):  # left tree whose rows can be dragged onto probe fields
    def mimeData(self, items) -> QMimeData:  # drag payload
        data = QMimeData()  # new payload
        data.setText(items[0].text(0) if items else "")  # the net or part name as plain text
        return data  # payload


class ProbeField(QLineEdit):  # a probe tip: accepts a dropped net or part name
    def __init__(self, text: str = "", hint: str = "drop a net here") -> None:  # build
        super().__init__(text)  # Qt setup
        self.setPlaceholderText(hint)  # hint
        self.setAcceptDrops(True)  # accept drops

    def dragEnterEvent(self, event) -> None:  # something dragged over
        if event.mimeData().hasText():  # plain text payload
            event.acceptProposedAction()  # accept

    def dropEvent(self, event) -> None:  # dropped: replace the field
        self.setText(event.mimeData().text().strip())  # set the probe target
        event.acceptProposedAction()  # done


def _big(text: str = "----") -> QLabel:  # large instrument display
    lab = QLabel(text)  # label
    lab.setFont(QFont("Consolas", 26, QFont.Bold))  # big digits
    lab.setAlignment(Qt.AlignCenter)  # centred
    lab.setObjectName("InstrumentDisplay")  # name for styling
    return lab  # label


class Workspace(WorkspaceWidget):  # the Virtual instruments page
    """Bench with multimeter, clamp, scope, generator, logic analyser, power supply, insulation and multifunction testers."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.session = circuit_session(self.ctx)  # shared circuit with Circuit simulation
        self.bench = inst.Bench(self.session.engine, self.session.netlist)  # the bench
        self.panel = inst.PanelModel.demo()  # machine panel model for the panel testers
        self.last_reading: inst.Reading | None = None  # latest reading
        self.readings: list[inst.Reading] = []  # readings saved this session
        tree = ProbeTree()  # draggable tree
        tree.setHeaderLabel("Probe points (drag onto an instrument)")  # header
        tree.setDragEnabled(True)  # allow drags
        tree.setDragDropMode(QAbstractItemView.DragOnly)  # drag out only
        self.splitter.replaceWidget(0, tree)  # put it where the base tree was
        self.tree.deleteLater()  # drop the base tree
        self.tree = tree  # use ours
        self.tabs = QTabWidget()  # one tab per instrument
        self.tabs.setObjectName("Bench")  # name for tests
        self.canvas_layout.addWidget(self.tabs, 1)  # fill the canvas
        self.tabs.addTab(self._multimeter_tab(), "Multimeter")  # DMM
        self.tabs.addTab(self._clamp_tab(), "Current clamp")  # clamp
        self.tabs.addTab(self._scope_tab(), "Oscilloscope")  # scope
        self.tabs.addTab(self._generator_tab(), "Function generator")  # generator
        self.tabs.addTab(self._logic_tab(), "Logic analyser")  # logic analyser
        self.tabs.addTab(self._psu_tab(), "Power supply")  # supply
        self.tabs.addTab(self._insulation_tab(), "Insulation tester")  # insulation
        self.tabs.addTab(self._mft_tab(), "Multifunction tester")  # MFT
        self.honesty = QLabel(inst.NOT_A_CERTIFICATE)  # honesty text
        self.honesty.setObjectName("Honesty")  # name for tests
        self.honesty.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.honesty)  # inspector
        save = QPushButton("Save reading to run report")  # keep the reading
        save.clicked.connect(self.save_reading)  # wire it
        self.inspector_layout.addWidget(save)  # inspector
        self.saved_list = QListWidget()  # saved readings
        self.inspector_layout.addWidget(self.saved_list)  # inspector
        self.session.changed.connect(self._circuit_changed)  # follow the shared circuit
        self._refresh_tree()  # fill the tree

    # ------------------------------------------------------------------ shared circuit

    def _circuit_changed(self) -> None:  # netlist edited in Circuit simulation
        self.bench.netlist = self.session.netlist  # follow it
        self._refresh_tree()  # nets and parts

    def activated(self, carried) -> None:  # user switched here
        self._circuit_changed()  # make sure we measure the latest circuit

    def _refresh_tree(self) -> None:  # nets, parts and panel conductors
        self.tree.clear()  # empty
        nets = QTreeWidgetItem(self.tree, ["Nets"])  # nets group
        for n in ["0"] + self.bench.nets():  # ground and every net
            QTreeWidgetItem(nets, [n])  # one row
        parts = QTreeWidgetItem(self.tree, ["Parts"])  # parts group
        for p in self.bench.components():  # every part
            QTreeWidgetItem(parts, [p])  # one row
        panel = QTreeWidgetItem(self.tree, [f"Panel: {self.panel.name}"])  # panel group
        for c in self.panel.conductors:  # conductors
            QTreeWidgetItem(panel, [c.name])  # one row
        self.tree.expandAll()  # open everything

    # ------------------------------------------------------------------ reading helpers

    def _show(self, reading: inst.Reading, display: QLabel | None = None) -> inst.Reading:  # put a reading on screen
        self.last_reading = reading  # remember
        if display is not None:  # instrument has a display
            display.setText(reading.text)  # show the value
        self.honesty.setText(reading.label() + "\n\n" + inst.NOT_A_CERTIFICATE)  # engine, fidelity, limits
        self.ctx.log(f"{reading.instrument}: {reading.text}")  # console
        return reading  # for callers and tests

    def _guard(self, fn, display: QLabel | None = None):  # run a measurement and report problems instead of crashing
        try:  # engine or input errors
            return fn()  # the measurement
        except SimulationError as exc:  # circuit problem
            for line in exc.log.splitlines()[-20:]:  # engine output
                self.ctx.log(line)  # console
            self.ctx.report("Error", f"Instrument: {exc}", self.spec.id)  # Problems dock
        except (KeyError, ValueError, RuntimeError) as exc:  # bad probe point or setting
            self.ctx.report("Error", f"Instrument: {exc}", self.spec.id)  # Problems dock
        if display is not None:  # show the error state
            display.setText("Err")  # meter style
        return None  # nothing measured

    def save_reading(self) -> None:  # add the latest reading to the project's runs
        r = self.last_reading  # latest
        if r is None:  # nothing yet
            return  # ignore
        self.readings.append(r)  # keep
        self.saved_list.addItem(f"{r.instrument}: {r.text}")  # list it
        self.ctx.project.model.add_run(Run(new_id("run"), "instruments", r.engine, r.fidelity, r.limits, f"{r.instrument}: {r.text}"))  # project record

    # ------------------------------------------------------------------ multimeter

    def _multimeter_tab(self) -> QWidget:  # DMM front panel
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        self.dmm_display = _big()  # display
        lay.addWidget(self.dmm_display)  # add
        form = QFormLayout()  # settings
        self.dmm_mode = QComboBox()  # dial
        self.dmm_mode.addItems(inst.Multimeter.MODES)  # positions
        form.addRow("Function", self.dmm_mode)  # row
        self.dmm_red = ProbeField("out", "net (V, Ω) or part (A)")  # red lead
        form.addRow("Red lead", self.dmm_red)  # row
        self.dmm_black = ProbeField("0")  # black lead
        form.addRow("Black lead", self.dmm_black)  # row
        self.dmm_loading = QCheckBox("Include the meter's 10 MΩ input")  # loading
        self.dmm_loading.setChecked(True)  # default
        form.addRow(self.dmm_loading)  # row
        lay.addLayout(form)  # add
        btn = QPushButton("Measure")  # measure
        btn.clicked.connect(lambda: self.measure_multimeter())  # wire it
        lay.addWidget(btn)  # add
        lay.addStretch(1)  # push up
        return w  # tab

    def measure_multimeter(self) -> inst.Reading | None:  # one DMM reading
        def go() -> inst.Reading:  # the measurement
            dmm = inst.Multimeter(self.bench)  # meter
            dmm.loading = self.dmm_loading.isChecked()  # loading choice
            return self._show(dmm.measure(self.dmm_mode.currentText(), self.dmm_red.text().strip(), self.dmm_black.text().strip() or "0"), self.dmm_display)  # read
        return self._guard(go, self.dmm_display)  # safely

    # ------------------------------------------------------------------ clamp

    def _clamp_tab(self) -> QWidget:  # clamp meter
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        self.clamp_display = _big()  # display
        lay.addWidget(self.clamp_display)  # add
        form = QFormLayout()  # settings
        self.clamp_mode = QComboBox()  # dial
        self.clamp_mode.addItems(inst.CurrentClamp.MODES)  # positions
        form.addRow("Function", self.clamp_mode)  # row
        self.clamp_target = ProbeField("R1", "drop a part here")  # jaw target
        form.addRow("Around", self.clamp_target)  # row
        lay.addLayout(form)  # add
        btn = QPushButton("Measure")  # measure
        btn.clicked.connect(lambda: self.measure_clamp())  # wire it
        lay.addWidget(btn)  # add
        lay.addStretch(1)  # push up
        return w  # tab

    def measure_clamp(self) -> inst.Reading | None:  # one clamp reading
        return self._guard(lambda: self._show(inst.CurrentClamp(self.bench).measure(self.clamp_mode.currentText(), self.clamp_target.text().strip()), self.clamp_display), self.clamp_display)  # read

    # ------------------------------------------------------------------ oscilloscope

    def _scope_tab(self) -> QWidget:  # 4-channel scope
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        self.scope_view = WaveformView()  # screen
        self.scope_view.divisions = (10, 8)  # graticule
        self.scope_view.message = "Drop nets on the channels, then press Run."  # hint
        lay.addWidget(self.scope_view, 1)  # add
        grid = QGridLayout()  # channel rows
        self.scope_src, self.scope_vdiv, self.scope_cpl = [], [], []  # per-channel widgets
        for n in range(4):  # CH1..CH4
            grid.addWidget(QLabel(f"CH{n + 1}"), n, 0)  # label
            src = ProbeField("V(in)" if n == 0 else ("V(out)" if n == 1 else ""), "V(net), V(a,b) or I(part)")  # source
            vdiv = QLineEdit("0.5")  # volts per division
            cpl = QComboBox()  # coupling
            cpl.addItems(["DC", "AC"])  # choices
            for c, wdg in enumerate((src, QLabel("V/div"), vdiv, cpl), start=1):  # place the row
                grid.addWidget(wdg, n, c)  # add
            self.scope_src.append(src)  # keep
            self.scope_vdiv.append(vdiv)  # keep
            self.scope_cpl.append(cpl)  # keep
        lay.addLayout(grid)  # add
        row = QHBoxLayout()  # timebase and trigger
        self.scope_tdiv = QLineEdit("200u")  # seconds per division
        self.scope_trig_ch = QComboBox()  # trigger source
        self.scope_trig_ch.addItems(["CH1", "CH2", "CH3", "CH4"])  # choices
        self.scope_trig_level = QLineEdit("0.5")  # trigger level
        self.scope_trig_slope = QComboBox()  # slope
        self.scope_trig_slope.addItems(["rising", "falling"])  # choices
        self.scope_trig_mode = QComboBox()  # mode
        self.scope_trig_mode.addItems(["auto", "normal", "single"])  # choices
        self.scope_settle = QLineEdit("0")  # settle time
        self.scope_math = QLineEdit("")  # math channel
        self.scope_math.setPlaceholderText("Math, e.g. V(in)-V(out)")  # hint
        for lab, wdg in (("Time/div", self.scope_tdiv), ("Trigger", self.scope_trig_ch), ("Level", self.scope_trig_level),  # pairs
                         ("", self.scope_trig_slope), ("", self.scope_trig_mode), ("Skip first", self.scope_settle), ("", self.scope_math)):  # pairs
            if lab:  # labelled
                row.addWidget(QLabel(lab))  # label
            row.addWidget(wdg)  # widget
        run = QPushButton("Run")  # acquire
        run.clicked.connect(lambda: self.acquire_scope())  # wire it
        row.addWidget(run)  # add
        lay.addLayout(row)  # add
        self.scope_meas = QTableWidget(0, 8)  # measurements
        self.scope_meas.setHorizontalHeaderLabels(["Ch", "Vpp", "Mean", "RMS", "Freq", "Duty", "Rise", "Fall"])  # columns
        self.scope_meas.setMaximumHeight(140)  # compact
        lay.addWidget(self.scope_meas)  # add
        return w  # tab

    def acquire_scope(self) -> inst.ScopeCapture | None:  # one triggered screen
        def go() -> inst.ScopeCapture:  # the acquisition
            scope = inst.Oscilloscope(self.bench)  # scope
            for n in range(4):  # channels
                scope.channels[n] = inst.ScopeChannel(self.scope_src[n].text().strip(), parse_value(self.scope_vdiv[n].text() or "1"),  # source and scale
                                                      0.0, self.scope_cpl[n].currentText(), bool(self.scope_src[n].text().strip()))  # coupling and on
            scope.time_per_div = parse_value(self.scope_tdiv.text())  # timebase
            scope.trigger_channel = self.scope_trig_ch.currentIndex()  # trigger source
            scope.trigger_level = parse_value(self.scope_trig_level.text() or "0")  # level
            scope.trigger_slope = self.scope_trig_slope.currentText()  # slope
            scope.trigger_mode = self.scope_trig_mode.currentText()  # mode
            scope.settle_time = parse_value(self.scope_settle.text() or "0")  # skip start-up
            scope.math = self.scope_math.text().strip()  # math channel
            cap = scope.acquire()  # run
            traces = []  # screen traces
            for k, ys in cap.traces.items():  # each channel
                n = int(k[2:]) - 1 if k.startswith("CH") else 0  # channel index
                vdiv = scope.channels[n].volts_per_div if k.startswith("CH") else scope.channels[0].volts_per_div  # scale
                traces.append(Trace(f"{k} {format_value(vdiv, 'V')}/div", cap.t, ys, scale=vdiv))  # trace in divisions
            self.scope_view.set_traces(traces, x_unit="s", y_unit="div")  # draw
            self.scope_view.view = (-scope.pretrigger * 10 * scope.time_per_div, (1 - scope.pretrigger) * 10 * scope.time_per_div)  # full screen width
            self.scope_view.update()  # repaint
            self.scope_meas.setRowCount(0)  # clear
            for k, m in cap.measurements.items():  # each channel
                row = self.scope_meas.rowCount()  # next row
                self.scope_meas.insertRow(row)  # add
                vals = [k, format_value(m["pp"], "V"), format_value(m["avg"], "V"), format_value(m["rms"], "V"),  # amplitude
                        format_value(m["freq"], "Hz") if math.isfinite(m["freq"]) else "--", f"{m['duty']:.1f} %" if math.isfinite(m["duty"]) else "--",  # timing
                        format_value(m["rise"], "s") if math.isfinite(m["rise"]) else "--", format_value(m["fall"], "s") if math.isfinite(m["fall"]) else "--"]  # edges
                for c, v in enumerate(vals):  # each cell
                    self.scope_meas.setItem(row, c, QTableWidgetItem(v))  # fill
            self._show(cap.reading)  # honesty
            return cap  # capture
        return self._guard(go)  # safely

    # ------------------------------------------------------------------ function generator

    def _generator_tab(self) -> QWidget:  # generator front panel
        w = QWidget()  # container
        form = QFormLayout(w)  # rows
        g = self.bench.generator  # model
        self.fg_node = ProbeField(g.node, "drop the net to drive")  # output
        self.fg_wave = QComboBox()  # waveform
        self.fg_wave.addItems(["sine", "square", "triangle", "ramp", "sweep", "dc"])  # shapes
        self.fg_freq, self.fg_amp, self.fg_off = QLineEdit("1k"), QLineEdit("1"), QLineEdit("0")  # main settings
        self.fg_duty, self.fg_stop, self.fg_time = QLineEdit("50"), QLineEdit("10k"), QLineEdit("10m")  # extra settings
        self.fg_on = QCheckBox("Output on")  # output switch
        for lab, wdg in (("Output to net", self.fg_node), ("Waveform", self.fg_wave), ("Frequency (Hz)", self.fg_freq),  # rows
                         ("Amplitude (Vpp)", self.fg_amp), ("Offset (V)", self.fg_off), ("Duty (%)", self.fg_duty),  # rows
                         ("Sweep to (Hz)", self.fg_stop), ("Sweep time (s)", self.fg_time)):  # rows
            form.addRow(lab, wdg)  # add
        form.addRow(self.fg_on)  # switch
        apply = QPushButton("Apply to bench")  # apply
        apply.clicked.connect(self.apply_generator)  # wire it
        form.addRow(apply)  # add
        form.addRow(QLabel("Output impedance 50 Ω. The generator drives the shared circuit for every instrument on this bench."))  # note
        return w  # tab

    def apply_generator(self) -> None:  # copy the panel into the bench model
        g = self.bench.generator  # model
        try:  # bad numbers
            g.node = self.fg_node.text().strip()  # output net
            g.waveform = self.fg_wave.currentText()  # shape
            g.frequency, g.amplitude, g.offset = parse_value(self.fg_freq.text()), parse_value(self.fg_amp.text()), parse_value(self.fg_off.text())  # main
            g.duty, g.sweep_stop, g.sweep_time = parse_value(self.fg_duty.text()), parse_value(self.fg_stop.text()), parse_value(self.fg_time.text())  # extra
            g.enabled = self.fg_on.isChecked()  # switch
        except ValueError as exc:  # bad input
            self.ctx.report("Error", f"Function generator: {exc}", self.spec.id)  # say so
            return  # stop
        self.ctx.log(f"Function generator: {g.waveform} {format_value(g.frequency, 'Hz')} {g.amplitude:g} Vpp on {g.node or 'nothing'} ({'on' if g.enabled else 'off'})")  # console
        self.last_reading = inst._reading("generator", g.frequency, "Hz", f"{g.waveform} {format_value(g.frequency, 'Hz')}", "SPICE source on the bench")  # record
        self.honesty.setText(self.last_reading.label())  # honesty

    # ------------------------------------------------------------------ logic analyser

    def _logic_tab(self) -> QWidget:  # 16-channel logic analyser
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        self.la_view = WaveformView()  # digital traces
        self.la_view.message = "Drop nets on channels D0..D15, then Capture."  # hint
        lay.addWidget(self.la_view, 1)  # add
        grid = QGridLayout()  # channel fields
        self.la_fields = []  # 16 probe fields
        for n in range(16):  # D0..D15
            f = ProbeField("", f"D{n}")  # field
            self.la_fields.append(f)  # keep
            grid.addWidget(QLabel(f"D{n}"), n // 4, (n % 4) * 2)  # label
            grid.addWidget(f, n // 4, (n % 4) * 2 + 1)  # field
        lay.addLayout(grid)  # add
        row = QHBoxLayout()  # settings
        self.la_rate, self.la_dur, self.la_thr = QLineEdit("1meg"), QLineEdit("2m"), QLineEdit("1.65")  # rate, duration, threshold
        self.la_proto = QComboBox()  # protocol
        self.la_proto.addItems(["uart", "i2c", "spi", "can"])  # choices
        self.la_pins = QLineEdit("rx=D0")  # pin map
        self.la_opts = QLineEdit("baudrate=9600")  # options
        for lab, wdg in (("Rate", self.la_rate), ("Length", self.la_dur), ("Threshold", self.la_thr), ("Decoder", self.la_proto),  # pairs
                         ("Pins", self.la_pins), ("Options", self.la_opts)):  # pairs
            row.addWidget(QLabel(lab))  # label
            row.addWidget(wdg)  # widget
        cap = QPushButton("Capture and decode")  # go
        cap.clicked.connect(lambda: self.capture_logic())  # wire it
        row.addWidget(cap)  # add
        lay.addLayout(row)  # add
        self.la_list = QListWidget()  # decoded items
        self.la_list.setMaximumHeight(140)  # compact
        lay.addWidget(self.la_list)  # add
        return w  # tab

    def capture_logic(self):  # capture, draw and decode
        def go():  # the capture
            la = inst.LogicAnalyser(self.bench)  # instrument
            la.probes = {f"D{n}": f.text().strip() for n, f in enumerate(self.la_fields) if f.text().strip()}  # attached channels
            if not la.probes:  # nothing attached
                raise ValueError("Attach at least one channel (drag a net onto D0).")  # tell the user
            la.samplerate, la.duration, la.threshold = parse_value(self.la_rate.text()), parse_value(self.la_dur.text()), parse_value(self.la_thr.text())  # settings
            cap, reading = la.capture()  # run
            traces = []  # one stepped trace per channel, stacked
            for k, (name, samples) in enumerate(cap.channels.items()):  # each channel
                t = [i / cap.samplerate for i in range(len(samples))]  # time
                traces.append(Trace(name, t, [s * 0.8 + 1.2 * (len(cap.channels) - 1 - k) for s in samples]))  # stacked levels
            self.la_view.set_traces(traces, x_unit="s", y_unit="")  # draw
            pins = dict(p.split("=", 1) for p in self.la_pins.text().split() if "=" in p)  # decoder pin -> channel
            opts = dict(o.split("=", 1) for o in self.la_opts.text().split() if "=" in o)  # options
            self.la_list.clear()  # clear
            ann, dec_reading = inst.LogicAnalyser.decode(cap, self.la_proto.currentText(), pins, opts)  # decode
            for a in ann:  # each item
                self.la_list.addItem(f"{format_value(a.start, 's')}  {a.decoder}: {a.text}")  # list it
            self._show(dec_reading)  # honesty (decoder engine)
            return ann  # items
        return self._guard(go)  # safely

    # ------------------------------------------------------------------ power supply

    def _psu_tab(self) -> QWidget:  # two-channel bench supply
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        grid = QGridLayout()  # channel rows
        self.psu_fields = []  # (node, volts, limit, on, display) per channel
        for n, psu in enumerate(self.bench.supplies):  # each channel
            node, volts, limit, on = ProbeField("", "+ terminal net"), QLineEdit(f"{psu.voltage:g}"), QLineEdit(f"{psu.current_limit:g}"), QCheckBox("On")  # controls
            disp = _big("--.-- V  -.--- A")  # display
            disp.setFont(QFont("Consolas", 16, QFont.Bold))  # smaller than the DMM
            for c, wdg in enumerate((QLabel(f"CH{psu.name}"), node, QLabel("V"), volts, QLabel("I limit"), limit, on)):  # row
                grid.addWidget(wdg, n * 2, c)  # place
            grid.addWidget(disp, n * 2 + 1, 0, 1, 7)  # display under the row
            self.psu_fields.append((node, volts, limit, on, disp))  # keep
        lay.addLayout(grid)  # add
        btn = QPushButton("Apply and read outputs")  # apply
        btn.clicked.connect(lambda: self.update_supplies())  # wire it
        lay.addWidget(btn)  # add
        lay.addStretch(1)  # push up
        return w  # tab

    def update_supplies(self) -> list[dict] | None:  # apply settings and read V/I with CV/CC mode
        def go() -> list[dict]:  # the update
            for psu, (node, volts, limit, on, _d) in zip(self.bench.supplies, self.psu_fields):  # each channel
                psu.node, psu.voltage, psu.current_limit, psu.enabled = node.text().strip(), parse_value(volts.text()), parse_value(limit.text()), on.isChecked()  # settings
            rows = self.bench.supply_status()  # read outputs
            for psu, (_n, _v, _l, _o, disp) in zip(self.bench.supplies, self.psu_fields):  # each display
                row = next((r for r in rows if r["name"] == psu.name), None)  # its row
                disp.setText(f"{row['voltage']:.3f} V  {row['current']:.3f} A  {row['mode']}" if row else "OFF")  # show (mode in words)
            reading = inst._reading("psu", None, "", "; ".join(f"CH{r['name']} {r['voltage']:.3f} V {r['current']:.3f} A {r['mode']}" for r in rows) or "outputs off",  # summary
                                    self.session.engine.resolve_backend())  # engine
            self._show(reading)  # honesty
            return rows  # rows
        return self._guard(go)  # safely

    # ------------------------------------------------------------------ insulation tester

    def _insulation_tab(self) -> QWidget:  # insulation resistance tester
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        self.ir_display = _big()  # display
        lay.addWidget(self.ir_display)  # add
        form = QFormLayout()  # settings
        self.ir_voltage = QComboBox()  # test voltage
        self.ir_voltage.addItems([f"{v} V" for v in inst.InsulationTester.VOLTAGES])  # 250/500/1000
        self.ir_voltage.setCurrentIndex(1)  # 500 V
        self.ir_cond = ProbeField("", "all live conductors (or drop one)")  # conductor
        form.addRow("Test voltage", self.ir_voltage)  # row
        form.addRow("Conductor to PE", self.ir_cond)  # row
        lay.addLayout(form)  # add
        btn = QPushButton("Test (hold for 60 s)")  # test
        btn.clicked.connect(lambda: self.measure_insulation())  # wire it
        lay.addWidget(btn)  # add
        self.ir_details = QLabel("")  # leakage and time constant
        self.ir_details.setWordWrap(True)  # wrap
        lay.addWidget(self.ir_details)  # add
        lay.addStretch(1)  # push up
        return w  # tab

    def measure_insulation(self) -> inst.Reading | None:  # one insulation test
        def go() -> inst.Reading:  # the test
            volts = int(self.ir_voltage.currentText().split()[0])  # test voltage
            r = inst.InsulationTester(self.panel).measure(volts, self.ir_cond.text().strip() or None)  # measure
            d = r.details  # numbers
            self.ir_details.setText(f"Conductors: {', '.join(d['conductors'])}. Leakage {format_value(d['leakage_A'], 'A')}, "  # leakage
                                    f"charging time constant {format_value(d['time_constant_s'], 's')}.")  # charging
            return self._show(r, self.ir_display)  # show
        return self._guard(go, self.ir_display)  # safely

    # ------------------------------------------------------------------ multifunction tester

    def _mft_tab(self) -> QWidget:  # multifunction tester for machine panels
        w = QWidget()  # container
        lay = QVBoxLayout(w)  # column
        lay.addWidget(QLabel(f"Panel: {self.panel.name}. Sequence: PE continuity, insulation, voltage, residual voltage, function checks."))  # what it does
        btn = QPushButton("Run test sequence")  # go
        btn.clicked.connect(lambda: self.run_mft())  # wire it
        lay.addWidget(btn)  # add
        self.mft_table = QTableWidget(0, 4)  # results
        self.mft_table.setObjectName("MftResults")  # name for tests
        self.mft_table.setHorizontalHeaderLabels(["Check", "Reading", "Reference limit", "Result"])  # columns
        lay.addWidget(self.mft_table, 1)  # add
        self.mft_summary = QLabel("")  # summary
        self.mft_summary.setWordWrap(True)  # wrap
        lay.addWidget(self.mft_summary)  # add
        return w  # tab

    def run_mft(self) -> inst.Reading | None:  # full sequence
        def go() -> inst.Reading:  # the sequence
            r = inst.MultifunctionTester(self.panel).run_all()  # run
            self.mft_table.setRowCount(0)  # clear
            for t in r.details["results"]:  # each check
                row = self.mft_table.rowCount()  # next row
                self.mft_table.insertRow(row)  # add
                verdict = {True: "Within limit", False: "OUTSIDE limit", None: "Not run"}[t.passed]  # words, not colour alone
                for c, v in enumerate((t.name, format_value(t.value, t.unit) if t.value is not None else "--", t.limit, verdict)):  # cells
                    self.mft_table.setItem(row, c, QTableWidgetItem(v))  # fill
            self.mft_summary.setText(r.text + ". " + inst.NOT_A_CERTIFICATE)  # summary with the fixed line
            return self._show(r)  # honesty
        return self._guard(go)  # safely

    def familiar_shortcuts(self) -> dict[str, str]:  # Familiar preset keys
        return {"Measure": "Enter on a field", "Cursor A": "Left click", "Cursor B": "Right click"}  # keys
