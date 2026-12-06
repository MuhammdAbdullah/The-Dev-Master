"""Small geometry helpers shared by the schematic and board engines (millimetres, y pointing down like KiCad)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # trigonometry

Pt = tuple[float, float]  # one point in mm


def rotate(x: float, y: float, deg: float) -> Pt:  # turn a point about the origin, counter-clockwise as seen on screen (y down)
    if deg % 360 == 0:  # no turn
        return (x, y)  # unchanged
    a = math.radians(deg)  # angle in radians
    c, s = math.cos(a), math.sin(a)  # cosine and sine
    rx, ry = x * c + y * s, -x * s + y * c  # KiCad's screen rotation (y down)
    return (round(rx, 6), round(ry, 6))  # trim float noise so grid points stay exact


def snap(v: float, grid: float) -> float:  # nearest grid value
    return round(round(v / grid) * grid, 6) if grid > 0 else v  # snapped, float noise removed


def snap_pt(p: Pt, grid: float) -> Pt:  # snap both coordinates
    return (snap(p[0], grid), snap(p[1], grid))  # snapped point


def same(a: Pt, b: Pt, tol: float = 1e-3) -> bool:  # two points are the same connection point
    return abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol  # within a micron


def on_segment(p: Pt, a: Pt, b: Pt, tol: float = 1e-3) -> bool:  # point lies on the straight segment a-b
    dx, dy = b[0] - a[0], b[1] - a[1]  # segment direction
    length2 = dx * dx + dy * dy  # squared length
    if length2 < 1e-12:  # zero-length segment
        return same(p, a, tol)  # only the point itself
    t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2  # projection along the segment
    if t < -1e-9 or t > 1 + 1e-9:  # beyond the ends
        return False  # not on it
    qx, qy = a[0] + t * dx, a[1] + t * dy  # closest point
    return math.hypot(p[0] - qx, p[1] - qy) < tol  # close enough


def dist_point_segment(p: Pt, a: Pt, b: Pt) -> float:  # shortest distance from a point to a segment
    dx, dy = b[0] - a[0], b[1] - a[1]  # segment direction
    length2 = dx * dx + dy * dy  # squared length
    t = 0.0 if length2 < 1e-12 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))  # clamped projection
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))  # distance to the closest point


def manhattan_path(a: Pt, b: Pt, horizontal_first: bool = True) -> list[Pt]:  # two-leg 90 degree path, as schematic wires are drawn
    corner = (b[0], a[1]) if horizontal_first else (a[0], b[1])  # the bend point
    pts = [a, corner, b]  # three points
    return [p for i, p in enumerate(pts) if i == 0 or not same(p, pts[i - 1])]  # drop repeated points


def path_45(a: Pt, b: Pt, diagonal_first: bool = False) -> list[Pt]:  # PCB-style path: one straight leg and one 45 degree leg
    dx, dy = b[0] - a[0], b[1] - a[1]  # offsets
    adx, ady = abs(dx), abs(dy)  # sizes
    d = min(adx, ady)  # length of the diagonal part on each axis
    sx, sy = math.copysign(1, dx), math.copysign(1, dy)  # directions
    if diagonal_first:  # diagonal leg first
        corner = (a[0] + sx * d, a[1] + sy * d)  # end of the diagonal
    elif adx > ady:  # mostly horizontal: straight then diagonal
        corner = (b[0] - sx * d, a[1])  # end of the straight leg
    else:  # mostly vertical: straight then diagonal
        corner = (a[0], b[1] - sy * d)  # end of the straight leg
    pts = [a, (round(corner[0], 6), round(corner[1], 6)), b]  # three points
    return [p for i, p in enumerate(pts) if i == 0 or not same(p, pts[i - 1])]  # drop repeated points
