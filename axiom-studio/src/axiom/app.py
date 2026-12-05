"""Start Axiom Studio: create the Qt application, load settings, open the last project and show the window."""  # module purpose

from __future__ import annotations  # allow modern type hints

import sys  # command line arguments and exit code
from pathlib import Path  # file paths

from PySide6.QtWidgets import QApplication  # Qt application

from .core.project import MODEL_FILE, Project  # projects
from .core.settings import ApiKeyStore, Settings, settings_dir  # settings
from .ui.context import AppContext  # shared state
from .ui.main_window import MainWindow  # the window


def default_project(settings: Settings) -> Project:  # open the last project or make a scratch one
    for folder in settings.recent_projects:  # most recent first
        if (Path(folder) / MODEL_FILE).exists():  # still there
            return Project.open(folder)  # open it
    scratch = settings_dir() / "Scratch project"  # fallback folder
    if (scratch / MODEL_FILE).exists():  # already made before
        return Project.open(scratch)  # reuse it
    return Project.create(scratch, "Scratch project")  # make it


def build_window(argv: list[str]) -> tuple[QApplication, MainWindow]:  # create app and window (used by tests too)
    app = QApplication.instance() or QApplication(argv)  # one Qt application per process
    app.setApplicationName("Axiom Studio")  # name used by Windows and Qt settings
    settings = Settings.load()  # user settings
    folder = argv[1] if len(argv) > 1 else None  # optional project folder on the command line
    project = Project.open(folder) if folder else default_project(settings)  # open project
    ctx = AppContext(project, settings, ApiKeyStore())  # shared state
    window = MainWindow(ctx)  # the window
    return app, window  # both


def main() -> int:  # entry point for "axiom-studio" and "python -m axiom"
    app, window = build_window(sys.argv)  # build everything
    window.show()  # show the window
    return app.exec()  # run until closed


if __name__ == "__main__":  # run directly
    sys.exit(main())  # start the app
