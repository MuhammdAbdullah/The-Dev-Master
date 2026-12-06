"""Drawing screen inside the Mechanical CAD workspace: a sheet canvas (like the familiar CAD tool's drawing mode) with standard, section and detail views from the real model, smart dimensions picked on the sheet, GD&T frames, datums, balloons, BOM table, ISO and ANSI sheets, and PDF, DXF and SVG export."""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # title block date
import math  # geometry

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF  # drawing
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,  # widgets
                               QTabWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..engines import cad_assembly as ca  # assemblies
from ..engines import cad_drawing as cd  # drawings
from ..engines import cad_geom as g  # OCP helpers

DRAWING_FILE = "cad/drawing.axiom.json"  # where the drawing is saved
PEN_COLOUR = {"VISIBLE": "#111111", "HIDDEN": "#555555", "CENTER": "#2E5CB8", "DIM": "#1B7F3B", "HATCH": "#777777", "SECTION": "#8E24AA", "FRAME": "#111111", "THIN": "#222222", "TEXT": "#111111"}  # on-screen colours per layer


class SheetCanvas(QWidget):  # draws a Sheet2D and reports clicks in sheet millimetres
    clicked = Signal(float, float)  # sheet x, y in mm

    def __init__(self) -> None:  # empty canvas
        super().__init__()  # widget
        self.sheet: cd.Sheet2D | None = None  # what to draw
        self.zoom = 1.0  # extra zoom over fit
        self.pan = QPointF(0, 0)  # pan offset in pixels
        self.marks: list[tuple[float, float]] = []  # picked points (sheet mm) shown as small squares
        self._drag: QPointF | None = None  # middle-button pan start
        self.setMinimumSize(400, 300)  # usable size
        self.setMouseTracking(True)  # hover

    def _transform(self) -> tuple[float, float, float]:  # pixels per mm and the sheet's lower-left corner on screen
        if not self.sheet:  # nothing to draw
            return 1.0, 0.0, 0.0  # identity
        k = min((self.width() - 20) / self.sheet.width, (self.height() - 20) / self.sheet.height) * self.zoom  # fit then zoom
        ox = (self.width() - self.sheet.width * k) / 2 + self.pan.x()  # left
        oy = (self.height() + self.sheet.height * k) / 2 + self.pan.y()  # bottom (screen y grows downward)
        return k, ox, oy  # transform

    def to_screen(self, x: float, y: float) -> QPointF:  # sheet mm to pixels
        k, ox, oy = self._transform()  # transform
        return QPointF(ox + x * k, oy - y * k)  # flipped y

    def to_sheet(self, p: QPointF) -> tuple[float, float]:  # pixels to sheet mm
        k, ox, oy = self._transform()  # transform
        return (p.x() - ox) / k, (oy - p.y()) / k  # inverse

    def paintEvent(self, _event) -> None:  # draw the sheet
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#8A9099"))  # grey desk round the sheet
        if not self.sheet:  # nothing yet
            p.setPen(QColor("white"))  # text colour
            p.drawText(self.rect(), Qt.AlignCenter, "Make a drawing: pick a source and press Standard 3 views")  # hint
            return  # done
        k, ox, oy = self._transform()  # transform
        p.fillRect(QRectF(ox, oy - self.sheet.height * k, self.sheet.width * k, self.sheet.height * k), QColor("white"))  # paper
        for it in self.sheet.items:  # each primitive
            lw, dash, _ = cd.LAYERS.get(it[1], cd.LAYERS["THIN"])  # style
            pen = QPen(QColor(PEN_COLOUR.get(it[1], "#111111")), max(1.0, lw * k * 0.8))  # pen
            if dash:  # dashed layers
                pen.setDashPattern([max(0.5, d / max(lw, 0.1)) for d in dash])  # pattern in pen widths
            p.setPen(pen)  # use it
            p.setBrush(Qt.NoBrush)  # outlines
            if it[0] == "line":  # line
                p.drawLine(self.to_screen(it[2], it[3]), self.to_screen(it[4], it[5]))  # draw
            elif it[0] == "circle":  # circle
                p.drawEllipse(self.to_screen(it[2], it[3]), it[4] * k, it[4] * k)  # draw
            elif it[0] == "arc":  # arc
                c = self.to_screen(it[2], it[3])  # centre
                r = it[4] * k  # radius
                path = QPainterPath()  # arc path
                path.arcMoveTo(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), it[5])  # start
                path.arcTo(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), it[5], (it[6] - it[5]) % 360 or 360)  # sweep
                p.drawPath(path)  # draw
            elif it[0] == "fill":  # filled polygon
                p.setBrush(QBrush(QColor(PEN_COLOUR.get(it[1], "#111111"))))  # fill
                p.setPen(Qt.NoPen)  # no outline
                p.drawPolygon(QPolygonF([self.to_screen(x, y) for x, y in it[2]]))  # draw
            elif it[0] == "text":  # text
                x, y, text, size, align, angle = it[2:8]  # parts
                f = QFont("DejaVu Sans")  # same font as the PDF tests use
                f.setPixelSize(max(1, int(size * k)))  # height
                p.setFont(f)  # use it
                p.setPen(QColor(PEN_COLOUR.get(it[1], "#111111")))  # colour
                w = p.fontMetrics().horizontalAdvance(text)  # width in pixels
                shift = {"left": 0.0, "centre": -w / 2, "right": -w}[align]  # alignment
                p.save()  # rotate about the anchor
                p.translate(self.to_screen(x, y))  # anchor
                p.rotate(-angle)  # counter-clockwise on paper
                p.drawText(QPointF(shift, 0), text)  # draw
                p.restore()  # back
        p.setPen(QPen(QColor("#E67E22"), 2))  # picked points
        for x, y in self.marks:  # each pick
            c = self.to_screen(x, y)  # on screen
            p.drawRect(QRectF(c.x() - 3, c.y() - 3, 6, 6))  # square

    def mousePressEvent(self, e) -> None:  # pick or start panning
        if e.button() == Qt.MiddleButton:  # pan
            self._drag = e.position()  # start
        elif e.button() == Qt.LeftButton:  # pick
            self.clicked.emit(*self.to_sheet(e.position()))  # sheet mm

    def mouseMoveEvent(self, e) -> None:  # pan
        if self._drag is not None:  # panning
            self.pan += e.position() - self._drag  # move
            self._drag = e.position()  # new start
            self.update()  # repaint

    def mouseReleaseEvent(self, _e) -> None:  # end pan
        self._drag = None  # stop

    def wheelEvent(self, e) -> None:  # zoom
        self.zoom = max(0.2, min(20.0, self.zoom * (1.15 if e.angleDelta().y() > 0 else 1 / 1.15)))  # step
        self.update()  # repaint

    def keyPressEvent(self, e) -> None:  # F fits the sheet (familiar key)
        if e.key() == Qt.Key_F:  # fit
            self.zoom, self.pan = 1.0, QPointF(0, 0)  # reset
            self.update()  # repaint


class DrawingController:  # owns the drawing document, its canvas page and its task pane
    def __init__(self, ws, asm_ctrl) -> None:  # ws: CAD workspace; asm_ctrl: AssemblyController
        self.ws = ws  # workspace
        self.asm_ctrl = asm_ctrl  # assembly source
        self.file = ws.ctx.project.path(DRAWING_FILE)  # saved drawing
        self.doc = cd.DrawingDoc.load(self.file) if self.file.exists() else cd.DrawingDoc(title="RB-1 chassis plate", number="RB1-CH-001", source={"kind": "chassis"})  # saved or new
        self.built: cd.BuiltDrawing | None = None  # last build
        self.mode = ""  # "" / "dim" / "gdt" / "datum" / "detail" / "section"
        self.picks: list[tuple[str, tuple[float, float]]] = []  # (view id, model point) picked so far
        self.canvas = SheetCanvas()  # sheet view
        self.canvas.clicked.connect(self._clicked)  # picking
        self.page = self._build_page()  # centre page (canvas + hint line)
        self.pane = self._build_pane()  # task pane page
        self._fill_from_doc()  # fields

    # ---- source geometry ---------------------------------------------------------------------
    def source_shape(self) -> tuple[object, list, list | None]:  # (shape, parts for balloons, BOM rows) of the chosen source
        src = self.doc.source.get("kind")  # which source
        if src == "assembly" and self.asm_ctrl.asm is not None and self.asm_ctrl.asm.components:  # whole assembly
            asm = self.asm_ctrl.asm  # assembly
            places = asm.exploded_placements(self.doc.explode)  # exploded or not
            parts = [(c.name, asm.placed_shape(c, places[c.name])) for c in asm.components]  # placed solids
            return g.occt_compound([s for _, s in parts]), parts, asm.bom()  # compound, parts, BOM
        if src == "component" and self.asm_ctrl.asm is not None:  # one part of the assembly, in its own coordinates
            comp = self.asm_ctrl.asm.component(self.doc.source["name"])  # part
            return ca.component_shape(comp, self.asm_ctrl.asm.project_root), [], None  # its shape
        if not self.ws.result:  # chassis not built yet
            self.ws.rebuild()  # build it
        from ..engines.cad import occt_read_step  # STEP reader
        return occt_read_step(self.ws.result.step), [], None  # the chassis part

    # ---- layout --------------------------------------------------------------------------------
    def _build_page(self) -> QWidget:  # canvas with a hint line
        w = QWidget()  # page
        col = QVBoxLayout(w)  # stacked
        col.setContentsMargins(0, 0, 0, 0)  # tight
        self.hint = QLabel("Drawing: wheel zooms, middle-drag pans, F fits. Pick tools in the Drawing tab of the ribbon or the task pane.")  # help
        self.hint.setStyleSheet("padding:3px 8px;")  # padding
        col.addWidget(self.hint)  # add
        col.addWidget(self.canvas, 1)  # fill
        return w  # page

    def _build_pane(self) -> QWidget:  # sheet settings, view tools, annotations, export
        w = QWidget()  # page
        col = QVBoxLayout(w)  # stacked
        col.setContentsMargins(6, 6, 6, 6)  # margin
        title = QLabel("Drawing")  # heading
        title.setStyleSheet("font-weight:600;")  # bold
        col.addWidget(title)  # add
        tabs = QTabWidget()  # Sheet, Annotate and Export tabs (the pane is too short for everything at once)
        col.addWidget(tabs, 1)  # fill
        t_sheet, t_note, t_out = QWidget(), QWidget(), QWidget()  # tab pages
        tabs.addTab(t_sheet, "Sheet")  # settings and views
        tabs.addTab(t_note, "Annotate")  # dimensions and GD&T
        tabs.addTab(t_out, "Export")  # list and files
        self.pane_tabs = tabs  # tests and ribbon
        c1, c2, c3 = QVBoxLayout(t_sheet), QVBoxLayout(t_note), QVBoxLayout(t_out)  # tab layouts
        form = QFormLayout()  # settings
        self.f_source = QComboBox()  # what to draw
        form.addRow("Model", self.f_source)  # row
        self.f_sheet = QComboBox()  # sheet size
        self.f_sheet.addItems(list(cd.SHEETS))  # ISO and ANSI sizes
        form.addRow("Sheet", self.f_sheet)  # row
        self.f_std = QComboBox()  # standard
        self.f_std.addItems(["ISO (first angle)", "ANSI (third angle)"])  # methods
        form.addRow("Standard", self.f_std)  # row
        self.f_units = QComboBox()  # units
        self.f_units.addItems(["mm", "in"])  # units
        form.addRow("Units", self.f_units)  # row
        self.f_scale = QComboBox()  # scale
        self.f_scale.addItem("Auto", 0.0)  # automatic
        for num, den in cd.SCALES:  # preferred scales
            self.f_scale.addItem(cd.format_scale(num / den), num / den)  # option
        form.addRow("Scale", self.f_scale)  # row
        self.f_title, self.f_number, self.f_material, self.f_drawn = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()  # title block fields
        form.addRow("Title", self.f_title)  # row
        form.addRow("Drawing no.", self.f_number)  # row
        form.addRow("Material", self.f_material)  # row
        form.addRow("Drawn by", self.f_drawn)  # row
        self.f_bom, self.f_balloons, self.f_auto = QCheckBox("BOM table"), QCheckBox("Balloons"), QCheckBox("Auto dimensions and hole callouts")  # options
        form.addRow(self.f_bom)  # row
        form.addRow(self.f_balloons)  # row
        form.addRow(self.f_auto)  # row
        self.f_explode = QDoubleSpinBox()  # exploded amount for assembly sheets
        self.f_explode.setRange(0.0, 1.0)  # 0..1
        self.f_explode.setSingleStep(0.25)  # steps
        form.addRow("Exploded", self.f_explode)  # row
        c1.addLayout(form)  # add
        row = QHBoxLayout()  # view tools
        row.addWidget(self._btn("3 views", self.standard_views))  # standard views
        row.addWidget(self._btn("Isometric", self.add_isometric))  # isometric only
        row.addWidget(self._btn("Rebuild", self.rebuild))  # rebuild
        c1.addLayout(row)  # add
        c1.addStretch(1)  # push up
        row = QHBoxLayout()  # pick tools
        row.addWidget(self._btn("Section", lambda: self.start("section")))  # section
        row.addWidget(self._btn("Detail", lambda: self.start("detail")))  # detail
        row.addWidget(self._btn("Dimension", lambda: self.start("dim")))  # dimension
        c2.addLayout(row)  # add
        form2 = QFormLayout()  # annotation settings
        self.f_dim_kind = QComboBox()  # dimension kind
        self.f_dim_kind.addItems(["horizontal", "vertical", "aligned"])  # kinds
        form2.addRow("Dimension", self.f_dim_kind)  # row
        self.f_tol = QLineEdit()  # tolerance text
        self.f_tol.setPlaceholderText("for example ±0.1 or H7")  # hint
        form2.addRow("Tolerance", self.f_tol)  # row
        self.f_gdt = QComboBox()  # characteristic
        for key, label in cd.GDT_SYMBOLS.items():  # each symbol
            self.f_gdt.addItem(label, key)  # option
        form2.addRow("GD&T", self.f_gdt)  # row
        self.f_gdt_tol = QDoubleSpinBox()  # tolerance zone
        self.f_gdt_tol.setDecimals(3)  # precision
        self.f_gdt_tol.setValue(0.1)  # default
        form2.addRow("Zone (mm)", self.f_gdt_tol)  # row
        self.f_gdt_dia = QCheckBox("Ø zone")  # cylindrical zone
        self.f_gdt_mmc = QCheckBox("Ⓜ max material")  # modifier
        r = QHBoxLayout()  # side by side
        r.addWidget(self.f_gdt_dia)  # add
        r.addWidget(self.f_gdt_mmc)  # add
        form2.addRow(r)  # row
        self.f_datums = QLineEdit("A B")  # datum letters
        form2.addRow("Datums", self.f_datums)  # row
        self.f_datum_letter = QLineEdit("A")  # new datum letter
        form2.addRow("Datum letter", self.f_datum_letter)  # row
        c2.addLayout(form2)  # add
        row = QHBoxLayout()  # annotation tools
        row.addWidget(self._btn("GD&T frame", lambda: self.start("gdt")))  # frame
        row.addWidget(self._btn("Datum", lambda: self.start("datum")))  # datum
        row.addWidget(self._btn("Undo last", self.undo_last))  # remove last annotation
        c2.addLayout(row)  # add
        c2.addStretch(1)  # push up
        self.items_tree = QTreeWidget()  # what is on the sheet
        self.items_tree.setHeaderLabels(["On this sheet", ""])  # columns
        c3.addWidget(self.items_tree, 1)  # fill
        row = QHBoxLayout()  # export
        row.addWidget(self._btn("PDF", lambda: self.export("pdf")))  # PDF
        row.addWidget(self._btn("DXF", lambda: self.export("dxf")))  # DXF
        row.addWidget(self._btn("SVG", lambda: self.export("svg")))  # SVG
        c3.addLayout(row)  # add
        lim = QLabel(cd.LIMITS)  # honest limits
        lim.setWordWrap(True)  # wrap
        lim.setStyleSheet("color:#7E848C;font-size:10px;")  # muted
        col.addWidget(lim)  # add
        return w  # page

    @staticmethod  # helper
    def _btn(text: str, slot) -> QPushButton:  # push button
        b = QPushButton(text)  # button
        b.clicked.connect(lambda _c=False: slot())  # run
        return b  # button

    def _sources(self) -> list[tuple[str, dict]]:  # models that can be drawn
        out = [("Chassis part", {"kind": "chassis"})]  # always
        asm = self.asm_ctrl.asm  # assembly
        if asm is not None and asm.components:  # assembly exists
            out.append((f"Assembly: {asm.name}", {"kind": "assembly"}))  # whole assembly
            for c in asm.components:  # each part
                out.append((f"Part: {c.name}", {"kind": "component", "name": c.name}))  # one part
        return out  # options

    def _fill_from_doc(self) -> None:  # doc -> fields
        d = self.doc  # shorthand
        self.f_source.clear()  # sources
        for label, src in self._sources():  # each option
            self.f_source.addItem(label, src)  # add
            if src == d.source:  # current
                self.f_source.setCurrentIndex(self.f_source.count() - 1)  # select
        self.f_sheet.setCurrentText(d.sheet)  # sheet
        self.f_std.setCurrentIndex(1 if d.third_angle() else 0)  # standard
        self.f_units.setCurrentText(d.units)  # units
        i = self.f_scale.findData(d.scale)  # scale
        self.f_scale.setCurrentIndex(max(0, i))  # select
        self.f_title.setText(d.title)  # title
        self.f_number.setText(d.number)  # number
        self.f_material.setText(d.material)  # material
        self.f_drawn.setText(d.drawn_by)  # author
        self.f_bom.setChecked(d.bom)  # BOM
        self.f_balloons.setChecked(d.balloons)  # balloons
        self.f_auto.setChecked(d.auto_dimensions)  # auto dims
        self.f_explode.setValue(d.explode)  # explode

    def _read_fields(self) -> None:  # fields -> doc
        d = self.doc  # shorthand
        d.source = self.f_source.currentData() or {"kind": "chassis"}  # source
        d.sheet = self.f_sheet.currentText()  # sheet
        d.standard = "ANSI" if self.f_std.currentIndex() == 1 else "ISO"  # standard
        d.units = self.f_units.currentText()  # units
        d.scale = float(self.f_scale.currentData() or 0.0)  # scale
        d.title, d.number, d.material, d.drawn_by = self.f_title.text(), self.f_number.text(), self.f_material.text(), self.f_drawn.text()  # title block
        d.bom, d.balloons, d.auto_dimensions = self.f_bom.isChecked(), self.f_balloons.isChecked(), self.f_auto.isChecked()  # options
        d.explode = self.f_explode.value()  # explode
        d.date = d.date or datetime.date.today().isoformat()  # date

    # ---- actions -------------------------------------------------------------------------------
    def open(self) -> None:  # show the drawing page
        self._fill_from_doc()  # sources may have changed
        self.ws.show_drawing_page()  # centre page and task pane
        if self.doc.views:  # something to draw
            self.rebuild()  # draw it

    def standard_views(self) -> None:  # front, top, side and isometric
        self._read_fields()  # settings
        self.doc.views = []  # start again
        self.doc.dims, self.doc.gdt, self.doc.datums = [], [], []  # annotations belong to the old views
        self.doc.add_standard_views(iso=True)  # views
        self.rebuild()  # draw

    def add_isometric(self) -> None:  # one isometric view (assembly sheets)
        self._read_fields()  # settings
        self.doc.views = [cd.ViewSpec("V1", "standard", "Isometric", hidden_lines=False)]  # only the isometric
        self.doc.dims, self.doc.gdt, self.doc.datums = [], [], []  # reset annotations
        self.rebuild()  # draw

    def rebuild(self) -> None:  # project the views and draw the sheet
        self._read_fields()  # settings
        if not self.doc.views:  # nothing yet
            self.doc.add_standard_views()  # default views
        shape, parts, bom = self.source_shape()  # model
        try:  # projection can fail on bad geometry
            self.built = cd.build(self.doc, shape, parts, bom)  # sheet
        except Exception as exc:  # noqa: BLE001  report instead of crashing the screen
            self.ws.ctx.report("Error", f"Drawing failed: {exc}", "cad")  # Problems tab
            return  # stop
        self.canvas.sheet = self.built.sheet  # show it
        self.canvas.marks = []  # no picks
        self.canvas.update()  # repaint
        self.doc.save(self.file)  # keep it
        self._fill_items()  # list
        self.ws.editing.setText(f"Editing drawing: {self.doc.number} ({self.doc.sheet}, {self.built.scale_text})")  # status bar

    def _fill_items(self) -> None:  # list of views and annotations
        self.items_tree.clear()  # empty
        for v in self.doc.views:  # views
            what = v.orientation if v.kind == "standard" else f"{v.kind} {v.label}"  # name
            QTreeWidgetItem(self.items_tree, [f"View {v.id}", what])  # row
        for dmn in self.doc.dims:  # dimensions
            pv = self.built.views.get(dmn.view) if self.built else None  # its view
            QTreeWidgetItem(self.items_tree, ["Dimension", cd.fmt_len(cd.measure(pv, dmn), self.doc.units) if pv else "?"])  # row
        for f in self.doc.gdt:  # frames
            QTreeWidgetItem(self.items_tree, ["GD&T", cd.gdt_text(f)])  # row
        for dt in self.doc.datums:  # datums
            QTreeWidgetItem(self.items_tree, ["Datum", dt.letter])  # row

    def start(self, mode: str) -> None:  # begin a pick tool
        if not self.built:  # nothing to pick on
            self.rebuild()  # draw first
        self.pane_tabs.setCurrentIndex(1)  # Annotate tab shows the tool settings
        self.mode, self.picks = mode, []  # reset
        self.canvas.marks = []  # clear marks
        self.hint.setText({"dim": "Dimension: click two points on one view (snaps to corners and hole centres); click a circle centre twice for a diameter.",  # help per tool
                           "gdt": "GD&T frame: click the feature the frame applies to.", "datum": "Datum: click the datum feature.",  # frames
                           "detail": "Detail view: click the centre of the area to enlarge.", "section": "Section view: click where the cutting line goes on a view (vertical line)."}[mode])  # views
        self.canvas.update()  # repaint

    def _view_at(self, x: float, y: float) -> cd.PlacedView | None:  # the view under a sheet point
        if not self.built:  # nothing built
            return None  # none
        best = None  # closest view
        for pv in self.built.views.values():  # each view
            x0, y0, x1, y1 = pv.sheet_box()  # extent
            x0, x1, y0, y1 = min(x0, x1) - 5, max(x0, x1) + 5, min(y0, y1) - 5, max(y0, y1) + 5  # with margin
            if x0 <= x <= x1 and y0 <= y <= y1:  # inside
                if best is None or pv.spec.kind == "detail":  # details sit on top
                    best = pv  # pick it
        return best  # view or None

    def _snap(self, pv: cd.PlacedView, x: float, y: float) -> tuple[float, float]:  # nearest model snap point within 4 mm on the sheet, else the raw point
        mx, my = pv.from_sheet((x, y))  # model point
        pts = pv.proj.vertices + [(cx, cy) for cx, cy, _ in pv.proj.centre_marks]  # snap points
        best = min(pts, key=lambda p: math.hypot(p[0] - mx, p[1] - my), default=None)  # nearest
        if best is not None and math.hypot(best[0] - mx, best[1] - my) * pv.scale < 4.0:  # close enough on paper
            return best  # snapped
        return mx, my  # free point

    def _clicked(self, x: float, y: float) -> None:  # canvas click in sheet mm
        if not self.mode:  # no tool active
            return  # nothing
        pv = self._view_at(x, y)  # which view
        if pv is None:  # clicked on empty paper
            self.hint.setText("Click on a view.")  # explain
            return  # stop
        pt = self._snap(pv, x, y)  # model point
        self.canvas.marks.append(pv.to_sheet(pt))  # show it
        self.canvas.update()  # repaint
        self.add_pick(pv.spec.id, pt)  # handle

    def add_pick(self, view_id: str, pt: tuple[float, float]) -> None:  # one picked point (also used by tests and the assistant)
        self.picks.append((view_id, pt))  # keep
        mode = self.mode  # tool
        if mode == "dim" and len(self.picks) == 2:  # two points
            (v1, p1), (v2, p2) = self.picks  # both picks
            if v1 == v2:  # same view
                pv = self.built.views[v1]  # view
                hole = next(((cx, cy, r) for cx, cy, r in pv.proj.centre_marks if abs(cx - p1[0]) < 1e-6 and abs(cy - p1[1]) < 1e-6), None)  # first pick on a hole centre?
                if hole and p1 == p2:  # same centre twice: diameter
                    self.doc.dims.append(cd.DimSpec(v1, "diameter", p1, radius=hole[2], offset=8.0, tolerance=self.f_tol.text()))  # diameter
                else:  # linear
                    self.doc.dims.append(cd.DimSpec(v1, self.f_dim_kind.currentText(), p1, p2, offset=10.0, tolerance=self.f_tol.text()))  # linear
            self._finish()  # done
        elif mode == "gdt":  # one point
            datums = [s for s in self.f_datums.text().upper().split() if s]  # letters
            self.doc.gdt.append(cd.GdtSpec(view_id, pt, self.f_gdt.currentData(), self.f_gdt_tol.value(), self.f_gdt_dia.isChecked(), "M" if self.f_gdt_mmc.isChecked() else "", datums))  # frame
            self._finish()  # done
        elif mode == "datum":  # one point
            self.doc.datums.append(cd.DatumSpec(view_id, pt, (self.f_datum_letter.text().strip().upper() or "A")[:2]))  # datum
            self._finish()  # done
        elif mode == "detail":  # one point
            pv = self.built.views[view_id]  # parent
            x0, y0, x1, y1 = pv.proj.bbox()  # parent size
            self.doc.add_detail(view_id, pt[0], pt[1], max(2.0, 0.12 * max(x1 - x0, y1 - y0)), 2.0)  # 2x detail of the area round the point
            self._finish()  # done
        elif mode == "section":  # one point
            self.doc.add_section(view_id, pt[0], vertical=True)  # vertical cutting line through the point
            self._finish()  # done

    def _finish(self) -> None:  # end a tool and rebuild
        self.mode, self.picks = "", []  # reset
        self.hint.setText("Done. Pick another tool, or export.")  # help
        self.rebuild()  # redraw

    def undo_last(self) -> None:  # remove the last annotation or view added
        for lst in (self.doc.datums, self.doc.gdt, self.doc.dims):  # newest kinds first
            if lst:  # something there
                lst.pop()  # remove
                break  # one only
        else:  # no annotations: remove the last section or detail
            if self.doc.views and self.doc.views[-1].kind in ("section", "detail"):  # extra view
                self.doc.views.pop()  # remove
        self.rebuild()  # redraw

    def export(self, kind: str) -> str:  # write the sheet to outputs/
        if not self.built:  # nothing yet
            self.rebuild()  # draw
        if not self.built:  # still nothing
            return ""  # failed
        name = (self.doc.number or "drawing").replace("/", "-")  # file name
        path = self.ws.ctx.project.path(f"outputs/{name}.{kind}")  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        if kind == "pdf":  # vector PDF
            cd.to_pdf([self.built.sheet], path)  # write
        elif kind == "dxf":  # DXF R12
            path.write_text(cd.to_dxf(self.built.sheet), encoding="utf-8")  # write
        else:  # SVG
            path.write_text(cd.to_svg(self.built.sheet), encoding="utf-8")  # write
        self.ws.ctx.log(f"Drawing exported: {path}")  # console
        self.hint.setText(f"Exported {path.name}")  # status
        return str(path)  # file
