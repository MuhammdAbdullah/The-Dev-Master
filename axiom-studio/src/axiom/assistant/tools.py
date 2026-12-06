"""Tools the assistant can call, registered per workspace. Read tools answer questions; propose tools only queue operations for the preview."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # tool results are JSON text
from dataclasses import dataclass, field  # simple records
from typing import Any, Callable  # type hints

from .changeset import ChangeOp  # proposed operation
from .env import AssistantEnv  # what tools act on

ALL = "*"  # workspace id meaning "every workspace"


@dataclass  # plain record
class ToolResult:  # what a tool hands back to the agent loop
    text: str  # result text the model reads (JSON or plain)
    ops: list[ChangeOp] = field(default_factory=list)  # operations queued for the preview (propose tools only)
    error: bool = False  # True tells the model the call failed and why
    title: str = ""  # optional change-set title (describe_change tool)
    limits: str = ""  # optional limits text (describe_change tool)


@dataclass(frozen=True)  # immutable record
class ToolSpec:  # one tool
    name: str  # tool name the model calls, for example plc_write_block
    description: str  # what it does and when to use it (the model reads this)
    input_schema: dict[str, Any]  # JSON schema of its input
    run: Callable[[dict[str, Any], AssistantEnv], ToolResult]  # the implementation
    workspaces: tuple[str, ...] = (ALL,)  # workspace ids where it is offered
    proposes: bool = False  # True when it queues changes (never applies them)

    def api_dict(self) -> dict[str, Any]:  # definition sent to the provider
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}  # Messages API tool shape


@dataclass(frozen=True)  # immutable record
class WorkspaceHelp:  # per-workspace prompt text and example requests
    workspace: str  # workspace id
    guidance: str  # extra instructions for the model in this workspace
    examples: tuple[str, ...] = ()  # suggestion chips shown in the panel


class ToolRegistry:  # every tool and workspace help text
    """Workspaces add tools through register(); the agent asks for_workspace(id)."""  # class purpose

    def __init__(self) -> None:  # empty registry
        self._tools: dict[str, ToolSpec] = {}  # by name, in registration order
        self._help: dict[str, WorkspaceHelp] = {}  # by workspace id

    def register(self, spec: ToolSpec) -> ToolSpec:  # add or replace a tool
        if not spec.name.replace("_", "").isalnum() or len(spec.name) > 64:  # names the API accepts
            raise ValueError(f"Bad tool name {spec.name!r}")  # programming mistake
        self._tools[spec.name] = spec  # store it
        return spec  # give it back

    def add_help(self, help_: WorkspaceHelp) -> None:  # add or replace workspace help
        self._help[help_.workspace] = help_  # store it

    def help_for(self, workspace: str) -> WorkspaceHelp:  # help for one workspace (empty if none)
        return self._help.get(workspace, WorkspaceHelp(workspace, ""))  # default empty

    def get(self, name: str) -> ToolSpec | None:  # one tool by name
        return self._tools.get(name)  # or None

    def for_workspace(self, workspace: str) -> list[ToolSpec]:  # tools offered in one workspace, in a stable order (keeps the prompt cache warm)
        return [t for t in self._tools.values() if ALL in t.workspaces or workspace in t.workspaces]  # filter

    def names(self) -> list[str]:  # every tool name
        return list(self._tools)  # list


REGISTRY = ToolRegistry()  # the app-wide registry


def tool(name: str, description: str, properties: dict[str, Any] | None = None, required: tuple[str, ...] = (),  # decorator to register a function as a tool
         workspaces: tuple[str, ...] = (ALL,), proposes: bool = False, registry: ToolRegistry | None = None) -> Callable:  # more options
    schema = {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": False}  # input schema

    def wrap(fn: Callable[[dict[str, Any], AssistantEnv], ToolResult]) -> Callable:  # register and return the function unchanged
        (registry or REGISTRY).register(ToolSpec(name, description, schema, fn, tuple(workspaces), proposes))  # add it
        return fn  # unchanged
    return wrap  # decorator


def check_input(schema: dict[str, Any], data: Any, where: str = "input") -> list[str]:  # small JSON-schema check (types, required, enums, no extras)
    problems: list[str] = []  # collected
    kind = schema.get("type")  # expected type
    types = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool}  # JSON -> Python
    if kind in types and (not isinstance(data, types[kind]) or (kind in ("integer", "number") and isinstance(data, bool))):  # wrong type
        return [f"{where} should be {kind}"]  # stop here
    if "enum" in schema and data not in schema["enum"]:  # not one of the allowed values
        problems.append(f"{where} must be one of {schema['enum']}")  # problem
    if kind == "object":  # check fields
        props = schema.get("properties", {})  # known fields
        for key in schema.get("required", []):  # required fields
            if key not in data:  # missing
                problems.append(f"{where}.{key} is required")  # problem
        for key, value in data.items():  # given fields
            if key in props:  # known
                problems += check_input(props[key], value, f"{where}.{key}")  # check it
            elif schema.get("additionalProperties") is False:  # unknown and not allowed
                problems.append(f"{where}.{key} is not a known field")  # problem
    if kind == "array" and "items" in schema:  # check each item
        for i, item in enumerate(data):  # each item
            problems += check_input(schema["items"], item, f"{where}[{i}]")  # check it
    return problems  # empty means valid


def run_tool(spec: ToolSpec, data: Any, env: AssistantEnv) -> ToolResult:  # validate input, run, and turn any failure into a plain error result
    problems = check_input(spec.input_schema, data)  # schema check first
    if problems:  # bad input
        return ToolResult("Invalid input: " + "; ".join(problems), error=True)  # tell the model
    try:  # tools must never crash the app
        result = spec.run(data, env)  # run it
    except Exception as exc:  # any failure
        return ToolResult(f"{type(exc).__name__}: {exc}", error=True)  # tell the model
    if spec.proposes and result.ops and not result.error:  # queued changes: check them now so the model can fix mistakes
        from .changeset import ChangeSet  # local import keeps module load order simple
        problems = ChangeSet("check", merge_ops(env.pending, result.ops)).validate(env)  # same checks as Apply, with earlier queued ops
        if problems:  # would not apply
            return ToolResult("Not queued, fix and call again: " + "; ".join(problems), error=True)  # nothing queued
    return result  # fine


def ok(data: Any, ops: list[ChangeOp] | None = None) -> ToolResult:  # helper: JSON result, optionally with queued ops
    text = data if isinstance(data, str) else json.dumps(data, indent=1, default=str)  # JSON text
    return ToolResult(text, list(ops or []))  # result


def queued(ops: list[ChangeOp], note: str = "") -> ToolResult:  # helper: result for a propose tool
    lines = [o.describe() for o in ops]  # what was queued
    text = "Queued for the user's preview (nothing is changed until they press Apply):\n" + "\n".join(lines)  # message
    return ToolResult(text + (f"\n{note}" if note else ""), list(ops))  # result


STATE_OPS = ("sim_netlist", "plc_project", "analysis_studies", "cad_params")  # ops that carry a whole new state: the newest one wins


def merge_ops(pending: list[ChangeOp], new: list[ChangeOp]) -> list[ChangeOp]:  # add new ops, replacing older ones they supersede
    out = list(pending)  # copy
    for op in new:  # each new op
        if op.op in STATE_OPS:  # whole-state op
            older = [o for o in out if o.op == op.op]  # states it replaces
            if older and older[-1].args.get("summary") and "summary" in op.args:  # keep what the older step said
                op = ChangeOp(op.op, {**op.args, "summary": f"{older[-1].args['summary']}; {op.args['summary']}"}, op.reason)  # combined summary
            out = [o for o in out if o.op != op.op]  # drop the older state
        if op.op == "write_file":  # same file written again
            out = [o for o in out if not (o.op == "write_file" and o.args.get("path") == op.args.get("path"))]  # drop the older text
        out.append(op)  # add the new one
    return out  # merged list
