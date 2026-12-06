"""Interactive part of the CAD drawing sheet in Documents and manufacturing: drag views with the mouse, pick edges and hole circles to place dimensions, notes, welds, surface finish and centre marks, and export the drawing as PDF, DXF (with layers) and SVG. The logic works in sheet millimetres (testable without a screen); the mouse handler only converts pixels."""  # module purpose

from __future__ import annotations  # allow modern type hints

from pathlib import Path  # files

from PySide6.QtCore import QEvent, Qt  # events
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton  # tool row

from ..engines import drawing_def as ddef  # definition and picking
from ..engines import drawing_export as dexp  # writers
from ..engines import drawing_store as dstore  # definition file

TOOLS = {  # tool -> (kind of reference to pick, how many; 0 = until Finish)
    "Move views": (None, 0), "Linear": ("point", 2), "Diameter": ("circle", 1), "Radius": ("circle", 1), "Angular (vertex, 2 ends)": ("point", 3),
    "Ordinate (zero, then points)": ("point", 0), "Chain": ("point", 0), "Baseline": ("point", 0), "Note": ("point", 1), "Weld symbol": ("point", 1),
    "Surface finish": ("point", 1), "Centre mark": ("circle", 1), "Centre line": ("point", 2)}  # picking tools


class DrawingInteractMixin:  # mixed into the Documents workspace
    def _build_drawing_tools(self, box) -> None:  # tool row above the sheet preview
        row = QHBoxLayout()
        self.draw_tool = QComboBox()
        self.draw_tool.addItems(list(TOOLS))
        self.draw_text = QLineEdit()
        self.draw_text.setPlaceholderText("note text, Ra value, weld 'fillet 6' or orientation h / v / a")
        self.btn_pick_done = QPushButton("Finish picks")
        self.btn_draw_export = QPushButton("Export drawing (PDF, DXF, SVG)")
        for w in (QLabel("Tool"), self.draw_tool, self.draw_text, self.btn_pick_done, self.btn_draw_export):
            row.addWidget(w)
        box.addLayout(row)
        self.pick_state: dict = {"refs": [], "view": None}
        self.drag_state: dict | None = None
        self.drawing_result = None  # BuildResult of the last CAD drawing
        self.draw_tool.currentTextChanged.connect(lambda _t: self.pick_state.update(refs=[], view=None))
        self.btn_pick_done.clicked.connect(self.finish_picks)
        self.btn_draw_export.clicked.connect(lambda: self.export_cad_drawing())
        self.preview.setMouseTracking(True)
        self.preview.installEventFilter(self)

    # ---- sheet <-> pixel ---------------------------------------------------------------------
    def _sheet_point(self, pos) -> tuple[float, float] | None:  # label pixel -> sheet mm (None when outside the picture or no CAD drawing shown)
        sheet, pm = getattr(self, "current_sheet", None), self.preview.pixmap()
        if sheet is None or pm is None or pm.isNull() or self.drawing_result is None or self.drawing_result.sheet is not sheet:
            return None
        ox, oy = (self.preview.width() - pm.width()) / 2, (self.preview.height() - pm.height()) / 2
        x, y = (pos.x() - ox) / pm.width() * sheet.width, sheet.height - (pos.y() - oy) / pm.height() * sheet.height
        return (x, y) if 0 <= x <= sheet.width and 0 <= y <= sheet.height else None

    def eventFilter(self, obj, ev):  # mouse on the sheet preview
        if obj is self.preview and ev.type() in (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease):
            pt = self._sheet_point(ev.position().toPoint())
            if pt is not None:
                if ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                    self.canvas_press(*pt)
                elif ev.type() == QEvent.MouseMove and ev.buttons() & Qt.LeftButton:
                    self.canvas_move(*pt)
                elif ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
                    self.canvas_release(*pt)
        return super().eventFilter(obj, ev)

    # ---- tool logic in sheet mm ----------------------------------------------------------------
    def _options_path(self):
        return self.ctx.project.path("cad/drawing.json")

    def _current_def(self) -> ddef.DrawingDef | None:
        opts = dstore.read_options(self._options_path())
        d = dstore.get_def(opts)
        return d if d is not None else (dstore.migrate(opts) if opts else ddef.new_definition())

    def _store_def(self, d: ddef.DrawingDef) -> None:
        opts = dstore.put_def(dstore.read_options(self._options_path()), d)
        dstore.write_options(self._options_path(), opts)
        self.ctx.project.dirty = True
        self._render_sheet()

    def canvas_press(self, x: float, y: float) -> None:  # mouse down at a sheet point
        tool = self.draw_tool.currentText()
        res = self.drawing_result
        if res is None:
            return
        vid = ddef.view_at(res, x, y)
        if tool == "Move views":
            if vid is not None:
                self.drag_state = {"view": vid, "x": x, "y": y, "dx": 0.0, "dy": 0.0}
            return
        if vid is None:
            return
        want, need = TOOLS[tool]
        shape = self._cad_part_shape()
        if shape is None:
            return
        ref = ddef.pick_reference(res, shape, vid, x, y, want)
        if ref is None:
            self.ctx.log(f"Drawing: nothing to pick near that point in view {vid} (looking for a {want}).")
            return
        if self.pick_state["view"] not in (None, vid):  # picks of one dimension stay in one view
            self.pick_state["refs"] = []
        self.pick_state["view"] = vid
        self.pick_state["refs"].append(ref)
        self.pick_state["click"] = (x, y)
        if need and len(self.pick_state["refs"]) >= need:
            self.finish_picks()

    def canvas_move(self, x: float, y: float) -> None:  # mouse drag
        s = self.drag_state
        if s:
            s["dx"], s["dy"] = x - s["x"], y - s["y"]

    def canvas_release(self, x: float, y: float) -> None:  # mouse up: a drag moves the view and the sheet is rebuilt
        s, self.drag_state = self.drag_state, None
        if not s or self.drawing_result is None:
            return
        dx, dy = x - s["x"], y - s["y"]
        if abs(dx) < 0.5 and abs(dy) < 0.5:
            return
        d = self._current_def()
        ddef.move_view(d, self.drawing_result, s["view"], dx, dy)
        self._store_def(d)

    def finish_picks(self) -> bool:  # make the dimension or symbol from the picked references
        tool, st = self.draw_tool.currentText(), self.pick_state
        refs, vid = st["refs"], st["view"]
        st["refs"], st["view"] = [], None
        if not refs or vid is None:
            return False
        text = self.draw_text.text().strip()
        d = self._current_def()
        try:
            if tool == "Linear":
                ddef.add_dimension(d, {"type": "linear", "view": vid, "refs": refs, "orient": text if text in ("h", "v", "a") else "a", "offset": 8.0})
            elif tool in ("Diameter", "Radius"):
                ddef.add_dimension(d, {"type": tool.lower(), "view": vid, "refs": refs})
            elif tool.startswith("Angular"):
                if len(refs) < 3:
                    raise ValueError("an angle needs the vertex and one point on each side")
                ddef.add_dimension(d, {"type": "angular", "view": vid, "refs": refs[:3]})
            elif tool.startswith("Ordinate"):
                ddef.add_dimension(d, {"type": "ordinate", "view": vid, "refs": refs, "dir": text if text in ("h", "v") else "h"})
            elif tool in ("Chain", "Baseline"):
                ddef.add_dimension(d, {"type": tool.lower(), "view": vid, "refs": refs, "dir": text if text in ("h", "v") else "h"})
            elif tool == "Note":
                ddef.add_note(d, {"type": "note", "view": vid, "anchor": refs[0], "text": text or "NOTE", "offset": [15.0, 12.0]})
            elif tool == "Weld symbol":
                kind, _s, size = (text or "fillet 6").partition(" ")
                ddef.add_note(d, {"type": "weld", "view": vid, "anchor": refs[0], "offset": [18.0, 14.0], "spec": {"type": kind, "side": "arrow", "size": float(size) if size else None}})
            elif tool == "Surface finish":
                ddef.add_note(d, {"type": "finish", "view": vid, "anchor": refs[0], "ra": text or "3.2", "kind": "removal", "offset": [8.0, 8.0]})
            elif tool == "Centre mark":
                ddef.add_note(d, {"type": "centre_mark", "view": vid, "ref": refs[0]})
            elif tool == "Centre line":
                ddef.add_note(d, {"type": "centre_line", "view": vid, "refs": refs[:2]})
            else:
                return False
        except (ValueError, KeyError) as exc:
            self.ctx.report("Warning", f"Drawing: {exc}", self.spec.id)
            return False
        self._store_def(d)
        return True

    # ---- export -----------------------------------------------------------------------------------
    def export_cad_drawing(self) -> list[Path]:  # PDF, DXF (layers) and SVG of the CAD part drawing
        sheet = self._cad_part_sheet()
        if sheet is None:
            self.ctx.report("Warning", "CAD drawing export: there is no CAD part to draw yet.", self.spec.id)
            return []
        out = self.ctx.project.path("outputs")
        out.mkdir(parents=True, exist_ok=True)
        name = self.ctx.project.model.name.replace(" ", "_") or "project"
        files = [dexp.write_pdf([sheet], out / f"{name}_cad_drawing.pdf")]
        (out / f"{name}_cad_drawing.dxf").write_text(dexp.dxf_text(sheet), encoding="utf-8")
        (out / f"{name}_cad_drawing.svg").write_text(dexp.svg_text(sheet), encoding="utf-8")
        files += [out / f"{name}_cad_drawing.dxf", out / f"{name}_cad_drawing.svg"]
        self.ctx.log("Documents: wrote " + ", ".join(f.name for f in files))
        return files
