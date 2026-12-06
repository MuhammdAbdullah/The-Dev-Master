"""Split long triangles for the software renderer: it sorts triangles back to front by their centre, which is wrong for a big or thin triangle that spans the whole face (the top of a plate then shows folds and wedges). Small triangles sort correctly."""  # module purpose

from __future__ import annotations  # modern hints

import math  # lengths

Tri = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]  # three corners
MAX_PIECES = 40000  # safety limit on the refined mesh (beyond it the original triangles are drawn)


def _dist(p, q) -> float:  # distance between two points
    return math.sqrt((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2)  # euclid


def refine(tris: list[Tri], flags: list | None, max_len: float) -> list[tuple[int, Tri, tuple | None]]:  # (index of the original triangle, corners, feature-edge flags) with no edge longer than max_len
    out: list[tuple[int, Tri, tuple | None]] = []  # result
    for idx, t in enumerate(tris):  # each triangle
        fl = tuple(flags[idx]) if flags else None  # its three edge flags
        stack = [(t, fl)]  # triangles still to check
        while stack:  # bisect the longest edge until all are short
            tri, f = stack.pop()  # next
            lens = [_dist(tri[k], tri[(k + 1) % 3]) for k in range(3)]  # edge lengths
            k = max(range(3), key=lambda i: lens[i])  # longest edge
            if lens[k] <= max_len or len(out) > MAX_PIECES:  # short enough
                out.append((idx, tri, f))  # keep
                continue  # next
            a, b, c = tri[k], tri[(k + 1) % 3], tri[(k + 2) % 3]  # rotate so edge a-b is the longest
            m = tuple((a[i] + b[i]) / 2 for i in range(3))  # its midpoint
            fab, fbc, fca = (f[k], f[(k + 1) % 3], f[(k + 2) % 3]) if f else (False, False, False)  # flags rotated the same way
            stack.append(((a, m, c), (fab, False, fca) if f else None))  # first half
            stack.append(((m, b, c), (fab, fbc, False) if f else None))  # second half
    return out  # refined mesh
