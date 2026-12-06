"""Tools for PLC programming (and read access from Factory scene and System links)."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import asdict  # record to dict

from ..changeset import ChangeOp  # proposed operation
from ..env import AssistantEnv  # environment
from ..tools import ToolResult, ok, queued, tool  # tool helpers

S = {"type": "string"}  # short name for a string field
IEC_TYPES = ["BOOL", "INT", "DINT", "UINT", "UDINT", "SINT", "USINT", "WORD", "DWORD", "BYTE", "REAL", "LREAL", "TIME", "STRING"]  # tag types offered


def current_plc(env: AssistantEnv):  # newest PLC project: one already queued in this request, or the live session
    from ...engines.plc_project import PlcProject  # PLC project
    pending = env.latest_pending("plc_project")  # queued earlier in this request
    if pending:  # build on it
        return PlcProject.from_dict(pending.args["project"])  # copy
    return PlcProject.from_dict(env.plc_session().plc.to_dict())  # copy of the live project (never edited in place)


def _compile_report(plc) -> dict:  # compile result as data
    res = plc.compile()  # check everything
    return {"ok": res.ok, "problems": [f"{p.pou or 'tags'} line {p.line}: {p.message}" for p in res.problems]}  # summary


@tool("plc_get_program", "The PLC project: tag table with addresses, every program block with its language, declarations and body, tasks, target and compile status.",  # read tool
      workspaces=("plc", "factory", "links", "hmi", "wiring"))  # where offered
def plc_get_program(a: dict, env: AssistantEnv) -> ToolResult:  # PLC facts
    plc = current_plc(env)  # newest project
    return ok({"name": plc.name, "target": plc.target, "tags": [asdict(t) for t in plc.tags], "blocks": [asdict(p) for p in plc.pous],  # data
               "tasks": [asdict(t) for t in plc.tasks], "compile": _compile_report(plc)})  # more


@tool("plc_set_tags", "Propose adding or updating PLC tags (name, IEC type, direct address such as %IX0.0 / %QX0.1 / %IW64, comment, initial value, linked System Model signal) and removing tags by name.",  # propose tool
      {"tags": {"type": "array", "items": {"type": "object", "properties": {"name": S, "type": {"type": "string", "enum": IEC_TYPES}, "address": S, "comment": S, "initial": S, "signal": S},  # tag fields
                                            "required": ["name", "type"], "additionalProperties": False}},  # rules
       "remove": {"type": "array", "items": S}}, workspaces=("plc",), proposes=True)  # removals
def plc_set_tags(a: dict, env: AssistantEnv) -> ToolResult:  # queue a plc_project op with the new tag table
    from ...engines.plc_project import Tag, check_address  # tag record and address check
    plc = current_plc(env)  # copy to edit
    gone = {n.upper() for n in a.get("remove", [])}  # names to remove
    plc.tags = [t for t in plc.tags if t.name.upper() not in gone]  # drop them
    changed = []  # summary words
    for spec in a.get("tags", []):  # each tag
        address = check_address(spec.get("address", ""))  # validate the address (raises with a clear message)
        existing = plc.tag(spec["name"])  # same name already there
        if existing:  # update in place
            existing.type, existing.address = spec["type"], address  # type and address
            for k in ("comment", "initial", "signal"):  # optional fields
                if k in spec:  # given
                    setattr(existing, k, spec[k])  # set
            changed.append(f"~{spec['name']}")  # note
        else:  # new tag
            plc.add_tag(Tag(spec["name"], spec["type"], address, spec.get("comment", ""), spec.get("initial", ""), spec.get("signal", "")))  # add (checks duplicates)
            changed.append(f"+{spec['name']}")  # note
    clash = [t.address for t in plc.tags if t.address and sum(1 for u in plc.tags if u.address == t.address) > 1]  # same address twice
    if clash:  # refuse
        return ToolResult(f"Not queued: address used twice: {', '.join(sorted(set(clash)))}", error=True)  # error
    summary = f"tags {' '.join(changed + ['-' + n for n in sorted(gone)])}"  # one line
    return queued([ChangeOp("plc_project", {"project": plc.to_dict(), "summary": summary}, "PLC tags")], f"Compile: {_compile_report(plc)}")  # op


@tool("plc_write_block", "Propose creating or replacing one PLC program block in Structured Text (ST) or Instruction List (IL). Declarations are VAR ... END_VAR blocks; the body is the code only. "  # propose tool
      "New PROGRAMs are added to a task. Ladder, FBD and SFC are edited by hand in the PLC workspace. The whole project must compile or nothing is queued.",  # more description
      {"name": S, "kind": {"type": "string", "enum": ["PROGRAM", "FUNCTION_BLOCK", "FUNCTION"]}, "language": {"type": "string", "enum": ["ST", "IL"]},  # header
       "declarations": S, "body": S, "return_type": S, "comment": S, "task": S}, ("name", "kind", "language", "body"), workspaces=("plc",), proposes=True)  # fields
def plc_write_block(a: dict, env: AssistantEnv) -> ToolResult:  # queue a plc_project op with the new block
    from ...engines.plc_project import PouSource, Task  # block and task records
    plc = current_plc(env)  # copy to edit
    old = plc.pou(a["name"])  # existing block
    if old and old.language.upper() not in ("ST", "IL"):  # graphical block
        return ToolResult(f"Not queued: {a['name']} is a {old.language} block; graphical blocks are edited by hand. Use a new block name.", error=True)  # refuse
    block = PouSource(a["name"], a["kind"], a["language"], a.get("declarations", ""), a["body"], a.get("return_type", ""), a.get("comment", ""))  # new block
    plc.pous = [p for p in plc.pous if p.name.upper() != a["name"].upper()] + [block]  # replace or add
    if a["kind"] == "PROGRAM":  # programs must run in a task
        task_name = a.get("task") or (plc.tasks[0].name if plc.tasks else "MainTask")  # chosen task
        task = next((t for t in plc.tasks if t.name == task_name), None)  # find it
        if task is None:  # new task
            task = Task(task_name, 10, 1, [])  # 10 ms cycle
            plc.tasks.append(task)  # add
        if not any(t for t in plc.tasks if a["name"] in t.programs):  # not scheduled yet
            task.programs.append(a["name"])  # schedule it
    from ..ops import plc_problems  # compile check
    before = set(plc_problems(env.plc_session().plc))  # problems the project already had
    new = [p for p in plc_problems(plc) if p not in before]  # problems this block adds
    if new:  # does not compile
        return ToolResult("Not queued, the PLC compiler reports:\n" + "\n".join(new), error=True)  # model fixes it
    verb = "replace" if old else "add"  # summary word
    return queued([ChangeOp("plc_project", {"project": plc.to_dict(), "summary": f"{verb} {a['kind'].lower().replace('_', ' ')} {a['name']} ({a['language']})"}, "PLC code")],  # op
                  "Compiled with the Axiom IEC 61131-3 checker. Download to a real PLC stays a manual step.")  # honest note
