"""Part builder: part number or datasheet in; symbol, footprint, 3D body, SPICE model and driver out, after the user checks the values."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # name helpers
from pathlib import Path  # file paths

from PySide6.QtCore import QRectF, Qt  # core Qt types
from PySide6.QtGui import QColor, QPainter, QPen  # drawing
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,  # widgets, part 1
                               QPushButton, QTableWidget, QTableWidgetItem, QTreeWidgetItem, QWidget)  # widgets, part 2

from ..core.model import Part  # shared model record
from ..engines import part_builder as pb  # part builder engine
from ..ui.workspace_base import WorkspaceWidget  # common skeleton

PARTS_FOLDER = "parts"  # project subfolder for built parts
PIN_TYPES = ("input", "output", "bidirectional", "tri_state", "passive", "power_in", "power_out", "open_collector", "no_connect", "unspecified")  # KiCad pin types


class FootprintPreview(QWidget):  # draws the generated pads and body outline
    def __init__(self) -> None:  # empty preview
        super().__init__()  # Qt setup
        self.part: pb.PartSpec | None = None  # part shown
        self.setMinimumSize(260, 220)  # size

    def paintEvent(self, _e) -> None:  # draw pads
        p = QPainter(self)  # painter
        p.fillRect(self.rect(), QColor("#101418"))  # board colour
        if not self.part:  # nothing yet
            return  # done
        try:  # package may be unknown
            pads, (bw, bh), _kind = pb.make_pads(self.part)  # layout
        except ValueError as exc:  # cannot build
            p.setPen(QColor("#F5A524"))  # amber
            p.drawText(self.rect().adjusted(8, 8, -8, -8), Qt.TextWordWrap, f"▲ {exc}")  # say why
            return  # done
        ext = max([abs(d.x) + d.w / 2 for d in pads] + [abs(d.y) + d.h / 2 for d in pads] + [bw / 2, bh / 2])  # extent
        k = min(self.width(), self.height()) * 0.42 / max(ext, 0.1)  # mm to pixels
        cx, cy = self.width() / 2, self.height() / 2  # centre
        p.setPen(QPen(QColor("#F5D90A"), 1))  # body outline
        p.drawRect(QRectF(cx - bw / 2 * k, cy - bh / 2 * k, bw * k, bh * k))  # body
        for d in pads:  # each pad
            colour = QColor("#E5484D") if d.number == "1" else QColor("#B0B7C0")  # pin 1 red
            r = QRectF(cx + (d.x - d.w / 2) * k, cy + (d.y - d.h / 2) * k, d.w * k, d.h * k)  # rectangle
            if d.drill:  # through hole
                p.setBrush(colour)  # fill
                p.setPen(Qt.NoPen)  # no outline
                p.drawEllipse(r)  # round pad
            else:  # SMD
                p.fillRect(r, colour)  # pad
        p.setPen(QColor("#9aa"))  # caption colour
        p.drawText(6, self.height() - 6, f"{self.part.get('package')}  {len(pads)} pads  (simplified IPC-7351, check the land pattern)")  # caption


class Workspace(WorkspaceWidget):  # the Part builder workspace
    """Library manager layout: built parts left, values and pins centre, footprint preview right."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.part: pb.PartSpec | None = None  # part being built
        self._filling = False  # true while tables are being filled (ignore edit signals)
        row = QHBoxLayout()  # input row
        self.pn = QLineEdit()  # part number
        self.pn.setPlaceholderText("Part number, for example VL53L1X or STM32F411CEU6")  # hint
        self.btn_lookup = QPushButton("Read part number")  # decode
        self.btn_pdf = QPushButton("Read datasheet…")  # PDF
        for w in (QLabel("Part"), self.pn, self.btn_lookup, self.btn_pdf):  # order
            row.addWidget(w)  # add
        self.canvas_layout.addLayout(row)  # top
        self.status = QLabel("Give a part number or a datasheet.")  # flagged count
        self.status.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.status)  # under the input
        self.values = QTableWidget(0, 6)  # extracted values
        self.values.setHorizontalHeaderLabels(["Value", "Reading", "Confidence", "Source", "Evidence", "Checked"])  # headers
        self.canvas_layout.addWidget(self.values, 2)  # main area
        prow = QHBoxLayout()  # pin table header row
        self.pins_ok = QCheckBox("Pin table checked against the datasheet")  # confirmation
        self.pins_src = QLabel("")  # where pins came from
        prow.addWidget(QLabel("Pins"))  # title
        prow.addWidget(self.pins_src, 1)  # source
        prow.addWidget(self.pins_ok)  # confirm
        self.canvas_layout.addLayout(prow)  # header
        self.pins = QTableWidget(0, 3)  # pin table
        self.pins.setHorizontalHeaderLabels(["Number", "Name", "Type"])  # headers
        self.canvas_layout.addWidget(self.pins, 2)  # area
        brow = QHBoxLayout()  # action buttons
        self.btn_build = QPushButton("Build files")  # write outputs
        self.btn_add = QPushButton("Add to project")  # into the System Model
        brow.addWidget(self.btn_build)  # add
        brow.addWidget(self.btn_add)  # add
        brow.addStretch(1)  # push left
        self.canvas_layout.addLayout(brow)  # bottom
        self.limits = QLabel("Limits: " + pb.LIMITS)  # honest limits
        self.limits.setWordWrap(True)  # wrap
        self.limits.setStyleSheet("color:#9aa;font-size:11px;")  # quiet
        self.canvas_layout.addWidget(self.limits)  # bottom
        self.preview = FootprintPreview()  # pads
        self.inspector_layout.addWidget(self.preview)  # right panel
        self.outputs = QLabel("")  # files written
        self.outputs.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.outputs)  # right panel
        self.btn_lookup.clicked.connect(lambda: self.lookup(self.pn.text()))  # wire
        self.pn.returnPressed.connect(lambda: self.lookup(self.pn.text()))  # Enter
        self.btn_pdf.clicked.connect(self._ask_pdf)  # wire
        self.values.itemChanged.connect(self._value_edited)  # edits and ticks
        self.pins.itemChanged.connect(self._pin_edited)  # pin edits
        self.pins_ok.toggled.connect(self._pins_checked)  # confirm pins
        self.btn_build.clicked.connect(self.build_files)  # wire
        self.btn_add.clicked.connect(self.add_to_project)  # wire
        self.tree.itemClicked.connect(self._open_built)  # reopen a built part
        self._fill_library()  # left tree
        self._refresh()  # empty state

    # ---- input -------------------------------------------------------------------------
    def lookup(self, pn: str) -> pb.PartSpec | None:  # decode a part number
        if not pn.strip():  # nothing typed
            return None  # nothing to do
        self.part = pb.from_part_number(pn)  # decode
        self.ctx.log(f"Part builder: read {pn.strip()} ({len(self.part.values)} values, {len(self.part.flagged())} to check)")  # console
        self._refresh()  # show it
        return self.part  # result

    def _ask_pdf(self) -> None:  # pick a datasheet
        path, _ = QFileDialog.getOpenFileName(self, "Read datasheet", str(self.ctx.project.folder), "PDF (*.pdf)")  # dialog
        if path:  # chosen
            self.read_pdf(Path(path))  # read it

    def read_pdf(self, path: Path) -> pb.PartSpec | None:  # read a datasheet PDF
        try:  # bad or scanned PDFs are reported
            pages = pb.pdf_pages(path)  # text per page
        except Exception as exc:  # failure
            self.ctx.report("Error", f"Datasheet {Path(path).name}: {exc}", self.spec.id)  # Problems dock
            return None  # stop
        pn = self.pn.text().strip() or Path(path).stem  # part number or file name
        base = pb.from_part_number(pn) if self.part is None or self.part.part_number != pn else self.part  # start from what we know
        self.part = pb.read_datasheet(pages, base)  # add datasheet values (better confidence wins)
        self.part.part_number = pn  # keep the name
        self.part.put("datasheet", Path(path).name, "high", "file chosen by the user")  # remember the file
        self.ctx.log(f"Part builder: read {len(pages)} pages of {Path(path).name}")  # console
        self._refresh()  # show it
        return self.part  # result

    # ---- tables ------------------------------------------------------------------------
    def _refresh(self) -> None:  # fill tables and preview from self.part
        self._filling = True  # ignore item signals
        s = self.part  # current part
        rows = list(s.values.values()) if s else []  # values
        self.values.setRowCount(len(rows))  # size
        for r, v in enumerate(rows):  # each value
            cells = [v.key, v.value, ("▲ " if v.flagged else "✓ ") + v.confidence, v.source, v.evidence]  # text cells (shape plus word)
            for c, text in enumerate(cells):  # each cell
                item = QTableWidgetItem(text)  # cell
                if c != 1:  # only the reading is editable
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)  # read-only
                if v.flagged:  # needs checking
                    item.setBackground(QColor("#5a4512"))  # amber tint
                self.values.setItem(r, c, item)  # put it
            tick = QTableWidgetItem("")  # checked column
            tick.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)  # checkbox only
            tick.setCheckState(Qt.Checked if v.confirmed or v.confidence == "high" else Qt.Unchecked)  # state
            self.values.setItem(r, 5, tick)  # put it
        self.values.resizeColumnsToContents()  # fit
        pins = s.pins if s else []  # pins
        self.pins.setRowCount(len(pins))  # size
        for r, p in enumerate(pins):  # each pin
            for c, text in enumerate((p.number, p.name, p.type)):  # cells
                self.pins.setItem(r, c, QTableWidgetItem(text))  # put it
        self.pins_src.setText(f"from {s.pins_source}" if s and s.pins_source else "")  # source
        self.pins_ok.setChecked(bool(s and s.pins_confirmed))  # state
        flagged = s.flagged() if s else []  # still to check
        if s:  # a part is loaded
            self.status.setText((f"▲ {len(flagged)} item(s) to check before adding to the project: " + ", ".join(flagged)) if flagged else "✓ Every value is checked.")  # status
        self.btn_add.setEnabled(bool(s) and not flagged)  # only when everything is checked
        self.btn_build.setEnabled(bool(s))  # build any time (files say UNCONFIRMED)
        self.preview.part = s  # preview
        self.preview.update()  # redraw
        self._filling = False  # back to normal

    def _value_edited(self, item: QTableWidgetItem) -> None:  # user changed a reading or ticked a box
        if self._filling or not self.part:  # filling or empty
            return  # ignore
        key = self.values.item(item.row(), 0).text()  # which value
        v = self.part.values[key]  # record
        if item.column() == 1 and item.text() != v.value:  # reading changed by the user
            v.value, v.source, v.confidence, v.confirmed = item.text(), "typed by the user", "high", True  # the user's value wins
        elif item.column() == 5:  # checkbox
            v.confirmed = item.checkState() == Qt.Checked  # confirmed or not
        self._refresh()  # update flags

    def _pin_edited(self, item: QTableWidgetItem) -> None:  # user changed a pin
        if self._filling or not self.part:  # filling or empty
            return  # ignore
        p = self.part.pins[item.row()]  # the pin
        text = item.text().strip()  # new text
        if item.column() == 0:  # number
            p.number = text  # set
        elif item.column() == 1:  # name
            p.name = text  # set
        elif text in PIN_TYPES:  # valid type
            p.type = text  # set
        else:  # invalid type
            self.ctx.report("Warning", f"Pin type must be one of: {', '.join(PIN_TYPES)}", "parts")  # tell the user
        self.part.pins_confirmed = False  # changed pins need a fresh check
        self._refresh()  # update

    def _pins_checked(self, on: bool) -> None:  # confirm the pin table
        if self._filling or not self.part:  # filling or empty
            return  # ignore
        self.part.pins_confirmed = on  # store
        self._refresh()  # update

    def confirm_all(self) -> None:  # tick every value and the pin table (used after the user reviews; tests)
        if self.part:  # a part is loaded
            for v in self.part.values.values():  # each value
                v.confirmed = True  # checked
            self.part.pins_confirmed = True  # pins checked
            self._refresh()  # update

    # ---- outputs -----------------------------------------------------------------------
    def part_folder(self) -> Path:  # parts/<part number>
        name = re.sub(r"[^A-Za-z0-9_.-]", "_", self.part.part_number) if self.part else "part"  # safe name
        return self.ctx.project.path(PARTS_FOLDER) / name  # folder

    def build_files(self) -> dict[str, Path]:  # write symbol, footprint, STEP, SPICE, driver and record
        if not self.part:  # nothing loaded
            return {}  # nothing
        files = pb.build_all(self.part, self.part_folder())  # write everything
        if "footprint_error" in files:  # footprint could not be made
            self.ctx.report("Warning", f"Part builder: {files.pop('footprint_error')}", "parts")  # tell the user
        rel = [str(f.relative_to(self.ctx.project.folder)) for f in files.values()]  # names
        self.outputs.setText("Files:\n" + "\n".join(rel) + ("\n\n▲ Files are marked UNCONFIRMED until every value is checked." if self.part.flagged() else ""))  # show them
        self.ctx.log(f"Part builder: wrote {len(rel)} files for {self.part.part_number}")  # console
        self._fill_library()  # left tree
        return files  # result

    def add_to_project(self) -> Part | None:  # add the part to the System Model (one undo step)
        if not self.part or self.part.flagged():  # not ready
            self.ctx.report("Warning", "Check every flagged value first", "parts")  # tell the user
            return None  # stop
        files = self.build_files()  # fresh files with confirmed values
        m = self.ctx.project.model  # shared model
        letter = {"R": "R", "C": "C"}.get(self.part.get("component"), "U")  # designator letter
        n = 1  # first free number
        while m.part_by_designator(f"{letter}{n}"):  # taken
            n += 1  # next
        fp = self.part.get("kicad_footprint") or f"axiom_parts:{pb.footprint_name(self.part)}"  # footprint id
        part = Part(f"part-{letter.lower()}{n}-{abs(hash(self.part.part_number)) % 10000:04d}", f"{letter}{n}", self.part.part_number, fp,  # record, part 1
                    str(files["step"].relative_to(self.ctx.project.folder)) if "step" in files else "",  # 3D model
                    props={"mpn": self.part.part_number, "manufacturer": self.part.get("manufacturer"),  # props, part 1
                           "part_builder": str(self.part_folder().relative_to(self.ctx.project.folder)),  # where its files are
                           "interface": self.part.get("interface"), "supply_v": f"{self.part.get('supply_min_v')}..{self.part.get('supply_max_v')}"})  # props, part 2
        self.ctx.project.cmd_add_part(part, "parts")  # undoable add
        self.ctx.log(f"Part builder: added {part.designator} ({part.value}) to the project")  # console
        return part  # the new part

    # ---- library tree ------------------------------------------------------------------
    def _fill_library(self) -> None:  # parts built in this project
        self.tree.clear()  # rebuild
        folder = self.ctx.project.path(PARTS_FOLDER)  # parts/
        for rec in sorted(folder.glob("*/part.json")) if folder.exists() else []:  # each built part
            try:  # broken records are skipped
                spec = pb.PartSpec.from_json(rec.read_text(encoding="utf-8"))  # read
            except Exception:  # unreadable
                continue  # skip
            item = QTreeWidgetItem([("▲ " if spec.flagged() else "✓ ") + spec.part_number])  # row
            item.setData(0, Qt.UserRole, str(rec))  # remember
            self.tree.addTopLevelItem(item)  # add

    def _open_built(self, item: QTreeWidgetItem) -> None:  # reopen a part from the library
        rec = item.data(0, Qt.UserRole)  # record path
        if rec:  # a part row
            self.part = pb.PartSpec.from_json(Path(rec).read_text(encoding="utf-8"))  # load
            self.pn.setText(self.part.part_number)  # show the number
            self._refresh()  # show it

    def familiar_shortcuts(self) -> dict[str, str]:  # library manager style keys
        return {"Ctrl+N": "New part from datasheet", "Ctrl+B": "Build files"}  # layout conventions only
