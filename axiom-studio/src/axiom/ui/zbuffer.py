"""Pure numpy z-buffer rasterizer for the 3D view. The painter's algorithm in mesh_view.py sorts whole triangles, which is wrong for very concave parts (a deep pocket, ribs, an L bracket seen from the open side). This module decides visibility per pixel instead. Speed is about one Python loop pass per triangle, so mesh_view uses it only for meshes up to MAX_TRIS triangles and keeps the painter's path above that."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles

import numpy as np  # arrays

MAX_TRIS = 3000  # above this many triangles the painter's path is used (a pure Python loop per triangle)
SUPERSAMPLE = 2  # edges are drawn at this many times the resolution and averaged (cheap antialiasing)


def project(points: np.ndarray, yaw: float, pitch: float, cx: float, cy: float, scale: float, dist: float | None) -> tuple[np.ndarray, np.ndarray, np.ndarray]:  # same maths as CameraMixin.project_point, for many points; returns x, y, depth (larger = farther)
    y, pi = math.radians(yaw), math.radians(pitch)  # angles
    px, py, pz = points[..., 0], points[..., 1], points[..., 2]  # coordinates
    x1 = px * math.cos(y) - py * math.sin(y)  # rotate about z
    y1 = px * math.sin(y) + py * math.cos(y)  # rotate about z
    y2 = y1 * math.cos(pi) - pz * math.sin(pi)  # tilt: depth
    z2 = y1 * math.sin(pi) + pz * math.cos(pi)  # tilt: up
    if dist is None:  # orthographic
        return cx + x1 * scale, cy - z2 * scale, y2  # parallel
    f = dist / np.maximum(dist + y2, 1e-3 * dist)  # perspective divide
    depth = np.sqrt(x1 * x1 + z2 * z2 + (dist + y2) ** 2) - dist  # distance from the eye
    return cx + x1 * scale * f, cy - z2 * scale * f, depth  # screen position and depth


def render(width: int, height: int, sx: np.ndarray, sy: np.ndarray, sz: np.ndarray, colours: np.ndarray, edges: np.ndarray | None = None, edge_rgb: tuple[int, int, int] = (27, 31, 39), edge_bias: float = 0.0, ss: int = SUPERSAMPLE) -> np.ndarray:  # triangles (sx, sy, sz of shape (N, 3) in pixels and depth) with one RGB colour each (N, 3 uint8), optional edge segments (M, 2, 3) -> premultiplied RGBA image (height, width, 4) uint8
    w, h = width * ss, height * ss  # working size
    zbuf = np.full((h, w), np.inf, dtype=np.float32)  # nearest depth per pixel
    rgb = np.zeros((h, w, 3), dtype=np.uint8)  # colour per pixel
    cover = np.zeros((h, w), dtype=bool)  # drawn pixels
    X, Y = sx * ss, sy * ss  # working pixels
    for i in range(len(X)):  # each triangle
        x0, x1, x2 = X[i]  # corner x
        y0, y1, y2 = Y[i]  # corner y
        xmin, xmax = int(max(0, math.floor(min(x0, x1, x2)))), int(min(w - 1, math.floor(max(x0, x1, x2))))  # bounding box
        ymin, ymax = int(max(0, math.floor(min(y0, y1, y2)))), int(min(h - 1, math.floor(max(y0, y1, y2))))  # bounding box
        if xmin > xmax or ymin > ymax:  # off screen
            continue  # skip
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)  # twice the signed area
        if abs(area) < 1e-9:  # edge-on
            continue  # nothing to fill
        px = np.arange(xmin, xmax + 1) + 0.5  # pixel centres
        py = (np.arange(ymin, ymax + 1) + 0.5)[:, None]  # pixel centres
        w0 = ((x1 - px) * (y2 - py) - (x2 - px) * (y1 - py)) / area  # barycentric weights
        w1 = ((x2 - px) * (y0 - py) - (x0 - px) * (y2 - py)) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)  # covered pixels (shared edges leave no gaps)
        z = w0 * sz[i, 0] + w1 * sz[i, 1] + w2 * sz[i, 2]  # interpolated depth
        win = zbuf[ymin:ymax + 1, xmin:xmax + 1]  # view into the buffers
        take = inside & (z < win)  # nearer than what is there
        if not take.any():  # hidden
            continue  # next
        win[take] = z[take]  # keep depth
        rgb[ymin:ymax + 1, xmin:xmax + 1][take] = colours[i]  # colour
        cover[ymin:ymax + 1, xmin:xmax + 1][take] = True  # drawn
    if edges is not None and len(edges):  # feature edge lines, hidden where a nearer face covers them
        ex, ey, ez = edges[..., 0] * ss, edges[..., 1] * ss, edges[..., 2]  # working pixels and depth
        n = np.maximum(1, np.ceil(np.maximum(np.abs(ex[:, 1] - ex[:, 0]), np.abs(ey[:, 1] - ey[:, 0]))).astype(int))  # samples per segment
        seg = np.repeat(np.arange(len(edges)), n)  # segment of each sample
        k = np.arange(len(seg)) - np.repeat(np.cumsum(n) - n, n)  # index within the segment
        t = (k / np.repeat(n, n))  # position 0..1
        lx = ex[seg, 0] + (ex[seg, 1] - ex[seg, 0]) * t  # sample x
        ly = ey[seg, 0] + (ey[seg, 1] - ey[seg, 0]) * t  # sample y
        lz = ez[seg, 0] + (ez[seg, 1] - ez[seg, 0]) * t  # sample depth
        for dx in range(ss):  # stamp ss x ss pixels: a line about one output pixel wide
            for dy in range(ss):
                ix, iy = np.floor(lx).astype(int) + dx, np.floor(ly).astype(int) + dy  # pixel
                ok = (ix >= 0) & (ix < w) & (iy >= 0) & (iy < h)  # on screen
                ix, iy, zz = ix[ok], iy[ok], lz[ok]  # keep
                vis = zz <= zbuf[iy, ix] + edge_bias  # not behind a nearer face
                rgb[iy[vis], ix[vis]] = edge_rgb  # draw
                cover[iy[vis], ix[vis]] = True  # drawn
    out = np.zeros((height, width, 4), dtype=np.uint8)  # premultiplied RGBA
    if ss == 1:  # no averaging
        out[..., :3] = rgb * cover[..., None]  # colour where drawn
        out[..., 3] = cover * 255  # opaque where drawn
        return out  # image
    c = cover.reshape(height, ss, width, ss).sum(axis=(1, 3), dtype=np.uint16)  # covered sub-pixels per output pixel
    col = (rgb * cover[..., None]).reshape(height, ss, width, ss, 3).sum(axis=(1, 3), dtype=np.uint16)  # colour sums
    out[..., :3] = col // (ss * ss)  # premultiplied colour
    out[..., 3] = (c * 255) // (ss * ss)  # coverage as alpha
    return out  # image
