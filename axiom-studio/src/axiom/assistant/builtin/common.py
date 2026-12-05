"""Tools offered in every workspace: see the project and selection, read files, and propose model changes."""  # module purpose

from __future__ import annotations  # allow modern type hints

from ..changeset import ChangeOp  # proposed operation
from ..env import WRITABLE_ROOTS, AssistantEnv  # environment and write rules
from ..ops import BOM_SOURCES, PART_FIELDS, model_snapshot  # field lists and model summary
from ..tools import ToolResult, ok, queued, tool  # tool helpers

S = {"type": "string"}  # short name for a string field
PART_PROPS = {k: S for k in ("designator", *PART_FIELDS)}  # fields of one part
PART_PROPS["source"] = {"type": "string", "enum": list(BOM_SOURCES)}  # BOM source choices


@tool("project_overview", "Summary of the open project: parts, signals, MCU pin map, links, engine files and recent runs. Call this first when you need project facts.")  # read tool
def project_overview(a: dict, env: AssistantEnv) -> ToolResult:  # model summary
    snap = model_snapshot(env)  # compact model data
    snap["top_folders"] = sorted({f.split("/")[0] for f in env.list_files(limit=2000) if "/" in f})  # folders in use
    return ok(snap)  # JSON


@tool("selection_details", "Full details of what the user has selected right now (parts, signals, tags), including pins and connected signals.")  # read tool
def selection_details(a: dict, env: AssistantEnv) -> ToolResult:  # selected objects in detail
    m = env.model  # short name
    out = []  # one entry per selected item
    for item in env.project.selection.items:  # each selected object
        entry = {"kind": item.kind, "label": item.label}  # basics
        part = m.parts.get(item.id) or (m.part_by_designator(item.label) if item.kind == "part" else None)  # selected part
        sig = m.signals.get(item.id) or (m.signal_by_name(item.label) if item.kind == "signal" else None)  # selected signal
        if part:  # a part
            entry.update(designator=part.designator, value=part.value, footprint=part.footprint, props=part.props,  # fields
                         pins=[{"pin": p.pin, "signal": m.signals[p.signal_id].name if p.signal_id in m.signals else "", "function": p.function} for p in m.pins_for_part(part.id)])  # its pins
        if sig:  # a signal
            entry.update(name=sig.name, signal_kind=sig.kind, description=sig.description,  # fields
                         pins=[{"designator": m.parts[p.part_id].designator if p.part_id in m.parts else "", "pin": p.pin} for p in m.pins if p.signal_id == sig.id])  # where it goes
        out.append(entry)  # keep
    return ok(out or "Nothing is selected.")  # JSON or note


@tool("list_files", "List files in the project folder (or one sub-folder such as firmware, plc, analysis, parts).", {"folder": S})  # read tool
def list_files(a: dict, env: AssistantEnv) -> ToolResult:  # file list
    return ok(env.list_files(a.get("folder", "")))  # JSON list


@tool("read_file", "Read a text file from the project (firmware sources, KiCad files, PLC JSON, HMI XML, netlists). Max 200 kB.", {"path": S}, ("path",))  # read tool
def read_file(a: dict, env: AssistantEnv) -> ToolResult:  # file text
    return ok(env.read_text(a["path"]))  # text


@tool("describe_change", "Give the proposed change a short title (used as the undo step name) and state its honest accuracy limits. Call once when you propose changes.",  # meta tool
      {"title": S, "limits": S}, ("title", "limits"))  # fields
def describe_change(a: dict, env: AssistantEnv) -> ToolResult:  # title and limits
    return ToolResult("Noted.", title=a["title"].strip()[:80], limits=a["limits"].strip())  # stored by the agent


@tool("add_parts", "Propose adding parts to the shared project model (schematic, BOM and CAD all see them). Designators must be new.",  # propose tool
      {"parts": {"type": "array", "items": {"type": "object", "properties": PART_PROPS, "required": ["designator"], "additionalProperties": False}}}, ("parts",), proposes=True)  # fields
def add_parts(a: dict, env: AssistantEnv) -> ToolResult:  # queue add_part ops
    return queued([ChangeOp("add_part", dict(p), "requested") for p in a["parts"]])  # ops


@tool("remove_part", "Propose removing one part (its pin assignments go with it).", {"designator": S}, ("designator",), proposes=True)  # propose tool
def remove_part(a: dict, env: AssistantEnv) -> ToolResult:  # queue remove_part
    return queued([ChangeOp("remove_part", {"designator": a["designator"]}, "requested")])  # op


@tool("set_part_fields", "Propose changing a part's value, footprint or BOM fields (mpn, manufacturer, source, dnp yes/no, supplier, description).",  # propose tool
      PART_PROPS, ("designator",), proposes=True)  # fields
def set_part_fields(a: dict, env: AssistantEnv) -> ToolResult:  # queue set_part_fields
    return queued([ChangeOp("set_part_fields", dict(a), "requested")])  # op


@tool("add_signals", "Propose new named signals (a signal is one object shared by schematic net, MCU pin, PLC tag and wire).",  # propose tool
      {"signals": {"type": "array", "items": {"type": "object", "properties": {"name": S, "kind": {"type": "string", "enum": ["digital", "analog", "power", "bus"]}, "description": S}, "required": ["name"], "additionalProperties": False}}},  # fields
      ("signals",), proposes=True)  # required
def add_signals(a: dict, env: AssistantEnv) -> ToolResult:  # queue add_signal ops
    return queued([ChangeOp("add_signal", dict(s), "requested") for s in a["signals"]])  # ops


@tool("rename_signal", "Propose renaming a signal everywhere at once.", {"old": S, "new": S}, ("old", "new"), proposes=True)  # propose tool
def rename_signal(a: dict, env: AssistantEnv) -> ToolResult:  # queue rename
    return queued([ChangeOp("rename_signal", dict(a), "requested")])  # op


@tool("assign_pins", "Propose putting signals on MCU pins (for example MOTOR_L_PWM on U1 pin PA8 with function TIM1_CH1).",  # propose tool
      {"pins": {"type": "array", "items": {"type": "object", "properties": {"signal": S, "designator": S, "pin": S, "function": S}, "required": ["signal", "designator", "pin"], "additionalProperties": False}}},  # fields
      ("pins",), proposes=True)  # required
def assign_pins(a: dict, env: AssistantEnv) -> ToolResult:  # queue assign_pin ops
    return queued([ChangeOp("assign_pin", dict(p), "requested") for p in a["pins"]])  # ops


@tool("add_finding", "Report a review finding (a problem or risk) without changing anything. Use for design reviews.", {"text": S}, ("text",), proposes=True)  # propose tool
def add_finding(a: dict, env: AssistantEnv) -> ToolResult:  # queue a finding
    return queued([ChangeOp("finding", {"text": a["text"]}, "review")])  # op


@tool("write_text_file", f"Propose creating or replacing a text file in one of these folders: {', '.join(WRITABLE_ROOTS)} (firmware sources, notes, HMI XML, extra docs). Give the whole file.",  # propose tool
      {"path": S, "text": S}, ("path", "text"), proposes=True)  # fields
def write_text_file(a: dict, env: AssistantEnv) -> ToolResult:  # queue write_file
    return queued([ChangeOp("write_file", {"path": env.check_writable(a["path"]), "text": a["text"]}, "requested")])  # op
