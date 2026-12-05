"""What the assistant works on: the open project, the app context and a safe view of the project folder."""  # module purpose

from __future__ import annotations  # allow modern type hints

from pathlib import Path  # file paths
from typing import Any, Callable, Iterable  # type hints

from ..core.project import MODEL_FILE, Project  # the open project and its model file name

MAX_READ_BYTES = 200_000  # largest file the assistant may read in one go (keeps requests small)
WRITABLE_ROOTS = ("firmware/", "sim/", "hmi/", "notes/", "docs/")  # folders where the assistant may write plain text files
TEXT_SUFFIXES = (".c", ".h", ".cpp", ".hpp", ".s", ".ld", ".txt", ".md", ".json", ".xml", ".cir", ".net", ".sp", ".lib", ".st", ".il",  # text file types it may read
                 ".csv", ".kicad_sch", ".kicad_pcb", ".kicad_sym", ".kicad_mod", ".urdf", ".xacro", ".yaml", ".yml", ".py", ".ini", ".qet", ".hmf")  # more text types


class AssistantEnv:  # everything a tool or an operation is allowed to touch
    """Wraps the project (and, inside the app, the AppContext) so tools never reach into widgets."""  # class purpose

    def __init__(self, project: Project, ctx: Any = None, notify: Callable[[Iterable[str]], None] | None = None) -> None:  # build the environment
        self.project = project  # open project
        self.ctx = ctx  # AppContext when running inside the window, None in pure tests
        self._notify = notify  # callback that refreshes workspace pages after a change
        self.pending: list[Any] = []  # operations already queued in the current request (tools build on them)

    def latest_pending(self, op: str, key: str = "", value: str = "") -> Any:  # newest queued op of a kind (optionally matching one argument)
        for item in reversed(self.pending):  # newest first
            if item.op == op and (not key or item.args.get(key) == value):  # match
                return item  # found
        return None  # nothing queued

    @property  # read-only helper
    def model(self):  # the shared System Model
        return self.project.model  # short cut

    def refresh(self, workspaces: Iterable[str]) -> None:  # ask the window to redraw pages that show changed files
        ids = [w for w in workspaces if w]  # drop empty ids
        if ids and self._notify:  # someone is listening
            self._notify(ids)  # pass them on

    def set_notify(self, notify: Callable[[Iterable[str]], None] | None) -> None:  # change the refresh callback later
        self._notify = notify  # store it

    def rel(self, relative: str) -> str:  # clean a project-relative path, refusing anything outside the project
        text = str(relative).replace("\\", "/").strip()  # forward slashes only
        if not text or text.startswith("/") or ":" in text:  # empty, absolute or drive letter
            raise ValueError(f"Use a path inside the project, not '{relative}'")  # refuse
        parts = [p for p in text.split("/") if p not in ("", ".")]  # path pieces
        if any(p == ".." for p in parts):  # tries to climb out
            raise ValueError(f"'{relative}' leaves the project folder")  # refuse
        return "/".join(parts)  # normalised path

    def path(self, relative: str) -> Path:  # full path of a project file (inside the folder only)
        return self.project.folder / self.rel(relative)  # join safely

    def check_writable(self, relative: str) -> str:  # make sure a plain-text write goes to an allowed folder
        rel = self.rel(relative)  # clean path
        if rel == MODEL_FILE:  # the model file itself
            raise ValueError("The project model is changed through operations, not by writing its file")  # refuse
        if not any(rel.startswith(root) for root in WRITABLE_ROOTS):  # outside the allowed folders
            raise ValueError(f"The assistant may only write files in {', '.join(WRITABLE_ROOTS)} (asked for {rel})")  # refuse
        if not rel.lower().endswith(TEXT_SUFFIXES):  # not a known text type
            raise ValueError(f"{rel} is not a text file type the assistant writes")  # refuse
        return rel  # allowed

    def read_text(self, relative: str) -> str:  # read a project text file with a size cap
        path = self.path(relative)  # full path
        if not path.is_file():  # missing or a folder
            raise FileNotFoundError(f"No file {self.rel(relative)} in the project")  # plain error
        data = path.read_bytes()  # raw bytes
        if b"\x00" in data[:4096]:  # binary file
            raise ValueError(f"{self.rel(relative)} is a binary file")  # refuse
        text = data[:MAX_READ_BYTES].decode("utf-8", errors="replace")  # decode the first part
        if len(data) > MAX_READ_BYTES:  # file was cut
            text += f"\n[... cut: file is {len(data)} bytes, only the first {MAX_READ_BYTES} are shown]"  # say so
        return text  # file text

    def list_files(self, folder: str = "", limit: int = 400) -> list[str]:  # project files, relative, sorted
        root = self.path(folder) if folder else self.project.folder  # where to look
        if not root.exists():  # nothing there
            return []  # empty list
        out = []  # found files
        for p in sorted(root.rglob("*")):  # every entry below
            if p.is_file() and "cache" not in p.relative_to(self.project.folder).parts[:1]:  # files, but not the scratch cache
                out.append(p.relative_to(self.project.folder).as_posix())  # project-relative path
                if len(out) >= limit:  # enough
                    out.append("[... more files not listed]")  # say so
                    break  # stop
        return out  # list

    # ---- shared sessions of other workspaces (looked up lazily so tests need no window) ----------
    def circuit(self):  # the circuit shared by Circuit simulation and Virtual instruments, or None
        if self.ctx is None:  # pure tests without an app context
            return None  # no session
        from ..workspaces.circuit_sim import circuit_session  # imported only when needed (Qt module)
        return circuit_session(self.ctx)  # shared session

    def plc_session(self):  # the PLC and factory session of this project
        from ..workspaces.factory_cell import session_for  # imported only when needed
        return session_for(self.project)  # shared session
