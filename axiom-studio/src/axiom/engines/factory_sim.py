"""Factory scene simulator: conveyors, emitters, sensors, pushers, bins, light towers and a pick-and-place arm.

A top-down 2D kinematic model (metres, seconds) in the spirit of Open Industry Project and
Factory I/O, driven by PLC tags. Limits: no rigid-body physics (boxes slide, queue and get
pushed, they do not tip or bounce); sensors are ideal (no noise, no response delay unless set);
the 3D view is generated from this 2D layout.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import math  # arm angles
from dataclasses import asdict, dataclass, field  # records
from typing import Any  # generic values

FIDELITY = "Low"  # fidelity label shown with every result
LIMITS = "2D kinematic model: no tipping, friction or bounce; ideal sensors; motor and cylinder speeds are constant."  # stated limits


@dataclass  # one box moving through the cell
class Box:  # a product
    id: int  # running number
    x: float  # centre x (m)
    y: float  # centre y (m)
    kind: str = "plastic"  # plastic or metal (proximity sensors see metal only)
    size: float = 0.2  # side length (m)
    state: str = "free"  # free, held (by the arm), done (in a bin), dropped (fell off)
    where: str = ""  # bin name when done


@dataclass  # base record for every scene part
class Part:  # anything placed in the scene
    name: str  # unique name
    x: float = 0.0  # position x (m)
    y: float = 0.0  # position y (m)

    kind = "part"  # type name for saving

    def inputs(self) -> dict[str, str]:  # tags this part reads (PLC outputs): role -> tag
        return {}  # none

    def outputs(self) -> dict[str, str]:  # tags this part writes (PLC inputs): role -> tag
        return {}  # none


@dataclass  # straight belt conveyor
class Conveyor(Part):  # moves boxes along +x (or -x reversed)
    length: float = 4.0  # belt length (m), from x to x + length
    width: float = 0.5  # belt width (m), centred on y
    speed: float = 0.3  # full speed (m/s)
    run_tag: str = ""  # BOOL tag that runs the motor (empty = always on)
    speed_tag: str = ""  # INT tag 0..1000 = 0..100 % of full speed (empty = full speed)
    end_stop: bool = False  # a stop plate at the far end holds boxes there

    kind = "conveyor"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {k: v for k, v in (("run", self.run_tag), ("speed", self.speed_tag)) if v}  # set ones

    def on_belt(self, b: Box) -> bool:  # is the box centre on this belt
        return self.x <= b.x <= self.x + self.length and abs(b.y - self.y) <= self.width / 2  # inside the rectangle


@dataclass  # box source
class Emitter(Part):  # drops a new box every period
    period: float = 4.0  # seconds between boxes
    pattern: str = "plastic,metal"  # kinds in turn
    enable_tag: str = ""  # BOOL tag that enables it (empty = always)
    max_boxes: int = 0  # stop after this many (0 = no limit)

    kind = "emitter"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {"enable": self.enable_tag} if self.enable_tag else {}  # optional


@dataclass  # through-beam photo-eye across a conveyor
class PhotoEye(Part):  # TRUE while a box breaks the beam at x
    span: float = 0.6  # beam length across the belt (m), centred on y
    tag: str = ""  # BOOL tag it writes
    invert: bool = False  # TRUE when the beam is clear (light-operated output)

    kind = "photo_eye"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"q": self.tag} if self.tag else {}  # one output


@dataclass  # inductive proximity sensor
class ProximitySensor(Part):  # TRUE while a metal box is within range of its face
    reach: float = 0.25  # sensing distance from (x, y) (m)
    tag: str = ""  # BOOL tag it writes
    metal_only: bool = True  # inductive sensors only see metal

    kind = "proximity"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"q": self.tag} if self.tag else {}  # one output


@dataclass  # pneumatic pusher across a conveyor
class Pusher(Part):  # plate moves from y towards y + direction * stroke
    stroke: float = 0.9  # travel (m)
    plate: float = 0.3  # plate width along x (m)
    direction: int = -1  # +1 pushes towards +y, -1 towards -y
    speed: float = 0.6  # plate speed (m/s)
    extend_tag: str = ""  # BOOL tag that extends it (single-acting valve with spring return)
    extended_tag: str = ""  # BOOL tag: fully out (reed switch)
    retracted_tag: str = ""  # BOOL tag: fully in (reed switch)
    pos: float = 0.0  # current extension (m), state

    kind = "pusher"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {"extend": self.extend_tag} if self.extend_tag else {}  # valve

    def outputs(self) -> dict[str, str]:  # tags written
        return {k: v for k, v in (("extended", self.extended_tag), ("retracted", self.retracted_tag)) if v}  # switches

    def face_y(self) -> float:  # y of the plate face
        return self.y + self.direction * self.pos  # moves with the stroke


@dataclass  # collection bin
class Bin(Part):  # boxes whose centre enters the rectangle are collected
    w: float = 0.8  # size along x (m)
    h: float = 0.8  # size along y (m)
    count_tag: str = ""  # INT tag: number of boxes collected (a scene counter, not the PLC's)

    kind = "bin"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"count": self.count_tag} if self.count_tag else {}  # optional

    def contains(self, b: Box) -> bool:  # is the box centre inside
        return abs(b.x - self.x) <= self.w / 2 and abs(b.y - self.y) <= self.h / 2  # rectangle test


@dataclass  # stack light
class LightTower(Part):  # shows red/amber/green from PLC outputs
    red_tag: str = ""  # BOOL tag
    amber_tag: str = ""  # BOOL tag
    green_tag: str = ""  # BOOL tag

    kind = "light_tower"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {k: v for k, v in (("red", self.red_tag), ("amber", self.amber_tag), ("green", self.green_tag)) if v}  # set ones


@dataclass  # operator push button or switch on the panel
class Button(Part):  # writes its state to a tag; clicked in the scene or the HMI
    tag: str = ""  # BOOL tag it writes
    normally_closed: bool = False  # NC contact (E-stop, stop buttons)
    latching: bool = False  # stays pressed (E-stop mushroom, selector)
    pressed: bool = False  # current state

    kind = "button"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"q": self.tag} if self.tag else {}  # one output


@dataclass  # two-link pick-and-place arm seen from above
class RobotArm(Part):  # picks a box at pick, places it at place
    pick_x: float = 0.0  # pick point x (m)
    pick_y: float = 0.0  # pick point y (m)
    place_x: float = 0.0  # place point x (m)
    place_y: float = 0.0  # place point y (m)
    link1: float = 0.6  # upper arm length (m)
    link2: float = 0.5  # forearm length (m)
    move_time: float = 1.2  # seconds per move
    grip_time: float = 0.3  # seconds to grip or release
    start_tag: str = ""  # BOOL tag: rising edge starts a cycle
    busy_tag: str = ""  # BOOL tag written while moving
    done_tag: str = ""  # BOOL tag pulsed TRUE at the end of a cycle until start is released
    phase: str = "home"  # home, to_pick, grip, to_place, release, to_home, done
    t: float = 0.0  # time in the current phase
    holding: int = -1  # box id held (-1 none)
    tool_x: float = 0.0  # tool position x (m)
    tool_y: float = 0.0  # tool position y (m)
    _last_start: bool = False  # edge memory

    kind = "robot_arm"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {"start": self.start_tag} if self.start_tag else {}  # start

    def outputs(self) -> dict[str, str]:  # tags written
        return {k: v for k, v in (("busy", self.busy_tag), ("done", self.done_tag)) if v}  # status

    def home(self) -> tuple[float, float]:  # tool home position (arm folded, pointing up)
        return self.x, self.y + 0.3  # near the base

    def joint_angles(self) -> tuple[float, float] | None:  # inverse kinematics for drawing (radians)
        dx, dy = self.tool_x - self.x, self.tool_y - self.y  # target from the base
        d = math.hypot(dx, dy)  # distance
        if d > self.link1 + self.link2 or d < abs(self.link1 - self.link2):  # out of reach
            return None  # unreachable
        c2 = (d * d - self.link1 ** 2 - self.link2 ** 2) / (2 * self.link1 * self.link2)  # cosine of the elbow
        q2 = math.acos(max(-1.0, min(1.0, c2)))  # elbow angle
        q1 = math.atan2(dy, dx) - math.atan2(self.link2 * math.sin(q2), self.link1 + self.link2 * math.cos(q2))  # shoulder angle
        return q1, q2  # angles


PART_TYPES: dict[str, type[Part]] = {c.kind: c for c in (Conveyor, Emitter, PhotoEye, ProximitySensor, Pusher, Bin, LightTower, Button, RobotArm)}  # by type name


class Scene:  # the whole cell
    """Parts, boxes and tag values; step(dt) advances the simulation."""  # class purpose

    def __init__(self, name: str = "Cell") -> None:  # empty scene
        self.name = name  # scene name
        self.parts: dict[str, Part] = {}  # parts by name
        self.boxes: list[Box] = []  # boxes in the scene
        self.tags: dict[str, Any] = {}  # tag values (both directions)
        self.time = 0.0  # simulated seconds
        self.next_id = 1  # next box id
        self.emitted = 0  # boxes created
        self.dropped = 0  # boxes that fell off
        self.collected: dict[str, dict[str, int]] = {}  # bin -> kind -> count
        self._emit_t: dict[str, float] = {}  # emitter -> time since last box

    # ---- editing ----------------------------------------------------------
    def add(self, part: Part) -> Part:  # place a part
        if part.name in self.parts:  # duplicate
            raise ValueError(f"A part called {part.name} already exists")  # refuse
        self.parts[part.name] = part  # store
        return part  # give it back

    def remove(self, name: str) -> Part:  # take a part out
        return self.parts.pop(name)  # removed part

    def of(self, cls: type) -> list:  # parts of one type
        return [p for p in self.parts.values() if isinstance(p, cls)]  # filtered

    def tag_list(self) -> list[tuple[str, str, str, str]]:  # (tag, direction, part, role) for the tag panel
        rows = []  # result
        for p in self.parts.values():  # each part
            for role, tag in p.outputs().items():  # sensors -> PLC inputs
                rows.append((tag, "to PLC", p.name, role))  # row
            for role, tag in p.inputs().items():  # PLC outputs -> actuators
                rows.append((tag, "from PLC", p.name, role))  # row
        return rows  # all tags

    def reset(self) -> None:  # back to the start (Edit mode)
        self.boxes.clear()  # no boxes
        self.time = 0.0  # clock
        self.next_id = 1  # numbering
        self.emitted = self.dropped = 0  # counters
        self.collected.clear()  # bins empty
        self._emit_t.clear()  # emitters restart
        for p in self.parts.values():  # each part
            if isinstance(p, Pusher):  # cylinder
                p.pos = 0.0  # retracted
            if isinstance(p, RobotArm):  # arm
                p.phase, p.t, p.holding = "home", 0.0, -1  # home
                p.tool_x, p.tool_y = p.home()  # tool at home
            if isinstance(p, Button) and not p.latching:  # momentary button
                p.pressed = False  # released
        self._write_sensors()  # outputs match the empty scene

    # ---- simulation -------------------------------------------------------
    def _tag(self, name: str, default: Any = False) -> Any:  # read a tag (actuator input)
        return self.tags.get(name, default) if name else default  # value

    def step(self, dt: float) -> None:  # advance by dt seconds
        self.time += dt  # clock
        self._emitters(dt)  # new boxes
        self._pushers(dt)  # cylinder plates
        self._conveyors(dt)  # belts
        self._arms(dt)  # robot
        self._settle()  # bins and falls
        self._write_sensors()  # sensor outputs

    def _emitters(self, dt: float) -> None:  # create boxes
        for e in self.of(Emitter):  # each emitter
            if e.enable_tag and not self._tag(e.enable_tag):  # disabled
                continue  # skip
            if e.max_boxes and self.emitted >= e.max_boxes:  # limit reached
                continue  # skip
            self._emit_t[e.name] = self._emit_t.get(e.name, e.period) + dt  # time since last (first box at once)
            if self._emit_t[e.name] < e.period:  # not yet
                continue  # wait
            if any(abs(b.x - e.x) < 0.3 and abs(b.y - e.y) < 0.3 for b in self.boxes if b.state == "free"):  # spot taken
                continue  # wait for space
            kinds = [k.strip() for k in e.pattern.split(",") if k.strip()] or ["plastic"]  # pattern
            kind = kinds[self.emitted % len(kinds)]  # next kind
            self.boxes.append(Box(self.next_id, e.x, e.y, kind))  # new box
            self.next_id += 1  # numbering
            self.emitted += 1  # count
            self._emit_t[e.name] = 0.0  # restart the period

    def _pushers(self, dt: float) -> None:  # move plates and push boxes
        for p in self.of(Pusher):  # each pusher
            target = p.stroke if self._tag(p.extend_tag) else 0.0  # where the plate goes
            step = p.speed * dt  # travel this tick
            p.pos = min(target, p.pos + step) if p.pos < target else max(target, p.pos - step)  # move
            face = p.face_y()  # plate face
            for b in self.boxes:  # boxes in front of the plate
                if b.state != "free" or abs(b.x - p.x) > (p.plate + b.size) / 2:  # not in the plate's band
                    continue  # skip
                near = b.y - p.direction * b.size / 2  # box edge facing the plate
                if p.direction < 0 and near > face and b.y < p.y:  # plate passed the edge (pushing -y)
                    b.y = face - b.size / 2  # pushed
                elif p.direction > 0 and near < face and b.y > p.y:  # plate passed the edge (pushing +y)
                    b.y = face + b.size / 2  # pushed

    def _conveyors(self, dt: float) -> None:  # move boxes on belts, queueing behind each other
        for c in self.of(Conveyor):  # each belt
            on = bool(self._tag(c.run_tag, False)) if c.run_tag else True  # motor on?
            pct = (self._tag(c.speed_tag, 1000) / 1000.0) if c.speed_tag else 1.0  # speed fraction
            v = c.speed * max(0.0, min(1.0, pct)) if on else 0.0  # belt speed
            if v == 0:  # stopped
                continue  # nothing moves
            riders = sorted((b for b in self.boxes if b.state == "free" and c.on_belt(b)), key=lambda b: -b.x)  # front box first
            front_limit = c.x + c.length - (riders[0].size / 2 if riders else 0) if c.end_stop else math.inf  # end stop
            for b in riders:  # each box, front first
                nx = min(b.x + v * dt, front_limit)  # move, but not past the box ahead or the stop
                b.x = max(b.x, nx)  # never backwards
                front_limit = b.x - b.size  # the next box queues behind this one

    def _arms(self, dt: float) -> None:  # pick-and-place state machine
        for a in self.of(RobotArm):  # each arm
            start = bool(self._tag(a.start_tag))  # start input
            rising = start and not a._last_start  # edge
            a._last_start = start  # remember
            a.t += dt  # time in phase
            hx, hy = a.home()  # home point
            if a.phase == "home":  # waiting
                a.tool_x, a.tool_y = hx, hy  # parked
                if rising:  # go
                    a.phase, a.t = "to_pick", 0.0  # move to pick
            elif a.phase == "to_pick":  # moving to the pick point
                self._lerp(a, (hx, hy), (a.pick_x, a.pick_y))  # tool path
                if a.t >= a.move_time:  # arrived
                    a.phase, a.t = "grip", 0.0  # grip
            elif a.phase == "grip":  # closing the gripper
                if a.t >= a.grip_time:  # gripped
                    box = min((b for b in self.boxes if b.state == "free"), key=lambda b: math.hypot(b.x - a.pick_x, b.y - a.pick_y), default=None)  # nearest box
                    if box is not None and math.hypot(box.x - a.pick_x, box.y - a.pick_y) < 0.2:  # close enough
                        box.state, a.holding = "held", box.id  # picked
                    a.phase, a.t = "to_place", 0.0  # move (empty-handed if nothing was there)
            elif a.phase == "to_place":  # carrying
                self._lerp(a, (a.pick_x, a.pick_y), (a.place_x, a.place_y))  # tool path
                if a.t >= a.move_time:  # arrived
                    a.phase, a.t = "release", 0.0  # release
            elif a.phase == "release":  # opening the gripper
                if a.t >= a.grip_time:  # released
                    for b in self.boxes:  # the held box
                        if b.id == a.holding:  # found
                            b.state = "free"  # dropped at the place point
                    a.holding = -1  # empty
                    a.phase, a.t = "to_home", 0.0  # go home
            elif a.phase == "to_home":  # returning
                self._lerp(a, (a.place_x, a.place_y), (hx, hy))  # tool path
                if a.t >= a.move_time:  # home
                    a.phase, a.t = "done", 0.0  # signal done
            elif a.phase == "done":  # done until start is released
                if not start:  # handshake complete
                    a.phase, a.t = "home", 0.0  # ready
            for b in self.boxes:  # carried box follows the tool
                if b.id == a.holding:  # held
                    b.x, b.y = a.tool_x, a.tool_y  # follow

    def _lerp(self, a: RobotArm, p0: tuple[float, float], p1: tuple[float, float]) -> None:  # straight tool path
        f = min(1.0, a.t / a.move_time) if a.move_time > 0 else 1.0  # progress
        f = f * f * (3 - 2 * f)  # smooth start and stop
        a.tool_x, a.tool_y = p0[0] + (p1[0] - p0[0]) * f, p0[1] + (p1[1] - p0[1]) * f  # position

    def _settle(self) -> None:  # bins collect, unsupported boxes fall
        conveyors = self.of(Conveyor)  # belts
        bins = self.of(Bin)  # bins
        for b in self.boxes:  # each box
            if b.state != "free":  # held, done or dropped
                continue  # skip
            for bn in bins:  # each bin
                if bn.contains(b):  # inside
                    b.state, b.where = "done", bn.name  # collected
                    per = self.collected.setdefault(bn.name, {})  # counts
                    per[b.kind] = per.get(b.kind, 0) + 1  # count it
                    break  # one bin
            else:  # not in a bin
                if not any(c.on_belt(b) for c in conveyors) and not self._near_emitter(b):  # nothing below it
                    b.state = "dropped"  # fell off
                    self.dropped += 1  # count
        self.boxes = [b for b in self.boxes if b.state in ("free", "held")]  # keep active boxes only

    def _near_emitter(self, b: Box) -> bool:  # boxes appear on top of the emitter
        return any(abs(b.x - e.x) < 0.15 and abs(b.y - e.y) < 0.15 for e in self.of(Emitter))  # close to one

    def _write_sensors(self) -> None:  # sensor and status outputs into tags
        for p in self.parts.values():  # each part
            if isinstance(p, PhotoEye) and p.tag:  # photo-eye
                blocked = any(b.state != "done" and abs(b.x - p.x) <= b.size / 2 and abs(b.y - p.y) <= p.span / 2 for b in self.boxes)  # beam broken
                self.tags[p.tag] = (not blocked) if p.invert else blocked  # output
            elif isinstance(p, ProximitySensor) and p.tag:  # proximity
                self.tags[p.tag] = any(math.hypot(b.x - p.x, b.y - p.y) <= p.reach + b.size / 2 and (b.kind == "metal" or not p.metal_only) for b in self.boxes if b.state == "free")  # in range
            elif isinstance(p, Pusher):  # reed switches
                if p.extended_tag:  # fully out
                    self.tags[p.extended_tag] = p.pos >= p.stroke - 1e-6  # output
                if p.retracted_tag:  # fully in
                    self.tags[p.retracted_tag] = p.pos <= 1e-6  # output
            elif isinstance(p, Bin) and p.count_tag:  # bin counter
                self.tags[p.count_tag] = sum(self.collected.get(p.name, {}).values())  # output
            elif isinstance(p, Button) and p.tag:  # operator button
                self.tags[p.tag] = (not p.pressed) if p.normally_closed else p.pressed  # contact state
            elif isinstance(p, RobotArm):  # arm status
                if p.busy_tag:  # busy
                    self.tags[p.busy_tag] = p.phase not in ("home", "done")  # moving
                if p.done_tag:  # done
                    self.tags[p.done_tag] = p.phase == "done"  # finished

    # ---- save, load and export --------------------------------------------
    def to_dict(self) -> dict:  # JSON-ready layout (no run state)
        parts = []  # part records
        for p in self.parts.values():  # each part
            d = {k: v for k, v in asdict(p).items() if not k.startswith("_") and k not in ("pos", "phase", "t", "holding", "tool_x", "tool_y")}  # layout fields only
            d["kind"] = p.kind  # type name
            parts.append(d)  # store
        return {"format": "axiom-factory", "version": 1, "name": self.name, "parts": parts}  # scene

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict) -> "Scene":  # rebuild a scene
        s = cls(data.get("name", "Cell"))  # new scene
        for d in data.get("parts", []):  # each part
            d = dict(d)  # copy
            kind = d.pop("kind")  # type
            s.add(PART_TYPES[kind](**d))  # build and add
        s.reset()  # initial state
        return s  # finished

    def freecad_macro(self) -> str:  # Python for FreeCAD that builds the cell as simple solids ("send to FreeCAD")
        lines = ["# Generated by Axiom Studio: factory cell layout as simple solids (mm)", "import FreeCAD as App, Part", "doc = App.newDocument('" + self.name.replace("'", "") + "')"]  # header
        def box(name: str, x: float, y: float, z: float, l: float, w: float, h: float) -> None:  # one solid
            lines.append(f"o = doc.addObject('Part::Box', '{name}'); o.Length = {l * 1000:.1f}; o.Width = {w * 1000:.1f}; o.Height = {h * 1000:.1f}; o.Placement.Base = App.Vector({x * 1000:.1f}, {y * 1000:.1f}, {z * 1000:.1f})")  # FreeCAD box
        for p in self.parts.values():  # each part
            if isinstance(p, Conveyor):  # belt at 0.8 m working height
                box(p.name, p.x, p.y - p.width / 2, 0.0, p.length, p.width, 0.8)  # frame and belt
            elif isinstance(p, Bin):  # bin
                box(p.name, p.x - p.w / 2, p.y - p.h / 2, 0.0, p.w, p.h, 0.5)  # tub
            elif isinstance(p, Pusher):  # cylinder body
                box(p.name, p.x - 0.1, p.y - (0.4 if p.direction > 0 else 0.0), 0.8, 0.2, 0.4, 0.15)  # body
            elif isinstance(p, (PhotoEye, ProximitySensor)):  # sensor
                box(p.name, p.x - 0.03, p.y - 0.03, 0.8, 0.06, 0.06, 0.1)  # small block
            elif isinstance(p, RobotArm):  # arm pedestal
                box(p.name, p.x - 0.15, p.y - 0.15, 0.0, 0.3, 0.3, 0.9)  # pedestal
            elif isinstance(p, LightTower):  # stack light
                box(p.name, p.x - 0.05, p.y - 0.05, 0.0, 0.1, 0.1, 1.8)  # column
        lines.append("doc.recompute()")  # rebuild
        return "\n".join(lines) + "\n"  # macro text


# ======================================================================
# Co-simulation: PLC runtime <-> scene
# ======================================================================


class CoSim:  # runs the PLC and the scene on one clock
    """Scene sensor tags go to PLC inputs; PLC outputs drive scene actuators. Tags are matched by name."""  # class purpose

    def __init__(self, scene: Scene, runtime: Any, extra: list | None = None) -> None:  # link both sides
        self.scene = scene  # factory scene
        self.runtime = runtime  # PlcRuntime (already started)
        self.extra = extra or []  # extra callables(cosim, dt) per tick (drives, Modbus links, OPC UA)
        self.map_in: dict[str, str] = {}  # scene tag -> PLC input address
        self.map_out: dict[str, str] = {}  # scene tag -> PLC output address
        self.unmapped: list[str] = []  # scene tags with no PLC tag of the same name
        self.remap()  # build the maps

    def remap(self) -> None:  # match scene tags to PLC tags by name
        self.map_in.clear()  # reset
        self.map_out.clear()  # reset
        self.unmapped.clear()  # reset
        project = self.runtime.project  # PLC project
        for tag, direction, _, _ in self.scene.tag_list():  # each scene tag
            t = project.tag(tag)  # same-name PLC tag
            if t is None or not t.address:  # no addressed PLC tag
                self.unmapped.append(tag)  # report it
                continue  # skip
            (self.map_in if direction == "to PLC" else self.map_out)[tag] = t.address  # map it

    def tick(self) -> bool:  # one PLC scan and the matching scene step
        for tag, addr in self.map_in.items():  # sensors -> PLC inputs
            self.runtime.set_input(addr, self.scene.tags.get(tag, False))  # write the input image
        ok = self.runtime.scan()  # PLC scan
        for tag, addr in self.map_out.items():  # PLC outputs -> actuators
            self.scene.tags[tag] = self.runtime.get_output(addr)  # read the output image
        dt = self.runtime.base_ms / 1000.0  # seconds per tick
        self.scene.step(dt)  # move the scene
        for fn in self.extra:  # drives, comms links
            fn(self, dt)  # run
        return ok  # False when the PLC stopped or faulted

    def run(self, seconds: float) -> None:  # run for a while (stops early on a PLC fault)
        ticks = int(round(seconds * 1000 / self.runtime.base_ms))  # number of ticks
        for _ in range(ticks):  # each tick
            if not self.tick():  # fault or stop
                break  # stop
