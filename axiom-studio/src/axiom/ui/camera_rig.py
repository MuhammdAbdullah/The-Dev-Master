"""Camera rig for 3D scenes: orbit, fly, first-person walk and follow modes, named views and bookmarks.

Pure maths (no Qt, no engine), so it is tested on its own and any renderer can use it. Units are
metres and degrees; z is up. Controls follow the common factory-simulator layout (layout only):
right-drag turns the camera, middle-drag pans, the wheel zooms, W A S D move in fly and walk modes.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # trigonometry
from dataclasses import dataclass, field, replace  # records

MODES = ("orbit", "fly", "walk", "follow")  # camera modes
EYE_HEIGHT = 1.7  # first-person eye height above the floor (m)


@dataclass  # one camera state
class CameraRig:  # where the camera is and how it moves
    mode: str = "orbit"  # orbit, fly, walk or follow
    target: tuple[float, float, float] = (2.5, 0.0, 0.8)  # orbit centre (m)
    yaw: float = -35.0  # heading of the view direction (degrees, 0 = looking along +y... see eye())
    pitch: float = 30.0  # angle looking down (degrees, 90 = straight down)
    dist: float = 9.0  # orbit distance (m)
    pos: tuple[float, float, float] = (0.0, -6.0, EYE_HEIGHT)  # eye position in fly and walk modes (m)
    fov: float = 50.0  # vertical field of view (degrees)
    follow_id: int = -1  # box id followed in follow mode
    bookmarks: dict[int, "CameraRig"] = field(default_factory=dict)  # saved views by slot number

    # ---- geometry -------------------------------------------------------
    def forward(self) -> tuple[float, float, float]:  # unit view direction
        cy, sy = math.cos(math.radians(self.yaw)), math.sin(math.radians(self.yaw))  # heading
        cp, sp = math.cos(math.radians(self.pitch)), math.sin(math.radians(self.pitch))  # pitch
        return (sy * cp, cy * cp, -sp)  # yaw 0 looks along +y, positive pitch looks down

    def right(self) -> tuple[float, float, float]:  # unit vector to the right of the view, level with the floor
        cy, sy = math.cos(math.radians(self.yaw)), math.sin(math.radians(self.yaw))  # heading
        return (cy, -sy, 0.0)  # perpendicular in the floor plane

    def eye(self) -> tuple[float, float, float]:  # camera position now
        if self.mode in ("orbit", "follow"):  # around the target
            f = self.forward()  # view direction
            return (self.target[0] - f[0] * self.dist, self.target[1] - f[1] * self.dist, self.target[2] - f[2] * self.dist)  # behind the target
        return self.pos  # free eye

    def look_at(self) -> tuple[float, float, float]:  # point the camera looks at
        if self.mode in ("orbit", "follow"):  # target
            return self.target  # centre
        f = self.forward()  # direction
        return (self.pos[0] + f[0], self.pos[1] + f[1], self.pos[2] + f[2])  # one metre ahead

    def ray(self, nx: float, ny: float, aspect: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:  # ray through a screen point (nx, ny in -1..1, y up)
        f, r = self.forward(), self.right()  # axes
        u = (r[1] * f[2] - r[2] * f[1], r[2] * f[0] - r[0] * f[2], r[0] * f[1] - r[1] * f[0])  # up = right x forward
        t = math.tan(math.radians(self.fov) / 2)  # half-height at unit distance
        d = tuple(f[i] + r[i] * nx * t * aspect + u[i] * ny * t for i in range(3))  # direction through the pixel
        n = math.sqrt(sum(c * c for c in d)) or 1.0  # length
        return self.eye(), (d[0] / n, d[1] / n, d[2] / n)  # origin and unit direction

    @staticmethod  # no state needed
    def ground_hit(origin: tuple[float, float, float], direction: tuple[float, float, float], z: float = 0.0) -> tuple[float, float] | None:  # where a ray meets the plane at height z
        if abs(direction[2]) < 1e-9:  # parallel to the floor
            return None  # no hit
        t = (z - origin[2]) / direction[2]  # ray parameter
        if t <= 0:  # behind the camera
            return None  # no hit
        return (origin[0] + direction[0] * t, origin[1] + direction[1] * t)  # point on the plane

    # ---- moves ----------------------------------------------------------
    def turn(self, dx_deg: float, dy_deg: float) -> None:  # right-drag: orbit around the target, or look around in fly and walk
        self.yaw = (self.yaw + dx_deg) % 360.0  # heading
        self.pitch = max(-85.0, min(89.0, self.pitch + dy_deg))  # pitch kept off the poles

    def pan(self, dx: float, dy: float) -> None:  # middle-drag: slide the target (orbit) or the eye (fly) in the view plane, metres
        r, f = self.right(), self.forward()  # axes
        flat = (f[0], f[1], 0.0)  # forward along the floor
        n = math.hypot(flat[0], flat[1]) or 1.0  # length
        ahead = (flat[0] / n, flat[1] / n)  # unit
        mx, my = -r[0] * dx + ahead[0] * dy, -r[1] * dx + ahead[1] * dy  # move in the floor plane
        if self.mode in ("orbit", "follow"):  # move the centre
            self.target = (self.target[0] + mx, self.target[1] + my, self.target[2])  # new centre
        else:  # move the eye
            self.pos = (self.pos[0] + mx, self.pos[1] + my, self.pos[2])  # new eye

    def zoom(self, steps: float) -> None:  # wheel: closer (positive) or further
        if self.mode in ("orbit", "follow"):  # distance
            self.dist = max(0.5, min(200.0, self.dist * (0.88 ** steps)))  # 12 % per step
        else:  # walk forwards or backwards
            self.move(steps * 0.5, 0.0, 0.0)  # half a metre per step

    def move(self, ahead: float, side: float, up: float) -> None:  # W A S D (and Q E in fly): metres along the view, right and up
        f, r = self.forward(), self.right()  # axes
        if self.mode == "walk":  # walking stays level at eye height
            n = math.hypot(f[0], f[1]) or 1.0  # flat forward length
            f = (f[0] / n, f[1] / n, 0.0)  # level
            up = 0.0  # no flying
        if self.mode in ("orbit", "follow"):  # move the target along the floor
            n = math.hypot(f[0], f[1]) or 1.0  # flat
            self.target = (self.target[0] + f[0] / n * ahead + r[0] * side, self.target[1] + f[1] / n * ahead + r[1] * side, self.target[2] + up)  # new centre
            return  # done
        x, y, z = self.pos  # eye
        x, y, z = x + f[0] * ahead + r[0] * side, y + f[1] * ahead + r[1] * side, z + f[2] * ahead + up  # moved
        if self.mode == "walk":  # feet on the floor
            z = EYE_HEIGHT  # eye height
        self.pos = (x, y, max(0.1, z))  # never under the floor

    def set_mode(self, mode: str) -> None:  # switch mode, keeping the picture where possible
        if mode not in MODES:  # unknown
            raise ValueError(f"Unknown camera mode {mode}")  # refuse
        if mode == self.mode:  # same
            return  # nothing
        eye = self.eye()  # where the camera is now
        if mode in ("fly", "walk"):  # free eye starts where the camera was
            self.pos = (eye[0], eye[1], EYE_HEIGHT if mode == "walk" else eye[2])  # eye
            if mode == "walk":  # look ahead, not down
                self.pitch = 5.0  # nearly level
        elif self.mode in ("fly", "walk"):  # back to orbiting: target in front of the eye
            f = self.forward()  # direction
            self.dist = max(2.0, self.dist)  # sensible distance
            self.target = (eye[0] + f[0] * self.dist, eye[1] + f[1] * self.dist, max(0.0, eye[2] + f[2] * self.dist))  # centre ahead
        self.mode = mode  # switch

    def follow(self, centre: tuple[float, float, float], dt: float = 0.05) -> None:  # follow mode: glide the target towards a moving item
        k = min(1.0, dt * 6.0)  # smoothing
        self.target = tuple(self.target[i] + (centre[i] - self.target[i]) * k for i in range(3))  # type: ignore[assignment]  # eased target

    def named(self, name: str, lo: tuple[float, float, float], hi: tuple[float, float, float]) -> None:  # Top, Front, Side or Iso view of a box (m)
        self.fit(lo, hi)  # centre and distance
        yaw_pitch = {"Top": (0.0, 89.0), "Front": (0.0, 8.0), "Side": (90.0, 8.0), "Iso": (-35.0, 30.0)}  # angles
        self.yaw, self.pitch = yaw_pitch.get(name, (-35.0, 30.0))  # set
        if self.mode in ("fly", "walk"):  # named views orbit
            self.mode = "orbit"  # switch

    def fit(self, lo: tuple[float, float, float], hi: tuple[float, float, float]) -> None:  # frame a bounding box (m)
        self.target = tuple((lo[i] + hi[i]) / 2 for i in range(3))  # type: ignore[assignment]  # centre
        radius = max(0.5, math.dist(lo, hi) / 2)  # bounding sphere
        self.dist = radius / math.sin(math.radians(self.fov) / 2) * 0.75  # sphere mostly in view (cells are long and low, so a little tight)

    # ---- bookmarks ------------------------------------------------------
    def save_bookmark(self, slot: int) -> None:  # Ctrl+1..4
        self.bookmarks[slot] = replace(self, bookmarks={})  # copy without nested bookmarks

    def recall_bookmark(self, slot: int) -> bool:  # 1..4; False when the slot is empty
        b = self.bookmarks.get(slot)  # saved view
        if b is None:  # empty
            return False  # nothing
        self.mode, self.target, self.yaw, self.pitch, self.dist, self.pos, self.fov = b.mode, b.target, b.yaw, b.pitch, b.dist, b.pos, b.fov  # restore
        return True  # done

    def to_dict(self) -> dict:  # for saving with the scene
        keep = ("mode", "target", "yaw", "pitch", "dist", "pos", "fov")  # fields
        return {"view": {k: getattr(self, k) for k in keep}, "bookmarks": {str(k): {f: getattr(v, f) for f in keep} for k, v in self.bookmarks.items()}}  # plain data

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict) -> "CameraRig":  # rebuild a saved rig
        def one(d: dict) -> "CameraRig":  # one view
            return cls(**{k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items()})  # tuples back
        rig = one(data.get("view", {}))  # current view
        rig.bookmarks = {int(k): one(v) for k, v in data.get("bookmarks", {}).items()}  # saved views
        return rig  # rig
