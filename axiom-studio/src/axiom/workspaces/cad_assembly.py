"""Assembly part of the Mechanical CAD workspace: insert components, position mates, interference and clearance. Mixed into the CAD workspace; geometry lives in engines/assembly.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import Qt  # item roles
from PySide6.QtWidgets import QMenu, QTreeWidgetItem  # widgets

from ..engines import assembly as asm  # assembly engine
from ..engines import configurations as cfgs  # variants of the part
from ..engines import cad  # CAD engine (STEP reading, STL writing)
from ..engines import fasteners as fst  # fastener library
from ..engines import features as ftr  # shapes and errors
from . import cad_features_ui as fui  # dialogs

COLOURS = ["#9AA4B1", "#E0A030", "#5FA8D3", "#7BC47F", "#C97B84", "#B59AD8"]  # one per component, repeating
ROLE_COMPONENT = Qt.UserRole + 1  # tree item data: component name


class AssemblyMixin:  # methods added to the CAD workspace
    # ---- state ---------------------------------------------------------------------------
    def _init_assembly(self) -> None:  # load the saved assembly
        self.assembly = asm.load_assembly(self.ctx.project.path("cad/assembly.json"))  # components and mates
        self._asm_local: dict = {}  # name -> shape before placement
        self._asm_placed: dict = {}  # name -> shape in its place

    def _component_sources(self) -> dict[str, str]:  # what can be inserted: label -> source key
        out: dict[str, str] = {}  # result
        if self.part_shape is not None:  # a feature part exists
            out["Part (features)"] = "part"  # the part being modelled
        chassis = self.ctx.project.path("cad/chassis.step")  # RB-1 chassis export
        if chassis.exists():  # built
            out["Chassis (RB-1)"] = "chassis"  # the chassis
        folder = self.ctx.project.path("cad")  # CAD folder
        for f in sorted(folder.glob("*.st*p")) if folder.exists() else []:  # STEP files (.step, .stp)
            if f.name.lower() not in ("chassis.step", "part.step"):  # those two are listed above
                out[f"STEP file: {f.name}"] = f"cad/{f.name}"  # imported or exported file
        return out  # sources

    def _local_shape(self, source: str, config: str = "", cache: dict | None = None):  # the unplaced shape of a source; config = configuration of the feature part ("" or the active one uses the shape already built)
        if source.startswith("fastener:"):  # a library part
            return fst.from_source_key(source)  # built from its key
        if source == "part":  # feature part
            if config and config != self.configset.active:  # another configuration of the part
                if config not in self.configset.names():  # deleted or misspelt
                    raise ftr.FeatureError(f"Configuration '{config}' of the part no longer exists")  # clear error
                if cache is not None and config in cache:  # built already in this refresh
                    return cache[config]  # shared
                try:  # build that variant of the part without touching the active shape
                    shape = ftr.build(self._effective_list(self.features, self.configset.find(config)))  # variant
                except ftr.FeatureError as exc:  # explain which one
                    raise ftr.FeatureError(f"Configuration '{config}' does not build: {exc}") from None  # clear error
                if cache is not None:  # keep
                    cache[config] = shape  # shared
                return shape  # variant shape
            if self.part_shape is None:  # gone
                raise ftr.FeatureError("The feature part is empty")  # clear error
            return self.part_shape  # shape
        path = self.ctx.project.path("cad/chassis.step" if source == "chassis" else source)  # STEP file
        if not path.exists():  # missing
            raise ftr.FeatureError(f"{path.name} is missing (rebuild the chassis or restore the file)")  # clear error
        return cad.occt_read_step(path)  # read it

    # ---- actions -------------------------------------------------------------------------
    def insert_component(self) -> bool:  # ribbon Assembly > Insert component
        sources = self._component_sources()  # choices
        if not sources:  # nothing to insert
            self.ctx.report("Warning", "Insert component: nothing to insert yet. Build a part (sketch, Extrude) or Rebuild the chassis first.", "cad")  # explain
            return False  # stop
        values = self._ask_assembly("component", {"@source": list(sources)})  # dialog
        return bool(values) and self.add_component(values.pop("source"), **values)  # add

    def add_component(self, source_label: str, x: float = 0.0, y: float = 0.0, z: float = 0.0, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> bool:  # insert one component
        sources = self._component_sources()  # choices
        if source_label not in sources:  # unknown
            self.ctx.report("Warning", f"Insert component: '{source_label}' is not available", "cad")  # explain
            return False  # stop
        base = source_label.split(": ")[-1].replace(".step", "").replace(".stp", "").replace(" (features)", "").replace(" (RB-1)", "")  # short name
        comp = asm.Component(self.assembly.unique_name(base), sources[source_label], x, y, z, rx, ry, rz)  # new component
        self.assembly.components.append(comp)  # keep it
        if not self._refresh_assembly():  # failed to load or place
            self.assembly.components.remove(comp)  # undo
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"Inserted {comp.name}")  # save and redraw
        return True  # done

    def insert_fastener(self) -> bool:  # ribbon Assembly > Fasteners
        values = self._ask_assembly("fastener", {})  # dialog
        return bool(values) and self.add_fastener(values.pop("kind"), values.pop("size"), values.pop("length"), **values)  # add

    def add_fastener(self, kind: str, size: str, length: float = 10.0, x: float = 0.0, y: float = 0.0, z: float = 0.0, rx: float = 0.0, ry: float = 0.0, rz: float = 0.0) -> bool:  # insert a library fastener as a component
        try:  # build once to check the input
            fst.make(kind, size, length)  # solid
        except ftr.FeatureError as exc:  # unknown size, bad length
            self.ctx.report("Error", f"CAD: Fastener: {exc}", "cad")  # Problems tab
            return False  # refused
        comp = asm.Component(self.assembly.unique_name(f"{kind.capitalize()}-{size}"), fst.source_key(kind, size, length), x, y, z, rx, ry, rz)  # new component
        self.assembly.components.append(comp)  # keep it
        if not self._refresh_assembly():  # failed to place
            self.assembly.components.remove(comp)  # undo
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"Inserted {fst.designation(kind, size, length)} as {comp.name}")  # save and redraw
        return True  # done

    def mate_tool(self) -> bool:  # ribbon Assembly > Mate
        names = [c.name for c in self.assembly.components]  # choices
        if len(names) < 2:  # need two
            self.ctx.report("Warning", "Mate: insert at least two components first.", "cad")  # explain
            return False  # stop
        values = self._ask_assembly("mate", {"@component": names})  # dialog
        return bool(values) and self.add_mate(values["kind"], values["a"], values["b"], values["gap"])  # add

    def add_mate(self, kind: str, a: str, b: str, gap: float = 0.0) -> bool:  # position mate: b moves relative to a
        mate = asm.Mate(kind, a, b, gap)  # new mate
        self.assembly.mates.append(mate)  # keep it
        if not self._refresh_assembly():  # does not solve
            self.assembly.mates.remove(mate)  # undo
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"Mate {kind}: {b} on {a}")  # save and redraw
        return True  # done

    def move_component(self, name: str, **placement) -> bool:  # new position or rotation (mates are applied again afterwards)
        comp = self.assembly.find(name)  # component
        old = {k: getattr(comp, k) for k in ("x", "y", "z", "rx", "ry", "rz")}  # for undo
        for k, v in placement.items():  # new values
            setattr(comp, k, v)  # set
        if not self._refresh_assembly():  # failed
            for k, v in old.items():  # put back
                setattr(comp, k, v)  # restore
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"Moved {name}")  # save and redraw
        return True  # done

    # ---- configurations of components --------------------------------------------------
    def _check_config_name(self, config: str) -> bool:  # "" (follow) or the name of a configuration of the part
        if config and config not in self.configset.names():  # unknown
            self.ctx.report("Warning", f"Assembly: '{config}' is not a configuration of the part (known: {', '.join(self.configset.names())}).", "cad")  # explain
            return False  # refused
        return True  # fine

    def set_component_configuration(self, name: str, config: str) -> bool:  # one component uses a configuration of the feature part ("" = follow the assembly)
        comp = self.assembly.find(name)  # component
        if comp.source != "part":  # only the feature part has configurations
            self.ctx.report("Warning", f"Assembly: {name} is not the feature part, so it has no configurations.", "cad")  # explain
            return False  # refused
        if not self._check_config_name(config):  # bad name
            return False  # refused
        old, comp.config = comp.config, config  # try
        if not self._refresh_assembly():  # does not build
            comp.config = old  # put back
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"{name} uses configuration {config or '(assembly default)'}")  # save and redraw
        return True  # done

    def set_assembly_configuration(self, config: str, reset_components: bool = True) -> bool:  # global switch: every part component uses this configuration ("" = the part's active one); reset_components also clears the components' own choices
        if not self._check_config_name(config):  # bad name
            return False  # refused
        old = (self.assembly.config, [c.config for c in self.assembly.components])  # for undo
        self.assembly.config = config  # switch
        if reset_components:  # everyone follows
            for c in self.assembly.components:  # each
                c.config = ""  # follow
        if not self._refresh_assembly():  # does not build
            self.assembly.config = old[0]  # put back
            for c, v in zip(self.assembly.components, old[1]):  # each
                c.config = v  # restore
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"assembly configuration {config or '(active part configuration)'}")  # save and redraw
        return True  # done

    def forget_assembly_configuration(self, config: str) -> None:  # a configuration was deleted: components that used it follow the assembly again
        changed = False  # anything to save
        if self.assembly.config == config:  # global
            self.assembly.config, changed = "", True  # back
        for c in self.assembly.components:  # each
            if c.config == config:  # used it
                c.config, changed = "", True  # follow
        if changed:  # save and rebuild
            self._refresh_assembly(quiet=True)  # shapes
            self._after_assembly_change(f"configuration {config} was deleted; its components follow the assembly again")  # save

    def component_volume(self, name: str) -> float:  # exact volume of one placed component
        return ftr.volume(self._asm_placed[name])  # volume

    def remove_component(self, name: str) -> bool:  # take a component and its mates out
        comp = self.assembly.find(name)  # component
        self.assembly.components.remove(comp)  # gone
        self.assembly.mates = [m for m in self.assembly.mates if name not in (m.a, m.b)]  # its mates too
        self._refresh_assembly(quiet=True)  # re-solve what is left
        self._after_assembly_change(f"Removed {name}")  # save and redraw
        return True  # done

    def interference_tool(self) -> list:  # ribbon Assembly or Evaluate > Interference
        if len(self.assembly.components) < 2:  # need two
            self.ctx.report("Warning", "Interference: insert at least two components first.", "cad")  # explain
            return []  # nothing
        hits = asm.interference(self._asm_placed)  # check every pair
        if not hits:  # clean
            self.ctx.log(f"Interference: none between {len(self.assembly.components)} components. {asm.LIMITS}")  # console
        for h in hits:  # each clash
            self.ctx.report("Warning", f"Interference: {h.a} and {h.b} overlap by {h.volume_mm3:.2f} mm³", "cad")  # Problems tab
        self.interference_result = hits  # for tests and the status line
        return hits  # result

    def clearance_tool(self) -> asm.Clearance | None:  # ribbon Evaluate > Measure (distance between two components)
        names = [c.name for c in self.assembly.components]  # choices
        if len(names) < 2:  # need two
            self.ctx.report("Warning", "Measure: insert at least two components first.", "cad")  # explain
            return None  # nothing
        values = self._ask_assembly("clearance", {"@component": names})  # dialog
        return self.measure_clearance(values["a"], values["b"]) if values else None  # measure

    def measure_clearance(self, a: str, b: str) -> asm.Clearance | None:  # smallest distance between two components
        try:  # kernel may refuse
            c = asm.clearance(self._asm_placed, a, b)  # measure
        except ftr.FeatureError as exc:  # bad pair
            self.ctx.report("Error", f"CAD: Measure: {exc}", "cad")  # Problems tab
            return None  # failed
        self.ctx.log(f"Clearance {a} to {b}: {c.distance_mm:.3f} mm (closest points {tuple(round(v, 2) for v in c.point_a)} and {tuple(round(v, 2) for v in c.point_b)})")  # console
        self.last_clearance = c  # for tests
        return c  # result

    # ---- plumbing ------------------------------------------------------------------------
    def _ask_assembly(self, tool: str, extra: dict) -> dict | None:  # show an assembly dialog (tests replace this)
        dlg = fui.FeatureDialog(tool, [], [], self, None, extra)  # form
        return dlg.values() if dlg.exec() else None  # values or cancel

    def _refresh_assembly(self, quiet: bool = False) -> bool:  # reload shapes, apply mates, place everything
        try:  # any failure is reported, not raised
            cache: dict = {}  # configurations built in this refresh
            self._asm_local = {c.name: self._local_shape(c.source, self.assembly.effective_config(c), cache) for c in self.assembly.components}  # unplaced shapes
            asm.solve(self.assembly, self._asm_local)  # mates move components
            self._asm_placed = asm.placed_shapes(self.assembly, self._asm_local)  # placed shapes
        except ftr.FeatureError as exc:  # missing file, bad mate
            if not quiet:  # tell the user
                self.ctx.report("Error", f"CAD: Assembly: {exc}", "cad")  # Problems tab
            return False  # failed
        return True  # ok

    def _after_assembly_change(self, what: str) -> None:  # save, redraw, list
        asm.save_assembly(self.ctx.project.path("cad/assembly.json"), self.assembly)  # file
        self.ctx.log(f"Assembly: {what}.")  # console
        self._redraw()  # picture
        self._refresh_tree()  # tree
        self.ctx.project.dirty = True  # unsaved change

    def _draw_assembly(self) -> bool:  # draw the components instead of the single part; False when there is no assembly
        if not self.assembly.components or not self._asm_placed:  # nothing to show
            return False  # draw as usual
        for i, c in enumerate(self.assembly.components):  # each component
            shape = self._asm_placed.get(c.name)  # placed shape
            if shape is None:  # not built
                continue  # skip
            cad.occt_write_stl(shape, self.ctx.project.path(f"cad/asm_{c.name}.stl"))  # STL kept for other tools
            pm = self._tessellate_pick(c.name, shape)  # triangles know their face, polylines their edge
            self.view.add_body(pm.triangles, self.colour_of(c.name, COLOURS[i % len(COLOURS)]), key=c.name, pick=pm)  # its own colour or the next in the cycle
        return True  # drawn

    def _add_assembly_rows(self, root) -> None:  # tree rows: components and mates
        if not self.assembly.components:  # empty
            return  # nothing
        top = QTreeWidgetItem(root, [f"Assembly ({len(self.assembly.components)} components, {len(self.assembly.mates)} mates)"])  # heading
        for c in self.assembly.components:  # each component
            item = QTreeWidgetItem(top, [f"{c.name} at ({c.x:g}, {c.y:g}, {c.z:g})" + (f", turned ({c.rx:g}, {c.ry:g}, {c.rz:g})°" if c.rx or c.ry or c.rz else "") + (" [hidden]" if c.name in self.hidden_bodies else "") + (f" [configuration: {self.assembly.effective_config(c)}]" if c.source == "part" and self.assembly.effective_config(c) else "")])  # row
            item.setData(0, ROLE_COMPONENT, c.name)  # right-click target
        for m in self.assembly.mates:  # each mate
            QTreeWidgetItem(top, [f"Mate {m.kind}: {m.b} to {m.a}" + (f" (gap {m.gap:g} mm)" if m.gap else "")])  # row
        top.setExpanded(True)  # show them

    def _component_menu(self, name: str, pos_global) -> None:  # right-click on a component row
        menu = QMenu(self.tree)  # menu
        menu.addAction("Move...", lambda: self.edit_component(name))  # position dialog
        menu.addAction("Appearance...", lambda: self.appearance_tool(f"Component: {name}"))  # colour
        menu.addAction("Show" if name in self.hidden_bodies else "Hide", (lambda: self.show_body(name)) if name in self.hidden_bodies else (lambda: self.hide_body(name)))  # display only
        if self.assembly.find(name).source == "part" and len(self.configset.names()) > 1:  # the part has variants
            menu.addAction("Configuration...", lambda: self.pick_component_configuration(name))  # which variant
        menu.addAction("Remove", lambda: self.remove_component(name))  # take out
        menu.popup(pos_global)  # show it
        self._last_tree_menu = menu  # keep for tests

    def pick_component_configuration(self, name: str) -> bool:  # menu: choose the configuration of one component
        from PySide6.QtWidgets import QInputDialog  # simple choice
        names = ["(follow the assembly)"] + self.configset.names()  # choices
        cur = self.assembly.find(name).config  # now
        choice, ok = QInputDialog.getItem(self, "Component configuration", f"Configuration of {name}", names, names.index(cur) if cur in names else 0, False)  # ask
        return bool(ok) and self.set_component_configuration(name, "" if choice == names[0] else choice)  # apply

    def edit_component(self, name: str) -> bool:  # position dialog for one component
        c = self.assembly.find(name)  # component
        dlg = fui.FeatureDialog("move_component", [], [], self, {k: getattr(c, k) for k in ("x", "y", "z", "rx", "ry", "rz")}, {})  # form with current values
        return dlg.exec() and self.move_component(name, **dlg.values())  # apply
