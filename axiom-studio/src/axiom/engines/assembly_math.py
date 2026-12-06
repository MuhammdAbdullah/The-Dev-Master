"""Small pure-Python linear algebra for the assembly solver: 3-vectors, rotation matrices, Euler angles, Levenberg-Marquardt least squares, rank and null space. No numpy needed. Sizes are tiny (6 unknowns per movable component)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # trig
from typing import Callable  # type hints

Vec = tuple[float, float, float]  # 3-vector
Mat = list[list[float]]  # row-major matrix


# ---- vectors ---------------------------------------------------------------------------
def add(a, b) -> Vec:  # a + b
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])  # sum


def sub(a, b) -> Vec:  # a - b
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # difference


def scale(a, k: float) -> Vec:  # k * a
    return (a[0] * k, a[1] * k, a[2] * k)  # scaled


def dot(a, b) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # sum of products


def cross(a, b) -> Vec:  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # right-hand rule


def norm(a) -> float:  # length
    return math.sqrt(dot(a, a))  # euclid


def unit(a) -> Vec:  # length 1 (zero stays zero)
    n = norm(a)  # length
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-15 else (0.0, 0.0, 0.0)  # divide


def perpendicular(d) -> Vec:  # some unit vector at right angles to d
    d = unit(d)  # direction
    helper = (1.0, 0.0, 0.0) if abs(d[0]) < 0.9 else (0.0, 1.0, 0.0)  # least aligned axis
    return unit(cross(d, helper))  # at right angles


# ---- matrices --------------------------------------------------------------------------
def identity() -> Mat:  # 3 x 3 identity
    return [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]  # rows


def matmul(a: Mat, b: Mat) -> Mat:  # a times b (3 x 3)
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]  # product


def matvec(a: Mat, v) -> Vec:  # a times v
    return (a[0][0] * v[0] + a[0][1] * v[1] + a[0][2] * v[2], a[1][0] * v[0] + a[1][1] * v[1] + a[1][2] * v[2], a[2][0] * v[0] + a[2][1] * v[1] + a[2][2] * v[2])  # rows dot v


def transpose(a: Mat) -> Mat:  # a^T (3 x 3)
    return [[a[j][i] for j in range(3)] for i in range(3)]  # swapped


def rot_axis(axis, angle: float) -> Mat:  # rotation about a unit axis by an angle in radians (Rodrigues)
    x, y, z = unit(axis)  # axis
    c, s = math.cos(angle), math.sin(angle)  # trig
    t = 1.0 - c  # shorthand
    return [[c + x * x * t, x * y * t - z * s, x * z * t + y * s], [y * x * t + z * s, c + y * y * t, y * z * t - x * s], [z * x * t - y * s, z * y * t + x * s, c + z * z * t]]  # matrix


def rotvec(v) -> Mat:  # rotation matrix of a rotation vector (axis * angle)
    a = norm(v)  # angle
    if a < 1e-14:  # tiny: first order
        return [[1.0, -v[2], v[1]], [v[2], 1.0, -v[0]], [-v[1], v[0], 1.0]]  # identity plus skew matrix
    return rot_axis(v, a)  # exact


def align(frm, to) -> Mat:  # smallest rotation that turns direction frm onto direction to
    a, b = unit(frm), unit(to)  # directions
    c = dot(a, b)  # cosine
    if c > 1.0 - 1e-12:  # already there
        return identity()  # nothing
    if c < -1.0 + 1e-12:  # opposite: half turn about any perpendicular
        return rot_axis(perpendicular(a), math.pi)  # half turn
    return rot_axis(cross(a, b), math.acos(max(-1.0, min(1.0, c))))  # about the common perpendicular


def euler_to_mat(rx: float, ry: float, rz: float) -> Mat:  # R = Rz Ry Rx with angles in degrees (x applied first, as assembly.place does)
    return matmul(rot_axis((0, 0, 1), math.radians(rz)), matmul(rot_axis((0, 1, 0), math.radians(ry)), rot_axis((1, 0, 0), math.radians(rx))))  # product


def mat_to_euler(r: Mat) -> tuple[float, float, float]:  # inverse of euler_to_mat, degrees
    sy = max(-1.0, min(1.0, -r[2][0]))  # sin(ry)
    ry = math.asin(sy)  # pitch
    if abs(sy) < 1.0 - 1e-9:  # normal case
        rx, rz = math.atan2(r[2][1], r[2][2]), math.atan2(r[1][0], r[0][0])  # roll and yaw
    else:  # gimbal lock: put everything into x
        rz, rx = 0.0, math.atan2(-r[1][2], r[1][1])  # fold yaw into roll
    return (math.degrees(rx), math.degrees(ry), math.degrees(rz))  # degrees


def signed_angle(a, b, axis) -> float:  # angle from a to b about axis, radians in (-pi, pi]
    ax = unit(axis)  # axis
    pa = unit(sub(a, scale(ax, dot(a, ax))))  # a without its axial part
    pb = unit(sub(b, scale(ax, dot(b, ax))))  # b without its axial part
    return math.atan2(dot(ax, cross(pa, pb)), dot(pa, pb))  # signed


def wrap(angle: float) -> float:  # into (-pi, pi]
    return (angle + math.pi) % (2 * math.pi) - math.pi  # wrapped


# ---- least squares -----------------------------------------------------------------------
def solve_linear(a: Mat, b: list[float]) -> list[float]:  # Gaussian elimination with partial pivoting; singular pivots give a zero component
    n = len(b)  # size
    m = [row[:] + [b[i]] for i, row in enumerate(a)]  # augmented
    for c in range(n):  # each column
        p = max(range(c, n), key=lambda r: abs(m[r][c]))  # pivot row
        if abs(m[p][c]) < 1e-14:  # singular direction
            continue  # leave it
        m[c], m[p] = m[p], m[c]  # swap
        for r in range(n):  # eliminate
            if r != c:  # other rows
                f = m[r][c] / m[c][c]  # factor
                if f:  # needed
                    for k in range(c, n + 1):  # row operation
                        m[r][k] -= f * m[c][k]  # subtract
    return [m[i][n] / m[i][i] if abs(m[i][i]) > 1e-14 else 0.0 for i in range(n)]  # solution


def jacobian(fun: Callable[[list[float]], list[float]], x: list[float], r0: list[float], eps: float = 1e-6) -> Mat:  # forward-difference Jacobian, rows = residuals
    cols = []  # one column per unknown
    for j in range(len(x)):  # each unknown
        xp = x[:]  # copy
        xp[j] += eps  # nudge
        rp = fun(xp)  # residuals
        cols.append([(rp[i] - r0[i]) / eps for i in range(len(r0))])  # derivative
    return [[cols[j][i] for j in range(len(x))] for i in range(len(r0))]  # transpose to rows


def least_squares(fun: Callable[[list[float]], list[float]], x0: list[float], max_iter: int = 80, tol: float = 1e-10) -> tuple[list[float], list[float], int]:  # Levenberg-Marquardt; returns (x, residuals, iterations)
    x = x0[:]  # current
    r = fun(x)  # residuals
    cost = sum(v * v for v in r)  # squared norm
    lam = 1e-3  # damping
    for it in range(1, max_iter + 1):  # iterate
        if max((abs(v) for v in r), default=0.0) < tol:  # solved
            return x, r, it - 1  # done
        j = jacobian(fun, x, r)  # derivatives
        n = len(x)  # unknowns
        jtj = [[sum(j[k][a] * j[k][b] for k in range(len(r))) for b in range(n)] for a in range(n)]  # J^T J
        jtr = [sum(j[k][a] * r[k] for k in range(len(r))) for a in range(n)]  # J^T r
        improved = False  # did this iteration help
        for _try in range(12):  # raise damping until the step helps
            damped = [[jtj[a][b] + (lam * (1.0 + jtj[a][a]) if a == b else 0.0) for b in range(n)] for a in range(n)]  # J^T J + lambda D
            step = solve_linear(damped, [-v for v in jtr])  # Newton step
            xn = [x[i] + step[i] for i in range(n)]  # candidate
            rn = fun(xn)  # its residuals
            cn = sum(v * v for v in rn)  # its cost
            if cn < cost:  # better
                x, r, cost, improved = xn, rn, cn, True  # accept
                lam = max(lam / 5.0, 1e-12)  # trust more
                break  # next iteration
            lam *= 8.0  # trust less
        if not improved or max(abs(v) for v in step) < 1e-13:  # stuck or converged
            return x, r, it  # stop
    return x, r, max_iter  # out of iterations


def rank_and_null(j: Mat, ncols: int, tol: float = 1e-4) -> tuple[int, list[list[float]]]:  # rank of J by elimination and a basis of its null space (vectors of length ncols)
    m = [row[:] for row in j]  # work copy
    pivots: list[int] = []  # pivot column of each independent row
    row = 0  # next row to fix
    for c in range(ncols):  # each column
        if row >= len(m):  # out of rows
            break  # done
        p = max(range(row, len(m)), key=lambda r: abs(m[r][c]))  # best pivot
        if abs(m[p][c]) < tol:  # no pivot here
            continue  # a free column
        m[row], m[p] = m[p], m[row]  # swap
        piv = m[row][c]  # pivot value
        m[row] = [v / piv for v in m[row]]  # normalise
        for r in range(len(m)):  # clear the column
            if r != row:  # other rows
                f = m[r][c]  # factor
                if f:  # needed
                    m[r] = [m[r][k] - f * m[row][k] for k in range(ncols)]  # subtract
        pivots.append(c)  # remember
        row += 1  # next
    free = [c for c in range(ncols) if c not in pivots]  # free columns
    basis = []  # null space
    for f in free:  # one vector per free column
        v = [0.0] * ncols  # vector
        v[f] = 1.0  # free variable
        for i, pc in enumerate(pivots):  # dependent variables
            v[pc] = -m[i][f]  # from the reduced rows
        basis.append(v)  # keep
    return len(pivots), basis  # rank and null space
