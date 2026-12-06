"""Settings screen: appearance, user mode, layout preset, AI key and budget, memory limits, engines."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # engine check report
import os  # LOCALAPPDATA
import subprocess  # start the setup tool
import sys  # where the app runs from
from pathlib import Path  # paths

from PySide6.QtCore import Signal as QtSignal  # Qt signal type
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox,  # widgets
                               QFormLayout, QGroupBox, QHBoxLayout, QLabel,  # more widgets
                               QLineEdit, QPushButton, QScrollArea, QSpinBox,  # more widgets
                               QVBoxLayout, QWidget)  # layout and base

from ..core.settings import mask_key  # safe key display
from ..engines.discovery import discover_engines  # which engines are installed
from .context import AppContext  # shared state
from .shortcuts_ui import ShortcutEditor  # keyboard shortcut editor


class SettingsPage(QWidget):  # the Settings screen
    """Edits AppContext.settings; emits applied() after saving."""  # class purpose

    applied = QtSignal()  # tells the main window to re-theme and refresh
    shortcuts_changed = QtSignal()  # a key was changed in the shortcut editor

    def __init__(self, ctx: AppContext) -> None:  # build the screen
        super().__init__()  # Qt widget setup
        self.ctx = ctx  # shared state
        self.setObjectName("SettingsPage")  # name for tests
        scroll = QScrollArea(self)  # page scrolls on small windows
        scroll.setWidgetResizable(True)  # content fills the width
        body = QWidget()  # scrolled content
        scroll.setWidget(body)  # put content in the scroll area
        outer = QVBoxLayout(self)  # page layout
        outer.addWidget(scroll)  # fill with the scroll area
        layout = QVBoxLayout(body)  # content layout
        title = QLabel("Settings")  # page title
        title.setStyleSheet("font-size: 22px; font-weight: 600;")  # title style
        layout.addWidget(title)  # add it
        s = ctx.settings  # short name

        look = QGroupBox("Appearance and mode")  # first group
        f = QFormLayout(look)  # label: field rows
        self.theme = QComboBox()  # theme picker
        self.theme.addItems(["dark", "light"])  # choices
        self.theme.setCurrentText(s.theme)  # current value
        f.addRow("Theme", self.theme)  # row
        self.workspace_themes = QCheckBox("Familiar colours per workspace (PCB dark, CAD light grey, PLC light...); off uses the theme above everywhere")  # per-workspace themes
        self.workspace_themes.setChecked(getattr(s, "workspace_themes", True))  # current value
        f.addRow("Workspace themes", self.workspace_themes)  # row
        self.mode = QComboBox()  # user mode picker
        self.mode.addItems(["pro", "field", "learn"])  # engineer, electrician, student
        self.mode.setCurrentText(s.mode)  # current value
        f.addRow("Mode (Pro engineer, Field electrician, Learn student)", self.mode)  # row
        self.preset = QComboBox()  # layout preset picker
        self.preset.addItems(["familiar", "unified"])  # Familiar (per workspace) or Axiom unified
        self.preset.setCurrentText(s.layout_preset)  # current value
        f.addRow("Layout preset", self.preset)  # row
        self.reduce_motion = QCheckBox("Reduce animations")  # motion toggle
        self.reduce_motion.setChecked(s.reduce_motion)  # current value
        f.addRow("", self.reduce_motion)  # row
        layout.addWidget(look)  # add group

        ai = QGroupBox("AI assistant (your own API key)")  # second group
        f = QFormLayout(ai)  # rows
        self.provider = QComboBox()  # provider picker
        self.provider.addItems(["anthropic"])  # Claude by default; others plug in later
        self.provider.setCurrentText(s.ai_provider)  # current value
        f.addRow("Provider", self.provider)  # row
        self.model = QLineEdit(s.ai_model)  # model id
        f.addRow("Model", self.model)  # row
        self.key_state = QLabel(mask_key(ctx.keys.get(s.ai_provider)))  # masked key
        self.key_state.setObjectName("Mono")  # mono font for the key
        f.addRow("Key", self.key_state)  # row
        key_row = QHBoxLayout()  # key entry row
        self.key_input = QLineEdit()  # key entry
        self.key_input.setEchoMode(QLineEdit.Password)  # hide typed characters
        self.key_input.setPlaceholderText("Paste API key")  # hint
        save_key = QPushButton("Save key")  # save button
        clear_key = QPushButton("Remove key")  # remove button
        save_key.clicked.connect(self.save_key)  # wire save
        clear_key.clicked.connect(self.clear_key)  # wire remove
        key_row.addWidget(self.key_input)  # add entry
        key_row.addWidget(save_key)  # add save
        key_row.addWidget(clear_key)  # add remove
        f.addRow("", key_row)  # row
        where = "Windows Credential Manager" if ctx.keys.persistent else "memory only (no system keychain found; the key is forgotten when you close the app)"  # where it is stored
        f.addRow("Stored in", QLabel(where))  # row
        self.offline = QCheckBox("Offline mode (assistant off, everything else works)")  # offline toggle
        self.offline.setChecked(s.ai_offline)  # current value
        f.addRow("", self.offline)  # row
        self.limit = QDoubleSpinBox()  # monthly limit
        self.limit.setRange(0, 10000)  # allowed range in dollars
        self.limit.setPrefix("$ ")  # currency sign
        self.limit.setValue(s.ai_monthly_limit_usd)  # current value
        f.addRow("Monthly limit (warn at 80 %, pause at 100 %)", self.limit)  # row
        self.spent = QLabel(f"$ {s.ai_spent_this_month_usd:.2f} estimated this month ({s.ai_budget_state()})")  # usage text
        f.addRow("Usage", self.spent)  # row
        layout.addWidget(ai)  # add group

        res = QGroupBox("Memory")  # third group
        f = QFormLayout(res)  # rows
        self.ram = QSpinBox()  # total RAM cap
        self.ram.setRange(4, 64)  # allowed range in GB
        self.ram.setSuffix(" GB")  # unit
        self.ram.setValue(s.ram_limit_gb)  # current value
        f.addRow("Axiom Studio and engines, at most", self.ram)  # row
        self.solver_ram = QSpinBox()  # solver share
        self.solver_ram.setRange(1, 64)  # allowed range in GB
        self.solver_ram.setSuffix(" GB")  # unit
        self.solver_ram.setValue(s.solver_ram_gb)  # current value
        f.addRow("Heavy solvers (one at a time), at most", self.solver_ram)  # row
        layout.addWidget(res)  # add group

        eng = QGroupBox("Engines found on this computer")  # fourth group
        f = QFormLayout(eng)  # rows
        for info in discover_engines(s.engine_paths):  # each known engine
            f.addRow(info.title, QLabel(info.path or "not found"))  # name and path
        self.check_label = QLabel(self.last_check_text())  # last report from the setup tool
        self.check_label.setWordWrap(True)  # long lines wrap
        f.addRow("Last engine check", self.check_label)  # row
        self.setup_button = QPushButton("Check engines / Set up engines")  # starts Axiom Engine Setup
        self.setup_button.setToolTip("Runs Axiom Engine Setup.exe from the install folder")  # explain
        self.setup_button.setEnabled(setup_tool_path() is not None)  # only when installed
        self.setup_button.clicked.connect(self.run_engine_setup)  # start it
        f.addRow("", self.setup_button)  # row
        layout.addWidget(eng)  # add group

        self.shortcut_editor = ShortcutEditor(ctx.shortcuts, self.shortcuts_changed.emit)  # per-workspace keys, clash check, cheat sheet
        layout.addWidget(self.shortcut_editor)  # add group

        save = QPushButton("Save settings")  # main action
        save.setObjectName("Primary")  # primary style
        save.clicked.connect(self.save)  # wire it
        layout.addWidget(save)  # add it
        layout.addStretch(1)  # push everything up

    def last_check_text(self) -> str:  # one line from engine-check.json
        report = engine_check_report()  # parsed report or None
        if report is None:  # never run
            return "No check yet"  # say so
        items = report.get("results", []) if isinstance(report, dict) else []  # one entry per engine check
        if not isinstance(items, list):  # unknown shape
            return "Report found (unreadable format)"  # say so
        ok = sum(1 for e in items if isinstance(e, dict) and e.get("status") == "ok")  # working engines
        return f"{ok} of {len(items)} engines passed"  # summary

    def run_engine_setup(self) -> bool:  # start the setup tool without waiting
        tool = setup_tool_path()  # where it is
        if tool is None:  # running from source
            self.ctx.log("Axiom Engine Setup is only in the installed app")  # explain
            return False  # nothing started
        subprocess.Popen([str(tool)], cwd=str(tool.parent))  # start it, the app keeps running
        self.ctx.log(f"Started {tool.name}")  # console note
        return True  # started

    def save_key(self) -> None:  # store the typed key
        key = self.key_input.text().strip()  # typed text
        if key:  # only if something was typed
            self.ctx.keys.set(self.provider.currentText(), key)  # store in the keychain
            self.key_input.clear()  # never keep it in the field
            self.key_state.setText(mask_key(key))  # show the masked key
            self.ctx.log("AI key saved")  # console note (no key text)

    def clear_key(self) -> None:  # delete the stored key
        self.ctx.keys.clear(self.provider.currentText())  # remove it
        self.key_state.setText(mask_key(None))  # show "not set"
        self.ctx.log("AI key removed")  # console note

    def save(self) -> None:  # copy fields into settings and write them
        s = self.ctx.settings  # short name
        s.theme = self.theme.currentText()  # theme
        s.workspace_themes = self.workspace_themes.isChecked()  # per-workspace themes
        s.mode = self.mode.currentText()  # mode
        s.layout_preset = self.preset.currentText()  # preset
        s.reduce_motion = self.reduce_motion.isChecked()  # motion
        s.ai_provider = self.provider.currentText()  # provider
        s.ai_model = self.model.text().strip() or s.ai_model  # model id
        s.ai_offline = self.offline.isChecked()  # offline
        s.ai_monthly_limit_usd = self.limit.value()  # limit
        s.ram_limit_gb = self.ram.value()  # RAM cap
        s.solver_ram_gb = min(self.solver_ram.value(), self.ram.value())  # solver share cannot exceed the cap
        s.shortcut_overrides = self.ctx.shortcuts.overrides()  # changed keys only
        s.save()  # write settings.json (no key inside)
        self.ctx.log("Settings saved")  # console note
        self.applied.emit()  # tell the main window


def setup_tool_path() -> Path | None:  # Axiom Engine Setup.exe next to the installed app
    if not getattr(sys, "frozen", False):  # running from source
        return None  # no setup tool
    tool = Path(sys.executable).parent / "Axiom Engine Setup.exe"  # beside Axiom Studio.exe
    return tool if tool.exists() else None  # only if present


def engine_check_report() -> dict | list | None:  # %LOCALAPPDATA%\Axiom Studio\engine-check.json
    base = os.environ.get("LOCALAPPDATA")  # Windows per-user data
    if not base:  # not Windows
        return None  # no report
    path = Path(base) / "Axiom Studio" / "engine-check.json"  # report file
    try:  # it may be missing or half written
        return json.loads(path.read_text(encoding="utf-8"))  # parsed
    except (OSError, ValueError):  # missing or bad
        return None  # no report
