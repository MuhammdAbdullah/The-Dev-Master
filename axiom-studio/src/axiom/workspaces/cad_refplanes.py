"""Mechanical CAD: reference planes, axes and points, and sketches on any plane. A mixin for the CAD workspace so cad.py only needs a few hook lines."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QInputDialog  # dialogs

from ..engines import refgeom as rg  # reference geometry engine
from ..engines import sketch as sk  # sketches


class RefDialog(QDialog):  # asks how to make a reference plane, axis or point
    KINDS = {"plane": ["Offset from a plane", "Angle to a plane", "Through three points", "On a face of the part", "On picked face", "Offset from picked face", "Through 3 picked points", "Mid-plane of two picked faces or planes", "Normal to picked edge"],  # ways per item type
             "axis": ["Through two points", "Normal to a plane", "Through picked edge or cylinder"], "point": ["At x, y, z", "On a plane (u, v)", "Axis meets plane"]}  # picked ones use the faces and edges selected in the 3D view

    def __init__(self, item: str, plane_names: list[str], parent=None, axis_names: list[str] | None = None) -> None:  # build the form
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
        self.axis = QComboBox()  # reference axis
        self.axis.addItems(axis_names or [])  # choices
        form.addRow("Axis (for 'Axis meets plane')", self.axis)  # row
        self.about = QComboBox()  # turning axis
        self.about.addItems(["x", "y"])  # choices
        form.addRow("Turn about base axis", self.about)  # row
        self.rule = QComboBox()  # face rule
        self.rule.addItems(rg.FACE_RULES)  # choices
        form.addRow("Face of the part", self.rule)  # row
        self.val = QDoubleSpinBox()  # distance or angle
        self.val.setRange(-100000, 100000)  # range
        self.val.setDecimals(3)  # precision
        form.addRow("Distance (mm) or angle (deg); 0 to 1 along the edge for 'Normal to picked edge'", self.val)  # row
        self.nums = [QDoubleSpinBox() for _ in range(9)]  # up to three points (or two, or one)
        for i, box in enumerate(self.nums):  # each coordinate
            box.setRange(-100000, 100000)  # range
            box.setDecimals(3)  # precision
            form.addRow(f"Point {i // 3 + 1} {'xyz'[i % 3]} (mm)", box)  # row
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # cancel
        form.addRow(buttons)  # row

    def values(self) -> dict:  # what the user chose, as arguments for Workspace.add_reference
        n = [b.value() for b in self.nums]  # numbers
        return {"item": self.item, "how": self.how.currentText(), "base": self.base.currentText(), "about": self.about.currentText(), "rule": self.rule.currentText(), "value": self.val.value(), "axis": self.axis.currentText(),
                "p1": tuple(n[0:3]), "p2": tuple(n[3:6]), "p3": tuple(n[6:9])}  # plain data


class RefPlanesMixin:  # added to the CAD workspace
    def _refs_file(self):  # where reference geometry is saved
        return self.ctx.project.path("cad/refgeom.json")  # path

    def _init_refs(self) -> None:  # load saved reference geometry
        self.refs = rg.load_refs(self._refs_file())  # saved planes, axes, points
        self._broken_told: dict[str, str] = {}  # item -> message already shown (no repeats)
        self._push_refs_to_view()  # draw them

    def _push_refs_to_view(self) -> None:  # hand the drawable items to the 3D view (it sizes and places them: same offset as the part, scaled to the part)
        from ..ui.refgeom_draw import overlay_for  # drawing items
        self.view.ref_overlays = overlay_for(self.refs)  # set
        self.view.update()  # repaint

    def _follow_refs(self) -> bool:  # after a rebuild: re-evaluate planes, axes and points that follow the part, move the sketches that sit on them; True when a sketch moved (the part must be built once more)
        if getattr(self, "part_shape", None) is None or not any(i.assoc for i in self.refs.planes + self.refs.axes + self.refs.points):  # nothing follows the part
            return False  # done
        before = {p.name: p.frame_dict() for p in self.refs.planes}  # frames before
        msgs = self.refs.refresh(self.part_shape)  # evaluate
        moved = {p.name for p in self.refs.planes if p.assoc and p.frame_dict() != before.get(p.name)}  # planes that moved
        sketches_moved = False  # result
        for s in self.sketches:  # sketches follow their plane
            if s.plane in moved:  # on a plane that moved
                s.place_on(self.refs.plane_named(s.plane))  # new frame
                sketches_moved = True  # remember
        told = getattr(self, "_broken_told", {})  # messages already shown
        for m in msgs:  # each broken item
            name = m.split(":", 1)[0]  # item
            if told.get(name) != m:  # new message
                told[name] = m  # remember
                self.ctx.report("Warning", f"Reference geometry lost its source: {m}", "cad")  # Problems tab
        for name in [n for n in told if not any(x.startswith(n + ":") for x in msgs)]:  # repaired
            told.pop(name)  # forget
        self._broken_told = told  # keep
        if moved or msgs:  # something changed
            rg.save_refs(self._refs_file(), self.refs)  # save the new frames and flags
            self._push_refs_to_view()  # draw
        return sketches_moved  # caller rebuilds

    def _ref_rows(self) -> list[tuple[str, list]]:  # feature-tree rows for user reference geometry
        flag = lambda x: f" [BROKEN: {x.broken}]" if x.broken else ""  # lost source
        rows = [(f"{p.name} ({p.note}){' [follows part]' if p.assoc and not p.broken else ''}{flag(p)}", []) for p in self.refs.planes]  # planes
        rows += [(f"{a.name} (axis){flag(a)}", []) for a in self.refs.axes]  # axes
        rows += [(f"{p.name} ({p.p[0]:g}, {p.p[1]:g}, {p.p[2]:g}){flag(p)}", []) for p in self.refs.points]  # points
        return rows  # tree rows

    def _ask_ref(self, item: str) -> dict | None:  # dialog (tests replace this); None = cancelled
        dlg = RefDialog(item, self.refs.plane_names(), self, self.refs.axis_names())  # form
        return dlg.values() if dlg.exec() else None  # values or cancel

    # ---- picks in the 3D view ------------------------------------------------------------
    def _part_topo(self):  # numbering of the drawn feature part
        topo = self._topos.get("part") if hasattr(self, "_topos") else None  # numbering
        if topo is None or getattr(self, "part_shape", None) is None:  # nothing pickable
            raise ValueError("Build a part first (sketch, then Extrude) and click its faces or edges in the 3D view")  # clear error
        return topo  # topology

    def _picks_of(self, kind: str) -> list:  # picks on the feature part, in click order
        return [p for p in self.view.selection if p.key == "part" and p.kind == kind]  # faces or edges

    def _pick_point_ref(self, p, topo) -> dict:  # a point reference for one pick: the nearest vertex when the click was near one (follows edits), the edge midpoint for a bare edge, else fixed numbers
        if p.point is not None:  # where the click landed
            v = rg.snap_vertex(self.part_shape, p.point, max(2.0, 0.03 * topo.diagonal))  # vertex within reach
            if v is not None:  # snapped
                return {"vertex": [round(c, 6) for c in v]}  # follows the vertex
            return {"fixed": [round(c, 6) for c in p.point]}  # a point on a face: fixed numbers
        if p.kind == "edge":  # bare edge
            return {"edge_mid": topo.descriptor("edge", p.index)}  # follows the edge
        return {"fixed": [round(c, 6) for c in topo.faces[p.index].centre]}  # face centre

    def _commit_ref(self, kind: str, obj, how: str) -> bool:  # keep a new reference item, save, draw, list
        {"plane": self.refs.planes, "axis": self.refs.axes, "point": self.refs.points}[kind].append(obj)  # keep it
        rg.save_refs(self._refs_file(), self.refs)  # save
        self.ctx.project.dirty = True  # unsaved change
        self._push_refs_to_view()  # draw
        self._refresh_tree()  # tree
        self.ctx.log(f"Reference {kind} added ({how}). {rg.LIMITS}")  # console
        return True  # done

    def _picked_plane_assoc(self, how: str, v: dict) -> tuple[dict, str]:  # recipe and note for the picked-geometry plane methods
        topo = self._part_topo()  # numbering
        if how.startswith(("On picked", "Offset from picked")):  # one face
            faces = self._picks_of("face")  # picked faces
            if len(faces) != 1:  # exactly one
                raise ValueError("Pick exactly one flat face in the 3D view first (click it)")  # clear error
            if topo.faces[faces[0].index].normal is None:  # curved
                raise ValueError("The picked face is curved; a plane needs a flat face")  # clear error
            off = float(v.get("value", 0.0)) if how.startswith("Offset") else 0.0  # distance along the outward normal
            return {"type": "face", "desc": topo.descriptor("face", faces[0].index), "offset": off}, (f"{off:g} mm off a picked face" if off else "on a picked face")  # recipe
        if how.startswith("Through 3"):  # three points
            picks = [p for p in self.view.selection if p.key == "part"]  # any picks of the part
            if len(picks) != 3:  # exactly three
                raise ValueError("Pick exactly three points: click three places (near corners they snap to the vertex) with Ctrl held")  # clear error
            return {"type": "points", "pts": [self._pick_point_ref(p, topo) for p in picks]}, "through 3 picked points"  # recipe
        if how.startswith("Mid-plane"):  # two faces
            faces = self._picks_of("face")  # picked faces
            if len(faces) != 2:  # exactly two
                raise ValueError("Pick two parallel flat faces first")  # clear error
            return {"type": "mid", "a": {"face": topo.descriptor("face", faces[0].index)}, "b": {"face": topo.descriptor("face", faces[1].index)}}, "midway between two faces"  # recipe
        edges = self._picks_of("edge")  # normal to an edge
        if len(edges) != 1:  # exactly one
            raise ValueError("Pick one edge first")  # clear error
        t = min(max(float(v.get("value", 0.5)), 0.0), 1.0)  # fraction along the curve
        return {"type": "curve_normal", "desc": topo.descriptor("edge", edges[0].index), "t": t}, f"normal to a picked edge at {t:g}"  # recipe

    def add_reference(self, v: dict) -> bool:  # make one reference plane, axis or point from dialog values; False when it cannot be made
        item, how = v["item"], v["how"]  # what and how
        shape = getattr(self, "part_shape", None)  # the part (for faces and picks)
        try:  # bad input becomes a message, not a crash
            base = self.refs.plane_named(v.get("base", "Top plane")) or rg.STANDARD["Top plane"]  # base plane
            if item == "plane":  # planes
                name = self.refs.next_name("Plane")  # free name
                if how.startswith("Offset from a"):  # parallel (follows the base plane if that moves)
                    obj = rg.make_plane(self.refs, shape, {"type": "offset", "base": base.name, "distance": float(v["value"])}, name, f"{float(v['value']):g} mm from {base.name}")  # plane
                elif how.startswith("Angle"):  # turned
                    obj = rg.make_plane(self.refs, shape, {"type": "angle", "base": base.name, "about": v.get("about", "x"), "degrees": float(v["value"])}, name, f"{float(v['value']):g} deg about {base.name} {v.get('about', 'x')}-axis")  # plane
                elif how.startswith("Through three"):  # three typed points: fixed numbers
                    obj = rg.three_point_plane(v["p1"], v["p2"], v["p3"], name)  # plane
                elif how.startswith("On a face"):  # face of the part by rule: re-evaluated on every rebuild
                    if shape is None:  # needs a body
                        raise ValueError("Build a part first (sketch, then Extrude): there is no face to put a plane on")  # clear error
                    obj = rg.make_plane(self.refs, shape, {"type": "rule", "rule": v.get("rule", "top"), "offset": 0.0}, name, f"{v.get('rule', 'top')} face of the part")  # plane
                else:  # picked faces, points or edges
                    assoc, note = self._picked_plane_assoc(how, v)  # recipe
                    obj = rg.make_plane(self.refs, shape, assoc, name, note)  # plane
            elif item == "axis":  # axes
                name = self.refs.next_name("Axis")  # free name
                if how.startswith("Through two"):  # typed points: fixed
                    obj = rg.axis_two_points(v["p1"], v["p2"], name)  # axis
                elif how.startswith("Normal"):  # square to a plane (follows it)
                    obj = rg.make_axis(self.refs, shape, {"type": "plane_normal", "plane": base.name}, name)  # axis
                else:  # picked cylinder face or edge
                    topo = self._part_topo()  # numbering
                    faces, edges = self._picks_of("face"), self._picks_of("edge")  # picks
                    if len(faces) + len(edges) != 1:  # exactly one
                        raise ValueError("Pick one cylindrical face or one edge first")  # clear error
                    desc = topo.descriptor("face", faces[0].index) if faces else topo.descriptor("edge", edges[0].index)  # stored pick
                    obj = rg.make_axis(self.refs, shape, {"type": "cylinder" if faces else "edge", "desc": desc}, name)  # axis
            else:  # points
                name = self.refs.next_name("Point")  # free name
                if how.startswith("Axis meets"):  # intersection
                    ax = self.refs.axis_named(v.get("axis", ""))  # axis
                    if ax is None:  # none chosen
                        raise ValueError("Make or choose a reference axis first")  # clear error
                    obj = rg.make_point(self.refs, shape, {"type": "axis_plane", "axis": ax.name, "plane": base.name}, name)  # point
                else:  # numbers
                    obj = rg.point_on_plane(base, v["p1"][0], v["p1"][1], name) if how.startswith("On") else rg.RefPoint(name, tuple(v["p1"]))  # point
        except ValueError as exc:  # explain
            self.ctx.report("Warning", f"Reference {item}: {exc}", "cad")  # Problems tab
            return False  # nothing added
        return self._commit_ref(item, obj, how)  # keep it

    # ---- shortcuts used by the right-click menu and the tests ----------------------------
    def plane_on_picked_face(self, offset: float = 0.0) -> bool:  # plane on the picked flat face (offset along its outward normal); follows later edits
        return self.add_reference({"item": "plane", "how": "Offset from picked face" if offset else "On picked face", "value": offset})  # add it

    def plane_through_picked_points(self) -> bool:  # plane through three picked points
        return self.add_reference({"item": "plane", "how": "Through 3 picked points"})  # add it

    def sketch_on_picked_face(self, offset: float = 0.0) -> bool:  # make a plane on the picked face and start a sketch on it
        n = len(self.refs.planes)  # planes before
        return self.plane_on_picked_face(offset) and len(self.refs.planes) == n + 1 and self.start_sketch_on(self.refs.planes[-1].name)  # then sketch

    def axis_from_picked(self) -> bool:  # axis through the picked edge, or along the picked cylinder
        return self.add_reference({"item": "axis", "how": "Through picked edge or cylinder"})  # add it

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
