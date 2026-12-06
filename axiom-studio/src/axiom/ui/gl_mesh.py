"""Pure-Python (numpy) mesh preparation for the GPU viewport: smooth vertex normals with a crease angle, feature and wire edges, per-face colours with pick tints, interleaved vertex buffers and draw ordering. No Qt, no OpenGL: unit-testable headless."""  # module purpose

from __future__ import annotations  # modern hints

from dataclasses import dataclass, field  # records

import numpy as np  # arrays

CREASE_DEG = 40.0  # neighbouring triangles whose normals differ by less than this are shaded smoothly; more makes a hard edge
WELD_TOL = 1e-4  # vertices closer than this (model units) count as one when finding neighbours
FLOATS_PER_VERTEX = 10  # x y z, nx ny nz, r g b a


def tri_array(tris) -> np.ndarray:  # list of ((x,y,z),)*3 -> (T,3,3) float64
    return np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)  # triangles


def face_normals(a: np.ndarray) -> np.ndarray:  # (T,3) unit normals (zero for degenerate triangles)
    n = np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0])  # unnormalised
    ln = np.linalg.norm(n, axis=1, keepdims=True)  # length
    return np.divide(n, ln, out=np.zeros_like(n), where=ln > 1e-30)  # unit


def weld_ids(a: np.ndarray, tol: float = WELD_TOL) -> np.ndarray:  # (T,3) integer id per corner; corners at the same place share an id
    keys = np.round(a.reshape(-1, 3) / tol).astype(np.int64)  # quantised positions
    _u, inv = np.unique(keys, axis=0, return_inverse=True)  # one id per distinct position
    return inv.reshape(-1).reshape(len(a), 3)  # back to triangles


def corner_angles(a: np.ndarray) -> np.ndarray:  # (T,3) interior angle at each corner (radians), used as smoothing weight
    out = np.zeros((len(a), 3))  # result
    for k in range(3):  # each corner
        e1, e2 = a[:, (k + 1) % 3] - a[:, k], a[:, (k + 2) % 3] - a[:, k]  # the two edges
        c = (e1 * e2).sum(axis=1) / np.maximum(np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1), 1e-30)  # cosine
        out[:, k] = np.arccos(np.clip(c, -1.0, 1.0))  # angle
    return out  # angles


def smooth_normals(a: np.ndarray, crease_deg: float = CREASE_DEG, ids: np.ndarray | None = None) -> np.ndarray:  # (T,3,3) normal per triangle corner: angle-weighted mean of the neighbouring face normals within the crease angle
    n_t = len(a)  # triangles
    fn = face_normals(a)  # flat normals
    if n_t == 0:  # empty
        return np.zeros((0, 3, 3))  # nothing
    ids = weld_ids(a) if ids is None else ids  # shared vertices
    ang = corner_angles(a).reshape(-1)  # weight per corner
    vid = ids.reshape(-1)  # vertex id per corner
    order = np.argsort(vid, kind="stable")  # corners grouped by vertex
    cnt = np.bincount(vid)  # corners per vertex
    start = np.concatenate([[0], np.cumsum(cnt)[:-1]])  # first slot of each group
    m = cnt[vid]  # group size of each corner
    base = start[vid]  # group start of each corner
    cos_limit = np.cos(np.radians(crease_deg))  # smoothing threshold
    mine = np.repeat(fn, 3, axis=0)  # this corner's own face normal
    acc = np.zeros((3 * n_t, 3))  # accumulated normal
    for j in range(int(cnt.max())):  # j-th neighbour of every corner
        act = np.nonzero(m > j)[0]  # corners whose group has a j-th member
        other = order[base[act] + j]  # that neighbour corner
        nb = fn[other // 3]  # its face normal
        ok = (nb * mine[act]).sum(axis=1) >= cos_limit  # within the crease angle
        acc[act[ok]] += nb[ok] * ang[other[ok]][:, None]  # angle-weighted
    ln = np.linalg.norm(acc, axis=1, keepdims=True)  # length
    out = np.where(ln > 1e-12, acc / np.maximum(ln, 1e-30), mine)  # fall back to the flat normal
    return out.reshape(n_t, 3, 3)  # per corner


def _edge_table(ids: np.ndarray):  # sorted edge keys: (key, triangle, corner) arrays ordered by key
    t = len(ids)  # triangles
    a = ids.reshape(-1)  # start vertex of each of the 3T edges
    b = ids[:, [1, 2, 0]].reshape(-1)  # end vertex
    lo, hi = np.minimum(a, b), np.maximum(a, b)  # undirected
    key = lo.astype(np.int64) * (int(ids.max()) + 1) + hi  # unique number per vertex pair
    order = np.argsort(key, kind="stable")  # group equal keys
    idx = np.arange(3 * t)  # edge number = triangle * 3 + corner
    return key[order], idx[order]  # sorted keys and the edge numbers


def feature_edges(a: np.ndarray, crease_deg: float = CREASE_DEG, ids: np.ndarray | None = None) -> np.ndarray:  # (M,2,3) segments on sharp, open and junction edges
    if len(a) == 0:  # empty
        return np.zeros((0, 2, 3))  # nothing
    ids = weld_ids(a) if ids is None else ids  # shared vertices
    fn = face_normals(a)  # flat normals
    key, idx = _edge_table(ids)  # sorted edges
    first = np.concatenate([[True], key[1:] != key[:-1]])  # first edge of each key
    gstart = np.nonzero(first)[0]  # group starts
    gcount = np.diff(np.concatenate([gstart, [len(key)]]))  # edges per key
    keep = []  # edge numbers to draw
    cos_limit = np.cos(np.radians(crease_deg))  # threshold
    two = gcount == 2  # manifold edges
    keep.extend(idx[gstart[~two]])  # open or junction edges always
    s2 = gstart[two]  # manifold groups
    e1, e2 = idx[s2], idx[s2 + 1]  # their two edges
    sharp = (fn[e1 // 3] * fn[e2 // 3]).sum(axis=1) < cos_limit  # normals differ enough
    keep.extend(e1[sharp])  # draw one of the pair
    keep = np.asarray(keep, dtype=np.int64)  # array
    return _segments(a, keep)  # to coordinates


def wire_edges(a: np.ndarray, ids: np.ndarray | None = None) -> np.ndarray:  # (M,2,3) every distinct triangle edge once
    if len(a) == 0:  # empty
        return np.zeros((0, 2, 3))  # nothing
    ids = weld_ids(a) if ids is None else ids  # shared vertices
    key, idx = _edge_table(ids)  # sorted edges
    first = np.concatenate([[True], key[1:] != key[:-1]])  # one per key
    return _segments(a, idx[first])  # coordinates


def _segments(a: np.ndarray, edge_numbers: np.ndarray) -> np.ndarray:  # edge number (triangle*3+corner) -> (M,2,3)
    tri, k = edge_numbers // 3, edge_numbers % 3  # triangle and corner
    return np.stack([a[tri, k], a[tri, (k + 1) % 3]], axis=1)  # start and end points


def polylines_to_segments(lines) -> np.ndarray:  # [(edge index, [points])] -> (M,2,3) line segments (true B-rep edges)
    segs = []  # result
    for _ei, pts in lines:  # each polyline
        p = np.asarray(pts, dtype=float).reshape(-1, 3)  # points
        if len(p) > 1:  # at least one segment
            segs.append(np.stack([p[:-1], p[1:]], axis=1))  # consecutive pairs
    return np.vstack(segs) if segs else np.zeros((0, 2, 3))  # all segments


def parse_colour(c) -> tuple[float, float, float, float]:  # "#RRGGBB", "#AARRGGBB", QColor-like or an rgba tuple -> floats 0..1
    if isinstance(c, str):  # hex string
        s = c.lstrip("#")  # digits
        if len(s) == 6:  # rgb
            return int(s[0:2], 16) / 255, int(s[2:4], 16) / 255, int(s[4:6], 16) / 255, 1.0  # opaque
        if len(s) == 8:  # argb (Qt order)
            return int(s[2:4], 16) / 255, int(s[4:6], 16) / 255, int(s[6:8], 16) / 255, int(s[0:2], 16) / 255  # with alpha
        raise ValueError(f"bad colour {c!r}")  # unknown
    if hasattr(c, "redF"):  # QColor
        return c.redF(), c.greenF(), c.blueF(), c.alphaF()  # components
    t = tuple(float(x) for x in c)  # sequence
    return (t[0], t[1], t[2], t[3] if len(t) > 3 else 1.0)  # rgba


def vertex_colours(n_tri: int, base, tri_face=None, face_colours: dict | None = None, marks: dict | None = None, alpha: float = 1.0) -> np.ndarray:  # (T,4) colour per triangle: body colour, then per-face colours, then pick tints (marks: face index -> colour)
    col = np.tile(np.asarray(parse_colour(base), dtype=np.float32), (n_tri, 1))  # body colour
    col[:, 3] *= alpha  # body transparency
    if tri_face is not None and len(tri_face) >= n_tri and n_tri:  # face map available
        tf = np.asarray(tri_face[:n_tri])  # face of each triangle
        for table, keep_alpha in ((face_colours, True), (marks, False)):  # appearances first, tints over them
            for face, c in (table or {}).items():  # each coloured face
                sel = tf == face  # its triangles
                if sel.any():  # present
                    rgba = np.asarray(parse_colour(c), dtype=np.float32)  # colour
                    if keep_alpha:  # a face colour keeps the body's transparency unless it carries its own
                        rgba[3] = rgba[3] * alpha if rgba[3] < 1.0 else alpha
                    else:  # picks are drawn opaque-ish
                        rgba[3] = max(alpha, 0.85)  # stay visible through a transparent body
                    col[sel] = rgba  # paint
    return col  # colours


def interleave(a: np.ndarray, normals: np.ndarray, colours: np.ndarray, shift=(0.0, 0.0, 0.0)) -> np.ndarray:  # (3T,10) float32 buffer: position, normal, colour per vertex (shift lets the caller centre the model before the float32 cast)
    t = len(a)  # triangles
    pos = (a + np.asarray(shift, dtype=float)).reshape(-1, 3)  # positions
    col = np.repeat(colours, 3, axis=0)  # colour per corner
    return np.hstack([pos, normals.reshape(-1, 3), col]).astype(np.float32).reshape(3 * t, FLOATS_PER_VERTEX)  # packed


def segments_buffer(seg: np.ndarray, shift=(0.0, 0.0, 0.0)) -> np.ndarray:  # (M,2,3) -> (2M,3) float32 line list
    return (seg + np.asarray(shift, dtype=float)).reshape(-1, 3).astype(np.float32)  # packed


@dataclass
class BodyMesh:  # CPU-side data of one body, built once and reused until the body changes
    tris: np.ndarray  # (T,3,3) body coordinates
    normals: np.ndarray  # (T,3,3) smooth normals
    flat_normals: np.ndarray  # (T,3)
    feature: np.ndarray  # (M,2,3) edge lines drawn on the shaded model
    wire: np.ndarray  # (K,2,3) edges drawn in wireframe
    tri_face: list = field(default_factory=list)  # face index per triangle ([] when unknown)


def build_body_mesh(tris, pick=None, crease_deg: float = CREASE_DEG) -> BodyMesh:  # prepare one body; with a PickMesh the true B-rep edges are used for edge lines
    a = tri_array(tris)  # triangles
    ids = weld_ids(a) if len(a) else np.zeros((0, 3), dtype=np.int64)  # shared vertices
    fn = face_normals(a) if len(a) else np.zeros((0, 3))  # flat normals
    normals = smooth_normals(a, crease_deg, ids) if len(a) else np.zeros((0, 3, 3))  # smooth
    brep = polylines_to_segments(pick.edge_lines) if pick is not None and getattr(pick, "edge_lines", None) else None  # exact edges when known
    feature = brep if brep is not None and len(brep) else feature_edges(a, crease_deg, ids)  # exact or detected
    wire = brep if brep is not None and len(brep) else wire_edges(a, ids)  # wireframe: exact edges, else every triangle edge
    return BodyMesh(a, normals, fn, feature, wire, list(pick.tri_face) if pick is not None else [])  # record


def draw_order(depths: list[float], alphas: list[float], hidden: list[bool]) -> tuple[list[int], list[int]]:  # (opaque body numbers in submission order, translucent body numbers far to near); depth = distance along the view direction, larger = farther
    opaque = [i for i in range(len(depths)) if not hidden[i] and alphas[i] >= 0.999]  # solid bodies write depth
    glass = sorted((i for i in range(len(depths)) if not hidden[i] and alphas[i] < 0.999), key=lambda i: -depths[i])  # blended back to front
    return opaque, glass  # two passes
