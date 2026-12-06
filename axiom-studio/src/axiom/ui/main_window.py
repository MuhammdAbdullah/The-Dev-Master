"""The Axiom Studio main window: menus, slim navigation strip, top bar, workspaces, bottom dock and assistant corner."""  # module purpose

from __future__ import annotations  # allow modern type hints

import importlib  # load workspace modules lazily

from PySide6.QtCore import QPropertyAnimation, Qt  # flags and fades
from PySide6.QtGui import QAction  # menu actions (keys come from the shortcut registry)
from PySide6.QtWidgets import (QApplication, QGraphicsOpacityEffect, QFileDialog, QFrame, QHBoxLayout,  # widgets
                               QInputDialog, QLabel, QLineEdit, QListWidget,  # more widgets
                               QMainWindow, QMessageBox, QPlainTextEdit,  # more widgets
                               QPushButton, QSplitter, QStackedWidget,  # more widgets
                               QTabWidget, QToolButton, QVBoxLayout, QWidget)  # more widgets

from .. import __version__  # version for the About box
from ..assistant.provider import AssistantContext  # what the assistant sees
from ..core.navigation import Location, NavigationHistory, SelectionItem  # back/forward
from ..core.project import Project  # projects
from ..workspaces.registry import GROUPS, WORKSPACES, by_id, shortcut_for  # workspace list
from ..workspaces.related import related_to, short_label  # related workspaces for the slim strip
from .assistant_panel import AssistantPanel  # assistant
from .context import AppContext  # shared state
from .settings_page import SettingsPage  # settings screen
from .shortcuts_ui import ShortcutHelpOverlay, ShortcutManager  # central keyboard shortcuts
from .switcher import WorkspaceMap, WorkspaceSwitcher  # switcher and map
from .theme import WORKSPACE_THEMES, stylesheet, workspace_tokens  # colours
from .workspace_base import PlaceholderWorkspace, WorkspaceWidget  # workspace skeleton

SETTINGS_ID = "settings"  # pseudo-workspace id for the Settings screen


class Rail(QFrame):  # slim navigation strip on the left: hub, current workspace, related ones, recent, All, Settings
    """Shows only what matters for the current work; everything else is one click away under All (map) or Ctrl K."""  # class purpose

    WIDTH = 68  # strip width in pixels (the old rail was 240)

    def __init__(self, on_pick, on_all=None) -> None:  # on_pick(workspace_id) on click; on_all() opens the full list
        super().__init__()  # Qt frame setup
        self.setObjectName("Rail")  # rail style
        self.setFixedWidth(self.WIDTH)  # slim
        self.on_pick = on_pick  # switch callback
        self.on_all = on_all or (lambda: None)  # All workspaces callback
        self.recent: list[str] = []  # recently used workspaces, newest first
        self.buttons: dict[str, QToolButton] = {}  # visible buttons by workspace id
        self.layout_ = QVBoxLayout(self)  # vertical layout
        self.layout_.setContentsMargins(4, 6, 4, 6)  # small margin
        self.layout_.setSpacing(2)  # tight
        self.current = "hub"  # active workspace
        self._rebuild()  # first fill

    def _button(self, wid: str, active: bool = False) -> QToolButton:  # one icon button with a short label
        spec = None if wid in (SETTINGS_ID, "__all__") else by_id(wid)  # workspace record
        icon = "⚙" if wid == SETTINGS_ID else "▦" if wid == "__all__" else spec.icon  # glyph
        label = "Settings" if wid == SETTINGS_ID else "All" if wid == "__all__" else short_label(wid)  # short label
        hue = spec.hue if spec else "#A9B1BF"  # colour
        btn = QToolButton()  # button
        btn.setObjectName("RailButton")  # style
        btn.setText(f"{icon}\n{label}")  # glyph over label
        btn.setToolButtonStyle(Qt.ToolButtonTextOnly)  # text only (glyphs are our own)
        btn.setFixedSize(self.WIDTH - 8, 48)  # square-ish
        tip = "Settings" if wid == SETTINGS_ID else "All workspaces (Ctrl M map, Ctrl K search)" if wid == "__all__" else f"{spec.title} ({shortcut_for(wid) or 'Ctrl Tab'})"  # tooltip
        btn.setToolTip(tip)  # tooltip
        style = f"border-left: 3px solid {hue}; font-weight: 600; color: {hue};" if active else ""  # coloured bar on the active one
        btn.setStyleSheet(style)  # apply
        if wid == "__all__":  # full list
            btn.clicked.connect(lambda: self.on_all())  # open the map
        else:  # a workspace or Settings
            btn.clicked.connect(lambda _=False, i=wid: self.on_pick(i))  # switch
        return btn  # button

    def _heading(self, text: str) -> None:  # small group label
        lab = QLabel(text)  # label
        lab.setObjectName("RailGroup")  # style
        lab.setAlignment(Qt.AlignCenter)  # centred
        self.layout_.addWidget(lab)  # add

    def _rebuild(self) -> None:  # refill the strip for the current workspace
        while self.layout_.count():  # clear old widgets
            item = self.layout_.takeAt(0)  # next
            w = item.widget()  # the widget, if any
            if w is not None:  # a widget
                w.hide()  # stop drawing it at once
                w.setParent(None)  # detach from the strip
                w.deleteLater()  # delete it
        self.buttons = {}  # forget old buttons
        shown: list[str] = []  # ids already on the strip
        def add(wid: str) -> None:  # add one workspace button
            if wid in shown:  # no duplicates
                return  # skip
            btn = self._button(wid, wid == self.current)  # button
            self.buttons[wid] = btn  # remember
            self.layout_.addWidget(btn)  # add
            shown.append(wid)  # mark
        add("hub")  # project hub always first
        if self.current not in ("hub", SETTINGS_ID):  # the workspace in use
            self._heading("NOW")  # label
            add(self.current)  # it
        related = [w for w in related_to(self.current) if w not in shown]  # related ones
        if related:  # any
            self._heading("RELATED")  # label
            for wid in related:  # each
                add(wid)  # button
        recent = [w for w in self.recent if w not in shown][:2]  # up to two recent others
        if recent:  # any
            self._heading("RECENT")  # label
            for wid in recent:  # each
                add(wid)  # button
        self.layout_.addStretch(1)  # push the rest down
        all_btn = self._button("__all__")  # every workspace
        self.buttons["__all__"] = all_btn  # remember
        self.layout_.addWidget(all_btn)  # add
        gear = self._button(SETTINGS_ID, self.current == SETTINGS_ID)  # settings
        self.buttons[SETTINGS_ID] = gear  # remember
        self.layout_.addWidget(gear)  # add

    def set_active(self, workspace_id: str) -> None:  # new current workspace: show its related ones
        if self.current not in (workspace_id, SETTINGS_ID):  # leaving a workspace
            self.recent = [self.current] + [w for w in self.recent if w != self.current][:5]  # remember it
        self.current = workspace_id  # store
        self._rebuild()  # refill


class MainWindow(QMainWindow):  # the one window of Axiom Studio
    """Owns navigation; workspaces are created the first time they are opened."""  # class purpose

    def __init__(self, ctx: AppContext) -> None:  # build the window
        super().__init__()  # Qt window setup
        self.ctx = ctx  # shared state
        self.resize(1440, 900)  # starting size
        self.setMinimumSize(1024, 640)  # panels collapse below 1280 but keep working
        self.nav = NavigationHistory("hub")  # start at the project hub
        self.pages: dict[str, QWidget] = {}  # created workspace widgets by id
        self.confirm_close = True  # ask about unsaved changes on close (tests turn this off)
        self.shortcut_manager = ShortcutManager(self, ctx.shortcuts)  # every key comes from the registry
        self.help_overlay: ShortcutHelpOverlay | None = None  # F1 overlay, built on first use
        self._build_menus()  # File .. Help
        central = QWidget()  # window body
        self.setCentralWidget(central)  # install it
        body = QHBoxLayout(central)  # rail | main column
        body.setContentsMargins(0, 0, 0, 0)  # no margin
        body.setSpacing(0)  # no gap
        self.rail = Rail(self.open_workspace, lambda: self.show_map())  # slim strip: hub, current, related, recent, All, Settings
        body.addWidget(self.rail)  # left
        column = QVBoxLayout()  # top bar, strip, content
        column.setSpacing(0)  # no gaps
        body.addLayout(column, 1)  # takes the rest
        column.addWidget(self._build_top_bar())  # top bar
        self.strip = QFrame()  # workspace colour strip under the top bar
        self.strip.setFixedHeight(3)  # thin line
        column.addWidget(self.strip)  # add it
        self.split = QSplitter(Qt.Vertical)  # content above, dock below
        column.addWidget(self.split, 1)  # fill
        self.stack = QStackedWidget()  # one page per workspace
        self.split.addWidget(self.stack)  # top part
        self.split.addWidget(self._build_dock())  # bottom dock
        self.split.setSizes([700, 180])  # starting heights
        self.assistant = AssistantPanel(ctx, self.assistant_context)  # assistant panel
        self.assistant.setParent(central)  # float over the body
        self.assistant.hide()  # closed until asked
        self.assistant.pages = lambda: dict(self.pages)  # open pages, so unsaved editors are saved before the assistant reads files
        self.assistant.reload_pages = self.reload_workspaces  # redraw pages whose files the assistant changed (Apply and Ctrl Z)
        self.assistant_btn = QToolButton(central)  # round button bottom right
        self.assistant_btn.setObjectName("AssistantButton")  # round style
        self.assistant_btn.setText("AI")  # label
        self.assistant_btn.setFixedSize(48, 48)  # round 48 px button
        self.assistant_btn.setToolTip("Assistant (Ctrl J)")  # hint
        self.assistant_btn.clicked.connect(self.toggle_assistant)  # toggle panel
        self._build_shortcuts()  # keyboard shortcuts
        ctx.open_in.connect(self.open_workspace)  # "Open in…" from any workspace
        ctx.log_line.connect(self.console.appendPlainText)  # console output
        ctx.problem.connect(lambda sev, text, ws: self.problems.addItem(f"{sev}: {text} ({ws})"))  # problems list
        ctx.project.undo.changed.connect(self._refresh_edit_actions)  # keep Undo/Redo enabled state right
        self.nav.changed.connect(self._show_location)  # move when history changes
        self.apply_theme()  # colours
        self._show_location(self.nav.current)  # show the hub
        ctx.log(f"Axiom Studio {__version__} started")  # first console line

    # ---- building blocks ---------------------------------------------------
    def _build_menus(self) -> None:  # File, Edit, View, Run, Tools, Help
        mb = self.menuBar()  # Windows-style menu bar
        file_menu = mb.addMenu("&File")  # File menu
        self._add(file_menu, "New project…", "global.new_project", self.new_project)  # new
        self._add(file_menu, "Open project…", "global.open_project", self.open_project)  # open
        self._add(file_menu, "Save", "global.save", self.save_project)  # save
        file_menu.addSeparator()  # divider
        self._add(file_menu, "Exit", "global.exit", self.close)  # exit
        edit = mb.addMenu("&Edit")  # Edit menu
        self.undo_action = self._add(edit, "Undo", "global.undo", self.undo)  # undo
        self.redo_action = self._add(edit, "Redo", "global.redo", self.redo)  # redo
        view = mb.addMenu("&View")  # View menu
        self._add(view, "Switch workspace…", "global.switcher", self.show_switcher)  # switcher
        self._add(view, "Workspace map…", "global.map", self.show_map)  # map
        self._add(view, "Back", "global.back", self.go_back)  # back
        self._add(view, "Forward", "global.forward", self.go_forward)  # forward
        self._add(view, "Toggle light/dark", "", self.toggle_theme)  # theme
        run = mb.addMenu("&Run")  # Run menu
        self._add(run, "Run all (co-simulation)", "", self.run_all)  # one Run button
        tools = mb.addMenu("&Tools")  # Tools menu
        self._add(tools, "Assistant", "global.assistant", self.toggle_assistant)  # assistant
        self._add(tools, "Settings", "global.settings", self.open_settings)  # settings
        help_menu = mb.addMenu("&Help")  # Help menu
        self._add(help_menu, "Keyboard shortcuts…", "global.help_keys", self.show_shortcut_help)  # F1 overlay with the open workspace's keys
        self._add(help_menu, "About Axiom Studio", "", self.about)  # about

    def _add(self, menu, text: str, action_id: str, slot) -> QAction:  # helper: one menu action, keys from the registry
        action = QAction(text, self)  # create it
        if action_id:  # has an entry in the shortcut registry
            self.shortcut_manager.add_menu_action(action_id, action)  # keys come from there (and follow Settings)
        action.triggered.connect(slot)  # wire it
        menu.addAction(action)  # add to menu
        return action  # return it

    def _build_top_bar(self) -> QWidget:  # back/forward, breadcrumb, search, status, Run
        bar = QFrame()  # bar frame
        bar.setObjectName("TopBar")  # bar style
        bar.setFixedHeight(48)  # bar height
        row = QHBoxLayout(bar)  # horizontal layout
        row.setContentsMargins(8, 4, 8, 4)  # small margins
        self.back_btn = QPushButton("←")  # back
        self.back_btn.setToolTip("Back (Alt Left)")  # hint
        self.back_btn.clicked.connect(self.go_back)  # wire
        self.fwd_btn = QPushButton("→")  # forward
        self.fwd_btn.setToolTip("Forward (Alt Right)")  # hint
        self.fwd_btn.clicked.connect(self.go_forward)  # wire
        self.breadcrumb = QPushButton()  # "Project / Workspace ▾" opens the switcher
        self.breadcrumb.setObjectName("Breadcrumb")  # breadcrumb style
        self.breadcrumb.clicked.connect(self.show_switcher)  # wire
        self.carried = QLabel()  # chip that shows the carried selection
        self.carried.setObjectName("Mono")  # mono font
        self.search = QLineEdit()  # Ctrl K search everything
        self.search.setPlaceholderText("Search everything (Ctrl K)")  # hint
        self.search.setMaximumWidth(360)  # keep it compact
        self.search.returnPressed.connect(self.run_search)  # search on Enter
        self.run_status = QLabel("○ Idle")  # shape plus word, never colour alone
        self.bridge = QPushButton(self.ctx.bridge.summary())  # bridge state; click to switch
        self.bridge.clicked.connect(self.show_bridge)  # open the switch list
        self.ctx.bridge.changed.connect(lambda _e: self.bridge.setText(self.ctx.bridge.summary()))  # keep the text current
        self.stop_all_btn = QPushButton("■ STOP ALL")  # always visible in every workspace: stops every motor output
        self.stop_all_btn.setObjectName("Danger")  # red
        self.stop_all_btn.setToolTip("Stop every motor at once, in every workspace (no ramp)")  # hint
        self.stop_all_btn.clicked.connect(lambda: self.ctx.stop_all.emit())  # tell every listener
        run = QPushButton("▶ Run")  # one Run button
        run.setObjectName("Primary")  # primary style
        run.clicked.connect(self.run_all)  # wire
        for w in (self.back_btn, self.fwd_btn, self.breadcrumb, self.carried):  # left side
            row.addWidget(w)  # add
        row.addStretch(1)  # spacer
        for w in (self.search, self.run_status, self.bridge, self.stop_all_btn, run):  # right side
            row.addWidget(w)  # add
        return bar  # finished bar

    def _build_dock(self) -> QWidget:  # Console, Problems, Signals, Terminal
        self.dock = QTabWidget()  # tabbed dock
        self.console = QPlainTextEdit()  # console text
        self.console.setReadOnly(True)  # read only
        self.console.setObjectName("Mono")  # mono font
        self.problems = QListWidget()  # problems list
        self.signals_list = QListWidget()  # signals list
        self.terminal = QPlainTextEdit()  # placeholder terminal
        self.terminal.setPlaceholderText("Terminal: engine output appears here while tools run.")  # hint
        self.dock.addTab(self.console, "Console")  # tab
        self.dock.addTab(self.problems, "Problems")  # tab
        self.dock.addTab(self.signals_list, "Signals")  # tab
        self.dock.addTab(self.terminal, "Terminal")  # tab
        self.ctx.project.model.changed.connect(lambda *_: self._refresh_signals())  # keep Signals fresh
        self._refresh_signals()  # first fill
        return self.dock  # finished dock

    def _build_shortcuts(self) -> None:  # keys that are not in menus (Ctrl+1..9, Ctrl+K, F1), all from the registry
        self.shortcut_manager.bind_globals()  # bind them

    def focus_search(self) -> None:  # Ctrl+K
        self.search.setFocus()  # cursor in the search box
        self.search.selectAll()  # ready to type over

    def open_settings(self) -> None:  # Ctrl+,
        self.open_workspace(SETTINGS_ID)  # Settings screen

    def show_shortcut_help(self) -> None:  # F1 / Ctrl+/: overlay with the open workspace's keys
        if self.help_overlay is None:  # first use
            self.help_overlay = ShortcutHelpOverlay(self)  # build it
        if not self.help_overlay.isHidden():  # already open
            self.help_overlay.close_overlay()  # F1 again closes it
            return  # done
        wid = self.current_workspace_id()  # open workspace
        self.help_overlay.open_for(wid if wid in self.ctx.shortcuts.scope_ids() else "global")  # its keys

    def shortcuts_changed(self) -> None:  # Settings changed a key: save it and rebind
        self.ctx.settings.shortcut_overrides = self.ctx.shortcuts.overrides()  # only the changed keys
        self.ctx.settings.save()  # remember them
        self.shortcut_manager.refresh()  # live at once

    # ---- navigation ---------------------------------------------------------
    def open_workspace(self, workspace_id: str) -> None:  # go to a workspace, carrying the selection
        carried = self.ctx.project.selection.primary  # what is selected now
        self.nav.go(workspace_id, carried)  # record and move (changed signal shows it)

    def go_back(self) -> None:  # Alt Left
        self.nav.back()  # move back

    def go_forward(self) -> None:  # Alt Right
        self.nav.forward()  # move forward

    def page_for(self, workspace_id: str) -> QWidget:  # create a workspace page the first time
        if workspace_id not in self.pages:  # not created yet
            if workspace_id == SETTINGS_ID:  # settings screen
                page = SettingsPage(self.ctx)  # build it
                page.applied.connect(self.apply_theme)  # re-theme on save
                page.shortcuts_changed.connect(self.shortcuts_changed)  # key edits apply at once
            else:  # a real workspace
                spec = by_id(workspace_id)  # its description
                cls = PlaceholderWorkspace  # default page
                if spec.module:  # has its own module
                    try:  # a broken workspace must not stop the app
                        module = importlib.import_module(spec.module)  # load it now (lazy)
                        cls = getattr(module, "Workspace", PlaceholderWorkspace)  # its Workspace class
                    except Exception as exc:  # import failed
                        self.ctx.report("Error", f"Could not load {spec.title}: {exc}", spec.id)  # show in Problems
                page = cls(spec, self.ctx)  # build it
            self.pages[workspace_id] = page  # remember it
            self._theme_page(workspace_id, page)  # its familiar colours
            self.stack.addWidget(page)  # add to the stack
        return self.pages[workspace_id]  # the page

    def _show_location(self, loc: Location) -> None:  # make the window match a history location
        page = self.page_for(loc.workspace)  # get or create the page
        changed = self.stack.currentWidget() is not page  # a real switch
        self.stack.setCurrentWidget(page)  # show it
        if changed and not self.ctx.settings.reduce_motion:  # short fade so different workspace colours do not flash
            effect = QGraphicsOpacityEffect(page)  # opacity on the page
            page.setGraphicsEffect(effect)  # attach
            anim = QPropertyAnimation(effect, b"opacity", self)  # fade in
            anim.setDuration(140)  # quick
            anim.setStartValue(0.55)  # start dimmed
            anim.setEndValue(1.0)  # end solid
            anim.finished.connect(lambda p=page: p.setGraphicsEffect(None))  # remove the effect afterwards (keeps drawing fast)
            anim.start()  # run
            self._fade = anim  # keep it alive
        self.rail.set_active(loc.workspace)  # rail highlight
        title = "Settings" if loc.workspace == SETTINGS_ID else by_id(loc.workspace).title  # workspace name
        hue = "#A9B1BF" if loc.workspace == SETTINGS_ID else by_id(loc.workspace).hue  # workspace colour
        self.strip.setStyleSheet(f"background: {hue};")  # colour strip
        self.breadcrumb.setText(f"{self.ctx.project.model.name} / {title} ▾")  # breadcrumb
        self.breadcrumb.setToolTip(f"Theme: {self.theme_name(loc.workspace)} (Settings > Workspace themes)")  # which colours this workspace uses
        self.setWindowTitle(f"{title} - {self.ctx.project.model.name} - Axiom Studio")  # window title
        self.carried.setText(f"carried: {loc.carried.label}" if loc.carried else "")  # carried chip
        self.back_btn.setEnabled(self.nav.can_back())  # back state
        self.fwd_btn.setEnabled(self.nav.can_forward())  # forward state
        if isinstance(page, WorkspaceWidget):  # real workspace
            page.activated(loc.carried)  # let it highlight the carried item
        self.shortcut_manager.activate(loc.workspace, page if isinstance(page, WorkspaceWidget) else None)  # this workspace's familiar keys
        self.assistant.refresh_header()  # assistant sees the new workspace

    def current_workspace_id(self) -> str:  # id of the visible workspace
        return self.nav.current.workspace  # from history

    # ---- dialogs and actions ---------------------------------------------
    def show_switcher(self) -> None:  # Ctrl Tab
        dlg = WorkspaceSwitcher(self)  # build it
        if dlg.exec() and dlg.chosen:  # user picked one
            self.open_workspace(dlg.chosen)  # go there

    def show_bridge(self) -> None:  # Device Bridge switch list
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout  # local widgets
        dlg = QDialog(self)  # dialog
        dlg.setWindowTitle("Device Bridge")  # title
        form = QFormLayout(dlg)  # rows
        form.addRow(QLabel("Switch one part at a time. Switching to real never starts hardware by itself."))  # rule
        pickers = {}  # entry id -> combo
        from PySide6.QtWidgets import QComboBox  # picker
        for entry in self.ctx.bridge.entries.values():  # each item
            combo = QComboBox()  # picker
            combo.addItems([f"virtual: {entry.virtual}", f"real: {entry.real}"])  # two choices
            combo.setCurrentIndex(0 if entry.mode == "virtual" else 1)  # current
            form.addRow(entry.label, combo)  # row
            pickers[entry.id] = combo  # remember
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK / Cancel
        buttons.accepted.connect(dlg.accept)  # OK
        buttons.rejected.connect(dlg.reject)  # Cancel
        form.addRow(buttons)  # add
        if dlg.exec():  # confirmed
            for eid, combo in pickers.items():  # each item
                mode = "virtual" if combo.currentIndex() == 0 else "real"  # chosen mode
                if mode != self.ctx.bridge.mode(eid):  # changed
                    self.ctx.bridge.set_mode(eid, mode)  # switch
                    self.ctx.log(f"Device Bridge: {self.ctx.bridge.entries[eid].label} is now {mode}")  # console

    def show_map(self) -> None:  # Ctrl M
        WorkspaceMap(list(self.ctx.project.model.links.values()), self).exec()  # show links

    def run_search(self) -> None:  # Ctrl K search across parts, signals and workspaces
        text = self.search.text().strip().lower()  # query
        m = self.ctx.project.model  # short name
        for part in m.parts.values():  # parts first
            if text and text in f"{part.designator} {part.value}".lower():  # match
                self.ctx.project.selection.set([SelectionItem("part", part.id, part.designator)])  # select it
                self.ctx.log(f"Found part {part.designator}")  # console note
                return  # stop at the first match
        for sig in m.signals.values():  # then signals
            if text and text in sig.name.lower():  # match
                self.ctx.project.selection.set([SelectionItem("signal", sig.id, sig.name)])  # select it
                self.ctx.log(f"Found signal {sig.name}")  # console note
                return  # stop
        for spec in WORKSPACES:  # then workspaces
            if text and text in spec.title.lower():  # match
                self.open_workspace(spec.id)  # go there
                return  # stop
        self.ctx.log(f"Nothing found for '{text}'")  # no match

    def toggle_assistant(self) -> None:  # Ctrl J
        self.assistant.setVisible(not self.assistant.isVisible())  # show or hide
        self.assistant.refresh_header()  # up-to-date header
        self._place_assistant()  # position it
        if self.assistant.isVisible():  # just opened
            self.assistant.input.setFocus()  # ready to type

    def assistant_context(self) -> AssistantContext:  # what the assistant may see
        m = self.ctx.project.model  # short name
        wid = self.current_workspace_id() if hasattr(self, "nav") else "hub"  # active workspace
        title = "Settings" if wid == SETTINGS_ID else by_id(wid).title  # its title
        summary = {"name": m.name, "parts": [f"{p.designator} {p.value}" for p in m.parts.values()][:200], "signals": [s.name for s in m.signals.values()][:200]}  # small summary
        return AssistantContext(title, [i.label for i in self.ctx.project.selection.items], summary, wid)  # context, with the id that picks the tools

    def reload_workspaces(self, ids) -> None:  # open pages re-read files the assistant changed (Apply and Ctrl Z)
        from ..assistant.refresh import refresh_page  # per-workspace refresh through each page's own methods
        for wid in ids:  # each page to redraw
            refresh_page(wid, self.pages.get(wid), self.ctx.log)  # pages not opened yet read the files when first shown

    def _place_assistant(self) -> None:  # keep the button and panel in the bottom-right corner
        body = self.centralWidget()  # window body
        w, h = body.width(), body.height()  # its size
        self.assistant_btn.move(w - 68, h - 68)  # button 20 px from the corner
        self.assistant_btn.raise_()  # keep it on top
        self.assistant.setFixedHeight(max(360, min(780, h - 100)))  # panel height (room for chat, preview and code)
        self.assistant.move(w - self.assistant.width() - 20, h - self.assistant.height() - 76)  # above the button
        self.assistant.raise_()  # keep it on top

    def resizeEvent(self, event) -> None:  # window resized
        super().resizeEvent(event)  # default handling
        self._place_assistant()  # keep the corner layout
        if self.help_overlay is not None and not self.help_overlay.isHidden():  # help open
            self.help_overlay.setGeometry(self.centralWidget().rect())  # keep it covering the body

    def showEvent(self, event) -> None:  # window shown
        super().showEvent(event)  # default handling
        self._place_assistant()  # place the corner button

    def undo(self) -> None:  # Ctrl Z
        cmd = self.ctx.project.undo.undo()  # undo one step
        if cmd:  # something undone
            self.ctx.log(f"Undo: {cmd.name}")  # console note

    def redo(self) -> None:  # Ctrl Y
        cmd = self.ctx.project.undo.redo()  # redo one step
        if cmd:  # something redone
            self.ctx.log(f"Redo: {cmd.name}")  # console note

    def _refresh_edit_actions(self) -> None:  # enable Undo/Redo only when possible
        self.undo_action.setEnabled(self.ctx.project.undo.can_undo())  # undo state
        self.redo_action.setEnabled(self.ctx.project.undo.can_redo())  # redo state

    def _refresh_signals(self) -> None:  # fill the Signals dock tab
        self.signals_list.clear()  # empty it
        for sig in sorted(self.ctx.project.model.signals.values(), key=lambda s: s.name):  # sorted by name
            self.signals_list.addItem(f"{sig.name}  ({sig.kind})")  # one row

    def run_all(self) -> None:  # the one Run button
        self.run_status.setText("○ Idle")  # nothing to co-simulate yet
        self.ctx.log("Run: co-simulation is not built yet. Use the Run buttons inside each workspace.")  # honest message

    def new_project(self) -> None:  # File > New project
        folder = QFileDialog.getExistingDirectory(self, "Choose an empty folder for the new project")  # pick folder
        if not folder:  # cancelled
            return  # do nothing
        name, ok = QInputDialog.getText(self, "Project name", "Name:")  # ask for a name
        if ok and name:  # confirmed
            self._switch_project(Project.create(folder, name))  # create and open

    def open_project(self) -> None:  # File > Open project
        folder = QFileDialog.getExistingDirectory(self, "Open an Axiom Studio project folder")  # pick folder
        if folder:  # chosen
            self._switch_project(Project.open(folder))  # open it

    def _switch_project(self, project: Project) -> None:  # replace the open project
        self.ctx.project = project  # new project
        for page in list(self.pages.values()):  # drop old pages; they belong to the old project
            self.stack.removeWidget(page)  # remove from stack
            page.deleteLater()  # free it
        self.pages.clear()  # forget them
        project.model.changed.connect(lambda *_: self._refresh_signals())  # signals dock follows the new model
        project.undo.changed.connect(self._refresh_edit_actions)  # edit menu follows the new undo stack
        self.ctx.settings.recent_projects = [str(project.folder)] + [p for p in self.ctx.settings.recent_projects if p != str(project.folder)][:9]  # recent list
        self.ctx.settings.save()  # remember it
        self._refresh_signals()  # fill signals
        self.nav = NavigationHistory("hub")  # fresh history
        self.nav.changed.connect(self._show_location)  # reconnect
        self._show_location(self.nav.current)  # show the hub
        self.ctx.log(f"Opened project {project.model.name}")  # console note

    def save_project(self) -> None:  # Ctrl S
        path = self.ctx.project.save()  # write model
        self.ctx.log(f"Saved {path}")  # console note

    def apply_theme(self) -> None:  # shell in the global theme, each workspace page in its own (or the global one)
        QApplication.instance().setStyleSheet(stylesheet(self.ctx.settings.theme))  # shell chrome stays consistent
        for wid, page in self.pages.items():  # every page made so far
            self._theme_page(wid, page)  # its colours

    def _theme_page(self, workspace_id: str, page: QWidget) -> None:  # colours for one workspace page
        if workspace_id == SETTINGS_ID:  # settings follows the shell
            return  # nothing to do
        s = self.ctx.settings  # settings
        per = getattr(s, "workspace_themes", True)  # familiar themes on?
        if per and workspace_id in WORKSPACE_THEMES:  # has its own theme
            page.setStyleSheet(stylesheet(workspace_tokens(workspace_id, s.theme, True)))  # scoped to this page
        else:  # global theme
            page.setStyleSheet("")  # inherit the app style sheet

    def theme_name(self, workspace_id: str) -> str:  # which theme a workspace shows (for the status line and tests)
        per = getattr(self.ctx.settings, "workspace_themes", True)  # familiar themes on?
        return WORKSPACE_THEMES[workspace_id][0] if per and workspace_id in WORKSPACE_THEMES else f"Axiom {self.ctx.settings.theme}"  # name

    def toggle_theme(self) -> None:  # View > Toggle light/dark
        self.ctx.settings.theme = "light" if self.ctx.settings.theme == "dark" else "dark"  # flip
        self.apply_theme()  # repaint

    def about(self) -> None:  # Help > About
        QMessageBox.about(self, "About Axiom Studio", f"Axiom Studio {__version__}\nOpen-source engineering studio (GPL-3.0-or-later).\nResults are engineering estimates, not safety or compliance certification.")  # about text

    def closeEvent(self, event) -> None:  # window closing
        if self.confirm_close and self.ctx.project.dirty:  # unsaved changes
            answer = QMessageBox.question(self, "Save changes?", "Save the project before closing?", QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)  # ask
            if answer == QMessageBox.Cancel:  # user cancelled
                event.ignore()  # keep the window open
                return  # stop
            if answer == QMessageBox.Save:  # user wants to save
                self.ctx.project.save()  # save
        event.accept()  # close
