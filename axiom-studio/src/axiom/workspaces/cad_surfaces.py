"""Surfaces part of the Mechanical CAD workspace: ribbon tab 'Surfaces' (extruded, revolved, swept, lofted, ruled, planar and boundary surfaces, offset, knit, trim, extend, fill, delete face, thicken) and the Evaluate tools Curvature and Zebra stripes. Mixed into the CAD workspace. Surface bodies are ordinary features of the history (kinds 'surf_*', engines/surfaces.py), so they save, rebuild, suppress and roll back like solids. The analysis colours come from engines/surface_analysis.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

from ..engines import features as ftr  # error type, bounding box
from ..engines import surface_analysis as san  # curvature and zebra
from ..engines import surfaces as srf  # surface engine
from . import cad_features_ui as fui  # feature dialog tables
from .cad_features_ui import Field  # dialog field record

SOURCE = Field("source", "Surface", "choice", "", ("@surface",))  # a surface body made earlier
BODY = Field("source", "Body", "choice", "", ("@body",))  # a surface body or the solid
SKETCH = Field("sketch", "Sketch", "choice", "", ("@sketch",))  # first sketch
Z0 = Field("z0", "Sketch height", "mm", 0.0)  # sketch height

SURFACE_SPECS: dict[str, tuple[str, str, list[Field]]] = {  # kind -> (title, mode, fields)
    "surf_extrude": ("Extruded surface", "", [SKETCH, Field("depth", "Depth", "mm", 10.0, low=0.01), Z0]),  # wall or tube
    "surf_revolve": ("Revolved surface", "", [SKETCH, Field("axis", "Axis", "choice", "y", ("x", "y")), Field("angle", "Angle", "deg", 360.0, low=1.0, high=360.0), Z0]),  # turned
    "surf_sweep": ("Swept surface", "", [Field("sketch", "Profile (sketch; x = sideways, y = up)", "choice", "", ("@sketch",)), Field("sketch_b", "Path (sketch of connected lines)", "choice", "", ("@sketch",)), Z0]),  # along a path
    "surf_loft": ("Lofted surface", "", [Field("sketch", "First profile (sketch)", "choice", "", ("@sketch",)), Field("sketch_b", "Second profile (sketch)", "choice", "", ("@sketch",)), Field("height", "Height between them", "mm", 20.0, low=0.01), Z0, Field("style", "Surface", "choice", "smooth", ("smooth", "ruled"))]),  # through profiles
    "surf_ruled": ("Ruled surface", "", [Field("sketch", "First edge or outline (sketch)", "choice", "", ("@sketch",)), Field("sketch_b", "Second edge or outline (sketch)", "choice", "", ("@sketch",)), Field("height", "Height between them", "mm", 20.0, low=0.01), Z0]),  # straight between
    "surf_planar": ("Planar surface", "", [SKETCH, Z0]),  # flat faces
    "surf_boundary": ("Boundary surface", "", [Field("sketch", "Closed outline (sketch)", "choice", "", ("@sketch",)), Z0, Field("style", "Fit", "choice", "fill", ("fill", "coons")), Field("continuity", "Continuity at the edges", "choice", "G0", ("G0", "G1")), Field("neighbour", "Match tangent to (for G1)", "choice", "(none)", ("@bodyopt",))]),  # patch inside an outline
    "surf_offset": ("Offset surface", "", [SOURCE, Field("distance", "Distance (along the surface normal)", "mm", 2.0, low=-1000.0)]),  # parallel copy
    "surf_knit": ("Knit", "", [Field("sources", "Surfaces (names separated by commas, or (all))", "text", "(all)"), Field("tolerance", "Sewing tolerance", "mm", 0.01, low=0.0001), Field("solid", "Make a solid when closed", "choice", "no", ("no", "yes"))]),  # sew
    "surf_trim": ("Trim surface", "", [SOURCE, Field("by", "Trim with", "choice", "z plane", ("x plane", "y plane", "z plane", "surface"), pick="sface"), Field("at", "Plane position", "mm", 0.0), Field("tool", "Trimming surface (when trimming with a surface)", "choice", "", ("@surface",)), Field("keep", "Keep", "choice", "above", ("above", "below", "largest", "smallest"))]),  # cut (Trim with: "picked" uses the faces clicked in the 3D view as the trimming tool)
    "surf_extend": ("Extend surface", "", [SOURCE, Field("length", "Length", "mm", 5.0, low=0.01), Field("side", "Side", "choice", "all", ("all", "u0", "u1", "v0", "v1"))]),  # longer
    "surf_fill": ("Fill surface", "", [SOURCE, Field("style", "Patch", "choice", "auto", ("auto", "planar")), Field("continuity", "Continuity at the hole edge", "choice", "G0", ("G0", "G1")), Field("tolerance", "Sewing tolerance", "mm", 0.01, low=0.0001)]),  # close holes
    "surf_delete": ("Delete face", "", [BODY, Field("faces_from", "Faces from", "choice", "list", ("list",), pick="sface"), Field("faces", "Faces in the list (numbers like 1,3 or top, bottom, largest, smallest)", "text", "top"), Field("fill", "Fill the hole", "choice", "yes", ("yes", "no")), Field("continuity", "Continuity of the fill", "choice", "G0", ("G0", "G1"))]),  # remove faces
    "surf_thicken": ("Thicken", "", [BODY, Field("thickness", "Thickness", "mm", 2.0, low=0.01), Field("side", "Direction", "choice", "outward", ("outward", "inward", "symmetric"))]),  # to solid
}
fui.SPECS.update(SURFACE_SPECS)  # the shared feature dialog knows them
SURFACE_NAMES = {k: v[0] for k, v in SURFACE_SPECS.items()}  # names in the feature tree
NEEDS_SKETCH = {k for k, v in SURFACE_SPECS.items() if v[2][0].choices == ("@sketch",)}  # tools that start from a sketch
NEEDS_TWO_SKETCHES = {"surf_sweep", "surf_loft", "surf_ruled"}  # tools that need a second sketch
NEEDS_SURFACE = {"surf_offset", "surf_trim", "surf_extend", "surf_fill"}  # tools that need a surface body
HELP = "Surfaces have no thickness and no volume; Knit them into a closed shell and make a solid, or Thicken them. "  # status note


def surface_label(ft) -> str:  # key number of a surface feature for the tree
    return srf.label(ft) if ft.kind.startswith("surf_") else ""  # text


class SurfacesMixin:  # methods added to the CAD workspace
    # ---- state -----------------------------------------------------------------------------
    def _init_surfaces(self) -> None:  # nothing saved apart from the features themselves
        self.analysis_mode = "off"  # off, mean, gaussian, max, min or zebra
        self.analysis_scale = 0.0  # curvature at the ends of the colour scale, 1/mm (last drawing)
        self._hint_default = "Drag to orbit · wheel to zoom · F to fit"  # the viewport help line
        self.comb_on = False  # curvature comb drawn on the edges
        self.comb_scale = 0.0  # comb scale in mm per (1/mm): 0 = automatic (longest tooth 12 % of the part)
        self.draft_pull = (0.0, 0.0, 1.0)  # pull direction of the draft analysis
        self.draft_required = 1.0  # draft angle every wall should reach, degrees
        self._legend_shown = False  # the viewport help line currently holds an analysis legend
        self._surface_names: dict[str, str] = {}  # view key ("surface 1") -> name of that surface body, so a clicked face knows its body

    def surface_choices(self, upto: int | None = None) -> dict:  # named choice lists for the feature dialog: surface bodies that exist before feature number 'upto'
        names = srf.body_names(self.features, upto)  # bodies
        return {"@surface": names, "@body": names + [srf.SOLID], "@bodyopt": ["(none)"] + names + [srf.SOLID]}  # lists

    # ---- ribbon tools ----------------------------------------------------------------------
    def _start_surface(self, tool: str) -> bool:  # ask for the numbers, then add the feature
        title = SURFACE_NAMES[tool]  # name
        if not self._ocp_ok():  # kernel missing
            self.ctx.report("Warning", "Surface tools need the OpenCASCADE kernel (pip install cadquery-ocp); the installer includes it.", "cad")  # explain
            return False  # stop
        if tool in NEEDS_SKETCH and not self.sketches:  # needs a sketch
            self.ctx.report("Warning", f"{title}: draw a sketch first (Sketch tab). Lines, arcs and splines may stay open; circles, rectangles and closed outlines make closed surfaces.", "cad")  # explain
            return False  # stop
        if tool in NEEDS_TWO_SKETCHES and len(self.sketches) < 2:  # needs two
            self.ctx.report("Warning", f"{title}: draw two sketches first.", "cad")  # explain
            return False  # stop
        if tool in NEEDS_SURFACE and not srf.body_names(self.features):  # needs a surface
            self.ctx.report("Warning", f"{title}: make a surface first (for example Extruded surface).", "cad")  # explain
            return False  # stop
        if tool == "surf_knit" and not srf.body_names(self.features):  # nothing to sew
            self.ctx.report("Warning", "Knit: make surfaces first (for example Extruded surface and Planar surface).", "cad")  # explain
            return False  # stop
        if tool in ("surf_thicken", "surf_delete") and not (srf.body_names(self.features) or self.part_shape is not None):  # needs a body
            self.ctx.report("Warning", f"{title}: make a surface or a solid first.", "cad")  # explain
            return False  # stop
        values = self._ask_params(tool)  # dialog (tests replace this)
        return bool(values) and self.add_feature(tool, values)  # add it

    def surf_extrude(self) -> bool: return self._start_surface("surf_extrude")  # ribbon: Extruded surface
    def surf_revolve(self) -> bool: return self._start_surface("surf_revolve")  # ribbon: Revolved surface
    def surf_sweep(self) -> bool: return self._start_surface("surf_sweep")  # ribbon: Swept surface
    def surf_loft(self) -> bool: return self._start_surface("surf_loft")  # ribbon: Lofted surface
    def surf_ruled(self) -> bool: return self._start_surface("surf_ruled")  # ribbon: Ruled surface
    def surf_planar(self) -> bool: return self._start_surface("surf_planar")  # ribbon: Planar surface
    def surf_boundary(self) -> bool: return self._start_surface("surf_boundary")  # ribbon: Boundary surface
    def surf_offset(self) -> bool: return self._start_surface("surf_offset")  # ribbon: Offset surface
    def surf_knit(self) -> bool: return self._start_surface("surf_knit")  # ribbon: Knit
    def surf_trim(self) -> bool: return self._start_surface("surf_trim")  # ribbon: Trim surface
    def surf_extend(self) -> bool: return self._start_surface("surf_extend")  # ribbon: Extend surface
    def surf_fill(self) -> bool: return self._start_surface("surf_fill")  # ribbon: Fill surface
    def surf_delete(self) -> bool: return self._start_surface("surf_delete")  # ribbon: Delete face
    def surf_thicken(self) -> bool: return self._start_surface("surf_thicken")  # ribbon: Thicken

    def direct_delete_face(self) -> bool:  # ribbon Direct editing > Delete face: the working Surfaces > Delete face (a direct-editing module of its own is planned: this does not change that module's other tools)
        self.ctx.log("Direct editing > Delete face runs the Surfaces Delete face feature: it is recorded in the feature history (so it can be edited, suppressed and rebuilt), not applied to the solid in place. Select faces first to use them.")  # honest note
        return self._start_surface("surf_delete")  # same operation

    # ---- numbers about the surface bodies ---------------------------------------------------------
    def surface_note(self) -> str:  # text for the part label: bodies, areas and knit reports
        if self.part_shape is None:  # nothing built
            return ""  # empty
        solids, surfaces = srf.split_bodies(self.part_shape)  # bodies
        if not surfaces:  # no surface bodies
            return ""  # empty
        lines = [f" Surface bodies: {len(surfaces)}, total area {sum(srf.area(s) for s in surfaces):.1f} mm² (no volume until knitted to a solid or thickened)."]  # summary
        lines += [" " + r["text"] for r in srf.REPORTS.values() if r.get("text", "").startswith("Knit")]  # gap reports
        return "".join(lines)  # text

    # ---- analysis (curvature, zebra) -------------------------------------------------------------
    def curvature_tool(self) -> bool:  # ribbon Evaluate > Curvature: choose what to colour
        from PySide6.QtWidgets import QInputDialog  # chooser
        labels = {"Off": "off", "Mean curvature": "mean", "Gaussian curvature": "gaussian", "Largest principal curvature": "max", "Smallest principal curvature": "min"}  # choices
        text, ok = QInputDialog.getItem(self, "Curvature display", "Colour the model by", list(labels), 1, False)  # ask
        return bool(ok) and self.set_analysis(labels[text])  # apply

    def draft_tool(self) -> bool:  # ribbon Mold tools > Draft analysis: walls under the required draft turn red, the side facing the pull (z) green, the other blue
        return self.set_analysis("off" if self.analysis_mode == "draft" else "draft")  # toggle

    def comb_tool(self) -> bool:  # ribbon Evaluate > Curvature comb: switch the comb on or off
        return self.set_comb(not self.comb_on)  # toggle

    def set_comb(self, on: bool, scale: float = 0.0) -> bool:  # curvature comb on every edge of the part (teeth point away from the centre of curvature, length = scale x curvature)
        if on and self.part_shape is None:  # nothing to draw on
            self.ctx.report("Warning", "Curvature comb: build a part or a surface first.", "cad")  # explain
            return False  # refused
        self.comb_on, self.comb_scale = on, scale  # remember
        self._redraw()  # show it
        return True  # done

    def zebra_tool(self) -> bool:  # ribbon Evaluate > Zebra stripes: switch on or off
        return self.set_analysis("off" if self.analysis_mode == "zebra" else "zebra")  # toggle

    def set_analysis(self, mode: str) -> bool:  # curvature or zebra colouring of the displayed part ('off' returns to normal)
        if mode not in san.MODES:  # unknown
            self.ctx.report("Error", f"CAD: analysis mode must be one of {', '.join(san.MODES)}", "cad")  # explain
            return False  # refused
        if mode != "off" and self.part_shape is None:  # nothing to analyse
            self.ctx.report("Warning", "Curvature: build a part or a surface first.", "cad")  # explain
            return False  # refused
        self.analysis_mode = mode  # remember
        self._redraw()  # show it
        return True  # done

    def _draw_comb(self, offset) -> None:  # curvature comb of all edges as overlay lines (teeth grey-blue, envelope orange)
        self.view.overlay_lines = []  # start clean
        if not self.comb_on or self.part_shape is None:  # off
            return  # nothing
        try:  # failures just mean no comb
            scale = self.comb_scale or san.comb_scale_for(self.part_shape)  # automatic scale
            for c in san.curvature_comb(self.part_shape, scale):  # each edge
                self.view.overlay_lines.append(([tuple(p[i] + offset[i] for i in range(3)) for p in c["envelope"]], "#F5A524"))  # envelope through the tooth tips
                for p, tip in c["teeth"]:  # teeth
                    if p != tip:  # curved here
                        self.view.overlay_lines.append(([tuple(p[i] + offset[i] for i in range(3)), tuple(tip[i] + offset[i] for i in range(3))], "#7FA6D6"))  # tooth
            self.comb_scale_used = scale  # for tests and the status line
        except ftr.FeatureError as exc:  # explain
            self.ctx.report("Warning", f"Curvature comb: {exc}", "cad")  # explain

    def _analysis_hint(self, mode: str, scale: float) -> str:  # legend text for the viewport
        if mode == "draft":  # walls against the pull direction
            return f"Draft analysis, pull along z: red = wall within {self.draft_required:g} degrees of the pull (needs draft), green faces the pull, blue faces away. Not aware of the parting line."  # legend
        if mode == "zebra":  # stripes
            return "Zebra stripes: smooth joins give continuous stripes; a kink shows as a break. Direction test, not a lit reflection."  # legend
        name = {"mean": "Mean", "gaussian": "Gaussian", "max": "Largest principal", "min": "Smallest principal"}[mode]  # name
        unit = "1/mm²" if mode == "gaussian" else "1/mm"  # unit
        return f"{name} curvature: blue {-scale:.3g} to red {scale:.3g} {unit} (green = flat); convex positive. Magenta = true singularity (no finite limit), grey = no value."  # legend

    def _draw_surface_part(self, shift: float) -> bool:  # draw the feature part when it has surface bodies or an analysis is on; False = the caller draws the plain solid
        if self._legend_shown and (self.part_shape is None or self.analysis_mode == "off"):  # the legend no longer applies
            self.view.hint, self._legend_shown = self._hint_default, False  # normal help line
        if self.part_shape is None:  # nothing
            return False  # plain
        solids, surfaces = srf.split_bodies(self.part_shape)  # bodies
        if not surfaces and self.analysis_mode == "off" and not self.comb_on:  # an ordinary solid part
            return False  # plain
        offset = (shift, 0.0, 0.0)  # beside the chassis
        names = srf.body_names(self._effective())  # body names in drawing order
        self._surface_names = {f"surface {i}": n for i, n in enumerate(names, start=1)} if len(names) == len(surfaces) else {}  # keys to names (empty when they do not line up: clicked faces are then refused)
        if self.analysis_mode != "off":  # colour by curvature or stripes
            try:  # failures show as a normal drawing
                fields = san.curvature_field(self.part_shape)  # exact values at the mesh vertices
                tris, cols, scale = san.colour_triangles(fields, self.analysis_mode, direction=self.draft_pull if self.analysis_mode == "draft" else (0.0, 0.0, 1.0), required_draft=self.draft_required)  # colours
            except ftr.FeatureError as exc:  # nothing to analyse
                self.ctx.report("Warning", f"Curvature: {exc}", "cad")  # explain
                self.analysis_mode = "off"  # give up
            else:  # drawn
                self.analysis_scale = scale  # remember
                self.view.add_body(tris, "#9AA4B1", offset, key="analysis", tri_colours=cols)  # unlit colours
                self.view.hint, self._legend_shown = self._analysis_hint(self.analysis_mode, scale), True  # legend
                self.view.legend = san.legend(self.analysis_mode, scale, self.draft_required)  # colour swatches
                self._draw_comb(offset)  # comb on top
                return True  # done
        self.view.hint, self._legend_shown = self._hint_default, False  # normal help
        if solids:  # the solid part, pickable as before
            pm = self._tessellate_pick("part", solids[0] if len(solids) == 1 else srf._compound(solids))  # mesh with pick maps
            self.view.add_body(pm.triangles, self.colour_of("part", "#9AA4B1"), offset, key="part", pick=pm)  # grey body
        else:  # no solid: drop stale picks
            self._forget_body("part")  # forget
        self._draw_comb(offset)  # comb over the plain drawing
        for i, body in enumerate(surfaces, start=1):  # each surface body: translucent, edges come from the view's edge lines (open boundaries too)
            key = f"surface {i}"  # name for hide and pick
            pm = self._tessellate_pick(key, body)  # mesh with pick maps
            self.view.add_body(pm.triangles, "#4F9DDE", offset, key=key, pick=pm, alpha=150)  # blue, see-through
        return True  # drawn
