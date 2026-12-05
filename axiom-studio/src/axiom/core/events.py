"""Tiny event system used by the project model (works without Qt so it can be unit tested)."""  # module purpose

from __future__ import annotations  # allow modern type hints on older Pythons

from typing import Any, Callable  # types for listener functions


class Event:  # one named event that listeners can subscribe to
    """A list of callbacks that are all called when the event is emitted."""  # class purpose

    def __init__(self) -> None:  # create an event with no listeners
        self._listeners: list[Callable[..., Any]] = []  # registered callbacks in order

    def connect(self, listener: Callable[..., Any]) -> None:  # add a listener
        if listener not in self._listeners:  # avoid adding the same listener twice
            self._listeners.append(listener)  # remember the listener

    def disconnect(self, listener: Callable[..., Any]) -> None:  # remove a listener
        if listener in self._listeners:  # only remove if it is registered
            self._listeners.remove(listener)  # forget the listener

    def emit(self, *args: Any, **kwargs: Any) -> None:  # call every listener
        for listener in list(self._listeners):  # copy so listeners may disconnect while we loop
            listener(*args, **kwargs)  # pass the event data through
