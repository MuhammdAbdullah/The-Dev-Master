"""Hopsan adapter: read and write .hmf models and run them with the hopsancli program in the background."""  # module purpose

from __future__ import annotations  # allow modern type hints

import csv  # hopsancli writes results as CSV
import subprocess  # hopsancli runs as a child process (no window)
import xml.etree.ElementTree as ET  # .hmf files are XML
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # file paths

LIMITS = (  # stated limits for Hopsan results
    "Hopsan 1D lumped-parameter (TLM) simulation: components are ideal models with the parameters shown; "  # method
    "no 3D flow, cavitation detail, temperature change of the oil or pipe wave effects beyond the TLM lines. "  # what it ignores
    "Accuracy depends on the parameters; compare against component data sheets before building. Not a safety assessment."  # what it is not
)  # end of limits


@dataclass  # plain record
class HComponent:  # one Hopsan component instance
    name: str  # unique name in the model
    typename: str  # Hopsan type such as HydraulicCylinderC
    params: dict[str, str] = field(default_factory=dict)  # parameter name -> value text
    x: float = 0.0  # position in the Hopsan GUI
    y: float = 0.0  # vertical position
    cqs: str = ""  # C, Q or S type (for the alternation check), if known


@dataclass  # plain record
class HConnection:  # one connection between two ports
    a: str  # component name at the start
    a_port: str  # port name at the start
    b: str  # component name at the end
    b_port: str  # port name at the end


@dataclass  # plain record
class HModel:  # one Hopsan model (top-level system)
    name: str  # system name
    components: dict[str, HComponent] = field(default_factory=dict)  # components by name
    connections: list[HConnection] = field(default_factory=list)  # connections
    start: float = 0.0  # simulation start time in s
    stop: float = 10.0  # stop time in s
    timestep: float = 1e-4  # time step in s
    logsamples: int = 2048  # samples kept per variable

    def add(self, name: str, typename: str, x: float = 0, y: float = 0, cqs: str = "", **params: float | str) -> HComponent:  # add a component
        comp = HComponent(name, typename, {k: (f"{v:g}" if isinstance(v, float) else str(v)) for k, v in params.items()}, x, y, cqs)  # build it
        self.components[name] = comp  # store it
        return comp  # give it back

    def connect(self, a: str, a_port: str, b: str, b_port: str) -> None:  # connect two ports
        for n in (a, b):  # both ends must exist
            if n not in self.components:  # unknown name
                raise KeyError(n)  # refuse
        self.connections.append(HConnection(a, a_port, b, b_port))  # store it

    def check(self) -> list[str]:  # simple structure checks before running
        problems = []  # findings
        for c in self.connections:  # power connections should join a C and a Q component
            ta, tb = self.components[c.a].cqs, self.components[c.b].cqs  # their types
            if ta and tb and ta == tb and ta in "CQ":  # both C or both Q
                problems.append(f"{c.a}.{c.a_port} and {c.b}.{c.b_port} are both {ta}-type; Hopsan needs C next to Q")  # alternation broken
        return problems  # all problems


def to_hmf(model: HModel) -> ET.ElementTree:  # build the .hmf XML
    root = ET.Element("hopsanmodelfile", {"hmfversion": "0.4", "hopsanguiversion": "2.20.0", "hopsancoreversion": "2.20.0"})  # file root
    ET.SubElement(ET.SubElement(root, "requirements"), "componentlibrary").text = "HopsanDefaultComponentLibrary"  # library needed
    sysel = ET.SubElement(root, "system", {"typename": "Subsystem", "name": model.name, "logsamples": str(model.logsamples)})  # top system
    ET.SubElement(sysel, "simulationtime", {"start": f"{model.start:g}", "stop": f"{model.stop:g}", "timestep": f"{model.timestep:g}", "inherit_timestep": "true"})  # time settings
    ET.SubElement(sysel, "parameters")  # no system parameters
    ET.SubElement(sysel, "aliases")  # no aliases
    objs = ET.SubElement(sysel, "objects")  # components
    for c in model.components.values():  # each component
        ce = ET.SubElement(objs, "component", {"typename": c.typename, "name": c.name})  # component element
        ps = ET.SubElement(ce, "parameters")  # its parameters
        for k, v in c.params.items():  # each parameter
            ET.SubElement(ps, "parameter", {"name": k, "value": v, "type": "double"})  # one value
        gui = ET.SubElement(ce, "hopsangui")  # GUI data
        ET.SubElement(gui, "pose", {"x": f"{c.x:g}", "y": f"{c.y:g}", "flipped": "false", "a": "0"})  # position
    cons = ET.SubElement(sysel, "connections")  # connections
    for c in model.connections:  # each connection
        ET.SubElement(cons, "connect", {"startcomponent": c.a, "startport": c.a_port, "endcomponent": c.b, "endport": c.b_port})  # one connection
    ET.indent(root, "    ")  # readable
    return ET.ElementTree(root)  # the tree


def write_hmf(model: HModel, path: Path) -> Path:  # save a .hmf file
    path = Path(path)  # accept strings
    path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
    to_hmf(model).write(path, encoding="utf-8", xml_declaration=True)  # write XML
    return path  # where it went


def read_hmf(path: Path) -> HModel:  # parse a .hmf file (top-level system only)
    root = ET.parse(path).getroot()  # XML root
    sysel = root.find("system")  # top system
    if sysel is None:  # not a model file
        raise ValueError(f"{path} has no Hopsan system")  # refuse
    m = HModel(sysel.get("name", Path(path).stem))  # model record
    st = sysel.find("simulationtime")  # time settings
    if st is not None:  # present
        m.start, m.stop, m.timestep = float(st.get("start", 0)), float(st.get("stop", 10)), float(st.get("timestep", 1e-3))  # copy them
    m.logsamples = int(sysel.get("logsamples", 2048))  # samples
    for ce in sysel.findall("objects/component"):  # each component (subsystems are skipped)
        pose = ce.find("hopsangui/pose")  # GUI position
        params = {p.get("name", ""): p.get("value", "") for p in ce.findall("parameters/parameter") if "::" not in p.get("name", "")}  # real parameters (not start values)
        m.components[ce.get("name", "")] = HComponent(ce.get("name", ""), ce.get("typename", ""), params, float(pose.get("x", 0)) if pose is not None else 0, float(pose.get("y", 0)) if pose is not None else 0)  # component
    for c in sysel.findall("connections/connect"):  # each connection
        if c.get("startcomponent") in m.components and c.get("endcomponent") in m.components:  # both ends are plain components
            m.connections.append(HConnection(c.get("startcomponent", ""), c.get("startport", ""), c.get("endcomponent", ""), c.get("endport", "")))  # keep it
    return m  # finished


@dataclass  # plain record
class HResult:  # results of one run
    time: list[float]  # time points in s
    series: dict[str, list[float]]  # "Component#Port#Variable" -> values
    units: dict[str, str]  # same key -> unit
    log: str = ""  # hopsancli output
    limits: str = LIMITS  # stated limits

    def get(self, component: str, port: str, variable: str) -> list[float]:  # one variable
        return self.series[f"{component}#{port}#{variable}"]  # values


def parse_results_csv(path: Path) -> HResult:  # read hopsancli --resultsFullCSV (rows layout)
    time: list[float] = []  # time vector
    series: dict[str, list[float]] = {}  # variables
    units: dict[str, str] = {}  # units
    with open(path, newline="", encoding="utf-8") as fh:  # open the CSV
        for row in csv.reader(fh):  # one variable per row
            if len(row) < 4:  # too short
                continue  # skip
            name, _alias, unit, values = row[0], row[1], row[2], [float(v) for v in row[3:] if v.strip()]  # split
            if name.endswith("Time") and not _alias:  # time row (may be prefixed by the system name)
                time = values  # time vector
            else:  # data row
                series[name.split("$")[-1]] = values  # drop subsystem prefixes
                units[name.split("$")[-1]] = unit  # remember the unit
    return HResult(time, series, units)  # finished


def run(hopsancli: str, hmf: Path, out_dir: Path, timeout: int = 600) -> HResult:  # simulate with hopsancli in the background
    out_dir = Path(out_dir)  # accept strings
    out_dir.mkdir(parents=True, exist_ok=True)  # make the folder
    csv_name = "results.csv"  # result file name
    args = [hopsancli, "-m", str(hmf), "-s", "hmf", "-d", str(out_dir) + "/", "--resultsFullCSV", csv_name, "--resultsCSVSort", "rows"]  # simulate with the times in the file
    proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)  # run it (no window)
    target = out_dir / csv_name  # where results go
    if proc.returncode != 0 or not target.exists():  # failed
        raise RuntimeError(f"hopsancli failed ({proc.returncode}): {(proc.stdout + proc.stderr)[-2000:]}")  # report output tail
    res = parse_results_csv(target)  # read results
    res.log = proc.stdout  # keep the log
    return res  # results


def find_hopsancli() -> str | None:  # path to hopsancli, if installed
    from .discovery import find_engine  # shared engine finder
    return find_engine("hopsancli")  # look it up
