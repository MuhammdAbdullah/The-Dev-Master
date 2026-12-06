"""Ribbon actions for the extra sketch tools (arc, spline, trim, extend, offset, mirror, relations) and driving dimensions. Kept out of cad.py so that file only needs a base class and a few calls."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import Qt  # item flags
from PySide6.QtGui import QCursor  # menu position
from PySide6.QtWidgets import QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMenu, QPushButton  # relation picker, prompts, constraint list

from ..engines import sketch_solver as solver  # relation names


class SketchToolsMixin:  # mixed into the CAD workspace
    def _sketch_tool(self, tool: str, hint: str) -> None:  # start a sketch tool
        self._ensure_sketch()  # sketch open
        self.sketch_view.set_tool(tool)  # tool
        self.ctx.log(hint)  # console hint

    def tool_arc(self) -> None:  # arc from centre, start, end
        self._sketch_tool("arc", "Arc: click the centre, the start point, then a point on the end ray (the arc runs anticlockwise).")  # start

    def tool_arc3(self) -> None:  # arc through three points
        self._sketch_tool("arc3", "3-point arc: click the start, a point on the arc, then the end.")  # start

    def tool_spline(self) -> None:  # fit-point spline
        self._sketch_tool("spline", "Spline: click the fit points, Esc or right-click finishes.")  # start

    def tool_trim(self) -> None:  # trim
        self._sketch_tool("trim", "Trim: click the part of a line, arc or circle to remove, up to the next crossings.")  # start

    def tool_extend(self) -> None:  # extend
        self._sketch_tool("extend", "Extend: click a line or arc near the end to lengthen it to the next entity.")  # start

    def tool_offset(self) -> None:  # offset
        self._sketch_tool("offset", "Offset: click a line, arc, circle or rectangle, then click where the copy should go.")  # start

    def tool_mirror(self) -> None:  # mirror
        self._sketch_tool("mirror", "Mirror entities: click an entity, then a line (or the x or y axis) as the mirror line.")  # start

    def tool_relation(self) -> None:  # relations menu
        self._ensure_sketch()  # sketch open
        menu = QMenu(self)  # popup
        for kind in solver.RELATIONS:  # each relation
            menu.addAction(kind.capitalize()).setData(kind)  # entry
        act = menu.exec(QCursor.pos())  # choose
        if act is not None:  # picked
            self.sketch_view.set_tool("rel_" + act.data())  # relation tool
            self.ctx.log(f"Relation '{act.data()}': click the entity (or the two entities) it applies to.")  # hint

    def tool_ellipse(self) -> None:  # ellipse
        self._sketch_tool("ellipse", "Ellipse: click the centre, the end of the first axis, then a point giving the second radius.")  # start

    def tool_polygon(self) -> None:  # regular polygon
        sides, ok = QInputDialog.getInt(self, "Polygon", "Number of sides", self.sketch_view.polygon_sides, 3, 64)  # ask
        if ok:  # confirmed
            self.sketch_view.polygon_sides = sides  # remember
            self._sketch_tool("polygon", f"Polygon with {sides} sides: click the centre, then a corner (the sides stay equal and on one circle).")  # start

    def tool_slot(self) -> None:  # slot
        self._sketch_tool("slot", "Slot: click the centres of both round ends, then a point giving the width.")  # start

    def tool_centerline(self) -> None:  # construction line
        self._sketch_tool("centerline", "Centre line: click two points. It is construction geometry: dashed, usable by relations, never part of an outline.")  # start

    def tool_construction(self) -> None:  # toggle the construction flag of the selected entity
        self._ensure_sketch()  # sketch open
        if self.sketch_view.selected is None:  # nothing picked
            self.ctx.report("Warning", "Select a sketch entity first, then Construction", "cad")  # explain
            return  # stop
        self.sketch_view.toggle_construction()  # flip
        self.ctx.log("Construction geometry toggled: it is drawn dashed and no longer forms part of an outline." if self.sketch_view.selected.construction else "The entity is a normal outline entity again.")  # tell

    def tool_sketch_fillet(self) -> None:  # round a corner (radius from the Size field)
        self.sketch_view.corner_size = self.dim_value.value()  # radius
        self._sketch_tool("fillet", f"Sketch fillet, radius {self.dim_value.value():g} mm (set it in the Size field): click the two lines of a corner.")  # start

    def tool_sketch_chamfer(self) -> None:  # cut a corner (distance from the Size field)
        self.sketch_view.corner_size = self.dim_value.value()  # distance
        self._sketch_tool("chamfer", f"Sketch chamfer, {self.dim_value.value():g} mm on both lines (set it in the Size field): click the two lines of a corner.")  # start

    def tool_dimension_menu(self) -> None:  # two-click dimensions
        self._ensure_sketch()  # sketch open
        menu = QMenu(self)  # popup
        for kind, text in (("distance", "Distance between two points"), ("hdist", "Horizontal distance"), ("vdist", "Vertical distance"), ("angle", "Angle between two lines")):  # each
            menu.addAction(text).setData(kind)  # entry
        act = menu.exec(QCursor.pos())  # choose
        if act is not None:  # picked
            self.sketch_view.dimension_value = self.dim_value.value() if self.dim_value.value() > 0.01 else None  # typed value (degrees for an angle)
            self.sketch_view.set_tool("dim_" + act.data())  # tool
            self.ctx.log(f"{act.text()}: click the two entities (near the points or lines to measure). The Size field gives the value; a value of 0.01 uses what is drawn now.")  # hint

    def _sketch_message(self, text: str) -> None:  # hints and errors from the canvas
        self.ctx.log(text)  # console

    def apply_driving_dimension(self, ent, value: float) -> bool:  # type a size: lines, circles, arcs, ellipses and rectangle sides become driving dimensions; returns False when the old direct resize applies
        if ent.kind not in ("line", "circle", "arc", "rect", "ellipse"):  # solver cannot handle it
            return False  # old behaviour
        sketch = self.sketch_view.sketch  # current sketch
        pts: tuple = ()  # which part, for rectangles
        if ent.kind == "rect":  # width or height from the combo box
            kind, pts = "length", ("bottom",) if self.dim_which.currentText() == "width" else ("left",)  # a side
        elif ent.kind == "ellipse":  # width = major semi-axis, height = minor
            kind = "major" if self.dim_which.currentText() == "width" else "minor"  # which
        else:  # lines and round entities
            kind = "length" if ent.kind == "line" else "diameter" if ent.kind == "circle" else "radius"  # which dimension
        old = [r for r in sketch.relations if r["kind"] == kind and r["ents"] == [ent.id] and list(r.get("pts") or []) == list(pts)]  # same dimension before
        for r in old:  # replace it
            sketch.relations.remove(r)  # drop
        try:  # add and solve
            sketch.add_dimension(kind, ent, value, pts=pts)  # driving dimension
        except ValueError as exc:  # conflict
            sketch.relations += old  # keep what we had
            self.ctx.report("Warning", str(exc), "cad")  # explain
        self.sketch_view.refresh_analysis()  # colours and degrees of freedom
        return True  # handled

    # ---- more shapes: turned rectangles, conics, text -------------------------------------------------
    def tool_rect_center(self) -> None:  # centre rectangle
        self._sketch_tool("rect_center", "Centre rectangle: click the centre, the middle of one side (this sets the angle and half width), then a point giving the half height.")  # start

    def tool_rect3(self) -> None:  # 3-point rectangle
        self._sketch_tool("rect3", "3-point rectangle: click both ends of the first side, then a point on the far side.")  # start

    def tool_parabola(self) -> None:  # parabola by vertex and focus
        self._sketch_tool("parabola", "Parabola: click the vertex, the focus, then a point giving the half width. It becomes a fit spline (tolerance 0.005 mm, reported).")  # start

    def tool_parabola3(self) -> None:  # parabola through three points
        self._sketch_tool("parabola3", "Parabola through 3 points: its axis is square to the line from the first to the last point.")  # start

    def tool_hyperbola(self) -> None:  # hyperbola branch
        self._sketch_tool("hyperbola", "Hyperbola: click the centre, the vertex, the focus (farther out on the same axis), then a point giving the half height. Fit spline, tolerance 0.005 mm.")  # start

    def tool_text(self) -> None:  # sketch text
        text, ok = QInputDialog.getText(self, "Sketch text", "Text")  # string
        if not ok or not text.strip():  # cancelled
            return  # stop
        size, ok = QInputDialog.getDouble(self, "Sketch text", "Size (em height, mm)", 10.0, 0.5, 500.0, 2)  # size
        if ok:  # confirmed
            self._ensure_sketch()  # sketch open
            self.sketch_view.pending_text = {"text": text, "size": size, "font": "Arial"}  # what to place
            self._sketch_tool("text", f"Text '{text}', {size:g} mm: click where its baseline should start. The outline of the installed font is stored in the sketch; extrude or cut it like any outline.")  # start

    # ---- move, copy, rotate, scale, patterns, convert -----------------------------------------------------
    def _selection_or_warn(self) -> list:  # the selected entities, or a warning
        self._ensure_sketch()  # sketch open
        sel = self.sketch_view.selection()  # picked
        if not sel:  # nothing
            self.ctx.report("Warning", "Select entities first (Select tool; shift-click adds more, Ctrl+A selects all)", "cad")  # explain
        return sel  # list

    def _sketch_apply(self, label: str, action) -> None:  # run a sketch edit, report errors, refresh the canvas
        try:  # edits raise ValueError with a plain message
            action()  # do it
        except ValueError as exc:  # refused
            self.ctx.report("Warning", f"{label}: {exc}", "cad")  # explain
            return  # stop
        self.sketch_view.refresh_analysis()  # colours and history
        self.sketch_view.changed.emit()  # save and update features
        self.sketch_view.update()  # repaint
        if self.sketch_view.sketch.last_note:  # the tool had something to say
            self.ctx.log(f"{label}: {self.sketch_view.sketch.last_note}")  # tell

    def _ask_numbers(self, title: str, fields: list) -> list | None:  # ask for several numbers one after the other; None when cancelled
        out = []  # answers
        for label, default, lo, hi, dec in fields:  # each field
            v, ok = QInputDialog.getDouble(self, title, label, default, lo, hi, dec)  # ask
            if not ok:  # cancelled
                return None  # stop
            out.append(v)  # keep
        return out  # numbers

    def tool_sketch_move(self) -> None:  # move the selection
        sel = self._selection_or_warn()  # picked
        v = self._ask_numbers("Move", [("Distance along x (mm)", 0.0, -10000, 10000, 3), ("Distance along y (mm)", 0.0, -10000, 10000, 3)]) if sel else None  # numbers
        if v:  # confirmed
            self._sketch_apply("Move", lambda: self.sketch_view.sketch.move_entities(sel, v[0], v[1]))  # relations to other entities pull it back

    def tool_sketch_copy(self) -> None:  # copy the selection
        sel = self._selection_or_warn()  # picked
        v = self._ask_numbers("Copy", [("Distance along x (mm)", 10.0, -10000, 10000, 3), ("Distance along y (mm)", 0.0, -10000, 10000, 3)]) if sel else None  # numbers
        if v:  # confirmed
            self._sketch_apply("Copy", lambda: self.sketch_view.sketch.copy_entities(sel, v[0], v[1]))  # copy

    def tool_sketch_rotate(self) -> None:  # rotate the selection about the origin
        sel = self._selection_or_warn()  # picked
        v = self._ask_numbers("Rotate", [("Angle (degrees, anticlockwise, about the sketch origin)", 90.0, -360, 360, 3)]) if sel else None  # numbers
        if v:  # confirmed
            self._sketch_apply("Rotate", lambda: self.sketch_view.sketch.rotate_entities(sel, v[0]))  # rotate

    def tool_sketch_scale(self) -> None:  # scale the selection about the origin
        sel = self._selection_or_warn()  # picked
        v = self._ask_numbers("Scale", [("Factor (about the sketch origin)", 2.0, 0.001, 1000, 4)]) if sel else None  # numbers
        if v:  # confirmed
            self._sketch_apply("Scale", lambda: self.sketch_view.sketch.scale_entities(sel, v[0]))  # scale

    def tool_sketch_linear_pattern(self) -> None:  # linear pattern of the selection
        sel = self._selection_or_warn()  # picked
        v = self._ask_numbers("Linear sketch pattern", [("Number of places (original included)", 3, 2, 200, 0), ("Spacing along x (mm)", 10.0, -10000, 10000, 3), ("Spacing along y (mm)", 0.0, -10000, 10000, 3)]) if sel else None  # numbers
        if v:  # confirmed
            self._sketch_apply("Linear pattern", lambda: self.sketch_view.sketch.linear_pattern(sel, int(v[0]), v[1], v[2]))  # copies

    def tool_sketch_circular_pattern(self) -> None:  # circular pattern of the selection about the origin
        sel = self._selection_or_warn()  # picked
        v = self._ask_numbers("Circular sketch pattern", [("Number of places (original included)", 6, 2, 200, 0), ("Total angle (360 = full circle, evenly spaced)", 360.0, -360, 360, 2)]) if sel else None  # numbers
        if v:  # confirmed
            self._sketch_apply("Circular pattern", lambda: self.sketch_view.sketch.circular_pattern(sel, int(v[0]), (0.0, 0.0), v[1]))  # copies about the origin

    def tool_sketch_convert(self) -> None:  # project edges of the part onto the sketch plane
        self._ensure_sketch()  # sketch open
        if getattr(self, "part_shape", None) is None:  # no body yet
            self.ctx.report("Warning", "Convert entities needs a part: build a body first (sketch, then Extrude)", "cad")  # explain
            return  # stop
        picks = self.picked_descriptors("edge") or None  # picked edges, else every edge
        self._sketch_apply("Convert entities", lambda: self.sketch_view.sketch.convert_edges(self.part_shape, picks))  # project

    def tool_sketch_undo(self) -> None:  # undo inside the sketch
        self._ensure_sketch()  # sketch open
        self.sketch_view.undo()  # step back

    def tool_sketch_redo(self) -> None:  # redo inside the sketch
        self._ensure_sketch()  # sketch open
        self.sketch_view.redo()  # step forward

    # ---- constraint list: every relation and dimension, with delete, suppress and edit ---------------------------
    def _sketch_constraint_panel(self, col) -> None:  # build the list in the sketch properties page
        col.addWidget(QLabel("Relations and dimensions (tick = in force)"))  # heading
        self.relation_list = QListWidget()  # one row per relation
        self.relation_list.setMaximumHeight(170)  # keep the page usable
        self.relation_list.itemChanged.connect(self._relation_item_changed)  # tick box = suppress
        self.relation_list.itemSelectionChanged.connect(self._relation_selected)  # highlight its entities
        col.addWidget(self.relation_list)  # add
        row = QHBoxLayout()  # buttons
        for text, slot in (("Delete", self.delete_selected_relation), ("Edit value", self.edit_selected_relation), ("Undo", self.tool_sketch_undo), ("Redo", self.tool_sketch_redo)):  # each
            b = QPushButton(text)  # button
            b.clicked.connect(slot)  # wire
            row.addWidget(b)  # add
        col.addLayout(row)  # add

    def _refresh_relation_list(self) -> None:  # fill the list from the sketch
        lst = getattr(self, "relation_list", None)  # the widget
        if lst is None:  # not built
            return  # nothing
        lst.blockSignals(True)  # filling must not count as editing
        lst.clear()  # empty it
        try:  # odd files
            rows = self.sketch_view.sketch.relation_rows()  # rows
        except Exception:  # unreadable
            rows = []  # none
        for r in rows:  # each relation
            it = QListWidgetItem(r["text"])  # row
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)  # tick box
            it.setCheckState(Qt.Unchecked if r["suppressed"] else Qt.Checked)  # state
            it.setData(Qt.UserRole, r["index"])  # which relation
            lst.addItem(it)  # add
        lst.blockSignals(False)  # done

    def _relation_index(self):  # index of the selected row's relation, or None
        it = self.relation_list.currentItem()  # row
        return None if it is None else it.data(Qt.UserRole)  # index

    def _relation_item_changed(self, item) -> None:  # tick box toggled: suppress or restore
        idx = item.data(Qt.UserRole)  # which
        want_off = item.checkState() == Qt.Unchecked  # suppressed?
        try:  # may be refused when it conflicts
            self.sketch_view.sketch.set_relation_suppressed(idx, want_off)  # change
            self.sketch_view.refresh_analysis()  # colours and history
            self.sketch_view.changed.emit()  # save
        except ValueError as exc:  # conflict
            self.ctx.report("Warning", str(exc), "cad")  # explain
        self._refresh_relation_list()  # show the true state

    def _relation_selected(self) -> None:  # selecting a row selects the entities it uses
        idx = self._relation_index()  # which
        if idx is None:  # none
            return  # nothing
        try:  # entity may be gone
            ents = [self.sketch_view.sketch.by_id(i) for i in self.sketch_view.sketch.relations[idx]["ents"]]  # entities
        except (KeyError, IndexError):  # stale row
            return  # nothing
        self.sketch_view.selected, self.sketch_view.multi = ents[0], ents[1:]  # highlight
        self.sketch_view.update()  # repaint

    def delete_selected_relation(self) -> None:  # remove the relation of the selected row
        idx = self._relation_index()  # which
        if idx is None:  # none
            return  # nothing
        self.sketch_view.sketch.delete_relation(idx)  # drop
        self.sketch_view.refresh_analysis()  # colours and history
        self.sketch_view.changed.emit()  # save
        self._refresh_relation_list()  # show

    def edit_selected_relation(self) -> None:  # change the number of the selected dimension
        idx = self._relation_index()  # which
        if idx is None:  # none
            return  # nothing
        rel = self.sketch_view.sketch.relations[idx]  # the relation
        if "value" not in rel:  # a plain relation has no number
            self.ctx.report("Warning", "Only dimensions have a value to edit", "cad")  # explain
            return  # stop
        val, ok = QInputDialog.getDouble(self, "Dimension", f"New value ({rel['kind']})", float(rel["value"]), -100000, 100000, 4)  # ask
        if ok:  # confirmed
            self._sketch_apply("Dimension", lambda: self.sketch_view.sketch.set_dimension_value(idx, val))  # change and solve
            self._refresh_relation_list()  # show
