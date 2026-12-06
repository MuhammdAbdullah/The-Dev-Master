"""Documents and manufacturing: combined BOM, build instructions, drawings, exploded views and exports, linked to the model."""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # revision names
from pathlib import Path  # file paths

from PySide6.QtCore import QByteArray, Qt  # core Qt types
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap  # drawing
from PySide6.QtSvg import QSvgRenderer  # SVG preview
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,  # widgets, part 1
                               QScrollArea, QSlider, QTableWidget, QTableWidgetItem, QTabWidget,  # widgets, part 2
                               QTreeWidgetItem, QVBoxLayout, QWidget)  # widgets, part 3

from ..engines import manufacturing as mf  # documents engine
from . import cad_properties as cadprops  # custom properties of the CAD part
from ..engines.kicad import KiCadCli, PcbInfo, read_pcb  # board data and kicad-cli
from ..ui.workspace_base import WorkspaceWidget  # common skeleton

OUT_FOLDER = "outputs"  # project subfolder for generated documents
OUTPUTS = (  # output id, title, what it depends on
    ("bom_csv", "Combined BOM (CSV)", "model + board"),  # BOM
    ("pnp_csv", "Pick-and-place (CSV)", "board"),  # placement
    ("build_md", "Build instructions", "model + board"),  # steps
    ("drawings_pdf", "Drawings (PDF)", "model + board"),  # PDF pack
    ("assembly_dxf", "Exploded assembly (DXF)", "model + board"),  # DXF
    ("assembly_step", "Assembly bodies (STEP)", "model + board"),  # STEP
    ("gerber", "Fabrication pack (Gerber X2 + drill)", "board, needs kicad-cli"),  # Gerbers
    ("board_step", "Board 3D (STEP)", "board, needs kicad-cli"),  # board STEP
)  # end outputs


BOM_SHEET = "CAD assembly BOM (with fasteners)"  # sheet-list entry for the assembly bill of materials
CAD_SHEET = "CAD part (exact geometry)"  # sheet-list entry for the drawing made from the real CAD solid


class Workspace(WorkspaceWidget):  # the Documents and manufacturing workspace
    """Drawing/BOM manager layout: outputs left, BOM / steps / drawings tabs centre, details right."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.pcb: PcbInfo | None = None  # board data, if the project has a board
        self.lines: list[mf.BomLine] = []  # current BOM
        self.items: list[mf.AssemblyItem] = []  # assembly bodies
        self.ledger = mf.OutputLedger(self.ctx.project.path(OUT_FOLDER) / "ledger.json")  # what each output was built from
        bar = QHBoxLayout()  # toolbar
        self.btn_refresh = QPushButton("Update from project")  # rebuild everything shown
        self.source = QComboBox()  # BOM filter
        self.source.addItems(["All sources", *mf.SOURCES])  # filter values
        self.btn_rev = QPushButton("Save BOM revision")  # snapshot for change marks
        self.btn_all = QPushButton("Export all")  # every output
        for w in (self.btn_refresh, self.source, self.btn_rev, self.btn_all):  # order
            bar.addWidget(w)  # add it
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # toolbar on top
        self.tabs = QTabWidget()  # BOM, steps, drawings
        self.canvas_layout.addWidget(self.tabs, 1)  # fill the space
        self.table = QTableWidget(0, 8)  # BOM table
        self.table.setHorizontalHeaderLabels(["Item", "Qty", "Designators", "Value", "Footprint", "MPN", "Source", "Changed"])  # headers
        self.tabs.addTab(self.table, "Combined BOM")  # tab 1
        self.steps = QPlainTextEdit()  # build instructions
        self.steps.setReadOnly(True)  # generated text
        self.tabs.addTab(self.steps, "Build instructions")  # tab 2
        drawings = QWidget()  # drawings tab
        drawings_box = QVBoxLayout(drawings)  # its layout
        row = QHBoxLayout()  # sheet picker and explode slider
        self.sheet_pick = QComboBox()  # which sheet
        self.explode = QSlider(Qt.Horizontal)  # explode amount
        self.explode.setRange(0, 30)  # 0..3.0
        self.explode.setValue(10)  # 1.0
        self.explode_label = QLabel("Explode 1.0")  # value
        for w in (QLabel("Sheet"), self.sheet_pick, QLabel("Explode"), self.explode, self.explode_label):  # order
            row.addWidget(w)  # add it
        drawings_box.addLayout(row)  # controls
        self.preview = QLabel()  # rendered sheet
        self.preview.setAlignment(Qt.AlignCenter)  # centre
        scroll = self.scroll = QScrollArea()  # scrolls big sheets
        scroll.setWidget(self.preview)  # put the picture in
        scroll.setWidgetResizable(True)  # follow size
        drawings_box.addWidget(scroll, 1)  # fill
        self.tabs.addTab(drawings, "Drawings")  # tab 3
        self.limits = QLabel(f"BOM: {mf.LIMITS_BOM}\nDrawings: {mf.LIMITS_DRAWING}")  # honest limits
        self.limits.setWordWrap(True)  # wrap
        self.limits.setStyleSheet("color:#9aa;font-size:11px;")  # quiet
        self.canvas_layout.addWidget(self.limits)  # bottom
        self.detail = QLabel("Select an output on the left.")  # inspector text
        self.detail.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.detail)  # inspector
        self.btn_export_one = QPushButton("Export selected")  # one output
        self.inspector_layout.addWidget(self.btn_export_one)  # inspector
        self.btn_refresh.clicked.connect(self.refresh)  # wire
        self.source.currentTextChanged.connect(lambda _t: self._fill_table())  # filter
        self.btn_rev.clicked.connect(self.save_revision)  # wire
        self.btn_all.clicked.connect(self.export_all)  # wire
        self.btn_export_one.clicked.connect(self._export_selected)  # wire
        self.sheet_pick.currentIndexChanged.connect(lambda _i: self._render_sheet())  # wire
        self.explode.valueChanged.connect(self._on_explode)  # wire
        self.tree.itemClicked.connect(self._on_output_click)  # wire
        self.ctx.project.model.changed.connect(self._on_model_changed)  # linked: model changes turn outputs amber
        self.refresh()  # first fill

    # ---- data --------------------------------------------------------------------------
    def _board_path(self) -> Path | None:  # the project's .kicad_pcb, if any
        rel = self.ctx.project.model.files.get("kicad_pcb")  # recorded by the PCB workspace
        if rel and self.ctx.project.path(rel).exists():  # recorded and present
            return self.ctx.project.path(rel)  # use it
        found = sorted(self.ctx.project.path("pcb").glob("*.kicad_pcb"))  # look in pcb/
        return found[0] if found else None  # first one or none

    def _sources(self) -> list[Path]:  # engine files the outputs depend on
        b = self._board_path()  # board
        return [b] if b else []  # list

    def fingerprint(self) -> str:  # current state of everything the outputs use
        return mf.fingerprint(self.ctx.project.model, self._sources())  # hash

    def refresh(self) -> None:  # rebuild BOM, steps, drawings and output states from the project
        b = self._board_path()  # board file
        try:  # a broken board file is reported, not fatal
            self.pcb = read_pcb(b) if b else None  # read it
        except Exception as exc:  # parse error
            self.pcb = None  # no board data
            self.ctx.report("Error", f"Could not read {b.name}: {exc}", self.spec.id)  # Problems dock
        rev_name, previous = mf.latest_revision(self.ctx.project.path(OUT_FOLDER) / "revisions")  # last snapshot
        self.lines = mf.build_bom(self.ctx.project.model, self.pcb)  # BOM
        self.lines += cadprops.bom_lines(cadprops.load(self.ctx.project.path(cadprops.FILE)), len(self.lines) + 1)  # CAD part and components that have a part number or description
        if previous:  # compare with it
            mf.mark_changes(self.lines, previous)  # mark new and changed lines
        self.rev_name = rev_name  # remember for the header
        self.items = mf.assembly_from_model(self.ctx.project.model, self.pcb)  # bodies
        self._set_explode_range()  # slider follows the saved explode steps
        self._fill_table()  # BOM tab
        self.steps.setPlainText(mf.build_steps_markdown(self.ctx.project.model.name, mf.build_steps(self.ctx.project.model, self.lines, self.pcb)))  # steps tab
        self.sheet_pick.blockSignals(True)  # avoid re-render per item
        self.sheet_pick.clear()  # rebuild the sheet list
        self.sheet_pick.addItem("Exploded assembly")  # always available
        for it in self.items:  # one manufacturing drawing per body
            self.sheet_pick.addItem(f"Part: {it.name}")  # sheet entry
        if self._cad_part_shape() is not None:  # the CAD workspace has built a feature part
            self.sheet_pick.addItem(CAD_SHEET)  # drawn from the real solid
        if self._assembly_components():  # the CAD assembly has components (fasteners included)
            self.sheet_pick.addItem(BOM_SHEET)  # BOM grouped by designation
        self.sheet_pick.blockSignals(False)  # back on
        self._render_sheet()  # drawings tab
        self._fill_outputs()  # output states

    def _fill_table(self) -> None:  # BOM rows, filtered by source
        flt = self.source.currentText()  # filter
        rows = [l for l in self.lines if flt == "All sources" or l.source == flt]  # visible lines
        self.table.setRowCount(len(rows))  # size
        for r, l in enumerate(rows):  # each row
            vals = [str(l.item), str(l.qty), " ".join(l.designators), l.value, l.footprint, l.mpn, l.source,  # cells, part 1
                    {"new": "▲ new", "changed": "~ changed"}.get(l.changed, "")]  # change mark: shape plus word, never colour alone
            for c, v in enumerate(vals):  # each cell
                cell = QTableWidgetItem(v)  # cell
                if l.changed:  # changed since the last revision
                    cell.setBackground(QColor("#5a4512"))  # amber tint (the word says it too)
                self.table.setItem(r, c, cell)  # put it
        self.table.resizeColumnsToContents()  # fit

    def sheets(self) -> list[mf.Sheet]:  # every drawing sheet
        name = self.ctx.project.model.name  # project name
        out = [self._exploded_sheet()]  # exploded view first
        for i, it in enumerate(self.items, start=1):  # one drawing per body
            out.append(mf.part_drawing(name, it.name, it.size, f"MFG-{i:03d}"))  # three-view drawing
        cad_sheet = self._cad_part_sheet()  # drawing of the real CAD part, when there is one
        if cad_sheet is not None:  # exists
            out.append(cad_sheet)  # after the part drawings
        bom_sheet = self._bom_sheet()  # CAD assembly BOM
        if bom_sheet is not None:  # components exist
            out.append(bom_sheet)  # last
        return out  # sheets

    def _saved_assembly(self):  # the CAD assembly file as an Assembly, None when there is none or it cannot be read
        try:  # a broken file is not fatal
            from ..engines import assembly as asm  # reader
            path = self.ctx.project.path("cad/assembly.json")  # file
            return asm.load_assembly(path) if path.exists() else None  # content
        except Exception:  # unreadable
            return None  # none

    def _step_count(self) -> int:  # number of saved explode steps of the CAD assembly (0 = use the plain explode factor)
        a = self._saved_assembly()  # assembly
        return len(a.explode_steps) if a is not None and a.components else 0  # steps

    def _explode_local(self, a) -> dict:  # unplaced shapes of the saved assembly's components (read from the project files; components that cannot be read are left out)
        from ..engines import assembly_structure as ast  # sub-assemblies
        from ..engines import fasteners as fst  # library parts
        def leaf(source: str):  # one part, fastener or STEP file
            if source.startswith("fastener:"):  # library part
                return fst.from_source_key(source)  # built from its key
            from ..engines import cad  # STEP reader
            return cad.occt_read_step(self.ctx.project.path("cad/chassis.step" if source == "chassis" else "cad/part.step" if source == "part" else source))  # file
        local = {}  # result
        for c in a.components:  # each
            src = c.mirror_of and next((x.source for x in a.components if x.name == c.mirror_of), c.source) or c.source  # a mirror uses its seed's part
            try:  # one unreadable file does not stop the drawing
                local[c.name] = ast.build_local(src, leaf, lambda r: self.ctx.project.path(r))  # shape
            except Exception as exc:  # explain
                self.ctx.report("Warning", f"Exploded drawing: {c.name} left out ({exc})", self.spec.id)  # Problems dock
        return local  # shapes

    def _exploded_sheet(self):  # the exploded drawing: from the CAD assembly's saved explode steps when it has some, else the plain factor on the model bodies
        name = self.ctx.project.model.name  # project name
        a = self._saved_assembly()  # CAD assembly
        if a is None or not a.components or not a.explode_steps:  # no saved steps
            return mf.exploded_sheet(name, self.items, self.lines, self.explode.value() / 10)  # old behaviour
        from ..engines import assembly_view as av  # explode offsets
        try:  # needs OpenCASCADE and readable files
            local = self._explode_local(a)  # shapes
            a.components = [c for c in a.components if c.name in local]  # only what could be read
            progress = self.explode.value() / 10  # slider counts tenths of a step
            items = av.exploded_items(a, local, progress)  # boxes moved by the saved steps
        except Exception as exc:  # fall back
            self.ctx.report("Warning", f"Exploded drawing from the saved steps failed ({exc}); using the plain explode factor", self.spec.id)  # Problems dock
            return mf.exploded_sheet(name, self.items, self.lines, self.explode.value() / 10)  # old behaviour
        n = len(a.explode_steps)  # steps
        return mf.exploded_sheet(name, items, self.lines, 0.0, note=f"Saved explode steps of the CAD assembly: {min(progress, n):.1f} of {n}. Components drawn as bounding boxes.")  # sheet

    def _assembly_components(self) -> list:  # components of the CAD assembly, [] when none
        try:  # a broken file is not fatal
            from ..engines import assembly as asm  # assembly file reader
            return asm.load_assembly(self.ctx.project.path("cad/assembly.json")).components  # components
        except Exception:  # unreadable
            return []  # none

    def _bom_sheet(self):  # BOM table of the CAD assembly with fasteners grouped by designation
        comps = self._assembly_components()  # components
        if not comps:  # nothing
            return None  # no sheet
        from ..engines import drawing_bom  # BOM grouping
        def load_sub(rel: str):  # a saved sub-assembly file, None when missing or unreadable
            try:  # a broken file is not fatal
                from ..engines import assembly as asm  # reader
                path = self.ctx.project.path(rel)  # file
                return asm.load_assembly(path) if path.exists() else None  # content
            except Exception:  # unreadable
                return None  # not listed
        return drawing_bom.bom_sheet(self.ctx.project.model.name, "assembly", drawing_bom.assembly_bom(comps, load_sub))  # sheet, sub-assembly parts included

    def _cad_part_shape(self):  # the CAD workspace's feature part as an OpenCASCADE shape, or None
        path = self.ctx.project.path("cad/part.step")  # exported by Mechanical CAD
        if not path.exists():  # not built
            return None  # nothing
        try:  # needs the OpenCASCADE wheel
            from ..engines import cad  # STEP reader
            return cad.occt_read_step(path)  # solid
        except Exception as exc:  # no OCP or unreadable file
            self.ctx.report("Warning", f"CAD part drawing skipped: {exc}", self.spec.id)  # explain
            return None  # no sheet

    def _drawing_spec(self) -> dict | None:  # options saved in cad/drawing.json, or None for the plain three views
        path = self.ctx.project.path("cad/drawing.json")  # file
        if not path.exists():  # none saved
            return None  # plain
        try:  # tolerate a bad file
            import json  # parse
            data = json.loads(path.read_text(encoding="utf-8"))  # options
            return {k: data[k] for k in ("fmt", "projection", "sections", "details", "frames", "datums", "dims") if k in data}  # known keys only
        except (OSError, ValueError):  # unreadable
            return None  # plain

    def _cad_part_sheet(self):  # three views from hidden-line projection of the real solid
        shape = self._cad_part_shape()  # solid
        if shape is None:  # none
            return None  # no sheet
        spec = self._drawing_spec()  # saved by the Drawing ribbon (sections, details, GD&T, sheet format)
        if spec is not None:  # use the richer drawing builder
            from ..engines import drawing_views  # section, detail, dimensions, GD&T
            try:  # a bad saved spec is reported, not fatal
                return drawing_views.build_drawing(self.ctx.project.model.name, "CAD part", shape, f"MFG-{len(self.items) + 1:03d}", **spec)  # sheet
            except Exception as exc:  # explain and fall back
                self.ctx.report("Warning", f"Drawing options skipped: {exc}", self.spec.id)  # Problems dock
        from ..engines import drawing_hlr  # hidden-line projection
        number = cadprops.load(self.ctx.project.path(cadprops.FILE)).get("part", {}).get("Part number", "")  # the CAD part's own part number, if typed
        return drawing_hlr.part_drawing_from_shape(self.ctx.project.model.name, "CAD part", shape, number or f"MFG-{len(self.items) + 1:03d}")  # sheet

    def _render_sheet(self) -> None:  # draw the chosen sheet in the preview
        idx = max(0, self.sheet_pick.currentIndex())  # chosen sheet
        name = self.ctx.project.model.name  # project name
        if idx == 0:  # exploded view
            sheet = self._exploded_sheet()  # build it
        elif idx > len(self.items):  # the real CAD part or the assembly BOM
            sheet = None  # not chosen yet
            if self.sheet_pick.currentText() == BOM_SHEET:  # BOM
                sheet = self._bom_sheet()  # build it
            else:  # CAD part
                sheet = self._cad_part_sheet()  # build it
            sheet = sheet or self._exploded_sheet()  # exploded view if the part vanished
        else:  # a part drawing
            it = self.items[idx - 1]  # the body
            sheet = mf.part_drawing(name, it.name, it.size, f"MFG-{idx:03d}")  # build it
        renderer = QSvgRenderer(QByteArray(mf.sheet_svg(sheet).encode()))  # SVG renderer
        width = max(600, self.scroll.viewport().width() - 4)  # fit the visible width
        img = QImage(width, int(width * sheet.height / sheet.width), QImage.Format_RGB32)  # same shape as the sheet
        img.fill(QColor("white"))  # paper
        p = QPainter(img)  # draw
        renderer.render(p)  # render
        p.end()  # done
        self.preview.setPixmap(QPixmap.fromImage(img))  # show
        self.current_sheet = sheet  # remember for tests

    def resizeEvent(self, event) -> None:  # keep the sheet fitted to the window
        super().resizeEvent(event)  # Qt handling
        if self.tabs.currentIndex() == 2:  # drawings tab visible
            self._render_sheet()  # redraw at the new size

    def _set_explode_range(self) -> None:  # with saved explode steps the slider runs from 0 to the number of steps (tenths); without them it is the plain factor 0 to 3
        n = self._step_count()  # steps
        want = (0, 10 * n, 10 * n) if n else (0, 30, 10)  # (min, max, value)
        if (self.explode.minimum(), self.explode.maximum()) != want[:2] or getattr(self, "_explode_steps", 0) != n:  # changed
            self._explode_steps = n  # remember
            self.explode.blockSignals(True)  # no render yet
            self.explode.setRange(want[0], want[1])  # range
            self.explode.setValue(want[2])  # fully exploded for steps, factor 1.0 otherwise
            self.explode.blockSignals(False)  # back on
        self._on_explode_label(self.explode.value())  # text

    def _on_explode_label(self, v: int) -> None:  # slider text
        n = getattr(self, "_explode_steps", 0)  # steps
        self.explode_label.setText(f"Step {v / 10:.1f} of {n}" if n else f"Explode {v / 10:.1f}")  # show the value

    def _on_explode(self, v: int) -> None:  # explode slider moved
        self._on_explode_label(v)  # show the value
        if self.sheet_pick.currentIndex() <= 0:  # exploded view shown
            self._render_sheet()  # redraw

    # ---- outputs -----------------------------------------------------------------------
    def output_state(self, output: str) -> str:  # "up to date", "out of date" or "not made"
        if output not in self.ledger.entries:  # never generated
            return "not made"  # say so
        return "out of date" if self.ledger.stale(output, self.fingerprint()) else "up to date"  # compare fingerprints

    def _fill_outputs(self) -> None:  # left tree with every output and its state
        self.tree.clear()  # rebuild
        marks = {"up to date": "✓", "out of date": "▲", "not made": "○"}  # shape plus word
        for oid, title, dep in OUTPUTS:  # each output
            state = self.output_state(oid)  # its state
            item = QTreeWidgetItem([f"{marks[state]} {title}: {state}"])  # row
            item.setData(0, Qt.UserRole, oid)  # remember id
            if state == "out of date":  # amber when its source changed
                item.setForeground(0, QColor("#F5A524"))  # amber text (the word says it too)
            self.tree.addTopLevelItem(item)  # add

    def _on_model_changed(self, *_args) -> None:  # project changed somewhere else
        self._fill_outputs()  # outputs it touches turn amber

    def _on_output_click(self, item: QTreeWidgetItem) -> None:  # show details of one output
        oid = item.data(0, Qt.UserRole)  # output id
        entry = next(o for o in OUTPUTS if o[0] == oid)  # its row
        files = self.ledger.entries.get(oid, {}).get("files", [])  # last files
        self.selected_output = oid  # remember
        self.detail.setText(f"{entry[1]}\nDepends on: {entry[2]}\nState: {self.output_state(oid)}\nFiles: " + (", ".join(files) or "none yet"))  # details

    def _export_selected(self) -> None:  # export the output chosen on the left
        oid = getattr(self, "selected_output", "")  # chosen id
        if oid:  # something chosen
            self.export(oid)  # export it

    def export(self, oid: str) -> list[Path]:  # make one output; returns the files written
        out = self.ctx.project.path(OUT_FOLDER)  # target folder
        out.mkdir(parents=True, exist_ok=True)  # make it
        name = self.ctx.project.model.name.replace(" ", "_") or "project"  # file name stem
        fp = self.fingerprint()  # state used
        files: list[Path] = []  # written files
        try:  # report failures, do not crash
            if oid == "bom_csv":  # BOM
                f = out / f"{name}_BOM.csv"  # file
                f.write_text(mf.bom_csv(self.lines), encoding="utf-8")  # write
                files.append(f)  # keep
            elif oid == "pnp_csv":  # placement
                if not self.pcb:  # no board
                    raise RuntimeError("No board file in this project yet")  # honest
                f = out / f"{name}_pick_and_place.csv"  # file
                f.write_text(mf.pick_and_place_csv(self.pcb), encoding="utf-8")  # write
                files.append(f)  # keep
            elif oid == "build_md":  # steps
                f = out / f"{name}_build_instructions.md"  # file
                f.write_text(self.steps.toPlainText(), encoding="utf-8")  # write
                files.append(f)  # keep
            elif oid == "drawings_pdf":  # PDF pack
                files.append(mf.sheet_pdf(self.sheets(), out / f"{name}_drawings.pdf"))  # write
            elif oid == "assembly_dxf":  # DXF
                f = out / f"{name}_exploded.dxf"  # file
                f.write_text(mf.sheet_dxf(self._exploded_sheet()), encoding="utf-8")  # write
                files.append(f)  # keep
            elif oid == "assembly_step":  # STEP bodies
                files.append(mf.exploded_step(out / f"{name}_assembly.step", self.ctx.project.model.name, self.items, 0.0))  # assembled position
            elif oid in ("gerber", "board_step"):  # needs kicad-cli
                cli, board = KiCadCli(), self._board_path()  # tool and board
                if not board:  # no board
                    raise RuntimeError("No board file in this project yet")  # honest
                if not cli.available:  # not installed here
                    raise RuntimeError("kicad-cli was not found (it ships with the Windows installer). Skipped.")  # honest
                files.append(cli.gerbers(board, out / "fab") if oid == "gerber" else cli.step(board, out / f"{name}_board.step"))  # run it
        except Exception as exc:  # any failure
            self.ctx.report("Warning", f"{oid}: {exc}", self.spec.id)  # Problems dock
            return []  # nothing written
        rel = [str(f.relative_to(self.ctx.project.folder)) for f in files]  # project-relative names
        self.ledger.record(oid, fp, rel)  # remember what it was built from
        self.ctx.log(f"Documents: wrote {', '.join(rel)}")  # console
        self._fill_outputs()  # states
        return files  # written

    def export_all(self) -> dict[str, list[Path]]:  # every output that can be made here
        return {oid: self.export(oid) for oid, _t, _d in OUTPUTS}  # each one

    def save_revision(self) -> None:  # snapshot the BOM so later changes are marked
        name = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")  # revision name
        mf.save_revision(self.ctx.project.path(OUT_FOLDER) / "revisions", name, self.lines)  # write it
        self.ctx.log(f"Documents: BOM revision {name} saved")  # console
        self.refresh()  # clear change marks

