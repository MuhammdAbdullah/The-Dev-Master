"""Undo and redo for the Mechanical CAD workspace, through the project's Command system (axiom.core.undo).

Before this module, CAD edits (features, sketches, assembly, reference geometry, configurations) were not
on the undo stack at all. Now every editing method of the workspace is wrapped: after it runs, the
CAD state is compared with the state before it, and if it changed, one Command is pushed. Undo and redo
restore whole snapshots (features, sketches, extrudes, assembly, reference geometry, configurations,
material, unit system, drawing options, custom properties) and rebuild the solid, so the geometry after
undo then redo is the geometry that was built the first time.

The same wrapper feeds the macro recorder (cad_macros.py), so what is undoable is also what is recorded.

Limits: sheet metal parts, colours (appearance) and hidden bodies are not on the undo stack. A snapshot
is a deep copy of the model data (not of the solids); each undo re-runs the feature rebuild.
"""  # module purpose

from __future__ import annotations  # modern hints

import copy  # snapshots
import json  # settings file

from ..core.undo import Command  # project undo
from ..engines import assembly as asm  # components and mates
from ..engines import cad_units as units  # unit systems
from ..engines import configurations as cfgs  # variants
from ..engines import features as ftr  # features
from ..engines import refgeom as rg  # reference geometry
from ..engines import sketch as sk  # sketches
from . import cad_macros as macros  # recorder
from . import cad_properties as cadprops  # custom properties

SETTINGS_FILE = "cad/settings.json"  # unit system and template name saved with the project

# method name -> label shown in Edit > Undo and the History list
LABELS = {"add_feature": lambda a, k, pre: f"Add {a[0].replace('_', ' ')}", "update_feature": lambda a, k, pre: f"Edit {macros._name_of(pre, a[0])}",  # features
          "set_suppressed": lambda a, k, pre: f"{'Suppress' if a[1] else 'Unsuppress'} {macros._name_of(pre, a[0])}", "delete_feature": lambda a, k, pre: f"Delete {macros._name_of(pre, a[0])}",  # more
          "set_rollback": lambda a, k, pre: "Move rollback bar", "_start_sketch": lambda a, k, pre: "New sketch", "_sketch_changed": lambda a, k, pre: "Edit sketch",  # rollback and sketches
          "add_component": lambda a, k, pre: "Insert component", "add_fastener": lambda a, k, pre: "Insert fastener", "add_mate": lambda a, k, pre: "Add mate",  # assembly
          "move_component": lambda a, k, pre: f"Move {a[0]}", "remove_component": lambda a, k, pre: f"Remove {a[0]}", "add_reference": lambda a, k, pre: "Add reference geometry",  # more assembly
          "add_configuration": lambda a, k, pre: f"Add configuration {a[0]}", "update_configuration": lambda a, k, pre: f"Edit configuration {a[0]}", "delete_configuration": lambda a, k, pre: f"Delete configuration {a[0]}",  # variants
          "set_active_configuration": lambda a, k, pre: f"Switch to configuration {a[0]}", "set_units": lambda a, k, pre: f"Units {a[0]}", "new_from_template": lambda a, k, pre: f"New from template {a[0]}"}  # settings
WRAPPED = tuple(LABELS)  # the editing methods that get wrapped
CAD_STATE_KEYS = ("features", "sketches", "extrudes", "assembly", "refs", "configset", "rollback", "material", "units", "drawing", "props")  # what a snapshot holds


class UndoMixin:  # mixed into the CAD Workspace
    # ---- settings -----------------------------------------------------------------------
    def _settings_path(self):  # cad/settings.json
        return self.ctx.project.path(SETTINGS_FILE)  # path

    def _init_cad_settings(self) -> None:  # load the unit system before any widget is made
        self.cad_settings: dict = {"units": "MMGS"}  # defaults
        try:  # tolerate a damaged file
            self.cad_settings.update(json.loads(self._settings_path().read_text(encoding="utf-8")))  # saved values
        except (OSError, ValueError):  # missing or broken
            pass  # defaults
        if self.cad_settings.get("units") not in units.SYSTEMS:  # unknown
            self.cad_settings["units"] = "MMGS"  # default
        units.set_current(self.cad_settings["units"])  # dialogs read this

    def _save_cad_settings(self) -> None:  # write cad/settings.json
        path = self._settings_path()  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(json.dumps(self.cad_settings, indent=2), encoding="utf-8")  # save
        self.ctx.project.dirty = True  # unsaved change

    # ---- install ------------------------------------------------------------------------
    def _install_undo(self) -> None:  # wrap the editing methods on this instance (call first in build, before signals are connected)
        self._cad_depth = 0  # nesting of wrapped calls
        self._cad_restoring = False  # true while undo/redo restores a snapshot
        self._cad_last = None  # snapshot after the last committed change
        self.macro_recorder: macros.Recorder | None = None  # set while recording
        self.macro_running = False  # true while a macro runs (it is not recorded)
        for name in WRAPPED:  # each editing method
            if hasattr(self, name):  # some belong to mixins that may be absent
                setattr(self, name, self._wrapped(name, getattr(self, name)))  # replace on the instance

    def _wrapped(self, name: str, orig):  # one wrapper
        def wrapper(*args, **kwargs):  # same signature as the original
            if self._cad_depth or self._cad_restoring or self._cad_last is None:  # nested call, restoring, or not ready yet
                return orig(*args, **kwargs)  # plain call
            self._cad_depth += 1  # outermost call
            pre = {"features": [f.name for f in self.features]}  # names before (index -> name for the label and the macro)
            try:  # run it
                result = orig(*args, **kwargs)  # the real work
            finally:  # always
                self._cad_depth -= 1  # leave
            self._cad_commit(name, args, kwargs, pre)  # undo step and macro line
            return result  # same result
        wrapper.__name__ = name  # tidy
        return wrapper  # wrapper

    def _cad_baseline(self) -> None:  # call at the end of build: the state undo goes back to
        self._cad_last = self._cad_state()  # snapshot

    # ---- snapshots ----------------------------------------------------------------------
    def _cad_state(self) -> dict:  # deep copy of everything an undo step may change
        return copy.deepcopy({"features": self.features, "sketches": self.sketches, "extrudes": self.extrudes, "assembly": self.assembly, "refs": self.refs, "configset": self.configset,  # model data
                              "rollback": self.rollback, "material": self.material.currentText(), "units": self.cad_settings.get("units", "MMGS"),  # settings
                              "drawing": self.drawing_options(), "props": self.cad_properties})  # drawing options and properties

    def _cad_commit(self, name: str, args: tuple, kwargs: dict, pre: dict) -> None:  # push one Command when the state changed
        new = self._cad_state()  # after
        before = self._cad_last  # before
        if new == before:  # nothing changed (refused or no-op)
            return  # no step
        self._cad_last = new  # new baseline
        if self.macro_recorder is not None and not self.macro_running:  # recording
            rec = macros.format_call(name, args, kwargs, pre, self)  # script line
            if rec:  # recorded kind
                self.macro_recorder.add(rec[0], rec[1])  # keep it
        first = [True]  # the change is already made: the Command's first "do" must not repeat it

        def do() -> None:  # redo
            if first[0]:  # push() runs do once straight away
                first[0] = False  # later calls are real redos
                return  # already done
            self._cad_restore(new)  # back to the state after the change

        def undo() -> None:  # undo
            self._cad_restore(before)  # back to the state before the change
        self.ctx.project.undo.push(Command(LABELS[name](args, kwargs, pre), do, undo, "cad"))  # one undo step

    def _cad_restore(self, st: dict) -> None:  # undo or redo: apply a snapshot and make it the new baseline
        self._cad_apply(st)  # change the workspace
        self._cad_last = self._cad_state()  # new baseline

    def _cad_apply(self, st: dict) -> None:  # make the workspace match a snapshot, then rebuild (does not touch the baseline, so a wrapped caller still pushes its undo step)
        self._cad_restoring = True  # wrappers stand aside
        try:  # always leave restoring mode
            st = copy.deepcopy(st)  # the stored snapshot stays untouched
            self.features, self.sketches, self.extrudes = st["features"], st["sketches"], st["extrudes"]  # part data
            self.assembly, self.refs, self.configset, self.rollback = st["assembly"], st["refs"], st["configset"], st["rollback"]  # more
            self.cad_properties = st["props"]  # custom properties
            if self.material.currentText() != st["material"]:  # material picker
                self.material.setCurrentText(st["material"])  # restore
            self.cad_settings["units"] = st["units"]  # unit system
            units.set_current(st["units"])  # dialogs
            self._refresh_units_ui()  # status bar
            current = self.sketch_view.sketch  # sketch being edited
            self.sketch_view.sketch = next((s for s in self.sketches if current is not None and s.name == current.name), None)  # same name, new object
            self.sketch_view.selected = None  # picks pointed at the old objects
            if self.sketch_view.sketch is None and self.view_stack.currentIndex() == 1:  # sketch gone
                self.exit_sketch()  # back to 3D
            sk.save_sketches(self._sketch_file(), self.sketches, self.extrudes)  # files follow the state
            rg.save_refs(self._refs_file(), self.refs)  # reference geometry
            asm.save_assembly(self.ctx.project.path("cad/assembly.json"), self.assembly)  # assembly
            cfgs.save(self.ctx.project.path("cad/configurations.json"), self.configset)  # variants
            cadprops.save(self.ctx.project.path(cadprops.FILE), self.cad_properties)  # properties
            self._save_cad_settings()  # units
            path = self._drawing_path()  # drawing options
            if st["drawing"] or path.exists():  # something to write
                path.parent.mkdir(parents=True, exist_ok=True)  # folder
                path.write_text(json.dumps(st["drawing"], indent=2), encoding="utf-8")  # restore
            self._fill_config_list()  # variants list
            self._rebuild_part(quiet=True)  # shape from the restored history
            if self.assembly.components:  # placed shapes
                self._refresh_assembly(quiet=True)  # follow
            self._after_part_change("Undo/redo")  # save, redraw, tree
        finally:  # leave
            self._cad_restoring = False  # wrappers work again
