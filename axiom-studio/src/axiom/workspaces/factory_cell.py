"""Factory test cell FC-1 starter template and the shared PLC/factory/links session.

FC-1: a conveyor with an operator panel, a PLC, photo-eyes, a proximity sensor, a pusher that
rejects metal boxes, a conveyor motor on a motor driver (Modbus RTU), a pick-and-place arm and
an operator touchscreen (Modbus TCP). Sizes and speeds are placeholders until the user confirms
conveyor length, arm type and the real PLC (open questions in the requirements).
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import weakref  # one session per open project
from pathlib import Path  # file paths
from typing import Any  # generic values

from ..core.model import Link, Part, Signal  # shared model records
from ..engines import factory_sim as fs  # factory scene
from ..engines import hw_link  # hardware link (HIL, Monitor)
from ..engines import modbus  # Modbus
from ..engines.plc_project import PLC_FILE, PlcProject, PouSource, Tag, Task  # PLC project
from ..engines.plc_runtime import PlcRuntime, RealTimePacer  # simulator and real-time pacing

SCENE_FILE = "factory/scene.axiom.json"  # where the scene lives in the project folder
LINK_FILE = "factory/hw_link.json"  # hardware link connection settings

# name, type, address, comment, initial  (inputs %I, outputs %Q, HMI set points %M)
FC1_TAGS = [  # the FC-1 tag table
    ("Start_PB", "BOOL", "%IX0.0", "Panel start button (NO)", ""),  # start
    ("Stop_PB", "BOOL", "%IX0.1", "Panel stop button (NC)", ""),  # stop
    ("EStop", "BOOL", "%IX0.2", "Emergency stop chain healthy (NC) - simulation only, not a safety function", ""),  # e-stop
    ("PE_In", "BOOL", "%IX0.3", "Photo-eye at the infeed", ""),  # infeed eye
    ("PX_Metal", "BOOL", "%IX0.4", "Inductive sensor at the pusher: metal box", ""),  # metal sensor
    ("PE_Push", "BOOL", "%IX0.5", "Photo-eye at the pusher", ""),  # pusher eye
    ("PE_End", "BOOL", "%IX0.6", "Photo-eye at the end stop", ""),  # end eye
    ("PU_Ext", "BOOL", "%IX0.7", "Pusher fully extended (reed switch)", ""),  # reed out
    ("PU_Ret", "BOOL", "%IX1.0", "Pusher fully retracted (reed switch)", ""),  # reed in
    ("Arm_Busy", "BOOL", "%IX1.1", "Robot arm moving", ""),  # arm busy
    ("Arm_Done", "BOOL", "%IX1.2", "Robot arm finished a cycle", ""),  # arm done
    ("MOTOR_RPM", "INT", "%IW0", "Conveyor motor speed from the driver (Modbus RTU)", ""),  # feedback
    ("CV1_Count", "INT", "%IW1", "Belt encoder on CV1, 100 pulses per metre (wraps at 32767)", ""),  # encoder
    ("Vision_Code", "INT", "%IW2", "Vision sensor at the infeed: 0 none, 1 plastic, 2 metal", ""),  # vision
    ("Box_Grams", "INT", "%IW3", "Scale under the end stop: grams on the plate", ""),  # scale
    ("MOTOR_EN", "BOOL", "%QX0.0", "Conveyor motor enable to driver X2 (24 V)", ""),  # enable
    ("Feeder_On", "BOOL", "%QX0.1", "Box feeder enable", ""),  # feeder
    ("PU_Extend", "BOOL", "%QX0.2", "Pusher valve solenoid", ""),  # valve
    ("Arm_Start", "BOOL", "%QX0.3", "Robot arm start (held until done)", ""),  # arm start
    ("Lamp_Green", "BOOL", "%QX0.4", "Stack light green: running", ""),  # green
    ("Lamp_Amber", "BOOL", "%QX0.5", "Stack light amber: rejecting", ""),  # amber
    ("Lamp_Red", "BOOL", "%QX0.6", "Stack light red: stopped by E-stop", ""),  # red
    ("SPEED_REF", "INT", "%QW0", "Conveyor speed to driver X2, 0..1000 = 0..10 V", ""),  # speed ref
    ("Count_In", "INT", "%QW1", "Boxes in", ""),  # count in
    ("Count_Metal", "INT", "%QW2", "Metal boxes rejected", ""),  # count metal
    ("Count_Good", "INT", "%QW3", "Plastic boxes delivered by the arm", ""),  # count good
    ("Speed_Set", "INT", "%MW0", "Speed set point from the touchscreen, 0..1000", "800"),  # HMI set point
    ("Running", "BOOL", "", "Cell running", ""),  # internal
    ("Hold", "BOOL", "", "Conveyor held while pushing", ""),  # internal
    ("MetalPending", "BOOL", "", "A metal box is on its way to the pusher", ""),  # internal
]  # end tags

FC1_LADDER = [  # main control in Ladder (TIA/Studio 5000 style networks)
    {"title": "Run latch: start, stop, E-stop", "elements": [  # network 1
        {"t": "BRANCH", "paths": [[{"t": "NO", "tag": "Start_PB"}], [{"t": "NO", "tag": "Running"}]]},  # start or seal-in
        {"t": "NO", "tag": "Stop_PB"}, {"t": "NO", "tag": "EStop"}, {"t": "COIL", "tag": "Running"}]},  # NC buttons wired as NO contacts
    {"title": "Conveyor motor enable", "elements": [  # network 2
        {"t": "NO", "tag": "Running"}, {"t": "NC", "tag": "Hold"}, {"t": "COIL", "tag": "MOTOR_EN"}]},  # run unless holding
    {"title": "Feeder", "elements": [{"t": "NO", "tag": "Running"}, {"t": "COIL", "tag": "Feeder_On"}]},  # network 3
]  # end ladder

FC1_ST = """(* Counting, metal tracking and speed reference *)
InEdge(CLK := PE_In);
IF InEdge.Q THEN Count_In := Count_In + 1; END_IF;
IF PE_Push AND PX_Metal THEN MetalPending := TRUE; END_IF;  (* metal box in front of the pusher *)
GoodEdge(CLK := Arm_Done);
IF GoodEdge.Q THEN Count_Good := Count_Good + 1; END_IF;
SPEED_REF := LIMIT(0, Speed_Set, 1000);
IF NOT EStop THEN MetalPending := FALSE; END_IF;
"""  # counting program in ST

FC1_SFC = {  # reject sequence in SFC
    "steps": [  # steps
        {"name": "Wait", "initial": True},  # waiting for a metal box
        {"name": "Push", "actions": [{"q": "N", "var": "PU_Extend"}, {"q": "N", "var": "Hold"}]},  # push it off
        {"name": "Back", "actions": [{"q": "N", "var": "Hold"}, {"q": "P", "code": "Count_Metal := Count_Metal + 1; MetalPending := FALSE;"}]},  # retract and count
    ],  # end steps
    "transitions": [  # transitions
        {"from": "Wait", "to": "Push", "cond": "PE_Push AND MetalPending AND Running"},  # metal box at the pusher
        {"from": "Push", "to": "Back", "cond": "PU_Ext"},  # fully out
        {"from": "Back", "to": "Wait", "cond": "PU_Ret AND NOT PE_Push"},  # back in and box gone
    ],  # end transitions
}  # end SFC

FC1_IL = """(* Robot arm handshake: start when a box waits at the end stop *)
LD PE_End
AND Running
ANDN Arm_Busy
ANDN Arm_Done
S Arm_Start
LD Arm_Done
R Arm_Start
"""  # robot handshake in IL

FC1_FBD = [  # stack light in FBD
    {"title": "Green", "blocks": [{"id": "g", "type": "AND", "in": ["Running", "NOT Hold"], "out": "Lamp_Green"}]},  # running
    {"title": "Amber", "blocks": [{"id": "a", "type": "OR", "in": ["Hold", "MetalPending"], "out": "Lamp_Amber"}]},  # rejecting
    {"title": "Red", "blocks": [{"id": "r", "type": "NOT", "in": ["EStop"], "out": "Lamp_Red"}]},  # e-stop
]  # end FBD


def build_fc1_plc() -> PlcProject:  # the FC-1 PLC program in all five IEC languages
    p = PlcProject("PLC_FC1")  # device name
    for name, typ, addr, comment, init in FC1_TAGS:  # tag table
        p.add_tag(Tag(name, typ, addr, comment, init, signal=name if addr else ""))  # tag linked to a signal of the same name
    p.pous.append(PouSource("Control", "PROGRAM", "LD", "", FC1_LADDER, comment="Run latch, motor enable, feeder"))  # Ladder
    p.pous.append(PouSource("Counting", "PROGRAM", "ST", "VAR\n  InEdge : R_TRIG;\n  GoodEdge : R_TRIG;\nEND_VAR", FC1_ST, comment="Counts and speed reference"))  # ST
    p.pous.append(PouSource("Reject", "PROGRAM", "SFC", "", FC1_SFC, comment="Metal reject sequence"))  # SFC
    p.pous.append(PouSource("Robot", "PROGRAM", "IL", "", FC1_IL, comment="Arm start handshake"))  # IL
    p.pous.append(PouSource("Lights", "PROGRAM", "FBD", "", FC1_FBD, comment="Stack light"))  # FBD
    p.tasks = [Task("MainTask", 10, 1, ["Control", "Counting", "Reject", "Robot", "Lights"])]  # 10 ms task
    return p  # finished


def build_fc1_scene() -> fs.Scene:  # the FC-1 cell layout (metres; placeholder sizes)
    s = fs.Scene("FC-1 test cell")  # scene
    s.add(fs.Emitter("Feeder", 0.2, 0.0, period=3.0, pattern="plastic,metal,plastic", enable_tag="Feeder_On"))  # box source
    s.add(fs.Conveyor("CV1", 0.0, 0.0, length=5.0, width=0.5, speed=0.4, run_tag="MOTOR_EN", speed_tag="SPEED_REF", end_stop=True))  # belt
    s.add(fs.PhotoEye("PE_In", 0.8, 0.0, tag="PE_In"))  # infeed eye
    s.add(fs.ProximitySensor("PX_Metal", 3.0, -0.3, reach=0.25, tag="PX_Metal"))  # metal sensor facing the pusher
    s.add(fs.PhotoEye("PE_Push", 3.0, 0.0, tag="PE_Push"))  # pusher eye
    s.add(fs.Pusher("PU1", 3.0, 0.35, stroke=0.9, plate=0.3, direction=-1, speed=0.6, extend_tag="PU_Extend", extended_tag="PU_Ext", retracted_tag="PU_Ret"))  # pusher
    s.add(fs.Bin("Reject", 3.0, -0.75, w=0.6, h=1.0))  # reject bin beside the belt
    s.add(fs.PhotoEye("PE_End", 4.9, 0.0, tag="PE_End"))  # end eye
    s.add(fs.Encoder("ENC1", 0.1, -0.3, conveyor="CV1", ppm=100.0, tag="CV1_Count"))  # belt encoder
    s.add(fs.VisionSensor("CAM1", 1.4, 0.0, tag="Vision_Code"))  # vision sensor at the infeed
    s.add(fs.Scale("SC1", 4.85, 0.0, w=0.3, h=0.5, tag="Box_Grams"))  # scale under the end stop
    s.add(fs.RobotArm("Arm", 5.4, 0.6, pick_x=4.9, pick_y=0.0, place_x=6.2, place_y=0.6, start_tag="Arm_Start", busy_tag="Arm_Busy", done_tag="Arm_Done",  # arm
                       place_cols=3, place_rows=3, place_pitch=0.25))  # places boxes in a 3 x 3 grid so real boxes do not pile on one spot
    s.add(fs.Bin("Out", 6.2, 0.6, w=1.0, h=1.0))  # good parts bin (1 m square: real boxes dropped on one spot spread out and pile up)
    s.add(fs.LightTower("Stack", 0.0, 1.0, red_tag="Lamp_Red", amber_tag="Lamp_Amber", green_tag="Lamp_Green"))  # stack light
    s.add(fs.Button("Start_PB", -0.6, 1.0, tag="Start_PB"))  # start button
    s.add(fs.Button("Stop_PB", -0.6, 0.8, tag="Stop_PB", normally_closed=True))  # stop button
    s.add(fs.Button("EStop", -0.6, 0.6, tag="EStop", normally_closed=True, latching=True))  # e-stop
    s.reset()  # initial state
    return s  # finished


# ---- FC-1 control wiring: every PLC point wired to its field device (feeds the I/O mapping table) ----

FC1_FIELD = {  # tag -> (device kind, device tag, field terminal, description)
    "Start_PB": ("pushbutton_no", "-S1", "14", "Start push button"),  # start
    "Stop_PB": ("pushbutton_nc", "-S2", "12", "Stop push button"),  # stop
    "EStop": ("estop", "-S0", "12", "Emergency stop (simulated logic only, not a safety function)"),  # e-stop
    "PE_In": ("sensor_pnp", "-B1", "4", "Photo-eye infeed"),  # sensor
    "PX_Metal": ("sensor_pnp", "-B2", "4", "Inductive sensor metal"),  # sensor
    "PE_Push": ("sensor_pnp", "-B3", "4", "Photo-eye pusher"),  # sensor
    "PE_End": ("sensor_pnp", "-B4", "4", "Photo-eye end stop"),  # sensor
    "PU_Ext": ("sensor_pnp", "-B5", "4", "Reed switch pusher out"),  # reed
    "PU_Ret": ("sensor_pnp", "-B6", "4", "Reed switch pusher in"),  # reed
    "Arm_Busy": ("generic", "-A2", "1", "Robot controller: busy"),  # robot
    "Arm_Done": ("generic", "-A2", "2", "Robot controller: done"),  # robot
    "MOTOR_EN": ("generic", "-A3", "1", "Conveyor driver X2 enable"),  # driver
    "Feeder_On": ("contactor_coil", "-K2", "A1", "Feeder contactor"),  # feeder
    "PU_Extend": ("solenoid", "-Y1", "1", "Pusher valve solenoid"),  # valve
    "Arm_Start": ("generic", "-A2", "1", "Robot controller: start"),  # robot
    "Lamp_Green": ("lamp", "-P1", "X1", "Stack light green"),  # lamp
    "Lamp_Amber": ("lamp", "-P2", "X1", "Stack light amber"),  # lamp
    "Lamp_Red": ("lamp", "-P3", "X1", "Stack light red"),  # lamp
}  # end field devices


def build_fc1_wiring():  # control page: PLC points -A1 wired to the field devices, wire signal = PLC tag
    from ..engines.wiring import Wiring  # electrical model
    w = Wiring("FC-1 test cell")  # wiring
    w.pages = ["Power", "Control", "PLC inputs", "PLC outputs"]  # pages like an EPLAN project
    made: dict[tuple[str, str], object] = {}  # (tag, kind) -> device, so -A2 robot signals share one device per kind
    row = {"in": 0, "out": 0}  # rows per page
    for name, typ, addr, comment, _ in FC1_TAGS:  # each addressed bit
        if typ != "BOOL" or not addr or name not in FC1_FIELD:  # bits with a field device only
            continue  # skip
        kind, dtag, term, desc = FC1_FIELD[name]  # field device
        out = addr.startswith("%Q")  # output point?
        page = 4 if out else 3  # page
        side = "out" if out else "in"  # counter
        y = 80 + row[side] * 60  # row position
        row[side] += 1  # next row
        point = w.add_device("-A1", "plc_output" if out else "plc_input", plc_address=addr, description=comment, page=page, x=120, y=y)  # PLC point
        key = (dtag, kind + side)  # one field device per tag and side
        dev = made.get(key)  # existing
        if dev is None:  # new device
            terms = ["1", "2"] if kind == "generic" else None  # robot and driver connectors
            dev = w.add_device(dtag, kind, description=desc, page=page, x=420, y=y, **({"terminals": terms} if terms else {}))  # field device
            made[key] = dev  # remember
        if out:  # PLC output drives the field device
            w.connect(point, "Q", dev, term, signal=name, colour="BU")  # wire (24 V DC control: dark blue)
        else:  # field device feeds the PLC input
            w.connect(dev, term, point, "I", signal=name, colour="BU")  # wire
    w.number_wires()  # wire numbers
    return w  # wiring


# ---- motor driver model (stands in for the custom driver PCB firmware) -------

class MotorDriverModel:  # Modbus RTU slave: holding 0 = RPM, 1 = set point copy, 2 = fault bits
    """First-order motor model behind the driver; the PLC reads RPM over the simulated RS-485 bus."""  # class purpose

    MAX_RPM = 3000  # rpm at 10 V (placeholder)
    TAU = 0.3  # time constant in seconds (placeholder)

    def __init__(self, unit: int = 2) -> None:  # build the slave
        self.store = modbus.DataStore(16)  # tables
        self.bus = modbus.RtuBus()  # RS-485 pair
        self.bus.attach(unit, self.store)  # slave on the bus
        self.master = modbus.RtuMaster(self.bus, unit)  # PLC side
        self.rpm = 0.0  # motor speed
        self.poll = 0.0  # time since the last poll

    def __call__(self, cosim: fs.CoSim, dt: float) -> None:  # one co-simulation tick
        en = bool(cosim.scene.tags.get("MOTOR_EN", False))  # enable from the PLC
        ref = cosim.scene.tags.get("SPEED_REF", 0)  # 0..1000
        target = self.MAX_RPM * max(0, min(1000, ref)) / 1000.0 if en else 0.0  # wanted speed
        self.rpm += (target - self.rpm) * min(1.0, dt / self.TAU)  # first-order lag
        self.store.holding[0] = int(self.rpm)  # measured RPM
        self.store.holding[1] = int(ref) & 0xFFFF  # set point echo
        self.poll += dt  # poll timer
        if self.poll >= 0.1:  # PLC polls every 100 ms
            self.poll = 0.0  # restart
            rpm = self.master.read_holding(0, 1)[0]  # real RTU frames with CRC
            addr = cosim.runtime.project.tag("MOTOR_RPM")  # PLC tag
            if addr is not None and addr.address:  # mapped
                cosim.runtime.set_input(addr.address, rpm)  # into %IW0


# ---- loading the template into a project ------------------------------------

FC1_LINKS = [  # the linked-cell table from the requirements
    ("X2 connector pinout", "pcb:X2", "wiring:X2", "shared", "One connector object"),  # 1
    ("PLC I/O tags", "wiring:wires", "plc:tags", "shared", "Tags created from wires"),  # 2
    ("Board outline and parts", "pcb:board", "cad:panel", "shared", "KiCad StepUp live sync"),  # 3
    ("Panel and cell 3D", "factory:scene", "cad:cell", "shared", "Linked 3D parts"),  # 4
    ("Pins", "pcb:schematic", "firmware:pins", "shared", "Pin map from schematic"),  # 5
    ("MOTOR_EN, SPEED_REF", "plc:outputs", "pcb:X2", "live", "24 V digital, 0-10 V analog"),  # 6
    ("MOTOR_RPM, faults", "firmware:driver", "plc:MOTOR_RPM", "live", "Modbus RTU over RS-485"),  # 7
    ("Sensors and actuators", "factory:scene", "plc:io", "live", "Digital and analog I/O, IO-Link"),  # 8
    ("Operator commands", "hmi:panel", "plc:Speed_Set", "live", "Modbus TCP"),  # 9
    ("Counts and states", "plc:counts", "scada:opcua", "live", "OPC UA"),  # 10
]  # end links


def load_factory_cell(project: Any) -> None:  # add FC-1 to an Axiom project (one undo step for model changes)
    m = project.model  # shared model
    if m.part_by_designator("PLC1"):  # already loaded
        return  # do not duplicate
    plc = build_fc1_plc()  # PLC program
    scene = build_fc1_scene()  # cell
    project.undo.begin_macro("Load Factory test cell FC-1 template")  # one undo step
    try:  # always close the macro
        if not m.brief:  # no brief yet
            m.brief = "Factory test cell FC-1: conveyor with operator panel, PLC, photo-eyes and proximity sensor, metal reject pusher, conveyor motor on a custom driver PCB (Modbus RTU), pick-and-place arm and operator touchscreen."  # brief
        project.cmd_add_part(Part("part-plc1", "PLC1", "Axiom PLC simulator (OpenPLC-compatible program)", props={"plc": PLC_FILE}), "plc")  # the PLC
        for name, _, addr, comment, _ in FC1_TAGS:  # addressed tags become shared signals
            if addr and m.signal_by_name(name) is None:  # new signal
                kind = "analog" if addr[2] == "W" else "digital"  # word or bit
                m.add_signal(Signal(f"sig-{name.lower()}", name, kind, comment))  # shared object
        for i, (title, src, dst, kind, carrier) in enumerate(FC1_LINKS, start=1):  # link map
            m.add_link(Link(f"link-fc1-{i}", src, dst, kind, f"{title}: {carrier}"))  # link record
    finally:  # always
        project.undo.end_macro()  # close the undo step
    plc.save(project.path(PLC_FILE))  # PLC file
    save_scene(scene, project.path(SCENE_FILE))  # scene file
    from ..engines.wiring import WIRING_FILE, save_project_wiring  # electrical model
    if not project.path(WIRING_FILE).exists():  # never overwrite a drawing the user already has
        save_project_wiring(project, build_fc1_wiring())  # control wiring for the I/O mapping
    m.files["plc_project"] = PLC_FILE  # register the file role
    m.files["factory_scene"] = SCENE_FILE  # register the file role
    sess = _SESSIONS.get(project)  # live session, if any
    if sess is not None:  # reload it
        sess.reload()  # read the new files


def save_scene(scene: fs.Scene, path: Path) -> Path:  # write a scene file
    import json  # JSON
    import os  # atomic replace
    path = Path(path)  # accept strings
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    tmp = path.with_suffix(".tmp")  # temp file
    tmp.write_text(json.dumps(scene.to_dict(), indent=2), encoding="utf-8")  # write
    os.replace(tmp, path)  # swap in
    return path  # where


def load_scene(path: Path) -> fs.Scene:  # read a scene file
    import json  # JSON
    return fs.Scene.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))  # build


# ---- the session shared by the PLC, Factory and Links workspaces --------------

class CellSession:  # one PLC project, scene, runtime and comms per open Axiom project
    """Owns the live objects so every workspace sees the same PLC and scene."""  # class purpose

    def __init__(self, project: Any) -> None:  # load from the project folder
        self.project = project  # Axiom project
        self.plc = PlcProject()  # PLC program
        self.scene = fs.Scene()  # factory scene
        self.runtime = PlcRuntime(self.plc)  # simulator
        self.cosim: fs.CoSim | None = None  # running co-simulation
        self.driver: MotorDriverModel | None = None  # motor driver model
        self.modbus_server: modbus.ModbusTcpServer | None = None  # HMI link
        self.modbus_bridge: modbus.PlcModbusBridge | None = None  # image <-> tables
        self.opcua = None  # OPC UA server
        self.listeners: list = []  # callables() when files reload
        self.animating = False  # True while the factory view drives the simulated clock
        self.pacer: RealTimePacer | None = None  # wall-clock pacing of the co-simulation (None = not paced)
        self.speed = 1.0  # 1.0 real time, 0.5 slower, 2.0 faster, 0 = as fast as possible
        self.link = hw_link.HardwareLink()  # hardware link (simulation only until connected)
        self.physics = True  # rigid-body physics (Bullet in Panda3D) when installed; False = 2D kinematic model
        self.reload()  # read files

    def apply_physics(self) -> bool:  # put the scene on physics or on the 2D model as chosen; True when physics is running
        ok = self.scene.enable_physics(self.physics)  # switch (False when the engine is missing)
        return self.physics and ok  # what is in use

    def reload(self) -> None:  # read the PLC and scene files
        plc_path = self.project.path(PLC_FILE)  # PLC file
        scene_path = self.project.path(SCENE_FILE)  # scene file
        self.plc = PlcProject.load(plc_path) if plc_path.exists() else PlcProject()  # PLC
        self.scene = load_scene(scene_path) if scene_path.exists() else fs.Scene()  # scene
        self.runtime = PlcRuntime(self.plc)  # fresh simulator
        self.cosim = None  # not running
        ep_path = self.project.path(LINK_FILE)  # saved connection settings
        if ep_path.exists() and not self.link.active:  # load them (never while connected)
            import json  # JSON
            known = set(hw_link.Endpoint.__dataclass_fields__)  # accepted keys
            self.link.endpoint = hw_link.Endpoint(**{k: v for k, v in json.loads(ep_path.read_text(encoding="utf-8")).items() if k in known})  # settings
        self.link.io_map = self.load_io_map()  # mapping for the hardware link
        for fn in list(self.listeners):  # tell workspaces
            fn()  # refresh

    def save(self) -> None:  # write both files
        self.plc.save(self.project.path(PLC_FILE))  # PLC
        save_scene(self.scene, self.project.path(SCENE_FILE))  # scene
        self.project.model.files["plc_project"] = PLC_FILE  # register
        self.project.model.files["factory_scene"] = SCENE_FILE  # register

    # ---- hardware link -----------------------------------------------------
    def wiring_refs(self) -> dict[str, str]:  # signal -> electrical drawing reference
        from ..engines.wiring import WIRING_FILE, Wiring  # electrical model
        path = self.project.path(WIRING_FILE)  # wiring file
        return hw_link.wiring_references(Wiring.load(path)) if path.exists() else {}  # references or none

    def default_io_map(self, proto: str | None = None) -> hw_link.IoMap:  # mapping built from the scene, the PLC tags and the drawing
        plc_tags = {t.name: (t.address, t.type) for t in self.plc.tags}  # PLC side
        return hw_link.build_io_map(proto or self.link.endpoint.protocol, self.scene.tag_list(), plc_tags, self.wiring_refs())  # rows

    def load_io_map(self) -> hw_link.IoMap:  # saved mapping, or a fresh default
        path = self.project.path(hw_link.IO_MAP_FILE)  # file
        if path.exists():  # saved
            m = hw_link.IoMap.load(path)  # read
            refs = self.wiring_refs()  # drawing may have changed
            for p in m.points:  # refresh the drawing column
                p.wiring = refs.get(p.tag, p.wiring)  # current reference
            return m  # mapping
        return self.default_io_map()  # default

    def save_io_map(self) -> Path:  # write the mapping and the connection settings (no passwords exist in them)
        import json  # JSON
        from dataclasses import asdict  # record -> dict
        ep = self.project.path(LINK_FILE)  # settings file
        ep.parent.mkdir(parents=True, exist_ok=True)  # folder
        ep.write_text(json.dumps(asdict(self.link.endpoint), indent=2), encoding="utf-8")  # settings
        return self.link.io_map.save(self.project.path(hw_link.IO_MAP_FILE))  # mapping file

    def start_cosim(self) -> Any:  # compile, start the PLC and link it to the scene (or let real hardware drive it)
        if self.link.mode in ("hil", "monitor") and self.link.active:  # real hardware in charge
            self.scene.reset()  # fresh scene
            self.apply_physics()  # physics or 2D model
            self.cosim = hw_link.LinkCoSim(self.scene, self.link)  # scene driven by the link
            self.pacer = RealTimePacer(self.cosim.tick, self.cosim.tick_ms, 1.0)  # real hardware runs in real time only
            return _LinkStart()  # nothing to compile here
        result = self.runtime.start()  # compile and RUN
        if not result.ok:  # errors
            return result  # caller shows them
        self.scene.reset()  # fresh scene
        self.apply_physics()  # physics or 2D model (rebuilds the bodies from the layout)
        self.driver = MotorDriverModel()  # driver on RS-485
        extra = [self.driver, self._comms_tick]  # per-tick extras
        self.cosim = fs.CoSim(self.scene, self.runtime, extra)  # link
        self.pacer = RealTimePacer(self.cosim.tick, self.runtime.base_ms, self.speed or 1.0) if self.speed else None  # real-time pacing
        return result  # success

    def disconnect_hardware(self) -> None:  # Disconnect button (any workspace) and STOP ALL
        was = self.link.active  # linked?
        self.link.disconnect()  # safe values, close
        if was and isinstance(self.cosim, hw_link.LinkCoSim):  # the scene was driven by hardware
            self.stop_cosim()  # stop it

    def advance(self, wall_s: float) -> int:  # move the co-simulation on: paced to the wall clock, or wall_s of simulated time when not paced
        if self.cosim is None:  # not running
            return 0  # nothing
        if self.pacer is not None:  # real-time mode
            return self.pacer.pump()  # every tick due by now
        before = self.runtime.scans  # scans so far
        self.cosim.run(max(wall_s, 0.5))  # fast mode: at least half a simulated second per frame
        if isinstance(self.cosim, hw_link.LinkCoSim):  # no PLC scans counted here
            return 0  # ticks are scene steps
        return self.runtime.scans - before  # scans run

    def set_speed(self, speed: float) -> None:  # change the pacing while running (0 = fast)
        self.speed = speed  # remember
        if isinstance(self.cosim, hw_link.LinkCoSim):  # real hardware: always real time
            return  # unchanged
        if self.cosim is not None:  # running: new pacer from now
            self.pacer = RealTimePacer(self.cosim.tick, self.runtime.base_ms, speed) if speed else None  # restart pacing

    def stop_cosim(self) -> None:  # stop everything
        if isinstance(self.cosim, hw_link.LinkCoSim):  # hardware drove the scene
            self.link.values.clear()  # forget live values
        self.runtime.stop()  # PLC to STOP
        self.cosim = None  # unlink
        self.pacer = None  # no pacing

    def _comms_tick(self, cosim: fs.CoSim, dt: float) -> None:  # keep comms servers in step with the PLC
        if self.modbus_bridge is not None:  # HMI link on
            self.modbus_bridge.sync()  # image -> tables
        if self.opcua is not None:  # OPC UA on
            values = {t.name: self.runtime.read(t.name) for t in self.plc.tags if t.type in ("BOOL", "INT", "DINT", "REAL")}  # tag values
            self.opcua.publish(values)  # publish

    def start_modbus(self, port: int = 5020) -> int:  # Modbus TCP server for the touchscreen
        if self.modbus_server is None:  # not running
            store = modbus.DataStore()  # tables
            self.modbus_server = modbus.ModbusTcpServer(store, "127.0.0.1", port).start()  # serve
            self.modbus_bridge = modbus.PlcModbusBridge(self.runtime, store)  # link to the PLC image
        return self.modbus_server.port  # bound port

    def stop_modbus(self) -> None:  # stop the Modbus server
        if self.modbus_server is not None:  # running
            self.modbus_server.stop()  # stop
        self.modbus_server = self.modbus_bridge = None  # forget

    def stop_all(self) -> None:  # stop servers and the PLC (window closing)
        self.stop_modbus()  # Modbus
        if self.opcua is not None:  # OPC UA
            self.opcua.stop()  # stop
            self.opcua = None  # forget
        self.link.disconnect()  # hardware link (safe values first)
        self.stop_cosim()  # PLC


class _LinkStart:  # start_cosim result when real hardware drives the scene
    ok = True  # nothing to compile
    problems: list = []  # no problems


_SESSIONS: "weakref.WeakKeyDictionary[Any, CellSession]" = weakref.WeakKeyDictionary()  # project -> session


def session_for(project: Any) -> CellSession:  # the shared session of a project
    sess = _SESSIONS.get(project)  # existing
    if sess is None:  # first use
        sess = CellSession(project)  # create
        _SESSIONS[project] = sess  # remember
    return sess  # shared
