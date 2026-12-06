"""Motion study: a timeline of key points that drive mate values (rotation drives, distances, angles); the assembly is re-solved at every frame, giving part paths, gear speeds and clashes over time. Kinematic only."""  # module purpose

from __future__ import annotations  # allow modern type hints

import csv  # results export
import io  # CSV into a string
import json  # save and load
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from . import cad_geom as g  # placements
from .cad_assembly import Assembly  # assemblies

LIMITS = "Kinematic motion study (Axiom mate solver): positions only, no mass, forces, friction or contact. For dynamics use the Robotics workspace (Gazebo) or Analysis."  # honest limits
MOTION_FILE = "cad/motion.axiom.json"  # where the project's motion study is saved


@dataclass  # plain record
class Track:  # one driven mate value over time
    mate: str  # mate name
    keys: list[tuple[float, float]] = field(default_factory=list)  # (time s, value) key points, kept in time order

    def set_key(self, t: float, value: float) -> None:  # add or move a key point
        self.keys = sorted([k for k in self.keys if abs(k[0] - t) > 1e-9] + [(float(t), float(value))])  # replace any key at the same time

    def value_at(self, t: float) -> float:  # linear interpolation between key points (held flat outside them)
        if not self.keys:  # no keys
            return 0.0  # nothing
        if t <= self.keys[0][0]:  # before the first key
            return self.keys[0][1]  # hold
        for (t0, v0), (t1, v1) in zip(self.keys, self.keys[1:]):  # each span
            if t0 <= t <= t1:  # inside
                return v0 + (v1 - v0) * ((t - t0) / (t1 - t0) if t1 > t0 else 1.0)  # interpolate
        return self.keys[-1][1]  # after the last key: hold


@dataclass  # plain record
class MotionStudy:  # timeline of driven mates
    name: str = "Motion study 1"  # tab name
    duration: float = 5.0  # seconds
    fps: int = 20  # frames per second
    tracks: list[Track] = field(default_factory=list)  # driven mates

    def track(self, mate: str) -> Track:  # find or add the track for a mate
        for tr in self.tracks:  # existing
            if tr.mate == mate:  # match
                return tr  # found
        tr = Track(mate)  # new
        self.tracks.append(tr)  # keep
        return tr  # it

    def save(self, path: Path) -> Path:  # write the study
        Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
        Path(path).write_text(json.dumps({"schema": 1, **asdict(self), "limits": LIMITS}, indent=2), encoding="utf-8")  # JSON
        return Path(path)  # file

    @staticmethod  # read a saved study
    def load(path: Path) -> "MotionStudy":  # inverse of save
        d = json.loads(Path(path).read_text(encoding="utf-8"))  # parse
        return MotionStudy(d.get("name", "Motion study 1"), d.get("duration", 5.0), d.get("fps", 20), [Track(t["mate"], [tuple(k) for k in t["keys"]]) for t in d.get("tracks", [])])  # type: ignore[misc]  # record


@dataclass  # plain record
class Frame:  # one solved instant
    time: float  # seconds
    placements: dict[str, g.Placement]  # where every part is
    values: dict[str, float]  # driven mate values at this instant
    ok: bool  # every mate satisfied
    clashes: list[tuple[str, str, float, str]] = field(default_factory=list)  # overlaps (when checked)


@dataclass  # plain record
class MotionResult:  # every frame of a run
    frames: list[Frame]  # in time order
    limits: str = LIMITS  # honest limits

    def path_of(self, component: str) -> list[g.Vec]:  # where a part's origin travels
        return [f.placements[component].translation for f in self.frames]  # positions

    def angle_of(self, component: str, axis: g.Vec) -> list[float]:  # how far a part turns about a world axis (degrees, unwrapped)
        import math  # trig
        out, last = [], 0.0  # result and last angle
        u = g.any_perpendicular(axis)  # a world direction across the axis
        local = g.mat_vec(g.transpose(self.frames[0].placements[component].rotation), u) if self.frames else u  # the same direction in the part's own coordinates at the first frame
        for f in self.frames:  # each frame
            v = f.placements[component].direction(local)  # carried with the part
            a = math.degrees(math.atan2(g.dot(g.cross(u, v), g.unit(axis)), g.dot(u, v)))  # -180..180
            a += 360.0 * round((last - a) / 360.0)  # unwrap
            out.append(a)  # keep
            last = a  # remember
        return out  # angles

    def csv(self) -> str:  # positions of every part over time
        buf = io.StringIO()  # text buffer
        w = csv.writer(buf)  # writer
        names = list(self.frames[0].placements) if self.frames else []  # parts
        w.writerow(["time_s", *[f"{n} {ax} (mm)" for n in names for ax in "xyz"], "all mates met"])  # header
        for f in self.frames:  # each frame
            w.writerow([f"{f.time:.4f}", *[f"{v:.4f}" for n in names for v in f.placements[n].translation], "yes" if f.ok else "no"])  # row
        return buf.getvalue()  # text


def run(asm: Assembly, study: MotionStudy, check_clashes: bool = False) -> MotionResult:  # play the timeline, solving the assembly at each frame
    mates = {m.name: m for m in asm.mates}  # by name
    for tr in study.tracks:  # every track must point at a real mate
        if tr.mate not in mates:  # missing
            raise KeyError(f"Motion study drives mate '{tr.mate}', which is not in the assembly")  # clear error
    start = {c.name: c.placement for c in asm.components}  # restore point
    start_values = {m.name: m.value for m in asm.mates}  # restore point
    start_state = {m.name: dict(m.state) for m in asm.mates}  # restore point
    frames: list[Frame] = []  # result
    n = max(1, int(round(study.duration * study.fps)))  # frame count
    try:  # always restore the assembly afterwards
        for i in range(n + 1):  # every frame including both ends
            t = study.duration * i / n  # time
            values = {}  # driven values
            for tr in study.tracks:  # each driven mate
                mates[tr.mate].value = tr.value_at(t)  # set it
                values[tr.mate] = mates[tr.mate].value  # remember
            report = asm.solve()  # re-solve from the last frame (small steps keep turns unwrapped)
            clashes = [c for c in asm.interference() if c[3] == "Clash"] if check_clashes else []  # optional clash check
            frames.append(Frame(t, {c.name: c.placement for c in asm.components}, values, report.ok, clashes))  # keep the frame
    finally:  # put everything back
        for c in asm.components:  # each part
            c.placement = start[c.name]  # original placement
        for m in asm.mates:  # each mate
            m.value = start_values[m.name]  # original value
            m.state = start_state[m.name]  # original solver memory
    return MotionResult(frames)  # all frames
