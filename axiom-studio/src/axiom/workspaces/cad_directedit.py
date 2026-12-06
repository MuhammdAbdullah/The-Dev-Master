"""Direct editing part of the Mechanical CAD workspace: ribbon tab 'Direct editing' (Move face, Offset face, Delete face, Replace face, Split, Combine). Mixed into the CAD workspace; the geometry is in engines/direct_edit.py. Move, offset, delete, replace and split are stored as 'direct' features in the history (faces are stored as pick descriptors, so they rebuild); Delete boss and Combine are history features too: Delete boss finds the connected faces of the boss from one picked face, and Combine stores a copy of the second body inside the feature, so the whole history rebuilds."""  # module purpose

from __future__ import annotations  # allow modern type hints

from ..engines import cad  # STL writing and reading
from ..engines import direct_edit as ded  # direct edit engine
from ..engines import features as ftr  # history and errors
from .cad_forms import FormMixin  # dialogs

NAMES = {"move_face": "Move face", "offset_face": "Offset face", "delete_face": "Delete face", "delete_boss": "Delete boss", "replace_face": "Replace face", "split": "Split", "combine": "Combine", "split_mixed": "Split mixed faces"}  # feature name base per operation


class DirectEditMixin(FormMixin):  # methods added to the CAD workspace
    def _init_direct(self) -> None:  # state of the Combine body
        self.combined_shape = None  # result of the last Combine
        path = self.ctx.project.path("cad/combined.step")  # saved result
        if path.exists() and self._ocp_ok():  # reload it
            try:  # a broken file must not stop the workspace
                self.combined_shape = cad.occt_read_step(path)  # shape
            except Exception:  # unreadable
                self.combined_shape = None  # drop it

    def _de_need(self, name: str, faces: int | None = None) -> bool:  # a part, and the right number of picked faces
        if not self._ocp_ok() or not self.features or self.part_shape is None:  # no body
            self.ctx.report("Warning", f"Direct editing: {name}: build a part first (sketch, then Extrude).", "cad")  # explain
            return False  # stop
        if faces is not None and len(self.picked_descriptors("face")) < faces:  # not enough picks
            self.ctx.report("Warning", f"Direct editing: {name}: click {'a face' if faces == 1 else f'{faces} faces'} on the part in the 3D view first (Ctrl+click for several).", "cad")  # explain
            return False  # stop
        return True  # fine

    def _de_name(self, op: str) -> str:  # "Move face 1", "Move face 2", ...
        used = {f.name for f in self.features}  # taken
        n = 1  # counter
        while f"{NAMES[op]} {n}" in used:  # taken
            n += 1  # next
        return f"{NAMES[op]} {n}"  # free

    def add_direct(self, op: str, params: dict) -> bool:  # append a direct edit to the history and rebuild; refused (history unchanged) when it does not build
        if not self._de_need(NAMES.get(op, op)):  # needs a part
            return False  # stop
        if self.rollback is not None:  # new features go at the end
            self.ctx.report("Warning", "Roll forward first (right-click a feature, Roll forward): new features are added at the end of the history.", "cad")  # explain
            return False  # stop
        feature = ftr.Feature("direct", self._de_name(op), {**params, "op": op})  # new step
        self._sync_sketches()  # other features see current sketches
        before = ftr.volume(self.part_shape)  # volume before
        try:  # build before keeping it
            shape = ftr.build(self.features + [feature])  # whole history
        except ftr.FeatureError as exc:  # does not build
            self.ctx.report("Error", f"CAD: {exc}", "cad")  # Problems tab
            return False  # history unchanged
        self.features.append(feature)  # keep it
        self.part_shape = shape  # result
        self._after_part_change(feature.name)  # save and redraw
        self.ctx.log(f"{feature.name}: volume {before / 1000:.3f} -> {ftr.volume(shape) / 1000:.3f} cm3 (change {(ftr.volume(shape) - before) / 1000:+.3f} cm3). {ded.LIMITS.split('. ')[0]}.")  # numbers
        return True  # done

    def _de_picks(self) -> list[dict]:  # picked faces as descriptors
        return self.picked_descriptors("face")  # descriptors

    # ---- ribbon actions ----------------------------------------------------------------------
    def de_move_face(self) -> bool:  # ribbon Direct editing > Move face
        if not self._de_need("Move face", 1):  # one flat face
            return False  # stop
        values = self._ask_form("Move face", [("distance", "Distance along the face normal (negative = into the part)", "mm", 1.0, ()), ("conflict", "If it runs into another feature", "choice", "refuse", ("refuse", "merge"))], ded.LIMITS + " 'merge' = offset and merge: add or remove the swept material instead.")  # dialog
        return bool(values) and self.add_direct("move_face", {"picked": self._de_picks()[:1], "distance": values["distance"], "merge": values.get("conflict") == "merge"})  # add

    def de_offset_face(self) -> bool:  # ribbon Direct editing > Offset face
        if not self._de_need("Offset face", 1):  # one face
            return False  # stop
        values = self._ask_form("Offset face", [("distance", "Offset along the outward normal (a hole shrinks when positive)", "mm", 1.0, ()), ("conflict", "If it runs into another feature", "choice", "refuse", ("refuse", "merge"))], ded.LIMITS + " 'merge' = offset and merge: add or remove the swept material instead.")  # dialog
        return bool(values) and self.add_direct("offset_face", {"picked": self._de_picks()[:1], "distance": values["distance"], "merge": values.get("conflict") == "merge"})  # add

    def de_delete_face(self) -> bool:  # ribbon Direct editing > Delete face
        if not self._de_need("Delete face", 1):  # faces
            return False  # stop
        return self.add_direct("delete_face", {"picked": self._de_picks()})  # add

    def de_delete_boss(self) -> bool:  # ribbon Direct editing > Delete boss
        if not self._de_need("Delete boss", 1):  # one face of the boss
            return False  # stop
        return self.add_direct("delete_boss", {"picked": self._de_picks()[:1]})  # the connected faces are found when the feature is built

    def de_replace_face(self) -> bool:  # ribbon Direct editing > Replace face
        if not self._de_need("Replace face", 2):  # two faces
            return False  # stop
        return self.add_direct("replace_face", {"picked": self._de_picks()[:2]})  # add

    def de_split(self) -> bool:  # ribbon Direct editing > Split
        if not self._de_need("Split"):  # part
            return False  # stop
        x0, y0, z0, x1, y1, z1 = ftr.bbox(self.part_shape)  # extent
        values = self._ask_form("Split body by a plane", [("axis", "Plane square to", "choice", "z", ("x", "y", "z")), ("at", "Position", "mm", round((z0 + z1) / 2, 3), ()), ("keep", "Keep", "choice", "both", ("both", "above", "below"))],
                                "Both keeps the two halves as separate bodies in one feature.")  # dialog
        return bool(values) and self.split_part(values["axis"], values["at"], values["keep"])  # run

    def split_part(self, axis: str, at: float, keep: str = "both") -> bool:  # cut the part by the plane axis = at
        if axis not in ("x", "y", "z"):  # bad
            self.ctx.report("Warning", "Direct editing: Split: the plane must be x, y or z.", "cad")  # explain
            return False  # stop
        i = "xyz".index(axis)  # which axis
        point = [0.0, 0.0, 0.0]  # point on the plane
        point[i] = float(at)  # position
        normal = [0.0, 0.0, 0.0]  # plane normal
        normal[i] = 1.0  # along the axis
        return self.add_direct("split", {"point": point, "normal": normal, "keep": keep})  # add

    def de_combine(self) -> bool:  # ribbon Direct editing > Combine
        if not self._de_need("Combine"):  # needs the part
            return False  # stop
        tools = self._combine_bodies()  # other bodies
        if not tools:  # nothing to combine with
            self.ctx.report("Warning", "Direct editing: Combine: needs a second solid body: a sheet metal part, a weldment or a mold core/cavity.", "cad")  # explain
            return False  # stop
        values = self._ask_form("Combine bodies", [("mode", "Operation", "choice", "union", ("union", "subtract", "intersect")), ("tool", "With", "choice", next(iter(tools)), tuple(tools))], "A copy of the other body is stored in the Combine feature of the history, so it rebuilds with the part; it does not follow later changes to the weldment, sheet metal or mold.")  # dialog
        return bool(values) and self.combine_bodies(values["mode"], values["tool"])  # run

    def _combine_bodies(self) -> dict:  # names of the other solid bodies and their shapes
        out = {}  # name -> shape
        if getattr(self, "sm_shape", None) is not None:  # sheet metal
            out["sheet metal"] = self.sm_shape  # body
        wb = getattr(self, "wd_built", None)  # weldment
        if wb is not None and wb.shape is not None:  # members, caps and gussets as one compound
            out["weldment"] = wb.shape  # body
        sp = getattr(self, "mold_split", None)  # tooling
        if sp is not None:  # core and cavity
            out["mold core"], out["mold cavity"] = sp.core, sp.cavity  # blocks
        return out  # bodies

    def combine_bodies(self, mode: str, tool: str) -> bool:  # part (op) other body, stored as a history feature that rebuilds
        tools = self._combine_bodies()  # other bodies
        if tool not in tools or self.part_shape is None:  # missing
            self.ctx.report("Warning", f"Direct editing: Combine: there is no body called '{tool}'.", "cad")  # explain
            return False  # stop
        try:  # store the tool body in the feature
            text = ded.shape_to_text(tools[tool])  # compressed BREP
        except (ftr.FeatureError, OSError) as exc:  # not storable
            self.ctx.report("Error", f"Direct editing: Combine: {exc}", "cad")  # message
            return False  # stop
        ok = self.add_direct("combine", {"mode": mode, "tool": text, "tool_name": tool})  # history feature (builds first, refused when it fails)
        if ok:  # numbers
            self.ctx.log(f"Combine ({mode}) part with {tool}: a history feature; the {tool} body is stored as a copy of its shape at this moment.")  # say so
        return ok  # done

    def edit_direct_feature(self, index: int) -> bool:  # double-click on a direct feature: change its distance
        f = self.features[index]  # feature
        if f.p.get("op") not in ("move_face", "offset_face"):  # nothing numeric to edit
            self.ctx.log(f"{f.name} has no numbers to edit; delete it and make it again.")  # say so
            return False  # nothing
        values = self._ask_form(NAMES[f.p["op"]], [("distance", "Distance", "mm", f.p.get("distance", 0.0), ())])  # dialog
        if not values:  # cancelled
            return False  # nothing
        old = f.p  # keep for undo
        f.p = {**old, "distance": values["distance"]}  # try
        if not self._rebuild_part():  # does not build
            f.p = old  # put it back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        self._after_part_change(f.name)  # save and redraw
        return True  # done

    def _draw_direct(self) -> None:  # called by _redraw: the combined body beside the part
        if self.combined_shape is None:  # none
            return  # nothing
        path = self.ctx.project.path("cad/combined.stl")  # mesh
        if not path.exists():  # first draw after loading a project
            try:  # write it
                cad.occt_write_stl(self.combined_shape, path)  # mesh
            except Exception:  # not drawable
                return  # skip
        x0, _y0, _z0, x1, _y1, _z1 = ftr.bbox(self.part_shape) if self.part_shape is not None else (0, 0, 0, 0, 0, 0)  # part extent
        self.view.add_body(cad.read_stl(path), self.colour_of("combined", "#C28F4A"), ((x1 - x0) + 40.0, 0.0, 0.0))  # beside the part
