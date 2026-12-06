"""Ribbon actions for the extra sketch tools (arc, spline, trim, extend, offset, mirror, relations) and driving dimensions. Kept out of cad.py so that file only needs a base class and a few calls."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtGui import QCursor  # menu position
from PySide6.QtWidgets import QInputDialog, QMenu  # relation picker, number of polygon sides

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
