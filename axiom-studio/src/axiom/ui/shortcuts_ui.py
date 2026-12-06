"""Qt side of the shortcut registry: binds keys per workspace, the F1 help overlay, the Settings editor and the cheat sheet."""  # module purpose

from __future__ import annotations  # allow modern type hints

import functools  # bind handler arguments
from pathlib import Path  # file paths

from PySide6.QtCore import QEvent, QObject, QSizeF, Qt  # events, base object, page size and flags
from PySide6.QtGui import QAction, QKeySequence, QPageSize, QPdfWriter, QShortcut, QTextDocument  # keys and printing
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame,  # widgets
                               QGroupBox, QHBoxLayout, QHeaderView, QLabel,  # more widgets
                               QLineEdit, QListWidget, QPushButton, QTableWidget,  # more widgets
                               QTableWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..core.shortcuts import EDITOR, GLOBAL, ShortcutDef, ShortcutRegistry, chord_parts, normalize  # registry
from . import shortcut_adapters  # handlers that drive existing widgets


def resolve_handler(defn: ShortcutDef, page, window=None):  # the callable for an action, or None when it is not built
    method = defn.method  # handler spec
    if not method:  # no handler: planned
        return None  # not available
    if method.startswith("@"):  # main-window action
        target = getattr(window, method[1:], None) if window is not None else None  # window method
    elif method.startswith("adapter:"):  # adapter function
        fn = getattr(shortcut_adapters, method.split(":", 1)[1], None)  # the function
        target = functools.partial(fn, page) if (fn is not None and page is not None) else None  # bound to the page
    else:  # method on the page, maybe through a child ("view.set_view")
        target = page  # start at the page
        for part in method.split("."):  # walk the path
            target = getattr(target, part, None) if target is not None else None  # next step
    if not callable(target):  # nothing to call
        return None  # not available
    return functools.partial(target, *defn.args) if defn.args else target  # with its arguments


def available_in_class(defn: ShortcutDef, cls) -> bool:  # is the action built, judged from the workspace class (no instance needed)
    if defn.builtin:  # behaviour built into a view
        return True  # works
    if not defn.method:  # no handler
        return False  # planned
    if defn.method.startswith("@") or defn.method.startswith("adapter:"):  # window actions and adapters always exist
        return defn.method.startswith("@") or hasattr(shortcut_adapters, defn.method.split(":", 1)[1])  # adapter must exist
    first = defn.method.split(".")[0]  # first step of the path
    return cls is not None and (hasattr(cls, first) or "." in defn.method)  # child widgets only exist on instances


def workspace_class(scope: str):  # the Workspace class of a scope, or None
    if scope == GLOBAL:  # global keys
        return None  # no class
    try:  # a broken workspace must not break Settings
        import importlib  # lazy import
        from ..workspaces.registry import by_id  # workspace list
        spec = by_id(scope)  # its description
        return getattr(importlib.import_module(spec.module), "Workspace", None) if spec.module else None  # its class
    except Exception:  # any import problem
        return None  # treat as not built


def class_available(defn: ShortcutDef) -> bool:  # built or planned, judged without an open page (Settings, cheat sheets)
    return defn.scope == GLOBAL or available_in_class(defn, workspace_class(defn.scope))  # global keys are always built


class ShortcutManager(QObject):  # owns every live QShortcut in the main window
    """Global keys are always live unless the open workspace uses the same key; workspace keys follow the open page."""  # class purpose

    def __init__(self, window, registry: ShortcutRegistry) -> None:  # build it
        super().__init__(window)  # Qt parent
        self.window = window  # main window
        self.registry = registry  # keys
        self.menu_actions: dict[str, QAction] = {}  # global menu actions by id
        self.global_shortcuts: dict[str, list[QShortcut]] = {}  # global non-menu shortcuts by id
        self.workspace_shortcuts: list[QShortcut] = []  # live shortcuts of the open workspace
        self.scope = GLOBAL  # open workspace id
        self.page = None  # open workspace page
        self.suspended = False  # true while the help overlay is open
        self._filtered: set[int] = set()  # ids of tool views already watched (see watch_tool_views)

    def eventFilter(self, obj, ev) -> bool:  # a running tool (placing, routing) keeps Space, X, Tab... instead of a shortcut
        if ev.type() != QEvent.ShortcutOverride:  # only the "may a shortcut take this key?" question
            return False  # everything else passes
        widget = obj  # start at the focus widget
        while widget is not None:  # walk up to the window
            fn = getattr(widget, "modal_keys", None)  # views with tools answer which keys they need right now
            if callable(fn):  # found one
                try:  # a view bug must not block typing
                    wanted = {normalize(k) for k in fn()}  # keys the running tool uses
                except Exception:  # broken view
                    return False  # let shortcuts work
                text = QKeySequence(ev.keyCombination()).toString(QKeySequence.PortableText).replace("Num+", "")  # pressed key, keypad mark removed
                if normalize(text) in wanted:  # the tool needs it
                    ev.accept()  # tell Qt: deliver as a normal key press, do not fire the shortcut
                    return True  # handled
                return False  # tool does not need it: shortcuts may fire
            widget = widget.parent() if hasattr(widget, "parent") else None  # next level up
        return False  # no tool view in the chain

    # ---- global keys -----------------------------------------------------------
    def add_menu_action(self, action_id: str, action: QAction) -> None:  # a menu item whose keys come from the registry
        self.menu_actions[action_id] = action  # remember it
        action.setShortcuts([QKeySequence(k) for k in self.registry.keys(action_id)])  # its keys

    def bind_globals(self) -> None:  # every global action without a menu item gets window shortcuts
        for d in self.registry.for_scope(GLOBAL):  # each global action
            if d.id in self.menu_actions or d.id in self.global_shortcuts:  # already handled
                continue  # skip
            handler = resolve_handler(d, None, self.window)  # window method
            if handler is None:  # not built
                continue  # nothing to bind
            self.global_shortcuts[d.id] = []  # filled by _apply_globals
            self._global_handlers = getattr(self, "_global_handlers", {})  # handler table
            self._global_handlers[d.id] = handler  # remember it
        self._apply_globals(set())  # bind with nothing hidden

    def _apply_globals(self, hidden: set[str]) -> None:  # (re)bind global keys, leaving out the hidden ones
        for aid, action in self.menu_actions.items():  # menu actions
            action.setShortcuts([QKeySequence(k) for k in self.registry.keys(aid) if k not in hidden])  # visible keys stay in the menu text
        for aid, shortcuts in self.global_shortcuts.items():  # window shortcuts
            for sc in shortcuts:  # old ones
                sc.setEnabled(False)  # stop them
                sc.deleteLater()  # free them
            shortcuts.clear()  # forget them
            for k in self.registry.keys(aid):  # each key
                if k in hidden:  # the workspace uses it
                    continue  # leave it out
                sc = QShortcut(QKeySequence(k), self.window)  # window-wide shortcut
                sc.activated.connect(self._guard(self.registry.defs[aid], self._global_handlers[aid]))  # run it safely
                shortcuts.append(sc)  # remember it

    # ---- workspace keys --------------------------------------------------------
    def activate(self, scope: str, page) -> None:  # the user opened a workspace (or Settings)
        if self.page is not None and hasattr(self.page, "shortcut_context_changed"):  # old page signals
            try:  # it may already be gone
                self.page.shortcut_context_changed.disconnect(self.refresh)  # stop listening
            except (RuntimeError, TypeError):  # was not connected
                pass  # fine
        self.scope, self.page = scope, page  # new workspace
        self.watch_tool_views(page)  # running tools keep their own keys
        if page is not None and hasattr(page, "shortcut_context_changed"):  # page with sub-contexts (schematic / board)
            page.shortcut_context_changed.connect(self.refresh)  # rebind when it changes
        self.refresh()  # bind its keys

    def watch_tool_views(self, page) -> None:  # filter key questions only on views that have tools (cheap: not app-wide)
        if page is None:  # Settings or nothing
            return  # nothing to watch
        from PySide6.QtWidgets import QWidget  # widget type
        for w in [page, *page.findChildren(QWidget)]:  # the page and everything in it
            if callable(getattr(w, "modal_keys", None)) and id(w) not in self._filtered:  # a tool view not watched yet
                w.installEventFilter(self)  # see eventFilter
                self._filtered.add(id(w))  # remember it

    def active_context(self) -> str:  # sub-context of the open page
        fn = getattr(self.page, "shortcut_context", None)  # page method
        return fn() if callable(fn) else EDITOR  # editor by default

    def available(self, defn: ShortcutDef) -> bool:  # is this workspace action built on the open page
        return defn.builtin or resolve_handler(defn, self.page, self.window) is not None  # has a handler

    def refresh(self) -> None:  # rebind after a workspace change, a context change or a Settings change
        for sc in self.workspace_shortcuts:  # old workspace shortcuts
            sc.setEnabled(False)  # stop them
            sc.deleteLater()  # free them
        self.workspace_shortcuts.clear()  # forget them
        self.watch_tool_views(self.page)  # views made since the last look (for example a newly built tab)
        ctx = self.active_context()  # live sub-context
        live = self.registry.effective(self.scope, ctx, self.available)  # key -> action
        if not self.suspended:  # overlay closed
            for key, d in live.items():  # each live key
                if d.scope != self.scope:  # global keys are bound separately
                    continue  # skip
                handler = resolve_handler(d, self.page, self.window)  # its handler
                sc = QShortcut(QKeySequence(key), self.window)  # window-wide while this workspace is open
                sc.setAutoRepeat(False)  # one press, one action
                sc.activated.connect(self._guard(d, handler))  # run it safely
                self.workspace_shortcuts.append(sc)  # remember it
        self._apply_globals(self.registry.shadowed_globals(self.scope, ctx, self.available))  # global keys the workspace does not use

    def suspend(self, on: bool) -> None:  # turn workspace keys off while the help overlay is open
        self.suspended = on  # remember
        self.refresh()  # rebind

    def live_keys(self) -> dict[str, str]:  # key -> action id that fires now (used by tests and the overlay)
        return {k: d.id for k, d in self.registry.effective(self.scope, self.active_context(), self.available).items()}  # live map

    def trigger(self, action_id: str) -> bool:  # run an action as if its key was pressed (tests, menus)
        d = self.registry.defs[action_id]  # the action
        handler = resolve_handler(d, self.page if d.scope != GLOBAL else None, self.window)  # its handler
        if handler is None:  # not built
            return False  # nothing ran
        self._guard(d, handler)()  # run it
        return True  # ran

    def _guard(self, defn: ShortcutDef, handler):  # wrap a handler so a failing action reports instead of crashing
        def run() -> None:  # called by Qt
            try:  # the action may fail
                handler()  # do it
            except Exception as exc:  # report, never crash the window
                ctx = getattr(self.window, "ctx", None)  # shared state
                if ctx is not None:  # can report
                    ctx.report("Warning", f"Shortcut '{defn.label}' failed: {exc}", defn.scope)  # Problems dock
        return run  # the wrapper


# ---------------------------------------------------------------- cheat sheet files
def write_cheat_sheet(registry: ShortcutRegistry, scope: str, path: str | Path, available=None) -> Path:  # .html or .pdf
    path = Path(path)  # normalise
    page = registry.cheat_sheet_html(scope, available or class_available)  # printable HTML
    if path.suffix.lower() == ".pdf":  # PDF wanted
        writer = QPdfWriter(str(path))  # PDF file
        writer.setPageSize(QPageSize(QPageSize.A4))  # A4 paper
        writer.setResolution(96)  # screen-like units for the text layout
        doc = QTextDocument()  # rich text layout
        doc.setHtml(page)  # the cheat sheet
        doc.setPageSize(QSizeF(writer.width(), writer.height()))  # fit the page
        doc.print_(writer)  # write the PDF
    else:  # HTML (opens in any browser and prints well)
        path.write_text(page, encoding="utf-8")  # write it
    return path  # where it went


def print_cheat_sheet(registry: ShortcutRegistry, scope: str, parent=None, available=None) -> bool:  # send to a printer
    from PySide6.QtPrintSupport import QPrintDialog, QPrinter  # printing (loaded only when used)
    printer = QPrinter(QPrinter.HighResolution)  # printer
    dlg = QPrintDialog(printer, parent)  # choose a printer
    if not dlg.exec():  # cancelled
        return False  # nothing printed
    doc = QTextDocument()  # rich text layout
    doc.setHtml(registry.cheat_sheet_html(scope, available or class_available))  # the cheat sheet
    doc.print_(printer)  # print it
    return True  # printed


# ---------------------------------------------------------------- F1 help overlay
class ShortcutHelpOverlay(QFrame):  # dimmed layer over the window that lists the open workspace's keys
    """Searchable list; Esc or F1 closes it; buttons save or print the cheat sheet and open Settings."""  # class purpose

    def __init__(self, window) -> None:  # build it
        super().__init__(window.centralWidget())  # cover the window body
        self.window = window  # main window
        self.setObjectName("ShortcutOverlay")  # name for tests and styling
        self.setStyleSheet("#ShortcutOverlay{background: rgba(8,10,14,200);} #ShortcutPanel{background:#151922;border:1px solid #2B3240;border-radius:8px;} #ShortcutPanel QLabel{color:#E7EAF0;}")  # dim layer and panel
        outer = QVBoxLayout(self)  # centre the panel
        outer.setContentsMargins(80, 40, 80, 40)  # margins around the panel
        panel = QFrame()  # the card
        panel.setObjectName("ShortcutPanel")  # style
        outer.addWidget(panel)  # add it
        lay = QVBoxLayout(panel)  # card layout
        self.title = QLabel()  # heading
        self.title.setStyleSheet("font-size: 18px; font-weight: 600;")  # big
        lay.addWidget(self.title)  # add it
        self.follows = QLabel()  # which tool the keys follow
        self.follows.setWordWrap(True)  # wrap
        lay.addWidget(self.follows)  # add it
        self.search = QLineEdit()  # filter box
        self.search.setPlaceholderText("Type to filter, for example 'route' or 'Ctrl'")  # hint
        self.search.textChanged.connect(self.fill)  # filter as you type
        lay.addWidget(self.search)  # add it
        self.table = QTableWidget(0, 4)  # keys list
        self.table.setHorizontalHeaderLabels(["Keys", "Action", "Where", "Status"])  # columns
        self.table.verticalHeader().setVisible(False)  # no row numbers
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)  # read only
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)  # action column fills
        lay.addWidget(self.table, 1)  # fill
        row = QHBoxLayout()  # buttons
        save = QPushButton("Save cheat sheet…")  # PDF or HTML
        save.clicked.connect(self.save_sheet)  # wire
        prn = QPushButton("Print…")  # printer
        prn.clicked.connect(lambda: print_cheat_sheet(self.window.ctx.shortcuts, self.scope, self, self.window.shortcut_manager.available))  # wire
        edit = QPushButton("Change keys in Settings")  # editor
        edit.clicked.connect(self.open_settings)  # wire
        close = QPushButton("Close (Esc)")  # close
        close.clicked.connect(self.close_overlay)  # wire
        for b in (save, prn, edit):  # left buttons
            row.addWidget(b)  # add
        row.addStretch(1)  # gap
        row.addWidget(close)  # right
        lay.addLayout(row)  # add the row
        self.scope = GLOBAL  # shown workspace
        self.hide()  # closed until F1

    def open_for(self, scope: str) -> None:  # show the keys of one workspace
        reg = self.window.ctx.shortcuts  # registry
        self.scope = scope  # remember it
        info = reg.scopes.get(scope)  # description
        self.title.setText(f"{info.title if info else 'Axiom Studio'}: keyboard shortcuts")  # heading
        self.follows.setText(f"Keys follow {info.follows}, so they feel familiar (layout and keys only; no affiliation)." if info and info.follows else "Axiom Studio keys.")  # plain note
        self.window.shortcut_manager.suspend(True)  # workspace keys off while reading
        self.setGeometry(self.parentWidget().rect())  # cover the body
        self.search.clear()  # no filter
        self.fill()  # rows
        self.show()  # visible
        self.raise_()  # on top
        self.search.setFocus()  # ready to type

    def rows(self) -> list[tuple[str, str, str, str]]:  # (keys, action, where, status) for the open workspace and global keys
        reg = self.window.ctx.shortcuts  # registry
        mgr = self.window.shortcut_manager  # live bindings
        hidden = reg.shadowed_globals(self.scope, mgr.active_context(), mgr.available)  # global keys taken by the workspace
        out = []  # result
        defs = reg.for_scope(self.scope) + ([d for d in reg.for_scope(GLOBAL)] if self.scope != GLOBAL else [])  # workspace then global
        for d in defs:  # each action
            keys = [k for k in reg.keys(d.id) if not (d.scope == GLOBAL and k in hidden)]  # keys that apply here
            if d.scope == GLOBAL and not keys:  # global action fully hidden here
                continue  # skip
            text = " or ".join(" then ".join(chord_parts(k)) for k in keys) or "(no key)"  # readable keys
            where = "everywhere" if d.scope == GLOBAL else (d.category if d.context == EDITOR else f"{d.category} ({d.context})")  # group and context
            status = "works now" if (d.builtin or mgr.available(d) if d.scope != GLOBAL else True) else "planned"  # honest status
            out.append((text, d.label, where, status))  # one row
        return out  # rows

    def fill(self) -> None:  # refill the table with the filter applied
        words = self.search.text().lower().split()  # filter words
        rows = [r for r in self.rows() if all(w in " ".join(r).lower() for w in words)]  # matching rows
        self.table.setRowCount(len(rows))  # size
        for i, r in enumerate(rows):  # each row
            for j, text in enumerate(r):  # each cell
                self.table.setItem(i, j, QTableWidgetItem(text))  # set it
        for col in (0, 2, 3):  # keys, where and status columns
            self.table.resizeColumnToContents(col)  # fit their text

    def save_sheet(self) -> None:  # ask for a file and write the cheat sheet
        path, _ = QFileDialog.getSaveFileName(self, "Save cheat sheet", f"{self.scope}-shortcuts.pdf", "PDF (*.pdf);;Web page (*.html)")  # pick file
        if path:  # chosen
            write_cheat_sheet(self.window.ctx.shortcuts, self.scope, path, self.window.shortcut_manager.available)  # write it
            self.window.ctx.log(f"Saved cheat sheet {path}")  # console note

    def open_settings(self) -> None:  # jump to the editor
        self.close_overlay()  # close first
        self.window.open_settings()  # Settings page
        page = self.window.pages.get("settings")  # the page
        if page is not None and hasattr(page, "shortcut_editor"):  # has the editor
            page.shortcut_editor.select_scope(self.scope)  # show this workspace

    def close_overlay(self) -> None:  # hide and turn workspace keys back on
        self.hide()  # hidden
        self.window.shortcut_manager.suspend(False)  # keys back

    def keyPressEvent(self, ev) -> None:  # Esc and F1 close
        if ev.key() in (Qt.Key_Escape, Qt.Key_F1):  # close keys
            self.close_overlay()  # close
        else:  # other keys
            super().keyPressEvent(ev)  # default


# ---------------------------------------------------------------- Settings editor
class ShortcutEditor(QGroupBox):  # "Keyboard shortcuts" group on the Settings screen
    """Pick a workspace, edit keys in the table (several keys: separate with |), see clashes at once."""  # class purpose

    def __init__(self, registry: ShortcutRegistry, on_change=None) -> None:  # build it
        super().__init__("Keyboard shortcuts")  # group title
        self.setObjectName("ShortcutEditor")  # name for tests
        self.registry = registry  # keys
        self.on_change = on_change  # called after every change (rebinds the window)
        lay = QVBoxLayout(self)  # rows
        top = QHBoxLayout()  # picker row
        self.scope_box = QComboBox()  # workspace picker
        for sid in registry.scope_ids():  # each workspace with keys
            info = registry.scopes.get(sid)  # description
            self.scope_box.addItem(info.title if info else sid, sid)  # title, id
        self.scope_box.currentIndexChanged.connect(self.fill)  # refill on change
        top.addWidget(QLabel("Workspace"))  # label
        top.addWidget(self.scope_box, 1)  # picker
        self.follows = QLabel()  # which tool it follows
        top.addWidget(self.follows, 2)  # note
        lay.addLayout(top)  # add row
        lay.addWidget(QLabel("Double-click a key to change it. Several keys: separate with |. Chords such as 'P, W' mean press P, then W."))  # how to edit
        self.table = QTableWidget(0, 5)  # keys table
        self.table.setHorizontalHeaderLabels(["Action", "Keys", "Where", "Status", "Source"])  # columns
        self.table.horizontalHeaderItem(1).setToolTip("Double-click to edit. Several keys: separate with |. Chords: P, W")  # how to edit
        self.table.verticalHeader().setVisible(False)  # no row numbers
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)  # action column fills
        self.table.setMinimumHeight(320)  # room for rows
        self.table.itemChanged.connect(self._edited)  # key edits
        lay.addWidget(self.table)  # add
        self.problems = QListWidget()  # clashes and shadows
        self.problems.setObjectName("ShortcutProblems")  # name for tests
        self.problems.setMaximumHeight(110)  # compact
        lay.addWidget(QLabel("Checks (clashes must be fixed; 'here it means' notes are fine)"))  # title
        lay.addWidget(self.problems)  # add
        row = QHBoxLayout()  # buttons
        reset_one = QPushButton("Reset selected")  # one action
        reset_one.clicked.connect(self.reset_selected)  # wire
        reset_all = QPushButton("Reset this workspace")  # whole scope
        reset_all.clicked.connect(self.reset_scope)  # wire
        save = QPushButton("Save cheat sheet…")  # file
        save.clicked.connect(self.save_sheet)  # wire
        prn = QPushButton("Print cheat sheet…")  # printer
        prn.clicked.connect(lambda: print_cheat_sheet(self.registry, self.scope(), self, self._available))  # wire
        for b in (reset_one, reset_all, save, prn):  # each button
            row.addWidget(b)  # add
        row.addStretch(1)  # gap
        lay.addLayout(row)  # add
        self._filling = False  # guard against edit signals while filling
        self.fill()  # first fill

    def scope(self) -> str:  # selected workspace id
        return self.scope_box.currentData() or GLOBAL  # id

    def select_scope(self, scope: str) -> None:  # show a workspace (from the help overlay)
        index = self.scope_box.findData(scope)  # its row
        if index >= 0:  # known
            self.scope_box.setCurrentIndex(index)  # select it

    def _available(self, d: ShortcutDef) -> bool:  # built or planned, judged from the class
        return class_available(d)  # same rule as the cheat sheet

    def fill(self) -> None:  # fill the table for the selected workspace
        self._filling = True  # ignore item signals
        sid = self.scope()  # workspace
        info = self.registry.scopes.get(sid)  # description
        self.follows.setText(f"Keys follow {info.follows}" if info and info.follows else "Axiom Studio keys")  # note
        defs = self.registry.for_scope(sid)  # actions
        self.table.setRowCount(len(defs))  # size
        for i, d in enumerate(defs):  # each action
            name = QTableWidgetItem(d.label)  # action name
            name.setFlags(name.flags() & ~Qt.ItemIsEditable)  # read only
            name.setData(Qt.UserRole, d.id)  # remember the id
            keys = QTableWidgetItem(" | ".join(self.registry.keys(d.id)))  # current keys
            if not d.bindable:  # mouse and modal keys are fixed by the tool
                keys.setFlags(keys.flags() & ~Qt.ItemIsEditable)  # read only
            if self.registry.is_overridden(d.id):  # changed by the user
                font = keys.font()  # font
                font.setBold(True)  # bold marks a change
                keys.setFont(font)  # apply
            where = QTableWidgetItem(d.category if d.context == EDITOR else f"{d.category} ({d.context})")  # group
            status = QTableWidgetItem("works now" if self._available(d) else "planned")  # honest status
            source = QTableWidgetItem("familiar tool" if d.origin == "familiar" else "Axiom")  # where the key comes from
            for j, item in enumerate((name, keys, where, status, source)):  # each cell
                if j != 1:  # only keys are editable
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)  # read only
                self.table.setItem(i, j, item)  # set it
        for col in (1, 2, 3, 4):  # keys, where, status, source
            self.table.resizeColumnToContents(col)  # fit their text
        self._filling = False  # edits count again
        self.check()  # clash list

    def _edited(self, item: QTableWidgetItem) -> None:  # the user typed new keys
        if self._filling or item.column() != 1:  # not a key edit
            return  # ignore
        aid = self.table.item(item.row(), 0).data(Qt.UserRole)  # action id
        texts = [t.strip() for t in item.text().split("|") if t.strip()]  # keys typed
        bad = [t for t in texts if QKeySequence(t).isEmpty() or QKeySequence(t).toString() == ""]  # keys Qt cannot read
        if bad:  # invalid input
            self.problems.insertItem(0, f"Not a key: {', '.join(bad)} (examples: Ctrl+Shift+B, P, W, F5)")  # say so
            self.fill()  # put the old keys back
            return  # stop
        self.registry.set_keys(aid, texts)  # store the change
        self.fill()  # refresh table and checks
        if self.on_change:  # window wants to know
            self.on_change()  # rebind now

    def check(self) -> None:  # list clashes for the selected workspace
        self.problems.clear()  # empty
        for c in self.registry.conflicts(self.scope()):  # each problem
            if c.level == "shadow" and not self._available(self.registry.defs[c.first]):  # planned actions do not take keys yet
                continue  # skip
            prefix = "CLASH: " if c.level in ("clash", "prefix") else "Here it means: "  # severity word
            self.problems.addItem(prefix + c.message)  # one line
        if self.problems.count() == 0:  # nothing found
            self.problems.addItem("No clashes in this workspace.")  # plain result

    def reset_selected(self) -> None:  # selected rows back to defaults
        for idx in {i.row() for i in self.table.selectedIndexes()}:  # each selected row
            self.registry.reset(self.table.item(idx, 0).data(Qt.UserRole))  # reset it
        self.fill()  # refresh
        if self.on_change:  # rebind
            self.on_change()  # now

    def reset_scope(self) -> None:  # whole workspace back to defaults
        self.registry.reset_scope(self.scope())  # reset
        self.fill()  # refresh
        if self.on_change:  # rebind
            self.on_change()  # now

    def save_sheet(self) -> None:  # write the cheat sheet to a file
        path, _ = QFileDialog.getSaveFileName(self, "Save cheat sheet", f"{self.scope()}-shortcuts.pdf", "PDF (*.pdf);;Web page (*.html)")  # pick file
        if path:  # chosen
            write_cheat_sheet(self.registry, self.scope(), path, self._available)  # write it
