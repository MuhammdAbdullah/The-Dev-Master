"""Pure-Python (numpy) picking for the GPU viewport: ray against triangles (Moeller-Trumbore, vectorised) and screen-space distance to edge polylines. Works on the CPU copy of the mesh, so it needs no GL context and is unit-testable."""  # module purpose

from __future__ import annotations  # modern hints

import numpy as np  # arrays


def ray_triangles(origin: np.ndarray, direction: np.ndarray, tris: np.ndarray) -> tuple[int, float, np.ndarray] | None:  # nearest hit of a ray with (T,3,3) triangles: (triangle index, distance t along the unit direction, barycentric weights) or None; both faces count
    if len(tris) == 0:  # nothing to hit
        return None  # miss
    v0 = tris[:, 0]  # first corner
    e1, e2 = tris[:, 1] - v0, tris[:, 2] - v0  # edges
    p = np.cross(direction, e2)  # pvec
    det = (e1 * p).sum(axis=1)  # determinant
    ok = np.abs(det) > 1e-14  # not parallel
    inv = np.divide(1.0, det, out=np.zeros_like(det), where=ok)  # reciprocal
    s = origin - v0  # from corner to origin
    u = (s * p).sum(axis=1) * inv  # barycentric u
    q = np.cross(s, e1)  # qvec
    v = (direction * q).sum(axis=1) * inv  # barycentric v
    t = (e2 * q).sum(axis=1) * inv  # distance
    eps = 1e-9  # edge tolerance
    hit = ok & (u >= -eps) & (v >= -eps) & (u + v <= 1 + eps) & (t > 0)  # inside and in front
    if not hit.any():  # none
        return None  # miss
    idx = np.nonzero(hit)[0]  # candidates
    best = idx[np.argmin(t[idx])]  # nearest
    return int(best), float(t[best]), np.array([1 - u[best] - v[best], u[best], v[best]])  # result


def nearest_edge(screen_lines: list[tuple[int, np.ndarray]], px: float, py: float, max_px: float) -> tuple[float, int, int, float, float] | None:  # closest polyline within max_px pixels: (pixel distance, edge index, segment number, position u along the segment, ndc depth) or None; screen_lines holds (edge index, (N,3) pixel x, y, depth)
    best = None  # result
    for ei, s in screen_lines:  # each polyline
        if len(s) < 2:  # no segment
            continue  # skip
        a, b = s[:-1], s[1:]  # segment ends
        d = b[:, :2] - a[:, :2]  # directions
        ln2 = (d * d).sum(axis=1)  # squared lengths
        u = np.clip(np.divide(((px - a[:, 0]) * d[:, 0] + (py - a[:, 1]) * d[:, 1]), ln2, out=np.zeros_like(ln2), where=ln2 > 1e-12), 0.0, 1.0)  # position along each segment
        dist = np.hypot(a[:, 0] + u * d[:, 0] - px, a[:, 1] + u * d[:, 1] - py)  # pixel distance
        k = int(np.argmin(dist))  # closest segment
        if dist[k] <= max_px and (best is None or dist[k] < best[0]):  # close enough and better
            best = (float(dist[k]), ei, k, float(u[k]), float(a[k, 2] + u[k] * (b[k, 2] - a[k, 2])))  # keep
    return best  # nearest or None


def closest_on_segment(origin: np.ndarray, direction: np.ndarray, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, float]:  # point on segment a-b nearest to the ray, and the ray distance of the point (projection on the direction)
    d2 = b - a  # segment direction
    w = origin - a  # from the segment start to the ray origin
    aa, bb, cc = float(direction @ direction), float(direction @ d2), float(d2 @ d2)  # dot products
    dd, ee = float(direction @ w), float(d2 @ w)  # more
    den = aa * cc - bb * bb  # zero when parallel
    s = 0.0 if abs(den) < 1e-12 else (aa * ee - bb * dd) / den  # position along the segment (before clamping)
    s = max(0.0, min(1.0, s))  # stay on the segment
    pt = a + s * d2  # nearest point
    return pt, float((pt - origin) @ direction)  # point and distance along the ray
