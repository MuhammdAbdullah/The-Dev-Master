"""Picking part of the Mechanical CAD workspace: click faces and edges in the 3D view, use the picks in fillet, chamfer, shell and hole, hide and show bodies, and measure between picks. Mixed into the CAD workspace; geometry lives in engines/picking.py and the hit testing in ui/mesh_view.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # hidden-body file

from ..engines import features as ftr  # shapes and errors
from . import cad_features_ui as fui  # dialogs

HIDDEN_FILE = "cad/hidden.json"  # bodies hidden in the 3D view (display only)


class PickMixin:  # methods added to the CAD workspace
    # ---- setup ---------------------------------------------------------------------------
    def _init_picking_ui(self) -> None:  # connect the viewport and load which bodies were hidden
        self._topos: dict = {}  # body key -> engines.picking.Topology of what is drawn
        self._topo_sig: dict = {}  # body key -> signature of that topology (to keep picks while nothing changed)
        self.hidden_bodies: set[str] = set()  # keys of hidden bodies
        self.last_measurement: list = []  # result of the last measure between picks
        try:  # a missing or damaged file just means nothing is hidden
            self.hidden_bodies = set(json.loads(self.ctx.project.path(HIDDEN_FILE).read_text(encoding="utf-8")).get("hidden", []))  # saved keys
        except (OSError, ValueError, AttributeError):  # no file
            pass  # nothing hidden
        self.view.pick_enabled = True  # hover and click select faces and edges
        self.view.hidden_keys = set(self.hidden_bodies)  # apply
        self.view.selection_changed.connect(self._pick_selection_changed)  # readout
        self.view.hover_changed.connect(self._pick_readout)  # readout

    # ---- bodies with pick data -----------------------------------------------------------
    def _tessellate_pick(self, key: str, shape):  # mesh of a shape with its face/edge maps; picks on this body are dropped when its topology changed
        from ..engines import picking as pk  # picking engine
        mesh = pk.tessellate(shape)  # triangles and polylines
        topo = mesh.topology  # numbering
        sig = (tuple((f.type, round(f.area, 3), tuple(round(v, 3) for v in f.centre)) for f in topo.faces), tuple((e.type, round(e.length, 3), tuple(round(v, 3) for v in e.centre)) for e in topo.edges))  # what the numbering means
        if self._topo_sig.get(key) != sig:  # the body changed: old indices mean something else
            self._topo_sig[key] = sig  # remember
            kept = [p for p in self.view.selection if p.key != key]  # drop picks on it
            if len(kept) != len(self.view.selection) or self.view.hover is not None and self.view.hover.key == key:  # something dropped
                self.view.hover = None  # stale
                self.view.selection = kept  # keep the rest
                self.view.selection_changed.emit()  # tell listeners
        self._topos[key] = topo  # for readouts
        return mesh  # pick mesh

    def _forget_body(self, key: str) -> None:  # a body is no longer drawn
        self._topos.pop(key, None)  # no topology
        self._topo_sig.pop(key, None)  # no signature

    # ---- readout -------------------------------------------------------------------------
    def _describe_pick(self, p) -> str:  # one line for a pick
        topo = self._topos.get(p.key)  # its numbering
        return topo.describe(p.kind, p.index) if topo is not None else f"{p.kind} {p.index + 1}"  # text

    def _pick_selection_changed(self) -> None:  # the picked set changed
        self._pick_readout()  # status bar

    def pick_summary(self) -> str:  # status bar text for the picked set
        sel = self.view.selection  # picks
        if not sel:  # nothing
            return ""  # empty
        if len(sel) == 1:  # one
            return self._describe_pick(sel[0]) + (f" ({sel[0].key})" if sel[0].key != "part" else "")  # full line
        if len(sel) == 2 and sel[0].kind == sel[1].kind == "vertex" and sel[0].point and sel[1].point:  # two corner points: straight distance and its parts
            a, b = sel[0].point, sel[1].point  # coordinates (mm)
            d = ((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5  # straight distance
            return f"2 vertices ({a[0]:.3f}, {a[1]:.3f}, {a[2]:.3f}) and ({b[0]:.3f}, {b[1]:.3f}, {b[2]:.3f}): distance {d:.3f} mm (dx {b[0] - a[0]:.3f}, dy {b[1] - a[1]:.3f}, dz {b[2] - a[2]:.3f})"  # readout
        faces = [self._topos[p.key].faces[p.index] for p in sel if p.kind == "face" and p.key in self._topos]  # face facts
        edges = [self._topos[p.key].edges[p.index] for p in sel if p.kind == "edge" and p.key in self._topos]  # edge facts
        parts = []  # pieces
        if faces:  # some faces
            parts.append(f"{len(faces)} face{'s' if len(faces) > 1 else ''}, total area {sum(f.area for f in faces):.3f} mm²")  # sum
        if edges:  # some edges
            parts.append(f"{len(edges)} edge{'s' if len(edges) > 1 else ''}, total length {sum(e.length for e in edges):.3f} mm")  # sum
        verts = [p for p in sel if p.kind == "vertex"]  # corner points
        if verts:  # some vertices
            parts.append(f"{len(verts)} vertice{'s' if len(verts) > 1 else ''}")  # count
        text = f"{len(sel)} picked: " + "; ".join(parts)  # summary
        if len(sel) == 2:  # a measurement is cheap
            try:  # kernel may refuse
                text += " | " + " ".join(m.text().split(". ")[0] for m in self.measure_picks(log=False))  # distance and angle
            except ftr.FeatureError:  # nothing to measure
                pass  # skip
        return text  # message

    def _pick_readout(self) -> None:  # fill the status bar label
        label = getattr(self, "pick_status", None)  # created with the status bar
        if label is None:  # not built yet
            return  # nothing
        text = self.pick_summary()  # picked
        hov = self.view.hover  # under the mouse
        if hov is not None and hov.ident not in [p.ident for p in self.view.selection]:  # not already picked
            text = (text + "   |   " if text else "") + "Hover: " + self._describe_pick(hov)  # add
        label.setText(text)  # show it

    # ---- using picks in features ---------------------------------------------------------
    def picked_descriptors(self, kind: str) -> list[dict]:  # descriptors of the picked faces or edges of the feature part
        keys = self._feature_pick_keys()  # bodies whose picks mean something to the feature part
        return [self._topos[p.key].descriptor(kind, p.index) for p in self.view.selection if p.key in keys and p.key in self._topos and p.kind == kind]  # stored form

    def _feature_pick_keys(self) -> set[str]:  # the feature part, and any assembly component that is the unmoved feature part (its topology is the part's own, so its picks can be used by features)
        keys = {"part"}  # the part itself
        for c in self.assembly.components:  # each component
            if c.source == "part" and not any(abs(getattr(c, k)) > 1e-9 for k in ("x", "y", "z", "rx", "ry", "rz")):  # the part at its own place
                keys.add(c.name)  # same shape as the part
        return keys  # names

    def pick_counts(self) -> dict:  # how many faces and edges of the part are picked
        return {k: len(self.picked_descriptors(k)) for k in ("face", "edge")}  # counts

    def _attach_picks(self, tool: str, params: dict, old: dict | None = None) -> bool:  # fill params['picked'] when a field chose 'picked'; False (with a message) when there is nothing to use
        for f in fui.SPECS[tool][2]:  # each field
            if not f.pick or params.get(f.key) != "picked":  # not using picks
                continue  # next
            if params.get("picked"):  # the caller supplied descriptors
                return True  # keep them
            if self.section is not None and any(p.key == "part" for p in self.view.selection):  # picks on a cut solid are not on the part
                self.ctx.report("Warning", f"{fui.SPECS[tool][0]}: the picks are on the section view's cut solid. Clear the section (right-click, Clear section) and pick again.", "cad")  # explain
                return False  # stop
            descs = self.picked_descriptors(f.pick)  # what is selected now
            if not descs and old and old.get("picked"):  # editing: keep what is stored
                descs = old["picked"]  # unchanged picks
            if not descs:  # nothing to use
                self.ctx.report("Warning", f"{fui.SPECS[tool][0]}: no {f.pick}s are selected. Click {f.pick}s on the part in the 3D view first (Ctrl+click for several), or choose a rule.", "cad")  # explain
                return False  # stop
            if f.pick == "face" and tool == "hole" and len(descs) != 1:  # one place only
                self.ctx.report("Warning", "Hole: select exactly one flat face to drill into.", "cad")  # explain
                return False  # stop
            params["picked"] = descs  # stored with the feature
        return True  # fine

    # ---- hide and show bodies ------------------------------------------------------------
    def _save_hidden(self) -> None:  # remember which bodies are hidden
        path = self.ctx.project.path(HIDDEN_FILE)  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(json.dumps({"hidden": sorted(self.hidden_bodies)}, indent=2), encoding="utf-8")  # save
        self.view.set_hidden(self.hidden_bodies)  # apply
        self._refresh_tree()  # tree rows say [hidden]
        self._pick_readout()  # picks on hidden bodies are gone

    def hide_body(self, key: str) -> bool:  # hide a body ("part", "chassis" or a component name); it still counts in mass, STEP and mates
        if key not in self.body_keys():  # unknown
            self.ctx.report("Warning", f"Hide: there is no body called '{key}'.", "cad")  # explain
            return False  # stop
        self.hidden_bodies.add(key)  # hide
        self._save_hidden()  # keep it
        return True  # done

    def show_body(self, key: str) -> None:  # show it again
        self.hidden_bodies.discard(key)  # visible
        self._save_hidden()  # keep it

    def show_all_bodies(self) -> None:  # show everything
        self.hidden_bodies.clear()  # nothing hidden
        self._save_hidden()  # keep it

    def body_keys(self) -> list[str]:  # names of the bodies that can be hidden
        return [k for k in self.view.body_keys if k is not None]  # drawn bodies

    # ---- measure between picks -----------------------------------------------------------
    def measure_tool(self) -> object:  # ribbon Evaluate > Measure: two picks when two are selected, otherwise the component distance dialog
        if len(self.view.selection) >= 2:  # picks are ready
            return self.measure_picks()  # measure them
        return self.clearance_tool()  # components

    def measure_picks(self, log: bool = True) -> list:  # distance and (when both are flat faces or straight edges) angle between the first two picks
        from ..engines import picking as pk  # picking engine
        sel = self.view.selection[:2]  # two picks
        if len(sel) < 2:  # not enough
            self.ctx.report("Warning", "Measure: pick two faces or edges first (click one, Ctrl+click the other).", "cad")  # explain
            return []  # nothing
        a, b = sel  # the pair
        ta, tb = self._topos.get(a.key), self._topos.get(b.key)  # numbering
        if ta is None or tb is None:  # not drawn any more
            return []  # nothing
        out = [pk.distance(pk.sub_shape(ta, a.kind, a.index), pk.sub_shape(tb, b.kind, b.index))]  # smallest distance between the shapes
        try:  # angle where it is defined
            if a.kind == b.kind == "face":  # two faces
                out.append(pk.angle_faces(ta, a.index, tb, b.index))  # between normals
            elif a.kind == b.kind == "edge":  # two edges
                out.append(pk.angle_edges(ta, a.index, tb, b.index))  # between directions
        except ftr.FeatureError:  # curved: no angle
            pass  # distance only
        if a.point is not None and b.point is not None:  # where the clicks landed
            out.append(pk.distance_points(a.point, b.point))  # point to point
            out[-1].note = "Between the two click points. " + out[-1].note.split(". ", 1)[-1]  # clearer
        self.last_measurement = out  # for tests
        if log:  # console
            for m in out:  # each
                self.ctx.log(f"Measure {self._describe_pick(a)} to {self._describe_pick(b)}. {m.text()}")  # line
        return out  # results

    # ---- housekeeping and menu -----------------------------------------------------------
    def _prune_picks(self) -> None:  # picks and hover on bodies that are not drawn (or not pickable, like a section) are dropped
        keep = [p for p in self.view.selection if p.key in self._topos]  # still valid
        if len(keep) != len(self.view.selection):  # something went
            self.view.selection = keep  # update
            self.view.selection_changed.emit()  # tell listeners
        if self.view.hover is not None and self.view.hover.key not in self._topos:  # stale hover
            self.view.hover = None  # clear
        self._pick_readout()  # status bar

    def _add_pick_menu_items(self, menu, pos) -> None:  # entries of the right-click menu in the 3D view
        under = self.view.pick_at(pos)  # what was right-clicked
        if under is not None:  # a body
            menu.addAction(f"Hide body '{under.key}'", lambda k=under.key: self.hide_body(k))  # works
        if self.hidden_bodies:  # something is hidden
            menu.addAction("Show all bodies", self.show_all_bodies)  # works
        if self.view.selection:  # picks exist
            menu.addAction("Clear selection", self.view.clear_selection)  # works
        if len(self.view.selection) >= 2:  # two picks
            menu.addAction("Measure picked", self.measure_picks)  # works
        sub = menu.addMenu("Pick")  # what a click selects
        for label, mode in (("Anything (corner, edge, face)", "any"), ("Faces only", "face"), ("Edges only", "edge"), ("Corners (vertices) only", "vertex")):  # filters
            act = sub.addAction(label, lambda m=mode: setattr(self.view, "pick_mode", m))  # set the filter
            act.setCheckable(True)  # shows the current one
            act.setChecked(self.view.pick_mode == mode)  # tick
        box = menu.addAction("Box select (plain drag)")  # rectangle instead of orbit
        box.setCheckable(True)  # on or off
        box.setChecked(self.view.box_mode)  # current
        box.toggled.connect(lambda on: setattr(self.view, "box_mode", bool(on)))  # apply
        menu.addSeparator()  # planned below

    # ---- hole position from a click ----------------------------------------------------
    def hole_click_xy(self) -> tuple[float, float] | None:  # x, y of the last click on the picked flat face, in the frame the Hole feature measures from (see features.face_xy). Uses the line of sight of the click and the exact plane of the face, so it is not limited by the mesh tolerance. None when no flat face is picked.
        from ..engines import picking as pk  # ray and plane maths
        faces = [p for p in self.view.selection if p.kind == "face" and p.key in self._feature_pick_keys() and p.key in self._topos]  # picked faces of the part
        if len(faces) != 1:  # need exactly one
            return None  # nothing to use
        pick = faces[0]  # the face
        info = self._topos[pick.key].faces[pick.index]  # its facts
        if info.normal is None:  # curved
            return None  # holes go on flat faces
        hit = None  # point on the plane
        ray = self.view.last_click_ray  # line of sight of the last click
        if ray is not None:  # exact intersection with the plane of the face
            bi = self.view.body_keys.index(pick.key) if pick.key in self.view.body_keys else None  # body number
            off = self.view.bodies[bi][2] if bi is not None else (0.0, 0.0, 0.0)  # body offset
            origin = (ray[0][0] - off[0], ray[0][1] - off[1], ray[0][2] - off[2])  # ray start in body coordinates
            hit = pk.ray_plane(origin, ray[1], info.centre, info.normal)  # where it meets the plane
        if hit is None and pick.point is not None:  # fall back to the picked mesh point
            hit = pick.point  # on the face (within the display tolerance)
        if hit is None:  # nothing
            return None  # no position
        return ftr.face_xy(info.normal, info.centre, hit)  # x, y on the face

    def mate_selection(self) -> dict | None:  # what the Mate dialog's Use selected button takes from the 3D view: two picks on two different components; two flat faces give a face-to-face mate. None (with a message) when the selection cannot be used
        from ..engines import picking as pk  # numbering
        sel = [p for p in self.view.selection if p.key in {c.name for c in self.assembly.components}]  # picks on components
        if len(sel) < 2 or sel[0].key == sel[1].key:  # need two components
            self.ctx.report("Warning", "Mate: pick something on one component, then Ctrl+click something on another (two flat faces make a face-to-face mate).", "cad")  # explain
            return None  # unusable
        a, b = sel[0], sel[1]  # A stays, B moves
        out = {"a": a.key, "b": b.key}  # components
        if a.kind == b.kind == "face" and a.key in self._asm_local and b.key in self._asm_local:  # two faces
            out["kind"] = "face_to_face"  # mate kind
            for tag, pick in (("face_a", a), ("face_b", b)):  # each
                local = pk.Topology(self._asm_local[pick.key])  # unplaced numbering (same face order as the placed shape)
                out[tag] = local.descriptor("face", pick.index)  # stored form
        return out  # values
