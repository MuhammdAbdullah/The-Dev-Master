"""Camera helpers for MeshView: perspective projection, field of view, camera and light presets."""  # module purpose

from __future__ import annotations  # modern hints

import math  # trig

CAMERA_PRESETS = {  # name -> (yaw, pitch) in degrees (same convention as MeshView.yaw / pitch)
    "Isometric": (-45.0, 35.264),  # equal foreshortening on all three axes (true isometric angles)
    "Dimetric": (-41.4, 20.7),  # two axes foreshortened equally, the third more (common engineering dimetric angles)
    "Trimetric": (-30.0, 25.0),  # three different foreshortenings
    "Default": (-35.0, 25.0),  # the startup view
}
LIGHT_PRESETS = {  # name -> light direction in model coordinates (x right, y back, z up)
    "Default": (0.3, -0.5, 0.8),
    "Top": (0.0, 0.0, 1.0),
    "Front": (0.0, -1.0, 0.2),
    "Left": (-1.0, -0.3, 0.4),
    "Right": (1.0, -0.3, 0.4),
    "Back": (0.0, 1.0, 0.3),
}
FOV_MIN, FOV_MAX = 10.0, 120.0  # allowed field of view in degrees


class CameraMixin:  # mixed into MeshView
    perspective = False  # True: perspective projection, False: orthographic
    fov_deg = 45.0  # vertical field of view in degrees (perspective only)
    light_dir = LIGHT_PRESETS["Default"]  # light direction used for shading
    light_name = "Default"  # name of the active light preset

    def camera_distance(self, size: float) -> float | None:  # eye distance from the model centre, in model units; None when orthographic
        if not self.perspective:  # orthographic
            return None  # no eye
        half = max(size, 1e-9) / 2  # half of the largest extent
        d = half / math.tan(math.radians(self.fov_deg) / 2)  # the model's half size just fills the field of view
        return max(d, 1.2 * half * math.sqrt(3))  # never inside the bounding sphere (keeps all points in front of the eye)

    def set_perspective(self, on: bool) -> None:  # switch projection
        self.perspective = bool(on)  # store
        self.update()  # repaint

    def set_fov(self, degrees: float) -> None:  # field of view
        self.fov_deg = max(FOV_MIN, min(FOV_MAX, float(degrees)))  # clamp
        self.update()  # repaint

    def apply_camera_preset(self, name: str) -> None:  # isometric, dimetric ...
        yaw, pitch = CAMERA_PRESETS[name]  # angles
        self.set_view(f"{name}", yaw, pitch)  # jump (also refits the zoom)

    def set_light_preset(self, name: str) -> None:  # light direction
        self.light_dir = LIGHT_PRESETS[name]  # direction
        self.light_name = name  # remember
        self.update()  # repaint

    @staticmethod
    def project_point(p, yaw: float, pitch: float, cx: float, cy: float, scale: float, dist: float | None = None) -> tuple[float, float, float]:  # 3D (centred) -> screen x, y and depth
        y, pi = math.radians(yaw), math.radians(pitch)  # angles
        x1 = p[0] * math.cos(y) - p[1] * math.sin(y)  # rotate about z
        y1 = p[0] * math.sin(y) + p[1] * math.cos(y)  # rotate about z
        y2 = y1 * math.cos(pi) - p[2] * math.sin(pi)  # tilt about x (depth, larger = farther)
        z2 = y1 * math.sin(pi) + p[2] * math.cos(pi)  # tilt about x (up)
        if dist is None:  # orthographic
            return cx + x1 * scale, cy - z2 * scale, y2  # parallel projection
        f = dist / max(dist + y2, 1e-3 * dist)  # perspective divide: points nearer the eye are magnified
        depth = math.sqrt(x1 * x1 + z2 * z2 + (dist + y2) ** 2) - dist  # distance from the eye, so ordering stays right off-axis
        return cx + x1 * scale * f, cy - z2 * scale * f, depth  # screen position and depth
