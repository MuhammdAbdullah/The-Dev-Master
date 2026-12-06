"""Screen-space hit testing for the mesh viewport. One PickIndex is built per view state (angles, zoom, size, bodies, hidden set): every visible triangle is projected once, then each mouse query only looks at the triangles near the cursor. With numpy installed the projection and the test are vectorised; without it a pure Python screen grid (CELL x CELL pixel buckets) does the same job. Both give the same answer as the old loop that projected every triangle on every mouse move (kept as MeshView.pick_face_reference for tests)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # projection

try:  # optional speed-up
    import numpy as np  # vectorised maths
except ImportError:  # plain Python grid instead
    np = None  # type: ignore[assignment]

CELL = 24  # pixels per grid bucket (pure Python path)


def numpy_available() -> bool:  # is the fast path possible here?
    return np is not None  # installed


class PickIndex:  # projected triangles, edge segments and vertices of one view state
    def __init__(self, view, frame, use_numpy: bool | None = None) -> None:  # project everything once
        centre, cx, cy, scale = frame  # view frame exactly as the drawing computes it
        self.view, self.eye = view, view._frame_eye  # the same projection as the picture
        self.centre, self.cx, self.cy, self.scale = centre, cx, cy, scale  # frame
        self.numpy = (np is not None) if use_numpy is None else bool(use_numpy and np is not None)  # which path
        self.tol = 0.01 * (max(view.width(), view.height()) / max(scale, 1e-9)) + 1e-3  # depth slack in model units: an edge lies on its faces
        self.body_pos: list[int] = []  # body number of each indexed body
        self.pickable: list[bool] = []  # does this body take picks (it has pick data and a name)
        self._tri_body: list = []  # per indexed body: first triangle number in the joined arrays
        self.n_tris = 0  # triangles indexed
        parts = []  # per body (N, 3, 3) world arrays or lists
        for bi, (tris, _c, off) in enumerate(view.bodies):  # each body
            if view._body_hidden(bi) or not tris:  # hidden bodies neither hit nor hide anything
                continue  # skip
            pick = view._body_pick[bi] if bi < len(view._body_pick) else None  # its map
            self.body_pos.append(bi)  # keep
            self.pickable.append(pick is not None and view.body_keys[bi] is not None)  # pickable
            self._tri_body.append(self.n_tris)  # first triangle of this body
            self.n_tris += len(tris)  # count
            parts.append((tris, off))  # raw data
        self._build_triangles(parts)  # project
        self._build_edges()  # segments of pickable bodies
        self._build_vertices()  # corner points of pickable bodies

    # ---- projection ---------------------------------------------------------------------
    def project(self, p) -> tuple[float, float, float]:  # one model point (body coordinates plus offset applied by the caller, centre not yet removed)
        return self.view._project((p[0] - self.centre[0], p[1] - self.centre[1], p[2] - self.centre[2]), self.cx, self.cy, self.scale, self.eye)  # screen x, y, depth

    def _project_array(self, w):  # (N, 3) numpy points (centre removed) -> sx, sy, depth arrays
        yaw, pit = math.radians(self.view.yaw), math.radians(self.view.pitch)  # angles
        x1 = w[:, 0] * math.cos(yaw) - w[:, 1] * math.sin(yaw)  # rotate about z
        y1 = w[:, 0] * math.sin(yaw) + w[:, 1] * math.cos(yaw)  # rotate about z
        y2 = y1 * math.cos(pit) - w[:, 2] * math.sin(pit)  # depth
        z2 = y1 * math.sin(pit) + w[:, 2] * math.cos(pit)  # up
        if self.eye is None:  # orthographic
            return self.cx + x1 * self.scale, self.cy - z2 * self.scale, y2  # parallel
        d = self.eye  # eye distance
        f = d / np.maximum(d + y2, 1e-3 * d)  # perspective divide
        depth = np.sqrt(x1 * x1 + z2 * z2 + (d + y2) ** 2) - d  # distance from the eye
        return self.cx + x1 * self.scale * f, self.cy - z2 * self.scale * f, depth  # perspective

    def _build_triangles(self, parts) -> None:  # project every triangle
        if self.numpy:  # vectorised
            xs, ys, ds = [], [], []  # per body arrays
            for tris, off in parts:  # each body
                raw = self.view._np_tris(tris)  # (N, 3, 3) array, cached per mesh
                w = (raw + np.asarray(off, dtype=float) - np.asarray(self.centre, dtype=float)).reshape(-1, 3)  # centred
                sx, sy, sd = self._project_array(w)  # screen
                xs.append(sx.reshape(-1, 3)); ys.append(sy.reshape(-1, 3)); ds.append(sd.reshape(-1, 3))  # keep
            if xs:  # something to index
                self.X, self.Y, self.D = np.concatenate(xs), np.concatenate(ys), np.concatenate(ds)  # (N, 3) each
            else:  # empty
                self.X = self.Y = self.D = np.zeros((0, 3))  # nothing
            self.x_lo, self.x_hi = self.X.min(axis=1) if self.n_tris else self.X, self.X.max(axis=1) if self.n_tris else self.X  # boxes
            self.y_lo, self.y_hi = self.Y.min(axis=1) if self.n_tris else self.Y, self.Y.max(axis=1) if self.n_tris else self.Y  # boxes
            return  # done
        self.tri: list = []  # per triangle: (x0, y0, d0, x1, y1, d1, x2, y2, d2)
        self.grid: dict = {}  # (column, row) -> triangle numbers
        w, h = self.view.width(), self.view.height()  # viewport
        n = 0  # triangle counter
        for tris, off in parts:  # each body
            for t in tris:  # each triangle
                s = [self.project((t[k][0] + off[0], t[k][1] + off[1], t[k][2] + off[2])) for k in range(3)]  # corners
                self.tri.append((s[0][0], s[0][1], s[0][2], s[1][0], s[1][1], s[1][2], s[2][0], s[2][1], s[2][2]))  # keep
                x0, x1 = min(q[0] for q in s), max(q[0] for q in s)  # box
                y0, y1 = min(q[1] for q in s), max(q[1] for q in s)  # box
                if x1 >= 0 and y1 >= 0 and x0 <= w and y0 <= h:  # on screen
                    for gx in range(int(max(x0, 0) // CELL), int(min(x1, w) // CELL) + 1):  # columns
                        for gy in range(int(max(y0, 0) // CELL), int(min(y1, h) // CELL) + 1):  # rows
                            self.grid.setdefault((gx, gy), []).append(n)  # register
                n += 1  # next
        # triangles are numbered across bodies in the same order as _tri_body

    def locate(self, tri_no: int) -> tuple[int, int]:  # (index into body_pos, triangle number inside that body)
        k = 0  # body slot
        for i, start in enumerate(self._tri_body):  # each body start
            if start <= tri_no:  # at or after this start
                k = i  # candidate
        return k, tri_no - self._tri_body[k]  # slot and local number

    # ---- faces --------------------------------------------------------------------------
    def nearest_face(self, px: float, py: float):  # (depth, triangle number, l0, l1, l2) of the nearest triangle under the pixel, or None
        if self.n_tris == 0:  # empty
            return None  # nothing
        if self.numpy:  # vectorised: box test, then barycentric on the few that pass
            idx = np.nonzero((self.x_lo <= px) & (self.x_hi >= px) & (self.y_lo <= py) & (self.y_hi >= py))[0]  # inside their boxes
            if idx.size == 0:  # nothing there
                return None  # miss
            x, y, d = self.X[idx], self.Y[idx], self.D[idx]  # candidates
            den = (y[:, 1] - y[:, 2]) * (x[:, 0] - x[:, 2]) + (x[:, 2] - x[:, 1]) * (y[:, 0] - y[:, 2])  # barycentric denominator
            ok = np.abs(den) > 1e-12  # not edge-on
            safe = np.where(ok, den, 1.0)  # avoid dividing by zero
            l0 = ((y[:, 1] - y[:, 2]) * (px - x[:, 2]) + (x[:, 2] - x[:, 1]) * (py - y[:, 2])) / safe  # weight 0
            l1 = ((y[:, 2] - y[:, 0]) * (px - x[:, 2]) + (x[:, 0] - x[:, 2]) * (py - y[:, 2])) / safe  # weight 1
            l2 = 1.0 - l0 - l1  # weight 2
            ok &= (np.minimum(np.minimum(l0, l1), l2) >= -1e-9)  # inside
            if not ok.any():  # none
                return None  # miss
            depth = np.where(ok, l0 * d[:, 0] + l1 * d[:, 1] + l2 * d[:, 2], np.inf)  # depth where valid
            k = int(np.argmin(depth))  # nearest
            return float(depth[k]), int(idx[k]), float(l0[k]), float(l1[k]), float(l2[k])  # result
        best = None  # pure Python path
        for n in self.grid.get((int(px // CELL), int(py // CELL)), ()):  # triangles registered in this bucket
            x0, y0, d0, x1, y1, d1, x2, y2, d2 = self.tri[n]  # corners
            den = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)  # barycentric denominator
            if abs(den) < 1e-12:  # edge-on
                continue  # skip
            l0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / den  # weight 0
            l1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / den  # weight 1
            l2 = 1.0 - l0 - l1  # weight 2
            if min(l0, l1, l2) < -1e-9:  # outside
                continue  # skip
            depth = l0 * d0 + l1 * d1 + l2 * d2  # smaller is nearer
            if best is None or depth < best[0]:  # nearer
                best = (depth, n, l0, l1, l2)  # keep
        return best  # result or None

    def face_depth(self, px: float, py: float) -> float | None:  # depth of the nearest surface under a pixel (None: empty background)
        hit = self.nearest_face(px, py)  # nearest triangle
        return None if hit is None else hit[0]  # its depth

    def visible(self, px: float, py: float, depth: float) -> bool:  # is a point at this depth in front of (or on) the nearest surface?
        d = self.face_depth(px, py)  # surface depth
        return d is None or depth <= d + self.tol  # nothing nearer

    # ---- edges and vertices -------------------------------------------------------------
    def _build_edges(self) -> None:  # projected polyline segments of the pickable bodies
        self.segs: list = []  # (slot, edge index, ax, ay, ad, bx, by, bd, p0, p1)
        for slot, bi in enumerate(self.body_pos):  # each indexed body
            pick = self.view._body_pick[bi] if bi < len(self.view._body_pick) else None  # map
            if pick is None or not self.pickable[slot]:  # not pickable
                continue  # skip
            off = self.view.bodies[bi][2]  # offset
            for ei, pts in pick.edge_lines:  # polylines
                s = [self.project((q[0] + off[0], q[1] + off[1], q[2] + off[2])) for q in pts]  # projected
                for k in range(len(s) - 1):  # segments
                    self.segs.append((slot, ei, s[k][0], s[k][1], s[k][2], s[k + 1][0], s[k + 1][1], s[k + 1][2], pts[k], pts[k + 1]))  # keep
        if self.numpy and self.segs:  # arrays for the vector test
            a = np.array([[s[2], s[3], s[4], s[5], s[6], s[7]] for s in self.segs])  # ax, ay, ad, bx, by, bd
            self.seg_arr = a  # keep

    def edge_candidates(self, px: float, py: float, radius: float):  # [(pixel distance, depth, slot, edge index, point)] of the segments within radius pixels, nearest first
        out = []  # result
        if not self.segs:  # none
            return out  # empty
        if self.numpy:  # vectorised distance
            a = self.seg_arr  # arrays
            dx, dy = a[:, 3] - a[:, 0], a[:, 4] - a[:, 1]  # directions
            ln2 = dx * dx + dy * dy  # squared lengths
            u = np.where(ln2 < 1e-12, 0.0, np.clip(((px - a[:, 0]) * dx + (py - a[:, 1]) * dy) / np.where(ln2 < 1e-12, 1.0, ln2), 0.0, 1.0))  # position along each
            dist = np.hypot(a[:, 0] + u * dx - px, a[:, 1] + u * dy - py)  # pixels
            for k in np.nonzero(dist <= radius)[0]:  # near ones
                s, uu = self.segs[int(k)], float(u[k])  # segment and position
                out.append((float(dist[k]), float(a[k, 2] + uu * (a[k, 5] - a[k, 2])), s[0], s[1], tuple(s[8][i] + uu * (s[9][i] - s[8][i]) for i in range(3)), (float(a[k, 0] + uu * dx[k]), float(a[k, 1] + uu * dy[k]))))  # candidate
        else:  # plain loop
            for s in self.segs:  # each segment
                ax, ay, ad, bx, by, bd = s[2:8]  # ends
                if px < min(ax, bx) - radius or px > max(ax, bx) + radius or py < min(ay, by) - radius or py > max(ay, by) + radius:  # far away
                    continue  # skip
                dx, dy = bx - ax, by - ay  # direction
                ln2 = dx * dx + dy * dy  # squared length
                u = 0.0 if ln2 < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ln2))  # position
                dist = math.hypot(ax + u * dx - px, ay + u * dy - py)  # pixels
                if dist <= radius:  # near
                    out.append((dist, ad + u * (bd - ad), s[0], s[1], tuple(s[8][i] + u * (s[9][i] - s[8][i]) for i in range(3)), (ax + u * dx, ay + u * dy)))  # candidate
        out.sort(key=lambda c: c[0])  # nearest first
        return out  # candidates

    def _build_vertices(self) -> None:  # projected corner points of the pickable bodies
        self.verts: list = []  # (slot, vertex index, sx, sy, depth, point)
        for slot, bi in enumerate(self.body_pos):  # each indexed body
            pick = self.view._body_pick[bi] if bi < len(self.view._body_pick) else None  # map
            if pick is None or not self.pickable[slot]:  # not pickable
                continue  # skip
            off = self.view.bodies[bi][2]  # offset
            for vi, q in getattr(pick, "vertices", ()):  # corner points
                s = self.project((q[0] + off[0], q[1] + off[1], q[2] + off[2]))  # projected
                self.verts.append((slot, vi, s[0], s[1], s[2], tuple(q)))  # keep

    def vertex_candidates(self, px: float, py: float, radius: float) -> list:  # [(pixel distance, depth, slot, vertex index, point, (x, y))] nearest first
        out = [(math.hypot(v[2] - px, v[3] - py), v[4], v[0], v[1], v[5], (v[2], v[3])) for v in self.verts if abs(v[2] - px) <= radius and abs(v[3] - py) <= radius]  # near ones
        out = [c for c in out if c[0] <= radius]  # round, not square
        out.sort(key=lambda c: c[0])  # nearest first
        return out  # candidates
