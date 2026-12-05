"""Change sets: what the assistant proposes, shown as a preview, applied as one undo step."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass, field  # simple records
from typing import Any  # JSON values

from ..core.model import Part, PinAssignment, Signal, new_id  # model records
from ..core.project import Project  # the open project
from ..core.undo import Command  # undoable change

ADDED, CHANGED, FOUND = "+", "~", "▲"  # preview markers: added, changed, found

ALLOWED_OPS = ("add_part", "add_signal", "rename_signal", "assign_pin", "finding")  # the only things the assistant may do
FORBIDDEN_WORDS = ("flash", "download", "start motor", "program device")  # hardware actions it must never take


@dataclass  # plain record
class ChangeOp:  # one proposed operation
    op: str  # one of ALLOWED_OPS
    args: dict[str, Any] = field(default_factory=dict)  # arguments for the operation
    reason: str = ""  # why the assistant proposes it

    @property  # read-only helper
    def marker(self) -> str:  # +, ~ or ▲ for the preview list
        if self.op == "finding":  # a finding changes nothing
            return FOUND  # found marker
        if self.op in ("rename_signal", "assign_pin"):  # edits to existing objects
            return CHANGED  # changed marker
        return ADDED  # everything else adds something

    def describe(self) -> str:  # one line for the preview list
        a = self.args  # short name
        if self.op == "add_part":  # new part
            return f"{self.marker} Add part {a.get('designator')} {a.get('value', '')}".rstrip()  # e.g. "+ Add part R5 10k"
        if self.op == "add_signal":  # new signal
            return f"{self.marker} Add signal {a.get('name')}"  # e.g. "+ Add signal LED_STATUS"
        if self.op == "rename_signal":  # rename
            return f"{self.marker} Rename signal {a.get('old')} to {a.get('new')}"  # e.g. "~ Rename signal A to B"
        if self.op == "assign_pin":  # pin map change
            return f"{self.marker} Put {a.get('signal')} on {a.get('designator')} pin {a.get('pin')}"  # e.g. "~ Put PWM on U1 pin PA8"
        return f"{self.marker} {a.get('text', '')}"  # finding text


@dataclass  # plain record
class ChangeSet:  # the whole proposal
    title: str  # short name, used as the undo step name
    ops: list[ChangeOp]  # operations in order
    limits: str = ""  # honest limits of the result
    message: str = ""  # the assistant's reply text

    @classmethod  # alternative constructor
    def from_json(cls, data: dict[str, Any]) -> "ChangeSet":  # build from the model's structured output
        ops = []  # validated operations
        for raw in data.get("ops", []):  # each proposed op
            if raw.get("op") not in ALLOWED_OPS:  # unknown or not allowed
                continue  # drop it silently; it never reaches the preview
            ops.append(ChangeOp(raw["op"], dict(raw.get("args", {})), raw.get("reason", "")))  # keep it
        return cls(data.get("title", "Assistant change"), ops, data.get("limits", ""), data.get("message", ""))  # finished set

    def preview_lines(self) -> list[str]:  # text shown before anything changes
        lines = [op.describe() for op in self.ops]  # one line per op
        if self.limits:  # limits stated
            lines.append(f"Limits: {self.limits}")  # always shown last
        return lines  # list of lines

    def validate(self, project: Project) -> list[str]:  # problems that block Apply
        problems = []  # collected problems
        for op in self.ops:  # check each op against the model
            a = op.args  # short name
            text = " ".join(str(v) for v in a.values()).lower()  # all argument text
            if any(word in text for word in FORBIDDEN_WORDS):  # looks like a hardware action
                problems.append(f"Hardware actions need your own click: {op.describe()}")  # refuse
            if op.op == "add_part" and project.model.part_by_designator(a.get("designator", "")):  # duplicate designator
                problems.append(f"{a.get('designator')} already exists")  # report it
            if op.op == "rename_signal" and not project.model.signal_by_name(a.get("old", "")):  # unknown signal
                problems.append(f"No signal called {a.get('old')}")  # report it
            if op.op == "assign_pin":  # pin needs both ends
                if not project.model.part_by_designator(a.get("designator", "")):  # MCU missing
                    problems.append(f"No part {a.get('designator')}")  # report it
                if not project.model.signal_by_name(a.get("signal", "")) and not any(o.op == "add_signal" and o.args.get("name") == a.get("signal") for o in self.ops):  # signal missing and not being added
                    problems.append(f"No signal {a.get('signal')}")  # report it
        return problems  # empty list means it can be applied

    def apply(self, project: Project, workspace: str = "") -> None:  # apply everything as one undo step
        problems = self.validate(project)  # check first
        if problems:  # something is wrong
            raise ValueError("; ".join(problems))  # nothing is changed
        project.undo.begin_macro(f"Assistant: {self.title}")  # start one undo step
        try:  # make sure the macro is always closed
            for op in self.ops:  # each op in order
                cmd = _command_for(op, project, workspace)  # build its undoable command
                if cmd:  # findings have no command
                    project.undo.push(cmd)  # run and collect it
        finally:  # even on error
            project.undo.end_macro()  # close the step so Ctrl Z undoes all of it


def _command_for(op: ChangeOp, project: Project, workspace: str) -> Command | None:  # turn one op into a command
    m = project.model  # short name
    a = op.args  # short name
    if op.op == "add_part":  # add a part
        part = Part(new_id("part"), a["designator"], a.get("value", ""), a.get("footprint", ""))  # new part record
        return Command(op.describe(), lambda: m.add_part(part), lambda: m.remove_part(part.id), workspace)  # do/undo
    if op.op == "add_signal":  # add a signal
        sig = Signal(new_id("sig"), a["name"], a.get("kind", "digital"), a.get("description", ""))  # new signal record
        return Command(op.describe(), lambda: m.add_signal(sig), lambda: m.remove_signal(sig.id), workspace)  # do/undo
    if op.op == "rename_signal":  # rename a signal
        sig_id = m.signal_by_name(a["old"]).id  # find it now
        return Command(op.describe(), lambda: m.rename_signal(sig_id, a["new"]), lambda: m.rename_signal(sig_id, a["old"]), workspace)  # do/undo
    if op.op == "assign_pin":  # put a signal on a pin
        def do() -> None:  # look up ids at run time, the signal may have been added just before
            part = m.part_by_designator(a["designator"])  # the MCU
            sig = m.signal_by_name(a["signal"])  # the signal
            before[:] = [p for p in m.pins if p.part_id == part.id and p.pin == a["pin"]]  # remember what was on the pin
            m.assign_pin(PinAssignment(sig.id, part.id, a["pin"], a.get("function", "")))  # assign it
        def undo() -> None:  # put the pin back as it was
            part = m.part_by_designator(a["designator"])  # the MCU
            m.pins = [p for p in m.pins if not (p.part_id == part.id and p.pin == a["pin"])]  # clear the pin
            m.pins.extend(before)  # restore the old assignment if any
            m.changed.emit("pin", "")  # refresh views
        before: list[PinAssignment] = []  # storage shared by do and undo
        return Command(op.describe(), do, undo, workspace)  # do/undo
    return None  # findings change nothing


CHANGESET_SCHEMA: dict[str, Any] = {  # JSON schema the AI must answer in (structured output)
    "type": "object",  # one object
    "properties": {  # its fields
        "message": {"type": "string"},  # reply text for the chat
        "title": {"type": "string"},  # short name for the undo step
        "limits": {"type": "string"},  # honest limits of the result
        "ops": {  # proposed operations
            "type": "array",  # a list
            "items": {  # each item
                "type": "object",  # one op
                "properties": {  # its fields
                    "op": {"type": "string", "enum": list(ALLOWED_OPS)},  # only allowed ops
                    "reason": {"type": "string"},  # why
                    "args": {  # arguments (all strings to keep the schema simple)
                        "type": "object",  # key/value pairs
                        "properties": {k: {"type": "string"} for k in ("designator", "value", "footprint", "name", "kind", "description", "old", "new", "signal", "pin", "function", "text")},  # known keys
                        "required": [],  # every key is optional
                        "additionalProperties": False,  # no unknown keys
                    },  # end args
                },  # end op properties
                "required": ["op", "args", "reason"],  # every op needs these
                "additionalProperties": False,  # no unknown fields
            },  # end item
        },  # end ops
    },  # end properties
    "required": ["message", "title", "limits", "ops"],  # all fields required
    "additionalProperties": False,  # no unknown fields
}  # end schema
