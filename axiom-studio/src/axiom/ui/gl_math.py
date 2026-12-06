"""Pure-Python (numpy) camera maths for the GPU viewport: view and projection matrices, projection of points to pixels and pixel -> ray. No Qt, no OpenGL, so everything here is unit-testable headless. The camera reproduces MeshView's projection exactly (see CameraMixin.project_point), so overlays, the view cube and picking agree between the software and the GPU view."""  # module purpose

from __future__ import annotations  # modern hints

import math  # trig
from dataclasses import dataclass  # record

import numpy as np  # matrices


def view_rotation(yaw: float, pitch: float) -> np.ndarray:  # 3x3 matrix: model point (centred) -> (screen right, screen up, depth away from the eye)
    y, p = math.radians(yaw), math.radians(pitch)  # angles
    cy, sy, cp, sp = math.cos(y), math.sin(y), math.cos(p), math.sin(p)  # trig
    # x1 = x cy - y sy ; y1 = x sy + y cy ; depth = y1 cp - z sp ; up = y1 sp + z cp   (same as CameraMixin.project_point)
    return np.array([[cy, -sy, 0.0],  # right
                     [sp * sy, sp * cy, cp],  # up
                     [cp * sy, cp * cy, -sp]])  # depth, larger = farther


@dataclass
class GLCamera:  # everything needed to build the matrices for one frame
    yaw: float  # degrees
    pitch: float  # degrees
    width: int  # viewport pixels
    height: int  # viewport pixels
    scale: float  # pixels per model unit on the plane through the centre
    eye: float | None  # eye distance from the centre (model units), None = orthographic
    radius: float  # radius of the bounding sphere of the model (model units, about the centre)
    pan: tuple[float, float] = (0.0, 0.0)  # screen shift in pixels (x right, y down)

    @property
    def distance(self) -> float:  # distance of the camera plane from the centre
        return self.eye if self.eye is not None else 2.0 * max(self.radius, 1e-6)  # orthographic cameras sit two radii away

    def view_matrix(self) -> np.ndarray:  # 4x4: centred model -> eye space (x right, y up, looking down -z)
        m = np.eye(4)  # result
        r = view_rotation(self.yaw, self.pitch)  # rotation
        m[0, :3] = r[0]  # right
        m[1, :3] = r[1]  # up
        m[2, :3] = -r[2]  # -z = depth
        m[2, 3] = -self.distance  # push away from the eye
        return m  # view matrix

    def near_far(self) -> tuple[float, float]:  # clip distances along the view direction
        d, r = self.distance, max(self.radius, 1e-6) * 1.05  # centre distance and padded radius
        near = max(d - r, 1e-3 * d) if self.eye is not None else d - r  # perspective needs near > 0
        return near, d + r  # near and far

    def projection_matrix(self) -> np.ndarray:  # 4x4 OpenGL clip matrix (depth range -1..1), including the pan
        w, h = max(self.width, 1), max(self.height, 1)  # sizes
        near, far = self.near_far()  # clip planes
        px, py = 2.0 * self.pan[0] / w, -2.0 * self.pan[1] / h  # pan in normalised coordinates
        p = np.zeros((4, 4))  # result
        if self.eye is not None:  # perspective: focal length in pixels = scale * eye distance (what project_point does)
            fx, fy = self.scale * self.eye / (w / 2), self.scale * self.eye / (h / 2)  # normalised focal lengths
            p[0, 0], p[1, 1] = fx, fy  # x and y scale
            p[0, 2], p[1, 2] = -px, -py  # pan (survives the divide by w = -z)
            p[2, 2], p[2, 3] = -(far + near) / (far - near), -2.0 * far * near / (far - near)  # depth
            p[3, 2] = -1.0  # w = -z
        else:  # orthographic
            p[0, 0], p[1, 1] = self.scale / (w / 2), self.scale / (h / 2)  # scale
            p[0, 3], p[1, 3] = px, py  # pan
            p[2, 2], p[2, 3] = -2.0 / (far - near), -(far + near) / (far - near)  # depth
            p[3, 3] = 1.0  # w = 1
        return p  # projection

    def mvp(self) -> np.ndarray:  # projection * view
        return self.projection_matrix() @ self.view_matrix()  # combined

    def to_screen(self, pts) -> np.ndarray:  # (N,3) centred model points -> (N,3) pixels x, y (y down) and ndc depth -1..1
        a = np.atleast_2d(np.asarray(pts, dtype=float))  # points
        h = np.hstack([a, np.ones((len(a), 1))]) @ self.mvp().T  # clip coordinates
        ndc = h[:, :3] / h[:, 3:4]  # perspective divide
        return np.column_stack([self.width / 2 + ndc[:, 0] * self.width / 2, self.height / 2 - ndc[:, 1] * self.height / 2, ndc[:, 2]])  # pixels

    def ray(self, x: float, y: float) -> tuple[np.ndarray, np.ndarray]:  # pixel -> (origin, unit direction) in centred model coordinates
        nx, ny = (x - self.width / 2) / (self.width / 2), (self.height / 2 - y) / (self.height / 2)  # normalised device x, y
        inv = np.linalg.inv(self.mvp())  # clip -> model
        pts = []  # near and far points
        for z in (-1.0, 1.0):  # near and far plane
            q = inv @ np.array([nx, ny, z, 1.0])  # unproject
            pts.append(q[:3] / q[3])  # divide
        d = pts[1] - pts[0]  # direction
        return pts[0], d / (np.linalg.norm(d) or 1.0)  # origin and unit direction

    def eye_position(self) -> np.ndarray:  # camera position in centred model coordinates (perspective); for orthographic the point two radii away
        r = view_rotation(self.yaw, self.pitch)  # rotation
        return r.T @ np.array([0.0, 0.0, -self.distance])  # the eye sits at depth -distance


def bounds_of(arrays) -> tuple[np.ndarray, np.ndarray] | None:  # (low, high) of a list of (N,3) arrays, or None when empty
    parts = [a.reshape(-1, 3) for a in arrays if len(a)]  # non-empty
    if not parts:  # nothing
        return None  # empty scene
    allp = np.vstack(parts)  # every point
    return allp.min(axis=0), allp.max(axis=0)  # corners
