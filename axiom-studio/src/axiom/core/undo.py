"""Undo and redo for every change to the project, across all workspaces."""  # module purpose

from __future__ import annotations  # allow modern type hints

from typing import Callable  # type for do/undo functions

from .events import Event  # notify the UI when the stack changes


class Command:  # one reversible change
    """A change with a name, a do function and an undo function."""  # class purpose

    def __init__(self, name: str, do: Callable[[], None], undo: Callable[[], None], workspace: str = "") -> None:  # build a command
        self.name = name  # text shown in History and the Edit menu
        self._do = do  # function that makes the change
        self._undo = undo  # function that reverses it
        self.workspace = workspace  # which workspace made it (for highlighting)

    def redo(self) -> None:  # apply the change
        self._do()  # run the do function

    def undo(self) -> None:  # reverse the change
        self._undo()  # run the undo function


class CompoundCommand(Command):  # several commands treated as one undo step
    """Used when the assistant applies a change set: one Ctrl Z undoes all of it."""  # class purpose

    def __init__(self, name: str, children: list[Command], workspace: str = "") -> None:  # build from children
        self.children = list(children)  # keep the child commands in order
        super().__init__(name, self._do_all, self._undo_all, workspace)  # wire do/undo to helpers

    def _do_all(self) -> None:  # apply every child in order
        for child in self.children:  # forwards
            child.redo()  # apply one

    def _undo_all(self) -> None:  # undo every child in reverse order
        for child in reversed(self.children):  # backwards
            child.undo()  # reverse one


class UndoStack:  # the app-wide history of changes
    """Push commands, undo and redo them, and report changes."""  # class purpose

    def __init__(self, limit: int = 500) -> None:  # create an empty history
        self._done: list[Command] = []  # commands that can be undone
        self._undone: list[Command] = []  # commands that can be redone
        self.limit = limit  # how many steps to keep
        self.changed = Event()  # emitted after any push, undo or redo
        self._macro: list[Command] | None = None  # open macro collecting commands, if any
        self._macro_name = ""  # name of the open macro

    def push(self, command: Command) -> None:  # run a command and record it
        command.redo()  # make the change now
        if self._macro is not None:  # inside a macro
            self._macro.append(command)  # collect it into the macro
            return  # the macro is recorded when it ends
        self._record(command)  # record a single step

    def _record(self, command: Command) -> None:  # add a finished step to history
        self._done.append(command)  # it can now be undone
        self._undone.clear()  # a new change drops the redo list
        if len(self._done) > self.limit:  # history too long
            self._done.pop(0)  # forget the oldest step
        self.changed.emit()  # tell the UI

    def begin_macro(self, name: str) -> None:  # start grouping commands into one step
        if self._macro is not None:  # nesting is not supported
            raise RuntimeError("A macro is already open")  # make the mistake obvious
        self._macro = []  # start collecting
        self._macro_name = name  # remember the step name

    def end_macro(self) -> None:  # finish grouping
        children = self._macro or []  # commands collected
        self._macro = None  # close the macro
        if children:  # only record if something happened
            compound = CompoundCommand(self._macro_name, [])  # empty compound (children already applied)
            compound.children = children  # attach the children without re-running them
            self._record(compound)  # one undo step for all of them

    def can_undo(self) -> bool:  # is there anything to undo
        return bool(self._done)  # true if history is not empty

    def can_redo(self) -> bool:  # is there anything to redo
        return bool(self._undone)  # true if redo list is not empty

    def undo(self) -> Command | None:  # undo the last step
        if not self._done:  # nothing to undo
            return None  # do nothing
        command = self._done.pop()  # take the last step
        command.undo()  # reverse it
        self._undone.append(command)  # it can now be redone
        self.changed.emit()  # tell the UI
        return command  # return it so the UI can name it

    def redo(self) -> Command | None:  # redo the last undone step
        if not self._undone:  # nothing to redo
            return None  # do nothing
        command = self._undone.pop()  # take it back
        command.redo()  # apply it again
        self._done.append(command)  # it can be undone again
        self.changed.emit()  # tell the UI
        return command  # return it

    def history(self) -> list[str]:  # names of all undoable steps, oldest first
        return [c.name for c in self._done]  # list of names
