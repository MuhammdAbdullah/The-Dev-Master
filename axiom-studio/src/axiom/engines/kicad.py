"""KiCad engine adapter: read/write KiCad files, sync them with the System Model, and run kicad-cli checks and exports."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # .kicad_pro is JSON and kicad-cli writes JSON reports
import subprocess  # run kicad-cli
import uuid  # new KiCad UUIDs
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from ..core.model import Part, Signal, new_id  # model records
from ..core.project import Project  # projects
from ..core.undo import Command  # undoable changes
from . import sexpr  # S-expression reader/writer
from .discovery import find_engine  # locate kicad-cli

SCH_VERSION = 20231120  # schematic file format version written by KiCad 8 (KiCad 9 reads it)
PCB_VERSION = 20240108  # board file format version written by KiCad 8 (KiCad 9 reads it)


@dataclass  # plain record
class SchSymbol:  # one placed symbol in a schematic
    uuid: str  # KiCad UUID of the placed symbol
    lib_id: str  # library:symbol, for example Device:R
    reference: str  # R1
    value: str  # 10k
    footprint: str  # Resistor_SMD:R_0603_1608Metric
    at: tuple[float, float]  # position in mm
    power: bool = False  # power symbols (#PWR) are not real parts


@dataclass  # plain record
class SchematicInfo:  # what Axiom needs from one .kicad_sch
    path: Path  # file path
    symbols: list[SchSymbol] = field(default_factory=list)  # placed symbols
    labels: list[tuple[str, str]] = field(default_factory=list)  # (kind, text): label, global_label, hierarchical_label
    wires: int = 0  # number of wire segments
    sheets: list[str] = field(default_factory=list)  # sub-sheet file names


@dataclass  # plain record
class PcbFootprint:  # one footprint on the board
    reference: str  # U1
    value: str  # STM32F411CEU6
    lib_id: str  # library:footprint
    at: tuple[float, float, float]  # x, y in mm and rotation in degrees
    layer: str  # F.Cu or B.Cu


@dataclass  # plain record
class PcbInfo:  # what Axiom needs from one .kicad_pcb
    path: Path  # file path
    footprints: list[PcbFootprint] = field(default_factory=list)  # placed footprints
    nets: list[str] = field(default_factory=list)  # net names
    outline_mm: tuple[float, float, float, float] | None = None  # board outline bounding box xmin, ymin, xmax, ymax
    copper_layers: int = 2  # number of copper layers
    thickness_mm: float = 1.6  # board thickness


# ---- reading ------------------------------------------------------------------
def read_schematic(path: Path) -> SchematicInfo:  # parse a .kicad_sch file
    path = Path(path)  # accept strings
    tree = sexpr.parse(path.read_text(encoding="utf-8"))  # parse the file
    if sexpr.head(tree) != "kicad_sch":  # wrong file type
        raise ValueError(f"{path.name} is not a KiCad schematic")  # clear error
    info = SchematicInfo(path)  # result
    for sym in sexpr.find_all(tree, "symbol"):  # placed symbols (lib_symbols are inside another list)
        at = sexpr.find(sym, "at") or [None, 0, 0]  # position
        ref = sexpr.prop(sym, "Reference")  # reference designator
        info.symbols.append(SchSymbol(  # one symbol
            uuid=str(sexpr.value(sym, "uuid", "")),  # its UUID
            lib_id=str(sexpr.value(sym, "lib_id", "")),  # library id
            reference=ref,  # reference
            value=sexpr.prop(sym, "Value"),  # value
            footprint=sexpr.prop(sym, "Footprint"),  # footprint
            at=(float(at[1]), float(at[2])),  # position
            power=ref.startswith("#") or str(sexpr.value(sym, "lib_id", "")).startswith("power:"),  # power symbol
        ))  # end symbol
    for kind in ("label", "global_label", "hierarchical_label"):  # net labels
        for lab in sexpr.find_all(tree, kind):  # each label
            info.labels.append((kind, str(lab[1])))  # kind and text
    info.wires = len(sexpr.find_all(tree, "wire"))  # wire count
    for sheet in sexpr.find_all(tree, "sheet"):  # hierarchical sheets
        info.sheets.append(sexpr.prop(sheet, "Sheetfile") or sexpr.prop(sheet, "Sheet file"))  # file name (KiCad 8 / 6 spelling)
    return info  # finished


def read_pcb(path: Path) -> PcbInfo:  # parse a .kicad_pcb file
    path = Path(path)  # accept strings
    tree = sexpr.parse(path.read_text(encoding="utf-8"))  # parse the file
    if sexpr.head(tree) != "kicad_pcb":  # wrong file type
        raise ValueError(f"{path.name} is not a KiCad board")  # clear error
    info = PcbInfo(path)  # result
    general = sexpr.find(tree, "general")  # general section
    if general is not None:  # present
        info.thickness_mm = float(sexpr.value(general, "thickness", 1.6))  # board thickness
    layers = sexpr.find(tree, "layers")  # layer table
    if layers is not None:  # present
        info.copper_layers = sum(1 for l in layers if isinstance(l, list) and len(l) > 2 and str(l[2]) in ("signal", "power", "mixed", "jumper"))  # copper layers
    for net in sexpr.find_all(tree, "net"):  # net table (net 0 "")
        if len(net) > 2 and net[2]:  # skip the unnamed net 0
            info.nets.append(str(net[2]))  # net name
    for fp in sexpr.find_all(tree, "footprint"):  # placed footprints
        at = sexpr.find(fp, "at") or [None, 0, 0]  # position
        info.footprints.append(PcbFootprint(  # one footprint
            reference=sexpr.prop(fp, "Reference") or _fp_text(fp, "reference"),  # KiCad 8 property or KiCad 6/7 fp_text
            value=sexpr.prop(fp, "Value") or _fp_text(fp, "value"),  # value
            lib_id=str(fp[1]) if len(fp) > 1 and isinstance(fp[1], str) else "",  # library id
            at=(float(at[1]), float(at[2]), float(at[3]) if len(at) > 3 and isinstance(at[3], (int, float)) else 0.0),  # x, y, rotation
            layer=str(sexpr.value(fp, "layer", "F.Cu")),  # side
        ))  # end footprint
    xs, ys = [], []  # outline coordinates
    for kind in ("gr_line", "gr_rect", "gr_arc"):  # outline shapes
        for g in sexpr.find_all(tree, kind):  # each shape
            if sexpr.value(g, "layer") != "Edge.Cuts":  # only the board edge
                continue  # skip others
            for key in ("start", "end", "mid"):  # points of the shape
                pt = sexpr.find(g, key)  # point
                if pt:  # present
                    xs.append(float(pt[1]))  # x
                    ys.append(float(pt[2]))  # y
    if xs:  # outline found
        info.outline_mm = (min(xs), min(ys), max(xs), max(ys))  # bounding box
    return info  # finished


def _fp_text(fp: list, kind: str) -> str:  # KiCad 6/7 (fp_text reference "R1" ...)
    for t in sexpr.find_all(fp, "fp_text"):  # each text
        if len(t) > 2 and str(t[1]) == kind:  # matching kind
            return str(t[2])  # its text
    return ""  # none


# ---- sync with the System Model -------------------------------------------------
@dataclass  # plain record
class SyncReport:  # what an import changed
    added: list[str] = field(default_factory=list)  # new parts or signals
    updated: list[str] = field(default_factory=list)  # changed parts
    unchanged: int = 0  # parts already up to date


def import_schematic(project: Project, sch_path: Path) -> SyncReport:  # bring a schematic into the model as one undo step
    info = read_schematic(sch_path)  # parse it
    m = project.model  # short name
    report = SyncReport()  # result
    project.undo.begin_macro(f"Import {Path(sch_path).name}")  # one undo step
    try:  # always close the macro
        for s in info.symbols:  # each symbol
            if s.power or not s.reference or s.reference.endswith("?"):  # skip power symbols and unannotated parts
                continue  # nothing to import
            existing = next((p for p in m.parts.values() if p.kicad_uuid == s.uuid), None) or m.part_by_designator(s.reference)  # match by UUID, then reference
            if existing is None:  # new part
                project.cmd_add_part(Part(new_id("part"), s.reference, s.value, s.footprint, kicad_uuid=s.uuid, props={"lib_id": s.lib_id}), "pcb")  # add it
                report.added.append(s.reference)  # note it
            elif (existing.designator, existing.value, existing.footprint, existing.kicad_uuid) != (s.reference, s.value, s.footprint, s.uuid):  # changed in KiCad
                old = (existing.designator, existing.value, existing.footprint, existing.kicad_uuid)  # values before
                new = (s.reference, s.value, s.footprint, s.uuid)  # values after
                project.undo.push(_set_part_fields(m, existing, old, new))  # undoable update
                report.updated.append(s.reference)  # note it
            else:  # same
                report.unchanged += 1  # count it
        for _kind, text in info.labels:  # each net label becomes a signal
            if not m.signal_by_name(text):  # new name
                sig = Signal(new_id("sig"), text, "digital")  # new signal
                project.undo.push(Command(f"Add signal {text}", lambda s=sig: m.add_signal(s), lambda s=sig: m.remove_signal(s.id), "pcb"))  # undoable add
                report.added.append(text)  # note it
        m.files["kicad_sch"] = _rel(project, sch_path)  # remember which file is the schematic
        remember_label_names(project)  # snapshot names so later renames can be written back to the labels
    finally:  # always
        project.undo.end_macro()  # close the undo step
    return report  # what changed


def _set_part_fields(m, part: Part, old: tuple, new: tuple) -> Command:  # undoable change of designator/value/footprint/uuid

    def apply(vals: tuple) -> None:  # write a set of values
        part.designator, part.value, part.footprint, part.kicad_uuid = vals  # set all four
        m.changed.emit("part", part.id)  # refresh views
    return Command(f"Update {new[0]} from KiCad", lambda: apply(new), lambda: apply(old), "pcb")  # do/undo


def _rel(project: Project, path: Path) -> str:  # path relative to the project if possible
    try:  # inside the project
        return str(Path(path).resolve().relative_to(project.folder.resolve())).replace("\\", "/")  # relative, forward slashes
    except ValueError:  # outside the project
        return str(path)  # absolute


def export_to_schematic(project: Project, sch_path: Path, out_path: Path | None = None) -> list[str]:  # write model changes back into the schematic
    """Updates Value and Footprint of matching symbols and renames net labels of renamed signals; geometry is untouched."""  # what it does
    sch_path = Path(sch_path)  # accept strings
    tree = sexpr.parse(sch_path.read_text(encoding="utf-8"))  # parse the file
    m = project.model  # short name
    by_uuid = {p.kicad_uuid: p for p in m.parts.values() if p.kicad_uuid}  # parts known by UUID
    changes: list[str] = []  # what changed
    for sym in sexpr.find_all(tree, "symbol"):  # each placed symbol
        part = by_uuid.get(str(sexpr.value(sym, "uuid", "")))  # matching part
        if not part:  # not in the model
            continue  # leave it
        for key, new in (("Reference", part.designator), ("Value", part.value), ("Footprint", part.footprint)):  # fields Axiom owns
            if new and sexpr.prop(sym, key) != new:  # different
                sexpr.set_prop(sym, key, new)  # update it
                changes.append(f"{part.designator}: {key} = {new}")  # note it
        for inst in _instance_paths(sym):  # KiCad 7+ keeps the reference per sheet instance too
            if part.designator and sexpr.value(inst, "reference") != part.designator:  # different
                ref_node = sexpr.find(inst, "reference")  # (reference "R1")
                ref_node[1] = part.designator  # update it
    label_map = {old: new for old, new in _label_renames(project, tree)}  # old label text -> new signal name
    for kind in ("label", "global_label", "hierarchical_label"):  # each label kind
        for lab in sexpr.find_all(tree, kind):  # each label
            if str(lab[1]) in label_map:  # renamed signal
                changes.append(f"label {lab[1]} -> {label_map[str(lab[1])]}")  # note it
                lab[1] = label_map[str(lab[1])]  # rename it
    (Path(out_path) if out_path else sch_path).write_text(sexpr.dump(tree) + "\n", encoding="utf-8")  # write the file
    return changes  # what changed


def _instance_paths(sym: list) -> list[list]:  # (instances (project "x" (path "/..." (reference "R1") (unit 1))))
    out = []  # found path nodes
    inst = sexpr.find(sym, "instances")  # instances block
    for proj in sexpr.find_all(inst, "project") if inst else []:  # each project entry
        out.extend(sexpr.find_all(proj, "path"))  # its paths
    return out  # list of path nodes


def _label_renames(project: Project, tree: list) -> list[tuple[str, str]]:  # find labels whose signal was renamed
    m = project.model  # short name
    known = {s.name for s in m.signals.values()}  # current names
    aliases = m.files.get("signal_aliases", "{}")  # JSON map signal id -> name when imported
    try:  # stored as JSON text
        original = json.loads(aliases)  # id -> original label text
    except json.JSONDecodeError:  # bad data
        original = {}  # ignore
    out = []  # (old, new) pairs
    for sig_id, old_name in original.items():  # each remembered label
        sig = m.signals.get(sig_id)  # current signal
        if sig and sig.name != old_name and old_name not in known:  # renamed
            out.append((old_name, sig.name))  # rename the label
    return out  # pairs


def remember_label_names(project: Project) -> None:  # call after import so later renames can be written back
    m = project.model  # short name
    m.files["signal_aliases"] = json.dumps({s.id: s.name for s in m.signals.values()})  # id -> name snapshot


# ---- new files -----------------------------------------------------------------
def new_kicad_project(folder: Path, name: str, outline_mm: tuple[float, float] = (100.0, 80.0)) -> dict[str, Path]:  # create an empty KiCad project
    folder = Path(folder)  # accept strings
    folder.mkdir(parents=True, exist_ok=True)  # make the folder
    pro = folder / f"{name}.kicad_pro"  # project file
    sch = folder / f"{name}.kicad_sch"  # schematic
    pcb = folder / f"{name}.kicad_pcb"  # board
    pro.write_text(json.dumps({"meta": {"filename": pro.name, "version": 1}, "board": {}, "schematic": {}, "sheets": [[str(uuid.uuid4()), "Root"]]}, indent=2), encoding="utf-8")  # minimal project
    sch_tree = [sexpr.Sym("kicad_sch"), [sexpr.Sym("version"), SCH_VERSION], [sexpr.Sym("generator"), "axiom_studio"], [sexpr.Sym("uuid"), str(uuid.uuid4())], [sexpr.Sym("paper"), "A4"], [sexpr.Sym("lib_symbols")], [sexpr.Sym("sheet_instances"), [sexpr.Sym("path"), "/", [sexpr.Sym("page"), "1"]]]]  # empty schematic
    sch.write_text(sexpr.dump(sch_tree) + "\n", encoding="utf-8")  # write it
    w, h = outline_mm  # board size
    S = sexpr.Sym  # short name
    layers = [S("layers"), [0, S("F.Cu"), S("signal")], [31, S("B.Cu"), S("signal")], [36, S("B.SilkS"), S("user"), "B.Silkscreen"], [37, S("F.SilkS"), S("user"), "F.Silkscreen"], [38, S("B.Mask"), S("user")], [39, S("F.Mask"), S("user")], [44, S("Edge.Cuts"), S("user")]]  # 2-layer stack
    rect = [S("gr_rect"), [S("start"), 0.0, 0.0], [S("end"), w, h], [S("stroke"), [S("width"), 0.1], [S("type"), S("default")]], [S("fill"), S("none")], [S("layer"), "Edge.Cuts"], [S("uuid"), str(uuid.uuid4())]]  # board outline
    pcb_tree = [S("kicad_pcb"), [S("version"), PCB_VERSION], [S("generator"), "axiom_studio"], [S("general"), [S("thickness"), 1.6]], [S("paper"), "A4"], layers, [S("net"), 0, ""], rect]  # empty board
    pcb.write_text(sexpr.dump(pcb_tree) + "\n", encoding="utf-8")  # write it
    return {"pro": pro, "sch": sch, "pcb": pcb}  # created files


# ---- kicad-cli ------------------------------------------------------------------
class KiCadCli:  # runs kicad-cli as a subprocess (ERC, DRC, exports)
    """Every method returns the output path; errors raise RuntimeError with kicad-cli's own message."""  # class purpose

    def __init__(self, exe: str | None = None, timeout: int = 600) -> None:  # locate the program
        self.exe = exe or find_engine("kicad-cli")  # path to kicad-cli
        self.timeout = timeout  # seconds before giving up

    @property  # read-only helper
    def available(self) -> bool:  # is kicad-cli installed
        return bool(self.exe)  # true if found

    def command(self, *args: str) -> list[str]:  # full command line (used by tests without running it)
        return [self.exe or "kicad-cli", *args]  # program plus arguments

    def _run(self, *args: str) -> subprocess.CompletedProcess:  # run one command
        if not self.exe:  # not installed
            raise RuntimeError("kicad-cli was not found. Install KiCad 9 or set its path in Settings.")  # clear message
        proc = subprocess.run(self.command(*args), capture_output=True, text=True, timeout=self.timeout)  # run it
        if proc.returncode not in (0, 5):  # 5 = ERC/DRC found violations (still a valid report)
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"kicad-cli failed ({proc.returncode})")  # pass the message on
        return proc  # finished process

    def erc(self, sch: Path, out: Path) -> Path:  # electrical rules check, JSON report
        self._run("sch", "erc", "--format", "json", "--severity-all", "-o", str(out), str(sch))  # run ERC
        return Path(out)  # report path

    def drc(self, pcb: Path, out: Path) -> Path:  # design rules check, JSON report
        self._run("pcb", "drc", "--format", "json", "--severity-all", "--schematic-parity", "-o", str(out), str(pcb))  # run DRC
        return Path(out)  # report path

    def netlist(self, sch: Path, out: Path) -> Path:  # KiCad XML netlist
        self._run("sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(sch))  # export netlist
        return Path(out)  # netlist path

    def gerbers(self, pcb: Path, out_dir: Path) -> Path:  # Gerber X2 files plus drill files
        Path(out_dir).mkdir(parents=True, exist_ok=True)  # make the folder
        self._run("pcb", "export", "gerbers", "-o", str(out_dir) + "/", str(pcb))  # Gerbers
        self._run("pcb", "export", "drill", "-o", str(out_dir) + "/", str(pcb))  # drill files
        return Path(out_dir)  # folder

    def step(self, pcb: Path, out: Path) -> Path:  # 3D board as STEP for CAD
        self._run("pcb", "export", "step", "--subst-models", "--force", "-o", str(out), str(pcb))  # STEP export
        return Path(out)  # STEP path

    def schematic_svg(self, sch: Path, out_dir: Path) -> Path:  # schematic picture for the viewer
        Path(out_dir).mkdir(parents=True, exist_ok=True)  # make the folder
        self._run("sch", "export", "svg", "-o", str(out_dir), str(sch))  # SVG export
        return Path(out_dir)  # folder

    def pcb_svg(self, pcb: Path, out: Path, layers: str = "F.Cu,B.Cu,F.SilkS,Edge.Cuts") -> Path:  # board picture for the viewer
        self._run("pcb", "export", "svg", "--layers", layers, "--mode-single", "-o", str(out), str(pcb))  # SVG export
        return Path(out)  # file


def parse_check_report(path: Path) -> list[tuple[str, str]]:  # read an ERC/DRC JSON report into (severity, text) rows
    data = json.loads(Path(path).read_text(encoding="utf-8"))  # load JSON
    rows = []  # result
    sections = data.get("sheets", [{"violations": data.get("violations", [])}])  # ERC groups by sheet, DRC is flat
    for sheet in sections:  # each sheet
        for v in sheet.get("violations", []):  # each violation
            items = "; ".join(i.get("description", "") for i in v.get("items", []))  # what it is about
            rows.append((v.get("severity", "error"), f"{v.get('description', '')} {items}".strip()))  # one row
    for v in data.get("unconnected_items", []):  # DRC unconnected items
        rows.append((v.get("severity", "error"), v.get("description", "Unconnected item")))  # one row
    for v in data.get("schematic_parity", []):  # DRC schematic parity
        rows.append((v.get("severity", "error"), v.get("description", "Schematic parity")))  # one row
    return rows  # all rows
