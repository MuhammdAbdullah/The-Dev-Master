"""Editor basics shared by every workspace (no Qt here): clipboard payloads, autosave with crash recovery, recent projects.

Workspaces that edit objects offer copy_selection(), paste_payload(), delete_selection() and duplicate_selection();
the main window's Edit menu calls them, or the focused text box's own cut/copy/paste when the cursor is in one.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # files and clipboard text
import os  # process id, atomic replace
import time  # time stamps
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # file paths

CLIPBOARD_MIME = "application/x-axiom-items"  # clipboard format name for Axiom objects (plain text goes along too)
AUTOSAVE_DIR = ".axiom/autosave"  # inside the project folder
LOCK_FILE = ".axiom/session.lock"  # present while the project is open; left behind after a crash
AUTOSAVE_MODEL = "project.axiom.json"  # autosaved copy of the model


@dataclass  # plain record
class ClipboardPayload:  # objects copied from one workspace
    workspace: str  # workspace id it came from (pcb, wiring, ...)
    kind: str  # what the data is, e.g. "schematic-items" or "board-items"
    data: dict  # workspace-specific copy of the objects (JSON-ready)
    text: str = ""  # plain-text summary pasted into text editors and other programs
    count: int = 0  # number of objects

    def to_json(self) -> str:  # text for the system clipboard
        return json.dumps({"axiom": 1, "workspace": self.workspace, "kind": self.kind, "data": self.data, "text": self.text, "count": self.count})  # one object

    @classmethod  # constructor
    def from_json(cls, text: str) -> "ClipboardPayload | None":  # back from the system clipboard (None if it is not ours)
        try:  # any text can be on the clipboard
            d = json.loads(text)  # parse
        except (ValueError, TypeError):  # not JSON
            return None  # not ours
        if not isinstance(d, dict) or d.get("axiom") != 1:  # not an Axiom payload
            return None  # not ours
        return cls(d.get("workspace", ""), d.get("kind", ""), d.get("data", {}), d.get("text", ""), int(d.get("count", 0)))  # payload


class EditClipboard:  # the app's clipboard for objects (one per window); Qt glue mirrors it to the system clipboard
    """Keeps the last copied objects. paste_count lets repeated pastes land at growing offsets, like the familiar tools."""  # class purpose

    def __init__(self) -> None:  # empty
        self.payload: ClipboardPayload | None = None  # last copy
        self.paste_count = 0  # pastes since the last copy

    def put(self, payload: ClipboardPayload) -> None:  # copy or cut
        self.payload = payload  # keep it
        self.paste_count = 0  # restart the offset

    def take(self, kind: str | None = None) -> ClipboardPayload | None:  # for a paste (None when empty or of another kind)
        if self.payload is None or (kind and self.payload.kind != kind):  # nothing usable
            return None  # nothing
        self.paste_count += 1  # one more paste
        return self.payload  # the copy


# ---------------------------------------------------------------- autosave and crash recovery
@dataclass  # plain record
class RecoveryInfo:  # what a crashed or unsaved session left behind
    folder: Path  # project folder
    autosave: Path  # autosaved model file
    saved_at: float  # when it was autosaved (epoch seconds)
    crashed: bool  # the lock file was still there (the app did not close normally)
    newer_than_saved: bool  # the autosave is newer than the project file

    def describe(self) -> str:  # plain sentence for the dialog
        when = time.strftime("%d %b %Y %H:%M", time.localtime(self.saved_at))  # local time
        why = "Axiom Studio did not close normally last time" if self.crashed else "There are changes that were never saved"  # reason
        return f"{why}. An automatic copy from {when} can be restored."  # sentence


class Autosave:  # writes a copy of the model every few minutes and notices crashes
    """The project file is never overwritten by autosave; the copy lives in .axiom/autosave until the user saves or recovers."""  # class purpose

    def __init__(self, project, interval_s: int = 120) -> None:  # set up for one open project
        self.project = project  # open project
        self.interval_s = interval_s  # seconds between copies (the shell's timer uses it)
        self.last_write = 0.0  # epoch seconds of the last copy
        self.extra_savers: list = []  # callables run before each copy (open editors flush their files)

    @property  # computed
    def folder(self) -> Path:  # autosave folder
        return Path(self.project.folder) / AUTOSAVE_DIR  # inside the project

    def start_session(self) -> None:  # project opened: write the lock file
        lock = Path(self.project.folder) / LOCK_FILE  # lock path
        lock.parent.mkdir(parents=True, exist_ok=True)  # make .axiom
        lock.write_text(json.dumps({"pid": os.getpid(), "opened": time.time()}), encoding="utf-8")  # who has it open

    def end_session(self) -> None:  # normal close: remove the lock (the autosave copy stays only if there are unsaved changes)
        lock = Path(self.project.folder) / LOCK_FILE  # lock path
        if lock.exists():  # still there
            lock.unlink()  # remove it
        if not self.project.dirty:  # everything saved
            self.discard()  # no copy needed

    def write(self, force: bool = False) -> Path | None:  # copy the model now (only when something changed, unless forced)
        for fn in self.extra_savers:  # open editors write their own files first
            try:  # a failing editor must not stop the autosave
                fn()  # flush
            except Exception:  # anything
                pass  # keep going
        if not (self.project.dirty or force):  # nothing new
            return None  # skip
        self.folder.mkdir(parents=True, exist_ok=True)  # make the folder
        target = self.folder / AUTOSAVE_MODEL  # copy path
        tmp = target.with_suffix(".tmp")  # write beside it first
        tmp.write_text(json.dumps(self.project.model.to_dict(), indent=1), encoding="utf-8")  # model
        os.replace(tmp, target)  # swap in one step
        self.last_write = time.time()  # remember
        (self.folder / "autosave.json").write_text(json.dumps({"saved_at": self.last_write, "name": self.project.model.name}), encoding="utf-8")  # when
        return target  # where it went

    def discard(self) -> None:  # forget the copy (after a save or a recovery)
        for name in (AUTOSAVE_MODEL, "autosave.json"):  # both files
            p = self.folder / name  # path
            if p.exists():  # present
                p.unlink()  # remove


def check_recovery(folder: Path) -> RecoveryInfo | None:  # anything to recover in this project folder?
    folder = Path(folder)  # accept strings
    auto = folder / AUTOSAVE_DIR / AUTOSAVE_MODEL  # autosaved model
    if not auto.exists():  # no copy
        return None  # nothing to offer
    meta = folder / AUTOSAVE_DIR / "autosave.json"  # time stamp file
    try:  # file may be damaged
        saved_at = float(json.loads(meta.read_text(encoding="utf-8")).get("saved_at", auto.stat().st_mtime))  # when
    except (OSError, ValueError):  # unreadable
        saved_at = auto.stat().st_mtime  # file time instead
    model = folder / "project.axiom.json"  # the real project file
    newer = not model.exists() or saved_at > model.stat().st_mtime  # autosave is newer
    crashed = (folder / LOCK_FILE).exists()  # previous session did not close normally
    if not (newer or crashed):  # the saved file already has everything
        return None  # nothing to offer
    return RecoveryInfo(folder, auto, saved_at, crashed, newer)  # offer it


def recover(project) -> None:  # replace the open model with the autosaved copy (the user still has to save)
    from .model import SystemModel  # model class
    info = check_recovery(project.folder)  # what is there
    if info is None:  # nothing
        return  # done
    data = json.loads(info.autosave.read_text(encoding="utf-8"))  # copy
    fresh = SystemModel.from_dict(data)  # rebuilt model
    for name in vars(fresh):  # copy every attribute into the open model (listeners stay connected)
        if name != "changed":  # keep the event object
            setattr(project.model, name, getattr(fresh, name))  # replace
    project.dirty = True  # must be saved to keep it
    project.model.changed.emit("recovered", "")  # tell every workspace


# ---------------------------------------------------------------- recent projects
def push_recent(recent: list[str], folder: str | Path, limit: int = 10) -> list[str]:  # most recent first, no duplicates
    folder = str(Path(folder))  # one spelling
    return ([folder] + [p for p in recent if str(Path(p)) != folder])[:limit]  # new list


def existing_recent(recent: list[str]) -> list[str]:  # only folders that still hold a project
    return [p for p in recent if (Path(p) / "project.axiom.json").exists()]  # still there
