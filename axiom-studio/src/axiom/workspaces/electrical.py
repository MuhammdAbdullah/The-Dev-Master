"""Electrical drawing and panel workspace: wiring pages, lists, checks, and the control panel in 2D and 3D."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # 3D projection
from pathlib import Path  # file paths

from PySide6.QtCore import QPointF, Qt  # geometry and flags
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPolygonF  # drawing
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGraphicsScene,  # widgets
                               QGraphicsView, QHBoxLayout, QLabel, QLineEdit,  # widgets
                               QPushButton, QTableWidget, QTableWidgetItem, QTabWidget,  # widgets
                               QToolBar, QTreeWidgetItem, QVBoxLayout, QWidget)  # widgets

from ..core.navigation import SelectionItem  # carried selection
from ..engines import panel as pn  # panel layout
from ..engines import qelectrotech as qet  # QElectroTech files
from ..engines import wiring as wr  # wiring model
from ..ui.workspace_base import WorkspaceWidget  # skeleton

LISTS = ("Wire list", "Terminal list", "Cable list", "Bill of materials", "PLC I/O list")  # report names


class Workspace(WorkspaceWidget):  # the Electrical drawing and panel workspace
    """Page navigator on the left, sheet in the centre, properties on the right (EPLAN-style layout, our own look)."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.wiring = wr.load_project_wiring(self.ctx.project)  # project wiring (or empty)
        self.panel = pn.load_project_panel(self.ctx.project)  # project panel (or empty)
        self.page = 1  # page shown on the sheet
        self.live: dict[str, object] = {}  # live values per signal (from co-simulation or the Device Bridge)
        self.selected: wr.Device | None = None  # device in the inspector
        self.yaw = 35.0  # 3D view turn angle in degrees
        bar = QToolBar()  # workspace toolbar
        for text, slot in (("Import .qet", self.import_qet_dialog), ("Export .qet", self.export_qet_dialog), ("Number wires", self.number_wires), ("PCB connectors", self.import_pcb), ("Sync to project", self.sync), ("Check", self.run_checks), ("Auto layout panel", self.layout_panel), ("Export panel", self.export_panel_dialog), ("Save", self.save)):  # actions
            bar.addAction(text, slot)  # add the action
        self.canvas_layout.addWidget(bar)  # toolbar on top
        self.tabs = QTabWidget()  # canvas tabs
        self.canvas_layout.addWidget(self.tabs, 1)  # fill the canvas
        sheet = QWidget()  # schematic tab
        sl = QVBoxLayout(sheet)  # its layout
        row = QHBoxLayout()  # page picker row
        self.page_box = QComboBox()  # page picker
        self.page_box.currentIndexChanged.connect(self._page_changed)  # switch page
        row.addWidget(QLabel("Page"))  # label
        row.addWidget(self.page_box, 1)  # picker
        sl.addLayout(row)  # add the row
        self.sheet_scene = QGraphicsScene()  # drawing
        self.sheet_view = QGraphicsView(self.sheet_scene)  # view
        self.sheet_view.setRenderHint(QPainter.Antialiasing)  # smooth lines
        self.sheet_view.setDragMode(QGraphicsView.ScrollHandDrag)  # pan with the mouse
        sl.addWidget(self.sheet_view, 1)  # add it
        self.tabs.addTab(sheet, "Schematic")  # tab
        lists = QWidget()  # lists tab
        ll = QVBoxLayout(lists)  # its layout
        self.list_box = QComboBox()  # which list
        self.list_box.addItems(LISTS)  # every list
        self.list_box.currentIndexChanged.connect(self.refresh_list)  # refresh on change
        ll.addWidget(self.list_box)  # add it
        self.table = QTableWidget()  # list table
        ll.addWidget(self.table, 1)  # add it
        self.tabs.addTab(lists, "Lists")  # tab
        checks = QWidget()  # checks tab
        cl = QVBoxLayout(checks)  # its layout
        self.check_table = QTableWidget(0, 3)  # findings
        self.check_table.setHorizontalHeaderLabels(["Severity", "Finding", "Refers to"])  # columns
        cl.addWidget(self.check_table, 1)  # add it
        lim = QLabel("Limits: " + wr.LIMITS)  # stated limits
        lim.setWordWrap(True)  # wrap
        cl.addWidget(lim)  # add it
        self.tabs.addTab(checks, "Checks")  # tab
        p2 = QWidget()  # panel 2D tab
        p2l = QVBoxLayout(p2)  # its layout
        self.panel_scene = QGraphicsScene()  # drawing
        self.panel_view = QGraphicsView(self.panel_scene)  # view
        self.panel_view.setRenderHint(QPainter.Antialiasing)  # smooth
        p2l.addWidget(self.panel_view, 1)  # add it
        self.heat_label = QLabel("")  # heat estimate
        self.heat_label.setWordWrap(True)  # wrap
        p2l.addWidget(self.heat_label)  # add it
        self.tabs.addTab(p2, "Panel 2D")  # tab
        p3 = QWidget()  # panel 3D tab
        p3l = QVBoxLayout(p3)  # its layout
        turn = QHBoxLayout()  # rotate buttons
        for text, step in (("⟲ Turn left", -15), ("Turn right ⟳", 15)):  # two directions
            b = QPushButton(text)  # button
            b.clicked.connect(lambda _=False, s=step: self.turn(s))  # rotate
            turn.addWidget(b)  # add it
        p3l.addLayout(turn)  # add the row
        self.iso_scene = QGraphicsScene()  # 3D projection drawing
        self.iso_view = QGraphicsView(self.iso_scene)  # view
        self.iso_view.setRenderHint(QPainter.Antialiasing)  # smooth
        p3l.addWidget(self.iso_view, 1)  # add it
        p3l.addWidget(QLabel("3D preview uses device boxes. Export panel writes OBJ and, when FreeCAD is installed, a STEP for Mechanical CAD."))  # note
        self.tabs.addTab(p3, "Panel 3D")  # tab
        io = QWidget()  # PLC I/O overview tab (EPLAN-style PLC overview)
        iol = QVBoxLayout(io)  # its layout
        iol.addWidget(QLabel("PLC I/O overview: each PLC point, its wire in this drawing and its address on the real hardware (edit in Hardware link)"))  # title
        self.io_holder = iol  # filled the first time the tab opens
        self.io_table = None  # created lazily so opening a drawing never starts the PLC session
        self.tabs.addTab(io, "PLC I/O")  # tab
        self.tabs.currentChanged.connect(self._io_tab)  # fill on open
        self._build_inspector()  # properties panel
        self.ctx.project.model.changed.connect(self._model_changed)  # follow renames from other workspaces
        self.tree.itemClicked.connect(self._tree_clicked)  # select from the tree
        self.refresh()  # draw everything

    # ---- inspector -------------------------------------------------------
    def _io_tab(self, index: int) -> None:  # PLC I/O tab opened
        if self.tabs.tabText(index) != "PLC I/O":  # another tab
            return  # nothing
        if self.io_table is None:  # first time
            from .factory_cell import session_for  # shared PLC/factory session
            from .hardware_link import IoMapTable  # mapping table
            self.io_table = IoMapTable(session_for(self.ctx.project), editable=False)  # read-only here
            self.io_holder.addWidget(self.io_table, 1)  # add
        self.io_table.session.link.io_map = self.io_table.session.load_io_map() if not self.io_table.session.link.active else self.io_table.session.link.io_map  # latest drawing references
        self.io_table.fill()  # rows

    def _build_inspector(self) -> None:  # properties form and quick add/connect forms
        form = QFormLayout()  # device properties
        self.f_tag, self.f_desc, self.f_part, self.f_plc = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()  # editable fields
        for label, w in (("Tag", self.f_tag), ("Function", self.f_desc), ("Part number", self.f_part), ("PLC address", self.f_plc)):  # each field
            form.addRow(label, w)  # add the row
        self.inspector_layout.addLayout(form)  # add the form
        apply = QPushButton("Apply properties")  # write fields back
        apply.clicked.connect(self.apply_properties)  # wire it
        self.inspector_layout.addWidget(apply)  # add it
        self.inspector_layout.addWidget(QLabel("Add device"))  # section title
        self.add_kind = QComboBox()  # kind picker
        self.add_kind.addItems(sorted(wr.KINDS))  # every kind
        self.inspector_layout.addWidget(self.add_kind)  # add it
        add = QPushButton("Add to this page")  # add button
        add.clicked.connect(lambda: self.add_device(self.add_kind.currentText()))  # wire it
        self.inspector_layout.addWidget(add)  # add it
        self.inspector_layout.addWidget(QLabel("Connect (tag:terminal)"))  # section title
        self.c_from, self.c_to, self.c_sig = QLineEdit(), QLineEdit(), QLineEdit()  # wire ends and signal
        self.c_from.setPlaceholderText("-S1:14")  # hint
        self.c_to.setPlaceholderText("-K1:A1")  # hint
        self.c_sig.setPlaceholderText("signal name (optional)")  # hint
        for w in (self.c_from, self.c_to, self.c_sig):  # each field
            self.inspector_layout.addWidget(w)  # add it
        con = QPushButton("Add wire")  # connect button
        con.clicked.connect(lambda: self.connect_text(self.c_from.text(), self.c_to.text(), self.c_sig.text()))  # wire it
        self.inspector_layout.addWidget(con)  # add it
        self.status = QLabel("")  # last action result
        self.status.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.status)  # add it

    def show_device(self, dev: wr.Device | None) -> None:  # fill the inspector
        self.selected = dev  # remember it
        for w, v in ((self.f_tag, dev.tag if dev else ""), (self.f_desc, dev.description if dev else ""), (self.f_part, dev.part_no if dev else ""), (self.f_plc, dev.plc_address if dev else "")):  # each field
            w.setText(v)  # show the value

    def apply_properties(self) -> None:  # write the inspector back to the device
        if not self.selected:  # nothing selected
            return  # nothing to do
        d = self.selected  # short name
        d.tag, d.description, d.part_no, d.plc_address = self.f_tag.text().strip() or d.tag, self.f_desc.text(), self.f_part.text(), self.f_plc.text().strip()  # copy fields
        self.ctx.project.dirty = True  # unsaved change
        self.refresh()  # redraw

    # ---- actions ---------------------------------------------------------
    def add_device(self, kind: str) -> wr.Device:  # place a new device on the current page
        n = len([d for d in self.wiring.devices.values() if d.page == self.page])  # devices on this page
        dev = self.wiring.add_device(self.wiring.next_tag(kind), kind, page=self.page, x=80 + (n % 6) * 140, y=100 + (n // 6) * 140)  # grid placement
        self.ctx.log(f"Added {dev.tag} ({kind}) on page {self.page}")  # console note
        self.show_device(dev)  # select it
        self.refresh()  # redraw
        return dev  # give it back

    def connect_text(self, a: str, b: str, signal: str = "") -> wr.Wire | None:  # add a wire from "tag:terminal" texts
        try:  # bad input must not crash
            (ta, pa), (tb, pb) = a.rsplit(":", 1), b.rsplit(":", 1)  # split tag and terminal
            da = next(d for d in self.wiring.by_tag(ta.strip()) if pa.strip() in d.terminals)  # device at A
            db = next(d for d in self.wiring.by_tag(tb.strip()) if pb.strip() in d.terminals)  # device at B
            wire = self.wiring.connect(da, pa.strip(), db, pb.strip(), signal=signal.strip())  # add the wire
        except (ValueError, StopIteration):  # unknown tag or terminal
            self.status.setText(f"Could not connect {a} to {b}: check the tag and terminal")  # explain
            return None  # nothing added
        self.status.setText(f"Wire added {a} to {b}")  # confirm
        self.refresh()  # redraw
        return wire  # the wire

    def number_wires(self) -> None:  # one number per potential
        n = self.wiring.number_wires()  # number them
        self.status.setText(f"Numbered {n} wires")  # report
        self.refresh()  # redraw

    def import_pcb(self) -> None:  # PCB connectors become wiring devices
        added = wr.import_pcb_connectors(self.ctx.project, self.wiring)  # add them
        self.status.setText(f"PCB connectors added: {', '.join(added) or 'none new'}")  # report
        self.refresh()  # redraw

    def sync(self) -> dict:  # push parts, signals and links into the System Model
        report = wr.sync_to_model(self.ctx.project, self.wiring)  # one undo step
        self.save()  # keep the files in step
        self.status.setText(f"Synced: {len(report['parts'])} parts, {len(report['signals'])} signals, {len(report['links'])} links added")  # report
        self.ctx.log(self.status.text())  # console note
        return report  # for tests and the assistant

    def run_checks(self) -> list[wr.Finding]:  # rule checks into the Checks tab and Problems dock
        found = self.wiring.check()  # run them
        self.check_table.setRowCount(len(found))  # one row each
        for r, f in enumerate(found):  # each finding
            for c, v in enumerate((f.severity, f.text, f.ref)):  # columns
                self.check_table.setItem(r, c, QTableWidgetItem(v))  # cell
            if f.severity in ("Error", "Warning"):  # worth a Problems row
                self.ctx.report(f.severity, f.text, self.spec.id)  # Problems dock
        self.check_table.resizeColumnsToContents()  # fit
        self.tabs.setCurrentIndex(2)  # show the Checks tab
        self.status.setText(f"{len(found)} findings (rule checks only, see limits)")  # report
        return found  # findings

    def layout_panel(self) -> list[pn.PanelFinding]:  # place devices on the plate
        found = self.panel.auto_layout(self.wiring)  # place them
        for f in found:  # each finding
            self.ctx.log(f"Panel: {f.severity}: {f.text}")  # console
            if f.severity != "Info":  # problems
                self.ctx.report(f.severity, f.text, self.spec.id)  # Problems dock
        self.refresh()  # redraw
        self.tabs.setCurrentIndex(3)  # show Panel 2D
        return found  # findings

    def turn(self, step: float) -> None:  # rotate the 3D preview
        self.yaw = (self.yaw + step) % 360  # new angle
        self.draw_iso()  # redraw

    def save(self) -> None:  # write wiring and panel files
        wr.save_project_wiring(self.ctx.project, self.wiring)  # wiring JSON
        pn.save_project_panel(self.ctx.project, self.panel)  # panel JSON
        self.ctx.project.dirty = True  # model file paths changed

    def import_qet(self, path: Path) -> None:  # open a QElectroTech project
        proj = qet.read_qet(path)  # parse
        self.wiring = qet.qet_to_wiring(proj)  # convert
        if self.panel.items:  # keep positions moved in QElectroTech's cabinet page
            self.panel.read_qet_positions(proj)  # take them over
        self.page = 1  # first page
        self.ctx.log(f"Imported {Path(path).name}: {len(self.wiring.devices)} devices, {len(self.wiring.wires)} wires")  # console
        self.refresh()  # redraw

    def export_qet(self, path: Path) -> Path:  # save a QElectroTech project (wiring pages plus cabinet page)
        out = qet.write_qet(self.wiring, path, self.panel if self.panel.items else None)  # write it
        cross = len([w for w in self.wiring.wires.values() if self.wiring.devices[w.a_dev].page != self.wiring.devices[w.b_dev].page])  # wires between pages
        self.status.setText(f"Saved {Path(path).name}" + (f"; {cross} wires cross pages and are carried by their signal names" if cross else ""))  # report
        return out  # where it went

    def export_panel(self, folder: Path) -> list[Path]:  # SVG, OBJ and (with FreeCAD) STEP of the panel
        folder = Path(folder)  # accept strings
        folder.mkdir(parents=True, exist_ok=True)  # make it
        out = [folder / "panel.svg", folder / "panel.obj"]  # files
        out[0].write_text(self.panel.to_svg(), encoding="utf-8")  # 2D drawing
        out[1].write_text(self.panel.to_obj(), encoding="utf-8")  # 3D boxes
        from ..engines.discovery import find_engine  # engine finder
        freecad = find_engine("freecad", self.ctx.settings.engine_paths)  # FreeCADCmd if installed
        if freecad:  # can make a STEP
            try:  # FreeCAD may fail
                self.panel.export_step(freecad, folder / "panel.step", self.ctx.project.folder)  # run it in the background
                out.append(folder / "panel.step")  # STEP file
            except Exception as exc:  # report and carry on
                self.ctx.report("Warning", f"FreeCAD STEP export failed: {exc}", self.spec.id)  # Problems
        else:  # no FreeCAD
            self.ctx.log("FreeCAD not found: panel exported as SVG and OBJ only")  # honest note
        return out  # files written

    def import_qet_dialog(self) -> None:  # menu action
        path, _ = QFileDialog.getOpenFileName(self, "Open QElectroTech project", str(self.ctx.project.folder), "QElectroTech (*.qet)")  # pick a file
        if path:  # chosen
            self.import_qet(Path(path))  # open it

    def export_qet_dialog(self) -> None:  # menu action
        path, _ = QFileDialog.getSaveFileName(self, "Save QElectroTech project", str(self.ctx.project.path("wiring/wiring.qet")), "QElectroTech (*.qet)")  # pick a file
        if path:  # chosen
            self.export_qet(Path(path))  # save it

    def export_panel_dialog(self) -> None:  # menu action
        for f in self.export_panel(self.ctx.project.path("cad/panel")):  # write files
            self.ctx.log(f"Panel export: {f}")  # console

    def set_live_values(self, values: dict[str, object]) -> None:  # show live I/O values on the drawing (co-simulation or real hardware)
        self.live = dict(values)  # keep them
        self.draw_sheet()  # redraw

    # ---- drawing -----------------------------------------------------------
    def refresh(self) -> None:  # redraw every view
        self.page_box.blockSignals(True)  # no recursion
        self.page_box.clear()  # rebuild
        self.page_box.addItems([f"{i + 1}  {t}" for i, t in enumerate(self.wiring.pages)])  # pages
        self.page_box.setCurrentIndex(min(self.page, len(self.wiring.pages)) - 1)  # current page
        self.page_box.blockSignals(False)  # back to normal
        self._fill_tree()  # navigator
        self.draw_sheet()  # schematic
        self.refresh_list()  # lists
        self.draw_panel()  # 2D panel
        self.draw_iso()  # 3D panel

    def _fill_tree(self) -> None:  # page navigator and reports
        self.tree.clear()  # rebuild
        pages = QTreeWidgetItem(self.tree, ["Pages"])  # pages folder
        for i, t in enumerate(self.wiring.pages, start=1):  # each page
            pi = QTreeWidgetItem(pages, [f"{i}  {t}"])  # page row
            pi.setData(0, Qt.UserRole, ("page", i))  # remember what it is
            for d in sorted((d for d in self.wiring.devices.values() if d.page == i), key=lambda d: wr._natural(d.tag)):  # devices on it
                di = QTreeWidgetItem(pi, [f"{d.tag}  {d.kind}"])  # device row
                di.setData(0, Qt.UserRole, ("device", d.id))  # remember it
        reports = QTreeWidgetItem(self.tree, ["Reports"])  # reports folder
        for i, name in enumerate(LISTS):  # each list
            ri = QTreeWidgetItem(reports, [name])  # row
            ri.setData(0, Qt.UserRole, ("list", i))  # remember it
        pnl = QTreeWidgetItem(self.tree, ["Panel"])  # panel folder
        for i, name in ((3, "Panel 2D"), (4, "Panel 3D")):  # two views
            QTreeWidgetItem(pnl, [name]).setData(0, Qt.UserRole, ("tab", i))  # row
        pages.setExpanded(True)  # open the pages

    def _tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:  # navigate from the tree
        data = item.data(0, Qt.UserRole)  # what the row is
        if not data:  # folder row
            return  # nothing
        kind, value = data  # unpack
        if kind == "page":  # open a page
            self.page = value  # set it
            self.tabs.setCurrentIndex(0)  # schematic tab
            self.refresh()  # redraw
        elif kind == "device":  # select a device
            dev = self.wiring.devices[value]  # the device
            self.page = dev.page  # its page
            self.show_device(dev)  # inspector
            self.ctx.project.selection.set([SelectionItem("part", dev.id, dev.tag)])  # app-wide selection (carried to other workspaces)
            self.tabs.setCurrentIndex(0)  # schematic
            self.draw_sheet()  # redraw with highlight
        elif kind == "list":  # a report
            self.list_box.setCurrentIndex(value)  # choose it
            self.tabs.setCurrentIndex(1)  # lists tab
        elif kind == "tab":  # panel view
            self.tabs.setCurrentIndex(value)  # show it

    def _page_changed(self, index: int) -> None:  # page picker
        if index >= 0:  # valid
            self.page = index + 1  # set it
            self.draw_sheet()  # redraw

    def _terminal_pos(self, dev: wr.Device, term: str) -> QPointF:  # where a terminal is drawn
        i = dev.terminals.index(term)  # its index
        x, y, _o = qet._terminal_xy(i, len(dev.terminals))  # same placement as the .qet symbol
        return QPointF(dev.x + x, dev.y + y)  # sheet position

    def draw_sheet(self) -> None:  # draw the current page
        sc = self.sheet_scene  # short name
        sc.clear()  # start again
        sc.addRect(0, 0, 17 * 60, 8 * 80, QPen(QColor("#666"))).setZValue(-1)  # sheet frame (QElectroTech default size)
        font = QFont()  # label font
        font.setPointSize(7)  # small
        pen = QPen(QColor("#1F2937"), 1.2)  # symbol pen
        for d in self.wiring.devices.values():  # each device on this page
            if d.page != self.page:  # other page
                continue  # skip
            n = len(d.terminals)  # terminal count
            w = max(40, math.ceil(n / 2) * 20 + 20)  # same width as the .qet symbol
            hl = self.selected is not None and self.selected.tag == d.tag  # highlighted
            sc.addRect(d.x - w / 2, d.y - 20, w, 40, QPen(QColor("#2563EB" if hl else "#1F2937"), 2 if hl else 1.2), QBrush(QColor("#FFFFFF")))  # body
            t = sc.addText(f"{d.tag}\n{d.kind.replace('_', ' ')}", font)  # label
            t.setPos(d.x + w / 2 + 2, d.y - 22)  # beside the body
            for term in d.terminals:  # each terminal
                p = self._terminal_pos(d, term)  # position
                sc.addLine(p.x(), p.y(), p.x(), d.y - 20 if p.y() < d.y else d.y + 20, pen)  # lead
                tt = sc.addText(term, font)  # terminal name
                tt.setPos(p.x() + 1, p.y() - (14 if p.y() < d.y else 0))  # beside the lead
            if d.plc_address:  # PLC point
                sc.addText(d.plc_address, font).setPos(d.x - w / 2, d.y + 22)  # address under it
        wire_pen = QPen(QColor("#0EA5E9"), 1.4)  # wire pen
        for wire in self.wiring.wires.values():  # each wire
            a, b = self.wiring.devices[wire.a_dev], self.wiring.devices[wire.b_dev]  # ends
            if a.page != self.page and b.page != self.page:  # not on this page
                continue  # skip
            if a.page != b.page:  # crosses pages: draw a stub with the target page
                here, there = (a, b) if a.page == self.page else (b, a)  # which end is here
                p = self._terminal_pos(here, wire.a_term if here is a else wire.b_term)  # this end
                sc.addLine(p.x(), p.y(), p.x() + 30, p.y(), wire_pen)  # stub
                sc.addText(f"→ {there.page}:{there.tag}", font).setPos(p.x() + 30, p.y() - 8)  # cross reference
                continue  # done
            p1, p2 = self._terminal_pos(a, wire.a_term), self._terminal_pos(b, wire.b_term)  # end points
            mid = QPointF(p1.x(), p2.y())  # one right-angle bend
            sc.addLine(p1.x(), p1.y(), mid.x(), mid.y(), wire_pen)  # vertical part
            sc.addLine(mid.x(), mid.y(), p2.x(), p2.y(), wire_pen)  # horizontal part
            text = wire.number + (f" {wire.signal}" if wire.signal else "")  # wire label
            if wire.signal in self.live:  # live value known
                text += f" = {self.live[wire.signal]}"  # show it
            if text.strip():  # something to show
                sc.addText(text, font).setPos((p1.x() + p2.x()) / 2, mid.y() - 14)  # label on the wire

    def refresh_list(self) -> None:  # fill the Lists tab
        name = self.list_box.currentText() or LISTS[0]  # chosen list
        rows = {"Wire list": self.wiring.wire_list, "Terminal list": self.wiring.terminal_list, "Cable list": self.wiring.cable_list, "Bill of materials": self.wiring.bom, "PLC I/O list": self.wiring.plc_io_list}[name]()  # rows
        cols = list(rows[0].keys()) if rows else ["(empty)"]  # columns
        self.table.clear()  # reset
        self.table.setColumnCount(len(cols))  # columns
        self.table.setRowCount(len(rows))  # rows
        self.table.setHorizontalHeaderLabels(cols)  # headers
        for r, row in enumerate(rows):  # each row
            for c, k in enumerate(cols):  # each column
                self.table.setItem(r, c, QTableWidgetItem(str(row[k])))  # cell
        self.table.resizeColumnsToContents()  # fit

    def draw_panel(self) -> None:  # 2D plate drawing
        sc = self.panel_scene  # short name
        sc.clear()  # start again
        pw, ph = self.panel.plate  # plate size
        sc.addRect(0, 0, pw, ph, QPen(QColor("#333")), QBrush(QColor("#EEF0F2")))  # plate
        for r in self.panel.rails:  # rails and ducts
            sc.addRect(r.x, r.y, r.w, r.h, QPen(QColor("#555"), 0.5), QBrush(QColor("#C9CED4" if r.kind == "rail" else "#9AA3AD")))  # one box
        font = QFont()  # label font
        font.setPointSize(6)  # small
        for b in self.panel.items:  # devices
            if b.mount != "plate":  # door devices drawn on the right
                continue  # skip here
            sc.addRect(b.x, b.y, b.w, b.h, QPen(QColor("#222"), 0.6), QBrush(QColor(pn._colour(b.kind))))  # body
            sc.addText(b.tag, font).setPos(b.x, b.y)  # label
        door = [b for b in self.panel.items if b.mount == "door"]  # door devices
        if door:  # draw the door beside the plate
            ox = pw + 40  # offset
            sc.addRect(ox, 0, pw, ph, QPen(QColor("#333")), QBrush(QColor("#F8FAFC")))  # door
            sc.addText("Door (inside view)", font).setPos(ox + 4, 4)  # caption
            for b in door:  # each door device
                sc.addEllipse(ox + b.x, b.y, b.w, b.h, QPen(QColor("#222")), QBrush(QColor(pn._colour(b.kind))))  # round operator
                sc.addText(b.tag, font).setPos(ox + b.x, b.y + b.h)  # label
        if self.panel.items:  # heat estimate once placed
            h = self.panel.heat()  # estimate
            self.heat_label.setText(f"Heat: {h.power_w:.1f} W inside, about {h.internal_c:.1f} °C inside air ({'within' if h.ok else 'ABOVE'} your {self.panel.enclosure.max_internal_c:g} °C limit). Limits: {h.limits}")  # result with limits
        else:  # nothing placed
            self.heat_label.setText("Press Auto layout panel to place the devices from the wiring.")  # hint

    def draw_iso(self) -> None:  # simple 3D projection of the panel boxes (painter's algorithm)
        sc = self.iso_scene  # short name
        sc.clear()  # start again
        boxes = self.panel.boxes_3d()  # every box
        if not self.panel.items:  # nothing placed
            sc.addText("No panel layout yet")  # hint
            return  # done
        e = self.panel.enclosure  # cabinet
        a = math.radians(self.yaw)  # turn angle
        tilt = math.radians(25)  # look down a little

        def proj(x: float, y: float, z: float) -> QPointF:  # 3D (mm, y down from the top) -> 2D
            X, Y, Z = x - e.width_mm / 2, e.height_mm / 2 - y, z  # centre the cabinet, y up
            xr = X * math.cos(a) + Z * math.sin(a)  # turn around the vertical axis
            zr = -X * math.sin(a) + Z * math.cos(a)  # depth after the turn
            return QPointF(xr, -(Y * math.cos(tilt) - zr * math.sin(tilt)))  # tilt and flip for screen y

        def depth(x: float, y: float, z: float) -> float:  # distance from the viewer for sorting
            X, Z = x - e.width_mm / 2, z  # centred
            return -(-X * math.sin(a) + Z * math.cos(a))  # larger is further away

        faces = []  # (depth, polygon, colour)
        for name, x, y, z, w, h, d, col in boxes:  # each box
            corners = {(i, j, k): (x + i * w, y + j * h, z + k * d) for i in (0, 1) for j in (0, 1) for k in (0, 1)}  # 8 corners
            for quad, shade in ((((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)), 1.0), (((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)), 0.8), (((1, 0, 0), (1, 0, 1), (1, 1, 1), (1, 1, 0)), 0.8), (((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)), 0.9)):  # front, sides, top
                pts = [corners[c] for c in quad]  # 3D points
                faces.append((sum(depth(*p) for p in pts) / 4, QPolygonF([proj(*p) for p in pts]), QColor(col).darker(int(100 / shade))))  # face
        for _d, poly, col in sorted(faces, key=lambda f: -f[0]):  # far faces first
            sc.addPolygon(poly, QPen(QColor("#333"), 0.4), QBrush(col))  # draw it

    # ---- model events ------------------------------------------------------
    def _model_changed(self, kind: str, obj_id: str, *rest) -> None:  # follow System Model changes
        if kind == "signal" and obj_id in self.ctx.project.model.signals:  # a signal may have been renamed
            new = self.ctx.project.model.signals[obj_id].name  # its name now
            olds = {w.signal for w in self.wiring.wires.values()} - set(s.name for s in self.ctx.project.model.signals.values())  # names no longer in the model
            if len(olds) == 1:  # exactly one name disappeared: that is the rename
                wr.rename_signal_everywhere(self.wiring, olds.pop(), new)  # rename on every wire
                self.draw_sheet()  # redraw

    def activated(self, carried: SelectionItem | None) -> None:  # user switched here
        if carried:  # an item was carried from another workspace
            for d in self.wiring.devices.values():  # find it by tag or PCB reference
                if carried.label in (d.tag, d.pcb_ref):  # match
                    self.page = d.page  # go to its page
                    self.show_device(d)  # select it
                    self.refresh()  # redraw
                    break  # done

    def familiar_shortcuts(self) -> dict[str, str]:  # Familiar preset (layout and keys only)
        return {"Insert device": "Ctrl+Shift+D", "Number wires": "Ctrl+Shift+N", "Next page": "PgDown", "Previous page": "PgUp", "Check": "Ctrl+Shift+C"}  # common panel-CAD keys
