"""Scripting API for the Mechanical CAD workspace.

Everything here calls the same methods the ribbon and dialogs call (`add_feature`, `update_feature`,
`add_component`, ...), so undo, the feature history, version snapshots and rebuild behave exactly as for
manual work. A macro gets one ready object called `cad` (a CadApi); from your own Python code use
`CadApi(workspace_page)`.

    cad.set_units("MMGS")
    s = cad.new_sketch("Top plane")            # returns the sketch name
    cad.add_rect(s, -20, -15, 40, 30)          # x, y, width, height in mm
    cad.extrude(s, 10)                         # Feature "Extrude 1"
    cad.hole(-12, 0, d=4)                      # drilled from the top face
    cad.fillet(2, edges="vertical")
    print(cad.volume())                        # mm^3
    cad.export_step("out.step")

Features and components are named by their tree name ("Extrude 1") or their index. A call that the
workspace refuses (a sketch that is not closed, a fillet that does not build) raises CadApiError with the
reason; the workspace is left unchanged. Use `with cad.group("name"):` to make several calls one undo step.

SANDBOXING: macros are user code that runs in-process with the user's rights. They are not sandboxed.
"""  # module purpose

from __future__ import annotations  # modern hints

import contextlib  # group
from pathlib import Path  # paths

from .engines import cad as cadeng  # STEP and STL writers
from .engines import cad_rules as rules_mod  # design rules
from .engines import configurations as cfgs  # variants
from .engines import drawing_views as dvw  # sheets
from .engines import features as ftr  # shapes
from .engines import manufacturing as mfg  # sheet export
from .engines import sketch as sk  # sketches
from .workspaces import cad_features_ui as fui  # tool field names and defaults


class CadApiError(RuntimeError):  # a call failed; the message says why
    pass


class CadApi:  # the object macros call `cad`
    def __init__(self, page) -> None:  # page: the CAD workspace widget
        self.page = page  # workspace

    # ---- plumbing ---------------------------------------------------------------------
    def _run(self, what: str, fn, *args, **kwargs):  # call a workspace method; refusal becomes CadApiError carrying the Problems text
        ctx = self.page.ctx  # shared state
        messages: list[str] = []  # what the workspace reported
        had = "report" in vars(ctx)  # was report replaced on the instance (tests do that)
        original = ctx.report  # current report
        ctx.report = lambda level, text, ws="": (messages.append(text), original(level, text, ws))[-1]  # collect and forward
        try:  # call it
            result = fn(*args, **kwargs)  # the same path the UI uses
        finally:  # restore report
            if had:  # instance attribute
                ctx.report = original  # put back
            else:  # method of the class
                del ctx.report  # use the class method again
        if result is False:  # refused
            raise CadApiError(f"{what} failed: {messages[-1] if messages else 'see the Problems tab'}")  # explain
        return result  # whatever it returned

    def _index(self, ref) -> int:  # feature index from a name or an index
        feats = self.page.features  # history
        if isinstance(ref, int) and not isinstance(ref, bool):  # index
            if not -len(feats) <= ref < len(feats):  # out of range
                raise CadApiError(f"No feature number {ref} (there are {len(feats)}).")  # explain
            return ref % len(feats)  # normal index
        for i, f in enumerate(feats):  # by name
            if f.name == ref:  # match
                return i  # found
        raise CadApiError(f"No feature called '{ref}'. Features: {', '.join(f.name for f in feats) or 'none'}.")  # explain

    def _sketch(self, name: str):  # sketch object by name
        for s in self.page.sketches:  # each
            if s.name == name:  # match
                return s  # found
        raise CadApiError(f"No sketch called '{name}'. Sketches: {', '.join(s.name for s in self.page.sketches) or 'none'}.")  # explain

    @contextlib.contextmanager  # with-statement helper
    def group(self, name: str = "Macro step"):  # several calls as one undo step
        stack = self.page.ctx.project.undo  # project history
        if stack._macro is not None:  # already grouping (nested)
            yield  # nothing to open
            return  # done
        stack.begin_macro(name)  # open
        try:  # body
            yield  # run the calls
        finally:  # always close
            stack.end_macro()  # one step

    # ---- units and templates --------------------------------------------------------------
    def set_units(self, name: str) -> None:  # MMGS, IPS or CGS: dialogs and labels change, the model does not
        self._run("set_units", self.page.set_units, name)  # same as the status bar menu

    def new_from_template(self, name: str) -> None:  # reset the document to a template (units, material, sheet format, properties)
        self._run("new_from_template", self.page.new_from_template, name)  # same as File > New from template

    # ---- sketches ---------------------------------------------------------------------
    def new_sketch(self, plane: str = "Top plane", name: str | None = None) -> str:  # add an empty sketch on a default or user plane; returns its name
        refs = self.page.refs  # planes
        frame = refs.plane_named(plane)  # plane
        if frame is None:  # unknown
            raise CadApiError(f"No plane called '{plane}'. Planes: {', '.join(refs.plane_names())}.")  # explain
        sketch = sk.Sketch(name=name or f"Sketch {len(self.page.sketches) + 1}")  # new sketch
        sketch.place_on(frame)  # its plane
        if any(s.name == sketch.name for s in self.page.sketches):  # name taken
            raise CadApiError(f"A sketch called '{sketch.name}' exists already.")  # explain
        self.page.sketches.append(sketch)  # keep it
        self.page.sketch_view.sketch = sketch  # the editing path works on the open sketch
        self.page._sketch_changed()  # same call as the sketch canvas
        return sketch.name  # name

    def sketch(self, data: dict) -> str:  # create or replace a sketch from its saved form (what the macro recorder writes)
        new = sk.Sketch.from_dict(data)  # parse
        old = next((s for s in self.page.sketches if s.name == new.name), None)  # same name
        if old is None:  # new one
            self.page.sketches.append(new)  # add
            target = new  # it
        else:  # replace content in place so features keep following it
            old.plane, old.plane_def, old.entities, old.next_id, old.relations = new.plane, new.plane_def, new.entities, new.next_id, new.relations  # copy over
            target = old  # it
        self.page.sketch_view.sketch = target  # the open sketch
        self.page._sketch_changed()  # same call as the canvas
        return target.name  # name

    def _edit(self, sketch: str, add) -> None:  # add something to a sketch, then run the canvas's change call
        s = self._sketch(sketch)  # sketch
        try:  # geometry errors
            add(s)  # edit
        except ValueError as exc:  # for example a zero radius
            raise CadApiError(str(exc)) from exc  # explain
        self.page.sketch_view.sketch = s  # open sketch
        self.page._sketch_changed()  # save, update features, tree

    def add_line(self, sketch: str, x1: float, y1: float, x2: float, y2: float) -> None:  # a line
        self._edit(sketch, lambda s: s.add("line", x1, y1, x2, y2))  # add

    def add_rect(self, sketch: str, x: float, y: float, width: float, height: float) -> None:  # a rectangle by corner and size
        self._edit(sketch, lambda s: s.add("rect", x, y, width, height))  # add

    def add_circle(self, sketch: str, cx: float, cy: float, radius: float) -> None:  # a circle
        if radius <= 0:  # nonsense
            raise CadApiError("The circle radius must be greater than zero.")  # explain
        self._edit(sketch, lambda s: s.add("circle", cx, cy, radius))  # add

    def add_arc(self, sketch: str, cx: float, cy: float, radius: float, start_deg: float, end_deg: float) -> None:  # an arc, anticlockwise
        self._edit(sketch, lambda s: s.add_arc(cx, cy, radius, start_deg, end_deg))  # add

    # ---- part features ----------------------------------------------------------------------
    def add_feature(self, tool: str, values: dict | None = None, **more) -> str:  # any ribbon feature tool with the dialog's values (see axiom.workspaces.cad_features_ui.SPECS); returns the feature name
        if tool not in fui.SPECS:  # unknown
            raise CadApiError(f"Unknown feature tool '{tool}'. Tools: {', '.join(fui.SPECS)}.")  # explain
        vals = {**fui.defaults(tool), **(values or {}), **more}  # defaults, then yours
        unknown = set(vals) - {f.key for f in fui.SPECS[tool][2]}  # typos
        if unknown:  # not a field of this tool
            raise CadApiError(f"'{tool}' has no field(s) {', '.join(sorted(unknown))}. Fields: {', '.join(f.key for f in fui.SPECS[tool][2])}.")  # explain
        self._run(f"Add {tool}", self.page.add_feature, tool, vals)  # same call as the dialog's OK
        return self.page.features[-1].name  # the new feature

    def extrude(self, sketch: str, depth: float, z0: float = 0.0) -> str:  # boss extrude
        return self.add_feature("extrude", {"sketch": sketch, "depth": depth, "z0": z0})  # tool

    def cut(self, sketch: str, depth: float, z0: float = 0.0) -> str:  # extruded cut (z0 is the bottom of the cut)
        return self.add_feature("cut", {"sketch": sketch, "depth": depth, "z0": z0})  # tool

    def revolve(self, sketch: str, axis: str = "y", angle: float = 360.0) -> str:  # revolve about the sketch x or y axis
        return self.add_feature("revolve", {"sketch": sketch, "axis": axis, "angle": angle})  # tool

    def hole(self, x: float, y: float, d: float, depth: float = 0.0, **more) -> str:  # hole from the top face (depth 0 = through)
        return self.add_feature("hole", {"x": x, "y": y, "d": d, "depth": depth}, **more)  # tool

    def fillet(self, size: float, edges: str = "vertical") -> str:  # round edges chosen by rule
        return self.add_feature("fillet", {"size": size, "edges": edges})  # tool

    def chamfer(self, size: float, edges: str = "top") -> str:  # bevel edges chosen by rule
        return self.add_feature("chamfer", {"size": size, "edges": edges})  # tool

    def shell(self, thickness: float, open: str = "top") -> str:  # hollow out the part
        return self.add_feature("shell", {"thickness": thickness, "open": open})  # tool

    def linear_pattern(self, source: str, count: int, dx: float = 0.0, dy: float = 0.0, dz: float = 0.0) -> str:  # repeat a feature along x, y, z
        return self.add_feature("linear_pattern", {"source": source, "count": count, "dx": dx, "dy": dy, "dz": dz})  # tool

    def circular_pattern(self, source: str, count: int, angle: float = 360.0, cx: float = 0.0, cy: float = 0.0) -> str:  # repeat a feature about a vertical axis
        return self.add_feature("circular_pattern", {"source": source, "count": count, "angle": angle, "cx": cx, "cy": cy})  # tool

    def mirror(self, source: str, plane: str = "x", at: float = 0.0) -> str:  # mirror a feature across x, y or z = at
        return self.add_feature("mirror", {"source": source, "plane": plane, "at": at})  # tool

    def update_feature(self, ref, values: dict | None = None, **more) -> None:  # change a feature's numbers (the others stay)
        i = self._index(ref)  # which
        f = self.page.features[i]  # feature
        tool = fui.tool_of(f.kind, f.p)  # its tool
        merged = {**fui.initial_values(tool, f.p), **(values or {}), **more}  # stored values with your changes
        self._run(f"Edit {f.name}", self.page.update_feature, i, merged)  # same as double-click, OK

    def set_suppressed(self, ref, suppressed: bool = True) -> None:  # turn a feature off or on
        self._run("Suppress", self.page.set_suppressed, self._index(ref), bool(suppressed))  # same as the tree menu

    def suppress(self, ref) -> None:  # feature off
        self.set_suppressed(ref, True)  # off

    def unsuppress(self, ref) -> None:  # feature on
        self.set_suppressed(ref, False)  # on

    def delete_feature(self, ref) -> None:  # remove a feature
        self._run("Delete", self.page.delete_feature, self._index(ref))  # same as the tree menu

    def set_rollback(self, ref=None) -> None:  # build only up to a feature; None builds everything
        self.page.set_rollback(None if ref is None else self._index(ref))  # same as the tree menu

    def rebuild(self) -> None:  # rebuild the part from its history
        if not self.page._rebuild_part():  # failed
            raise CadApiError("The part does not rebuild; see the Problems tab.")  # explain
        self.page._after_part_change("Rebuild")  # save and redraw

    # ---- reading the part ------------------------------------------------------------------------
    def feature_names(self) -> list[str]:  # names in build order
        return [f.name for f in self.page.features]  # names

    def shape(self):  # the OpenCASCADE shape (None when the history is empty)
        return self.page.part_shape  # shape

    def volume(self) -> float:  # part volume in mm^3
        if self.page.part_shape is None:  # nothing
            return 0.0  # empty
        return ftr.volume(self.page.part_shape)  # mm^3

    def mass_g(self) -> float:  # part mass in grams for the selected material
        if self.page.part_shape is None:  # nothing
            return 0.0  # empty
        return ftr.mass_props(self.page.part_shape, self.page._part_density()).mass_kg * 1000.0  # g

    def bbox(self) -> tuple[float, float, float, float, float, float]:  # xmin, ymin, zmin, xmax, ymax, zmax
        if self.page.part_shape is None:  # nothing
            raise CadApiError("The part is empty.")  # explain
        return ftr.bbox(self.page.part_shape)  # extent

    # ---- assembly -------------------------------------------------------------------------------------
    def add_component(self, source_label: str, x: float = 0.0, y: float = 0.0, z: float = 0.0, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> str:  # insert a part ('Part (features)', 'Chassis (RB-1)' or 'STEP file: name.step'); returns the component name
        self._run("Insert component", self.page.add_component, source_label, x, y, z, rx, ry, rz)  # same as the dialog
        return self.page.assembly.components[-1].name  # name

    def add_fastener(self, kind: str, size: str, length: float = 10.0, **placement) -> str:  # insert a library fastener
        self._run("Insert fastener", self.page.add_fastener, kind, size, length, **placement)  # same as the dialog
        return self.page.assembly.components[-1].name  # name

    def add_mate(self, kind: str, a: str, b: str, gap: float = 0.0) -> None:  # position mate: b moves relative to a
        self._run("Mate", self.page.add_mate, kind, a, b, gap)  # same as the dialog

    def move_component(self, name: str, **placement) -> None:  # new x, y, z, rx, ry, rz
        self._run("Move component", self.page.move_component, name, **placement)  # same as the dialog

    def remove_component(self, name: str) -> None:  # take a component and its mates out
        self._run("Remove component", self.page.remove_component, name)  # same as the tree menu

    def interference(self) -> list:  # overlaps between components
        return self.page.interference_tool()  # same check as the ribbon

    # ---- reference geometry and configurations ------------------------------------------------------
    def add_reference(self, values: dict) -> None:  # reference plane, axis or point from the dialog's values
        self._run("Reference geometry", self.page.add_reference, values)  # same as the dialog

    def add_configuration(self, name: str, params: dict | None = None, suppressed: dict | None = None) -> None:  # a variant
        self._run("Add configuration", self.page.add_configuration, name, params, suppressed)  # same as the tab

    def update_configuration(self, name: str, params: dict | None = None, suppressed: dict | None = None) -> None:  # replace a variant's overrides
        self._run("Edit configuration", self.page.update_configuration, name, cfgs.Configuration(name, params or {}, suppressed or {}))  # same as the dialog

    def delete_configuration(self, name: str) -> None:  # remove a variant
        self._run("Delete configuration", self.page.delete_configuration, name)  # same as the tab

    def set_active_configuration(self, name: str) -> None:  # switch variant
        self._run("Switch configuration", self.page.set_active_configuration, name)  # same as the tab

    # ---- export and drawings -------------------------------------------------------------------------------
    def export_step(self, path: str | Path) -> Path:  # write the part as STEP
        if self.page.part_shape is None:  # nothing
            raise CadApiError("The part is empty: nothing to export.")  # explain
        out = Path(path)  # file
        out.parent.mkdir(parents=True, exist_ok=True)  # folder
        cadeng.occt_write_step(self.page.part_shape, out)  # write
        return out  # where

    def export_stl(self, path: str | Path) -> Path:  # write the part as STL
        if self.page.part_shape is None:  # nothing
            raise CadApiError("The part is empty: nothing to export.")  # explain
        out = Path(path)  # file
        out.parent.mkdir(parents=True, exist_ok=True)  # folder
        cadeng.occt_write_stl(self.page.part_shape, out)  # write
        return out  # where

    def set_sheet_format(self, fmt: str, projection: str | None = None) -> None:  # drawing sheet: A3 or ANSI A to D
        self._run("Sheet format", self.page.set_sheet_format, fmt, projection)  # same as the Drawing tab

    def add_section_view(self, axis: str, at: float) -> None:  # section view on the drawing
        self._run("Section view", self.page.add_section_drawing_view, axis, at)  # same as the Drawing tab

    def add_detail_view(self, view: str, u: float, v: float, radius: float, zoom: float = 4.0) -> None:  # circular detail view
        self._run("Detail view", self.page.add_detail_drawing_view, view, u, v, radius, zoom)  # same as the Drawing tab

    def add_gdt(self, symbol: str, tolerance: float, datums: list[str] | None = None, diameter: bool = False, modifier: str = "") -> None:  # GD&T frame
        self._run("GD&T", self.page.add_gdt_frame, symbol, tolerance, datums, diameter, modifier)  # same as the Drawing tab

    def auto_dimensions(self, on: bool = True) -> None:  # dimensions from the model
        self._run("Auto dimensions", self.page.enable_auto_dimensions, on)  # same as the Drawing tab

    def make_drawing(self, path: str | Path | None = None, name: str = "CAD part"):  # build the sheet from the saved drawing options; writes SVG when a path is given; returns the Sheet
        if self.page.part_shape is None:  # nothing
            raise CadApiError("The part is empty: nothing to draw.")  # explain
        spec = {k: v for k, v in self.page.drawing_options().items() if k in ("fmt", "projection", "sections", "details", "frames", "datums", "dims")}  # same keys Documents uses
        number = self.page.cad_properties.get("part", {}).get("Part number", "") or "MFG-001"  # drawing number
        sheet = dvw.build_drawing(self.page.ctx.project.model.name, name, self.page.part_shape, number, **spec)  # same builder as Documents
        if path is not None:  # export
            out = Path(path)  # file
            out.parent.mkdir(parents=True, exist_ok=True)  # folder
            out.write_text(mfg.sheet_svg(sheet), encoding="utf-8")  # SVG
        return sheet  # sheet

    # ---- checks and undo -----------------------------------------------------------------------------------------
    def check(self) -> list:  # design-rule findings for the current part and drawing options
        return self.page.run_design_checks(report=False)  # same as the Tools tab

    def undo(self) -> bool:  # undo one step (same as Ctrl+Z)
        return self.page.ctx.project.undo.undo() is not None  # True when something was undone

    def redo(self) -> bool:  # redo one step (same as Ctrl+Y)
        return self.page.ctx.project.undo.redo() is not None  # True when something was redone
