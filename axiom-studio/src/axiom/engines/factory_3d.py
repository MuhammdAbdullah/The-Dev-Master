"""3D model of a factory scene, built from the same Scene object as the 2D view, plus STEP export for FreeCAD.

Every call to bodies() rebuilds the solids from the scene's current layout and run state, so the
3D view can never drift from the 2D view: both read one Scene. Shapes are simple stand-ins
(boxes and faceted cylinders), not vendor device models. Units: the scene is in metres, solids
are in millimetres (the STEP writer's unit). Limits: no textures, no real device geometry, the
arm is drawn as a SCARA (two links and a quill) whatever robot is planned for the real cell.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import math  # rotations
from dataclasses import dataclass  # records
from pathlib import Path  # file paths

from . import factory_sim as fs  # scene model
from .step_writer import Solid, box, cylinder, prism, write_step  # solids and the STEP writer

BELT_Z = fs.BELT_Z  # belt top height above the floor (m), shared with the physics world
LIMITS_3D = "3D stand-in shapes generated from the scene layout; not real device models."  # stated limits

Tri = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]  # one triangle


@dataclass  # one coloured solid in the 3D scene
class Body:  # a solid tied to the scene part it came from
    part: str  # scene part name ("" for boxes)
    solid: Solid  # faces in millimetres
    colour: str  # display colour
    product: bool = False  # True for a moving box (left out of the layout STEP by default)


def _mm(v: float) -> float:  # metres -> millimetres
    return v * 1000.0  # scale


def _box(name: str, x0: float, y0: float, z0: float, lx: float, ly: float, lz: float) -> Solid:  # box from metres (min corner)
    return box(name, (_mm(lx), _mm(ly), _mm(lz)), (_mm(x0), _mm(y0), _mm(z0)))  # millimetre solid


def _cbox(name: str, cx: float, cy: float, z0: float, lx: float, ly: float, lz: float) -> Solid:  # box centred in x and y
    return _box(name, cx - lx / 2, cy - ly / 2, z0, lx, ly, lz)  # min corner


def _cyl(name: str, cx: float, cy: float, z0: float, r: float, h: float, facets: int = 16) -> Solid:  # vertical cylinder
    return cylinder(name, _mm(r), _mm(h), (_mm(cx), _mm(cy), _mm(z0)), facets)  # millimetre solid


def _bar(name: str, x0: float, y0: float, x1: float, y1: float, w: float, z0: float, z1: float) -> Solid:  # flat bar between two points
    dx, dy = x1 - x0, y1 - y0  # direction
    ln = math.hypot(dx, dy) or 1e-6  # length
    nx, ny = -dy / ln * w / 2, dx / ln * w / 2  # half-width normal
    pts = [(x0 + nx, y0 + ny), (x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny)]  # rectangle corners
    return prism(name, [(_mm(px), _mm(py)) for px, py in pts], _mm(z0), _mm(z1))  # extruded


def _belt_rect(c: fs.Conveyor) -> tuple[float, float, float, float]:  # conveyor footprint (x0, y0, lx, ly)
    if c.axis == "x":  # along x
        return c.x, c.y - c.width / 2, c.length, c.width  # rectangle
    return c.x - c.width / 2, c.y, c.width, c.length  # along y


def _lift(solid: Solid, dz: float) -> Solid:  # move a solid up by dz millimetres (part levels)
    return Solid(solid.name, [[(x, y, z + dz) for x, y, z in face] for face in solid.faces])  # shifted copy


def rotate_point(q: tuple[float, float, float, float], v: tuple[float, float, float]) -> tuple[float, float, float]:  # rotate a vector by a unit quaternion (w, x, y, z)
    w, qx, qy, qz = q  # parts
    tx, ty, tz = 2 * (qy * v[2] - qz * v[1]), 2 * (qz * v[0] - qx * v[2]), 2 * (qx * v[1] - qy * v[0])  # t = 2 q x v
    return (v[0] + w * tx + (qy * tz - qz * ty), v[1] + w * ty + (qz * tx - qx * tz), v[2] + w * tz + (qx * ty - qy * tx))  # v + w t + q x t


def box_pose(scene: fs.Scene, b: fs.Box) -> tuple[tuple[float, float, float], tuple[float, float, float, float]]:  # centre (m) and orientation of a box
    if scene.physics is not None and b.z > 0:  # real pose from the physics engine
        return (b.x, b.y, b.z), b.quat  # as simulated
    h = b.height()  # height
    z0 = BELT_Z  # 2D model: sits on the belt
    for a in scene.of(fs.RobotArm):  # held by an arm: rides with the quill
        if a.holding == b.id:  # this one
            z0 = BELT_Z + a.z + (a.stroke_z - a.tool_z)  # bottom at the belt top when the quill is fully down
    for ax in scene.of(fs.LinearAxis):  # held by a gripper axis
        if ax.holding == b.id:  # this one
            z0 = BELT_Z + ax.z + 0.02  # just above the belt
    return (b.x, b.y, z0 + h / 2), (1.0, 0.0, 0.0, 0.0)  # upright


def box_solid(name: str, centre: tuple[float, float, float], half: tuple[float, float, float], q: tuple[float, float, float, float]) -> Solid:  # oriented box in millimetres
    cx, cy, cz = centre  # centre (m)
    hx, hy, hz = half  # half sizes (m)
    corners = {}  # corner index -> rotated point (mm)
    for i, (sx, sy, sz) in enumerate(((-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1), (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1))):  # eight corners
        rx, ry, rz = rotate_point(q, (sx * hx, sy * hy, sz * hz))  # rotated offset
        corners[i] = (_mm(cx + rx), _mm(cy + ry), _mm(cz + rz))  # world mm
    loops = ((3, 2, 1, 0), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7))  # faces, counter-clockwise from outside
    return Solid(name, [[corners[i] for i in loop] for loop in loops])  # six faces


def bodies(scene: fs.Scene, include_boxes: bool = True, parts: list[str] | None = None) -> list[Body]:  # every solid of the cell, as it is now (parts: only these)
    out: list[Body] = []  # result
    tags = scene.tags  # live values (lamps)
    for p in scene.parts.values():  # each part
        if parts is not None and p.name not in parts:  # not asked for
            continue  # skip
        n = p.name  # short name
        first = len(out)  # bodies of this part start here (for the level lift)
        if isinstance(p, fs.Conveyor):  # frame, belt and four legs
            x0, y0, lx, ly = _belt_rect(p)  # footprint
            out.append(Body(n, _box(f"{n}_frame", x0, y0, BELT_Z - 0.12, lx, ly, 0.1), "#4B5563"))  # side frame
            out.append(Body(n, _box(f"{n}_belt", x0 + 0.01, y0 + 0.01, BELT_Z - 0.02, lx - 0.02, ly - 0.02, 0.02), "#262B33"))  # belt surface
            for k, (fx, fy) in enumerate(((x0 + 0.05, y0 + 0.02), (x0 + lx - 0.1, y0 + 0.02), (x0 + 0.05, y0 + ly - 0.07), (x0 + lx - 0.1, y0 + ly - 0.07))):  # leg corners
                out.append(Body(n, _box(f"{n}_leg{k + 1}", fx, fy, -p.z, 0.05, 0.05, BELT_Z - 0.12 + p.z), "#6B7280"))  # leg down to the floor (raised belts get longer legs)
            if p.end_stop:  # stop plate at the far end
                ex, ey = p.point(p.length, 0.0)  # end point
                sx, sy = (0.02, p.width) if p.axis == "x" else (p.width, 0.02)  # plate size
                out.append(Body(n, _cbox(f"{n}_stop", ex, ey, BELT_Z, sx, sy, 0.12), "#9CA3AF"))  # plate
        elif isinstance(p, fs.Emitter):  # feeder chute above the belt
            out.append(Body(n, _cbox(n, p.x, p.y, BELT_Z + 0.35, 0.35, 0.35, 0.3), "#38BDF8"))  # hopper
        elif isinstance(p, fs.PhotoEye):  # sender and reflector posts either side of the belt
            for k, side in enumerate((-1, 1)):  # two posts
                out.append(Body(n, _cbox(f"{n}_{'tx' if k == 0 else 'rx'}", p.x, p.y + side * p.span / 2, BELT_Z - 0.1, 0.04, 0.04, 0.25), "#FACC15" if tags.get(p.tag) else "#8A7A2A"))  # post
        elif isinstance(p, fs.ProximitySensor):  # cylindrical sensor body (inductive or capacitive)
            out.append(Body(n, _cyl(n, p.x, p.y, BELT_Z, 0.02, 0.08), ("#A78BFA" if p.metal_only else "#34D399") if not tags.get(p.tag) else "#F5F3FF"))  # sensor
        elif isinstance(p, fs.DistanceSensor):  # sensor head on a post
            out.append(Body(n, _cbox(n, p.x, p.y, BELT_Z + 0.05, 0.06, 0.06, 0.06), "#2DD4BF"))  # head
        elif isinstance(p, fs.VisionSensor):  # camera on a gantry post above the belt
            out.append(Body(n, _cbox(f"{n}_post", p.x, p.y + 0.45, 0.0, 0.05, 0.05, BELT_Z + 0.55), "#6B7280"))  # post
            out.append(Body(n, _bar(f"{n}_arm", p.x, p.y + 0.45, p.x, p.y, 0.05, BELT_Z + 0.5, BELT_Z + 0.55), "#6B7280"))  # arm over the belt
            out.append(Body(n, _cbox(n, p.x, p.y, BELT_Z + 0.4, 0.08, 0.08, 0.1), "#E879F9"))  # camera
        elif isinstance(p, fs.Scale):  # weighing plate flush with the belt
            out.append(Body(n, _cbox(n, p.x, p.y, BELT_Z - 0.03, p.w, p.h, 0.02), "#64748B"))  # plate
        elif isinstance(p, fs.Encoder):  # small wheel on the belt edge
            out.append(Body(n, _cyl(n, p.x, p.y, BELT_Z - 0.08, 0.03, 0.04), "#F472B6"))  # encoder
        elif isinstance(p, fs.Stopper):  # blade, raised above the belt when up
            out.append(Body(n, _cbox(n, p.x, p.y, BELT_Z - (0.0 if p.up else 0.085), 0.02, 0.3, 0.07), "#EF4444" if p.up else "#7F1D1D"))  # blade (down: below the belt top)
        elif isinstance(p, fs.Pusher):  # cylinder body, rod and plate
            d = p.direction  # push direction
            body_y = p.y + (0.0 if d < 0 else -0.4)  # body behind the plate
            out.append(Body(n, _box(f"{n}_body", p.x - 0.05, body_y, BELT_Z + 0.02, 0.1, 0.4, 0.1), "#F97316"))  # cylinder body
            face = p.face_y()  # plate face
            if abs(face - p.y) > 1e-3:  # rod visible when extended
                out.append(Body(n, _bar(f"{n}_rod", p.x, p.y, p.x, face, 0.02, BELT_Z + 0.06, BELT_Z + 0.08), "#D1D5DB"))  # rod
            out.append(Body(n, _cbox(f"{n}_plate", p.x, face + d * 0.01, BELT_Z + 0.01, p.plate, 0.02, 0.15), "#FB923C"))  # plate
        elif isinstance(p, fs.Bin):  # open tub: floor and four walls
            x0, y0, t, hh = p.x - p.w / 2, p.y - p.h / 2, 0.02, 0.5  # corner, wall thickness, wall height
            out.append(Body(n, _box(f"{n}_floor", x0, y0, 0.0, p.w, p.h, t), "#334155"))  # floor
            out.append(Body(n, _box(f"{n}_w1", x0, y0, t, p.w, t, hh), "#475569"))  # front wall
            out.append(Body(n, _box(f"{n}_w2", x0, y0 + p.h - t, t, p.w, t, hh), "#475569"))  # back wall
            out.append(Body(n, _box(f"{n}_w3", x0, y0 + t, t, t, p.h - 2 * t, hh), "#475569"))  # left wall
            out.append(Body(n, _box(f"{n}_w4", x0 + p.w - t, y0 + t, t, t, p.h - 2 * t, hh), "#475569"))  # right wall
        elif isinstance(p, fs.LightTower):  # column with three lamps
            out.append(Body(n, _cyl(f"{n}_pole", p.x, p.y, 0.0, 0.025, 1.6), "#6B7280"))  # pole
            for k, (tag, on_c, off_c) in enumerate(((p.green_tag, "#22C55E", "#14532D"), (p.amber_tag, "#F59E0B", "#78350F"), (p.red_tag, "#EF4444", "#7F1D1D"))):  # green bottom, red top
                out.append(Body(n, _cyl(f"{n}_lamp{k + 1}", p.x, p.y, 1.6 + k * 0.1, 0.045, 0.09), on_c if tags.get(tag) else off_c))  # lamp
        elif isinstance(p, fs.Button):  # pedestal and mushroom head
            out.append(Body(n, _cbox(f"{n}_stand", p.x, p.y, 0.0, 0.08, 0.08, 1.1), "#374151"))  # stand
            head = "#FCA5A5" if p.pressed else ("#DC2626" if p.latching else "#16A34A" if not p.normally_closed else "#B91C1C")  # head colour
            out.append(Body(n, _cyl(f"{n}_head", p.x, p.y, 1.1, 0.04 if p.latching else 0.025, 0.03), head))  # head
        elif isinstance(p, fs.LinearAxis):  # rail on posts and a carriage with gripper
            z = BELT_Z + 0.6  # rail height
            ex, ey = (p.x + p.stroke, p.y) if p.axis == "x" else (p.x, p.y + p.stroke)  # rail end
            out.append(Body(n, _bar(f"{n}_rail", p.x, p.y, ex, ey, 0.08, z, z + 0.08), "#94A3B8"))  # rail
            for k, (px, py) in enumerate(((p.x, p.y), (ex, ey))):  # two posts
                out.append(Body(n, _cbox(f"{n}_post{k + 1}", px, py, 0.0, 0.06, 0.06, z), "#6B7280"))  # post
            cx, cy = p.carriage()  # carriage
            out.append(Body(n, _cbox(f"{n}_carriage", cx, cy, z - 0.05, 0.14, 0.14, 0.13), "#38BDF8"))  # carriage
            out.append(Body(n, _cbox(f"{n}_gripper", cx, cy, BELT_Z + 0.22, 0.04, 0.04, z - BELT_Z - 0.27), "#CBD5E1"))  # gripper rod
        elif isinstance(p, fs.RobotArm):  # pedestal, two links and the quill
            z = p.height  # arm height
            out.append(Body(n, _cyl(f"{n}_base", p.x, p.y, 0.0, 0.12, z), "#0E7490"))  # pedestal
            ex, ey = p.elbow_point()  # elbow
            out.append(Body(n, _bar(f"{n}_link1", p.x, p.y, ex, ey, 0.12, z, z + 0.08), "#22D3EE"))  # upper arm
            out.append(Body(n, _bar(f"{n}_link2", ex, ey, p.tool_x, p.tool_y, 0.1, z + 0.08, z + 0.15), "#67E8F9"))  # forearm
            quill_bottom = BELT_Z + 0.2 + p.stroke_z - p.tool_z  # tool tip on the box top (the box rides under the quill)
            out.append(Body(n, _cyl(f"{n}_quill", p.tool_x, p.tool_y, quill_bottom, 0.025, max(z + 0.15 - quill_bottom, 0.1)), "#E5E7EB"))  # quill (never shorter than 10 cm, so the STEP solid stays valid)
        if p.z:  # raised to another level
            for k in range(first, len(out)):  # this part's solids
                out[k].solid = _lift(out[k].solid, _mm(p.z))  # move up
    if include_boxes:  # products
        lying = scene.physics.resting_poses() if scene.physics is not None else []  # boxes resting in bins or on the floor (physics only)
        for b in scene.boxes:  # each box on the line
            centre, q = box_pose(scene, b)  # where it is
            out.append(Body("", box_solid(f"box_{b.id}", centre, (b.size / 2, b.size / 2, b.height() / 2), q), box_colour(b), product=True))  # box
        for b, centre, q in lying:  # each finished box still in the world
            out.append(Body("", box_solid(f"box_{b.id}", centre, (b.size / 2, b.size / 2, b.height() / 2), q), box_colour(b), product=True))  # box
    return out  # all solids


def box_colour(b: fs.Box) -> str:  # display colour of a box by its kind
    return "#9CA3AF" if b.kind == "metal" else "#D97706"  # grey metal, cardboard brown plastic


def triangles(solid: Solid) -> list[Tri]:  # fan triangulation of the planar faces (faces are convex)
    tris: list[Tri] = []  # result
    for face in solid.faces:  # each face
        for i in range(1, len(face) - 1):  # fan from the first corner
            tris.append((face[0], face[i], face[i + 1]))  # triangle
    return tris  # all triangles


def extents(scene: fs.Scene) -> tuple[tuple[float, float, float], tuple[float, float, float]]:  # layout bounding box in mm (fixed view framing)
    pts = [v for b in bodies(scene, include_boxes=False) for f in b.solid.faces for v in f]  # every vertex
    if not pts:  # empty scene
        return (0.0, 0.0, 0.0), (1000.0, 1000.0, 1000.0)  # one metre cube
    lo = tuple(min(p[i] for p in pts) for i in range(3))  # low corner
    hi = tuple(max(p[i] for p in pts) for i in range(3))  # high corner
    return lo, hi  # box


def export_step(scene: fs.Scene, path: Path, include_boxes: bool = False) -> Path:  # the cell as a STEP file for FreeCAD
    solids = [b.solid for b in bodies(scene, include_boxes=include_boxes)]  # every solid
    return write_step(Path(path), scene.name or "Factory cell", solids)  # AP214 file
