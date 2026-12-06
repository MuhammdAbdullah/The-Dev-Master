"""Platform features of the Mechanical CAD workspace: units, templates, macros, help, design checks, ribbon and shortcut customisation.

Mixed into the CAD workspace after UndoMixin. The pure logic lives in engines/cad_units.py,
engines/cad_templates.py, engines/cad_rules.py, workspaces/cad_macros.py and workspaces/cad_help.py; the
widgets live in cad_platform_ui.py.
"""  # module purpose

from __future__ import annotations  # modern hints

import json  # preferences

from PySide6.QtCore import QEvent, QObject, QSize, Qt  # events
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QInputDialog, QMenu, QMessageBox, QToolButton  # widgets
from PySide6.QtGui import QCursor  # pointer

from ..core.shortcuts import ShortcutDef  # registry records
from ..engines import assembly as asm  # empty assembly
from ..engines import cad  # materials
from ..engines import cad_rules as rules_mod  # design rules
from ..engines import cad_templates as tpl  # templates
from ..engines import cad_units as units  # unit systems
from ..engines import configurations as cfgs  # variants
from ..engines import drawing_views as dvw  # sheet formats
from ..engines import features as ftr  # features
from ..engines import refgeom as rg  # reference geometry
from ..cad_api import CadApi  # scripting API
from ..ui.cad_icons import make_icon  # Axiom's own icons
from . import cad_help as helpmod  # help topics
from . import cad_macros as macros  # macros
from . import cad_roadmap as rm  # roadmap text for tools without help
from .cad_units_ui import MmSpinBox  # unit-aware spin box

PREFS_FILE = "cad/ui_prefs.json"  # hidden ribbon tools and the quick-access toolbar
NEVER_HIDE = ("Customize", "Help", "Macro console")  # the buttons that get you back
DEFAULT_QUICK = ("Extrude", "Rebuild")  # tools on the quick-access toolbar until the user changes it


class _WhatsThisFilter(QObject):  # while "What's this" mode is on, a click on a ribbon button shows its help instead of running it
    def __init__(self, page) -> None:  # build
        super().__init__(page)  # parent
        self.page = page  # workspace

    def eventFilter(self, obj, event) -> bool:  # swallow the press and release, show help
        if self.page.whats_this_on and event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease) and isinstance(obj, QToolButton):  # a click while the mode is on
            if event.type() == QEvent.MouseButtonRelease:  # act once
                self.page.help_for_widget(obj)  # show the topic
                self.page.set_whats_this(False)  # one use, like the familiar tool
            return True  # the button never runs
        return False  # normal


class PlatformMixin:  # mixed into the CAD Workspace
    # ---- start-up -----------------------------------------------------------------------
    def _platform_early(self) -> None:  # first thing in build(): units and undo wrappers must exist before widgets and signals
        self._init_cad_settings()  # unit system
        self._install_undo()  # undo wrappers
        self.whats_this_on = False  # "what's this" mode
        self.help_topics = helpmod.load_topics()  # help pages
        self.design_rules = rules_mod.load_rules(self.ctx.project.folder)  # rules
        self.check_results: list = []  # last design-check findings
        self.api = CadApi(self)  # the scripting API (macros get this as `cad`)
        self._macro_trusted = False  # the run warning is shown once per session

    def _platform_ready(self) -> None:  # last thing in build(): everything exists
        self._cad_baseline()  # undo goes back to here
        self.ctx.project.undo.changed.connect(self._refresh_quick)  # undo and redo buttons follow the history
        self._load_prefs()  # ribbon prefs
        self._build_quick_access()  # undo, redo, save and the user's tools above the ribbon
        self._apply_ribbon_prefs()  # hidden tools
        self._register_ribbon_shortcuts()  # every ribbon command gets a registry entry the user can bind
        self._whats_filter = _WhatsThisFilter(self)  # click filter
        for _label, btn in self.all_tool_buttons:  # every ribbon button
            btn.installEventFilter(self._whats_filter)  # help mode
        from .cad_platform_ui import ToolsPanel  # widgets (late: they import this module's helpers)
        self.tools_panel = ToolsPanel(self)  # macros, design checks, help
        self.tools_panel.hide()  # opened from the Tools tab
        self.canvas_layout.insertWidget(max(0, self.canvas_layout.count() - 1), self.tools_panel)  # above the status bar
        self._refresh_units_ui()  # status bar text

    # ---- units ----------------------------------------------------------------------------
    def _units_widget(self) -> QToolButton:  # status bar unit selector
        self.units_label = QToolButton()  # shows the unit system, click to change
        self.units_label.setAutoRaise(True)  # flat
        self.units_label.setToolTip("Unit system for dialogs and labels. The model is always stored in mm. " + units.LIMITS)  # honest
        menu = QMenu(self.units_label)  # list
        for name, u in units.SYSTEMS.items():  # each system
            menu.addAction(u.title, lambda n=name: self.set_units(n))  # switch
        self.units_label.setMenu(menu)  # attach
        self.units_label.setPopupMode(QToolButton.InstantPopup)  # open on click
        self.units_label.setText(units.current().title)  # text
        return self.units_label  # widget

    def set_units(self, name: str) -> bool:  # MMGS, IPS or CGS
        if name not in units.SYSTEMS:  # unknown
            self.ctx.report("Warning", f"Unit system must be one of {', '.join(units.SYSTEMS)}.", "cad")  # explain
            return False  # refused
        self.cad_settings["units"] = name  # remember
        units.set_current(name)  # dialogs read this
        self._save_cad_settings()  # file
        self._refresh_units_ui()  # labels
        self._refresh_part_label()  # mass text
        self.ctx.log(f"Units: {units.current().title}. {units.LIMITS}")  # console
        return True  # done

    def _refresh_units_ui(self) -> None:  # status bar and every unit-aware box
        if hasattr(self, "units_label"):  # built
            self.units_label.setText(units.current().title)  # text
        for box in self.findChildren(MmSpinBox):  # sketch size, depth and the like
            box.retarget()  # new unit

    def _part_text(self, m) -> str:  # the part's mass line, in the active unit system
        u = units.current()  # system
        com = ", ".join(f"{u.to_display(c):.1f}" if u.name == "MMGS" else f"{u.to_display(c):.3f}" for c in m.com_mm)  # centre of mass
        vol = f"{m.volume_mm3 / 1000:.2f} cm³" if u.name == "MMGS" else u.volume_text(m.volume_mm3)  # volume
        mass = f"{m.mass_kg * 1000:.1f} g" if u.name == "MMGS" else u.mass_text(m.mass_kg * 1000)  # mass
        return f"Part (features): volume {vol}, mass {mass} ({self.material.currentText()}), CoM {com} {u.length}. {ftr.LIMITS}"  # text with limits

    def _refresh_part_label(self) -> None:  # redo the mass line after a unit change
        if self.part_shape is not None:  # a body exists
            self.part_label.setText(self._part_text(ftr.mass_props(self.part_shape, self._part_density())))  # new text

    # ---- templates -------------------------------------------------------------------------
    def template_names(self, kind: str | None = None) -> list[str]:  # built-in and project templates
        return [t.name for t in tpl.list_templates(self.ctx.project.folder, kind)]  # names

    def new_from_template(self, name: str) -> bool:  # reset the document to a template: part and assembly templates clear the model, drawing templates only set the sheet
        t = tpl.find(self.ctx.project.folder, name)  # template
        if t is None:  # unknown
            self.ctx.report("Warning", f"No template called '{name}'.", "cad")  # explain
            return False  # refused
        st = self._cad_state()  # current snapshot
        if t.kind in ("part", "assembly"):  # a fresh document
            st.update(features=[], sketches=[], extrudes=[], assembly=asm.Assembly(), refs=rg.RefSet(), configset=cfgs.ConfigSet(), rollback=None, props={}, drawing={})  # empty model
        st["units"] = t.units  # unit system
        if t.material in cad.DENSITIES:  # known material
            st["material"] = t.material  # set
        fmt = t.sheet_format if t.sheet_format in dvw.FORMATS else "A3"  # sheet
        st["drawing"] = {**st["drawing"], "fmt": fmt, **({"projection": t.projection} if t.projection else {})}  # default sheet format
        st["props"] = {**st["props"], "part": {**st["props"].get("part", {}), **t.properties}}  # properties
        self._cad_apply(st)  # make it so (the wrapper pushes one undo step)
        self.ctx.log(f"New from template '{t.name}': {units.get(t.units).title}, {t.material}, sheet {fmt}. {tpl.LIMITS}")  # console
        return True  # done

    def save_as_template(self, name: str, kind: str = "part", description: str = "") -> bool:  # keep the current units, material, sheet format and part properties as a project template
        fmt = self.drawing_options().get("fmt", "A3")  # sheet
        t = tpl.Template(name.strip(), kind, self.cad_settings.get("units", "MMGS"), self.material.currentText(), fmt, self.drawing_options().get("projection", ""), dict(self.cad_properties.get("part", {})), description)  # record
        try:  # name rules
            tpl.save_template(self.ctx.project.folder, t)  # write
        except ValueError as exc:  # bad or taken name
            self.ctx.report("Warning", f"Template: {exc}", "cad")  # explain
            return False  # refused
        self.ctx.project.dirty = True  # unsaved change
        return True  # done

    def _ask_template(self, kind: str | None = None) -> str | None:  # pick a template (tests replace this)
        names = self.template_names(kind)  # choices
        name, ok = QInputDialog.getItem(self, "New from template", "Template", names, 0, False)  # dialog
        return name if ok else None  # value or cancel

    def new_from_template_tool(self) -> bool:  # ribbon Tools > New from template
        name = self._ask_template()  # which
        if name is None:  # cancelled
            return False  # nothing
        if self.features or self.sketches or self.assembly.components:  # replaces work (it can be undone)
            if QMessageBox.question(self, "New from template", "This replaces the current part, sketches and assembly. You can undo it with Ctrl+Z. Continue?") != QMessageBox.Yes:  # asked
                return False  # kept
        return self.new_from_template(name)  # do it

    def save_template_tool(self) -> bool:  # ribbon Tools > Save as template
        text, ok = QInputDialog.getText(self, "Save as template", "Template name")  # dialog
        return bool(ok and text.strip()) and self.save_as_template(text)  # save

    def units_tool(self) -> None:  # ribbon Tools > Units: open the status bar menu
        self.units_label.showMenu()  # menu

    # ---- macros ------------------------------------------------------------------------------
    def macro_start_recording(self) -> None:  # record editing calls from now on
        self.macro_recorder = macros.Recorder()  # fresh
        self.ctx.log("Macro recording started: feature, sketch, assembly and settings edits are written as cad.* calls.")  # console

    def macro_stop_recording(self) -> str:  # stop and return the script
        rec, self.macro_recorder = self.macro_recorder, None  # detach
        self.ctx.log("Macro recording stopped.")  # console
        return rec.text() if rec else ""  # script

    def toggle_recording(self) -> None:  # ribbon Tools > Record macro
        self.show_macros()  # console
        self.tools_panel.macro_tab.toggle_record()  # start or stop

    def _confirm_macro_run(self) -> bool:  # the sandbox warning, once per session (tests replace this)
        if self._macro_trusted:  # already accepted
            return True  # go
        ok = QMessageBox.warning(self, "Run macro", macros.WARNING + "\n\nRun it?", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes  # asked
        self._macro_trusted = ok  # remember for this session
        return ok  # answer

    def run_macro(self, code: str, name: str = "Macro") -> tuple[bool, str]:  # run a script as ONE undo step; a failing macro is rolled back. Returns (ok, printed text or the error)
        if not self._confirm_macro_run():  # user said no
            return False, "Cancelled: macros are not run without confirmation."  # explain
        undo = self.ctx.project.undo  # history
        before = len(undo.history())  # steps so far
        self.macro_running = True  # not recorded
        try:  # run
            with self.api.group(f"Macro: {name}"):  # one undo step
                printed = macros.run_macro(code, self.api)  # user code
        except (macros.MacroError, Exception) as exc:  # failed
            self.macro_running = False  # leave
            if len(undo.history()) > before:  # something changed
                undo.undo()  # roll back
                undo._undone.pop()  # and forget the rolled-back step (it is not a redo)
                undo.changed.emit()  # tell the UI
            return False, f"{exc}\n(Changes made by the macro were rolled back.)"  # message
        self.macro_running = False  # leave
        return True, printed  # done

    def macro_names(self) -> list[str]:  # saved macros
        return macros.list_macros(self.ctx.project.folder)  # names

    def save_macro(self, name: str, code: str) -> bool:  # write cad/macros/<name>.py
        try:  # name rules
            macros.save_macro(self.ctx.project.folder, name, code)  # write
        except macros.MacroError as exc:  # bad name
            self.ctx.report("Warning", f"Macro: {exc}", "cad")  # explain
            return False  # refused
        self.ctx.project.dirty = True  # unsaved change
        return True  # done

    def load_macro(self, name: str) -> str:  # text of a saved macro
        return macros.load_macro(self.ctx.project.folder, name)  # text

    def show_macros(self) -> None:  # ribbon Tools > Macro console
        self.tools_panel.show_tab("macros")  # open

    # ---- design checks -------------------------------------------------------------------------
    def save_design_rules(self, rules: rules_mod.Rules) -> None:  # keep edited rules in the project
        self.design_rules = rules  # use them
        rules_mod.save_rules(self.ctx.project.folder, rules)  # file
        self.ctx.project.dirty = True  # unsaved change

    def run_design_checks(self, report: bool = True) -> list:  # check the part and the drawing options against the rules; findings go to the Problems tab
        found = []  # findings
        if self.part_shape is not None:  # a part exists
            found += rules_mod.check_shape(self.part_shape, self.design_rules)  # geometry rules
        found += rules_mod.check_drawing(self.drawing_options() or None, self.cad_properties.get("part", {}), self.design_rules)  # drawing rules
        self.check_results = found  # keep for the table
        if report:  # tell the Problems tab
            for v in found:  # each
                self.ctx.report("Warning", f"Design rule: {v.message}", "cad")  # row
            self.ctx.log(f"Design checks: {len(found)} finding(s). {rules_mod.LIMITS}")  # console
        if hasattr(self, "tools_panel"):  # table
            self.tools_panel.checks_tab.show_results(found)  # list
        return found  # findings

    def show_checks(self) -> None:  # ribbon Tools > Design checks
        self.tools_panel.show_tab("checks")  # open
        self.run_design_checks()  # run now

    # ---- help ---------------------------------------------------------------------------------------
    def show_help(self, topic_id: str | None = None) -> None:  # ribbon Tools > Help
        self.tools_panel.show_tab("help")  # open
        self.tools_panel.help_tab.open_topic(topic_id or helpmod.INDEX)  # page

    def help_topic_for(self, label: str) -> helpmod.Topic:  # the page for a ribbon button, or an honest fallback
        topic = helpmod.topic_for_tool(self.help_topics, label)  # page
        if topic is not None:  # found
            return topic  # it
        item = next((i for i in rm.ROADMAP if label.lower() in i.name.lower()), None)  # roadmap row with that name
        return helpmod.fallback(label, item.note if item else "", rm.LABEL[item.status] if item else "")  # honest

    def help_for_widget(self, widget) -> bool:  # open the help of the ribbon button that contains this widget; False when it is not one
        while widget is not None:  # walk up
            label = next((lab for lab, btn in self.all_tool_buttons if btn is widget), None)  # a ribbon button?
            if label:  # yes
                self.tools_panel.show_tab("help")  # open
                self.tools_panel.help_tab.show_topic(self.help_topic_for(label))  # page
                return True  # done
            widget = widget.parentWidget()  # up
        return False  # not a tool

    def context_help(self) -> None:  # F1: help for the ribbon button under the pointer (or with keyboard focus); otherwise the index
        target = QApplication.widgetAt(QCursor.pos())  # under the pointer
        if not self.help_for_widget(target) and not self.help_for_widget(QApplication.focusWidget()):  # not a tool
            self.show_help()  # index

    def toggle_whats_this(self) -> None:  # ribbon Tools > What's this
        self.set_whats_this(not self.whats_this_on)  # flip

    def set_whats_this(self, on: bool) -> None:  # "What's this" mode: next click on a tool shows its help instead of running it
        self.whats_this_on = on  # state
        self.ribbon_tabs_widget.setCursor(Qt.WhatsThisCursor if on else Qt.ArrowCursor)  # pointer
        self.ctx.log("What's this: click a ribbon button to read about it." if on else "What's this: off.")  # console

    def start_tour(self) -> None:  # getting-started tour
        from .cad_platform_ui import TourDialog  # widget
        TourDialog(self).exec()  # modal steps

    # ---- ribbon preferences and the quick-access toolbar ----------------------------------------------
    def _load_prefs(self) -> None:  # hidden tools and quick-access list
        self.ui_prefs = {"hidden": [], "quick": list(DEFAULT_QUICK)}  # defaults
        try:  # tolerate a damaged file
            data = json.loads(self.ctx.project.path(PREFS_FILE).read_text(encoding="utf-8"))  # saved
            self.ui_prefs["hidden"] = [str(x) for x in data.get("hidden", [])]  # names
            self.ui_prefs["quick"] = [str(x) for x in data.get("quick", DEFAULT_QUICK)]  # names
        except (OSError, ValueError, AttributeError):  # missing or broken
            pass  # defaults

    def _save_prefs(self) -> None:  # write cad/ui_prefs.json
        path = self.ctx.project.path(PREFS_FILE)  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(json.dumps(self.ui_prefs, indent=2), encoding="utf-8")  # save
        self.ctx.project.dirty = True  # unsaved change

    def set_tool_visible(self, label: str, visible: bool) -> None:  # hide or show a ribbon tool (every button with that name)
        if label in NEVER_HIDE and not visible:  # keep the way back
            return  # ignored
        hidden = set(self.ui_prefs["hidden"])  # current
        (hidden.discard if visible else hidden.add)(label)  # change
        self.ui_prefs["hidden"] = sorted(hidden)  # store
        self._apply_ribbon_prefs()  # apply
        self._save_prefs()  # file

    def _apply_ribbon_prefs(self) -> None:  # hide the chosen tools
        hidden = set(self.ui_prefs["hidden"])  # names
        for label, btn in self.all_tool_buttons:  # every button
            btn.setVisible(label not in hidden)  # shown unless hidden

    def set_quick_tools(self, labels: list[str]) -> None:  # which ribbon tools sit on the quick-access toolbar
        self.ui_prefs["quick"] = [x for x in labels if x in self.tool_buttons and self.tool_buttons[x].isEnabled()]  # known tools only
        self._save_prefs()  # file
        self._build_quick_access()  # rebuild the bar

    def reset_ribbon_prefs(self) -> None:  # show everything again, default quick-access tools
        self.ui_prefs = {"hidden": [], "quick": list(DEFAULT_QUICK)}  # defaults
        self._save_prefs()  # file
        self._apply_ribbon_prefs()  # show
        self._build_quick_access()  # bar

    def _build_quick_access(self) -> None:  # undo, redo, save, then the user's tools
        old = getattr(self, "quick_bar", None)  # previous bar
        if old is not None:  # rebuilding
            self.layout().removeWidget(old)  # out of the layout
            old.deleteLater()  # drop it
        bar = QFrame()  # strip
        bar.setObjectName("CadQuickAccess")  # style hook
        bar.setStyleSheet("#CadQuickAccess{background:#E9ECF1;border-bottom:1px solid #C5CAD3;} #CadQuickAccess QToolButton{border:1px solid transparent;padding:1px 3px;font-size:11px;color:#1F2937;} #CadQuickAccess QToolButton:hover:enabled{background:#DCE8FA;border:1px solid #9DBCE8;} #CadQuickAccess QToolButton:disabled{color:#9AA0A8;}")  # light strip
        row = QHBoxLayout(bar)  # buttons
        row.setContentsMargins(4, 1, 4, 1)  # tight
        row.setSpacing(2)  # tight
        self.quick_buttons: dict[str, QToolButton] = {}  # by name
        win = self.window()  # main window (has undo, redo, save_project)

        def add(name: str, kind: str, tip: str, fn) -> QToolButton:  # one button
            b = QToolButton()  # button
            b.setIcon(make_icon(kind, "#374151", 20))  # icon
            b.setIconSize(QSize(18, 18))  # size
            b.setToolTip(tip)  # tip
            b.clicked.connect(lambda _c=False: fn())  # run
            row.addWidget(b)  # add
            self.quick_buttons[name] = b  # keep
            return b  # button
        stack = self.ctx.project.undo  # history
        add("Undo", "rebuild", "Undo (Ctrl+Z)", lambda: win.undo() if hasattr(win, "undo") and win is not self else stack.undo())  # undo
        add("Redo", "rebuild", "Redo (Ctrl+Y)", lambda: win.redo() if hasattr(win, "redo") and win is not self else stack.redo())  # redo
        add("Save", "folder", "Save the project (Ctrl+S)", lambda: win.save_project() if hasattr(win, "save_project") and win is not self else None)  # save
        for label in self.ui_prefs["quick"]:  # the user's tools
            src = self.tool_buttons.get(label)  # ribbon button
            if src is not None and src.isEnabled():  # works today
                b = add(label, "extrude", label, src.click)  # same action
                b.setIcon(src.icon())  # same icon
                b.setText(label)  # name next to the icon
                b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)  # icon and text
        row.addStretch(1)  # push left

        self.quick_bar = bar  # keep
        self._refresh_quick()  # enabled state now
        self.layout().insertWidget(0, bar)  # above the ribbon

    def _refresh_quick(self) -> None:  # undo and redo buttons follow the history
        stack = self.ctx.project.undo  # history
        for name, ok in (('Undo', stack.can_undo()), ('Redo', stack.can_redo())):  # both
            b = self.quick_buttons.get(name)  # button
            if b is not None:  # built
                b.setEnabled(ok)  # state

    # ---- shortcuts (every key lives in the central registry) ----------------------------------------------------
    def _register_ribbon_shortcuts(self) -> None:  # make sure every working ribbon command has a registry entry the user can give a key (Settings or the Customize dialog)
        reg = self.ctx.shortcuts  # central registry
        known = {d.method for d in reg.for_scope("cad")}  # methods that already have an entry
        for tab in self._ribbon_spec().values():  # each ribbon tab
            for label, _kind, method, _note in tab:  # each tool
                if method and method not in known:  # no entry yet
                    reg.defs[f"cad.cmd_{method}"] = ShortcutDef(f"cad.cmd_{method}", "cad", label, (), "Ribbon commands", method=method, origin="axiom")  # no default key
                    known.add(method)  # once

    def _ribbon_spec(self) -> dict:  # the RIBBON table of cad.py
        from .cad import RIBBON  # late import: cad.py imports this module
        return RIBBON  # tabs

    def set_shortcut(self, action_id: str, keys: list[str]) -> list[str]:  # give a CAD command keys through the registry; returns clash messages (the change is undone when there are any)
        reg = self.ctx.shortcuts  # central registry
        old = reg.keys(action_id)  # to roll back
        reg.set_keys(action_id, keys)  # change
        clashes = [c.message for c in reg.clashes("cad") if action_id in (c.first, c.second)]  # problems this change causes
        if clashes:  # refuse
            reg.set_keys(action_id, list(old))  # back
            return clashes  # tell why
        win = self.window()  # main window saves and rebinds
        if hasattr(win, "shortcuts_changed") and win is not self:  # in the app
            win.shortcuts_changed()  # save and rebind
        return []  # fine

    def customize_tool(self) -> None:  # ribbon Tools > Customize
        from .cad_platform_ui import CustomizeDialog  # widget
        CustomizeDialog(self).exec()  # modal
