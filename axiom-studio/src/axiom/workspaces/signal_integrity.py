"""Signal integrity and EMC workspace: stack-up, net impedance against targets, crosstalk, eye check, trace inductance,
openEMS field-solver runs and Touchstone (S-parameter) files. Settings are saved in si/checks.json in the project.

Quick checks use closed-form formulas (fidelity Low/Medium); the openEMS field solver is the detailed tier (High).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved settings and undo snapshots
import sys  # default Python for openEMS
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # file paths

from PySide6.QtCore import QThread, Qt, Signal  # threads
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,  # widgets
                               QSplitter, QTableWidget, QTableWidgetItem, QTreeWidgetItem, QWidget)  # tables and tree

from ..core.model import Run, new_id  # run records
from ..core.undo import Command  # undoable edits
from ..engines import fasthenry, openems, touchstone  # engines
from ..engines import transmission_line as tl  # formulas
from ..engines.discovery import find_engine  # engine paths
from ..engines.solver import DISCLAIMER, StudyResult  # honest labels
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .analysis import keep_alive  # thread lifetime helper
from .analysis_plots import EyePlot, LinePlot  # plots

NET_COLUMNS = ["Net", "Width mm", "Gap mm (diff)", "Target Ω", "Tol %", "Length mm", "Rise ps", "Interface",  # inputs
               "Z Ω", "Delay ps", "NEXT mV", "Eye", "Verdict"]  # results
INPUTS = 8  # first columns the user edits


@dataclass  # plain record
class NetCheck:  # one net (or differential pair) to check
    net: str  # signal name from the shared model
    width_mm: float = 0.3  # trace width
    gap_mm: float = 0.0  # pair gap (0 = single-ended)
    target_ohm: float = 50.0  # target impedance
    tolerance_pct: float = 10.0  # allowed deviation
    length_mm: float = 50.0  # routed length
    rise_ps: float = 1000.0  # driver edge (10-90 %)
    interface: str = ""  # eye mask name ("" = no eye check)
    neighbour_mm: float = 0.3  # edge spacing to the nearest aggressor, for crosstalk
    results: dict = field(default_factory=dict)  # last quick-check results


@dataclass  # plain record
class SiConfig:  # everything saved for the workspace
    stackup: dict = field(default_factory=lambda: asdict(tl.Stackup()))  # layer pair
    nets: list[dict] = field(default_factory=list)  # NetCheck records


def default_nets(signal_names: list[str]) -> list[NetCheck]:  # pick sensible rows from the project's signals
    rows = []  # result
    for name in signal_names:  # each signal
        up = name.upper()  # case-free match
        if "USB" in up:  # USB pair
            rows.append(NetCheck(name, 0.25, 0.15, 90.0, 10.0, 40.0, 500.0, "USB 2.0 Full Speed (12 Mb/s)"))  # 90 Ω differential
        elif "CAN" in up or "485" in up or "MODBUS" in up:  # field buses
            rows.append(NetCheck(name, 0.3, 0.2, 120.0, 15.0, 100.0, 50000.0, "CAN 1 Mb/s" if "CAN" in up else "RS-485 10 Mb/s"))  # 120 Ω pair
        elif any(k in up for k in ("ENC", "SPI", "CLK", "SCK", "PWM")):  # fast single-ended
            rows.append(NetCheck(name, 0.3, 0.0, 50.0, 15.0, 60.0, 2000.0, "SPI 20 MHz (3.3 V CMOS)" if ("SPI" in up or "SCK" in up) else ""))  # 50 Ω
    if not rows:  # nothing matched
        rows = [NetCheck("USB_DP/USB_DN", 0.25, 0.15, 90.0, 10.0, 40.0, 500.0, "USB 2.0 Full Speed (12 Mb/s)"),  # example pair
                NetCheck("ENC_A", 0.3, 0.0, 50.0, 15.0, 60.0, 2000.0, "")]  # example single-ended
    return rows  # rows


def quick_check(row: NetCheck, st: tl.Stackup) -> dict:  # impedance, delay, crosstalk and eye for one net
    tr = tl.trace_impedance(row.width_mm, st, row.gap_mm or None)  # impedance
    z = tr.zdiff if row.gap_mm else tr.z0  # the impedance that matters
    ok_z = abs(z - row.target_ohm) <= row.target_ohm * row.tolerance_pct / 100.0  # within band
    xt = tl.near_end_crosstalk(row.width_mm, row.neighbour_mm, st, row.length_mm, row.rise_ps)  # crosstalk
    out = {"z_ohm": z, "z0_single_ohm": tr.z0, "delay_ps": tr.delay_ps_per_mm * row.length_mm, "eeff": tr.eeff,  # numbers
           "next_mv": xt.victim_mv, "next_pct": xt.next_actual * 100, "method": tr.method, "impedance_ok": ok_z,  # more
           "suggested_width_mm": tl.width_for_impedance(row.target_ohm, st, row.gap_mm or None)}  # fix hint
    if row.interface in tl.MASKS:  # eye check asked
        eye = tl.eye_diagram(z / 2 if row.gap_mm else z, row.length_mm, tr.delay_ps_per_mm, tl.MASKS[row.interface], row.rise_ps)  # odd-mode line for pairs
        out.update({"eye_pass": eye.passes, "eye_note": eye.note, "eye_height_mv": eye.height_v * 1000, "eye_width_ui": eye.width_ui})  # eye numbers
    return out  # results


class EmsWorker(QThread):  # runs openEMS off the UI thread
    done = Signal(object)  # StudyResult
    line = Signal(str)  # log line

    def __init__(self, python_exe: str, model: openems.LineModel, workdir: Path, memory_gb: float) -> None:  # inputs
        super().__init__()  # Qt setup
        self.python_exe, self.model, self.workdir, self.memory_gb = python_exe, model, workdir, memory_gb  # store
        self.stop_requested = False  # Stop button

    def run(self) -> None:  # thread body
        self.done.emit(openems.run(self.python_exe, self.model, self.workdir, self.memory_gb, lambda: self.stop_requested, self.line.emit))  # run


class Workspace(WorkspaceWidget):  # the SI/EMC workspace
    """Stack-up and net table on the canvas, checks in the tree, details in the inspector."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.config = self._load()  # saved settings
        self.worker: EmsWorker | None = None  # field-solver thread
        bar = QWidget()  # ribbon
        row = QHBoxLayout(bar)  # one row
        row.setContentsMargins(0, 0, 0, 0)  # tight
        for text, slot in (("Run quick checks", self.run_quick), ("Field solver (openEMS)", self.run_field),  # buttons
                           ("Trace inductance", self.run_inductance), ("Open S-parameters…", self.open_touchstone),  # more
                           ("Add net", self.add_net), ("Remove net", self.remove_net)):  # more
            btn = QPushButton(text)  # button
            btn.clicked.connect(slot)  # wire
            row.addWidget(btn)  # add
        row.addStretch(1)  # push left
        self.canvas_layout.addWidget(bar)  # add
        banner = QLabel(DISCLAIMER + " Emissions certification (CE, FCC) needs an accredited EMC lab.")  # fixed honesty line
        banner.setWordWrap(True)  # wrap
        banner.setStyleSheet("background:#3a2a12; color:#F5D9A8; padding:6px; border-radius:4px;")  # amber note
        self.canvas_layout.addWidget(banner)  # add
        self.stack_table = QTableWidget(1, 5)  # stack-up row
        self.stack_table.setHorizontalHeaderLabels(["Type (microstrip/stripline)", "Height mm", "Dk", "Copper mm", "Df"])  # columns
        self.stack_table.setMaximumHeight(70)  # one row
        self.canvas_layout.addWidget(self.stack_table)  # add
        split = QSplitter(Qt.Vertical)  # nets over plots
        self.net_table = QTableWidget(0, len(NET_COLUMNS))  # nets
        self.net_table.setHorizontalHeaderLabels(NET_COLUMNS)  # columns
        self.net_table.itemSelectionChanged.connect(self._show_selected)  # details
        split.addWidget(self.net_table)  # add
        plots = QWidget()  # eye and sweep side by side
        pl = QHBoxLayout(plots)  # row
        pl.setContentsMargins(0, 0, 0, 0)  # tight
        self.eye = EyePlot()  # eye
        self.sweep = LinePlot()  # S-parameters or impedance sweep
        pl.addWidget(self.eye)  # add
        pl.addWidget(self.sweep)  # add
        split.addWidget(plots)  # add
        self.log = QPlainTextEdit()  # log
        self.log.setReadOnly(True)  # read only
        split.addWidget(self.log)  # add
        self.canvas_layout.addWidget(split, 1)  # fill
        self.tree.setHeaderLabel("Checks")  # tree title
        self.details = QLabel("Select a net to see its details.")  # inspector text
        self.details.setWordWrap(True)  # wrap
        self.details.setTextInteractionFlags(Qt.TextSelectableByMouse)  # copyable
        self.inspector_layout.addWidget(self.details)  # add
        self.iface_note = QLabel("Interfaces: " + ", ".join(tl.MASKS) + ". Masks are simplified, not the official compliance masks.")  # mask note
        self.iface_note.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.iface_note)  # add
        self._fill_tables()  # show data
        self.stack_table.itemChanged.connect(self._stack_edited)  # edits
        self.net_table.itemChanged.connect(self._net_edited)  # edits

    # ---- storage and undo ---------------------------------------------------------------------------------
    @property  # computed
    def store_path(self) -> Path:  # si/checks.json
        return self.ctx.project.folder / "si" / "checks.json"  # file

    def _load(self) -> SiConfig:  # saved or default settings
        if self.store_path.exists():  # saved before
            data = json.loads(self.store_path.read_text(encoding="utf-8"))  # parse
            return SiConfig(data.get("stackup", asdict(tl.Stackup())), data.get("nets", []))  # record
        names = [s.name for s in self.ctx.project.model.signals.values()]  # project signals
        return SiConfig(nets=[asdict(n) for n in default_nets(names)])  # defaults

    def _save(self) -> None:  # write si/checks.json
        self.store_path.parent.mkdir(parents=True, exist_ok=True)  # folder
        self.store_path.write_text(json.dumps(asdict(self.config), indent=2), encoding="utf-8")  # save

    def _restore(self, snap: str) -> None:  # set settings from a snapshot
        d = json.loads(snap)  # parse
        self.config = SiConfig(d["stackup"], d["nets"])  # record
        self._save()  # persist
        self._fill_tables()  # redraw

    def commit(self, name: str, mutate) -> None:  # one undo step for an edit
        before = json.dumps(asdict(self.config))  # state before
        mutate()  # change
        after = json.dumps(asdict(self.config))  # state after
        if before == after:  # nothing changed
            return  # no step
        self._restore(before)  # rewind so the command applies it
        self.ctx.project.undo.push(Command(name, lambda: self._restore(after), lambda: self._restore(before), "si"))  # push

    @property  # computed
    def stackup(self) -> tl.Stackup:  # stack-up record
        return tl.Stackup(**self.config.stackup)  # from the saved dict

    def nets(self) -> list[NetCheck]:  # net records
        return [NetCheck(**n) for n in self.config.nets]  # from saved dicts

    # ---- tables -------------------------------------------------------------------------------------------
    def _fill_tables(self) -> None:  # show settings and last results
        self.stack_table.blockSignals(True)  # quiet
        s = self.config.stackup  # dict
        for col, key in enumerate(("kind", "height_mm", "er", "copper_mm", "loss_tangent")):  # columns
            self.stack_table.setItem(0, col, QTableWidgetItem(str(s[key])))  # cell
        self.stack_table.blockSignals(False)  # normal
        self.net_table.blockSignals(True)  # quiet
        rows = self.nets()  # records
        self.net_table.setRowCount(len(rows))  # rows
        for r, n in enumerate(rows):  # each net
            res = n.results  # last results
            eye = "" if "eye_pass" not in res else ("pass" if res["eye_pass"] else "FAIL")  # eye column
            verdict = ""  # overall
            if res:  # checked
                verdict = "OK" if res.get("impedance_ok") and res.get("eye_pass", True) else "Check"  # plain verdict
            values = [n.net, n.width_mm, n.gap_mm, n.target_ohm, n.tolerance_pct, n.length_mm, n.rise_ps, n.interface,  # inputs
                      f"{res['z_ohm']:.1f}" if res else "", f"{res['delay_ps']:.0f}" if res else "",  # impedance and delay
                      f"{res['next_mv']:.0f}" if res else "", eye, verdict]  # crosstalk, eye, verdict
            for c, v in enumerate(values):  # cells
                item = QTableWidgetItem(str(v))  # cell
                if c >= INPUTS:  # result columns are read-only
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)  # lock
                self.net_table.setItem(r, c, item)  # put
            stale = self.net_table.cellWidget(r, 7)  # picker from the last fill
            if stale is not None:  # replace it cleanly
                stale.hide()  # hide at once (deletion waits for the event loop)
            box = QComboBox()  # interface picker
            box.addItems(["", *tl.MASKS])  # options
            box.setCurrentText(n.interface)  # value
            box.currentTextChanged.connect(lambda v, i=r: self.commit("Interface", lambda: self.config.nets[i].__setitem__("interface", v)))  # save
            self.net_table.setCellWidget(r, 7, box)  # column 8
        self.net_table.blockSignals(False)  # normal
        self.tree.clear()  # rebuild tree
        nets_item = QTreeWidgetItem(self.tree, ["Nets"])  # group
        for n in rows:  # each net
            QTreeWidgetItem(nets_item, [n.net])  # row
        nets_item.setExpanded(True)  # open
        for check in ("Stack-up", "Impedance", "Crosstalk (near end)", "Eye diagram", "Trace inductance", "Field solver (openEMS)", "S-parameter file"):  # checks
            QTreeWidgetItem(self.tree, [check])  # row

    def _stack_edited(self, item: QTableWidgetItem) -> None:  # stack-up cell changed
        key = ("kind", "height_mm", "er", "copper_mm", "loss_tangent")[item.column()]  # field
        text = item.text().strip()  # value
        try:  # numbers must parse
            value = text if key == "kind" else float(text)  # typed value
        except ValueError:  # not a number
            self._fill_tables()  # put the old value back
            return  # ignore
        if key == "kind" and value not in ("microstrip", "stripline"):  # only two kinds
            self._fill_tables()  # put the old value back
            return  # ignore
        self.commit("Stack-up", lambda: self.config.stackup.__setitem__(key, value))  # save

    def _net_edited(self, item: QTableWidgetItem) -> None:  # net cell changed
        col, row = item.column(), item.row()  # where
        if col >= INPUTS or col == 7:  # results or interface (combo)
            return  # handled elsewhere
        key = ("net", "width_mm", "gap_mm", "target_ohm", "tolerance_pct", "length_mm", "rise_ps")[col]  # field
        try:  # numbers must parse
            value = item.text() if key == "net" else float(item.text())  # typed value
        except ValueError:  # not a number
            self._fill_tables()  # restore
            return  # ignore
        def apply() -> None:  # change
            self.config.nets[row][key] = value  # set
            self.config.nets[row]["results"] = {}  # old results no longer apply
        self.commit(f"Change {key}", apply)  # save

    def add_net(self) -> None:  # new row
        self.commit("Add net", lambda: self.config.nets.append(asdict(NetCheck(f"NET{len(self.config.nets) + 1}"))))  # default row

    def remove_net(self) -> None:  # delete the selected row
        row = self.net_table.currentRow()  # selection
        if row < 0:  # nothing selected
            return  # nothing to do
        self.commit("Remove net", lambda: self.config.nets.pop(row))  # remove

    # ---- checks -------------------------------------------------------------------------------------------
    def run_quick(self) -> list[dict]:  # closed-form checks for every net
        st = self.stackup  # stack-up
        results = [quick_check(n, st) for n in self.nets()]  # compute
        def apply() -> None:  # store
            for row, res in zip(self.config.nets, results):  # each net
                row["results"] = res  # keep
        self.commit("SI quick checks", apply)  # one undo step
        bad = [n.net for n, r in zip(self.nets(), results) if not r["impedance_ok"] or not r.get("eye_pass", True)]  # problems
        summary = f"{len(results)} nets checked, {len(bad)} need attention" + (f": {', '.join(bad)}" if bad else "")  # one line
        self.ctx.project.model.add_run(Run(new_id("run"), "si", "Closed-form formulas (" + (results[0]["method"] if results else "") + ")",  # run record
                                           "Low", " | ".join(tl.SI_LIMITS), summary))  # limits and summary
        for name in bad:  # Problems dock
            self.ctx.report("Warning", f"SI: {name} is outside its impedance band or eye mask", "si")  # one problem
        self.ctx.log("SI quick checks: " + summary)  # console
        self.log.appendPlainText(summary)  # local log
        if self.net_table.rowCount():  # show the first or selected row
            self.net_table.selectRow(max(0, self.net_table.currentRow()))  # select
            self._show_selected()  # details
        return results  # for tests

    def _show_selected(self) -> None:  # inspector and eye for the selected net
        row = self.net_table.currentRow()  # selection
        nets = self.nets()  # records
        if row < 0 or row >= len(nets):  # nothing
            return  # done
        n = nets[row]  # record
        r = n.results  # last results
        if not r:  # not checked
            self.details.setText(f"{n.net}: not checked yet. Press Run quick checks.")  # hint
            return  # done
        lines = [f"<b>{n.net}</b>", f"Impedance {r['z_ohm']:.1f} Ω (target {n.target_ohm:g} Ω ±{n.tolerance_pct:g} %) by {r['method']}.",  # impedance
                 f"Width for target: {r['suggested_width_mm']:.3f} mm.", f"Delay {r['delay_ps']:.0f} ps over {n.length_mm:g} mm (εeff {r['eeff']:.2f}).",  # fix and delay
                 f"Near-end crosstalk {r['next_pct']:.1f} % ({r['next_mv']:.0f} mV on 3.3 V) at {n.neighbour_mm:g} mm spacing."]  # crosstalk
        if "eye_note" in r:  # eye checked
            lines.append(("Eye passes. " if r["eye_pass"] else "Eye FAILS. ") + r["eye_note"])  # eye
        lines.append("Limits: " + " ".join(tl.SI_LIMITS))  # limits
        self.details.setText("<br>".join(lines))  # show
        if n.interface in tl.MASKS:  # draw the eye
            st = self.stackup  # stack-up
            tr = tl.trace_impedance(n.width_mm, st, n.gap_mm or None)  # line
            z = (tr.zdiff / 2) if n.gap_mm and tr.zdiff else tr.z0  # line impedance used
            mask = tl.MASKS[n.interface]  # mask
            eye = tl.eye_diagram(z, n.length_mm, tr.delay_ps_per_mm, mask, n.rise_ps)  # traces
            swing = mask.swing_v * (mask.load_ohm / (mask.load_ohm + mask.source_ohm)) if mask.load_ohm < 1e5 else mask.swing_v  # settled swing
            self.eye.set_eye(f"{n.net}: {n.interface} (simplified mask)", eye.traces[:60],  # first 60 traces keep it light
                             (swing / 2, mask.min_height_frac * swing, mask.min_width_ui, eye.centre_frac))  # mask diamond
        else:  # no eye
            self.eye.set_eye("", [], None)  # clear

    def run_inductance(self) -> StudyResult | None:  # inductance of the selected net as a straight run
        row = self.net_table.currentRow()  # selection
        nets = self.nets()  # records
        if row < 0 or row >= len(nets):  # nothing
            self.log.appendPlainText("Select a net first.")  # hint
            return None  # nothing
        n = nets[row]  # record
        trace = fasthenry.TracePath([(0.0, 0.0, 0.0), (n.length_mm, 0.0, 0.0)], n.width_mm, self.stackup.copper_mm)  # straight path
        exe = find_engine("fasthenry", self.ctx.settings.engine_paths)  # FastHenry2
        res = fasthenry.run(exe, trace, self.ctx.project.folder / "runs" / "si" / f"fh-{n.net.replace('/', '_')}") if exe else fasthenry.quick_inductance(trace)  # solve
        self.log.appendPlainText(f"{n.net}: {res.summary()} ({res.engine}, fidelity {res.fidelity}). Limits: {' '.join(res.limits)}")  # report
        return res  # for tests

    def run_field(self) -> None:  # openEMS on the selected net (single line, plus a victim at the neighbour spacing)
        if self.worker is not None:  # already running
            return  # one at a time
        row = self.net_table.currentRow()  # selection
        nets = self.nets()  # records
        if row < 0 or row >= len(nets):  # nothing
            self.log.appendPlainText("Select a net first.")  # hint
            return  # nothing
        st = self.stackup  # stack-up
        if st.kind != "microstrip":  # only microstrip is scripted
            self.log.appendPlainText("The field solver script covers microstrip only so far; stripline uses the quick check.")  # honest limit
            return  # nothing
        py = self.ctx.settings.engine_paths.get("openems_python") or sys.executable  # Python with openEMS
        if not openems.has_openems(py):  # module missing
            self.log.appendPlainText("openEMS is not installed for this Python. Install openEMS or set 'openems_python' in Settings engine paths.")  # say so
            return  # nothing
        n = nets[row]  # record
        model = openems.LineModel(n.width_mm, n.length_mm, st, victim_gap_mm=n.neighbour_mm)  # line plus victim
        self.worker = EmsWorker(py, model, self.ctx.project.folder / "runs" / "si" / f"ems-{n.net.replace('/', '_')}", float(self.ctx.settings.solver_ram_gb))  # thread
        self.worker.line.connect(self.log.appendPlainText)  # live log
        self.worker.done.connect(self._field_done)  # result
        keep_alive(self.worker)  # the thread outlives the page if the page closes
        self.worker.start()  # go

    def _field_done(self, res: StudyResult) -> None:  # openEMS finished
        self.worker = None  # free
        self.log.appendPlainText(res.summary() + " Limits: " + " ".join(res.limits))  # report
        if res.ok:  # show curves
            self.ctx.project.model.add_run(Run(new_id("run"), "si", res.engine, res.fidelity, " | ".join(res.limits), res.summary(), res.files))  # record
            series = {k: (list(range(len(v))), v) for k, v in res.history.items() if k.endswith("_db")}  # dB curves
            self.sweep.set_series("openEMS sweep (dB, index = frequency step)", series)  # plot

    def open_touchstone(self, path: str | None = None) -> touchstone.SParams | None:  # load a .sNp file and plot it
        if not path:  # ask
            path, _ = QFileDialog.getOpenFileName(self, "Open S-parameters", str(self.ctx.project.folder), "Touchstone (*.s1p *.s2p *.s3p *.s4p)")  # dialog
        if not path:  # cancelled
            return None  # nothing
        sp = touchstone.read_touchstone(Path(path))  # parse
        ghz = [f / 1e9 for f in sp.freqs]  # x axis
        series = {"S11 dB": (ghz, sp.sij_db(1, 1))}  # reflection
        if sp.ports >= 2:  # transmission
            series["S21 dB"] = (ghz, sp.sij_db(2, 1))  # insertion
        self.sweep.set_series(f"{Path(path).name} ({sp.engine}), x = GHz", series)  # plot
        self.log.appendPlainText(f"Loaded {Path(path).name}: {sp.ports} ports, {len(sp.freqs)} points, Z0 {sp.z0:g} Ω.")  # note
        return sp  # for tests

    def familiar_shortcuts(self) -> dict[str, str]:  # keys
        return {"Run quick checks": "F5", "Field solver": "Ctrl+F5"}  # shortcut set
