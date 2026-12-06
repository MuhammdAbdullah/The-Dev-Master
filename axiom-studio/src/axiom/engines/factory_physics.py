"""Rigid-body physics for the factory scene: Bullet (zlib licence) through the Panda3D game engine (BSD-3).

The scene's own logic still decides what every actuator does (belt motor ramps, pusher strokes,
stopper blades, arm and gripper sequences, PLC tags). This module replaces only the box motion:
boxes are real rigid bodies with mass and size, so they fall, tip, collide, queue and stack.
Belts move boxes by friction at the contact points (a static belt slab plus a traction impulse
limited by mu * m * g), so a box that is held back by a blade or another box slips on the belt,
and a tall box that is stopped suddenly can tip over. Pushers and stopper blades are kinematic
bodies moved by the scene each step. Photo-eyes and distance sensors are real raycasts.

Units: metres, seconds, kilograms. Fixed substep 1/200 s inside each scene step (normally one
PLC base tick), so physics and the PLC stay on one clock.

Limits (shown with every run): Bullet's iterative contact solver, simple box shapes for parts,
the belt normal force is taken as the box's own weight (a box stacked on a box on the belt drives
like one box), no belt sag or roller gaps, sensor posts and sensor heads do not collide, belt and
item friction values are typical placeholders, not measured.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import math  # square roots and angles
from typing import TYPE_CHECKING, Any  # type hints

from . import factory_sim as fs  # scene model

if TYPE_CHECKING:  # only for type checkers
    from .factory_sim import Scene  # scene class

ENGINE = "Bullet 3 physics in Panda3D 1.10"  # engine label shown with every result
SUBSTEP = 1.0 / 200.0  # fixed physics substep (s)
GRAVITY = 9.81  # m/s2
MU_BELT = 0.6  # belt-to-box friction coefficient (typical rubber belt on cardboard; placeholder)
MU_BOX = 0.5  # box-to-box and box-to-steel friction (placeholder)
RESTITUTION = 0.05  # boxes barely bounce
MAX_RESTING = 60  # boxes kept lying in bins or on the floor for the picture (oldest removed first)
FLOOR_Z = 0.0  # floor height (m)


def available() -> bool:  # is Panda3D with its Bullet module installed
    try:  # optional dependency
        import panda3d.bullet  # noqa: F401  # Bullet physics module
        return True  # found
    except Exception:  # missing or broken
        return False  # not available


class PhysicsWorld:  # the Bullet world for one Scene
    """Build with PhysicsWorld(scene); the scene calls step(dt) and the sensors call the ray helpers."""  # class purpose

    FIDELITY = "Medium"  # real rigid bodies, simple shapes, placeholder friction
    LIMITS = (f"{ENGINE}: rigid bodies with friction, tipping and stacking; simple box shapes for parts; "  # stated limits (part 1)
              "placeholder friction values; sensor bodies do not collide; not a certified machine safety model.")  # stated limits (part 2)

    def __init__(self, scene: "Scene") -> None:  # empty world tied to a scene
        from panda3d.bullet import BulletWorld  # physics world class
        from panda3d.core import NodePath, Vec3  # scene graph root and vectors
        self.scene = scene  # the scene this world moves
        self.root = NodePath("factory_physics")  # parent of every body (no window needed)
        self.world = BulletWorld()  # Bullet dynamics world
        self.world.setGravity(Vec3(0, 0, -GRAVITY))  # gravity down the z axis
        self.statics: list[Any] = []  # static body node paths (floor, belts, bins, plates)
        self.belts: dict[Any, fs.Conveyor] = {}  # belt body node -> conveyor
        self.kinematic: dict[str, Any] = {}  # part name -> kinematic node path (pusher plates, stopper blades)
        self.boxes: dict[int, Any] = {}  # box id -> dynamic node path
        self.held: set[int] = set()  # ids of boxes that are kinematic because a gripper holds them
        self.resting: list[tuple[fs.Box, Any]] = []  # collected or dropped boxes still lying in the world (for the picture)
        self.time = 0.0  # simulated seconds inside this world
        self.steps = 0  # substeps taken (for tests and the status line)

    # ---- building -------------------------------------------------------
    def close(self) -> None:  # remove every body
        for np in self.statics + list(self.kinematic.values()) + list(self.boxes.values()) + [r[1] for r in self.resting]:  # all bodies
            self._remove(np)  # out of the world
        self.statics, self.kinematic, self.boxes, self.resting = [], {}, {}, []  # forget them
        self.belts.clear()  # no belts
        self.held.clear()  # nothing held

    def _remove(self, np: Any) -> None:  # take one body out of the world and the scene graph
        self.world.removeRigidBody(np.node())  # out of Bullet
        np.removeNode()  # out of the graph

    def _body(self, name: str, half: tuple[float, float, float], pos: tuple[float, float, float], mass: float = 0.0,  # one box-shaped body
              friction: float = MU_BOX, kinematic: bool = False) -> Any:  # mass 0 = static
        from panda3d.bullet import BulletBoxShape, BulletRigidBodyNode  # shape and body
        from panda3d.core import Vec3  # vectors
        node = BulletRigidBodyNode(name)  # body
        node.addShape(BulletBoxShape(Vec3(*half)))  # box shape (half extents)
        node.setMass(mass)  # 0 = static or kinematic
        node.setFriction(friction)  # Coulomb friction (Bullet multiplies the two bodies' values)
        node.setRestitution(RESTITUTION)  # bounce
        if kinematic:  # moved by the scene, pushes dynamic bodies
            node.setKinematic(True)  # kinematic flag
            node.setDeactivationEnabled(False)  # never sleeps
        np = self.root.attachNewNode(node)  # in the graph
        np.setPos(*pos)  # place the centre
        self.world.attachRigidBody(node)  # in the world
        return np  # node path

    def rebuild(self) -> None:  # static and kinematic bodies from the layout; boxes from the scene (reset or Edit -> Run)
        self.close()  # start again
        self.statics.append(self._body("floor", (50.0, 50.0, 0.05), (0.0, 0.0, FLOOR_Z - 0.05), friction=0.8))  # floor slab
        z_belt = fs.BELT_Z  # belt top at level 0
        for p in self.scene.parts.values():  # each part
            zb = z_belt + p.z  # belt-top height at this part's level
            if isinstance(p, fs.Conveyor):  # belt slab: static, friction handled by the traction impulse
                x0, y0, lx, ly = _belt_rect(p)  # footprint
                np = self._body(f"{p.name}_belt", (lx / 2, ly / 2, 0.06), (x0 + lx / 2, y0 + ly / 2, zb - 0.06), friction=0.0)  # slab under the top
                self.statics.append(np)  # keep
                self.belts[np.node()] = p  # belt lookup for traction
                if p.end_stop:  # stop plate at the far end
                    ex, ey = p.point(p.length, 0.0)  # end point
                    half = (0.01, p.width / 2, 0.06) if p.axis == "x" else (p.width / 2, 0.01, 0.06)  # plate half size
                    self.statics.append(self._body(f"{p.name}_stop", half, (ex, ey, zb + 0.06)))  # plate
            elif isinstance(p, fs.Bin):  # open tub: floor and four walls
                t, hh = 0.02, 0.5  # wall thickness and height
                base = p.z  # bin floor level
                self.statics.append(self._body(f"{p.name}_floor", (p.w / 2, p.h / 2, t / 2), (p.x, p.y, base + t / 2)))  # floor
                self.statics.append(self._body(f"{p.name}_w1", (p.w / 2, t / 2, hh / 2), (p.x, p.y - p.h / 2 + t / 2, base + t + hh / 2)))  # front wall
                self.statics.append(self._body(f"{p.name}_w2", (p.w / 2, t / 2, hh / 2), (p.x, p.y + p.h / 2 - t / 2, base + t + hh / 2)))  # back wall
                self.statics.append(self._body(f"{p.name}_w3", (t / 2, p.h / 2, hh / 2), (p.x - p.w / 2 + t / 2, p.y, base + t + hh / 2)))  # left wall
                self.statics.append(self._body(f"{p.name}_w4", (t / 2, p.h / 2, hh / 2), (p.x + p.w / 2 - t / 2, p.y, base + t + hh / 2)))  # right wall
            elif isinstance(p, fs.Pusher):  # plate is kinematic
                self.kinematic[p.name] = self._body(f"{p.name}_plate", (p.plate / 2, 0.01, 0.075), self._plate_pos(p), kinematic=True)  # plate
            elif isinstance(p, fs.Stopper):  # blade is kinematic
                self.kinematic[p.name] = self._body(f"{p.name}_blade", self._blade_half(p), self._blade_pos(p), kinematic=True)  # blade
            elif isinstance(p, fs.RobotArm):  # pedestal
                self.statics.append(self._body(f"{p.name}_base", (0.12, 0.12, p.height / 2), (p.x, p.y, p.z + p.height / 2)))  # pedestal
            elif isinstance(p, fs.LightTower):  # pole
                self.statics.append(self._body(f"{p.name}_pole", (0.025, 0.025, 0.85), (p.x, p.y, p.z + 0.85)))  # pole and lamps
            elif isinstance(p, fs.Button):  # stand
                self.statics.append(self._body(f"{p.name}_stand", (0.04, 0.04, 0.57), (p.x, p.y, p.z + 0.57)))  # stand and head
            elif isinstance(p, fs.LinearAxis):  # two posts (the carriage itself does not collide)
                ex, ey = (p.x + p.stroke, p.y) if p.axis == "x" else (p.x, p.y + p.stroke)  # rail end
                for k, (px, py) in enumerate(((p.x, p.y), (ex, ey))):  # posts
                    hz = (fs.BELT_Z + 0.6 + p.z) / 2  # half post height
                    self.statics.append(self._body(f"{p.name}_post{k}", (0.03, 0.03, hz), (px, py, hz)))  # post
        for b in self.scene.boxes:  # boxes already in the scene (normally none after a reset)
            self._add_box(b)  # dynamic body

    # ---- part poses -----------------------------------------------------
    def _plate_pos(self, p: fs.Pusher) -> tuple[float, float, float]:  # pusher plate centre now
        return (p.x, p.face_y() + p.direction * 0.01, fs.BELT_Z + p.z + 0.01 + 0.075)  # same place the 3D view draws it

    def _belt_under(self, x: float, y: float) -> fs.Conveyor | None:  # the conveyor under a point
        for c in self.scene.of(fs.Conveyor):  # each belt
            s, d = c.along(x, y)  # belt coordinates
            if 0 <= s <= c.length and abs(d) <= c.width / 2 + 1e-6:  # inside
                return c  # found
        return None  # none

    def _blade_half(self, st: fs.Stopper) -> tuple[float, float, float]:  # blade half size, across the belt it sits in
        c = self._belt_under(st.x, st.y)  # its belt
        across = (c.width if c else 0.3) / 2  # half width across the belt
        return (0.01, across, 0.04) if (c is None or c.axis == "x") else (across, 0.01, 0.04)  # thin along the travel direction

    def _blade_pos(self, st: fs.Stopper) -> tuple[float, float, float]:  # blade centre: 7 cm up out of the belt, or 8 cm down below its top
        zb = fs.BELT_Z + st.z  # belt top
        return (st.x, st.y, zb + 0.035 if st.up else zb - 0.05)  # up or down

    # ---- boxes ----------------------------------------------------------
    def _add_box(self, b: fs.Box) -> Any:  # a dynamic body for a scene box
        h = b.height()  # height
        if b.z <= 0.0:  # new box from an emitter: just above the belt under it
            c = self._belt_under(b.x, b.y)  # belt below
            emitter_z = max((e.z for e in self.scene.of(fs.Emitter) if abs(e.x - b.x) < 0.2 and abs(e.y - b.y) < 0.2), default=0.0)  # emitter level
            b.z = fs.BELT_Z + (c.z if c else emitter_z) + h / 2 + 0.005  # resting on the belt top
        np = self._body(f"box_{b.id}", (b.size / 2, b.size / 2, h / 2), (b.x, b.y, b.z), mass=fs.MASS_KG.get(b.kind, 1.0) * (h / b.size))  # body (mass scales with volume)
        np.node().setDeactivationEnabled(False)  # boxes on belts must never fall asleep
        w, qx, qy, qz = b.quat  # orientation
        from panda3d.core import Quat  # quaternion
        np.setQuat(Quat(w, qx, qy, qz))  # same orientation as the record
        self.boxes[b.id] = np  # remember
        return np  # node path

    def _set_kinematic(self, np: Any, on: bool, mass: float) -> None:  # switch a box between gripped (kinematic) and free (dynamic)
        from panda3d.core import Vec3  # vectors
        node = np.node()  # body
        self.world.removeRigidBody(node)  # Bullet needs the body out of the world to change its type
        node.setKinematic(on)  # flag
        node.setMass(0.0 if on else mass)  # kinematic bodies have no mass
        node.setLinearVelocity(Vec3(0, 0, 0))  # start still
        node.setAngularVelocity(Vec3(0, 0, 0))  # no spin
        self.world.attachRigidBody(node)  # back in

    def _held_pose(self, b: fs.Box) -> tuple[float, float, float]:  # where a gripped box hangs
        h = b.height()  # height
        for a in self.scene.of(fs.RobotArm):  # arms
            if a.holding == b.id:  # this one: bottom rides with the quill (at the belt top when fully down)
                return (a.tool_x, a.tool_y, fs.BELT_Z + a.z + (a.stroke_z - a.tool_z) + h / 2)  # centre
        for ax in self.scene.of(fs.LinearAxis):  # gripper axes
            if ax.holding == b.id:  # this one: lifted 2 cm
                cx, cy = ax.carriage()  # carriage
                return (cx, cy, fs.BELT_Z + ax.z + 0.02 + h / 2)  # centre
        return (b.x, b.y, b.z)  # not found: stay

    def _sync_in(self) -> None:  # scene -> world before integrating
        from panda3d.core import Quat  # quaternion
        live = {b.id: b for b in self.scene.boxes}  # current boxes
        for bid in [i for i in self.boxes if i not in live]:  # boxes the scene removed
            self._remove(self.boxes.pop(bid))  # gone
            self.held.discard(bid)  # not held
        for b in self.scene.boxes:  # each box
            np = self.boxes.get(b.id) or self._add_box(b)  # body (new boxes get one)
            mass = fs.MASS_KG.get(b.kind, 1.0) * (b.height() / b.size)  # mass
            if b.state == "held":  # gripped: kinematic, follows the tool
                if b.id not in self.held:  # just gripped
                    self._set_kinematic(np, True, mass)  # kinematic
                    self.held.add(b.id)  # remember
                np.setPos(*self._held_pose(b))  # at the tool
                np.setQuat(Quat(1, 0, 0, 0))  # gripper holds it square
            elif b.id in self.held:  # just released
                self._set_kinematic(np, False, mass)  # falls from here
                self.held.discard(b.id)  # free
        for name, np in self.kinematic.items():  # pusher plates and stopper blades
            p = self.scene.parts.get(name)  # part
            if isinstance(p, fs.Pusher):  # plate follows the stroke
                np.setPos(*self._plate_pos(p))  # move
            elif isinstance(p, fs.Stopper):  # blade up or down
                np.setPos(*self._blade_pos(p))  # move

    def _traction(self) -> None:  # belt friction: drive each box contact towards the belt surface speed
        from panda3d.core import Point3, Vec3  # vectors
        by_node = {np.node(): (bid, np) for bid, np in self.boxes.items() if bid not in self.held}  # free box bodies
        for m in self.world.getManifolds():  # touching pairs
            n0, n1 = m.getNode0(), m.getNode1()  # the two bodies
            belt, box, on_a = (self.belts.get(n0), by_node.get(n1), False) if n0 in self.belts else (self.belts.get(n1), by_node.get(n0), True)  # which is which
            if belt is None or box is None or m.getNumManifoldPoints() == 0:  # not a belt-box contact
                continue  # skip
            pts = [m.getManifoldPoint(i) for i in range(m.getNumManifoldPoints())]  # contact points
            pts = [mp for mp in pts if mp.getDistance() < 0.01]  # touching points only
            if not pts:  # only near
                continue  # skip
            np = box[1]  # box node path
            node = np.node()  # box body
            com = np.getPos()  # centre of mass
            cx = sum((mp.getPositionWorldOnB() if on_a else mp.getPositionWorldOnA()).x for mp in pts) / len(pts)  # mean contact x (box side)
            cy = sum((mp.getPositionWorldOnB() if on_a else mp.getPositionWorldOnA()).y for mp in pts) / len(pts)  # mean contact y
            cz = sum((mp.getPositionWorldOnB() if on_a else mp.getPositionWorldOnA()).z for mp in pts) / len(pts)  # mean contact z
            r = Vec3(cx - com.x, cy - com.y, cz - com.z)  # lever arm from the centre of mass
            v = node.getLinearVelocity() + node.getAngularVelocity().cross(r)  # velocity of the box at the contact
            vb = Vec3(belt.v, 0, 0) if belt.axis == "x" else Vec3(0, belt.v, 0)  # belt surface velocity
            slip = Vec3(v.x - vb.x, v.y - vb.y, 0.0)  # horizontal slip
            mass = node.getMass()  # kg
            want = slip * (-0.5 * mass)  # impulse that halves the slip (gentle: rotation also takes some)
            limit = MU_BELT * mass * GRAVITY * SUBSTEP  # Coulomb limit for one substep
            size = want.length()  # magnitude
            if size > limit:  # sliding
                want *= limit / size  # cap at the friction limit
            if size > 1e-9:  # something to do
                node.applyImpulse(want, Point3(r.x, r.y, r.z))  # at the contact point (this is what makes tall boxes tip)

    def step(self, dt: float) -> None:  # one scene step: sync, integrate in fixed substeps, write back, settle
        self._sync_in()  # scene -> world
        n = max(1, int(math.ceil(dt / SUBSTEP - 1e-9)))  # substeps
        h = dt / n  # equal substeps
        for _ in range(n):  # each substep
            self._traction()  # belt friction impulses
            self.world.doPhysics(h, 1, h)  # one fixed step
            self.steps += 1  # count
        self.time += dt  # clock
        self._sync_out()  # world -> scene
        self._settle()  # bins and falls

    def _sync_out(self) -> None:  # world -> scene: positions and orientations of every box
        for b in self.scene.boxes:  # each box
            np = self.boxes.get(b.id)  # body
            if np is None:  # not built yet
                continue  # skip
            pos, q = np.getPos(), np.getQuat()  # pose
            if b.state != "held":  # free boxes report their real pose
                b.x, b.y = pos.x, pos.y  # plan position
            b.z = pos.z  # height
            b.quat = (q.getR(), q.getI(), q.getJ(), q.getK())  # orientation

    def _settle(self) -> None:  # boxes that came to rest in a bin are collected; boxes on the floor are dropped
        sc = self.scene  # scene
        for b in sc.boxes:  # each box
            if b.state != "free":  # held
                continue  # skip
            for bn in sc.of(fs.Bin):  # each bin
                if bn.contains(b) and b.z < bn.z + 0.5:  # inside the rectangle and below the rim
                    b.state, b.where = "done", bn.name  # collected
                    per = sc.collected.setdefault(bn.name, {})  # counts
                    per[b.kind] = per.get(b.kind, 0) + 1  # count it
                    break  # one bin
            else:  # not in a bin
                if b.z < FLOOR_Z + 0.3 or b.z < -5.0:  # on the floor (or fell through the world)
                    b.state = "dropped"  # fell off
                    sc.dropped += 1  # count
        for b in sc.boxes:  # boxes that left the line
            if b.state in ("done", "dropped"):  # finished
                np = self.boxes.pop(b.id, None)  # body
                if np is not None:  # keep it lying there for the picture
                    np.node().setDeactivationEnabled(True)  # may sleep now
                    self.resting.append((b, np))  # keep
        while len(self.resting) > MAX_RESTING:  # too many old boxes
            self._remove(self.resting.pop(0)[1])  # oldest goes
        sc.boxes = [b for b in sc.boxes if b.state in ("free", "held")]  # active boxes only

    def resting_poses(self) -> list[tuple[fs.Box, tuple[float, float, float], tuple[float, float, float, float]]]:  # boxes lying in bins or on the floor
        out = []  # result
        for b, np in self.resting:  # each one
            p, q = np.getPos(), np.getQuat()  # pose
            out.append((b, (p.x, p.y, p.z), (q.getR(), q.getI(), q.getJ(), q.getK())))  # record
        return out  # list

    # ---- sensors --------------------------------------------------------
    def _box_hits(self, a: tuple[float, float, float], b: tuple[float, float, float]) -> list[tuple[float, int]]:  # (fraction, box id) along a ray
        from panda3d.core import Point3  # points
        ids = {np.node(): bid for bid, np in self.boxes.items()}  # box bodies
        hits = []  # result
        for hit in self.world.rayTestAll(Point3(*a), Point3(*b)).getHits():  # every body on the ray
            bid = ids.get(hit.getNode())  # box?
            if bid is not None:  # a box
                hits.append((hit.getHitFraction(), bid))  # where along the ray
        return sorted(hits)  # nearest first

    def beam_blocked(self, eye: fs.PhotoEye) -> bool:  # through-beam across the belt, 5 cm above its top
        z = fs.BELT_Z + eye.z + 0.05  # beam height
        return bool(self._box_hits((eye.x, eye.y - eye.span / 2, z), (eye.x, eye.y + eye.span / 2, z)))  # anything on the beam

    def ray_distance(self, ds: fs.DistanceSensor) -> float:  # distance sensor raycast (m), full scale when nothing is seen
        z = fs.BELT_Z + ds.z + 0.05  # beam height
        dx, dy = math.cos(math.radians(ds.heading)), math.sin(math.radians(ds.heading))  # direction
        hits = self._box_hits((ds.x, ds.y, z), (ds.x + dx * ds.range_max, ds.y + dy * ds.range_max, z))  # boxes on the beam
        return hits[0][0] * ds.range_max if hits else ds.range_max  # nearest


def _belt_rect(c: fs.Conveyor) -> tuple[float, float, float, float]:  # conveyor footprint (x0, y0, lx, ly)
    if c.axis == "x":  # along x
        return c.x, c.y - c.width / 2, c.length, c.width  # rectangle
    return c.x - c.width / 2, c.y, c.width, c.length  # along y
