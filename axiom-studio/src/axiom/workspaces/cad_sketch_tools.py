"""Ribbon actions for the extra sketch tools (arc, spline, trim, extend, offset, mirror, relations) and driving dimensions. Kept out of cad.py so that file only needs a base class and a few calls."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtGui import QCursor  # menu position
from PySide6.QtWidgets import QMenu  # relation picker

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

    def _sketch_message(self, text: str) -> None:  # hints and errors from the canvas
        self.ctx.log(text)  # console

    def apply_driving_dimension(self, ent, value: float) -> bool:  # type a size: lines, circles and arcs become driving dimensions; returns False for rectangles
        if ent.kind not in ("line", "circle", "arc"):  # solver cannot handle it
            return False  # old behaviour
        sketch = self.sketch_view.sketch  # current sketch
        kind = "length" if ent.kind == "line" else "diameter" if ent.kind == "circle" else "radius"  # which dimension
        old = [r for r in sketch.relations if r["kind"] == kind and r["ents"] == [ent.id]]  # same dimension before
        slot = sketch.relations.index(old[0]) if old else None  # where it sat: links address dimensions by position, so the replacement goes back to the same place
        for r in old:  # replace it
            sketch.relations.remove(r)  # drop
        try:  # add and solve
            sketch.add_dimension(kind, ent, value)  # driving dimension
            if slot is not None and slot < len(sketch.relations) - 1:  # moved to the end by add_dimension
                sketch.relations.insert(slot, sketch.relations.pop())  # back in place
        except ValueError as exc:  # conflict
            sketch.relations += old  # keep what we had
            self.ctx.report("Warning", str(exc), "cad")  # explain
        return True  # handled
