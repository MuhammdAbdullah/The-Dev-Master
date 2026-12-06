"""Operations the assistant may propose. Each kind knows how to describe, check, preview and apply itself as one undoable command."""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # deep copies of saved states
import difflib  # unified diffs for the preview
import json  # JSON files
import shutil  # remove a built part folder on undo
from dataclasses import asdict  # record to dict
from typing import Any, Callable  # type hints

from ..core.model import Part, PinAssignment, Signal, new_id  # model records
from ..core.undo import Command  # undoable change
from .env import AssistantEnv  # what operations act on

ADDED, CHANGED, REMOVED, FOUND = "+", "~", "-", "▲"  # preview markers: added, changed, removed, found
FORBIDDEN_WORDS = ("flash the", "flash board", "download to plc", "start motor", "program device", "run motor")  # hardware actions it must never take
PART_FIELDS = ("value", "footprint", "mpn", "manufacturer", "source", "dnp", "description", "supplier")  # part fields the assistant may set
BOM_SOURCES = ("PCB", "Mechanical", "Electrical", "Bought-in")  # BOM sources used by Documents and manufacturing


class OpKind:  # one kind of operation
    """Subclass per kind: name, marker, describe, detail, validate and command."""  # class purpose

    name = ""  # op id used in change sets
    marker = ADDED  # preview marker
    refresh: tuple[str, ...] = ()  # workspace pages to redraw after apply or undo (model ops redraw through events)
    hardware_check = False  # True for ops whose text should never ask for a hardware action

    def describe(self, a: dict[str, Any]) -> str:  # one line for the preview list
        return self.name  # override

    def detail(self, a: dict[str, Any], env: AssistantEnv) -> str:  # longer preview text (code, diff, values)
        return ""  # override when useful

    def validate(self, a: dict[str, Any], env: AssistantEnv, pending: list["Any"]) -> list[str]:  # problems that block Apply
        return []  # override

    def command(self, a: dict[str, Any], env: AssistantEnv, workspace: str) -> Command | None:  # the undoable change
        return None  # findings change nothing


OPS: dict[str, OpKind] = {}  # registry: op name -> kind


def register_op(kind: OpKind) -> OpKind:  # add an operation kind to the registry
    if not kind.name:  # nameless kind
        raise ValueError("An operation kind needs a name")  # programming mistake
    OPS[kind.name] = kind  # store it
    return kind  # give it back


def _pending_adds(pending: list[Any], op: str, key: str) -> set[str]:  # names added earlier in the same change set
    return {str(o.args.get(key, "")) for o in pending if o.op == op}  # set of names


def _diff(old: str, new: str, name: str) -> str:  # unified diff text, or the new text if nothing existed
    if not old:  # new file
        return new  # whole text
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), f"{name} (now)", f"{name} (proposed)", lineterm="", n=2)  # diff
    return "\n".join(lines) or "(no change)"  # text


def _refreshing(env: AssistantEnv, ids: tuple[str, ...], fn: Callable[[], None]) -> Callable[[], None]:  # wrap do/undo so pages redraw
    def run() -> None:  # the wrapped function
        fn()  # make the change
        env.refresh(ids)  # redraw pages that read files
    return run  # wrapped


# ---- System Model operations (schematic, BOM fields, pin map) ------------------------------------------------

class AddPart(OpKind):  # add a part to the shared model
    name, marker, hardware_check = "add_part", ADDED, True  # id, marker, check

    def describe(self, a):  # e.g. "+ Add part R5 10k"
        return f"{self.marker} Add part {a.get('designator')} {a.get('value', '')}".rstrip()  # line

    def detail(self, a, env):  # all fields
        return "\n".join(f"{k}: {v}" for k, v in a.items() if v not in ("", None))  # key: value lines

    def validate(self, a, env, pending):  # designator must be new and present
        des = str(a.get("designator", "")).strip()  # designator
        if not des:  # missing
            return ["A part needs a designator such as R5"]  # problem
        if env.model.part_by_designator(des) or list(_pending_adds(pending, "add_part", "designator")).count(des) > 1:  # duplicate
            return [f"{des} already exists"]  # problem
        if a.get("source") and a["source"] not in BOM_SOURCES:  # unknown BOM source
            return [f"Source must be one of {', '.join(BOM_SOURCES)}"]  # problem
        return []  # fine

    def command(self, a, env, workspace):  # do/undo pair
        props = {k: a[k] for k in ("mpn", "manufacturer", "source", "description", "supplier") if a.get(k)}  # extra fields
        if str(a.get("dnp", "")).lower() in ("yes", "true", "1"):  # do not populate
            props["dnp"] = True  # flag
        part = Part(new_id("part"), a["designator"], a.get("value", ""), a.get("footprint", ""), props=props)  # new record
        m = env.model  # short name
        return Command(self.describe(a), lambda: m.add_part(part), lambda: m.remove_part(part.id), workspace)  # change


class RemovePart(OpKind):  # take a part out of the model
    name, marker, hardware_check = "remove_part", REMOVED, True  # id, marker, check

    def describe(self, a):  # e.g. "- Remove part R7"
        return f"{self.marker} Remove part {a.get('designator')}"  # line

    def validate(self, a, env, pending):  # part must exist
        return [] if env.model.part_by_designator(str(a.get("designator", ""))) else [f"No part {a.get('designator')}"]  # check

    def command(self, a, env, workspace):  # do/undo pair keeping pins
        m = env.model  # short name
        saved: dict[str, Any] = {}  # part and pins kept for undo

        def do() -> None:  # remove it
            part = m.part_by_designator(a["designator"])  # find it now
            saved["pins"] = m.pins_for_part(part.id)  # its pin assignments
            saved["part"] = m.remove_part(part.id)  # remove and keep

        def undo() -> None:  # put it back
            m.add_part(saved["part"])  # part
            for pin in saved["pins"]:  # each pin
                m.assign_pin(pin)  # restore

        return Command(self.describe(a), do, undo, workspace)  # change


class SetPartFields(OpKind):  # change value, footprint or BOM fields of a part
    name, marker, hardware_check = "set_part_fields", CHANGED, True  # id, marker, check

    def describe(self, a):  # e.g. "~ R5: mpn = RC0603FR-0710KL"
        fields = ", ".join(f"{k} = {v}" for k, v in a.items() if k in PART_FIELDS)  # changed fields
        return f"{self.marker} {a.get('designator')}: {fields}"  # line

    def validate(self, a, env, pending):  # part must exist and fields must be known
        problems = []  # collected
        if not env.model.part_by_designator(str(a.get("designator", ""))) and str(a.get("designator")) not in _pending_adds(pending, "add_part", "designator"):  # missing
            problems.append(f"No part {a.get('designator')}")  # problem
        if not any(k in PART_FIELDS for k in a):  # nothing to set
            problems.append("No field to change")  # problem
        if a.get("source") and a["source"] not in BOM_SOURCES:  # unknown source
            problems.append(f"Source must be one of {', '.join(BOM_SOURCES)}")  # problem
        return problems  # list

    def command(self, a, env, workspace):  # do/undo pair
        m = env.model  # short name
        before: dict[str, Any] = {}  # old values

        def do() -> None:  # set fields
            part = m.part_by_designator(a["designator"])  # look up now (may have been added just before)
            before.update(value=part.value, footprint=part.footprint, props=copy.deepcopy(part.props))  # remember
            for k, v in a.items():  # each field
                if k == "value":  # main value
                    part.value = str(v)  # set
                elif k == "footprint":  # footprint
                    part.footprint = str(v)  # set
                elif k == "dnp":  # do-not-populate flag
                    part.props["dnp"] = str(v).lower() in ("yes", "true", "1")  # boolean
                elif k in PART_FIELDS:  # BOM property
                    part.props[k] = str(v)  # set
            m.changed.emit("part", part.id)  # refresh views

        def undo() -> None:  # restore old values
            part = m.part_by_designator(a["designator"])  # same part
            part.value, part.footprint, part.props = before["value"], before["footprint"], before["props"]  # restore
            m.changed.emit("part", part.id)  # refresh views

        return Command(self.describe(a), do, undo, workspace)  # change


class AddSignal(OpKind):  # add a named signal
    name, marker, hardware_check = "add_signal", ADDED, True  # id, marker, check

    def describe(self, a):  # e.g. "+ Add signal LED_STATUS"
        return f"{self.marker} Add signal {a.get('name')}"  # line

    def validate(self, a, env, pending):  # name must be new
        name = str(a.get("name", "")).strip()  # name
        if not name:  # missing
            return ["A signal needs a name"]  # problem
        if env.model.signal_by_name(name):  # exists
            return [f"Signal {name} already exists"]  # problem
        if a.get("kind", "digital") not in ("digital", "analog", "power", "bus"):  # unknown kind
            return [f"Signal kind must be digital, analog, power or bus (got {a.get('kind')})"]  # problem
        return []  # fine

    def command(self, a, env, workspace):  # do/undo pair
        sig = Signal(new_id("sig"), a["name"], a.get("kind", "digital") or "digital", a.get("description", ""))  # record
        m = env.model  # short name
        return Command(self.describe(a), lambda: m.add_signal(sig), lambda: m.remove_signal(sig.id), workspace)  # change


class RenameSignal(OpKind):  # rename a signal everywhere at once
    name, marker, hardware_check = "rename_signal", CHANGED, True  # id, marker, check

    def describe(self, a):  # e.g. "~ Rename signal A to B"
        return f"{self.marker} Rename signal {a.get('old')} to {a.get('new')}"  # line

    def validate(self, a, env, pending):  # old must exist, new must be free
        problems = []  # collected
        if not env.model.signal_by_name(str(a.get("old", ""))):  # missing
            problems.append(f"No signal called {a.get('old')}")  # problem
        if env.model.signal_by_name(str(a.get("new", ""))):  # clash
            problems.append(f"A signal called {a.get('new')} already exists")  # problem
        return problems  # list

    def command(self, a, env, workspace):  # do/undo pair
        m = env.model  # short name
        sig_id = m.signal_by_name(a["old"]).id  # find it now
        return Command(self.describe(a), lambda: m.rename_signal(sig_id, a["new"]), lambda: m.rename_signal(sig_id, a["old"]), workspace)  # change


class AssignPin(OpKind):  # put a signal on an MCU pin
    name, marker, hardware_check = "assign_pin", CHANGED, True  # id, marker, check

    def describe(self, a):  # e.g. "~ Put PWM on U1 pin PA8"
        fn = f" ({a['function']})" if a.get("function") else ""  # alternate function
        return f"{self.marker} Put {a.get('signal')} on {a.get('designator')} pin {a.get('pin')}{fn}"  # line

    def validate(self, a, env, pending):  # both ends must exist (or be added in this set)
        problems = []  # collected
        if not env.model.part_by_designator(str(a.get("designator", ""))) and str(a.get("designator")) not in _pending_adds(pending, "add_part", "designator"):  # MCU missing
            problems.append(f"No part {a.get('designator')}")  # problem
        if not env.model.signal_by_name(str(a.get("signal", ""))) and str(a.get("signal")) not in _pending_adds(pending, "add_signal", "name"):  # signal missing
            problems.append(f"No signal {a.get('signal')}")  # problem
        if not str(a.get("pin", "")).strip():  # no pin
            problems.append("A pin name such as PA8 is needed")  # problem
        return problems  # list

    def command(self, a, env, workspace):  # do/undo pair
        m = env.model  # short name
        before: list[PinAssignment] = []  # what was on the pin

        def do() -> None:  # look up ids at run time, the signal may have been added just before
            part = m.part_by_designator(a["designator"])  # the MCU
            sig = m.signal_by_name(a["signal"])  # the signal
            before[:] = [p for p in m.pins if p.part_id == part.id and p.pin == a["pin"]]  # remember the old assignment
            m.assign_pin(PinAssignment(sig.id, part.id, a["pin"], a.get("function", "")))  # assign it

        def undo() -> None:  # put the pin back as it was
            part = m.part_by_designator(a["designator"])  # the MCU
            m.pins = [p for p in m.pins if not (p.part_id == part.id and p.pin == a["pin"])]  # clear the pin
            m.pins.extend(before)  # restore the old assignment if any
            m.changed.emit("pin", "")  # refresh views

        return Command(self.describe(a), do, undo, workspace)  # change


class Finding(OpKind):  # a note that changes nothing (a review result)
    name, marker, hardware_check = "finding", FOUND, True  # id, marker, check

    def describe(self, a):  # e.g. "▲ C3 is rated 6.3 V on a 12 V rail"
        return f"{self.marker} {a.get('text', '')}"  # line


# ---- file and workspace-state operations ------------------------------------------------------------------

class WriteFile(OpKind):  # create or replace a text file (firmware sources, notes, HMI XML)
    name, marker = "write_file", CHANGED  # id, marker

    def _refresh_for(self, rel: str) -> tuple[str, ...]:  # pages that show this folder
        return {"firmware": ("firmware",), "hmi": ("hmi",), "docs": ("docs",)}.get(rel.split("/")[0], ())  # by top folder

    def describe(self, a):  # e.g. "~ Write firmware/main.c (120 lines)"
        n = str(a.get("text", "")).count("\n") + 1  # line count
        return f"{self.marker} Write {a.get('path')} ({n} lines)"  # line

    def detail(self, a, env):  # diff against the current file
        try:  # the path may be bad
            old = env.read_text(a["path"]) if env.path(a["path"]).exists() else ""  # current text
        except Exception:  # unreadable
            old = ""  # treat as new
        return _diff(old, str(a.get("text", "")), str(a.get("path")))  # diff text

    def validate(self, a, env, pending):  # path must be allowed
        try:  # check the path
            env.check_writable(str(a.get("path", "")))  # allowed folder and type
        except ValueError as exc:  # refused
            return [str(exc)]  # problem
        if not isinstance(a.get("text"), str):  # no text
            return ["No file text given"]  # problem
        return []  # fine

    def command(self, a, env, workspace):  # do/undo pair restoring the old file
        rel = env.check_writable(a["path"])  # clean path
        path = env.path(rel)  # full path
        saved: dict[str, Any] = {}  # old bytes, or None if the file did not exist
        ids = self._refresh_for(rel)  # pages to redraw

        def do() -> None:  # write the new text
            saved["old"] = path.read_bytes() if path.exists() else None  # remember
            path.parent.mkdir(parents=True, exist_ok=True)  # folder
            path.write_text(a["text"], encoding="utf-8")  # write
            env.model.changed.emit("file", rel)  # tell listeners

        def undo() -> None:  # restore or delete
            if saved.get("old") is None:  # the file was new
                path.unlink(missing_ok=True)  # remove it
            else:  # it existed
                path.write_bytes(saved["old"])  # put the old bytes back
            env.model.changed.emit("file", rel)  # tell listeners

        return Command(self.describe(a), _refreshing(env, ids, do), _refreshing(env, ids, undo), workspace)  # change


class SimNetlist(OpKind):  # replace the circuit simulation netlist (shared with Virtual instruments)
    name, marker, refresh = "sim_netlist", CHANGED, ("sim", "instruments")  # id, marker, pages

    def describe(self, a):  # e.g. "~ Set simulation netlist: RC filter"
        title = str(a.get("netlist", "")).splitlines()[0] if a.get("netlist") else ""  # SPICE title line
        return f"{self.marker} Set simulation netlist: {title.lstrip('* ').strip() or 'untitled'}"  # line

    def detail(self, a, env):  # diff against the current netlist
        sess = env.circuit()  # shared session
        old = sess.netlist if sess else ""  # current text
        return _diff(old, str(a.get("netlist", "")), "netlist")  # diff

    def validate(self, a, env, pending):  # must parse as a netlist
        from ..engines.spice import Netlist  # parser
        text = str(a.get("netlist", ""))  # text
        if not text.strip():  # empty
            return ["The netlist is empty"]  # problem
        try:  # parse
            net = Netlist(text)  # parse it
            if not net.elements():  # no parts
                return ["The netlist has no elements"]  # problem
        except Exception as exc:  # parse error
            return [f"Netlist does not parse: {exc}"]  # problem
        if env.ctx is None:  # no app context in this environment
            return ["The circuit simulation workspace is not available here"]  # problem
        return []  # fine

    def command(self, a, env, workspace):  # do/undo pair
        sess = env.circuit()  # shared session
        saved: dict[str, str] = {}  # old netlist

        def do() -> None:  # set the new netlist
            saved["old"] = sess.netlist  # remember
            sess.netlist = a["netlist"]  # set
            sess.changed.emit()  # tell instruments

        def undo() -> None:  # restore
            sess.netlist = saved["old"]  # put back
            sess.changed.emit()  # tell instruments

        return Command(self.describe(a), _refreshing(env, self.refresh, do), _refreshing(env, self.refresh, undo), workspace)  # change


class PlcProjectOp(OpKind):  # replace the PLC project (tags, blocks, tasks) after a successful compile check
    name, marker = "plc_project", CHANGED  # id, marker

    def describe(self, a):  # e.g. "~ PLC: add block Conveyor, 3 tags"
        return f"{self.marker} PLC: {a.get('summary', 'update program')}"  # line

    def detail(self, a, env):  # diff of the readable program text
        from ..engines.plc_project import PlcProject  # PLC project
        old = env.plc_session().plc  # current project
        new = PlcProject.from_dict(a["project"])  # proposed project
        return _diff(_plc_text(old), _plc_text(new), "PLC program")  # diff

    def validate(self, a, env, pending):  # must compile (problems the project already had do not block)
        from ..engines.plc_project import PlcProject  # PLC project
        try:  # build and compile
            new = plc_problems(PlcProject.from_dict(a["project"]))  # proposed project
        except Exception as exc:  # bad data
            return [f"PLC data is not valid: {exc}"]  # problem
        old = set(plc_problems(env.plc_session().plc))  # problems before
        return [p for p in new if p not in old]  # only new problems block Apply

    def command(self, a, env, workspace):  # do/undo pair through the shared PLC session
        from ..engines.plc_project import PLC_FILE, PlcProject  # PLC project and file
        sess = env.plc_session()  # shared session (PLC, factory, links workspaces listen to it)
        saved: dict[str, Any] = {}  # old project

        def put(data: dict) -> None:  # write a project and reload the session
            sess.save()  # keep unsaved scene edits
            PlcProject.from_dict(data).save(env.path(PLC_FILE))  # write the PLC file
            env.model.files["plc_project"] = PLC_FILE  # register
            sess.reload()  # every PLC view refreshes

        def do() -> None:  # apply
            saved["old"] = sess.plc.to_dict()  # remember
            put(a["project"])  # new project

        return Command(self.describe(a), do, lambda: put(saved["old"]), workspace)  # change


def plc_problems(plc: Any) -> list[str]:  # compile problems as text
    res = plc.compile()  # check everything
    return [] if res.ok else [f"PLC {p.pou or 'tags'} line {p.line}: {p.message}" for p in res.problems]  # list


def _plc_text(plc: Any) -> str:  # readable text of a PLC project for diffs
    lines = [f"// {t.name} : {t.type} {('AT ' + t.address) if t.address else ''} // {t.comment}".rstrip(" /") for t in plc.tags]  # tag table
    for p in plc.pous:  # each block
        lines += ["", f"{p.kind} {p.name} ({p.language})", p.declarations.strip()]  # header and declarations
        lines += [p.body if isinstance(p.body, str) else json.dumps(p.body, indent=1)]  # body text or graphic data
    lines += ["", *[f"TASK {t.name} every {t.interval_ms} ms: {', '.join(t.programs)}" for t in plc.tasks]]  # tasks
    return "\n".join(lines)  # text


class AnalysisStudies(OpKind):  # replace the list of analysis studies
    name, marker, refresh = "analysis_studies", CHANGED, ("analysis",)  # id, marker, pages
    FILE = "analysis/studies.json"  # where the Analysis workspace keeps them

    def describe(self, a):  # e.g. "+ Analysis: add study Bracket load"
        return f"{self.marker} Analysis: {a.get('summary', 'update studies')}"  # line

    def detail(self, a, env):  # diff of the study JSON
        old = env.read_text(self.FILE) if env.path(self.FILE).exists() else ""  # current
        return _diff(old, json.dumps(a["studies"], indent=2), self.FILE)  # diff

    def validate(self, a, env, pending):  # every study must load
        from ..engines.studies import Study  # record
        try:  # rebuild each one
            [Study.from_dict(d) for d in a.get("studies", [])]  # parse
        except Exception as exc:  # bad data
            return [f"Study data is not valid: {exc}"]  # problem
        return []  # fine

    def command(self, a, env, workspace):  # do/undo restoring the file
        return _file_swap(self, env, self.FILE, json.dumps(a["studies"], indent=2), workspace, a)  # change


class CadParams(OpKind):  # change the parametric chassis (the CAD workspace's feature parameters)
    name, marker, refresh = "cad_params", CHANGED, ("cad",)  # id, marker, pages
    FILE = "cad/chassis_params.json"  # where the CAD workspace keeps them

    def describe(self, a):  # e.g. "~ CAD: hole_d 3.2 -> 3.4"
        return f"{self.marker} CAD: {a.get('summary', 'update chassis parameters')}"  # line

    def detail(self, a, env):  # parameter table
        return "\n".join(f"{k} = {v}" for k, v in a["params"].items())  # lines

    def validate(self, a, env, pending):  # geometric sanity checks
        from ..engines.cad import ChassisParams  # parameter record
        try:  # build the record
            p = ChassisParams(**a["params"])  # parse
        except TypeError as exc:  # unknown key
            return [f"Unknown chassis parameter: {exc}"]  # problem
        return chassis_problems(p)  # geometry checks

    def command(self, a, env, workspace):  # do/undo restoring the file
        return _file_swap(self, env, self.FILE, json.dumps(a["params"], indent=2), workspace, a)  # change


def chassis_problems(p: Any) -> list[str]:  # checks that keep the plate buildable
    from ..engines.cad import DENSITIES, HOLE_TYPES  # materials and hole styles the CAD engine knows
    problems = []  # collected
    if p.material not in DENSITIES:  # unknown material
        problems.append(f"Material must be one of {', '.join(DENSITIES)}")  # problem
    for k in ("length", "width", "thickness", "wheel_cut_length", "wheel_cut_depth", "hole_d", "board_hole_pitch_x", "board_hole_pitch_y"):  # sizes
        if float(getattr(p, k)) <= 0:  # not positive
            problems.append(f"{k} must be above 0 mm")  # problem
    if p.wheel_cut_depth * 2 >= p.width:  # notches meet in the middle
        problems.append("Wheel notches are deeper than half the plate width")  # problem
    if abs(p.axle_x) + p.wheel_cut_length / 2 >= p.length / 2:  # notch runs off the end
        problems.append("Wheel notch runs past the end of the plate")  # problem
    if p.board_hole_pitch_x + p.hole_d >= p.length or p.board_hole_pitch_y + p.hole_d >= p.width - 2 * p.wheel_cut_depth:  # holes off the plate or into the notches
        problems.append("Board holes do not fit on the plate between the wheel notches")  # problem
    fillet, chamfer = float(getattr(p, "corner_fillet", 0)), float(getattr(p, "hole_chamfer", 0))  # optional features
    if fillet < 0 or chamfer < 0:  # negative size
        problems.append("corner_fillet and hole_chamfer cannot be negative")  # problem
    if fillet >= min(p.length, p.width) / 2:  # corner radius eats the plate
        problems.append("Corner fillet is larger than half the plate")  # problem
    elif fillet and abs(p.axle_x) + p.wheel_cut_length / 2 + fillet > p.length / 2:  # rounded corner would meet the wheel notch
        problems.append("Corner fillet runs into the wheel notch")  # problem
    kind = getattr(p, "hole_type", "plain")  # Hole tool style
    if kind not in HOLE_TYPES:  # unknown style
        problems.append(f"hole_type must be one of {', '.join(HOLE_TYPES)}")  # problem
    half_gap = min(p.board_hole_pitch_x, p.board_hole_pitch_y) / 2  # a recess must stay clear of the next hole
    if kind == "counterbore" and (p.cbore_d <= p.hole_d or p.cbore_depth <= 0 or p.cbore_depth >= p.thickness or p.cbore_d / 2 >= half_gap):  # recess does not make sense
        problems.append("Counterbore must be wider than the hole, shallower than the plate and clear of the next hole")  # problem
    if kind == "countersink" and (p.csink_d <= p.hole_d or (p.csink_d - p.hole_d) / 2 >= p.thickness or p.csink_d / 2 >= half_gap):  # cone does not make sense
        problems.append("Countersink must be wider than the hole, no deeper than the plate and clear of the next hole")  # problem
    if chamfer >= p.thickness or p.hole_d / 2 + chamfer >= half_gap:  # chamfer deeper than plate or holes merge
        problems.append("Hole chamfer is larger than the plate thickness or reaches the next hole")  # problem
    return problems  # list


def _file_swap(kind: OpKind, env: AssistantEnv, rel: str, text: str, workspace: str, a: dict) -> Command:  # replace a workspace file, undo restores it
    path = env.path(rel)  # full path
    saved: dict[str, Any] = {}  # old bytes

    def do() -> None:  # write
        saved["old"] = path.read_bytes() if path.exists() else None  # remember
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(text, encoding="utf-8")  # new text
        env.model.changed.emit("file", rel)  # tell listeners

    def undo() -> None:  # restore
        if saved.get("old") is None:  # file was new
            path.unlink(missing_ok=True)  # remove
        else:  # existed
            path.write_bytes(saved["old"])  # old bytes
        env.model.changed.emit("file", rel)  # tell listeners

    return Command(kind.describe(a), _refreshing(env, kind.refresh, do), _refreshing(env, kind.refresh, undo), workspace)  # change


class BuildPart(OpKind):  # run the Part builder for a part number (symbol, footprint, 3D, SPICE stub, driver)
    name, marker, refresh = "build_part", ADDED, ("parts",)  # id, marker, pages

    def describe(self, a):  # e.g. "+ Build part TMP117 (symbol, footprint, 3D, SPICE, driver)"
        return f"{self.marker} Build part {a.get('part_number')} (symbol, footprint, 3D, SPICE stub, driver)"  # line

    def detail(self, a, env):  # values and what still needs checking
        from ..engines import part_builder as pb  # Part builder engine
        spec = _spec_with_values(pb.from_part_number(a["part_number"]), a.get("values", {}))  # decoded spec
        rows = [f"{k}: {v.value}  [{v.confidence}, {v.source}]" for k, v in spec.values.items()]  # values with sources
        flagged = spec.flagged()  # unconfirmed values
        rows.append("Needs your check in Part builder: " + (", ".join(flagged) if flagged else "nothing"))  # honest note
        return "\n".join(rows)  # text

    def validate(self, a, env, pending):  # part number and folder
        pn = str(a.get("part_number", "")).strip()  # part number
        if not pn:  # missing
            return ["A part number is needed"]  # problem
        if env.path(_part_folder(pn)).exists():  # already built
            return [f"{_part_folder(pn)} already exists; open it in Part builder instead"]  # problem
        return []  # fine

    def command(self, a, env, workspace):  # do/undo pair
        from ..engines import part_builder as pb  # Part builder engine
        folder = env.path(_part_folder(a["part_number"]))  # target folder

        def do() -> None:  # build every output
            spec = _spec_with_values(pb.from_part_number(a["part_number"]), a.get("values", {}))  # decoded spec plus values the assistant read
            pb.build_all(spec, folder)  # write files
            env.model.changed.emit("file", _part_folder(a["part_number"]))  # tell listeners

        def undo() -> None:  # remove what was built
            shutil.rmtree(folder, ignore_errors=True)  # the folder did not exist before (checked in validate)
            env.model.changed.emit("file", _part_folder(a["part_number"]))  # tell listeners

        return Command(self.describe(a), _refreshing(env, self.refresh, do), _refreshing(env, self.refresh, undo), workspace)  # change


def _part_folder(pn: str) -> str:  # parts/<PN> with a file-safe name
    safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in pn.strip())  # file-safe
    return f"parts/{safe}"  # project-relative folder


def _spec_with_values(spec: Any, values: dict[str, str]) -> Any:  # add values the assistant proposes, always low confidence
    for k, v in (values or {}).items():  # each value
        if k not in spec.values or spec.values[k].confidence == "low":  # do not override better sources
            spec.put(k, str(v), "low", "AI assistant (check against the datasheet)")  # flagged for the user
    return spec  # same spec


for _kind in (AddPart(), RemovePart(), SetPartFields(), AddSignal(), RenameSignal(), AssignPin(), Finding(),  # model ops
              WriteFile(), SimNetlist(), PlcProjectOp(), AnalysisStudies(), CadParams(), BuildPart()):  # workspace ops
    register_op(_kind)  # put each into the registry


def model_snapshot(env: AssistantEnv) -> dict[str, Any]:  # compact model data for tools (no runs or robot meshes)
    m = env.model  # short name
    parts = {p.id: p for p in m.parts.values()}  # by id
    sigs = {s.id: s for s in m.signals.values()}  # by id
    return {  # JSON-ready
        "name": m.name, "brief": m.brief,  # project
        "parts": [{"designator": p.designator, "value": p.value, "footprint": p.footprint, **{k: v for k, v in p.props.items() if isinstance(v, (str, int, float, bool))}} for p in m.parts.values()],  # parts
        "signals": [{k: v for k, v in asdict(s).items() if k != "id"} for s in m.signals.values()],  # signals without internal ids
        "pins": [{"signal": sigs[p.signal_id].name if p.signal_id in sigs else p.signal_id, "designator": parts[p.part_id].designator if p.part_id in parts else p.part_id, "pin": p.pin, "function": p.function} for p in m.pins],  # pin map
        "links": [asdict(l) for l in m.links.values()],  # workspace links
        "files": dict(m.files),  # engine files
        "robot_links": list(m.robot_links), "robot_joints": list(m.robot_joints),  # robot names
        "runs": [{"workspace": r.workspace, "engine": r.engine, "summary": r.summary} for r in list(m.runs.values())[-10:]],  # last runs
    }  # end
