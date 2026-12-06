"""Drawing part of the Mechanical CAD workspace: ribbon actions that save options in cad/drawing.json (sheet format, section views, detail views, GD&T frames, automatic dimensions). Documents and manufacturing reads that file and draws the sheet. Mixed into the CAD workspace; geometry lives in engines/drawing_views.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved options

from PySide6.QtWidgets import QInputDialog  # simple prompts

from ..engines import drawing_def as ddef  # associative drawing definition
from ..engines import drawing_gdt as gdt  # GD&T frames
from ..engines import drawing_std as dstd  # sheet sizes
from ..engines import drawing_store as dstore  # definition file helpers
from ..engines import drawing_views as dvw  # formats and views


class DrawingMixin:  # ribbon Drawing tab actions
    def _drawing_path(self):  # options file
        return self.ctx.project.path("cad/drawing.json")  # path

    def drawing_options(self) -> dict:  # saved options (empty when none)
        path = self._drawing_path()  # file
        if path.exists():  # saved before
            try:  # tolerate a bad file
                return json.loads(path.read_text(encoding="utf-8"))  # options
            except (OSError, ValueError):  # unreadable
                return {}  # start again
        return {}  # none

    def _save_drawing_options(self, data: dict, what: str) -> None:  # write, log, mark the project changed
        path = self._drawing_path()  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # cad folder
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")  # save
        self.ctx.log(f"Drawing: {what}. Open Documents and manufacturing > Sheet '{'CAD part (exact geometry)'}' to see it.")  # console
        self.ctx.project.dirty = True  # unsaved change

    def _ask_text(self, title: str, prompt: str, default: str) -> str | None:  # one-line prompt (tests replace this)
        text, ok = QInputDialog.getText(self, title, prompt, text=default)  # dialog
        return text if ok else None  # value or cancel

    # ---- actions that take values (used by tests and the prompts) -------------------
    def add_section_drawing_view(self, axis: str, at: float) -> bool:  # section view A-A on the drawing
        if axis not in ("x", "y", "z"):  # bad
            self.ctx.report("Warning", "Section view: the plane must be x, y or z.", "cad")  # explain
            return False  # not added
        data = self.drawing_options()  # options
        if data.get("def"):  # associative drawing: add a view to the definition
            return self._def_edit(lambda d: ddef.add_view(d, {"kind": "section", "style": "plain", "axis": axis, "at": float(at)}), f"section view at {axis} = {at:g} mm")
        data.setdefault("sections", []).append({"axis": axis, "at": float(at)})  # one more
        self._save_drawing_options(data, f"section view at {axis} = {at:g} mm (hatched, keeps the lower side)")  # save
        return True  # done

    def add_detail_drawing_view(self, view: str, u: float, v: float, radius: float, zoom: float = 4.0) -> bool:  # circular detail view
        if radius <= 0 or zoom <= 0:  # nonsense
            self.ctx.report("Warning", "Detail view: radius and zoom must be greater than zero.", "cad")  # explain
            return False  # not added
        data = self.drawing_options()  # options
        if data.get("def"):
            return self._def_edit(lambda d: ddef.add_view(d, {"kind": "detail", "source": view, "u": float(u), "v": float(v), "radius": float(radius), "zoom": float(zoom)}), f"detail view of {view}")
        data.setdefault("details", []).append({"view": view, "u": float(u), "v": float(v), "radius": float(radius), "zoom": float(zoom)})  # one more
        self._save_drawing_options(data, f"detail view of {view} at ({u:g}, {v:g}) mm, radius {radius:g} mm, {zoom:g}x")  # save
        return True  # done

    def add_gdt_frame(self, symbol: str, tolerance: float, datums: list[str] | None = None, diameter: bool = False, modifier: str = "") -> bool:  # feature control frame (annotation only)
        probe = dvw.new_sheet("check", "check")  # validate with the real drawing code
        try:  # same checks as drawing
            gdt.feature_control_frame(probe, 0, 0, symbol, tolerance, datums, diameter, modifier)
        except ValueError as exc:  # rejected
            self.ctx.report("Warning", f"GD&T: {exc}", "cad")  # explain
            return False  # not added
        data = self.drawing_options()  # options
        if data.get("def"):
            frame = {"symbol": symbol, "tolerance": float(tolerance), "datums": list(datums or []), "diameter": bool(diameter), "modifier": modifier}
            n = len(data["def"].get("notes", []))
            return self._def_edit(lambda d: ddef.add_note(d, {"type": "gdt", "frame": frame, "pos": [20.0 + 60 * (n // 4), 40.0 + 12 * (n % 4)], "view": "front"}), f"GD&T frame {symbol.replace('_', ' ')}")
        data.setdefault("frames", []).append({"symbol": symbol, "tolerance": float(tolerance), "datums": list(datums or []), "diameter": bool(diameter), "modifier": modifier})  # one more
        self._save_drawing_options(data, f"GD&T frame {symbol.replace('_', ' ')} {tolerance:g} (annotation only, not checked against the model)")  # save
        return True  # done

    def set_sheet_format(self, fmt: str, projection: str | None = None) -> bool:  # ISO A3 or ANSI A to D
        if fmt not in dvw.FORMATS:  # unknown
            self.ctx.report("Warning", f"Sheet format must be one of {', '.join(dvw.FORMATS)}.", "cad")  # explain
            return False  # not set
        data = self.drawing_options()  # options
        if data.get("def"):
            return self._def_edit(lambda d: (setattr(d, "fmt", fmt), projection and setattr(d, "projection", projection)), f"sheet format {fmt}")
        data["fmt"] = fmt  # store
        if projection:  # explicit projection
            data["projection"] = projection
        self._save_drawing_options(data, f"sheet format {fmt}")  # save
        return True  # done

    def enable_auto_dimensions(self, on: bool = True) -> bool:  # overall sizes, hole diameters and positions from the model
        data = self.drawing_options()  # options
        if data.get("def"):
            return self._def_edit(lambda d: setattr(d, "auto_dims", bool(on)), "automatic dimensions " + ("on" if on else "off"))
        data["dims"] = bool(on)  # store
        self._save_drawing_options(data, "automatic dimensions " + ("on (overall sizes, hole diameters and positions)" if on else "off"))  # save
        return True  # done

    # ---- associative drawing definition ---------------------------------------------
    def drawing_definition(self) -> "ddef.DrawingDef":  # the stored definition, made from the older options (or the three standard views) when there is none yet
        data = self.drawing_options()  # options
        d = dstore.get_def(data)  # stored
        return d if d is not None else dstore.migrate(data)  # migrated

    def _def_edit(self, change, what: str) -> bool:  # apply a change to the definition and save it; errors are reported, not raised
        d = self.drawing_definition()  # current
        try:  # the change may be refused
            change(d)
        except (ValueError, KeyError, ddef.FeatureError) as exc:  # explain
            self.ctx.report("Warning", f"Drawing: {exc}", "cad")
            return False
        data = dstore.put_def(self.drawing_options(), d)  # store it
        self._save_drawing_options(data, what)  # write, log, dirty
        return True

    def drawing_view_command(self, text: str) -> bool:  # add or change a view from a text command (see drawing_store.COMMANDS)
        done = []
        return self._def_edit(lambda d: done.append(dstore.apply_view_command(d, text)), "view command")

    def drawing_add_dimension(self, spec: dict) -> bool:  # a dimension attached to model references (see drawing_def._draw_dim)
        return self._def_edit(lambda d: ddef.add_dimension(d, spec), f"{spec.get('type', 'linear')} dimension")

    def drawing_add_annotation(self, spec: dict) -> bool:  # note, weld, surface finish, centre mark, centre line or GD&T frame
        return self._def_edit(lambda d: ddef.add_note(d, spec), f"{spec.get('type', 'note')} annotation")

    def drawing_set_sheet(self, fmt: str, orientation: str = "landscape") -> bool:  # ISO A0 to A4 or ANSI, portrait or landscape
        def change(d):
            dstd.sheet_size(fmt, orientation)  # validates
            d.fmt, d.orientation = fmt, orientation
        return self._def_edit(change, f"sheet {fmt} {orientation}")

    def drawing_add_revision(self, rev: str, description: str, date: str = "", approved: str = "") -> bool:  # row of the revision table
        return self._def_edit(lambda d: d.revisions.append({"rev": rev, "description": description, "date": date, "approved": approved}), f"revision {rev}")

    def drawing_set_info(self, **fields) -> bool:  # title block fields: drawn, checked, approved, dates, material, finish, weight, tolerances, company
        return self._def_edit(lambda d: d.info.update({k: str(v) for k, v in fields.items()}), "title block")

    def drawing_hole_table(self, view: str = "Top", callouts: bool = True) -> bool:  # hole table and "4x Ø3.4 THRU" callouts
        def change(d):
            d.hole_table = {"view": view} if view else None
            d.hole_callouts = bool(callouts)
        return self._def_edit(change, "hole table and callouts")

    def drawing_set_threads(self, recognise: bool = False, specs: list | None = None) -> bool:  # thread callouts: typed specs ([{"thread": "M3", "centre": [x, y, z]}]) and/or tap-drill recognition
        def change(d):
            d.recognise_threads = bool(recognise)
            if specs is not None:
                d.hole_specs = [dict(s) for s in specs]
        return self._def_edit(change, "thread callouts")

    # ---- ribbon buttons -------------------------------------------------------------
    def drawing_view_tool(self) -> bool:  # ribbon Drawing > Drawing view
        text = self._ask_text("Drawing view", "Command: " + "; ".join(dstore.COMMANDS), "iso shaded")  # prompt
        return text is not None and self.drawing_view_command(text)

    def drawing_pick_tool(self) -> None:  # ribbon Drawing > Dimension / symbol: picking is done on the sheet in Documents
        self.ctx.log("Drawing: pick edges and hole circles on the sheet in Documents and manufacturing > Drawings (choose a tool there).")
        self.ctx.open_in.emit("docs")

    def drawing_revision_tool(self) -> bool:  # ribbon Drawing > Revision
        text = self._ask_text("Revision", "Rev, description, date", "B, Hole moved, 2026-12-06")
        if text is None:
            return False
        parts = [t.strip() for t in text.split(",")]
        return self.drawing_add_revision(parts[0], parts[1] if len(parts) > 1 else "", parts[2] if len(parts) > 2 else "")

    def drawing_size_tool(self) -> bool:  # ribbon Drawing > Sheet size
        text = self._ask_text("Sheet size", f"Format and orientation, for example A2 portrait. Formats: {', '.join(dstd.SIZES)}", "A3 landscape")
        if text is None:
            return False
        fmt, _sp, orient = text.strip().rpartition(" ")
        if orient not in ("landscape", "portrait"):
            fmt, orient = text.strip(), "landscape"
        return self.drawing_set_sheet(fmt.strip(), orient)

    def drawing_section_tool(self) -> bool:  # ribbon Drawing > Section (drawing)
        text = self._ask_text("Section view", "Plane axis and position in mm (for example z, 15)", "z, 0")  # prompt
        if text is None:  # cancelled
            return False
        try:  # parse
            axis, at = [t.strip() for t in text.split(",")]
            return self.add_section_drawing_view(axis.lower(), float(at))  # add
        except ValueError:  # bad text
            self.ctx.report("Warning", "Section view: type the axis and a number, for example z, 15.", "cad")  # explain
            return False

    def drawing_detail_tool(self) -> bool:  # ribbon Drawing > Detail view
        text = self._ask_text("Detail view", "View, centre u, centre v, radius, zoom (for example Front, 5, 15, 4, 4)", "Front, 0, 0, 5, 4")  # prompt
        if text is None:  # cancelled
            return False
        try:  # parse
            view, u, v, r, z = [t.strip() for t in text.split(",")]
            return self.add_detail_drawing_view(view, float(u), float(v), float(r), float(z))  # add
        except ValueError:  # bad text
            self.ctx.report("Warning", "Detail view: type view, u, v, radius and zoom, for example Front, 5, 15, 4, 4.", "cad")  # explain
            return False

    def drawing_gdt_tool(self) -> bool:  # ribbon Drawing > GD&T
        text = self._ask_text("GD&T frame", f"Symbol, tolerance, datums (for example position, 0.1, A B). Symbols: {', '.join(gdt.SYMBOLS)}", "flatness, 0.05")  # prompt
        if text is None:  # cancelled
            return False
        try:  # parse
            parts = [t.strip() for t in text.split(",")]
            datums = parts[2].split() if len(parts) > 2 else []  # letters
            return self.add_gdt_frame(parts[0], float(parts[1]), datums, diameter=parts[0] in ("position", "concentricity"))  # add
        except (ValueError, IndexError):  # bad text
            self.ctx.report("Warning", "GD&T: type symbol, tolerance and datum letters, for example position, 0.1, A B.", "cad")  # explain
            return False

    def drawing_ansi_tool(self) -> bool:  # ribbon Drawing > Sheet format
        text = self._ask_text("Sheet format", f"One of: {', '.join(dvw.FORMATS)}", "ANSI A")  # prompt
        return text is not None and self.set_sheet_format(text.strip())  # set

    def drawing_dimension_tool(self) -> bool:  # ribbon Drawing > Auto dimensions
        return self.enable_auto_dimensions(True)  # turn on

    def open_bom(self) -> None:  # ribbon Drawing > BOM table: the assembly BOM sheet lives in Documents
        self.ctx.open_in.emit("docs")  # switch workspace
