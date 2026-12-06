"""Drawing part of the Mechanical CAD workspace: ribbon actions that save options in cad/drawing.json (sheet format, section views, detail views, GD&T frames, automatic dimensions). Documents and manufacturing reads that file and draws the sheet. Mixed into the CAD workspace; geometry lives in engines/drawing_views.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved options

from PySide6.QtWidgets import QInputDialog  # simple prompts

from ..engines import cad  # STEP writer
from ..engines import configurations as cfgs  # variants of the part
from ..engines import drawing_gdt as gdt  # GD&T frames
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

    # ---- which configuration the drawing shows -------------------------------------
    def drawing_configuration(self) -> str:  # "" = the drawing follows the active configuration
        return str(self.drawing_options().get("config", ""))  # saved name

    def _export_config_step(self, name: str) -> None:  # build one configuration of the part and write its STEP, which the drawing reads
        from ..engines import features as ftr  # builder
        shape = ftr.build(self._effective_list(self.features, self.configset.find(name)))  # that variant
        path = self.ctx.project.path(cfgs.step_file(name))  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # cad folder
        cad.occt_write_step(shape, path)  # write

    def set_drawing_configuration(self, name: str) -> bool:  # the drawing shows this configuration of the part ("" = follow the active one)
        if name and name not in self.configset.names():  # unknown
            self.ctx.report("Warning", f"Drawing: '{name}' is not a configuration of the part (known: {', '.join(self.configset.names())}).", "cad")  # explain
            return False  # refused
        data = self.drawing_options()  # options
        if name:  # a fixed configuration
            try:  # build it first
                self._export_config_step(name)  # file for the drawing
            except Exception as exc:  # does not build
                self.ctx.report("Error", f"CAD: Drawing: configuration '{name}' does not build: {exc}", "cad")  # explain
                return False  # refused
            data["config"] = name  # store
        else:  # follow
            data.pop("config", None)  # forget
        self._save_drawing_options(data, f"shows configuration {name or '(the active one)'}")  # save
        return True  # done

    def refresh_drawing_configuration(self) -> None:  # the part changed: the exported STEP of the drawing's configuration follows
        name = self.drawing_configuration()  # saved
        if not name or not self.features:  # nothing to follow
            return  # done
        if name not in self.configset.names():  # deleted behind our back
            return  # the drawing falls back to the active part
        try:  # keep quiet; the rebuild errors list already says why
            self._export_config_step(name)  # rewrite
        except Exception:  # does not build now
            pass  # the older file stays

    def forget_drawing_configuration(self, name: str) -> None:  # a configuration was deleted
        if self.drawing_configuration() == name:  # the drawing used it
            data = self.drawing_options()  # options
            data.pop("config", None)  # follow the part again
            self._save_drawing_options(data, f"configuration {name} was deleted; the drawing follows the active one again")  # save

    # ---- actions that take values (used by tests and the prompts) -------------------
    def add_section_drawing_view(self, axis: str, at: float) -> bool:  # section view A-A on the drawing
        if axis not in ("x", "y", "z"):  # bad
            self.ctx.report("Warning", "Section view: the plane must be x, y or z.", "cad")  # explain
            return False  # not added
        data = self.drawing_options()  # options
        data.setdefault("sections", []).append({"axis": axis, "at": float(at)})  # one more
        self._save_drawing_options(data, f"section view at {axis} = {at:g} mm (hatched, keeps the lower side)")  # save
        return True  # done

    def add_detail_drawing_view(self, view: str, u: float, v: float, radius: float, zoom: float = 4.0) -> bool:  # circular detail view
        if radius <= 0 or zoom <= 0:  # nonsense
            self.ctx.report("Warning", "Detail view: radius and zoom must be greater than zero.", "cad")  # explain
            return False  # not added
        data = self.drawing_options()  # options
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
        data.setdefault("frames", []).append({"symbol": symbol, "tolerance": float(tolerance), "datums": list(datums or []), "diameter": bool(diameter), "modifier": modifier})  # one more
        self._save_drawing_options(data, f"GD&T frame {symbol.replace('_', ' ')} {tolerance:g} (annotation only, not checked against the model)")  # save
        return True  # done

    def set_sheet_format(self, fmt: str, projection: str | None = None) -> bool:  # ISO A3 or ANSI A to D
        if fmt not in dvw.FORMATS:  # unknown
            self.ctx.report("Warning", f"Sheet format must be one of {', '.join(dvw.FORMATS)}.", "cad")  # explain
            return False  # not set
        data = self.drawing_options()  # options
        data["fmt"] = fmt  # store
        if projection:  # explicit projection
            data["projection"] = projection
        self._save_drawing_options(data, f"sheet format {fmt}")  # save
        return True  # done

    def enable_auto_dimensions(self, on: bool = True) -> bool:  # overall sizes, hole diameters and positions from the model
        data = self.drawing_options()  # options
        data["dims"] = bool(on)  # store
        self._save_drawing_options(data, "automatic dimensions " + ("on (overall sizes, hole diameters and positions)" if on else "off"))  # save
        return True  # done

    # ---- ribbon buttons -------------------------------------------------------------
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
