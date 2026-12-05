"""The System Model: the single source of truth shared by every workspace."""  # module purpose

from __future__ import annotations  # allow modern type hints

import uuid  # unique ids for model objects
from dataclasses import asdict, dataclass, field, fields  # simple record classes
from typing import Any  # generic type for JSON values

from .events import Event  # change notifications

SCHEMA_VERSION = 1  # bump when the saved JSON layout changes


def new_id(prefix: str) -> str:  # make a short unique id such as "part-1a2b3c4d"
    return f"{prefix}-{uuid.uuid4().hex[:8]}"  # prefix plus 8 random hex characters


@dataclass  # plain record
class Part:  # one physical part (resistor, MCU, chassis, motor)
    id: str  # unique id inside the project
    designator: str  # reference such as R1, U1, M1
    value: str = ""  # value or part number, for example 10k or STM32F411CEU6
    footprint: str = ""  # PCB footprint name (KiCad library:footprint)
    model_3d: str = ""  # path to the 3D model (STEP) if any
    kicad_uuid: str = ""  # UUID of the symbol in the KiCad schematic (for re-sync)
    props: dict[str, Any] = field(default_factory=dict)  # extra per-workspace properties


@dataclass  # plain record
class Signal:  # one named signal: a net, a pin, a tag and a wire at once
    id: str  # unique id inside the project
    name: str  # user-visible name such as MOTOR_L_PWM
    kind: str = "digital"  # digital, analog, power, bus
    description: str = ""  # free text


@dataclass  # plain record
class PinAssignment:  # which MCU pin carries which signal
    signal_id: str  # the Signal this pin carries
    part_id: str  # the MCU Part
    pin: str  # pin name such as PA8
    function: str = ""  # alternate function such as TIM1_CH1


@dataclass  # plain record
class Link:  # a connection between two workspaces (shown on the System links map)
    id: str  # unique id
    source: str  # where the data comes from, for example "pcb:X2"
    target: str  # where it goes, for example "wiring:X2"
    kind: str = "shared"  # "shared" (one object, many views) or "live" (values while running)
    carrier: str = ""  # what carries it, for example "Modbus RTU"


@dataclass  # plain record
class RobotLink:  # one rigid body of a robot
    name: str  # URDF link name
    mass_kg: float = 0.0  # mass in kilograms
    inertia: tuple[float, float, float, float, float, float] = (0, 0, 0, 0, 0, 0)  # ixx, ixy, ixz, iyy, iyz, izz in kg m^2
    com: tuple[float, float, float] = (0.0, 0.0, 0.0)  # centre of mass in metres, link frame
    mesh: str = ""  # mesh file for visual and collision
    box: tuple[float, float, float] | None = None  # fallback box size in metres if no mesh
    cylinder: tuple[float, float] | None = None  # fallback cylinder (radius, length) in metres


@dataclass  # plain record
class RobotJoint:  # one joint between two robot links
    name: str  # URDF joint name
    parent: str  # parent link name
    child: str  # child link name
    type: str = "fixed"  # fixed, revolute, continuous, prismatic
    xyz: tuple[float, float, float] = (0.0, 0.0, 0.0)  # joint origin position in metres
    rpy: tuple[float, float, float] = (0.0, 0.0, 0.0)  # joint origin rotation in radians
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)  # rotation or slide axis
    lower: float = 0.0  # lower limit (rad or m)
    upper: float = 0.0  # upper limit (rad or m)
    effort: float = 0.0  # max effort (N m or N)
    velocity: float = 0.0  # max speed (rad/s or m/s)


@dataclass  # plain record
class Run:  # one simulation or debug run, kept for comparison
    id: str  # unique id
    workspace: str  # which workspace started it
    engine: str  # which engine computed it, for example "ngspice 45"
    fidelity: str  # High, Medium or Low
    limits: str  # what the result does not model
    summary: str = ""  # one line result
    files: list[str] = field(default_factory=list)  # result files in runs/


def _record_from_dict(cls: type, data: dict[str, Any]) -> Any:  # build a record, ignoring unknown keys
    names = {f.name for f in fields(cls)}  # field names the class accepts
    clean = {k: v for k, v in data.items() if k in names}  # drop keys from newer versions
    for k, v in clean.items():  # convert JSON lists back to tuples where needed
        if isinstance(v, list) and k in ("inertia", "com", "box", "cylinder", "xyz", "rpy", "axis"):  # tuple fields
            clean[k] = tuple(v)  # store as tuple like the dataclass default
    return cls(**clean)  # create the record


class SystemModel:  # holds every shared object and tells listeners when something changes
    """Parts, signals, pin map, links, robot and runs, plus change events."""  # class purpose

    def __init__(self) -> None:  # create an empty model
        self.name = "Untitled"  # project name
        self.brief = ""  # plain-language project brief
        self.parts: dict[str, Part] = {}  # parts by id
        self.signals: dict[str, Signal] = {}  # signals by id
        self.pins: list[PinAssignment] = []  # MCU pin map
        self.links: dict[str, Link] = {}  # workspace links by id
        self.robot_links: dict[str, RobotLink] = {}  # robot bodies by name
        self.robot_joints: dict[str, RobotJoint] = {}  # robot joints by name
        self.runs: dict[str, Run] = {}  # saved runs by id
        self.files: dict[str, str] = {}  # engine files by role, for example {"kicad_sch": "pcb/buggy.kicad_sch"}
        self.changed = Event()  # emitted as changed(kind, object_id) after any change

    # ---- parts -------------------------------------------------------------
    def add_part(self, part: Part) -> Part:  # put a part into the model
        self.parts[part.id] = part  # store by id
        self.changed.emit("part", part.id)  # tell listeners
        return part  # return it for chaining

    def remove_part(self, part_id: str) -> Part:  # take a part out of the model
        part = self.parts.pop(part_id)  # remove and keep it
        self.pins = [p for p in self.pins if p.part_id != part_id]  # drop its pin assignments
        self.changed.emit("part", part_id)  # tell listeners
        return part  # return it so undo can put it back

    def part_by_designator(self, designator: str) -> Part | None:  # find a part by R1, U1, ...
        for part in self.parts.values():  # look at each part
            if part.designator == designator:  # compare designators
                return part  # found it
        return None  # no part with that designator

    # ---- signals -----------------------------------------------------------
    def add_signal(self, signal: Signal) -> Signal:  # put a signal into the model
        self.signals[signal.id] = signal  # store by id
        self.changed.emit("signal", signal.id)  # tell listeners
        return signal  # return it

    def remove_signal(self, signal_id: str) -> Signal:  # take a signal out
        signal = self.signals.pop(signal_id)  # remove and keep it
        self.pins = [p for p in self.pins if p.signal_id != signal_id]  # drop pins that used it
        self.changed.emit("signal", signal_id)  # tell listeners
        return signal  # return it for undo

    def signal_by_name(self, name: str) -> Signal | None:  # find a signal by its name
        for signal in self.signals.values():  # look at each signal
            if signal.name == name:  # compare names
                return signal  # found it
        return None  # no signal with that name

    def rename_signal(self, signal_id: str, new_name: str) -> str:  # rename everywhere at once
        if self.signal_by_name(new_name) and self.signal_by_name(new_name).id != signal_id:  # name clash
            raise ValueError(f"A signal called {new_name} already exists")  # refuse duplicates
        old = self.signals[signal_id].name  # remember the old name for undo
        self.signals[signal_id].name = new_name  # change the one shared object
        self.changed.emit("signal", signal_id)  # every view refreshes from the same object
        return old  # give the old name back

    # ---- pins, links, robot, runs -----------------------------------------
    def assign_pin(self, pin: PinAssignment) -> None:  # connect a signal to an MCU pin
        self.pins = [p for p in self.pins if not (p.part_id == pin.part_id and p.pin == pin.pin)]  # one signal per pin
        self.pins.append(pin)  # add the new assignment
        self.changed.emit("pin", pin.signal_id)  # tell listeners

    def pins_for_part(self, part_id: str) -> list[PinAssignment]:  # every pin of one MCU
        return [p for p in self.pins if p.part_id == part_id]  # filter by part

    def add_link(self, link: Link) -> None:  # add a workspace link
        self.links[link.id] = link  # store by id
        self.changed.emit("link", link.id)  # tell listeners

    def add_robot_link(self, link: RobotLink) -> None:  # add a robot body
        self.robot_links[link.name] = link  # store by name
        self.changed.emit("robot", link.name)  # tell listeners

    def add_robot_joint(self, joint: RobotJoint) -> None:  # add a robot joint
        self.robot_joints[joint.name] = joint  # store by name
        self.changed.emit("robot", joint.name)  # tell listeners

    def add_run(self, run: Run) -> None:  # record a run result
        self.runs[run.id] = run  # store by id
        self.changed.emit("run", run.id)  # tell listeners

    # ---- save and load ----------------------------------------------------
    def to_dict(self) -> dict[str, Any]:  # turn the model into JSON-ready data
        return {  # one dictionary per saved file
            "schema": SCHEMA_VERSION,  # format version
            "name": self.name,  # project name
            "brief": self.brief,  # project brief
            "parts": [asdict(p) for p in self.parts.values()],  # all parts
            "signals": [asdict(s) for s in self.signals.values()],  # all signals
            "pins": [asdict(p) for p in self.pins],  # pin map
            "links": [asdict(l) for l in self.links.values()],  # links
            "robot_links": [asdict(l) for l in self.robot_links.values()],  # robot bodies
            "robot_joints": [asdict(j) for j in self.robot_joints.values()],  # robot joints
            "runs": [asdict(r) for r in self.runs.values()],  # runs
            "files": dict(self.files),  # engine file paths
        }  # end of dictionary

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict[str, Any]) -> "SystemModel":  # rebuild a model from JSON data
        if data.get("schema", 1) > SCHEMA_VERSION:  # file from a newer Axiom Studio
            raise ValueError("This project was saved by a newer Axiom Studio")  # refuse to guess
        m = cls()  # empty model
        m.name = data.get("name", "Untitled")  # project name
        m.brief = data.get("brief", "")  # brief
        m.parts = {p["id"]: _record_from_dict(Part, p) for p in data.get("parts", [])}  # parts
        m.signals = {s["id"]: _record_from_dict(Signal, s) for s in data.get("signals", [])}  # signals
        m.pins = [_record_from_dict(PinAssignment, p) for p in data.get("pins", [])]  # pins
        m.links = {l["id"]: _record_from_dict(Link, l) for l in data.get("links", [])}  # links
        m.robot_links = {l["name"]: _record_from_dict(RobotLink, l) for l in data.get("robot_links", [])}  # bodies
        m.robot_joints = {j["name"]: _record_from_dict(RobotJoint, j) for j in data.get("robot_joints", [])}  # joints
        m.runs = {r["id"]: _record_from_dict(Run, r) for r in data.get("runs", [])}  # runs
        m.files = dict(data.get("files", {}))  # engine files
        return m  # finished model
