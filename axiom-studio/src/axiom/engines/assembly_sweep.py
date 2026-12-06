"""Continuous collision check along a joint motion. The old sweep tested interference only at fixed stops, so a thin part could pass through another between two stops. This one does three things:
1. Between two stops it builds, for every component, a swept bounding box (the boxes at both ends, grown by the largest sideways bulge of a turn: 2 x model size x (1 - cos(half the turn))). Pairs whose swept boxes do not touch cannot collide anywhere in that interval, so the interval is skipped without any solid test.
2. Intervals where some pair's swept boxes touch are halved again and again (adaptive steps) until they are no longer than `fine` (default 1 degree or 1 mm), and the exact solid overlap is tested at every refined stop.
3. At the first stop that collides, the interval back to the last clear stop is bisected until it is no longer than `tol` (default 0.1), which gives the first contact value.
Limits: between two refined stops of width `fine` only the swept boxes are certain, so a part thinner than the distance moved in one refined step can still be missed where two boxes keep touching; the contact value is the first value where the overlap volume exceeds 0.001 mm3, which is a hair after true first touch (about 0.04 degree for the hand-checked cases); the bulge bound assumes every point is within twice the model size of the turning axis."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # trig
from dataclasses import dataclass, field  # records
from itertools import combinations  # pairs

from . import assembly_alt as alt  # rotation angle helper
from . import assembly_math as m3  # vectors
from . import assembly_mates as am  # drive
from .assembly import Assembly, interference, placed_shapes  # checks
from .features import bbox  # extents


@dataclass  # plain record
class PathResult:  # a continuous sweep
    joint: str  # driver
    v0: float  # start value
    v1: float  # end value actually reached
    first_contact: float | None  # driver value of the first contact (middle of the bracket), None when the whole path is clear
    bracket: tuple[float, float] | None  # (last clear value, first colliding value), at most `tol` wide
    pairs: list[tuple[str, str]] = field(default_factory=list)  # components in contact at the first colliding value
    states: int = 0  # placements computed
    exact_checks: int = 0  # exact solid tests made
    intervals_skipped: int = 0  # intervals cleared by the swept boxes alone
    clamped: bool = False  # a limit ended the motion early
    note: str = "Between refined stops only the swept bounding boxes are certain; a part thinner than one refined step can be missed where boxes keep touching. The contact value is where the overlap volume first exceeds 0.001 mm3."  # limit

    def text(self) -> str:  # one line for the console
        if self.first_contact is None:  # clear
            return f"{self.joint}: no contact from {self.v0:g} to {self.v1:g} ({self.exact_checks} exact checks, {self.intervals_skipped} intervals cleared by boxes)"  # clear
        a, b = self.bracket  # bracket
        return f"{self.joint}: first contact at {self.first_contact:.3f} (between {a:.3f} clear and {b:.3f} touching), {', '.join(f'{p} / {q}' for p, q in self.pairs)}"  # contact


def sweep_path(asm: Assembly, local: dict, name: str, v0: float, v1: float, coarse_steps: int = 10, ignore: set | None = None, tol: float = 0.1, fine: float = 1.0, restore: bool = True) -> PathResult:  # move a joint from v0 to v1 and find the first contact value
    saved = [(c, (c.x, c.y, c.z, c.rx, c.ry, c.rz)) for c in asm.components]  # placements
    saved_vals = [(mm, mm.value) for mm in asm.mates]  # joint values
    ignore_set = {frozenset(p) for p in (ignore or set())}  # pairs that may touch
    scale = am._scene_size(asm, local)  # model size
    states: dict[float, dict] = {}  # value -> {"placed", "boxes", "poses", "hits"}
    res = PathResult(name, v0, v1, None, None)  # result

    def state(v: float) -> dict:  # the placement at a driver value
        v = round(v, 9)  # key
        if v not in states:  # not computed
            am.drive(asm, local, name, v)  # move there
            placed = placed_shapes(asm, local)  # solids
            states[v] = {"placed": placed, "boxes": {n: bbox(s) for n, s in placed.items()}, "poses": {c.name: (c.x, c.y, c.z, c.rx, c.ry, c.rz) for c in asm.components}, "hits": None}  # remember
            res.states += 1  # count
        return states[v]  # state

    def hits(v: float) -> list:  # exact overlaps at a value (not ignored)
        s = state(v)  # placement
        if s["hits"] is None:  # not tested
            s["hits"] = [h for h in interference(s["placed"]) if frozenset((h.a, h.b)) not in ignore_set]  # clashes
            res.exact_checks += 1  # count
        return s["hits"]  # overlaps

    def swept_touch(a: float, b: float) -> bool:  # can any pair collide between two values? (boxes only)
        sa, sb = state(a), state(b)  # both ends
        grown: dict[str, tuple] = {}  # swept box per component
        for n, ba in sa["boxes"].items():  # each
            bb = sb["boxes"][n]  # other end
            _t, deg, _m = alt.movement_between({n: sa["poses"][n]}, {n: sb["poses"][n]}, 1.0)  # turn between the ends
            pad = 2.0 * scale * (1.0 - math.cos(math.radians(deg) / 2.0)) + 1e-6  # sideways bulge of an arc over its chord
            grown[n] = (min(ba[0], bb[0]) - pad, min(ba[1], bb[1]) - pad, min(ba[2], bb[2]) - pad, max(ba[3], bb[3]) + pad, max(ba[4], bb[4]) + pad, max(ba[5], bb[5]) + pad)  # union grown
        for p, q in combinations(grown, 2):  # each pair
            if frozenset((p, q)) in ignore_set:  # may touch
                continue  # skip
            u, w = grown[p], grown[q]  # boxes
            if not (u[3] < w[0] or w[3] < u[0] or u[4] < w[1] or w[4] < u[1] or u[5] < w[2] or w[5] < u[2]):  # overlap
                return True  # candidate
        return False  # nobody can touch

    samples: list[float] = [round(v0, 9)]  # values that need an exact test, ascending along the motion
    try:  # always restore
        am.drive(asm, local, name, v0)  # go to the start
        points = [round(v0 + (v1 - v0) * i / max(coarse_steps, 1), 9) for i in range(coarse_steps + 1)]  # coarse stops
        last = points[0]  # last stop reached
        for a, b in zip(points, points[1:]):  # each coarse interval
            used, clamped, _rep = am.drive(asm, local, name, b)  # move (limits may stop it)
            if clamped:  # limit reached
                res.clamped, res.v1 = True, used  # note
                b = round(used, 9)  # end here
            if abs(b - a) < 1e-12:  # nothing left
                break  # stop
            stack = [(a, b)]  # intervals to look at
            order: list[float] = []  # refined stops of this interval
            while stack:  # refine where boxes touch
                lo, hi = stack.pop()  # interval
                if not swept_touch(lo, hi):  # cannot collide inside
                    res.intervals_skipped += 1  # count
                    continue  # skip
                order += [lo, hi]  # both ends need an exact test
                if abs(hi - lo) > fine * 1.0000001:  # still too wide
                    mid = round((lo + hi) / 2.0, 9)  # halve
                    stack += [(mid, hi), (lo, mid)]  # both halves
            samples += sorted(set(order), reverse=v1 < v0)  # in motion order
            last = b  # reached
            if clamped:  # stop
                break  # end
        res.v1 = last if not res.clamped else res.v1  # where it ended
        ordered = sorted(set(samples), reverse=v1 < v0)  # all values to test, along the motion
        prev = None  # last value known clear
        for v in ordered:  # walk
            h = hits(v)  # exact test
            if h:  # first collision
                lo = prev if prev is not None else v  # last clear value
                hi = v  # first colliding value
                while prev is not None and abs(hi - lo) > tol:  # bisect to the tolerance
                    mid = round((lo + hi) / 2.0, 9)  # halve
                    if hits(mid):  # collides
                        hi = mid  # earlier
                    else:  # clear
                        lo = mid  # later
                res.bracket = (lo, hi)  # between
                res.first_contact = (lo + hi) / 2.0  # estimate
                res.pairs = sorted({tuple(sorted((x.a, x.b))) for x in states[round(hi, 9)]["hits"] or hits(hi)})  # who touches
                break  # done
            prev = v  # clear so far
    finally:  # put everything back
        if restore:  # caller wants the start state back
            for c, v in saved:  # placements
                c.x, c.y, c.z, c.rx, c.ry, c.rz = v  # restore
            for mm, v in saved_vals:  # values
                mm.value = v  # restore
    return res  # result
