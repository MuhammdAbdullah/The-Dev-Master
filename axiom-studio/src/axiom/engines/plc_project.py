"""PLC project: tag table, program blocks in any IEC 61131-3 language, tasks, compile and PLCopen XML.

Saved as plc/plc.axiom.json inside the Axiom project folder. PLCopen XML (TC6 v2.01) export is the
exchange format for OpenPLC Editor, Beremiz and (where the vendor tool accepts it) TIA Portal or
CODESYS. Limits: LD, FBD and SFC are exported as their Structured Text translation plus Axiom's own
data, so a vendor tool sees ST, not graphics.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import json  # saving the project
import os  # atomic save
import re  # address checks
import xml.etree.ElementTree as ET  # PLCopen XML
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # file paths
from typing import Any  # generic values

from . import iec_st  # Structured Text engine
from .iec_langs import Hidden, fbd_to_st, il_to_st, ladder_to_st, sfc_to_st  # language translators

PLC_FILE = "plc/plc.axiom.json"  # where the PLC project lives in the Axiom project folder
ADDRESS_RE = re.compile(r"^%([IQM])([XBWDL]?)(\d+)(?:\.(\d+))?$")  # %IX0.0, %QW3, %MD10


@dataclass  # one row of the tag table
class Tag:  # global PLC variable
    name: str  # tag name, for example Start_PB
    type: str = "BOOL"  # IEC type
    address: str = ""  # direct address such as %IX0.0 (empty for memory tags)
    comment: str = ""  # description
    initial: str = ""  # initial value as ST text
    signal: str = ""  # linked System Model signal name (shared object)
    retain: bool = False  # keep value across stop/start


@dataclass  # one program block
class PouSource:  # PROGRAM, FUNCTION_BLOCK or FUNCTION in one language
    name: str  # block name
    kind: str = "PROGRAM"  # PROGRAM, FUNCTION_BLOCK, FUNCTION
    language: str = "ST"  # LD, ST, FBD, SFC, IL
    declarations: str = ""  # ST VAR blocks (local variables)
    body: Any = ""  # text for ST/IL, list of rungs/networks for LD/FBD, dict for SFC
    return_type: str = ""  # FUNCTION result type
    comment: str = ""  # block description


@dataclass  # one cyclic task
class Task:  # runs programs every interval
    name: str = "MainTask"  # task name
    interval_ms: int = 10  # cycle time
    priority: int = 1  # lower runs first
    programs: list[str] = field(default_factory=lambda: ["Main"])  # programs it runs, in order


@dataclass  # compile problem
class Problem:  # one error or warning
    pou: str  # block name ("" for tags)
    line: int  # line in the block (0 if unknown)
    message: str  # text
    severity: str = "Error"  # Error or Warning


@dataclass  # compile output
class CompileResult:  # what compile() returns
    ok: bool  # no errors
    st_text: str  # full Structured Text that runs
    unit: iec_st.SourceUnit | None  # parsed program
    problems: list[Problem]  # errors and warnings
    addresses: dict[str, tuple[str, str]]  # variable path -> (address, type) for the process image


def check_address(addr: str) -> str:  # validate and normalise a direct address
    a = addr.strip().upper()  # normalise
    if not a:  # empty is fine (memory tag)
        return ""  # no address
    m = ADDRESS_RE.match(a)  # parse
    if not m:  # bad text
        raise ValueError(f"{addr} is not a direct address like %IX0.0 or %QW1")  # report
    area, size, major, minor = m.groups()  # parts
    if (size in ("", "X")) and minor is None:  # bit address without bit number
        raise ValueError(f"{addr}: bit addresses need a bit number, for example %IX0.0")  # report
    if size not in ("", "X") and minor is not None:  # word with bit number
        raise ValueError(f"{addr}: only bit addresses (X) have a bit number")  # report
    if minor is not None and int(minor) > 7:  # bit 8 or more
        raise ValueError(f"{addr}: bit number must be 0 to 7")  # report
    return f"%{area}{size or 'X'}{major}" + (f".{minor}" if minor is not None else "")  # normal form


class PlcProject:  # everything the PLC workspace edits
    """Tag table, program blocks and tasks, with compile and exchange formats."""  # class purpose

    def __init__(self, name: str = "PLC_1") -> None:  # empty project
        self.name = name  # device name in the project tree
        self.target = "sim"  # chosen target id (see plc_runtime.TARGETS)
        self.tags: list[Tag] = []  # tag table
        self.pous: list[PouSource] = []  # program blocks
        self.tasks: list[Task] = [Task()]  # one main task by default

    # ---- lookup -----------------------------------------------------------
    def tag(self, name: str) -> Tag | None:  # find a tag by name (case-insensitive like IEC)
        for t in self.tags:  # each tag
            if t.name.upper() == name.upper():  # same name
                return t  # found
        return None  # missing

    def pou(self, name: str) -> PouSource | None:  # find a block by name
        for p in self.pous:  # each block
            if p.name.upper() == name.upper():  # same name
                return p  # found
        return None  # missing

    def add_tag(self, tag: Tag) -> Tag:  # add a tag, refusing duplicates and bad addresses
        if self.tag(tag.name):  # duplicate
            raise ValueError(f"A tag called {tag.name} already exists")  # refuse
        tag.address = check_address(tag.address)  # validate the address
        if tag.address and any(t.address == tag.address for t in self.tags):  # address in use
            raise ValueError(f"{tag.address} is already used by another tag")  # refuse
        self.tags.append(tag)  # store
        return tag  # give it back

    def rename_tag(self, old: str, new: str) -> int:  # rename a tag and every use in the code (F2 in the familiar layout)
        t = self.tag(old)  # find it
        if t is None:  # missing
            raise KeyError(old)  # report
        if self.tag(new) and new.upper() != old.upper():  # clash
            raise ValueError(f"A tag called {new} already exists")  # refuse
        pattern = re.compile(rf"\b{re.escape(old)}\b", re.I)  # whole-word, any case
        count = 0  # uses replaced
        for p in self.pous:  # each block
            new_body, n = _replace_in(p.body, pattern, new)  # replace in the body
            p.body = new_body  # store
            count += n  # count uses
        for task in self.tasks:  # nothing to do for tasks
            pass  # tasks name programs, not tags
        t.name = new  # rename the tag itself
        return count  # how many uses were changed

    # ---- compile ----------------------------------------------------------
    def global_block(self) -> str:  # VAR_GLOBAL block from the tag table
        if not self.tags:  # no tags
            return ""  # nothing
        lines = ["VAR_GLOBAL"]  # open
        for t in self.tags:  # each tag
            at = f" AT {t.address}" if t.address else ""  # address part
            init = f" := {t.initial}" if t.initial else ""  # initial value
            note = f" (* {t.comment} *)" if t.comment else ""  # comment
            lines.append(f"  {t.name}{at} : {t.type}{init};{note}")  # declaration
        lines.append("END_VAR")  # close
        return "\n".join(lines) + "\n"  # block text

    def pou_text(self, p: PouSource, declared: set[str], user_fbs: set[str]) -> tuple[str, int]:  # one POU as ST text and its body offset
        hidden = Hidden()  # helper variables
        hidden.names |= declared  # never re-declare user or global names
        lang = p.language.upper()  # language
        if lang == "ST":  # already ST
            body = p.body if isinstance(p.body, str) else ""  # text
        elif lang == "IL":  # instruction list
            body = il_to_st(p.name, p.body or "", hidden)  # translate
        elif lang == "LD":  # ladder
            body = ladder_to_st(p.name, p.body or [], hidden)  # translate
        elif lang == "FBD":  # function block diagram
            body = fbd_to_st(p.name, p.body or [], hidden, user_fbs)  # translate
        elif lang == "SFC":  # sequential function chart
            body = sfc_to_st(p.name, p.body or {}, hidden)  # translate
        else:  # unknown
            raise iec_st.StError(f"{p.name}: unknown language {p.language}")  # report
        head = f"{p.kind} {p.name}" + (f" : {p.return_type}" if p.kind == "FUNCTION" else "")  # header line
        decl = p.declarations.strip()  # user declarations
        hidden_block = hidden.var_block()  # generated helpers
        pre = head + "\n" + (decl + "\n" if decl else "") + hidden_block  # everything before the body
        return pre + body.rstrip() + f"\nEND_{p.kind}\n", pre.count("\n")  # text and body line offset

    def compile(self) -> CompileResult:  # check and translate the whole project
        problems: list[Problem] = []  # findings
        for t in self.tags:  # tag checks
            try:  # address check
                check_address(t.address)  # valid?
            except ValueError as err:  # bad address
                problems.append(Problem("", 0, f"Tag {t.name}: {err}"))  # report
        unit = iec_st.SourceUnit()  # parsed result
        texts: list[str] = []  # ST text pieces
        gblock = self.global_block()  # globals
        if gblock:  # has tags
            try:  # parse globals
                iec_st.parse(gblock, unit)  # add to the unit
            except iec_st.StError as err:  # bad tag type or initial value
                problems.append(Problem("", 0, f"Tag table: {err.message}"))  # report
            texts.append(gblock)  # keep the text
        declared = {t.name.upper() for t in self.tags}  # global names
        user_fbs = {p.name.upper() for p in self.pous if p.kind == "FUNCTION_BLOCK"}  # FB types
        for p in self.pous:  # each block
            try:  # translate and parse
                names = _declared_names(p)  # its own variable names
                text, offset = self.pou_text(p, declared | names, user_fbs)  # ST text
                texts.append(text)  # keep it
                try:  # parse
                    iec_st.parse(text, unit)  # add to the unit
                except iec_st.StError as err:  # syntax error
                    line = err.line - offset if p.language.upper() == "ST" and err.line > offset else (err.line if p.language.upper() == "ST" else 0)  # body line for ST
                    problems.append(Problem(p.name, max(line, 0), err.message))  # report
            except iec_st.StError as err:  # translation error
                problems.append(Problem(p.name, err.line, err.message))  # report
        st_text = "\n".join(texts)  # full program
        if not problems:  # semantic checks only on a clean parse
            try:  # types exist
                iec_st.Interpreter(unit)  # builds globals and checks types
            except iec_st.StError as err:  # unknown type
                problems.append(Problem("", err.line, err.message))  # report
            for task in self.tasks:  # task checks
                for prog in task.programs:  # each program
                    pou = unit.pous.get(prog.upper())  # find it
                    if pou is None or pou.kind != "PROGRAM":  # missing or wrong kind
                        problems.append(Problem("", 0, f"Task {task.name} runs {prog}, which is not a PROGRAM"))  # report
            if not any(task.programs for task in self.tasks):  # nothing to run
                problems.append(Problem("", 0, "No task runs a program", "Warning"))  # warn
        addresses = {}  # variable -> address
        for d in unit.globals:  # globals with addresses
            if d.address:  # bound
                addresses[d.display] = (d.address, d.type.name)  # record
        for pou in unit.pous.values():  # locals with addresses
            if pou.kind == "PROGRAM":  # only program variables are bound
                for d in pou.vars:  # each variable
                    if d.address:  # bound
                        addresses[f"{pou.display}.{d.display}"] = (d.address, d.type.name)  # record
        seen: dict[str, str] = {}  # address -> first user
        for var, (addr, _) in addresses.items():  # duplicate check
            if addr in seen:  # used twice
                problems.append(Problem("", 0, f"{addr} is used by both {seen[addr]} and {var}", "Warning"))  # warn
            seen[addr] = var  # remember
        ok = not any(p.severity == "Error" for p in problems)  # errors?
        return CompileResult(ok, st_text, unit if ok else None, problems, addresses)  # result

    def iec_text(self) -> str:  # full IEC 61131-3 text for MatIEC (IL kept as IL) with a CONFIGURATION
        declared = {t.name.upper() for t in self.tags}  # global names
        user_fbs = {p.name.upper() for p in self.pous if p.kind == "FUNCTION_BLOCK"}  # FB types
        parts: list[str] = []  # text pieces
        for p in self.pous:  # each block
            if p.language.upper() == "IL":  # MatIEC compiles IL directly
                head = f"{p.kind} {p.name}" + (f" : {p.return_type}" if p.kind == "FUNCTION" else "")  # header
                parts.append(f"{head}\n{p.declarations.strip()}\n{_external_block(self)}{p.body.rstrip()}\nEND_{p.kind}\n")  # native IL
            else:  # translated ST
                text, _ = self.pou_text(p, declared | _declared_names(p), user_fbs)  # ST text
                if p.kind == "PROGRAM":  # programs reach globals through VAR_EXTERNAL in strict IEC
                    first_nl = text.index("\n") + 1  # after the header line
                    text = text[:first_nl] + _external_block(self) + text[first_nl:]  # insert externals
                parts.append(text.replace("__ANY", "INT"))  # strict type for any helper
        cfg = ["CONFIGURATION Config0", "  RESOURCE Res0 ON PLC"]  # configuration header
        if self.tags:  # globals live in the resource
            cfg.append("    " + self.global_block().strip().replace("\n", "\n    "))  # global block
        for task in self.tasks:  # tasks
            cfg.append(f"    TASK {task.name}(INTERVAL := T#{task.interval_ms}ms, PRIORITY := {task.priority});")  # task line
            for prog in task.programs:  # program instances
                cfg.append(f"    PROGRAM {prog}_inst WITH {task.name} : {prog};")  # instance
        cfg += ["  END_RESOURCE", "END_CONFIGURATION"]  # close
        return "\n".join(parts) + "\n" + "\n".join(cfg) + "\n"  # full text

    # ---- save and load ----------------------------------------------------
    def to_dict(self) -> dict:  # JSON-ready data
        return {"format": "axiom-plc", "version": 1, "name": self.name, "target": self.target,  # header
                "tags": [asdict(t) for t in self.tags], "pous": [asdict(p) for p in self.pous],  # tags and blocks
                "tasks": [asdict(t) for t in self.tasks]}  # tasks

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict) -> "PlcProject":  # rebuild from JSON
        p = cls(data.get("name", "PLC_1"))  # new project
        p.target = data.get("target", "sim")  # target
        p.tags = [Tag(**t) for t in data.get("tags", [])]  # tags
        p.pous = [PouSource(**x) for x in data.get("pous", [])]  # blocks
        p.tasks = [Task(**t) for t in data.get("tasks", [])] or [Task()]  # tasks
        return p  # finished

    def save(self, path: Path) -> Path:  # write JSON safely
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        tmp = path.with_suffix(".tmp")  # temporary file
        tmp.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")  # write first
        os.replace(tmp, path)  # swap in one step
        return path  # where it went

    @classmethod  # alternative constructor
    def load(cls, path: Path) -> "PlcProject":  # read JSON
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))  # parse and build

    # ---- PLCopen XML ------------------------------------------------------
    def export_plcopen(self) -> str:  # TC6 XML v2.01 text
        return export_plcopen(self)  # module function


def _external_block(project: PlcProject) -> str:  # VAR_EXTERNAL listing every tag (strict IEC for MatIEC)
    if not project.tags:  # no globals
        return ""  # nothing
    return "VAR_EXTERNAL\n" + "".join(f"  {t.name} : {t.type};\n" for t in project.tags) + "END_VAR\n"  # block


def _declared_names(p: PouSource) -> set[str]:  # variable names declared in a block
    if not p.declarations.strip():  # nothing declared
        return set()  # empty
    try:  # parse just the declarations
        unit = iec_st.parse(f"FUNCTION_BLOCK X__\n{p.declarations}\nEND_FUNCTION_BLOCK\n")  # wrapper
    except iec_st.StError as err:  # bad declarations
        raise iec_st.StError(f"declarations: {err.message}") from None  # report
    return {d.name for d in unit.pous["X__"].vars}  # names


def _replace_in(body: Any, pattern: re.Pattern, new: str) -> tuple[Any, int]:  # rename inside any body shape
    if isinstance(body, str):  # text body
        return pattern.subn(new, body)  # replace
    if isinstance(body, list):  # list body
        total = 0  # count
        out = []  # new list
        for x in body:  # each item
            y, n = _replace_in(x, pattern, new)  # replace inside
            out.append(y)  # keep
            total += n  # count
        return out, total  # result
    if isinstance(body, dict):  # dict body
        total = 0  # count
        out = {}  # new dict
        for k, x in body.items():  # each value
            if k in ("t", "fb", "q", "id", "type", "outpin", "name") and isinstance(x, str):  # structural keys keep their values
                out[k] = x  # unchanged
                continue  # next
            y, n = _replace_in(x, pattern, new)  # replace inside
            out[k] = y  # keep
            total += n  # count
        return out, total  # result
    return body, 0  # numbers and others unchanged


# ======================================================================
# PLCopen XML (TC6 v2.01)
# ======================================================================

NS = "http://www.plcopen.org/xml/tc6_0201"  # PLCopen namespace
XHTML = "http://www.w3.org/1999/xhtml"  # text body namespace
AXIOM_DATA = "https://axiom-studio.local/plc-body"  # our addData name for graphical bodies


def _type_el(parent: ET.Element, tref: iec_st.TypeRef) -> None:  # write a <type> child
    t = ET.SubElement(parent, "type")  # type element
    _type_inner(t, tref)  # fill it


def _type_inner(t: ET.Element, tref: iec_st.TypeRef) -> None:  # elementary, derived or array type
    if tref.name == "ARRAY":  # array
        arr = ET.SubElement(t, "array")  # array element
        ET.SubElement(arr, "dimension", lower=str(tref.lo), upper=str(tref.hi))  # bounds
        base = ET.SubElement(arr, "baseType")  # element type
        _type_inner(base, tref.elem)  # recurse
    elif tref.name in iec_st.ELEMENTARY and tref.name != "__ANY":  # elementary type
        ET.SubElement(t, "string" if tref.name == "STRING" else tref.name)  # <BOOL/>
    elif tref.name == "__ANY":  # helper type
        ET.SubElement(t, "INT")  # strict tools need a real type
    else:  # FB or user type
        ET.SubElement(t, "derived", name=tref.name)  # reference by name


def _vars_el(parent: ET.Element, tag: str, decls: list[iec_st.VarDecl]) -> None:  # one variable list
    if not decls:  # nothing to write
        return  # skip
    lst = ET.SubElement(parent, tag)  # localVars, inputVars ...
    if decls[0].constant:  # constant block
        lst.set("constant", "true")  # mark it
    if decls[0].retain:  # retain block
        lst.set("retain", "true")  # mark it
    for d in decls:  # each variable
        v = ET.SubElement(lst, "variable", name=d.display)  # variable
        if d.address:  # direct address
            v.set("address", d.address)  # attribute
        _type_el(v, d.type)  # its type
        if d.init is not None and isinstance(d.init, tuple) and d.init[0] == "lit":  # simple initial value
            iv = ET.SubElement(v, "initialValue")  # initial value
            ET.SubElement(iv, "simpleValue", value=_lit_text(d.init[1]))  # value text


def _lit_text(v: Any) -> str:  # literal as IEC text
    if isinstance(v, bool):  # boolean
        return "TRUE" if v else "FALSE"  # text
    return str(v)  # number or text


_SECTION_TAG = {"VAR": "localVars", "VAR_TEMP": "tempVars", "VAR_INPUT": "inputVars", "VAR_OUTPUT": "outputVars",  # PLCopen list names
                "VAR_IN_OUT": "inOutVars", "VAR_EXTERNAL": "externalVars", "VAR_GLOBAL": "globalVars"}  # more


def export_plcopen(project: PlcProject) -> str:  # build PLCopen XML text
    ET.register_namespace("", NS)  # default namespace
    ET.register_namespace("xhtml", XHTML)  # body namespace
    root = ET.Element(f"{{{NS}}}project")  # root element
    ET.SubElement(root, f"{{{NS}}}fileHeader", companyName="Axiom Studio user", productName="Axiom Studio", productVersion="0.1", creationDateTime="2026-01-01T00:00:00")  # file header
    ch = ET.SubElement(root, f"{{{NS}}}contentHeader", name=project.name)  # content header
    coord = ET.SubElement(ch, f"{{{NS}}}coordinateInfo")  # required by the schema
    for k in ("fbd", "ld", "sfc"):  # each graphical language
        e = ET.SubElement(coord, f"{{{NS}}}{k}")  # language element
        ET.SubElement(e, f"{{{NS}}}scaling", x="1", y="1")  # unit scaling
    types = ET.SubElement(root, f"{{{NS}}}types")  # types section
    ET.SubElement(types, f"{{{NS}}}dataTypes")  # no user data types yet
    pous_el = ET.SubElement(types, f"{{{NS}}}pous")  # program blocks
    declared = {t.name.upper() for t in project.tags}  # global names
    user_fbs = {p.name.upper() for p in project.pous if p.kind == "FUNCTION_BLOCK"}  # FB types
    for p in project.pous:  # each block
        kind = {"PROGRAM": "program", "FUNCTION_BLOCK": "functionBlock", "FUNCTION": "function"}[p.kind]  # PLCopen kind
        pe = ET.SubElement(pous_el, f"{{{NS}}}pou", name=p.name, pouType=kind)  # pou element
        lang = p.language.upper()  # language
        text, _ = project.pou_text(p, declared | _declared_names(p), user_fbs) if lang != "IL" else (None, 0)  # ST translation
        parsed = iec_st.parse(text).pous[p.name.upper()] if text else iec_st.parse(f"{p.kind} {p.name}{' : ' + p.return_type if p.kind == 'FUNCTION' else ''}\n{p.declarations}\nEND_{p.kind}\n").pous[p.name.upper()]  # declarations to write
        iface = ET.SubElement(pe, f"{{{NS}}}interface")  # interface
        if p.kind == "FUNCTION" and parsed.return_type:  # result type
            rt = ET.SubElement(iface, f"{{{NS}}}returnType")  # return type
            _type_inner(rt, parsed.return_type)  # fill
        groups: dict[str, list] = {}  # declarations by section
        for d in parsed.vars:  # each declaration
            groups.setdefault(d.section, []).append(d)  # group
        for section, decls in groups.items():  # each section
            _vars_el(iface, _SECTION_TAG.get(section, "localVars"), decls)  # write it
        body = ET.SubElement(pe, f"{{{NS}}}body")  # body
        if lang == "IL":  # native IL text
            il = ET.SubElement(body, f"{{{NS}}}IL")  # IL element
            ET.SubElement(il, f"{{{XHTML}}}p").text = p.body  # text
        else:  # ST text (original or translated)
            st = ET.SubElement(body, f"{{{NS}}}ST")  # ST element
            st_body = p.body if lang == "ST" else _body_only(text)  # body text
            ET.SubElement(st, f"{{{XHTML}}}p").text = st_body  # text
        if lang in ("LD", "FBD", "SFC"):  # keep Axiom's graphical data for round trips
            add = ET.SubElement(pe, f"{{{NS}}}addData")  # vendor data
            data = ET.SubElement(add, f"{{{NS}}}data", name=AXIOM_DATA, handleUnknown="discard")  # our data
            ET.SubElement(data, "axiomBody", language=lang).text = json.dumps(p.body)  # JSON body
        if p.comment:  # documentation
            doc = ET.SubElement(pe, f"{{{NS}}}documentation")  # doc element
            ET.SubElement(doc, f"{{{XHTML}}}p").text = p.comment  # text
    inst = ET.SubElement(root, f"{{{NS}}}instances")  # instances
    cfgs = ET.SubElement(inst, f"{{{NS}}}configurations")  # configurations
    cfg = ET.SubElement(cfgs, f"{{{NS}}}configuration", name="Config0")  # one configuration
    res = ET.SubElement(cfg, f"{{{NS}}}resource", name="Res0")  # one resource
    for task in project.tasks:  # tasks
        te = ET.SubElement(res, f"{{{NS}}}task", name=task.name, interval=f"T#{task.interval_ms}ms", priority=str(task.priority))  # task
        for prog in task.programs:  # program instances
            ET.SubElement(te, f"{{{NS}}}pouInstance", name=f"{prog}_inst", typeName=prog)  # instance
    if project.tags:  # globals
        gv = ET.SubElement(res, f"{{{NS}}}globalVars")  # global list
        for t in project.tags:  # each tag
            v = ET.SubElement(gv, f"{{{NS}}}variable", name=t.name)  # variable
            if t.address:  # address
                v.set("address", t.address)  # attribute
            tt = ET.SubElement(v, f"{{{NS}}}type")  # type
            ET.SubElement(tt, f"{{{NS}}}{t.type if t.type != 'STRING' else 'string'}")  # elementary type
            if t.initial:  # initial value
                iv = ET.SubElement(v, f"{{{NS}}}initialValue")  # initial
                ET.SubElement(iv, f"{{{NS}}}simpleValue", value=t.initial)  # value
            if t.comment:  # comment
                d = ET.SubElement(v, f"{{{NS}}}documentation")  # doc
                ET.SubElement(d, f"{{{XHTML}}}p").text = t.comment  # text
    _ns_children(root)  # put un-namespaced children into the PLCopen namespace
    ET.indent(root)  # pretty print
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")  # XML text


def _ns_children(el: ET.Element) -> None:  # give PLCopen namespace to plain tags (type, variable ...)
    for child in el:  # each child
        if not child.tag.startswith("{"):  # plain tag
            child.tag = f"{{{NS}}}{child.tag}"  # namespaced
        _ns_children(child)  # recurse


def _body_only(pou_text: str) -> str:  # strip header, VAR blocks and END_xxx from generated POU text
    lines = pou_text.splitlines()  # lines
    out, in_var = [], False  # result and state
    for ln in lines[1:-1]:  # skip header and END line
        s = ln.strip().upper()  # normalised
        if s.startswith("VAR"):  # VAR block start
            in_var = True  # inside
            continue  # skip
        if s.startswith("END_VAR"):  # block end
            in_var = False  # outside
            continue  # skip
        if not in_var:  # body line
            out.append(ln)  # keep
    return "\n".join(out) + "\n"  # body text


def import_plcopen(xml_text: str) -> PlcProject:  # read PLCopen XML (ST and IL bodies, plus Axiom graphical data)
    root = ET.fromstring(xml_text)  # parse
    ns = {"p": NS, "x": XHTML}  # prefixes
    ch = root.find("p:contentHeader", ns)  # header
    project = PlcProject(ch.get("name", "PLC_1") if ch is not None else "PLC_1")  # new project
    project.tasks = []  # tasks come from the file
    for pe in root.iterfind(".//p:pous/p:pou", ns):  # each block
        name = pe.get("name")  # block name
        kind = {"program": "PROGRAM", "functionBlock": "FUNCTION_BLOCK", "function": "FUNCTION"}.get(pe.get("pouType"), "PROGRAM")  # kind
        decl_lines: list[str] = []  # declarations as ST
        rtype = ""  # function result
        iface = pe.find("p:interface", ns)  # interface
        if iface is not None:  # has variables
            rt = iface.find("p:returnType", ns)  # function result
            if rt is not None:  # present
                rtype = _type_text(rt)  # type text
            for lst in iface:  # each list
                section = {v: k for k, v in _SECTION_TAG.items()}.get(lst.tag.split("}")[1])  # VAR section name
                if section is None:  # returnType and others
                    continue  # skip
                if section == "VAR_EXTERNAL":  # globals are reached directly in Axiom
                    continue  # skip
                quals = (" CONSTANT" if lst.get("constant") == "true" else "") + (" RETAIN" if lst.get("retain") == "true" else "")  # qualifiers
                decl_lines.append(section + quals)  # open
                for v in lst.iterfind("p:variable", ns):  # each variable
                    at = f" AT {v.get('address')}" if v.get("address") else ""  # address
                    init = v.find("p:initialValue/p:simpleValue", ns)  # initial value
                    iv = f" := {init.get('value')}" if init is not None else ""  # text
                    decl_lines.append(f"  {v.get('name')}{at} : {_type_text(v.find('p:type', ns))}{iv};")  # declaration
                decl_lines.append("END_VAR")  # close
        lang, body = "ST", ""  # defaults
        axiom = pe.find(f"p:addData/p:data[@name='{AXIOM_DATA}']/p:axiomBody", ns)  # our graphical data
        if axiom is not None:  # written by Axiom
            lang, body = axiom.get("language"), json.loads(axiom.text)  # restore it
        elif pe.find("p:body/p:IL", ns) is not None:  # IL body
            lang, body = "IL", "".join(pe.find("p:body/p:IL", ns).itertext())  # text
        elif pe.find("p:body/p:ST", ns) is not None:  # ST body
            body = "".join(pe.find("p:body/p:ST", ns).itertext())  # text
        else:  # graphical body from another tool
            lang, body = "ST", "(* This block was drawn in another tool; Axiom Studio imports ST and IL only so far. *)\n"  # honest note
        doc = pe.find("p:documentation", ns)  # comment
        project.pous.append(PouSource(name, kind, lang, "\n".join(decl_lines), body, rtype, "".join(doc.itertext()).strip() if doc is not None else ""))  # store
    gen_names = _generated_names(project)  # helper names Axiom adds itself
    for p in project.pous:  # drop helper declarations from imported Axiom files
        if p.language in ("LD", "FBD", "SFC"):  # graphical
            p.declarations = _drop_decls(p.declarations, gen_names.get(p.name, set()))  # clean
    for gv in root.iterfind(".//p:resource/p:globalVars/p:variable", ns):  # global tags
        init = gv.find("p:initialValue/p:simpleValue", ns)  # initial value
        doc = gv.find("p:documentation", ns)  # comment
        project.tags.append(Tag(gv.get("name"), _type_text(gv.find("p:type", ns)), gv.get("address", ""), "".join(doc.itertext()).strip() if doc is not None else "", init.get("value") if init is not None else ""))  # tag
    for te in root.iterfind(".//p:resource/p:task", ns):  # tasks
        iv = te.get("interval", "T#10ms")  # interval text
        project.tasks.append(Task(te.get("name"), max(1, iec_st.parse_time_literal(iv)), int(te.get("priority", "1")), [pi.get("typeName") for pi in te.iterfind("p:pouInstance", ns)]))  # task
    if not project.tasks:  # none in the file
        project.tasks = [Task(programs=[p.name for p in project.pous if p.kind == "PROGRAM"][:1])]  # first program
    return project  # finished


def _type_text(t: ET.Element | None) -> str:  # <type> element as IEC text
    if t is None or len(t) == 0:  # missing
        return "INT"  # fallback
    child = t[0]  # the type
    tag = child.tag.split("}")[-1]  # local name
    if tag == "derived":  # named type
        return child.get("name")  # its name
    if tag == "array":  # array
        dim = child.find(f"{{{NS}}}dimension")  # bounds
        base = child.find(f"{{{NS}}}baseType")  # element type
        return f"ARRAY[{dim.get('lower')}..{dim.get('upper')}] OF {_type_text(base)}"  # text
    return "STRING" if tag == "string" else tag  # elementary


def _generated_names(project: PlcProject) -> dict[str, set[str]]:  # helper names per graphical block
    out = {}  # result
    declared = {t.name.upper() for t in project.tags}  # globals
    user_fbs = {p.name.upper() for p in project.pous if p.kind == "FUNCTION_BLOCK"}  # FB types
    for p in project.pous:  # each block
        if p.language not in ("LD", "FBD", "SFC"):  # only graphical
            continue  # skip
        hidden = Hidden()  # fresh helpers
        hidden.names |= declared  # skip globals
        try:  # translate to collect helper names
            if p.language == "LD":  # ladder
                ladder_to_st(p.name, p.body, hidden)  # translate
            elif p.language == "FBD":  # FBD
                fbd_to_st(p.name, p.body, hidden, user_fbs)  # translate
            else:  # SFC
                sfc_to_st(p.name, p.body, hidden)  # translate
        except iec_st.StError:  # broken body
            pass  # keep what was collected
        out[p.name] = {n.upper() for n, _ in hidden.decls}  # helper names
    return out  # by block


def _drop_decls(decls: str, names: set[str]) -> str:  # remove helper variables from declaration text
    if not names:  # nothing to drop
        return decls  # unchanged
    keep = []  # kept lines
    for ln in decls.splitlines():  # each line
        m = re.match(r"\s*(\w+)\s*(?:AT\s+\S+\s*)?:", ln)  # declaration line
        if m and m.group(1).upper() in names:  # helper
            continue  # drop
        keep.append(ln)  # keep
    text = "\n".join(keep)  # joined
    return re.sub(r"VAR\w*\s*(?:CONSTANT|RETAIN)?\s*\n\s*END_VAR\n?", "", text)  # drop empty blocks
