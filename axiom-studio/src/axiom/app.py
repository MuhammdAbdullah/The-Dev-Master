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


def smoke_test(report: Path) -> int:  # start, open every workspace, list engines, quit (used by the installer build)
    import os  # environment
    import tempfile  # throwaway settings and project
    from .engines.discovery import discover_engines  # engine status
    from .workspaces.registry import WORKSPACES  # every workspace
    os.environ.setdefault("AXIOM_SETTINGS_DIR", tempfile.mkdtemp())  # do not touch real settings
    lines = [f"python {sys.version.split()[0]}"]  # report lines
    try:  # any failure is written to the report
        app, window = build_window(["axiom"])  # build the window
        window.confirm_close = False  # no close prompt
        for spec in WORKSPACES:  # each workspace
            window.open_workspace(spec.id)  # open it
            app.processEvents()  # let it paint
            page = window.pages.get(spec.id)  # its page
            lines.append(f"workspace {spec.id}: {type(page).__module__ if page else 'missing'}")  # which module loaded
        for info in discover_engines():  # each engine
            lines.append(f"engine {info.id}: {info.path or 'not found'}")  # where it is
        window.close()  # close the window
        lines.append("SMOKE TEST OK")  # success marker
        code = 0  # success
    except Exception as exc:  # startup failed
        import traceback  # details
        lines.append("SMOKE TEST FAILED: " + "".join(traceback.format_exception(exc)))  # write why
        code = 1  # failure
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")  # save the report (the packaged app has no console)
    return code  # exit code


def main() -> int:  # entry point for "axiom-studio" and "python -m axiom"
    if len(sys.argv) > 2 and sys.argv[1] == "--smoke-test":  # installer build check
        return smoke_test(Path(sys.argv[2]))  # run it and quit
    app, window = build_window(sys.argv)  # build everything
    window.show()  # show the window
    window.offer_recovery()  # a crash or unsaved close left an autosaved copy
    return app.exec()  # run until closed


if __name__ == "__main__":  # run directly
    sys.exit(main())  # start the app
