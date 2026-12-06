"""Alternate mate solutions. The plain solver returns one answer, the one nearest the start for the pick directions as set. Two picks often have more than one valid answer: two flat faces can touch face to face or back to back (flip), two axes can point the same way or opposite ways (reversed). This module starts the whole assembly again with each such choice toggled (and pairs of choices), keeps the answers that solve, drops duplicates and ranks them by how far the components had to move from the start. Limits: only these binary choices are searched (not, for example, the two sides of an angle mate or a thread hand); every start is a full solve, so cost grows with the number of toggles (all subsets up to 4 toggles, single toggles beyond that)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # independent trial copies
import math  # trig
from dataclasses import dataclass, field  # records
from itertools import combinations  # subsets

from . import assembly_math as m3  # vectors
from . import assembly_mates as am  # solver
from .assembly import Assembly  # data model
from .features import FeatureError  # errors

TOGGLE_KINDS = ("coincident", "distance", "concentric")  # mates with a choice of facing


@dataclass  # plain record
class Alternate:  # one complete solution of the assembly
    label: str  # what differs from the default, e.g. "mate 1 flipped"
    changes: list = field(default_factory=list)  # (mate index, field, value) to set on the real mates
    poses: dict = field(default_factory=dict)  # component -> (x, y, z, rx, ry, rz)
    translation_mm: float = 0.0  # summed distance the component origins moved from the start
    rotation_deg: float = 0.0  # summed turn of the components from the start
    movement: float = 0.0  # translation + turn expressed in mm at the model size (the ranking number)
    error: str = ""  # why there is no solution ("" = solved)


def _pose_tuple(c) -> tuple:  # a component's placement
    return (c.x, c.y, c.z, c.rx, c.ry, c.rz)  # numbers


def movement_between(start: dict, end: dict, scale_mm: float) -> tuple[float, float, float]:  # (translation mm, rotation deg, ranking number) between two sets of placements
    tr = rot = 0.0  # sums
    for n, a in start.items():  # each component
        b = end.get(n, a)  # its end placement
        tr += math.dist(a[:3], b[:3])  # origin moved
        ra, rb = m3.euler_to_mat(*a[3:]), m3.euler_to_mat(*b[3:])  # rotations
        rel = m3.matmul(m3.transpose(ra), rb)  # relative turn
        c = max(-1.0, min(1.0, (rel[0][0] + rel[1][1] + rel[2][2] - 1.0) / 2.0))  # cosine of the turn angle
        rot += math.degrees(math.acos(c))  # angle
    return tr, rot, tr + math.radians(rot) * scale_mm  # ranking number


def _toggles(asm: Assembly, local: dict) -> list[tuple[int, str]]:  # (mate index, "flip" or "sense") of every mate that has a facing choice
    out = []  # result
    for i, m in enumerate(asm.mates):  # each mate
        if m.suppressed or m.kind not in TOGGLE_KINDS or m.ref_a is None or m.ref_b is None:  # not a candidate
            continue  # skip
        try:  # picks may be broken: then the plain solve reports it
            ra = am.resolve_ref(m.ref_a, am._source_shape(asm, local, m.a))  # geometry
            rb = am.resolve_ref(m.ref_b, am._source_shape(asm, local, m.b))  # geometry
        except FeatureError:  # unusable
            continue  # skip
        if ra.type == "plane" and rb.type == "plane" and m.kind in ("coincident", "distance"):  # face to face
            out.append((i, "flip"))  # faces can touch or face the same way
        elif ra.type == "axis" and rb.type == "axis":  # two axes
            out.append((i, "sense"))  # same way or opposite
    return out  # toggles


def _effective_sense(asm: Assembly, local: dict, i: int) -> float:  # +1 / -1: do the two axes of a mate point the same way now
    m = asm.mates[i]  # mate
    ra = am.resolve_ref(m.ref_a, am._source_shape(asm, local, m.a))  # a
    rb = am.resolve_ref(m.ref_b, am._source_shape(asm, local, m.b))  # b
    da = m3.matvec(am._pose_now(asm, asm.find(m.a))[0], ra.d)  # a's axis in the world
    db = m3.matvec(am._pose_now(asm, asm.find(m.b))[0], rb.d)  # b's axis in the world
    return 1.0 if m3.dot(da, db) >= 0 else -1.0  # sense


def alternates(asm: Assembly, local: dict) -> list[Alternate]:  # every distinct solution reachable by toggling facing choices, the default (as the mates are set now) first, then the others by increasing movement. The assembly itself is not changed.
    start = {c.name: _pose_tuple(c) for c in asm.components}  # where everything is now
    scale = am._scene_size(asm, local)  # model size
    toggles = _toggles(asm, local)  # choices
    base = copy.deepcopy(asm)  # trial copy
    am.solve_all(base, local)  # the default solution (raises on a real conflict)
    senses = {i: _effective_sense(base, local, i) for i, kind in toggles if kind == "sense"}  # what the default did for axis pairs
    results: list[Alternate] = []  # found

    def record(label: str, changes: list, trial: Assembly | None, error: str = "") -> None:  # add one result
        poses = {c.name: _pose_tuple(c) for c in trial.components} if trial is not None else {}  # placements
        tr, rot, mv = movement_between(start, poses, scale) if poses else (0.0, 0.0, math.inf)  # movement
        results.append(Alternate(label, changes, poses, tr, rot, mv, error))  # keep
    record("as set", [], base)  # default
    subsets = [list(s) for r in range(1, (len(toggles) if len(toggles) <= 4 else 1) + 1) for s in combinations(toggles, r)]  # choices to try
    for sub in subsets:  # each combination
        trial = copy.deepcopy(asm)  # fresh start from the same placement
        changes, names = [], []  # what is toggled
        for i, kind in sub:  # each toggled mate
            m = trial.mates[i]  # its copy
            if kind == "flip":  # face to face
                value = not asm.mates[i].flip  # opposite facing
                m.flip = value  # set
                changes.append((i, "flip", value))  # record
                names.append(f"mate {i + 1} {'flipped' if value else 'unflipped'}")  # label
            else:  # axes
                value = -int(senses[i])  # the sense the default did not take
                m.sense, m.flip = value, False  # force it
                changes.append((i, "sense", value))  # record
                names.append(f"mate {i + 1} axes {'opposite' if value < 0 else 'same way'}")  # label
        try:  # may have no solution
            am.solve_all(trial, local)  # solve
        except FeatureError as exc:  # conflict
            results.append(Alternate(", ".join(names), changes, {}, 0.0, 0.0, math.inf, str(exc)))  # report it
            continue  # next
        record(", ".join(names), changes, trial)  # keep
    solved = [r for r in results if not r.error]  # real solutions
    unique: list[Alternate] = []  # without duplicates
    for r in solved:  # each
        if not any(_same(r.poses, u.poses) for u in unique):  # new
            unique.append(r)  # keep
    default, rest = unique[0], sorted(unique[1:], key=lambda r: r.movement)  # default first
    return [default] + rest + [r for r in results if r.error]  # failures last


def _same(a: dict, b: dict, tol: float = 1e-4) -> bool:  # two placements equal (up to the tolerance, in mm and in the rotation matrix entries scaled by 100)
    for n, p in a.items():  # each component
        q = b[n]  # other
        if math.dist(p[:3], q[:3]) > tol:  # moved
            return False  # different
        ra, rb = m3.euler_to_mat(*p[3:]), m3.euler_to_mat(*q[3:])  # rotations
        if any(abs(ra[i][j] - rb[i][j]) > tol / 100 for i in range(3) for j in range(3)):  # turned
            return False  # different
    return True  # same


def apply(asm: Assembly, alt: Alternate) -> None:  # make an alternate the live solution: set the toggles on the mates and the placements on the components
    for i, name, value in alt.changes:  # each toggle
        m = asm.mates[i]  # mate
        setattr(m, name, value)  # set
        if name == "sense":  # axis pair: the explicit sense replaces flip
            m.flip = False  # clear
    for n, p in alt.poses.items():  # placements
        c = asm.find(n)  # component
        c.x, c.y, c.z, c.rx, c.ry, c.rz = p  # set


def solve_nearest(asm: Assembly, local: dict) -> tuple[Alternate, list[Alternate]]:  # try every facing choice and keep the solution with the least movement from the start; returns (chosen, all). The mates' flip / sense flags are updated to match.
    alts = alternates(asm, local)  # all
    ok = [a for a in alts if not a.error]  # solved ones
    best = min(ok, key=lambda a: a.movement)  # lowest movement
    apply(asm, best)  # keep it
    am.solve_all(asm, local)  # settle states (joint zeros, patterns) on the chosen placement
    return best, alts  # result
