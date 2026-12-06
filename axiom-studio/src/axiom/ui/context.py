"""Shared state handed to every screen: project, settings, key store and log."""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # timestamps for console lines

from ..core.bridge import BridgeEntry, DeviceBridge  # virtual / real switch
from ..core.events import Event  # notifications
from ..core.project import Project  # open project
from ..core.settings import ApiKeyStore, Settings  # settings and key
from ..core.shortcuts import default_registry  # every keyboard shortcut


class AppContext:  # one per main window
    """Everything a workspace needs, without reaching into the main window."""  # class purpose

    def __init__(self, project: Project, settings: Settings, keys: ApiKeyStore) -> None:  # build the context
        self.project = project  # open project
        self.settings = settings  # user settings
        self.keys = keys  # AI key store
        self.log_line = Event()  # emitted with (text) for the Console dock
        self.problem = Event()  # emitted with (severity, text, workspace) for the Problems dock
        self.open_in = Event()  # emitted with (workspace_id) to ask the shell to switch workspace
        self.show_sheet = Event()  # emitted with (sheet name) to make Documents show that drawing sheet
        self.bridge = DeviceBridge()  # Device Bridge shared by all workspaces
        self.bridge.register(BridgeEntry("mcu:U1", "Main board MCU", "Virtual STM32 (QEMU)", "Real board over USB debug probe"))  # RB-1 board
        self.live_pins = Event()  # emitted with ({signal: (level, output)}) while debugging; schematic views show them
        self.stop_all = Event()  # emitted (no arguments) by the top-bar STOP ALL; every motor output listens
        self.shortcuts = default_registry(settings.shortcut_overrides)  # familiar keys per workspace plus the user's changes

    def log(self, text: str) -> None:  # write one line to the Console
        stamp = datetime.datetime.now().strftime("%H:%M:%S")  # local time
        self.log_line.emit(f"[{stamp}] {text}")  # send it to the dock

    def report(self, severity: str, text: str, workspace: str = "") -> None:  # add a problem
        self.problem.emit(severity, text, workspace)  # send it to the dock
