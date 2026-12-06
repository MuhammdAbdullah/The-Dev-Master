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

BELT_Z = 0.8  # belt top height above the floor (m), a common working height; shared by the 3D view and the physics world
MASS_KG = {"plastic": 0.5, "metal": 2.0}  # box mass by kind, for the scale (placeholder values)
FIDELITY = "Low"  # fidelity label of the 2D kinematic model
LIMITS = "2D kinematic model: no tipping, friction or bounce; ideal sensors; motor and cylinder speeds are constant."  # stated limits of the 2D model


@dataclass  # one box moving through the cell
class Box:  # a product
    id: int  # running number
    x: float  # centre x (m)
    y: float  # centre y (m)
    kind: str = "plastic"  # plastic or metal (proximity sensors see metal only)
    size: float = 0.2  # side length (m)
    state: str = "free"  # free, held (by the arm), done (in a bin), dropped (fell off)
    where: str = ""  # bin name when done
    h: float = 0.0  # height (m); 0 = a cube of side size
    z: float = 0.0  # centre height above the floor (m); set by the physics engine (0 in the 2D model)
    quat: tuple = (1.0, 0.0, 0.0, 0.0)  # orientation (w, x, y, z) from the physics engine; upright in the 2D model

    def height(self) -> float:  # real height of the box (m)
        return self.h if self.h > 0 else self.size  # cube when no height is set


@dataclass  # base record for every scene part
class Part:  # anything placed in the scene
    name: str  # unique name
    x: float = 0.0  # position x (m)
    y: float = 0.0  # position y (m)
    z: float = 0.0  # level above the standard height (m): raises the part in 3D and in physics (the 2D model ignores it)

    kind = "part"  # type name for saving

    def inputs(self) -> dict[str, str]:  # tags this part reads (PLC outputs): role -> tag
        return {}  # none

    def outputs(self) -> dict[str, str]:  # tags this part writes (PLC inputs): role -> tag
        return {}  # none


@dataclass  # straight belt conveyor
class Conveyor(Part):  # moves boxes along +x or +y (reversible), with an optional motor ramp
    length: float = 4.0  # belt length (m), from the start point along the axis
    width: float = 0.5  # belt width (m), centred on the axis line
    speed: float = 0.3  # full speed (m/s)
    run_tag: str = ""  # BOOL tag that runs the motor (empty = always on)
    speed_tag: str = ""  # INT tag 0..1000 = 0..100 % of full speed (empty = full speed)
    end_stop: bool = False  # a stop plate at the far end holds boxes there
    axis: str = "x"  # "x": belt runs from (x, y) towards +x; "y": towards +y
    reverse_tag: str = ""  # BOOL tag: run backwards (motor reversing contactor)
    accel: float = 0.0  # seconds from stop to full speed (0 = instant, like the old model)
    speed_fb_tag: str = ""  # INT tag written: actual belt speed 0..1000 (drive feedback)
    v: float = 0.0  # actual belt speed (m/s, signed), state

    kind = "conveyor"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {k: v for k, v in (("run", self.run_tag), ("speed", self.speed_tag), ("reverse", self.reverse_tag)) if v}  # set ones

    def outputs(self) -> dict[str, str]:  # tags written
        return {"speed_fb": self.speed_fb_tag} if self.speed_fb_tag else {}  # optional feedback

    def along(self, x: float, y: float) -> tuple[float, float]:  # (distance along the belt, offset across it)
        return (x - self.x, y - self.y) if self.axis == "x" else (y - self.y, x - self.x)  # belt coordinates

    def point(self, s: float, d: float = 0.0) -> tuple[float, float]:  # belt coordinates -> scene x, y
        return (self.x + s, self.y + d) if self.axis == "x" else (self.x + d, self.y + s)  # scene point

    def on_belt(self, b: Box) -> bool:  # is the box centre on this belt
        s, d = self.along(b.x, b.y)  # belt coordinates
        return 0 <= s <= self.length and abs(d) <= self.width / 2  # inside the rectangle


@dataclass  # box source
class Emitter(Part):  # drops a new box every period
    period: float = 4.0  # seconds between boxes
    pattern: str = "plastic,metal"  # kinds in turn
    enable_tag: str = ""  # BOOL tag that enables it (empty = always)
    max_boxes: int = 0  # stop after this many (0 = no limit)
    box_size: float = 0.2  # side of the boxes it makes (m)
    box_height: float = 0.0  # height of the boxes (m); 0 = cubes, more than box_size = tall boxes that can tip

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


@dataclass  # capacitive proximity sensor
class CapacitiveSensor(ProximitySensor):  # like the inductive sensor, but sees every material
    reach: float = 0.15  # shorter sensing distance (m)
    metal_only: bool = False  # sees plastic and metal

    kind = "capacitive"  # type name


@dataclass  # analog distance sensor (ultrasonic or laser time-of-flight)
class DistanceSensor(Part):  # measures the distance to the first box along its beam
    heading: float = -90.0  # beam direction in degrees (0 = +x, 90 = +y)
    range_max: float = 1.0  # full-scale range (m); nothing seen reads full scale
    tag: str = ""  # INT tag written: 0..1000 = 0..range_max
    noise: float = 0.0  # +/- error as a fraction of full scale (0 = ideal)

    kind = "distance"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"value": self.tag} if self.tag else {}  # one analog output

    def measure(self, boxes: list[Box]) -> float:  # distance to the nearest box along the beam (m)
        dx, dy = math.cos(math.radians(self.heading)), math.sin(math.radians(self.heading))  # beam direction
        best = self.range_max  # nothing seen
        for b in boxes:  # each box (axis-aligned square)
            if b.state not in ("free", "held"):  # gone
                continue  # skip
            lo, hi = 0.0, self.range_max  # slab method: ray against the square
            for o, d, c in ((self.x, dx, b.x), (self.y, dy, b.y)):  # x slab, then y slab
                if abs(d) < 1e-12:  # beam parallel to this slab
                    if abs(o - c) > b.size / 2:  # outside it
                        lo, hi = 1.0, 0.0  # no hit
                    continue  # next slab
                t1, t2 = (c - b.size / 2 - o) / d, (c + b.size / 2 - o) / d  # entry and exit
                lo, hi = max(lo, min(t1, t2)), min(hi, max(t1, t2))  # overlap
            if lo <= hi and lo < best:  # hit, nearer than before
                best = lo  # remember
        return best  # metres


@dataclass  # vision / colour sensor looking down at the belt
class VisionSensor(Part):  # reports the kind of box under it as a number
    reach: float = 0.15  # field of view radius (m)
    tag: str = ""  # INT tag written: 0 nothing, 1 plastic, 2 metal
    codes: str = "plastic=1,metal=2"  # kind -> code table

    kind = "vision"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"code": self.tag} if self.tag else {}  # one output

    def code_for(self, kind: str) -> int:  # code of a box kind
        for item in self.codes.split(","):  # each pair
            k, _, v = item.partition("=")  # kind and number
            if k.strip() == kind:  # match
                return int(v)  # code
        return 9  # unknown kind


@dataclass  # weighing platform under a belt
class Scale(Part):  # load cell: total mass of boxes on the platform
    w: float = 0.4  # size along x (m)
    h: float = 0.5  # size along y (m)
    tag: str = ""  # INT tag written: grams

    kind = "scale"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"grams": self.tag} if self.tag else {}  # one output


@dataclass  # incremental encoder on a conveyor's drive roller
class Encoder(Part):  # counts belt travel
    conveyor: str = ""  # name of the conveyor it measures
    ppm: float = 1000.0  # pulses per metre of belt travel
    tag: str = ""  # INT tag written: counter, wraps like a 16-bit PLC counter
    count: float = 0.0  # pulses so far, state

    kind = "encoder"  # type name

    def outputs(self) -> dict[str, str]:  # tags written
        return {"count": self.tag} if self.tag else {}  # one output


@dataclass  # pop-up stopper blade in a belt
class Stopper(Part):  # holds boxes at x (or y on a y-belt) while it is up
    up_tag: str = ""  # BOOL tag: blade up (empty = always up)
    normally_up: bool = True  # spring-up blade: up when the tag is FALSE, down when TRUE
    up: bool = True  # blade state

    kind = "stopper"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {"up": self.up_tag} if self.up_tag else {}  # one input


@dataclass  # servo or stepper linear axis with a gripper (one axis of a gantry)
class LinearAxis(Part):  # carriage moves along the axis to a target position with a trapezoid profile
    axis: str = "x"  # direction of travel from (x, y)
    stroke: float = 1.5  # travel (m)
    vmax: float = 0.5  # top speed (m/s)
    acc: float = 1.0  # acceleration and deceleration (m/s2)
    enable_tag: str = ""  # BOOL tag: drive enabled (empty = always)
    target_tag: str = ""  # INT tag read: target position in mm
    pos_tag: str = ""  # INT tag written: actual position in mm
    in_pos_tag: str = ""  # BOOL tag written: at the target and stopped
    grip_tag: str = ""  # BOOL tag read: close the gripper on the carriage
    pos: float = 0.0  # actual position (m), state
    vel: float = 0.0  # actual speed (m/s), state
    holding: int = -1  # box id held (-1 none), state

    kind = "linear_axis"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {k: v for k, v in (("enable", self.enable_tag), ("target", self.target_tag), ("grip", self.grip_tag)) if v}  # set ones

    def outputs(self) -> dict[str, str]:  # tags written
        return {k: v for k, v in (("pos", self.pos_tag), ("in_pos", self.in_pos_tag)) if v}  # set ones

    def carriage(self) -> tuple[float, float]:  # carriage centre in the scene
        return (self.x + self.pos, self.y) if self.axis == "x" else (self.x, self.y + self.pos)  # point

    def move(self, target: float, dt: float) -> None:  # one step of a trapezoid move (time-optimal, no jerk limit)
        target = max(0.0, min(self.stroke, target))  # inside the stroke
        err = target - self.pos  # distance to go
        if abs(err) < 1e-6 and abs(self.vel) < 1e-6:  # arrived
            self.pos, self.vel = target, 0.0  # snap
            return  # done
        stop_dist = self.vel * self.vel / (2 * self.acc) if self.acc > 0 else 0.0  # braking distance
        want = math.copysign(self.vmax, err)  # cruise towards the target
        if abs(err) <= stop_dist + 1e-9 and self.vel * err > 0:  # time to brake
            want = 0.0  # slow down
        dv = self.acc * dt  # speed change this step
        self.vel = min(want, self.vel + dv) if want > self.vel else max(want, self.vel - dv)  # ramp
        step = self.vel * dt  # travel
        if (err > 0 and step >= err) or (err < 0 and step <= err):  # would overshoot
            self.pos, self.vel = target, 0.0  # land on the target
        else:  # still moving
            self.pos += step  # travel


@dataclass  # SCARA-type pick-and-place arm (two revolute joints and a vertical quill)
class RobotArm(Part):  # picks a box at pick, places it at place
    pick_x: float = 0.0  # pick point x (m)
    pick_y: float = 0.0  # pick point y (m)
    place_x: float = 0.0  # place point x (m)
    place_y: float = 0.0  # place point y (m)
    link1: float = 0.6  # upper arm length (m)
    link2: float = 0.5  # forearm length (m)
    move_time: float = 1.2  # minimum seconds per move
    grip_time: float = 0.3  # seconds to lower, grip or release, and lift
    start_tag: str = ""  # BOOL tag: rising edge starts a cycle
    busy_tag: str = ""  # BOOL tag written while moving
    done_tag: str = ""  # BOOL tag pulsed TRUE at the end of a cycle until start is released
    fault_tag: str = ""  # BOOL tag written: target out of reach or past a joint limit
    motion: str = "joint"  # "joint": both joints move together (curved tool path); "linear": straight tool path
    elbow: str = "right"  # which of the two inverse-kinematics solutions to use
    q1_limit: float = 170.0  # shoulder limit +/- degrees
    q2_limit: float = 165.0  # elbow limit +/- degrees
    joint_speed: float = 180.0  # top joint speed (degrees per second)
    height: float = 1.0  # height of the arm above the floor (m), for the 3D view
    stroke_z: float = 0.15  # vertical quill stroke (m)
    place_cols: int = 1  # place pattern: columns along x (palletizing grid; 1 = always the same place point)
    place_rows: int = 1  # place pattern: rows along y
    place_pitch: float = 0.25  # place pattern spacing (m), centred on the place point
    placed: int = 0  # boxes placed so far (picks the next grid slot), state
    phase: str = "home"  # home, to_pick, grip, to_place, release, to_home, done, fault
    t: float = 0.0  # time in the current phase
    holding: int = -1  # box id held (-1 none)
    tool_x: float = 0.0  # tool position x (m)
    tool_y: float = 0.0  # tool position y (m)
    tool_z: float = 0.0  # quill extension downwards (m), 0 = up
    q1: float = math.pi / 2  # shoulder angle (rad), state
    q2: float = 0.0  # elbow angle (rad), state
    fault: str = ""  # fault text, state
    _last_start: bool = False  # edge memory
    _q0: tuple = (0.0, 0.0)  # joint angles at the start of a move
    _q_goal: tuple = (0.0, 0.0)  # joint angles at the end of a move
    _p0: tuple = (0.0, 0.0)  # tool point at the start of a move
    _p_goal: tuple = (0.0, 0.0)  # tool point at the end of a move
    _dur: float = 1.0  # duration of the current move

    kind = "robot_arm"  # type name

    def inputs(self) -> dict[str, str]:  # tags read
        return {"start": self.start_tag} if self.start_tag else {}  # start

    def outputs(self) -> dict[str, str]:  # tags written
        return {k: v for k, v in (("busy", self.busy_tag), ("done", self.done_tag), ("fault", self.fault_tag)) if v}  # status

    def place_point(self) -> tuple[float, float]:  # next slot of the place pattern (fills row by row, then starts again on top)
        cols, rows = max(1, self.place_cols), max(1, self.place_rows)  # grid size
        k = self.placed % (cols * rows)  # slot number
        c, r = k % cols, k // cols  # column and row
        return (self.place_x + (c - (cols - 1) / 2) * self.place_pitch, self.place_y + (r - (rows - 1) / 2) * self.place_pitch)  # slot centre

    def home(self) -> tuple[float, float]:  # tool home position (arm folded, pointing up)
        return self.x, self.y + 0.3  # near the base

    def fk(self, q1: float, q2: float) -> tuple[float, float]:  # forward kinematics: joint angles -> tool point
        ex, ey = self.x + self.link1 * math.cos(q1), self.y + self.link1 * math.sin(q1)  # elbow point
        return ex + self.link2 * math.cos(q1 + q2), ey + self.link2 * math.sin(q1 + q2)  # tool point

    def ik(self, x: float, y: float) -> tuple[float, float] | None:  # inverse kinematics within the joint limits
        dx, dy = x - self.x, y - self.y  # target from the base
        d = math.hypot(dx, dy)  # distance
        if d > self.link1 + self.link2 + 1e-9 or d < abs(self.link1 - self.link2) - 1e-9:  # out of reach
            return None  # unreachable
        c2 = (d * d - self.link1 ** 2 - self.link2 ** 2) / (2 * self.link1 * self.link2)  # cosine of the elbow
        q2 = math.acos(max(-1.0, min(1.0, c2)))  # elbow angle (one solution)
        if self.elbow == "right":  # the mirrored solution
            q2 = -q2  # other elbow side
        q1 = math.atan2(dy, dx) - math.atan2(self.link2 * math.sin(q2), self.link1 + self.link2 * math.cos(q2))  # shoulder angle
        q1 = math.atan2(math.sin(q1), math.cos(q1))  # wrap into -pi..pi
        if abs(math.degrees(q1)) > self.q1_limit + 1e-9 or abs(math.degrees(q2)) > self.q2_limit + 1e-9:  # past a joint limit
            return None  # not allowed
        return q1, q2  # angles

    def joint_angles(self) -> tuple[float, float] | None:  # current joint angles for drawing (radians)
        return self.q1, self.q2  # state

    def elbow_point(self) -> tuple[float, float]:  # elbow position for drawing
        return self.x + self.link1 * math.cos(self.q1), self.y + self.link1 * math.sin(self.q1)  # point

    def begin_move(self, goal: tuple[float, float]) -> bool:  # plan a move to a tool point; False when unreachable
        q = self.ik(*goal)  # joint target
        if q is None:  # cannot get there
            self.phase, self.t = "fault", 0.0  # stop the arm
            self.fault = f"{self.name}: point ({goal[0]:.2f}, {goal[1]:.2f}) m is out of reach or past a joint limit"  # reason
            return False  # refused
        self._q0, self._q_goal = (self.q1, self.q2), q  # joint start and goal
        self._p0, self._p_goal = (self.tool_x, self.tool_y), goal  # tool start and goal
        if self.motion == "linear":  # every point on a straight path must be reachable
            for k in range(1, 20):  # sample the path
                f = k / 20  # fraction
                if self.ik(self._p0[0] + (goal[0] - self._p0[0]) * f, self._p0[1] + (goal[1] - self._p0[1]) * f) is None:  # bad point
                    self.phase, self.t = "fault", 0.0  # stop
                    self.fault = f"{self.name}: straight path leaves the work envelope"  # reason
                    return False  # refused
        dq = max(abs(math.degrees(q[0] - self.q1)), abs(math.degrees(q[1] - self.q2)))  # largest joint travel
        self._dur = max(self.move_time, dq / self.joint_speed * 1.5)  # smooth profile peaks at 1.5x average speed
        return True  # planned

    def follow(self) -> bool:  # advance the current move by the phase time; True when it is finished
        f = min(1.0, self.t / self._dur) if self._dur > 0 else 1.0  # progress
        s = f * f * (3 - 2 * f)  # smooth start and stop
        if self.motion == "linear":  # straight tool path, joints from inverse kinematics
            self.tool_x = self._p0[0] + (self._p_goal[0] - self._p0[0]) * s  # x
            self.tool_y = self._p0[1] + (self._p_goal[1] - self._p0[1]) * s  # y
            q = self.ik(self.tool_x, self.tool_y)  # joints
            if q is not None:  # always, the path was checked
                self.q1, self.q2 = q  # store
        else:  # joint interpolation, tool point from forward kinematics
            self.q1 = self._q0[0] + (self._q_goal[0] - self._q0[0]) * s  # shoulder
            self.q2 = self._q0[1] + (self._q_goal[1] - self._q0[1]) * s  # elbow
            self.tool_x, self.tool_y = self.fk(self.q1, self.q2)  # tool point
        return f >= 1.0  # finished?

    def go_home(self) -> None:  # park at home (reset)
        self.phase, self.t, self.holding, self.fault, self.tool_z, self.placed = "home", 0.0, -1, "", 0.0, 0  # state
        q = self.ik(*self.home())  # home joints
        if q is not None:  # reachable
            self.q1, self.q2 = q  # joints
        self.tool_x, self.tool_y = self.fk(self.q1, self.q2)  # tool


RUN_STATE = ("pos", "vel", "v", "phase", "t", "holding", "tool_x", "tool_y", "tool_z", "q1", "q2", "fault", "count", "up", "placed")  # fields that are simulation state, not layout
PART_TYPES: dict[str, type[Part]] = {c.kind: c for c in (Conveyor, Emitter, PhotoEye, ProximitySensor, CapacitiveSensor, DistanceSensor, VisionSensor, Scale, Encoder, Stopper, Pusher, Bin, LightTower, Button, RobotArm, LinearAxis)}  # by type name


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
        self.physics: Any = None  # rigid-body world (engines.factory_physics.PhysicsWorld) or None for the 2D kinematic model

    # ---- physics ----------------------------------------------------------
    def enable_physics(self, on: bool = True) -> bool:  # switch rigid-body physics on or off; False when the engine is missing
        if not on:  # back to the 2D kinematic model
            if self.physics is not None:  # a world exists
                self.physics.close()  # free it
            self.physics = None  # kinematic
            return True  # done
        from . import factory_physics  # late import: the 2D model works without the physics engine
        if not factory_physics.available():  # Panda3D (with Bullet) not installed
            return False  # stay kinematic
        if self.physics is None:  # first time
            self.physics = factory_physics.PhysicsWorld(self)  # new world
        self.physics.rebuild()  # static and kinematic bodies from the layout, boxes from the scene
        return True  # on

    def fidelity(self) -> tuple[str, str]:  # (fidelity label, limits) of the model now in use
        if self.physics is not None:  # rigid-body physics
            return self.physics.FIDELITY, self.physics.LIMITS  # physics labels
        return FIDELITY, LIMITS  # 2D model labels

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
                p.go_home()  # parked, fault cleared
            if isinstance(p, Conveyor):  # belt motor
                p.v = 0.0  # stopped
            if isinstance(p, Encoder):  # counter
                p.count = 0.0  # zero
            if isinstance(p, LinearAxis):  # servo axis
                p.pos, p.vel, p.holding = 0.0, 0.0, -1  # at home, empty
            if isinstance(p, Stopper):  # blade
                p.up = p.normally_up  # rest position
            if isinstance(p, Button) and not p.latching:  # momentary button
                p.pressed = False  # released
        if self.physics is not None:  # rigid-body world
            self.physics.rebuild()  # layout may have changed in Edit mode; boxes cleared
        self._write_sensors()  # outputs match the empty scene

    # ---- simulation -------------------------------------------------------
    def _tag(self, name: str, default: Any = False) -> Any:  # read a tag (actuator input)
        return self.tags.get(name, default) if name else default  # value

    def step(self, dt: float) -> None:  # advance by dt seconds
        self.time += dt  # clock
        self._emitters(dt)  # new boxes
        self._pushers(dt)  # cylinder plates
        self._stoppers()  # pop-up blades
        self._conveyors(dt)  # belts
        self._arms(dt)  # robot
        self._axes(dt)  # servo axes
        if self.physics is not None:  # rigid-body physics moves the boxes
            self.physics.step(dt)  # integrate, then bins and falls from the real 3D positions
        else:  # 2D kinematic model
            self._settle()  # bins and falls
        self._write_sensors(dt)  # sensor outputs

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
            self.boxes.append(Box(self.next_id, e.x, e.y, kind, size=e.box_size, h=e.box_height))  # new box
            self.next_id += 1  # numbering
            self.emitted += 1  # count
            self._emit_t[e.name] = 0.0  # restart the period

    def _pushers(self, dt: float) -> None:  # move plates and push boxes
        for p in self.of(Pusher):  # each pusher
            target = p.stroke if self._tag(p.extend_tag) else 0.0  # where the plate goes
            step = p.speed * dt  # travel this tick
            p.pos = min(target, p.pos + step) if p.pos < target else max(target, p.pos - step)  # move
            if self.physics is not None:  # the plate is a kinematic body in the physics world
                continue  # boxes are pushed by real contact
            face = p.face_y()  # plate face
            for b in self.boxes:  # boxes in front of the plate
                if b.state != "free" or abs(b.x - p.x) > (p.plate + b.size) / 2:  # not in the plate's band
                    continue  # skip
                near = b.y - p.direction * b.size / 2  # box edge facing the plate
                if p.direction < 0 and near > face and b.y < p.y:  # plate passed the edge (pushing -y)
                    b.y = face - b.size / 2  # pushed
                elif p.direction > 0 and near < face and b.y > p.y:  # plate passed the edge (pushing +y)
                    b.y = face + b.size / 2  # pushed

    def _stoppers(self) -> None:  # blade up or down from its tag
        for st in self.of(Stopper):  # each stopper
            cmd = bool(self._tag(st.up_tag)) if st.up_tag else False  # valve energised?
            st.up = (not cmd) if st.normally_up else cmd  # spring-up or spring-down blade

    def _conveyors(self, dt: float) -> None:  # move boxes on belts, queueing behind each other
        stoppers = self.of(Stopper)  # blades
        for c in self.of(Conveyor):  # each belt
            on = bool(self._tag(c.run_tag, False)) if c.run_tag else True  # motor on?
            pct = (self._tag(c.speed_tag, 1000) / 1000.0) if c.speed_tag else 1.0  # speed fraction
            rev = bool(self._tag(c.reverse_tag, False)) if c.reverse_tag else False  # reversing?
            want = c.speed * max(0.0, min(1.0, pct)) * (-1 if rev else 1) if on else 0.0  # commanded belt speed
            if c.accel > 0:  # motor ramp (drive acceleration time)
                dv = c.speed / c.accel * dt  # change this step
                c.v = min(want, c.v + dv) if want > c.v else max(want, c.v - dv)  # ramp towards it
            else:  # instant
                c.v = want  # follow at once
            if c.v == 0 or self.physics is not None:  # stopped, or the physics engine moves boxes by belt friction
                continue  # nothing moves here
            fwd = c.v > 0  # direction
            riders = sorted((b for b in self.boxes if b.state == "free" and c.on_belt(b)), key=lambda b: -c.along(b.x, b.y)[0] if fwd else c.along(b.x, b.y)[0])  # front box first
            blades = []  # blade positions along this belt that face the boxes
            for st in stoppers:  # each stopper
                if not st.up:  # blade down
                    continue  # boxes pass
                s_st, d_st = c.along(st.x, st.y)  # blade in belt coordinates
                if 0 <= s_st <= c.length and abs(d_st) <= c.width / 2:  # it sits in this belt
                    blades.append(s_st)  # remember
            end = c.length if fwd else 0.0  # far end in the travel direction
            for b in riders:  # each box, front first
                s0, d0 = c.along(b.x, b.y)  # box in belt coordinates
                half = b.size / 2  # half size
                limit = math.inf if fwd else -math.inf  # no limit yet
                if c.end_stop:  # stop plate at the end
                    limit = end - half if fwd else end + half  # front face at the plate
                for bl in blades:  # blades ahead of the box
                    if fwd and bl >= s0 + half - 1e-9:  # ahead going forwards
                        limit = min(limit, bl - half)  # stop in front of it
                    elif not fwd and bl <= s0 - half + 1e-9:  # ahead going backwards
                        limit = max(limit, bl + half)  # stop in front of it
                for other in riders:  # the box ahead
                    if other is b:  # itself
                        continue  # skip
                    so = c.along(other.x, other.y)[0]  # its position
                    if fwd and so > s0:  # ahead going forwards
                        limit = min(limit, so - (other.size + b.size) / 2)  # queue behind it
                    elif not fwd and so < s0:  # ahead going backwards
                        limit = max(limit, so + (other.size + b.size) / 2)  # queue behind it
                ns = min(s0 + c.v * dt, limit) if fwd else max(s0 + c.v * dt, limit)  # move, but not past the limit
                ns = max(s0, ns) if fwd else min(s0, ns)  # never backwards
                b.x, b.y = c.point(ns, d0)  # back to scene coordinates

    def _arms(self, dt: float) -> None:  # pick-and-place state machine with joint-space kinematics
        for a in self.of(RobotArm):  # each arm
            start = bool(self._tag(a.start_tag))  # start input
            rising = start and not a._last_start  # edge
            a._last_start = start  # remember
            a.t += dt  # time in phase
            if a.phase == "home":  # waiting
                if rising and a.begin_move((a.pick_x, a.pick_y)):  # go (faults if unreachable)
                    a.phase, a.t = "to_pick", 0.0  # move to pick
            elif a.phase == "to_pick":  # moving to the pick point
                if a.follow():  # arrived
                    a.phase, a.t = "grip", 0.0  # lower, grip, lift
            elif a.phase == "grip":  # quill down, close the gripper, quill up
                a.tool_z = a.stroke_z * math.sin(math.pi * min(1.0, a.t / a.grip_time)) if a.grip_time > 0 else 0.0  # down and up
                if a.t >= a.grip_time / 2 and a.holding < 0:  # at the bottom: grip
                    box = min((b for b in self.boxes if b.state == "free"), key=lambda b: math.hypot(b.x - a.pick_x, b.y - a.pick_y), default=None)  # nearest box
                    if box is not None and math.hypot(box.x - a.pick_x, box.y - a.pick_y) < 0.2:  # close enough
                        box.state, a.holding = "held", box.id  # picked
                    else:  # nothing there
                        a.holding = -2  # gripped air (do not try again this cycle)
                if a.t >= a.grip_time:  # lifted
                    a.tool_z = 0.0  # up
                    if a.holding == -2:  # empty-handed
                        a.holding = -1  # nothing held
                    a.phase, a.t = ("to_place", 0.0) if a.begin_move(a.place_point()) else ("fault", 0.0)  # move to the next place slot
            elif a.phase == "to_place":  # carrying
                if a.follow():  # arrived
                    a.phase, a.t = "release", 0.0  # release
            elif a.phase == "release":  # quill down, open the gripper, quill up
                a.tool_z = a.stroke_z * math.sin(math.pi * min(1.0, a.t / a.grip_time)) if a.grip_time > 0 else 0.0  # down and up
                if a.t >= a.grip_time / 2 and a.holding >= 0:  # at the bottom: let go
                    for b in self.boxes:  # the held box
                        if b.id == a.holding:  # found
                            b.state = "free"  # dropped at the place point
                    a.holding = -1  # empty
                    a.placed += 1  # next slot of the place pattern
                if a.t >= a.grip_time:  # lifted
                    a.tool_z = 0.0  # up
                    a.phase, a.t = ("to_home", 0.0) if a.begin_move(a.home()) else ("fault", 0.0)  # go home
            elif a.phase == "to_home":  # returning
                if a.follow():  # home
                    a.phase, a.t = "done", 0.0  # signal done
            elif a.phase == "done":  # done until start is released
                if not start:  # handshake complete
                    a.phase, a.t = "home", 0.0  # ready
            for b in self.boxes:  # carried box follows the tool
                if b.id == a.holding:  # held
                    b.x, b.y = a.tool_x, a.tool_y  # follow

    def _axes(self, dt: float) -> None:  # servo axes move to their targets and carry boxes in the gripper
        for ax in self.of(LinearAxis):  # each axis
            enabled = bool(self._tag(ax.enable_tag, False)) if ax.enable_tag else True  # drive on?
            if enabled:  # position control
                ax.move(float(self._tag(ax.target_tag, 0)) / 1000.0 if ax.target_tag else ax.pos, dt)  # mm -> m
            else:  # drive off: coast to a stop at once (simplified)
                ax.vel = 0.0  # stopped
            cx, cy = ax.carriage()  # carriage point
            grip = bool(self._tag(ax.grip_tag, False)) if ax.grip_tag else False  # gripper command
            if grip and ax.holding < 0:  # close on the nearest box under the carriage
                box = min((b for b in self.boxes if b.state == "free"), key=lambda b: math.hypot(b.x - cx, b.y - cy), default=None)  # nearest
                if box is not None and math.hypot(box.x - cx, box.y - cy) < 0.15:  # under the gripper
                    box.state, ax.holding = "held", box.id  # picked
            elif not grip and ax.holding >= 0:  # open
                for b in self.boxes:  # the held box
                    if b.id == ax.holding:  # found
                        b.state = "free"  # released here
                ax.holding = -1  # empty
            for b in self.boxes:  # carried box follows the carriage
                if b.id == ax.holding:  # held
                    b.x, b.y = cx, cy  # follow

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

    def _in_band(self, b: Box, p: Part) -> bool:  # is the box at the sensor's working height (always True in the 2D model)
        if self.physics is None:  # 2D model has no heights
            return True  # every box counts
        return abs((b.z - b.height() / 2) - (BELT_Z + p.z)) < 0.12  # box bottom near the belt top the sensor watches

    def _write_sensors(self, dt: float = 0.0) -> None:  # sensor and status outputs into tags
        ph = self.physics  # rigid-body world (raycast sensors) or None
        for p in self.parts.values():  # each part
            if isinstance(p, Conveyor) and p.speed_fb_tag:  # drive speed feedback
                self.tags[p.speed_fb_tag] = int(round(abs(p.v) / p.speed * 1000)) if p.speed else 0  # 0..1000
            elif isinstance(p, DistanceSensor) and p.tag:  # analog distance
                d = ph.ray_distance(p) if ph is not None else p.measure(self.boxes)  # metres (a real raycast with physics)
                if p.noise:  # optional measurement error (repeatable pseudo-noise from the clock)
                    d += p.noise * p.range_max * math.sin(self.time * 917.0)  # small error
                self.tags[p.tag] = int(round(max(0.0, min(1.0, d / p.range_max)) * 1000))  # scaled 0..1000
            elif isinstance(p, VisionSensor) and p.tag:  # box kind as a number
                seen = [b for b in self.boxes if b.state == "free" and math.hypot(b.x - p.x, b.y - p.y) <= p.reach and self._in_band(b, p)]  # boxes in view
                self.tags[p.tag] = p.code_for(seen[0].kind) if seen else 0  # code
            elif isinstance(p, Scale) and p.tag:  # load cell
                on = [b for b in self.boxes if b.state == "free" and abs(b.x - p.x) <= p.w / 2 and abs(b.y - p.y) <= p.h / 2 and self._in_band(b, p)]  # boxes on the plate
                self.tags[p.tag] = int(round(sum(MASS_KG.get(b.kind, 1.0) for b in on) * 1000))  # grams
            elif isinstance(p, Encoder):  # belt travel counter
                belt = self.parts.get(p.conveyor)  # its conveyor
                if isinstance(belt, Conveyor):  # found
                    p.count += belt.v * dt * p.ppm  # pulses (signed)
                if p.tag:  # written
                    self.tags[p.tag] = ((int(p.count) + 32768) % 65536) - 32768  # 16-bit wrap like an INT counter
            elif isinstance(p, LinearAxis):  # servo feedback
                if p.pos_tag:  # position
                    self.tags[p.pos_tag] = int(round(p.pos * 1000))  # mm
                if p.in_pos_tag:  # in position
                    tgt = max(0.0, min(p.stroke, float(self._tag(p.target_tag, 0)) / 1000.0)) if p.target_tag else p.pos  # target
                    self.tags[p.in_pos_tag] = abs(p.pos - tgt) < 0.001 and abs(p.vel) < 1e-6  # settled
            elif isinstance(p, PhotoEye) and p.tag:  # photo-eye
                if ph is not None:  # physics: a real ray across the belt
                    blocked = ph.beam_blocked(p)  # any box body on the beam
                else:  # 2D model: box square over the beam line
                    blocked = any(b.state != "done" and abs(b.x - p.x) <= b.size / 2 and abs(b.y - p.y) <= p.span / 2 for b in self.boxes)  # beam broken
                self.tags[p.tag] = (not blocked) if p.invert else blocked  # output
            elif isinstance(p, ProximitySensor) and p.tag:  # proximity
                self.tags[p.tag] = any(math.hypot(b.x - p.x, b.y - p.y) <= p.reach + b.size / 2 and (b.kind == "metal" or not p.metal_only) and self._in_band(b, p) for b in self.boxes if b.state == "free")  # in range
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
                    self.tags[p.busy_tag] = p.phase not in ("home", "done", "fault")  # moving
                if p.done_tag:  # done
                    self.tags[p.done_tag] = p.phase == "done"  # finished
                if p.fault_tag:  # fault
                    self.tags[p.fault_tag] = p.phase == "fault"  # stopped on a reach or limit error

    # ---- save, load and export --------------------------------------------
    def to_dict(self) -> dict:  # JSON-ready layout (no run state)
        parts = []  # part records
        for p in self.parts.values():  # each part
            d = {k: v for k, v in asdict(p).items() if not k.startswith("_") and k not in RUN_STATE}  # layout fields only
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
