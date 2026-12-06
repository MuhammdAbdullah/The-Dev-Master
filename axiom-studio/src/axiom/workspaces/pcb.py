"""Circuit and PCB workspace: KiCad schematic and board inside Axiom Studio (layout conventions like Altium/OrCAD)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import shutil  # copy files into the project
from pathlib import Path  # file paths

from PySide6.QtCore import QRectF, Qt  # geometry and flags
from PySide6.QtGui import QBrush, QColor, QPen  # drawing
from PySide6.QtWidgets import (QFileDialog, QGraphicsScene, QGraphicsView,  # widgets
                               QHBoxLayout, QLabel, QPushButton, QTabWidget,  # more widgets
                               QTableWidget, QTableWidgetItem, QTreeWidgetItem)  # more widgets

from ..core.navigation import SelectionItem  # selection
from ..engines import kicad  # KiCad adapter
from ..ui.workspace_base import WorkspaceWidget  # skeleton

TRACE_COLOURS = {"F.Cu": "#E5484D", "B.Cu": "#4CC9F0"}  # copper side colours on the dark canvas


class BoardView(QGraphicsView):  # 2D board drawing: outline and footprints
    """Draws what read_pcb returns. Editing tracks happens in KiCad's editor once it is hosted (phase 2)."""  # class purpose

    def __init__(self) -> None:  # build the view
        super().__init__()  # Qt view setup
        self.setScene(QGraphicsScene(self))  # empty scene
        self.setBackgroundBrush(QColor("#0B0D11"))  # dark canvas in both themes
        self.setDragMode(QGraphicsView.ScrollHandDrag)  # pan by dragging
        self.items_by_ref: dict[str, object] = {}  # footprint rectangles by reference

    def show_board(self, info: kicad.PcbInfo) -> None:  # draw a board
        scene = self.scene()  # short name
        scene.clear()  # remove old drawing
        self.items_by_ref.clear()  # forget old items
        if info.outline_mm:  # board outline known
            x0, y0, x1, y1 = info.outline_mm  # bounding box
            scene.addRect(QRectF(x0, y0, x1 - x0, y1 - y0), QPen(QColor("#F5A524"), 0.3))  # Edge.Cuts in amber
        for fp in info.footprints:  # each footprint
            colour = QColor(TRACE_COLOURS.get(fp.layer, "#A9B1BF"))  # side colour
            rect = scene.addRect(QRectF(fp.at[0] - 2, fp.at[1] - 1.5, 4, 3), QPen(colour, 0.2), QBrush(colour.darker(250)))  # simple body
            rect.setToolTip(f"{fp.reference} {fp.value}\n{fp.lib_id}\n{fp.layer} at {fp.at[0]:.2f}, {fp.at[1]:.2f} mm")  # hover text
            label = scene.addSimpleText(fp.reference)  # reference text
            label.setBrush(QColor("#E7EAF0"))  # light text
            label.setScale(0.25)  # small text in mm units
            label.setPos(fp.at[0] - 2, fp.at[1] - 3)  # above the body
            self.items_by_ref[fp.reference] = rect  # remember it
        self.fitInView(scene.itemsBoundingRect(), Qt.KeepAspectRatio)  # zoom to fit (F)

    def highlight(self, reference: str) -> None:  # outline the selected footprint
        for ref, item in self.items_by_ref.items():  # each footprint
            item.setPen(QPen(QColor("#FFFFFF" if ref == reference else "#A9B1BF"), 0.5 if ref == reference else 0.2))  # white outline when selected
        if reference in self.items_by_ref:  # selected one exists
            self.centerOn(self.items_by_ref[reference])  # keep it centred

    def wheelEvent(self, event) -> None:  # familiar PCB-tool wheel: scroll, Shift+wheel sideways, Ctrl+wheel zoom at the cursor
        if event.modifiers() & Qt.ControlModifier:  # Ctrl held: zoom
            factor = 1.2 if event.angleDelta().y() > 0 else 1 / 1.2  # in or out
            self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)  # zoom where the pointer is
            self.scale(factor, factor)  # zoom
        elif event.modifiers() & Qt.ShiftModifier:  # Shift held: scroll left/right
            bar = self.horizontalScrollBar()  # horizontal bar
            bar.setValue(bar.value() - event.angleDelta().y())  # move it
        else:  # plain wheel: scroll up/down
            super().wheelEvent(event)  # Qt scrolls vertically

    def mousePressEvent(self, event) -> None:  # right-drag pans, like the familiar PCB tool
        if event.button() == Qt.RightButton:  # right button
            self._pan_from = event.position()  # start of the pan
            event.accept()  # handled
        else:  # other buttons
            super().mousePressEvent(event)  # default (left-drag also pans)

    def mouseMoveEvent(self, event) -> None:  # move while right-dragging
        start = getattr(self, "_pan_from", None)  # pan start, if panning
        if start is not None:  # panning
            d = event.position() - start  # movement
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - int(d.x()))  # move sideways
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - int(d.y()))  # move up/down
            self._pan_from = event.position()  # new start
        else:  # not panning
            super().mouseMoveEvent(event)  # default

    def mouseReleaseEvent(self, event) -> None:  # end the pan
        if event.button() == Qt.RightButton:  # right button
            self._pan_from = None  # stop panning
        else:  # other buttons
            super().mouseReleaseEvent(event)  # default


class Workspace(WorkspaceWidget):  # Circuit and PCB
    """Projects/components tree left, schematic/board tabs centre, properties right."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        bar = QHBoxLayout()  # floating active bar over the canvas
        for text, slot in (("New KiCad project", self.new_project), ("Import schematic", self.import_sch), ("Import board", self.import_pcb), ("Write back to KiCad", self.write_back), ("ERC", self.run_erc), ("DRC", self.run_drc), ("Gerbers", self.export_gerbers), ("STEP to CAD", self.export_step)):  # actions
            btn = QPushButton(text)  # one button
            btn.clicked.connect(slot)  # wire it
            bar.addWidget(btn)  # add it
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # bar at the top of the canvas
        self.tabs = QTabWidget()  # Schematic | PCB | Pin map
        self.sch_table = QTableWidget(0, 4)  # schematic symbols
        self.sch_table.setHorizontalHeaderLabels(["Reference", "Value", "Footprint", "Library"])  # columns
        self.board = BoardView()  # board drawing
        self.pin_table = QTableWidget(0, 5)  # MCU pin map from the System Model
        self.pin_table.setHorizontalHeaderLabels(["MCU", "Pin", "Signal", "Function", "Live"])  # columns
        self.live: dict[str, tuple[int, int]] = {}  # latest pin levels while debugging
        self.ctx.live_pins.connect(self._live_pins)  # listen to the debugger
        self.tabs.addTab(self.sch_table, "Schematic")  # tab
        self.tabs.addTab(self.board, "PCB")  # tab
        self.tabs.addTab(self.pin_table, "Pin map")  # tab
        self.tabs.currentChanged.connect(lambda _i: self.shortcut_context_changed.emit())  # schematic and board have their own keys
        self.canvas_layout.addWidget(self.tabs, 1)  # fill the canvas
        self.status = QLabel("Engine: KiCad. Files stay in KiCad format; nothing is locked in.")  # honest status line
        self.status.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.status)  # add it
        self.props = QLabel("Select a part")  # inspector text
        self.props.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.props)  # add it
        self.tree.itemClicked.connect(self._tree_clicked)  # select from the tree
        self.ctx.project.model.changed.connect(lambda *_: self.refresh())  # follow model changes
        self.pcb_info: kicad.PcbInfo | None = None  # last board read
        self.refresh()  # first fill
        self._load_saved_files()  # show files the project already knows


    def shortcut_context(self) -> str:  # schematic keys on the Schematic tab, board keys on the PCB tab
        return {"Schematic": "schematic", "PCB": "board"}.get(self.tabs.tabText(self.tabs.currentIndex()), "editor")  # live context

    # ---- views ---------------------------------------------------------------
    def refresh(self) -> None:  # rebuild tree, tables and pin map from the model
        m = self.ctx.project.model  # short name
        self.tree.clear()  # empty tree
        parts = QTreeWidgetItem(self.tree, ["Components"])  # parts node
        for p in sorted(m.parts.values(), key=lambda p: p.designator):  # sorted parts
            item = QTreeWidgetItem(parts, [f"{p.designator}  {p.value}"])  # one row
            item.setData(0, Qt.UserRole, p.id)  # remember the id
        nets = QTreeWidgetItem(self.tree, ["Nets / signals"])  # signals node
        for s in sorted(m.signals.values(), key=lambda s: s.name):  # sorted signals
            item = QTreeWidgetItem(nets, [s.name])  # one row
            item.setData(0, Qt.UserRole, s.id)  # remember the id
        self.tree.expandAll()  # show everything
        self.sch_table.setRowCount(0)  # empty table
        for p in sorted(m.parts.values(), key=lambda p: p.designator):  # each part
            row = self.sch_table.rowCount()  # next row
            self.sch_table.insertRow(row)  # add row
            for col, text in enumerate((p.designator, p.value, p.footprint, p.props.get("lib_id", ""))):  # columns
                self.sch_table.setItem(row, col, QTableWidgetItem(text))  # cell
        self.pin_table.setRowCount(0)  # empty pin map
        for pin in sorted(m.pins, key=lambda p: p.pin):  # each pin assignment
            part = m.parts.get(pin.part_id)  # its MCU
            sig = m.signals.get(pin.signal_id)  # its signal
            row = self.pin_table.rowCount()  # next row
            self.pin_table.insertRow(row)  # add row
            live = self.live.get(sig.name) if sig else None  # live level, if debugging
            live_text = f"{'● HIGH' if live[0] else '○ low'}" if live else ""  # shape plus word
            for col, text in enumerate((part.designator if part else "?", pin.pin, sig.name if sig else "?", pin.function, live_text)):  # columns
                self.pin_table.setItem(row, col, QTableWidgetItem(text))  # cell

    def _live_pins(self, states: dict[str, tuple[int, int]]) -> None:  # debugger read new pin levels
        self.live = dict(states)  # keep them
        self.refresh()  # redraw the pin map

    def _load_saved_files(self) -> None:  # draw the board the project already points to
        rel = self.ctx.project.model.files.get("kicad_pcb")  # saved board path
        if rel and self.ctx.project.path(rel).exists():  # file still there
            self.pcb_info = kicad.read_pcb(self.ctx.project.path(rel))  # read it
            self.board.show_board(self.pcb_info)  # draw it

    def _tree_clicked(self, item: QTreeWidgetItem) -> None:  # select a part or signal
        oid = item.data(0, Qt.UserRole)  # stored id
        m = self.ctx.project.model  # short name
        if oid in m.parts:  # a part
            p = m.parts[oid]  # the part
            self.ctx.project.selection.set([SelectionItem("part", p.id, p.designator)])  # app-wide selection
            self.props.setText(f"{p.designator}\nValue: {p.value}\nFootprint: {p.footprint}\nKiCad UUID: {p.kicad_uuid or '-'}")  # inspector
            self.board.highlight(p.designator)  # highlight on the board
        elif oid in m.signals:  # a signal
            s = m.signals[oid]  # the signal
            self.ctx.project.selection.set([SelectionItem("signal", s.id, s.name)])  # app-wide selection
            pins = [f"{m.parts[p.part_id].designator}.{p.pin}" for p in m.pins if p.signal_id == s.id and p.part_id in m.parts]  # where it lands
            self.props.setText(f"{s.name} ({s.kind})\nPins: {', '.join(pins) or '-'}")  # inspector

    def activated(self, carried: SelectionItem | None) -> None:  # arrived with a carried selection
        if carried and carried.kind == "part":  # a part was carried
            self.board.highlight(carried.label)  # highlight it on the board
            self.props.setText(f"Carried: {carried.label}")  # show it

    # ---- actions -------------------------------------------------------------
    def _project_copy(self, src: str) -> Path:  # copy an outside file into the project's pcb folder
        src_path = Path(src)  # chosen file
        dest = self.ctx.project.path("pcb") / src_path.name  # destination
        if src_path.resolve() != dest.resolve():  # not already there
            dest.parent.mkdir(parents=True, exist_ok=True)  # make the folder
            shutil.copy2(src_path, dest)  # copy it
        return dest  # project copy

    def new_project(self) -> None:  # create empty KiCad files inside the project
        name = self.ctx.project.model.name.lower().replace(" ", "_") or "board"  # file name from the project name
        files = kicad.new_kicad_project(self.ctx.project.path("pcb"), name)  # create files
        m = self.ctx.project.model  # short name
        m.files["kicad_pro"] = f"pcb/{files['pro'].name}"  # remember project file
        m.files["kicad_sch"] = f"pcb/{files['sch'].name}"  # remember schematic
        m.files["kicad_pcb"] = f"pcb/{files['pcb'].name}"  # remember board
        self._load_saved_files()  # draw the empty board
        self.ctx.log(f"Created KiCad project pcb/{files['pro'].name}")  # console note

    def import_sch(self, path: str | None = None) -> None:  # import a schematic
        path = path or QFileDialog.getOpenFileName(self, "Import KiCad schematic", "", "KiCad schematic (*.kicad_sch)")[0]  # pick file
        if not path:  # cancelled
            return  # nothing
        dest = self._project_copy(path)  # copy into the project
        report = kicad.import_schematic(self.ctx.project, dest)  # import as one undo step
        self.ctx.log(f"Imported {dest.name}: {len(report.added)} added, {len(report.updated)} updated, {report.unchanged} unchanged")  # console note

    def import_pcb(self, path: str | None = None) -> None:  # import a board
        path = path or QFileDialog.getOpenFileName(self, "Import KiCad board", "", "KiCad board (*.kicad_pcb)")[0]  # pick file
        if not path:  # cancelled
            return  # nothing
        dest = self._project_copy(path)  # copy into the project
        self.ctx.project.model.files["kicad_pcb"] = f"pcb/{dest.name}"  # remember it
        self.ctx.project.dirty = True  # unsaved change
        self.pcb_info = kicad.read_pcb(dest)  # read it
        self.board.show_board(self.pcb_info)  # draw it
        self.tabs.setCurrentWidget(self.board)  # show the PCB tab
        size = self.pcb_info.outline_mm  # outline
        dims = f"{size[2] - size[0]:.1f} x {size[3] - size[1]:.1f} mm" if size else "no outline"  # size text
        self.ctx.log(f"Board {dest.name}: {len(self.pcb_info.footprints)} footprints, {self.pcb_info.copper_layers} copper layers, {dims}")  # console note

    def write_back(self) -> None:  # push model changes into the KiCad schematic
        rel = self.ctx.project.model.files.get("kicad_sch")  # schematic path
        if not rel:  # none yet
            self.ctx.report("Warning", "No schematic in this project yet", "pcb")  # explain
            return  # nothing
        changes = kicad.export_to_schematic(self.ctx.project, self.ctx.project.path(rel))  # write back
        kicad.remember_label_names(self.ctx.project)  # new baseline for later renames
        self.ctx.log(f"Wrote {len(changes)} change(s) to {rel}: " + "; ".join(changes[:10]))  # console note

    def _check(self, kind: str) -> None:  # ERC or DRC through kicad-cli
        cli = kicad.KiCadCli(self.ctx.settings.engine_paths.get("kicad-cli"))  # adapter
        key = "kicad_sch" if kind == "erc" else "kicad_pcb"  # file needed
        rel = self.ctx.project.model.files.get(key)  # its path
        if not rel:  # missing
            self.ctx.report("Warning", f"No {'schematic' if kind == 'erc' else 'board'} in this project yet", "pcb")  # explain
            return  # nothing
        out = self.ctx.project.path(f"runs/{kind}.json")  # report path
        try:  # kicad-cli may be missing or fail
            getattr(cli, kind)(self.ctx.project.path(rel), out)  # run the check
        except Exception as exc:  # any failure
            self.ctx.report("Error", str(exc), "pcb")  # show in Problems
            return  # stop
        rows = kicad.parse_check_report(out)  # read the report
        for severity, text in rows:  # each violation
            self.ctx.report(severity.capitalize(), f"{kind.upper()}: {text}", "pcb")  # show in Problems
        self.ctx.log(f"{kind.upper()} finished: {len(rows)} item(s). Engine: KiCad (kicad-cli).")  # console note

    def run_erc(self) -> None:  # electrical rules check
        self._check("erc")  # run it

    def run_drc(self) -> None:  # design rules check
        self._check("drc")  # run it

    def export_gerbers(self) -> None:  # fabrication outputs
        rel = self.ctx.project.model.files.get("kicad_pcb")  # board path
        try:  # may fail
            out = kicad.KiCadCli(self.ctx.settings.engine_paths.get("kicad-cli")).gerbers(self.ctx.project.path(rel or "missing.kicad_pcb"), self.ctx.project.path("runs/gerbers"))  # export
            self.ctx.log(f"Gerbers and drill files written to {out}")  # console note
        except Exception as exc:  # any failure
            self.ctx.report("Error", str(exc), "pcb")  # Problems

    def export_step(self) -> None:  # 3D board for the CAD workspace
        rel = self.ctx.project.model.files.get("kicad_pcb")  # board path
        try:  # may fail
            out = kicad.KiCadCli(self.ctx.settings.engine_paths.get("kicad-cli")).step(self.ctx.project.path(rel or "missing.kicad_pcb"), self.ctx.project.path("cad/board.step"))  # export
            self.ctx.project.model.files["board_step"] = "cad/board.step"  # CAD picks it up
            self.ctx.log(f"Board STEP written to {out}; open Mechanical CAD to place it")  # console note
        except Exception as exc:  # any failure
            self.ctx.report("Error", str(exc), "pcb")  # Problems
