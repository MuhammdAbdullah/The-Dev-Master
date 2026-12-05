"""A project is one folder holding the System Model and every workspace's files."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # the model is saved as JSON
import os  # atomic file replace
from pathlib import Path  # file paths

from .model import Part, SystemModel  # the shared model
from .navigation import Selection  # app-wide selection
from .undo import Command, UndoStack  # undo history

MODEL_FILE = "project.axiom.json"  # name of the model file inside the project folder
SUBFOLDERS = ("history", "pcb", "firmware", "cad", "robot", "runs", "cache")  # standard folders


class Project:  # one open project
    """Ties together the folder, the model, the undo stack and the selection."""  # class purpose

    def __init__(self, folder: Path, model: SystemModel | None = None) -> None:  # wrap a folder
        self.folder = Path(folder)  # project folder on disk
        self.model = model or SystemModel()  # shared model (empty if new)
        self.undo = UndoStack()  # history of changes
        self.selection = Selection()  # what is selected
        self.dirty = False  # true when there are unsaved changes
        self.model.changed.connect(self._mark_dirty)  # any model change makes the project dirty

    def _mark_dirty(self, *_: object) -> None:  # listener for model changes
        self.dirty = True  # remember there is something to save

    @classmethod  # alternative constructor
    def create(cls, folder: Path, name: str) -> "Project":  # make a new project folder
        folder = Path(folder)  # accept strings too
        folder.mkdir(parents=True, exist_ok=True)  # create the folder
        for sub in SUBFOLDERS:  # create each standard subfolder
            (folder / sub).mkdir(exist_ok=True)  # create it if missing
        project = cls(folder)  # wrap the folder
        project.model.name = name  # set the project name
        project.save()  # write the first model file
        return project  # ready to use

    @classmethod  # alternative constructor
    def open(cls, folder: Path) -> "Project":  # open an existing project folder
        folder = Path(folder)  # accept strings too
        data = json.loads((folder / MODEL_FILE).read_text(encoding="utf-8"))  # read the model file
        return cls(folder, SystemModel.from_dict(data))  # build the project

    def path(self, relative: str) -> Path:  # turn a project-relative path into a full path
        return self.folder / relative  # join with the project folder

    def save(self) -> Path:  # write the model to disk safely
        target = self.folder / MODEL_FILE  # final file
        tmp = target.with_suffix(".json.tmp")  # temporary file next to it
        tmp.write_text(json.dumps(self.model.to_dict(), indent=2), encoding="utf-8")  # write everything first
        os.replace(tmp, target)  # swap in one step so a crash never leaves half a file
        self.dirty = False  # nothing left to save
        return target  # where it was saved

    # ---- undoable edits used by workspaces and the assistant --------------
    def cmd_add_part(self, part: Part, workspace: str = "") -> Command:  # undoable "add part"
        cmd = Command(f"Add {part.designator}", lambda: self.model.add_part(part), lambda: self.model.remove_part(part.id), workspace)  # do/undo pair
        self.undo.push(cmd)  # run and record it
        return cmd  # give it back

    def cmd_rename_signal(self, signal_id: str, new_name: str, workspace: str = "") -> Command:  # undoable rename
        old = self.model.signals[signal_id].name  # current name for undo
        cmd = Command(f"Rename {old} to {new_name}", lambda: self.model.rename_signal(signal_id, new_name), lambda: self.model.rename_signal(signal_id, old), workspace)  # do/undo pair
        self.undo.push(cmd)  # run and record it
        return cmd  # give it back
