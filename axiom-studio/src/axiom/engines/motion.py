"""Motion study on assemblies: a timeline of keyframes for component positions and angles, an interference check on every frame, and a bridge from a robot joint trajectory (URDF joints) to the same timeline. Pure geometry, no UI."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # angles
from dataclasses import asdict, dataclass, field, replace  # records
from pathlib import Path  # files

from . import assembly as asm  # components and interference
from .features import FeatureError  # shared error

LIMITS = ("Kinematic preview only: components move exactly as the keyframes say (no forces, contact, gravity or motor limits). "
          "Each channel (x, y, z, rx, ry, rz) is interpolated on its own, straight or eased; turning angles are interpolated as plain numbers (not shortest-path rotations), so keep the angle between two keyframes under about 90 degrees or add frames. "
          "Mates are not solved again during the study. Interference per frame is a volume overlap of the exact solids at the sampled instants: a clash between two frames can be missed, so use more frames for fast moves.")  # honest limits
CHANNELS = ("x", "y", "z", "rx", "ry", "rz")  # animatable values of a component
EASINGS = ("linear", "smooth")  # straight line or smoothstep between keyframes


@dataclass  # plain record
class Keyframe:  # component values at one time
    t: float  # seconds
    poses: dict = field(default_factory=dict)  # component name -> {channel: value}; channels not listed keep their other keyframes (or the base value)


@dataclass  # plain record
class Timeline:  # keyframes plus how they are played
    keyframes: list[Keyframe] = field(default_factory=list)  # in any order
    fps: float = 10.0  # frames per second when playing and exporting
    easing: str = "linear"  # one of EASINGS

    @property  # computed
    def duration(self) -> float:  # time of the last keyframe
        return max((k.t for k in self.keyframes), default=0.0)  # seconds

    def add(self, t: float, name: str, **values: float) -> None:  # set values of one component at a time (replaces the same channel at that time)
        for ch in values:  # check names
            if ch not in CHANNELS:  # typo
                raise FeatureError(f"Unknown channel '{ch}' (use {', '.join(CHANNELS)})")  # clear error
        if t < 0:  # no negative time
            raise FeatureError("Keyframe time must be 0 or more")  # clear error
        for k in self.keyframes:  # existing keyframe at that time
            if abs(k.t - t) < 1e-9:  # same instant
                k.poses.setdefault(name, {}).update(values)  # merge
                return  # done
        self.keyframes.append(Keyframe(t, {name: dict(values)}))  # new keyframe
        self.keyframes.sort(key=lambda k: k.t)  # keep ordered

    def frame_count(self) -> int:  # frames from time 0 to the end, both included
        return max(1, int(round(self.duration * self.fps)) + 1)  # at least one

    def times(self, frames: int | None = None) -> list[float]:  # frame times
        n = frames or self.frame_count()  # how many
        if n == 1 or self.duration <= 0:  # still
            return [0.0]  # one frame
        return [self.duration * i / (n - 1) for i in range(n)]  # evenly spaced

    def _value(self, name: str, channel: str, t: float) -> float | None:  # interpolated value of one channel; None when no keyframe sets it
        pts = sorted((k.t, k.poses[name][channel]) for k in self.keyframes if channel in k.poses.get(name, {}))  # (time, value)
        if not pts:  # never animated
            return None  # keep the base value
        if t <= pts[0][0]:  # before the first: hold
            return pts[0][1]  # first value
        if t >= pts[-1][0]:  # after the last: hold
            return pts[-1][1]  # last value
        for (t0, v0), (t1, v1) in zip(pts, pts[1:]):  # find the segment
            if t0 <= t <= t1:  # inside
                f = (t - t0) / (t1 - t0) if t1 > t0 else 1.0  # 0..1
                if self.easing == "smooth":  # ease in and out
                    f = f * f * (3.0 - 2.0 * f)  # smoothstep
                return v0 + (v1 - v0) * f  # blend
        return pts[-1][1]  # unreachable

    def pose_at(self, t: float) -> dict[str, dict[str, float]]:  # animated values at a time
        names = {n for k in self.keyframes for n in k.poses}  # animated components
        out: dict[str, dict[str, float]] = {}  # result
        for n in names:  # each
            vals = {ch: v for ch in CHANNELS if (v := self._value(n, ch, t)) is not None}  # animated channels only
            out[n] = vals  # keep
        return out  # poses

    def apply(self, a: asm.Assembly, t: float) -> asm.Assembly:  # a copy of the assembly with the components moved to time t
        pose = self.pose_at(t)  # values
        comps = []  # new components
        for c in a.components:  # each
            comps.append(replace(c, **pose.get(c.name, {})))  # moved copy (others unchanged)
        return asm.Assembly(comps, list(a.mates))  # same mates (not re-solved)

    def to_dict(self) -> dict:  # JSON-ready
        return {"fps": self.fps, "easing": self.easing, "keyframes": [asdict(k) for k in self.keyframes]}  # record

    @classmethod  # alternative constructor
    def from_dict(cls, d: dict) -> "Timeline":  # rebuild
        return cls([Keyframe(float(k["t"]), {n: {c: float(v) for c, v in p.items() if c in CHANNELS} for n, p in k.get("poses", {}).items()}) for k in d.get("keyframes", [])],  # keyframes
                   float(d.get("fps", 10.0)), d.get("easing", "linear") if d.get("easing") in EASINGS else "linear")  # play settings


def save_timeline(path: Path, tl: Timeline) -> None:  # write cad/motion.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps(tl.to_dict(), indent=2), encoding="utf-8")  # save


def load_timeline(path: Path) -> Timeline:  # read cad/motion.json
    if not path.exists():  # nothing saved
        return Timeline()  # empty
    return Timeline.from_dict(json.loads(path.read_text(encoding="utf-8")))  # parse


# ---- running the study --------------------------------------------------------------------
@dataclass  # plain record
class FrameRow:  # one row of the result table
    index: int  # frame number from 0
    t: float  # seconds
    overlaps: list[asm.Overlap]  # pairs that clash in this frame

    @property  # computed
    def total_mm3(self) -> float:  # all overlap volume in the frame
        return sum(o.volume_mm3 for o in self.overlaps)  # mm^3

    @property  # computed
    def text(self) -> str:  # table cell
        return ", ".join(f"{o.a}/{o.b} {o.volume_mm3:.2f} mm³" for o in self.overlaps) if self.overlaps else "clear"  # readable


@dataclass  # plain record
class MotionResult:  # all frames
    rows: list[FrameRow]  # per frame
    limits: str = LIMITS  # honest limits

    @property  # computed
    def clashing_frames(self) -> list[int]:  # frames with any overlap
        return [r.index for r in self.rows if r.overlaps]  # indices


def placed_at(a: asm.Assembly, local: dict, tl: Timeline, t: float) -> dict:  # name -> shape at time t
    return asm.placed_shapes(tl.apply(a, t), local)  # place every component


def run_motion(a: asm.Assembly, local: dict, tl: Timeline, frames: int | None = None, on_frame=None) -> MotionResult:  # interference on every frame
    if len(a.components) < 2:  # nothing to clash
        raise FeatureError("A motion study needs at least two components")  # clear error
    rows = []  # result
    for i, t in enumerate(tl.times(frames)):  # each frame
        rows.append(FrameRow(i, t, asm.interference(placed_at(a, local, tl, t))))  # check
        if on_frame:  # progress
            on_frame(i, t)  # tell the caller
    return MotionResult(rows)  # table


# ---- robot link ---------------------------------------------------------------------------
def _rot_x(a): c, s = math.cos(a), math.sin(a); return [[1, 0, 0], [0, c, -s], [0, s, c]]  # rotation about x
def _rot_y(a): c, s = math.cos(a), math.sin(a); return [[c, 0, s], [0, 1, 0], [-s, 0, c]]  # rotation about y
def _rot_z(a): c, s = math.cos(a), math.sin(a); return [[c, -s, 0], [s, c, 0], [0, 0, 1]]  # rotation about z


def _mul(a, b):  # 3x3 matrix product
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]  # rows times columns


def _axis_angle(axis, angle):  # Rodrigues rotation matrix
    n = math.sqrt(sum(c * c for c in axis)) or 1.0  # length
    x, y, z = (c / n for c in axis)  # unit axis
    c, s = math.cos(angle), math.sin(angle)  # trig
    v = 1.0 - c  # versine
    return [[c + x * x * v, x * y * v - z * s, x * z * v + y * s], [y * x * v + z * s, c + y * y * v, y * z * v - x * s], [z * x * v - y * s, z * y * v + x * s, c + z * z * v]]  # matrix


def rpy_to_matrix(r: float, p: float, y: float):  # URDF roll-pitch-yaw (radians) as R = Rz(y) Ry(p) Rx(r)
    return _mul(_rot_z(y), _mul(_rot_y(p), _rot_x(r)))  # same order the CAD workspace uses to place components


def matrix_to_rpy(m) -> tuple[float, float, float]:  # inverse of rpy_to_matrix, radians
    pitch = math.asin(max(-1.0, min(1.0, -m[2][0])))  # about y
    if abs(m[2][0]) < 1 - 1e-9:  # normal case
        return math.atan2(m[2][1], m[2][2]), pitch, math.atan2(m[1][0], m[0][0])  # roll, pitch, yaw
    return math.atan2(-m[1][2], m[1][1]), pitch, 0.0  # gimbal lock: put the turn into roll


def forward_kinematics(joints: dict, q: dict[str, float], base=((1, 0, 0), (0, 1, 0), (0, 0, 1)), base_pos=(0.0, 0.0, 0.0)) -> dict[str, tuple[list, list]]:  # link name -> (rotation, position in metres) for joint values q (rad or m)
    children = {j.parent for j in joints.values()}  # links that have children
    child_links = {j.child for j in joints.values()}  # links that are a child
    roots = [l for l in children if l not in child_links]  # base links
    if len(roots) != 1:  # not a tree
        raise FeatureError("The robot needs exactly one base link (check the joint tree in Robotics)")  # clear error
    frames = {roots[0]: ([list(r) for r in base], list(base_pos))}  # base link
    pending = list(joints.values())  # joints still to do
    while pending:  # walk down the tree
        progressed = False  # guard against loops
        for j in list(pending):  # each
            if j.parent not in frames:  # parent not placed yet
                continue  # later
            pr, pp = frames[j.parent]  # parent frame
            r0 = rpy_to_matrix(*j.rpy)  # joint origin rotation
            r = _mul(pr, r0)  # frame of the joint
            pos = [pp[i] + sum(pr[i][k] * j.xyz[k] for k in range(3)) for i in range(3)]  # joint origin position
            val = q.get(j.name, 0.0)  # joint value
            if j.type in ("revolute", "continuous"):  # turns about its axis
                r = _mul(r, _axis_angle(j.axis, val))  # extra turn
            elif j.type == "prismatic":  # slides along its axis
                n = math.sqrt(sum(c * c for c in j.axis)) or 1.0  # length
                pos = [pos[i] + sum(r[i][k] * j.axis[k] / n for k in range(3)) * val for i in range(3)]  # slide
            frames[j.child] = (r, pos)  # child frame
            pending.remove(j)  # done
            progressed = True  # moved on
        if not progressed:  # a joint whose parent never appears
            raise FeatureError("The joint tree has a loop or a missing parent link")  # clear error
    return frames  # link frames


def _interp(points: list[tuple[float, float]], t: float) -> float:  # linear interpolation of (time, value) samples, held outside
    pts = sorted(points)  # by time
    if t <= pts[0][0]:  # before
        return pts[0][1]  # hold
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):  # segment
        if t <= t1:  # inside
            return v0 + (v1 - v0) * ((t - t0) / (t1 - t0) if t1 > t0 else 1.0)  # blend
    return pts[-1][1]  # hold after


def timeline_from_trajectory(joints: dict, link_to_component: dict[str, str], trajectory: dict[str, list[tuple[float, float]]], step_s: float = 0.1, fps: float = 10.0) -> Timeline:  # keyframes for the mapped components from joint-value samples
    if not trajectory:  # nothing to play
        raise FeatureError("The trajectory has no joints")  # clear error
    unknown = [n for n in trajectory if n not in joints]  # typos
    if unknown:  # not in the robot
        raise FeatureError(f"Joint(s) not in the robot: {', '.join(unknown)}")  # clear error
    end = max(t for pts in trajectory.values() for t, _ in pts)  # last sample time
    n = max(1, int(math.ceil(end / step_s - 1e-9)))  # keyframe count
    tl = Timeline(fps=fps)  # result
    for i in range(n + 1):  # each keyframe
        t = min(end, i * step_s)  # time
        q = {name: _interp(pts, t) for name, pts in trajectory.items()}  # joint values now
        frames = forward_kinematics(joints, q)  # link poses
        for link, comp in link_to_component.items():  # mapped components
            if link not in frames:  # not part of the tree
                raise FeatureError(f"Link '{link}' is not in the robot's joint tree")  # clear error
            r, pos = frames[link]  # pose in metres
            roll, pitch, yaw = matrix_to_rpy(r)  # angles
            tl.add(t, comp, x=pos[0] * 1000.0, y=pos[1] * 1000.0, z=pos[2] * 1000.0, rx=math.degrees(roll), ry=math.degrees(pitch), rz=math.degrees(yaw))  # millimetres and degrees
    return tl  # timeline


def limit_warnings(joints: dict, trajectory: dict[str, list[tuple[float, float]]]) -> list[str]:  # samples outside the joint limits of the robot model
    out = []  # result
    for name, pts in trajectory.items():  # each joint
        j = joints.get(name)  # its record
        if j is None or j.type in ("fixed", "continuous") or j.upper <= j.lower:  # no limits set
            continue  # skip
        bad = [(t, v) for t, v in pts if v < j.lower - 1e-9 or v > j.upper + 1e-9]  # outside
        if bad:  # report the first
            out.append(f"Joint {name}: {len(bad)} sample(s) outside its limits [{j.lower:g}, {j.upper:g}] (first at t = {bad[0][0]:g} s, value {bad[0][1]:g}).")  # sentence
    return out  # warnings
