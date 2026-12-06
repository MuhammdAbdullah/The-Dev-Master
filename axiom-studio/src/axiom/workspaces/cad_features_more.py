"""Ribbon commands and reference-geometry hookups for the wave-2 part features of Mechanical CAD (hole wizard, threads, fillet and chamfer variants, dome, wrap, thicken, scale, move/copy, split, combine). The dialogs and parameter tables live in cad_features_ui; the geometry lives in engines/features_more and engines/features_bodies."""  # module purpose

from __future__ import annotations  # allow modern type hints

from ..engines import features as ftr  # sketches and the error type


class MoreFeaturesMixin:  # methods added to the CAD workspace
    def _feature_extra(self) -> dict:  # named choice lists that come from the part's reference geometry
        refs = getattr(self, "refs", None)  # axes and points made on the Features tab
        return {"@axis": [a.name for a in refs.axes] if refs else [], "@point": [p.name for p in refs.points] if refs else []}  # names

    def _freeze_refs(self, params: dict) -> bool:  # turn reference-geometry choices of a dialog into numbers stored with the feature; False (with a message) when one is missing
        if params.get("sketch") in ("", "(none)"):  # optional sketch plane not used
            params.pop("sketch", None)  # engine uses the top face then
        if "axis" in params:  # revolve: sketch x or y, or a reference axis
            if params["axis"] in ("x", "y"):  # the sketch's own axes
                params.pop("ref_axis", None)  # none
            else:  # a reference axis by name
                ax = next((a for a in self.refs.axes if a.name == params["axis"]), None)  # find it
                if ax is None:  # gone
                    self.ctx.report("Warning", f"Reference axis '{params['axis']}' not found", "cad")  # explain
                    return False  # stop
                params["ref_axis"] = {"origin": list(ax.origin), "direction": list(ax.direction)}  # world line
        name = params.pop("at_point", "(none)")  # place a hole at a reference point
        if name not in ("(none)", "", None):  # one chosen
            pt = next((q for q in self.refs.points if q.name == name), None)  # find it
            if pt is None:  # gone
                self.ctx.report("Warning", f"Reference point '{name}' not found", "cad")  # explain
                return False  # stop
            plane = None  # frame of the sketch plane when one is used
            if isinstance(params.get("sketch"), str):  # still a name: the sketch is frozen afterwards
                sk = next((s for s in self.sketches if s.name == params["sketch"]), None)  # sketch
                plane = sk.placement() if sk else None  # its plane
            if plane is not None:  # coordinates in that plane
                params["x"], params["y"], _w = plane.to_local(pt.p)  # u, v
            else:  # world x, y (holes on the top face and on picked faces measure x, y from the world origin projected on the face)
                params["x"], params["y"] = pt.p[0], pt.p[1]  # world
        return True  # all found

    def feat_hole_wizard(self) -> bool: return self._start_feature("hole_wizard")  # ribbon: Hole wizard
    def feat_thread(self) -> bool: return self._start_feature("thread")  # ribbon: Helical thread
    def feat_fillet_var(self) -> bool: return self._start_feature("fillet_var")  # ribbon: Variable fillet
    def feat_fillet_face(self) -> bool: return self._start_feature("fillet_face")  # ribbon: Face fillet
    def feat_fillet_full(self) -> bool: return self._start_feature("fillet_full")  # ribbon: Full round fillet
    def feat_chamfer2(self) -> bool: return self._start_feature("chamfer2")  # ribbon: Chamfer with two distances
    def feat_chamfer_da(self) -> bool: return self._start_feature("chamfer_da")  # ribbon: Chamfer with distance and angle
    def feat_dome(self) -> bool: return self._start_feature("dome")  # ribbon: Dome
    def feat_thicken(self) -> bool: return self._start_feature("thicken")  # ribbon: Thicken
    def feat_wrap(self) -> bool: return self._start_feature("wrap")  # ribbon: Wrap
    def feat_scale(self) -> bool: return self._start_feature("scale")  # ribbon: Scale
    def feat_move_body(self) -> bool: return self._start_feature("move_body")  # ribbon: Move/copy body
    def feat_split(self) -> bool: return self._start_feature("split")  # ribbon: Split body
    def feat_combine(self) -> bool: return self._start_feature("combine")  # ribbon: Combine bodies

    @staticmethod
    def _more_label(f) -> str:  # tree row detail of the wave-2 features
        p = f.p  # parameters
        if f.kind == "hole_wizard":  # standard hole
            c = p.get("cosmetic") or {}  # thread record
            return f"{c['designation']} tapped" if c else f"{p.get('size', '')} {p.get('standard', '')}"  # text
        return {"thread": f"{p.get('type', '')} {p.get('size', '')} x {p.get('pitch') or 'ISO'}", "dome": f"{p.get('height', 0):g} mm", "thicken": f"{p.get('thickness', 0):g} mm", "wrap": f"{p.get('mode', '')} {p.get('depth', 0):g} mm",
                "scale": f"x{p.get('factor', 1):g}", "move_body": "copy" if p.get("copy") == "yes" else "move", "split": f"{p.get('plane', '')} = {p.get('at', 0):g}", "combine": f"{p.get('op', '')}"}.get(f.kind, "")  # text per kind
