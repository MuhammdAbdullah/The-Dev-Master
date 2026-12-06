"""Change sets: what the assistant proposes, shown as a preview, applied as one undo step."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass, field  # simple records
from typing import Any  # JSON values

from ..core.project import Project  # the open project
from .env import AssistantEnv  # what operations act on
from .ops import ADDED, CHANGED, FORBIDDEN_WORDS, FOUND, OPS, REMOVED  # operation registry and markers

ALLOWED_OPS = tuple(OPS)  # the only things the assistant may do (every registered kind)
__all__ = ["ADDED", "CHANGED", "REMOVED", "FOUND", "ALLOWED_OPS", "FORBIDDEN_WORDS", "ChangeOp", "ChangeSet", "CHANGESET_SCHEMA", "as_env"]  # public names


def as_env(target: Project | AssistantEnv) -> AssistantEnv:  # accept a bare project (older callers and tests) or an environment
    return target if isinstance(target, AssistantEnv) else AssistantEnv(target)  # wrap if needed


@dataclass  # plain record
class ChangeOp:  # one proposed operation
    op: str  # one of ALLOWED_OPS
    args: dict[str, Any] = field(default_factory=dict)  # arguments for the operation
    reason: str = ""  # why the assistant proposes it

    @property  # read-only helper
    def kind(self):  # the registered operation kind
        return OPS[self.op]  # look it up

    @property  # read-only helper
    def marker(self) -> str:  # +, ~, - or ▲ for the preview list
        return self.kind.marker  # from the kind

    def describe(self) -> str:  # one line for the preview list
        return self.kind.describe(self.args)  # from the kind

    def detail(self, target: Project | AssistantEnv) -> str:  # longer preview text: code, diff or values
        try:  # previews must never crash the panel
            return self.kind.detail(self.args, as_env(target))  # from the kind
        except Exception as exc:  # anything odd
            return f"(no preview: {exc})"  # plain note


@dataclass  # plain record
class ChangeSet:  # the whole proposal
    title: str  # short name, used as the undo step name
    ops: list[ChangeOp]  # operations in order
    limits: str = ""  # honest limits of the result
    message: str = ""  # the assistant's reply text
    workspace: str = ""  # workspace id the proposal was made in

    @classmethod  # alternative constructor
    def from_json(cls, data: dict[str, Any]) -> "ChangeSet":  # build from structured data (scripted answers, saved proposals)
        ops = []  # validated operations
        for raw in data.get("ops", []):  # each proposed op
            if raw.get("op") not in OPS:  # unknown or not allowed
                continue  # drop it silently; it never reaches the preview
            ops.append(ChangeOp(raw["op"], dict(raw.get("args", {})), raw.get("reason", "")))  # keep it
        return cls(data.get("title", "Assistant change"), ops, data.get("limits", ""), data.get("message", ""), data.get("workspace", ""))  # finished set

    def to_json(self) -> dict[str, Any]:  # structured data (for logs and tests)
        return {"title": self.title, "limits": self.limits, "message": self.message, "workspace": self.workspace,  # header
                "ops": [{"op": o.op, "args": o.args, "reason": o.reason} for o in self.ops]}  # operations

    def preview_lines(self) -> list[str]:  # text shown before anything changes
        lines = [op.describe() for op in self.ops]  # one line per op
        if self.limits:  # limits stated
            lines.append(f"Limits: {self.limits}")  # always shown last
        return lines  # list of lines

    def changes(self) -> list[ChangeOp]:  # ops that change something (findings do not)
        return [o for o in self.ops if o.op != "finding"]  # filter

    def validate(self, target: Project | AssistantEnv) -> list[str]:  # problems that block Apply
        env = as_env(target)  # environment
        problems = []  # collected problems
        for i, op in enumerate(self.ops):  # check each op against the project
            if op.kind.hardware_check:  # ops whose words must never ask for a hardware action
                text = " ".join(str(v) for v in op.args.values()).lower()  # all argument text
                if any(word in text for word in FORBIDDEN_WORDS):  # looks like a hardware action
                    problems.append(f"Hardware actions need your own click: {op.describe()}")  # refuse
                    continue  # no further checks for this op
            try:  # a kind's check must never crash the panel
                problems += op.kind.validate(op.args, env, self.ops[:i + 1])  # kind-specific checks (sees earlier ops of this set)
            except Exception as exc:  # broken arguments
                problems.append(f"{op.describe()}: {exc}")  # report it
        return problems  # empty list means it can be applied

    def refresh_ids(self) -> set[str]:  # workspace pages that will need a redraw
        ids: set[str] = set()  # collected
        for op in self.ops:  # each op
            ids.update(op.kind.refresh)  # its pages
        return ids  # set

    def apply(self, target: Project | AssistantEnv, workspace: str = "") -> None:  # apply everything as one undo step
        env = as_env(target)  # environment
        problems = self.validate(env)  # check first
        if problems:  # something is wrong
            raise ValueError("; ".join(problems))  # nothing is changed
        undo = env.project.undo  # the app-wide history
        undo.begin_macro(f"Assistant: {self.title}")  # start one undo step
        done = []  # commands that ran, for rollback on failure
        try:  # make sure the macro is always closed
            for op in self.ops:  # each op in order
                cmd = op.kind.command(op.args, env, workspace or self.workspace)  # build its undoable command
                if cmd:  # findings have no command
                    undo.push(cmd)  # run and collect it
                    done.append(cmd)  # remember
        except Exception:  # one op failed half way
            for cmd in reversed(done):  # roll back what already ran
                cmd.undo()  # reverse it
            undo._macro = []  # drop the half step so history stays clean
            raise  # let the caller show the error
        finally:  # even on error
            undo.end_macro()  # close the step so Ctrl Z undoes all of it


CHANGESET_SCHEMA: dict[str, Any] = {  # JSON schema for a whole change set (used by scripted and saved proposals)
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
                    "args": {"type": "object"},  # arguments of that kind
                },  # end op properties
                "required": ["op", "args", "reason"],  # every op needs these
                "additionalProperties": False,  # no unknown fields
            },  # end item
        },  # end ops
    },  # end properties
    "required": ["message", "title", "limits", "ops"],  # all fields required
    "additionalProperties": False,  # no unknown fields
}  # end schema
