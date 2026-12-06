"""Mold tools part of the Mechanical CAD workspace: ribbon tab 'Mold tools' (Draft analysis, Parting line, Shut-off surfaces, Parting surface, Tooling split, Scale). Mixed into the CAD workspace; the geometry is in engines/mold.py. Settings are saved in cad/mold.json; the core and cavity are written to cad/mold_core.step and cad/mold_cavity.step."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # settings file

from ..engines import cad  # STL writing and reading
from ..engines import features as ftr  # error type
from ..engines import mold as mld  # mold engine
from .cad_forms import PULL_CHOICES, PULL_VECTORS, FormMixin  # dialogs


STEP_NOTE = "Non-planar parting: type steps as 'axis: position@height; ...' (world axis square to the pull; the flat height above applies before the first step), and/or pick a closed rectangle sketch that gets its own height. Every step becomes a vertical shut-off face."  # help text


def _sketch_polygon(sketch, pull) -> list:  # the first rectangle of a sketch as a polygon in the plan view of the pull
    plane = sketch.placement()  # frame
    for e in sketch.entities:  # each entity
        if e.kind == "rect":  # rectangle
            c = [(e.a, e.b), (e.a + e.c, e.b), (e.a + e.c, e.b + e.d), (e.a, e.b + e.d)]  # corners
            return mld.to_plan(tuple(pull), [plane.to_world(*q) for q in c])  # plan view
    raise ftr.FeatureError(f"sketch '{sketch.name}' has no rectangle to use as a parting region")  # message


class MoldMixin(FormMixin):  # methods added to the CAD workspace
    # ---- state -----------------------------------------------------------------------------
    def _init_mold(self) -> None:  # load the saved settings
        self.mold_cfg: dict = {"pull": [0.0, 0.0, 1.0], "min_draft": 1.0, "height": None, "shrink": 0.0, "material": "", "margin": 20.0}  # defaults
        self.mold_overlay: list[mld.FaceDraft] = []  # last draft analysis, drawn in colour while set
        self.mold_split: mld.ToolingSplit | None = None  # last core and cavity
        try:  # a broken file must not stop the workspace
            path = self.ctx.project.path("cad/mold.json")  # file
            if path.exists():  # saved
                self.mold_cfg.update(json.loads(path.read_text(encoding="utf-8")))  # settings
        except (OSError, ValueError):  # unreadable
            self.ctx.log("Mold settings not loaded.")  # say so

    def _mold_save(self) -> None:  # keep the settings
        path = self.ctx.project.path("cad/mold.json")  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(json.dumps(self.mold_cfg, indent=1), encoding="utf-8")  # write
        self.ctx.project.dirty = True  # unsaved change

    def _mold_need(self, name: str) -> bool:  # every mold tool needs a solid part
        if not self._ocp_ok() or self.part_shape is None:  # nothing
            self.ctx.report("Warning", f"Mold tools: {name}: build a part first (sketch, then Extrude).", "cad")  # explain
            return False  # stop
        return True  # fine

    def _mold_fail(self, name: str, exc: Exception) -> bool:  # message in the Problems tab
        self.ctx.report("Error", f"Mold tools: {name}: {exc}", "cad")  # message
        return False  # refused

    def _ask_pull(self, title: str, extra: list, note: str = "") -> dict | None:  # form with the pull direction first
        cur = tuple(self.mold_cfg["pull"])  # saved direction
        name = next((k for k, v in PULL_VECTORS.items() if tuple(v) == cur), PULL_CHOICES[0])  # its name
        return self._ask_form(title, [("pull", "Pull direction (the way the cavity half moves away)", "choice", name, PULL_CHOICES)] + extra, note)  # dialog

    # ---- draft analysis --------------------------------------------------------------------
    def mold_draft_analysis(self) -> bool:  # ribbon Mold tools > Draft analysis
        if not self._mold_need("Draft analysis"):  # part first
            return False  # stop
        if self.mold_overlay:  # showing: this click clears it
            return self.clear_draft_overlay()  # back to normal
        values = self._ask_pull("Draft analysis", [("min_draft", "Required draft", "deg", self.mold_cfg["min_draft"], ()), ("use_neutral", "Use a neutral (parting) plane to find undercuts", "bool", False, ()), ("neutral", "Neutral plane position along the pull", "mm", 0.0, ())],
                                "Blue faces look along the pull, green against it, yellow have too little draft, red are undercuts, orange change sign inside the face.")  # dialog
        if not values:  # cancelled
            return False  # nothing
        return self.run_draft_analysis(PULL_VECTORS[values["pull"]], values["min_draft"], values["neutral"] if values["use_neutral"] else None) is not None  # run

    def run_draft_analysis(self, pull, min_draft: float = 1.0, neutral: float | None = None):  # analyse the part; logs a number per face and colours the faces; returns the rows or None
        if not self._mold_need("Draft analysis"):  # part first
            return None  # stop
        try:  # analyse
            rows = mld.draft_analysis(self.part_shape, tuple(pull), min_draft, neutral)  # per face
        except ftr.FeatureError as exc:  # refused
            self._mold_fail("Draft analysis", exc)  # message
            return None  # stop
        self.mold_cfg.update({"pull": list(pull), "min_draft": float(min_draft)})  # remember
        self._mold_save()  # keep
        self.ctx.log(f"Draft analysis, pull {tuple(round(v, 3) for v in pull)}, required {min_draft:g} deg:")  # heading
        for r in rows:  # each face
            self.ctx.log(f"  Face {r.index + 1}: {r.area:.1f} mm2, draft {r.phi_min:+.2f} to {r.phi_max:+.2f} deg, {r.status}")  # numbers
        for r in rows:  # hidden faces
            if r.shadow > 0:  # another part of the solid is in the way
                self.ctx.log(f"  Face {r.index + 1} is shadowed along the pull at {r.shadow * 100:.0f} % of its sample points: it cannot be formed by either half (undercut).")  # numbers
        for sl in mld.mixed_split_lines(self.part_shape, tuple(pull)):  # faces that change sign
            where = f"in one plane at {sl.height:.3f} mm along the pull, so Split mixed faces can cut it there" if sl.planar else f"not in one plane ({sl.height_min:.2f} to {sl.height_max:.2f} mm along the pull): a stepped parting surface is needed"  # text
            self.ctx.log(f"  Face {sl.face + 1} changes draft sign: zero-draft curve {sl.length:.1f} mm long, {where}.")  # numbers
        bad = [r for r in rows if r.status in ("insufficient", "undercut", "mixed")]  # needs attention
        if bad:  # advice
            self.ctx.report("Warning", f"Mold tools: {len(bad)} faces need attention (faces {', '.join(str(r.index + 1) for r in bad)}). {mld.LIMITS.split('.')[0]}.", "cad")  # show
        self.mold_overlay = rows  # keep for drawing
        self.hide_body("part")  # the coloured copy replaces the grey part
        self._redraw()  # picture
        return rows  # rows

    def clear_draft_overlay(self) -> bool:  # back to the normal picture
        self.mold_overlay = []  # forget
        self.show_body("part")  # grey part again
        self._redraw()  # picture
        return True  # done

    def _draw_mold(self) -> None:  # called by _redraw: the coloured draft faces and the core and cavity blocks
        shift = (self.params.length / 2 + 40.0) if self.result is not None else 0.0  # same place as the part
        if self.mold_overlay and self.part_shape is not None:  # coloured faces
            topo_mesh = self._tessellate_pick("part", self.part_shape)  # triangles with their face
            by_face = {r.index: r.colour for r in self.mold_overlay}  # face -> colour
            groups: dict[str, list] = {}  # colour -> triangles
            for tri, fi in zip(topo_mesh.triangles, topo_mesh.tri_face):  # each triangle
                groups.setdefault(by_face.get(fi, "#9AA4B1"), []).append(tri)  # sort
            for colour, tris in groups.items():  # one body per colour
                self.view.add_body(tris, colour, (shift, 0.0, 0.0))  # draw
        if self.mold_split is not None:  # core and cavity, drawn apart along the pull so both can be seen
            gap = max(self.mold_split.block_size) * 0.6  # separation
            d = self.mold_cfg["pull"]  # direction
            for name, colour, sign in (("mold_core.stl", "#22A055", -1.0), ("mold_cavity.stl", "#3B82F6", 1.0)):  # both halves
                path = self.ctx.project.path(f"cad/{name}")  # mesh
                if path.exists():  # written
                    self.view.add_body(cad.read_stl(path), colour, (shift + sign * gap * d[0], sign * gap * d[1], sign * gap * d[2]))  # draw

    # ---- parting line, shut-offs, surface --------------------------------------------------
    def mold_parting_line(self) -> bool:  # ribbon Mold tools > Parting line
        if not self._mold_need("Parting line"):  # part first
            return False  # stop
        values = self._ask_pull("Parting line", [("walls", "Walls parallel to the pull belong to the", "choice", "core", ("core", "cavity"))])  # dialog
        return bool(values) and self.find_parting_line(PULL_VECTORS[values["pull"]], values["walls"]) is not None  # run

    def find_parting_line(self, pull, walls_to: str = "core"):  # edges where the part turns from the cavity side to the core side
        if not self._mold_need("Parting line"):  # part first
            return None  # stop
        try:  # find it
            pl = mld.parting_line(self.part_shape, tuple(pull), walls_to)  # edges
        except ftr.FeatureError as exc:  # refused
            self._mold_fail("Parting line", exc)  # message
            return None  # stop
        if not pl.edges:  # nothing
            self.ctx.report("Warning", "Mold tools: Parting line: no edge separates cavity-side faces from core-side faces for this pull direction.", "cad")  # explain
            return pl  # empty
        self.mold_cfg.update({"pull": list(pull), "height": pl.height if pl.planar else None})  # remember the plane
        self._mold_save()  # keep
        shape = f"planar at {pl.height:.3f} mm along the pull" if pl.planar else f"not planar ({pl.height_min:.2f} to {pl.height_max:.2f} mm along the pull; the split and surface tools need a planar line)"  # shape text
        self.ctx.log(f"Parting line: {len(pl.edges)} edges, {pl.length:.2f} mm, {shape}.")  # numbers
        if pl.mixed_faces:  # faces the line crosses
            self.ctx.report("Warning", f"Mold tools: faces {', '.join(str(i + 1) for i in pl.mixed_faces)} change draft sign inside; the parting plane must pass through their equator (Mold tools > Split mixed faces cuts them there).", "cad")  # advice
        return pl  # result

    def mold_shut_off(self) -> bool:  # ribbon Mold tools > Shut-off surfaces
        if not self._mold_need("Shut-off surfaces"):  # part first
            return False  # stop
        values = self._ask_pull("Shut-off surfaces", [])  # dialog
        return bool(values) and self.find_shut_offs(PULL_VECTORS[values["pull"]]) is not None  # run

    def find_shut_offs(self, pull):  # flat patches over the mouths of through holes
        if not self._mold_need("Shut-off surfaces"):  # part first
            return None  # stop
        try:  # find them
            outs = mld.shut_off_surfaces(self.part_shape, tuple(pull))  # patches
        except ftr.FeatureError as exc:  # refused
            self._mold_fail("Shut-off surfaces", exc)  # message
            return None  # stop
        holes = sorted({s.hole for s in outs})  # numbers
        self.ctx.log(f"Shut-off surfaces: {len(holes)} through holes, {len(outs)} patches, {sum(s.area for s in outs):.2f} mm2 in all.")  # numbers
        for s in outs:  # each patch
            self.ctx.log(f"  hole {s.hole}, {s.side} side, at {s.height:.3f} mm, {s.area:.2f} mm2")  # line
        return outs  # list

    def mold_parting_surface(self) -> bool:  # ribbon Mold tools > Parting surface
        if not self._mold_need("Parting surface"):  # part first
            return False  # stop
        values = self._ask_pull("Parting surface", [("height", "Plane position along the pull (the parting line's plane when it is planar)", "mm", self.mold_cfg["height"] or 0.0, ()), ("margin", "Surface extends past the part by", "mm", self.mold_cfg["margin"], ())] + self._step_fields(),
                                STEP_NOTE)  # dialog
        if not values:  # cancelled
            return False  # nothing
        return self.make_parting_surface(PULL_VECTORS[values["pull"]], values["height"], values["margin"], self._regions_from(values, PULL_VECTORS[values["pull"]])) is not None  # run

    def _step_fields(self) -> list:  # form rows for a stepped or sketched parting surface
        sketches = ["(none)"] + [s.name for s in self.sketches]  # sketch choices
        return [("steps", "Stepped: axis and steps, e.g.  x: 30@20; 60@10  (blank = flat)", "text", ""), ("region_sketch", "Sketched region: closed rectangle in sketch", "choice", "(none)", sketches), ("region_height", "Height of the sketched region", "mm", 0.0, ())]  # rows

    def _regions_from(self, values: dict, pull) -> list | None:  # regions typed in the dialog (None = flat parting plane)
        regions: list = []  # result
        text = (values.get("steps") or "").strip()  # steps
        if text:  # stepped
            try:  # parse "x: 30@20; 60@10"
                axis, rest = text.split(":", 1)  # axis and list
                steps = [tuple(float(v) for v in chunk.split("@")) for chunk in rest.split(";") if chunk.strip()]  # (position, height)
                if any(len(st) != 2 for st in steps):  # wrong
                    raise ValueError("each step is position@height")  # message
                regions += mld.stepped_regions(tuple(pull), axis.strip().lower(), [(-1e4, float(values["height"]))] + steps)  # base level, then the steps
            except ValueError as exc:  # bad text
                raise ftr.FeatureError(f"cannot read the steps ({exc}). Use  x: 30@20; 60@10") from exc  # message
        name = values.get("region_sketch", "(none)")  # sketch
        if name and name != "(none)":  # sketched region
            sk = next((s for s in self.sketches if s.name == name), None)  # find
            if sk is None:  # missing
                raise ftr.FeatureError(f"there is no sketch called '{name}'")  # message
            regions.append(mld.PartingRegion(_sketch_polygon(sk, tuple(pull)), float(values["region_height"])))  # region
        return regions or None  # none = flat

    def make_parting_surface(self, pull, height: float, margin: float = 20.0, regions: list | None = None):  # surface with the part's section cut out (flat, or stepped / sketched in regions); written as STEP
        if not self._mold_need("Parting surface"):  # part first
            return None  # stop
        try:  # build
            if regions:  # stepped or sketched
                face, area = mld.stepped_parting_surface(self.part_shape, tuple(pull), height, regions, margin)  # surface
            else:  # flat
                face, area = mld.parting_surface(self.part_shape, tuple(pull), height, margin)  # surface
            out = self.ctx.project.path("cad")  # folder
            out.mkdir(parents=True, exist_ok=True)  # make it
            cad.occt_write_step(face, out / "mold_parting_surface.step")  # file
        except (ftr.FeatureError, ValueError, OSError) as exc:  # refused
            self._mold_fail("Parting surface", exc)  # message
            return None  # stop
        self.mold_cfg.update({"pull": list(pull), "height": float(height), "margin": float(margin)})  # remember
        self._mold_save()  # keep
        self.ctx.log(f"Parting surface at {height:.3f} mm{f' with {len(regions)} stepped or sketched regions' if regions else ''}: {area:.1f} mm2 (block minus the part's section), written to cad/mold_parting_surface.step.")  # numbers
        return area  # area

    # ---- shrinkage and tooling split -------------------------------------------------------
    def mold_scale(self) -> bool:  # ribbon Mold tools > Scale
        if not self._mold_need("Scale"):  # part first
            return False  # stop
        mats = ("(custom)",) + tuple(mld.SHRINKAGE)  # materials
        values = self._ask_form("Scale for shrinkage", [("material", "Resin (typical shrinkage)", "choice", self.mold_cfg["material"] or "(custom)", mats), ("percent", "Shrinkage when custom", "percent", self.mold_cfg["shrink"] * 100, ())],
                                "The tooling split makes the cavity from the part scaled UP by 1 + shrinkage. Typical values only: they depend on the grade, wall thickness and process.")  # dialog
        if not values:  # cancelled
            return False  # nothing
        shrink = mld.SHRINKAGE[values["material"]] if values["material"] in mld.SHRINKAGE else values["percent"] / 100.0  # fraction
        return self.set_mold_shrinkage(shrink, values["material"] if values["material"] in mld.SHRINKAGE else "")  # apply

    def set_mold_shrinkage(self, shrink: float, material: str = "") -> bool:  # remember the shrinkage and write the scaled part
        if not self._mold_need("Scale"):  # part first
            return False  # stop
        try:  # scale a copy
            big = mld.scale_shrinkage(self.part_shape, shrink) if shrink else self.part_shape  # scaled
            v0, v1 = ftr.volume(self.part_shape), ftr.volume(big)  # volumes
            out = self.ctx.project.path("cad")  # folder
            out.mkdir(parents=True, exist_ok=True)  # make it
            cad.occt_write_step(big, out / "part_shrink_scaled.step")  # file
        except (ftr.FeatureError, ValueError, OSError) as exc:  # refused
            return self._mold_fail("Scale", exc)  # message
        self.mold_cfg.update({"shrink": float(shrink), "material": material})  # remember
        self._mold_save()  # keep
        self.ctx.log(f"Shrinkage {shrink * 100:.2f} %{' (' + material + ', typical value)' if material else ''}: cavity part scaled by {1 + shrink:.4f}, volume {v0 / 1000:.2f} -> {v1 / 1000:.2f} cm3, written to cad/part_shrink_scaled.step.")  # numbers
        return True  # done

    def mold_tooling_split(self) -> bool:  # ribbon Mold tools > Tooling split
        if not self._mold_need("Tooling split"):  # part first
            return False  # stop
        values = self._ask_pull("Tooling split", [("height", "Parting plane position along the pull", "mm", self.mold_cfg["height"] or 0.0, ()), ("margin", "Block margin around the part", "mm", self.mold_cfg["margin"], ())] + self._step_fields(),
                                "Core and cavity are plain blocks (no cooling, ejectors, gates or slides). The cavity is cut for the part scaled by the shrinkage set under Scale. " + STEP_NOTE)  # dialog
        if not values:  # cancelled
            return False  # nothing
        return self.make_tooling_split(PULL_VECTORS[values["pull"]], values["height"], values["margin"], regions=self._regions_from(values, PULL_VECTORS[values["pull"]])) is not None  # run

    def make_tooling_split(self, pull, height: float, margin: float = 20.0, shrink: float | None = None, regions: list | None = None):  # core and cavity blocks (flat parting plane, or stepped / sketched regions); checks core + cavity + part = block
        if not self._mold_need("Tooling split"):  # part first
            return None  # stop
        s = self.mold_cfg["shrink"] if shrink is None else shrink  # shrinkage
        try:  # split
            if regions:  # stepped or sketched parting
                sp = mld.stepped_tooling_split(self.part_shape, tuple(pull), height, regions, margin, shrinkage=s)  # blocks
            else:  # flat
                sp = mld.tooling_split(self.part_shape, tuple(pull), height, margin, shrinkage=s)  # blocks
            out = self.ctx.project.path("cad")  # folder
            out.mkdir(parents=True, exist_ok=True)  # make it
            for name, shape in (("core", sp.core), ("cavity", sp.cavity)):  # both halves
                cad.occt_write_step(shape, out / f"mold_{name}.step")  # STEP for the toolmaker
                cad.occt_write_stl(shape, out / f"mold_{name}.stl")  # mesh for the viewport
        except (ftr.FeatureError, ValueError, OSError) as exc:  # refused
            self._mold_fail("Tooling split", exc)  # message
            return None  # stop
        self.mold_cfg.update({"pull": list(pull), "height": float(height), "margin": float(margin)})  # remember
        self._mold_save()  # keep
        self.mold_split = sp  # keep for drawing
        for w in sp.warnings:  # advice
            self.ctx.report("Warning", f"Mold tools: Tooling split: {w}", "cad")  # show
        self.ctx.log(f"Tooling split at {height:.3f} mm: block {sp.block_size[0]:.1f} x {sp.block_size[1]:.1f} x {sp.block_size[2]:.1f} mm = {sp.block_volume / 1000:.2f} cm3; core {sp.core_volume / 1000:.2f} + cavity {sp.cavity_volume / 1000:.2f} + part {sp.part_volume / 1000:.2f} cm3, balance error {sp.balance_error:.2e}. Written to cad/mold_core.step and cad/mold_cavity.step.")  # numbers
        self._redraw()  # picture
        return sp  # result

    # ---- undercuts, slides and mixed faces ---------------------------------------------------
    def mold_undercuts(self) -> bool:  # ribbon Mold tools > Undercuts
        if not self._mold_need("Undercuts"):  # part first
            return False  # stop
        values = self._ask_pull("Undercuts, slides and lifters", [], "Finds the space that has part material above and below it along the pull. Screening only: the slide direction is the first straight or angled direction with a clear way out.")  # dialog
        return bool(values) and self.find_undercuts(PULL_VECTORS[values["pull"]]) is not None  # run

    def find_undercuts(self, pull):  # pockets that need a slide, lifter or insert, with their volumes
        if not self._mold_need("Undercuts"):  # part first
            return None  # stop
        try:  # find them
            regs = mld.undercut_regions(self.part_shape, tuple(pull))  # pockets
        except ftr.FeatureError as exc:  # refused
            self._mold_fail("Undercuts", exc)  # message
            return None  # stop
        if not regs:  # none
            self.ctx.log("Undercuts: none, both mold halves can reach every face along this pull direction.")  # numbers
            return regs  # empty
        self.ctx.log(f"Undercuts: {len(regs)} pockets, {sum(r.volume for r in regs):.1f} mm3 in all.")  # numbers
        for i, r in enumerate(regs, start=1):  # each
            how = f"{r.action} pulled along {tuple(round(c, 2) for c in r.direction)}" if r.direction else "no straight way out: use a hand-loaded insert or redesign the part"  # text
            self.ctx.log(f"  Undercut {i}: {r.volume:.1f} mm3, faces {', '.join(str(f + 1) for f in r.faces)}; {how}.")  # numbers
        self.ctx.report("Warning", f"Mold tools: {len(regs)} undercut pockets ({sum(r.volume for r in regs):.0f} mm3) need slides, lifters or inserts; {mld.LIMITS.split('.')[0]}.", "cad")  # show
        return regs  # list

    def mold_split_mixed(self) -> bool:  # ribbon Mold tools > Split mixed faces
        if not self._mold_need("Split mixed faces"):  # part first
            return False  # stop
        values = self._ask_pull("Split mixed faces", [], "Cuts every face whose draft changes sign along its zero-draft curve, when that curve lies in one plane square to the pull. Saved as a history feature.")  # dialog
        return bool(values) and self.split_mixed_faces(PULL_VECTORS[values["pull"]])  # run

    def split_mixed_faces(self, pull) -> bool:  # history feature: the faces become two, the volume stays
        before = len(mld._faces(self.part_shape))  # faces now
        lines = mld.mixed_split_lines(self.part_shape, tuple(pull))  # curves
        if not lines:  # none
            self.ctx.report("Warning", "Mold tools: Split mixed faces: no face changes draft sign along this pull direction.", "cad")  # explain
            return False  # stop
        if not self.add_direct("split_mixed", {"pull": [float(v) for v in pull]}):  # builds first
            return False  # refused
        after = len(mld._faces(self.part_shape))  # faces now
        self.ctx.log(f"Split mixed faces: {len(lines)} faces cut at their zero-draft curves, {before} -> {after} faces, volume unchanged.")  # numbers
        return True  # done
