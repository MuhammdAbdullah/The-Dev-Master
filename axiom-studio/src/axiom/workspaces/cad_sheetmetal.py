"""Sheet metal part of the Mechanical CAD workspace: ribbon tab 'Sheet metal' (Base flange, Edge flange, Hem, Jog, Sketched bend, Corner relief, Flatten, Flat check). Mixed into the CAD workspace; geometry, flat pattern and DXF live in engines/sheetmetal.py. The part is saved in cad/sheetmetal.json, separate from the feature history in cad/part.json."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QTreeWidgetItem, QVBoxLayout  # widgets

from ..engines import cad  # STL writing and reading
from ..engines import features as ftr  # error type and bounding box
from ..engines import sheetmetal as smt  # sheet metal engine

# tool -> (title, [(key, label, kind, default, choices)]); kinds: mm, deg, float, choice
SM_SPECS = {
    "base": ("Base flange", [("sketch", "Sketch (outline; circles become holes)", "choice", "", ("@sketch",)), ("thickness", "Thickness", "mm", 1.5, ()), ("material", "Material", "choice", "Mild steel", tuple(smt.MATERIALS)),
                             ("k_factor", "K-factor (0 = typical value of the material)", "float", 0.0, ())]),  # plate
    "edge": ("Edge flange", [("side", "Edge (picked = the straight plate edge clicked in the 3D view)", "choice", "front", smt.SIDES + ("picked",)), ("length", "Flange length (straight part)", "mm", 20.0, ()), ("angle", "Bend angle", "deg", 90.0, ()), ("radius", "Inside bend radius", "mm", 1.5, ()), ("direction", "Bend", "choice", "up", ("up", "down")),
                             ("u0", "Start along the edge (0 = edge start)", "mm", 0.0, ()), ("u1", "End along the edge (0 = edge end)", "mm", 0.0, ()), ("parent", "Continue flange number (0 = on a plate edge)", "float", 0.0, ())]),  # flange
    "hem": ("Hem", [("side", "Edge (picked = the straight plate edge clicked in the 3D view)", "choice", "front", smt.SIDES + ("picked",)), ("length", "Return length", "mm", 8.0, ()), ("radius", "Inside bend radius", "mm", 1.5, ()), ("direction", "Bend", "choice", "up", ("up", "down"))]),  # hem
    "jog": ("Jog", [("side", "Edge (picked = the straight plate edge clicked in the 3D view)", "choice", "front", smt.SIDES + ("picked",)), ("height", "Offset height", "mm", 10.0, ()), ("angle", "Jog angle (at most 90)", "deg", 45.0, ()), ("radius", "Inside bend radius", "mm", 1.5, ()), ("length", "Length after the jog", "mm", 20.0, ()), ("lead", "Flat lead before the jog", "mm", 0.0, ()), ("direction", "First bend", "choice", "up", ("up", "down")),
                    ("u0", "Start along the edge (0 = edge start)", "mm", 0.0, ()), ("u1", "End along the edge (0 = edge end)", "mm", 0.0, ())]),  # jog
    "sketched": ("Sketched bend", [("sketch", "Sketch (one straight line that is not part of a closed outline)", "choice", "", ("@sketch",)), ("angle", "Bend angle (up to 180)", "deg", 90.0, ()), ("radius", "Inside bend radius", "mm", 1.5, ()), ("direction", "Moving side folds", "choice", "up", ("up", "down")), ("fixed", "Side of the line that stays flat (looking along the line)", "choice", "left", ("left", "right"))]),  # sketched bend
    "relief": ("Corner relief", [("width", "Relief width (gap between flange ends at a corner)", "mm", 2.0, ())]),  # relief
}


class SMDialog(QDialog):  # small parameter form for the sheet metal tools
    def __init__(self, tool: str, sketches: list[str], parent=None, initial: dict | None = None):  # build the form
        super().__init__(parent)  # base
        title, fields = SM_SPECS[tool]  # spec
        self.setWindowTitle(title)  # heading
        col = QVBoxLayout(self)  # stacked
        form = QFormLayout()  # rows
        self.widgets: dict = {}  # input per field
        for key, label, kind, default, choices in fields:  # each field
            if kind == "choice":  # drop-down
                w = QComboBox()  # picker
                w.addItems(sketches if choices == ("@sketch",) else [str(c) for c in choices])  # items
                if str(default) in [w.itemText(i) for i in range(w.count())]:  # preset
                    w.setCurrentText(str(default))  # select
            else:  # number
                w = QDoubleSpinBox()  # number
                w.setDecimals(0 if key == "parent" else 3)  # precision (a flange number is whole)
                w.setRange(0.0, 10000.0)  # limits
                w.setSuffix({"mm": " mm", "deg": "°"}.get(kind, ""))  # unit
                w.setValue(float(default))  # start
            self.widgets[key] = w  # keep
            form.addRow(label, w)  # row
        col.addLayout(form)  # add
        note = QLabel("Typical values only (K-factor, minimum radius): confirm them with your bend shop.")  # honesty
        note.setWordWrap(True)  # wrap
        col.addWidget(note)  # add
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK and Cancel
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        col.addWidget(buttons)  # add

    def values(self) -> dict:  # what the user entered
        return {k: (w.currentText() if isinstance(w, QComboBox) else w.value()) for k, w in self.widgets.items()}  # key -> value


class SheetMetalMixin:  # methods added to the CAD workspace
    # ---- state -----------------------------------------------------------------------------
    def _init_sheetmetal(self) -> None:  # load the saved sheet metal part
        self.sheetmetal: smt.SheetMetal | None = None  # the part
        self.sm_shape = None  # its 3D solid
        self.sm_flat = False  # showing the flat pattern instead of the bent part
        self.sm_warnings: list[str] = []  # advice from the last build
        try:  # a broken file must not stop the workspace
            self.sheetmetal = smt.load(self._sm_file())  # saved part
            if self.sheetmetal is not None and self._ocp_ok():  # build it
                self.sm_shape = smt.build(self.sheetmetal)  # solid
        except (ftr.FeatureError, ValueError, KeyError, TypeError) as exc:  # unreadable or invalid
            self.ctx.log(f"Sheet metal part not loaded: {exc}")  # say so

    def _sm_file(self):  # where the part is saved
        return self.ctx.project.path("cad/sheetmetal.json")  # path

    def _ask_sm(self, tool: str, initial: dict | None = None) -> dict | None:  # show the dialog (tests replace this); None = cancelled
        dlg = SMDialog(tool, [s.name for s in self.sketches], self, initial)  # form
        return dlg.values() if dlg.exec() == QDialog.Accepted else None  # values

    def _sm_fail(self, name: str, exc: Exception) -> bool:  # show a validation message in the Problems tab
        self.ctx.report("Error", f"Sheet metal: {name}: {exc}", "cad")  # message
        return False  # refused

    def _sm_commit(self, new: smt.SheetMetal, what: str) -> bool:  # build, then keep, save and show; the old part stays when the new one does not build
        try:  # build
            warnings = smt.validate(new)  # validation messages
            shape = smt.build(new)  # solid
        except (ftr.FeatureError, ValueError) as exc:  # refused
            return self._sm_fail(what, exc)  # message
        self.sheetmetal, self.sm_shape, self.sm_warnings, self.sm_flat = new, shape, warnings, False  # keep
        smt.save(self._sm_file(), new)  # cad/sheetmetal.json
        out = self.ctx.project.path("cad")  # folder
        out.mkdir(parents=True, exist_ok=True)  # make it
        cad.occt_write_stl(shape, out / "sheetmetal.stl")  # mesh for the viewport
        cad.occt_write_step(shape, out / "sheetmetal.step")  # STEP for other tools
        for w in warnings:  # advice
            self.ctx.report("Warning", f"Sheet metal: {w}", "cad")  # show
        self.ctx.log(f"Sheet metal: {what}. {self.sm_summary()}")  # numbers
        self.ctx.project.dirty = True  # unsaved change
        self._redraw()  # picture
        self._refresh_tree()  # tree
        return True  # done

    def sm_summary(self) -> str:  # key numbers, with the limits
        if self.sheetmetal is None:  # none
            return "No sheet metal part."  # text
        fp = smt.flat_pattern(self.sheetmetal)  # unfold
        mass = fp.volume_mm3 * 1e-9 * smt.MATERIALS[self.sheetmetal.material].density * 1000.0  # grams
        bends = ", ".join(f"B{b['number']} {b['side']} {b['direction']} {b['angle']:g} deg BA {b['allowance']:.3f} mm" for b in fp.bends) or "no bends"  # allowances
        return f"Flat blank {fp.width:.2f} x {fp.height:.2f} mm, flat area {fp.area_mm2:.1f} mm2, about {mass:.1f} g ({self.sheetmetal.material}); {bends}. K = {self.sheetmetal.k_factor:g} is a typical value, not yours."  # summary

    def _sm_need_part(self, name: str) -> bool:  # most tools need a base flange first
        if self.sheetmetal is None:  # none
            self.ctx.report("Warning", f"Sheet metal: {name}: make a Base flange first (draw a closed outline in a sketch).", "cad")  # explain
            return False  # stop
        return True  # fine

    # ---- ribbon actions ----------------------------------------------------------------------
    def sm_base_flange(self) -> bool:  # ribbon Sheet metal > Base flange
        if not self.sketches:  # nothing to use
            self.ctx.report("Warning", "Sheet metal: Base flange: draw a sketch with a closed outline first (Sketch tab).", "cad")  # explain
            return False  # stop
        values = self._ask_sm("base")  # dialog
        return bool(values) and self.add_sm_base(values["sketch"], values["thickness"], values["material"], values.get("k_factor") or None)  # build

    def add_sm_base(self, sketch_name: str, thickness: float, material: str = "Mild steel", k_factor: float | None = None) -> bool:  # base flange from a sketch outline
        sketch = next((s for s in self.sketches if s.name == sketch_name), None)  # find it
        if sketch is None:  # unknown
            return self._sm_fail("Base flange", ftr.FeatureError(f"There is no sketch called '{sketch_name}'."))  # message
        circles = [e for e in sketch.entities if e.kind == "circle"]  # round cut-outs
        outer = _non_circle_profiles(sketch)  # outlines from rectangles and lines
        if not outer:  # none
            return self._sm_fail("Base flange", ftr.FeatureError("The sketch has no closed outline (rectangle or loop of lines). Circles alone become holes, not the plate."))  # message
        profile = max(outer, key=lambda p: abs(smt.polygon_area(p)))  # biggest outline is the plate
        holes = [(c.a, c.b, 2 * c.c) for c in circles]  # holes
        try:  # build the record
            new = smt.SheetMetal.new(profile, thickness, material, k_factor, None, holes)  # checks
        except ftr.FeatureError as exc:  # refused
            return self._sm_fail("Base flange", exc)  # message
        return self._sm_commit(new, f"base flange {thickness:g} mm {material}")  # build and show

    def _sm_pick_edge(self):  # (side, u0, u1) from the straight plate edge clicked in the 3D view; None (with a message) when nothing usable is picked
        sel = [p for p in self.view.selection if p.key == "sheetmetal" and p.kind == "edge"]  # clicked edges of the sheet metal body
        topo = self._topos.get("sheetmetal")  # numbering of what is drawn
        if len(sel) != 1 or topo is None:  # need exactly one
            self.ctx.report("Warning", "Sheet metal: click one straight edge of the base plate in the 3D view first (or choose front, back, left, right or edge N).", "cad")  # explain
            return None  # stop
        try:  # match it to the outline
            return smt.edge_from_pick(self.sheetmetal, topo.edges[sel[0].index])  # edge N and range
        except ftr.FeatureError as exc:  # curved, vertical or not on the plate
            self._sm_fail("Picked edge", exc)  # message
            return None  # stop

    def sm_edge_flange(self) -> bool:  # ribbon Sheet metal > Edge flange
        if not self._sm_need_part("Edge flange"):  # base first
            return False  # stop
        values = self._ask_sm("edge")  # dialog
        return bool(values) and self.add_sm_flange(values["side"], values["length"], values["angle"], values["radius"], values["direction"], u0=values.get("u0") or None, u1=values.get("u1") or None, parent=int(values.get("parent") or 0))  # add

    def _sm_auto_relief(self, new: smt.SheetMetal) -> None:  # flanges that meet need a relief: propose and set one (and say so) when none is set
        if new.relief > 0:  # already chosen
            return  # keep
        try:  # does anything meet?
            smt._plan(new)  # raises when flanges meet without relief
        except ftr.FeatureError as exc:  # check the reason
            if "corner relief" in str(exc) and "proposed" in str(exc):  # that one
                new.relief = smt.propose_relief(new)  # the material table value
                self.ctx.report("Warning", f"Sheet metal: flanges meet, so a corner relief of {new.relief:g} mm was proposed for {new.material} at {new.thickness:g} mm (change it with Corner relief).", "cad")  # say so

    def _sm_resolve_side(self, side: str, u0, u1):  # "picked" becomes edge N with the picked range; None when nothing usable is picked
        if side != "picked":  # a rule
            return side, u0, u1  # unchanged
        got = self._sm_pick_edge()  # the click
        if got is None:  # nothing
            return None  # stop
        return got[0], (u0 if u0 is not None else got[1]), (u1 if u1 is not None else got[2])  # typed range wins

    def _sm_add_flange_record(self, new: smt.SheetMetal, flange: smt.Flange) -> None:  # replace a flange with the same place (edge, range, parent), else append
        same = [i for i, f in enumerate(new.flanges) if (f.side, f.u0, f.u1, f.parent) == (flange.side, flange.u0, flange.u1, flange.parent)]  # same place
        if same:  # replace it
            new.flanges[same[0]] = flange  # keep the numbering
        else:  # several flanges on one edge are allowed
            new.flanges.append(flange)  # add

    def add_sm_flange(self, side: str, length: float, angle: float = 90.0, radius: float | None = None, direction: str = "up", hem: bool = False, u0: float | None = None, u1: float | None = None, parent: int = 0, holes=(), slots=()) -> bool:  # edge flange or hem; side may be "picked"; parent > 0 continues that flange
        if not self._sm_need_part("Hem" if hem else "Edge flange"):  # base first
            return False  # stop
        got = self._sm_resolve_side(side, u0, u1)  # picked edge
        if got is None:  # nothing
            return False  # stop
        side, u0, u1 = got  # resolved
        new = smt.SheetMetal.from_dict(self.sheetmetal.to_dict())  # copy, so a refused flange leaves the part alone
        r = radius if radius else max(new.min_radius, new.thickness)  # default radius
        if parent:  # a flange on a flange has no plate edge
            side = f"flange {int(parent)}"  # label
        self._sm_add_flange_record(new, smt.Flange(side, float(length), float(angle), float(r), direction, hem, u0, u1, int(parent), holes=[tuple(h) for h in holes], slots=[tuple(s_) for s_ in slots]))  # add
        self._sm_auto_relief(new)  # relief where flanges meet
        return self._sm_commit(new, f"{'hem' if hem else 'edge flange'} on {side}")  # build

    def sm_hem(self) -> bool:  # ribbon Sheet metal > Hem
        if not self._sm_need_part("Hem"):  # base first
            return False  # stop
        values = self._ask_sm("hem")  # dialog
        return bool(values) and self.add_sm_flange(values["side"], values["length"], 180.0, values["radius"], values["direction"], hem=True)  # add

    def sm_jog(self) -> bool:  # ribbon Sheet metal > Jog
        if not self._sm_need_part("Jog"):  # base first
            return False  # stop
        values = self._ask_sm("jog")  # dialog
        return bool(values) and self.add_sm_jog(values["side"], values["height"], values["angle"], values["radius"], values["length"], values["lead"], values["direction"], values.get("u0") or None, values.get("u1") or None)  # add

    def add_sm_jog(self, side: str, height: float, angle: float = 45.0, radius: float | None = None, length: float = 20.0, lead: float = 0.0, direction: str = "up", u0: float | None = None, u1: float | None = None) -> bool:  # jog: two opposite bends offset a flange by a height
        if not self._sm_need_part("Jog"):  # base first
            return False  # stop
        got = self._sm_resolve_side(side, u0, u1)  # picked edge
        if got is None:  # nothing
            return False  # stop
        side, u0, u1 = got  # resolved
        new = smt.SheetMetal.from_dict(self.sheetmetal.to_dict())  # copy
        r = radius if radius else max(new.min_radius, new.thickness)  # default radius
        self._sm_add_flange_record(new, smt.Flange(side, float(length), float(angle), float(r), direction, False, u0, u1, 0, "jog", float(height), float(lead)))  # add
        self._sm_auto_relief(new)  # relief where flanges meet
        return self._sm_commit(new, f"jog {height:g} mm on {side}")  # build

    def sm_sketched_bend(self) -> bool:  # ribbon Sheet metal > Sketched bend
        if not self._sm_need_part("Sketched bend"):  # base first
            return False  # stop
        values = self._ask_sm("sketched")  # dialog
        return bool(values) and self.add_sm_sketched_bend(values["sketch"], values["angle"], values["radius"], values["direction"], values["fixed"])  # add

    def add_sm_sketched_bend(self, sketch_name: str, angle: float = 90.0, radius: float | None = None, direction: str = "up", fixed: str = "left") -> bool:  # bend the plate along the one straight line of a sketch
        if not self._sm_need_part("Sketched bend"):  # base first
            return False  # stop
        sketch = next((s_ for s_ in self.sketches if s_.name == sketch_name), None)  # find it
        if sketch is None:  # unknown
            return self._sm_fail("Sketched bend", ftr.FeatureError(f"There is no sketch called '{sketch_name}'."))  # message
        lines = _open_lines(sketch)  # lines that are not part of an outline
        if len(lines) != 1:  # need exactly one
            return self._sm_fail("Sketched bend", ftr.FeatureError(f"The sketch needs exactly one straight line that is not part of a closed outline (it has {len(lines)}). Draw the bend line in its own sketch."))  # message
        e = lines[0]  # the line
        new = smt.SheetMetal.from_dict(self.sheetmetal.to_dict())  # copy
        r = radius if radius else max(new.min_radius, new.thickness)  # default radius
        new.sketched = [smt.SketchedBend((e.a, e.b), (e.c, e.d), float(angle), float(r), direction, fixed)]  # replaces an earlier one (one per part)
        return self._sm_commit(new, f"sketched bend {angle:g} deg")  # build

    def sm_flat_check(self) -> dict | None:  # ribbon Sheet metal > Flat check: blank length per bend, total, and flat versus solid volume
        if not self._sm_need_part("Flat check"):  # base first
            return None  # stop
        try:  # compute
            rep = smt.flat_check(self.sheetmetal)  # numbers
        except (ftr.FeatureError, ValueError) as exc:  # refused
            self._sm_fail("Flat check", exc)  # message
            return None  # stop
        self.sm_check = rep  # for tests and the inspector
        self.ctx.log(smt.format_flat_check(rep))  # console
        if not rep["ok"]:  # volumes do not match the theory
            self.ctx.report("Warning", "Sheet metal: flat check: the flat and solid volumes differ by more than the K-factor explains.", "cad")  # say so
        return rep  # numbers

    def sm_corner_relief(self) -> bool:  # ribbon Sheet metal > Corner relief
        if not self._sm_need_part("Corner relief"):  # base first
            return False  # stop
        values = self._ask_sm("relief")  # dialog
        return bool(values) and self.set_sm_relief(values["width"])  # apply

    def set_sm_relief(self, width: float) -> bool:  # corner relief where two flanges meet
        if not self._sm_need_part("Corner relief"):  # base first
            return False  # stop
        if 0 < width < 0.5 * self.sheetmetal.thickness:  # too narrow to cut
            return self._sm_fail("Corner relief", ftr.FeatureError(f"relief {width:g} mm is narrower than half the thickness ({0.5 * self.sheetmetal.thickness:g} mm); use at least that."))  # message
        new = smt.SheetMetal.from_dict(self.sheetmetal.to_dict())  # copy
        new.relief = float(width)  # set
        return self._sm_commit(new, f"corner relief {width:g} mm")  # build

    def sm_flatten(self) -> bool:  # ribbon Sheet metal > Flatten: toggle the flat pattern view and write the DXF
        if not self._sm_need_part("Flatten"):  # base first
            return False  # stop
        try:  # unfold
            fp = smt.flat_pattern(self.sheetmetal)  # flat pattern
            dxf = smt.write_dxf(fp, self.ctx.project.path("cad/flat_pattern.dxf"))  # outline file
            if not self.sm_flat:  # entering the flat view
                cad.occt_write_stl(smt.flat_solid(self.sheetmetal), self.ctx.project.path("cad/sheetmetal_flat.stl"))  # mesh
        except (ftr.FeatureError, ValueError) as exc:  # refused
            return self._sm_fail("Flatten", exc)  # message
        self.sm_flat = not self.sm_flat  # toggle
        self.ctx.log(f"Flat pattern written to {dxf}. {self.sm_summary()}")  # numbers
        self._redraw()  # picture
        return True  # done

    def clear_sheetmetal(self) -> None:  # remove the sheet metal part
        self.sheetmetal, self.sm_shape, self.sm_flat = None, None, False  # forget
        smt.save(self._sm_file(), None)  # delete the file
        self._redraw()  # picture
        self._refresh_tree()  # tree

    # ---- viewport and tree -------------------------------------------------------------------------
    def _draw_sheetmetal(self) -> None:  # called by _redraw: the sheet metal body beside the other bodies
        if self.sm_shape is None:  # none
            return  # nothing
        shift = 0.0  # keep clear of other bodies
        if self.result is not None:  # chassis
            shift += self.params.length / 2 + 40.0  # beside it
        if self.part_shape is not None:  # feature part
            b = ftr.bbox(self.part_shape)  # extent
            shift += (b[3] - b[0]) + 40.0  # beside it
        if not self.sm_flat:  # the bent part: faces and edges can be clicked (the flat pattern is display only)
            try:  # tessellate with pick maps
                pm = self._tessellate_pick("sheetmetal", self.sm_shape)  # mesh
                self.view.add_body(pm.triangles, self.colour_of("sheetmetal", "#B8C4D0"), (shift, 0.0, 0.0), key="sheetmetal", pick=pm)  # pickable body
                return  # drawn
            except Exception:  # fall back to the plain mesh
                self._topos.pop("sheetmetal", None)  # no numbering
        name = "sheetmetal_flat.stl" if self.sm_flat else "sheetmetal.stl"  # which mesh
        path = self.ctx.project.path(f"cad/{name}")  # file
        if not path.exists():  # first draw after loading a project
            try:  # write it
                path.parent.mkdir(parents=True, exist_ok=True)  # folder
                cad.occt_write_stl(smt.flat_solid(self.sheetmetal) if self.sm_flat else self.sm_shape, path)  # mesh
            except (ftr.FeatureError, ValueError, OSError):  # not drawable
                return  # skip
        self.view.add_body(cad.read_stl(path), self.colour_of("sheetmetal", "#B8C4D0"), (shift, 0.0, 0.0))  # light steel colour

    def _add_sheetmetal_rows(self, root) -> None:  # tree rows: base flange, flanges, relief
        sm = getattr(self, "sheetmetal", None)  # part
        if sm is None:  # none
            return  # nothing
        top = QTreeWidgetItem(root, [f"Sheet metal ({sm.thickness:g} mm {sm.material}, K {sm.k_factor:g})"])  # heading
        QTreeWidgetItem(top, [f"Base flange ({len(sm.profile)} edges, {len(sm.holes)} holes)"])  # plate
        for f in sm.flanges:  # each flange
            rng = f" {f.u0 or 0:g} to {f.u1:g} mm" if f.u1 is not None or f.u0 else ""  # edge range
            kind = "Jog" if f.kind == "jog" else ("Hem" if f.hem else "Edge flange")  # label
            extra = f", height {f.height:g}" if f.kind == "jog" else ""  # jog height
            cut = f", {len(f.holes)} holes, {len(f.slots)} slots" if f.holes or f.slots else ""  # cut-outs
            QTreeWidgetItem(top, [f"{kind} {f.side}{rng} ({f.length:g} mm, {f.angle:g}°, R{f.radius:g}, {f.direction}{extra}{cut})"])  # row
        for b in sm.sketched:  # bend lines
            QTreeWidgetItem(top, [f"Sketched bend ({b.angle:g}°, R{b.radius:g}, {b.direction})"])  # row
        if sm.relief:  # relief set
            QTreeWidgetItem(top, [f"Corner relief ({sm.relief:g} mm)"])  # row
        if self.sm_flat:  # flat view
            QTreeWidgetItem(top, ["Flat pattern (shown)"])  # row


def _non_circle_profiles(sketch) -> list:  # closed outlines from rectangles and line loops (circles are holes)
    from ..engines.sketch import _closed_line_loops  # loop finder
    out = []  # polygons
    for e in sketch.entities:  # rectangles
        if e.kind == "rect":  # rectangle
            x0, x1 = sorted((e.a, e.a + e.c))  # x range
            y0, y1 = sorted((e.b, e.b + e.d))  # y range
            out.append([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])  # corners
    out += _closed_line_loops([e for e in sketch.entities if e.kind == "line"])  # line loops
    return out  # polygons


def _open_lines(sketch) -> list:  # straight lines that are not part of a closed outline (bend lines)
    from ..engines.sketch import _closed_line_loops  # loop finder
    lines = [e for e in sketch.entities if e.kind == "line"]  # all lines
    corners = {(round(x, 6), round(y, 6)) for loop in _closed_line_loops(lines) for x, y in loop}  # points of closed outlines
    return [e for e in lines if not ((round(e.a, 6), round(e.b, 6)) in corners and (round(e.c, 6), round(e.d, 6)) in corners)]  # lines with a free end
