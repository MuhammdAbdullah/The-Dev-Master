"""Mechanical CAD: reference planes, axes and points, and sketches on any plane. A mixin for the CAD workspace so cad.py only needs a few hook lines."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QInputDialog  # dialogs

from ..engines import refgeom as rg  # reference geometry engine
from ..engines import sketch as sk  # sketches


class RefDialog(QDialog):  # asks how to make a reference plane, axis or point
    KINDS = {"plane": ["Offset from a plane", "Angle to a plane", "Through three points", "On a face of the part"], "axis": ["Through two points", "Normal to a plane"], "point": ["At x, y, z", "On a plane (u, v)"]}  # ways per item type

    def __init__(self, item: str, plane_names: list[str], parent=None) -> None:  # build the form
        super().__init__(parent)  # dialog
        self.item = item  # plane, axis or point
        self.setWindowTitle(f"Reference {item}")  # title
        form = QFormLayout(self)  # layout
        self.how = QComboBox()  # method
        self.how.addItems(self.KINDS[item])  # choices
        form.addRow("Method", self.how)  # row
        self.base = QComboBox()  # base plane
        self.base.addItems(plane_names)  # choices
        form.addRow("Base plane", self.base)  # row
        self.about = QComboBox()  # turning axis
        self.about.addItems(["x", "y"])  # choices
        form.addRow("Turn about base axis", self.about)  # row
        self.rule = QComboBox()  # face rule
        self.rule.addItems(rg.FACE_RULES)  # choices
        form.addRow("Face of the part", self.rule)  # row
        self.val = QDoubleSpinBox()  # distance or angle
        self.val.setRange(-100000, 100000)  # range
        self.val.setDecimals(3)  # precision
        form.addRow("Distance (mm) or angle (deg)", self.val)  # row
        self.nums = [QDoubleSpinBox() for _ in range(9)]  # up to three points (or two, or one)
        for i, box in enumerate(self.nums):  # each coordinate
            box.setRange(-100000, 100000)  # range
            box.setDecimals(3)  # precision
            form.addRow(f"Point {i // 3 + 1} {'xyz'[i % 3]} (mm)", box)  # row
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # cancel
        form.addRow(buttons)  # row
        self.form = form  # kept for the row switch
        self.how.currentTextChanged.connect(self._show_rows)  # only the inputs of the chosen method are shown
        self._show_rows()  # first state

    def used_rows(self) -> set[str]:  # which inputs the chosen method reads: base, about, rule, val, and the number of point coordinates as 'n3', 'n6' or 'n9'
        how = self.how.currentText()  # method
        if self.item == "plane":  # planes
            return {"Offset": {"base", "val"}, "Angle": {"base", "about", "val"}, "Through": {"n9"}}.get(how.split()[0], {"rule"})  # by method
        if self.item == "axis":  # axes
            return {"n6"} if how.startswith("Through") else {"base"}  # two points or plane normal
        return {"base", "n2"} if how.startswith("On") else {"n3"}  # points

    def _show_rows(self, *_args) -> None:  # hide the inputs the method does not read (the form was 600 px tall for every method)
        used = self.used_rows()  # inputs in use
        count = next((int(u[1:]) for u in used if u[0] == "n"), 0)  # point coordinates in use
        for key, widget in (("base", self.base), ("about", self.about), ("rule", self.rule), ("val", self.val)):  # single inputs
            self.form.setRowVisible(widget, key in used)  # show or hide with its label
        for i, box in enumerate(self.nums):  # coordinates
            self.form.setRowVisible(box, i < count)  # first n only
        self.adjustSize()  # shrink or grow to fit

    def values(self) -> dict:  # what the user chose, as arguments for Workspace.add_reference
        n = [b.value() for b in self.nums]  # numbers
        return {"item": self.item, "how": self.how.currentText(), "base": self.base.currentText(), "about": self.about.currentText(), "rule": self.rule.currentText(), "value": self.val.value(),
                "p1": tuple(n[0:3]), "p2": tuple(n[3:6]), "p3": tuple(n[6:9])}  # plain data


class RefPlanesMixin:  # added to the CAD workspace
    def _refs_file(self):  # where reference geometry is saved
        return self.ctx.project.path("cad/refgeom.json")  # path

    def _init_refs(self) -> None:  # load saved reference geometry
        self.refs = rg.load_refs(self._refs_file())  # saved planes, axes, points
        self._push_refs_to_view()  # draw them

    def _push_refs_to_view(self) -> None:  # hand the drawable items to the 3D view
        extent = 100.0  # quad side for an empty part
        if getattr(self, "part_shape", None) is not None:  # scale to the part
            from ..engines import features as ftr  # bbox helper
            b = ftr.bbox(self.part_shape)  # extent
            extent = max(b[3] - b[0], b[4] - b[1], b[5] - b[2], 20.0) * 1.4  # a bit bigger than the part
        from ..ui.refgeom_draw import overlay_for  # drawing items
        self.view.ref_overlays = overlay_for(self.refs, extent)  # set
        self.view.update()  # repaint

    def _ref_rows(self) -> list[tuple[str, list]]:  # feature-tree rows for user reference geometry
        rows = [(f"{p.name} ({p.note})", []) for p in self.refs.planes]  # planes
        rows += [(f"{a.name} (axis)", []) for a in self.refs.axes]  # axes
        rows += [(f"{p.name} ({p.p[0]:g}, {p.p[1]:g}, {p.p[2]:g})", []) for p in self.refs.points]  # points
        return rows  # tree rows

    def _ask_ref(self, item: str) -> dict | None:  # dialog (tests replace this); None = cancelled
        dlg = RefDialog(item, self.refs.plane_names(), self)  # form
        return dlg.values() if dlg.exec() else None  # values or cancel

    def add_reference(self, v: dict) -> bool:  # make one reference plane, axis or point from dialog values; False when it cannot be made
        item, how = v["item"], v["how"]  # what and how
        try:  # bad input becomes a message, not a crash
            base = self.refs.plane_named(v.get("base", "Top plane")) or rg.STANDARD["Top plane"]  # base plane
            if item == "plane":  # planes
                name = self.refs.next_name("Plane")  # free name
                if how.startswith("Offset"):  # parallel
                    obj = rg.offset_plane(base, float(v["value"]), name)  # plane
                elif how.startswith("Angle"):  # turned
                    obj = rg.angle_plane(base, v.get("about", "x"), float(v["value"]), name)  # plane
                elif how.startswith("Through"):  # three points
                    obj = rg.three_point_plane(v["p1"], v["p2"], v["p3"], name)  # plane
                else:  # face of the part
                    if getattr(self, "part_shape", None) is None:  # needs a body
                        raise ValueError("Build a part first (sketch, then Extrude): there is no face to put a plane on")  # clear error
                    obj = rg.face_plane(self.part_shape, v.get("rule", "top"), name)  # plane
                self.refs.planes.append(obj)  # keep it
            elif item == "axis":  # axes
                name = self.refs.next_name("Axis")  # free name
                self.refs.axes.append(rg.axis_two_points(v["p1"], v["p2"], name) if how.startswith("Through") else rg.axis_plane_normal(base, name))  # axis
            else:  # points
                name = self.refs.next_name("Point")  # free name
                self.refs.points.append(rg.point_on_plane(base, v["p1"][0], v["p1"][1], name) if how.startswith("On") else rg.RefPoint(name, tuple(v["p1"])))  # point
        except ValueError as exc:  # explain
            self.ctx.report("Warning", f"Reference {item}: {exc}", "cad")  # Problems tab
            return False  # nothing added
        rg.save_refs(self._refs_file(), self.refs)  # save
        self.ctx.project.dirty = True  # unsaved change
        self._push_refs_to_view()  # draw
        self._refresh_tree()  # tree
        self.ctx.log(f"Reference {item} added ({how}). {rg.LIMITS}")  # console
        return True  # done

    def _ref_tool(self, item: str) -> bool:  # ribbon: ask, then add
        values = self._ask_ref(item)  # dialog
        return bool(values) and self.add_reference(values)  # add it

    def ref_plane_tool(self) -> bool: return self._ref_tool("plane")  # ribbon: Reference plane
    def ref_axis_tool(self) -> bool: return self._ref_tool("axis")  # ribbon: Reference axis
    def ref_point_tool(self) -> bool: return self._ref_tool("point")  # ribbon: Reference point

    def _ask_plane(self) -> str | None:  # which plane to sketch on (tests replace this)
        name, ok = QInputDialog.getItem(self, "Sketch on plane", "Plane", self.refs.plane_names(), 0, False)  # choose
        return name if ok else None  # name or cancel

    def sketch_on_plane(self) -> bool:  # ribbon: start a sketch on a chosen plane
        name = self._ask_plane()  # which
        return bool(name) and self.start_sketch_on(name)  # start it

    def start_sketch_on(self, plane_name: str) -> bool:  # begin a sketch on a default or user plane
        plane = self.refs.plane_named(plane_name)  # frame
        if plane is None:  # unknown
            self.ctx.report("Warning", f"Plane '{plane_name}' not found", "cad")  # explain
            return False  # stop
        self._start_sketch(plane)  # same path as the plain Sketch button
        return True  # done
