"""Back/forward history and the carried selection when moving between workspaces."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # simple records

from .events import Event  # change notifications


@dataclass(frozen=True)  # immutable record
class SelectionItem:  # one selected object that can travel between workspaces
    kind: str  # part, signal, net, tag, board, robot_link
    id: str  # model id of the object
    label: str  # text for the "carried" chip, for example "R1"


class Selection:  # the single app-wide selection
    """Holds what is selected now; every workspace reads the same selection."""  # class purpose

    def __init__(self) -> None:  # start with nothing selected
        self.items: list[SelectionItem] = []  # selected objects
        self.changed = Event()  # emitted when the selection changes

    def set(self, items: list[SelectionItem]) -> None:  # replace the selection
        self.items = list(items)  # copy the list
        self.changed.emit(self.items)  # tell every workspace

    def clear(self) -> None:  # select nothing
        self.set([])  # same as an empty selection

    @property  # read-only helper
    def primary(self) -> SelectionItem | None:  # the first selected object
        return self.items[0] if self.items else None  # first item or nothing


@dataclass(frozen=True)  # immutable record
class Location:  # one place in the app, used for back/forward
    workspace: str  # workspace id
    carried: SelectionItem | None = None  # what was selected when we arrived


class NavigationHistory:  # browser-style back and forward across workspaces
    """Alt Left and Alt Right step through the places the user has been."""  # class purpose

    def __init__(self, start: str) -> None:  # begin at the start workspace
        self._back: list[Location] = []  # places behind us
        self._forward: list[Location] = []  # places ahead of us (after going back)
        self.current = Location(start)  # where we are now
        self.changed = Event()  # emitted with the new Location after every move

    def go(self, workspace: str, carried: SelectionItem | None = None) -> Location:  # move to a workspace
        if workspace == self.current.workspace and carried == self.current.carried:  # same place
            return self.current  # nothing to record
        self._back.append(self.current)  # current place goes into the back list
        self._forward.clear()  # a new move drops the forward list
        self.current = Location(workspace, carried)  # arrive at the new place
        self.changed.emit(self.current)  # tell the shell
        return self.current  # return the new place

    def can_back(self) -> bool:  # is there somewhere to go back to
        return bool(self._back)  # true if back list is not empty

    def can_forward(self) -> bool:  # is there somewhere to go forward to
        return bool(self._forward)  # true if forward list is not empty

    def back(self) -> Location:  # step back one place
        if self._back:  # only if possible
            self._forward.append(self.current)  # current place becomes forward
            self.current = self._back.pop()  # previous place becomes current
            self.changed.emit(self.current)  # tell the shell
        return self.current  # where we are now

    def forward(self) -> Location:  # step forward one place
        if self._forward:  # only if possible
            self._back.append(self.current)  # current place becomes back
            self.current = self._forward.pop()  # next place becomes current
            self.changed.emit(self.current)  # tell the shell
        return self.current  # where we are now
