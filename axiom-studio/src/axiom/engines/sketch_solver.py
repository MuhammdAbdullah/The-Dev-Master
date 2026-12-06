"""Small constraint solver for Axiom sketches (our own, pure Python; FreeCAD's planegcs is not used).

Relations: horizontal, vertical, coincident, equal, parallel, perpendicular, tangent, fixed.
Driving dimensions: length (line), radius and diameter (circle, arc).
Method: damped Gauss-Newton (Levenberg-Marquardt) on the entity numbers with a finite-difference Jacobian.
The step is the smallest change that satisfies the relations, so unconstrained parts stay where they were drawn.
Limits: rectangles and splines are not solved (a relation on them is refused); no point-to-point distance or angle dimensions yet.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass  # records

from .sketch_geom import arc_point  # arc end points

LINE_REL = ("horizontal", "vertical")  # one line
TWO_LINE_REL = ("parallel", "perpendicular")  # two lines
RELATIONS = ("horizontal", "vertical", "coincident", "equal", "parallel", "perpendicular", "tangent", "fixed")  # names
DIMENSIONS = ("length", "radius", "diameter")  # driving sizes


@dataclass  # plain record
class SolveResult:  # outcome of a solve
    ok: bool  # relations and dimensions satisfied
    residual: float  # remaining error (mm)
    iterations: int  # steps taken
    dof: int  # degrees of freedom left (variables minus independent constraints)
    message: str  # plain-language result


def _params(e) -> list[str]:  # names of the numbers that define an entity
    if e.kind == "line":  # line
        return ["a", "b", "c", "d"]  # ends
    if e.kind == "circle":  # circle
        return ["a", "b", "c"]  # centre, radius
    if e.kind == "arc":  # arc
        return ["a", "b", "c", "d", "e"]  # centre, radius, angles
    return []  # others are not solved


def _point(e, which: str) -> tuple[float, float]:  # a named point of an entity
    if which == "centre":  # circle or arc centre
        return (e.a, e.b)  # centre
    if e.kind == "line":  # line ends
        return (e.a, e.b) if which == "start" else (e.c, e.d)  # end points
    return arc_point(e, e.d if which == "start" else e.e)  # arc ends


def _residuals(sketch, rels: list[dict], start: dict) -> list[float]:  # error of every relation; zero means satisfied
    by_id = {e.id: e for e in sketch.entities}  # lookup
    out: list[float] = []  # residuals
    for r in rels:  # each constraint
        k = r["kind"]  # its kind
        ents = [by_id[i] for i in r["ents"]]  # entities involved
        if k == "horizontal":  # same y at both ends
            out.append(ents[0].d - ents[0].b)  # dy
        elif k == "vertical":  # same x at both ends
            out.append(ents[0].c - ents[0].a)  # dx
        elif k == "coincident":  # two points meet
            p, q = _point(ents[0], r["pts"][0]), _point(ents[1], r["pts"][1])  # the points
            out += [p[0] - q[0], p[1] - q[1]]  # both coordinates
        elif k == "equal":  # same length or radius
            out.append(_size(ents[0]) - _size(ents[1]))  # difference
        elif k in ("parallel", "perpendicular"):  # two lines
            a, b = ents  # lines
            la, lb = math.hypot(a.c - a.a, a.d - a.b) or 1.0, math.hypot(b.c - b.a, b.d - b.b) or 1.0  # lengths
            cross = ((a.c - a.a) * (b.d - b.b) - (a.d - a.b) * (b.c - b.a)) / (la * lb)  # sine of the angle
            dot = ((a.c - a.a) * (b.c - b.a) + (a.d - a.b) * (b.d - b.b)) / (la * lb)  # cosine
            out.append((cross if k == "parallel" else dot) * min(la, lb))  # scaled to mm
        elif k == "tangent":  # line to circle, or circle to circle
            out.append(_tangent_error(ents[0], ents[1], r.get("inside", False)))  # gap
        elif k == "fixed":  # keep the numbers it had
            for name in _params(ents[0]):  # each number
                out.append(getattr(ents[0], name) - start[(ents[0].id, name)])  # drift
        elif k in DIMENSIONS:  # driving size
            e = ents[0]  # entity
            val = float(r["value"])  # target
            cur = _size(e) if k == "length" else e.c if k == "radius" else 2 * e.c  # current
            out.append(cur - val)  # error
    return out  # list


def _size(e) -> float:  # length of a line, radius of a circle or arc
    if e.kind == "line":  # line
        return math.hypot(e.c - e.a, e.d - e.b)  # length
    return e.c  # radius


def _tangent_error(a, b, inside: bool) -> float:  # distance by which two curves miss being tangent
    if a.kind == "line" and b.kind != "line":  # line and circle
        length = math.hypot(a.c - a.a, a.d - a.b) or 1.0  # length
        dist = abs((a.c - a.a) * (b.b - a.b) - (a.d - a.b) * (b.a - a.a)) / length  # centre to line
        return dist - b.c  # equal to the radius when tangent
    if b.kind == "line" and a.kind != "line":  # swapped
        return _tangent_error(b, a, inside)  # same thing
    d = math.hypot(a.a - b.a, a.b - b.b)  # centre distance
    return d - abs(a.c - b.c) if inside else d - (a.c + b.c)  # internal or external tangency


def _check(sketch, rels: list[dict]) -> None:  # refuse relations that cannot be solved
    by_id = {e.id: e for e in sketch.entities}  # lookup
    for r in rels:  # each constraint
        if r["kind"] not in RELATIONS + DIMENSIONS:  # unknown
            raise ValueError(f"Unknown relation '{r['kind']}'")  # clear error
        for i in r["ents"]:  # entities
            if i not in by_id:  # deleted
                raise ValueError(f"Relation refers to entity {i}, which no longer exists")  # clear error
            if not _params(by_id[i]):  # rectangle or spline
                raise ValueError(f"Relations are not available for a {by_id[i].kind} (lines, circles and arcs only; explode rectangles into lines)")  # clear error
        kind = r["kind"]  # kind
        e0 = by_id[r["ents"][0]]  # first entity
        if kind in LINE_REL + ("length",) and e0.kind != "line":  # needs a line
            raise ValueError(f"'{kind}' needs a line")  # clear error
        if kind in TWO_LINE_REL and not all(by_id[i].kind == "line" for i in r["ents"]):  # needs two lines
            raise ValueError(f"'{kind}' needs two lines")  # clear error
        if kind in ("radius", "diameter") and e0.kind == "line":  # needs a round entity
            raise ValueError(f"'{kind}' needs a circle or an arc")  # clear error
        if kind == "equal" and (len(r["ents"]) != 2 or (by_id[r["ents"][0]].kind == "line") != (by_id[r["ents"][1]].kind == "line")):  # same type
            raise ValueError("'equal' needs two lines or two circles/arcs")  # clear error
        if kind == "tangent" and (len(r["ents"]) != 2 or all(by_id[i].kind == "line" for i in r["ents"])):  # not two lines
            raise ValueError("'tangent' needs a line and a circle/arc, or two circles/arcs")  # clear error


def _solve_linear(a: list[list[float]], b: list[float]) -> list[float]:  # Gaussian elimination with partial pivoting
    n = len(b)  # size
    m = [row[:] + [b[i]] for i, row in enumerate(a)]  # augmented matrix
    for c in range(n):  # each column
        piv = max(range(c, n), key=lambda r: abs(m[r][c]))  # pivot row
        m[c], m[piv] = m[piv], m[c]  # swap
        p = m[c][c]  # pivot
        if abs(p) < 1e-14:  # singular (damping prevents this)
            continue  # skip
        for r in range(c + 1, n):  # eliminate
            f = m[r][c] / p  # factor
            for k in range(c, n + 1):  # row update
                m[r][k] -= f * m[c][k]  # subtract
    x = [0.0] * n  # solution
    for r in range(n - 1, -1, -1):  # back substitution
        s = m[r][n] - sum(m[r][k] * x[k] for k in range(r + 1, n))  # rest
        x[r] = s / m[r][r] if abs(m[r][r]) > 1e-14 else 0.0  # unknown
    return x  # solution


def _rank(jac: list[list[float]], n: int) -> int:  # numerical rank of a matrix by elimination
    m = [row[:] for row in jac]  # copy
    rank = 0  # count
    for c in range(n):  # each column
        piv = max(range(rank, len(m)), key=lambda r: abs(m[r][c]), default=None)  # best row
        if piv is None or abs(m[piv][c]) < 1e-6:  # nothing usable
            continue  # next column
        m[rank], m[piv] = m[piv], m[rank]  # swap
        for r in range(rank + 1, len(m)):  # eliminate
            f = m[r][c] / m[rank][c]  # factor
            for k in range(c, n):  # update
                m[r][k] -= f * m[rank][k]  # subtract
        rank += 1  # one more independent
        if rank == len(m):  # all rows used
            break  # done
    return rank  # rank


def solve(sketch, rels: list[dict] | None = None, tol: float = 1e-7, max_iter: int = 200) -> SolveResult:  # move the entities until every relation holds
    rels = sketch.relations if rels is None else rels  # constraints
    if not rels:  # nothing to do
        return SolveResult(True, 0.0, 0, 0, "No relations")  # trivial
    _check(sketch, rels)  # validate
    slots = [(e, n) for e in sketch.entities for n in _params(e)]  # every variable
    start = {(e.id, n): getattr(e, n) for e, n in slots}  # values before solving
    x0 = [getattr(e, n) for e, n in slots]  # vector

    def put(x):  # write a vector into the entities
        for (e, n), v in zip(slots, x):  # each variable
            setattr(e, n, v)  # set

    def res(x):  # residual for a vector
        put(x)  # apply
        return _residuals(sketch, rels, start)  # errors

    x = x0[:]  # current
    r = res(x)  # residual
    lam, it = 1e-3, 0  # damping and counter
    n = len(x)  # variables
    jac: list[list[float]] = []  # Jacobian
    while it < max_iter and math.sqrt(sum(v * v for v in r)) > tol:  # until satisfied
        it += 1  # count
        jac = []  # rows = residuals
        base = r  # current residuals
        cols = []  # one column per variable
        for j in range(n):  # numeric derivative
            h = 1e-7 * max(1.0, abs(x[j]))  # step
            xp = x[:]  # shifted
            xp[j] += h  # move
            rp = res(xp)  # shifted residual
            cols.append([(rp[i] - base[i]) / h for i in range(len(base))])  # column
        jac = [[cols[j][i] for j in range(n)] for i in range(len(base))]  # transpose
        jtj = [[sum(jac[k][i] * jac[k][j] for k in range(len(base))) for j in range(n)] for i in range(n)]  # normal matrix
        jtr = [sum(jac[k][i] * base[k] for k in range(len(base))) for i in range(n)]  # gradient
        improved = False  # step accepted?
        for _ in range(12):  # raise damping until the step helps
            damped = [[jtj[i][j] + (lam if i == j else 0.0) for j in range(n)] for i in range(n)]  # add damping
            dx = _solve_linear(damped, [-v for v in jtr])  # step
            xn = [x[i] + dx[i] for i in range(n)]  # candidate
            rn = res(xn)  # its residual
            if sum(v * v for v in rn) < sum(v * v for v in base):  # better
                x, r, improved = xn, rn, True  # accept
                lam = max(lam / 5, 1e-12)  # relax damping
                break  # next iteration
            lam *= 10  # try more damping
        if not improved:  # stuck
            break  # give up
    err = math.sqrt(sum(v * v for v in r))  # final error
    if err > 1e-5:  # not solved: restore the drawing
        put(x0)  # undo
        return SolveResult(False, err, it, 0, f"The relations cannot all be satisfied (error {err:.4g} mm left). They conflict, or the sketch is over-constrained.")  # failure
    put(x)  # keep the solution
    res(x)  # refresh derived state
    jac = _jacobian(res, x, n)  # Jacobian at the solution, for the degree-of-freedom count
    dof = n - _rank(jac, n)  # remaining freedom
    return SolveResult(True, err, it, dof, f"Solved in {it} step(s); {dof} degree(s) of freedom left")  # success


def _jacobian(res, x, n) -> list[list[float]]:  # Jacobian at a point
    base = res(x)  # residual
    cols = []  # columns
    for j in range(n):  # each variable
        h = 1e-7 * max(1.0, abs(x[j]))  # step
        xp = x[:]  # shifted
        xp[j] += h  # move
        cols.append([(a - b) / h for a, b in zip(res(xp), base)])  # column
    res(x)  # restore the entities
    return [[cols[j][i] for j in range(n)] for i in range(len(base))]  # transpose
