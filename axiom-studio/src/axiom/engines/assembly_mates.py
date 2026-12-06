"""Assembly mate solver: geometric mates between picked faces and edges (coincident, concentric, parallel, perpendicular, angle, distance, lock), joints (hinge, slider) with limits, gear and rack-pinion links, degrees-of-freedom tracking and conflict detection.

Method: every movable component has 6 unknowns (a rotation vector applied on top of its current rotation, and a translation). Each mate gives residual equations in millimetre-equivalents (direction errors are multiplied by the model size L). Mates are added one at a time and the whole set so far is solved by Levenberg-Marquardt from the current placement. After each mate the rank of the Jacobian tells whether the mate removed any freedom: no new rank and zero error = redundant (consistent, reported); error that cannot be removed = conflict (error naming the mate and the earlier mates it fights with). The null space of the final Jacobian gives the freedom that is left."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # cache keys
import math  # trig
from dataclasses import dataclass, field  # records

from . import assembly_math as m3  # vectors and least squares
from .assembly import Assembly, Component, Mate, MATE_KINDS, place  # data model
from .features import FeatureError, bbox  # errors

GEOMETRIC_KINDS = {  # mate kind -> what it does
    "coincident": "Points, axes or planes coincide (two flat faces touch face to face, optional gap)",
    "concentric": "Two cylindrical faces or circular edges share one axis",
    "parallel": "Two directions (face normals or axes) are parallel",
    "perpendicular": "Two directions (face normals or axes) are at right angles",
    "angle": "The angle between two directions (face normals or axes) equals the value, degrees",
    "distance": "Distance between two picks equals the value, mm",
    "width": "Centre a tab in a slot: the mid-plane between two tab faces (b) lies on the mid-plane between two slot walls (a); the value is an offset along the wall normal, mm",
    "lock": "b keeps the pose relative to a that it has now",
    "hinge": "Concentric axes, fixed along the axis, free to turn: the value is the angle from where it was made (degrees)",
    "slider": "Parallel axes on one line, no turning, free to slide: the value is the travel from where it was made (mm)",
    "gear": "Link two hinges: driven angle = ratio x driver angle (external gears: negative ratio)",
    "rack_pinion": "Link a hinge (degrees) and a slider (mm): travel = ratio x angle (ratio = pitch radius x pi / 180 mm per degree)",
}
JOINT_KINDS = ("hinge", "slider")  # kinds that have a value you can drive
LINK_KINDS = ("gear", "rack_pinion")  # kinds that tie two joint values together
TOL_MM = 1e-5  # error that still counts as solved (mm, or mm-equivalent for directions)
RANK_TOL = 1e-4  # pivot size that counts as independent when ranking the Jacobian
STEP_DEG, STEP_MM = 10.0, 10.0  # largest joint move per solve when driving

Pose = tuple[list, tuple]  # (rotation matrix, translation)


@dataclass  # plain record
class Ref:  # resolved geometry of one pick, in the component's own coordinates
    type: str  # "point", "axis" or "plane"
    p: tuple[float, float, float]  # a point (on the axis or plane)
    d: tuple[float, float, float] = (0.0, 0.0, 0.0)  # axis direction or plane normal


@dataclass  # plain record
class SolveReport:  # what the solver found
    dof: int = 0  # degrees of freedom left across all movable components
    moving: list[str] = field(default_factory=list)  # components that can still move
    redundant: list[str] = field(default_factory=list)  # mates that add nothing (consistent)
    loops: int = 0  # mates that close a loop (they join parts already joined)
    warnings: list[str] = field(default_factory=list)  # other notes
    max_error: float = 0.0  # largest remaining residual, mm-equivalent
    iterations: int = 0  # solver iterations in the last pass

    def text(self) -> str:  # one line for the console
        bits = [f"{self.dof} degrees of freedom left" + (f" ({', '.join(self.moving)} can still move)" if self.moving else " (fully defined)")]  # freedom
        if self.redundant:  # over-defined but consistent
            bits.append("redundant: " + "; ".join(self.redundant))  # list
        if self.loops:  # loops
            bits.append(f"{self.loops} loop(s) of mates, all consistent")  # count
        bits += self.warnings  # others
        return ". ".join(bits)  # message


# ---- reference geometry --------------------------------------------------------------------
_topo_cache: dict = {}  # id(shape) -> (shape, Topology); the shape is held so the id stays valid


def topology_of(shape):  # numbered faces and edges of a shape (cached)
    from .picking import Topology  # picking engine
    hit = _topo_cache.get(id(shape))  # cached
    if hit is not None and hit[0] is shape:  # same object
        return hit[1]  # reuse
    if len(_topo_cache) > 64:  # keep it small
        _topo_cache.clear()  # reset
    topo = Topology(shape)  # explore
    _topo_cache[id(shape)] = (shape, topo)  # remember
    return topo  # numbered


def pick_ref(topo, kind: str, index: int) -> dict:  # a reference dict for a picked face or edge (what a mate stores)
    return {"kind": kind, "desc": topo.descriptor(kind, index)}  # pick descriptor


def rule_ref(rule: str) -> dict:  # a reference chosen by rule, no picking
    if rule not in RULES:  # unknown
        raise FeatureError(f"Unknown reference rule '{rule}'. Use one of: {', '.join(RULES)}")  # clear error
    return {"kind": "rule", "rule": rule}  # reference


def datum_ref(type_: str, p, d=(0.0, 0.0, 1.0)) -> dict:  # explicit geometry in the component's coordinates
    return {"kind": "datum", "type": type_, "p": list(p), "d": list(d)}  # reference


VERTEX_TOL_MM = 0.5  # a stored vertex pick is found again when a vertex lies this close to where it was


def _vertices(shape) -> list[tuple[float, float, float]]:  # every vertex of a shape
    from OCP.BRep import BRep_Tool  # point of a vertex
    from OCP.TopAbs import TopAbs_VERTEX  # type
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.TopoDS import TopoDS  # cast
    out, ex = [], TopExp_Explorer(shape, TopAbs_VERTEX)  # result and walker
    while ex.More():  # each vertex
        p = BRep_Tool.Pnt_s((TopoDS.Vertex_s(ex.Current()) if hasattr(TopoDS, "Vertex_s") else TopoDS.Vertex(ex.Current())))  # point
        out.append((p.X(), p.Y(), p.Z()))  # keep
        ex.Next()  # next
    return out  # vertices


def vertex_ref(shape, point) -> dict:  # a pick of the vertex of a shape nearest to a point (the part's own coordinates); stored by position
    verts = _vertices(shape)  # all
    if not verts:  # none
        raise FeatureError("The shape has no vertices to pick")  # clear error
    v = min(verts, key=lambda q: m3.norm(m3.sub(q, point)))  # nearest
    return {"kind": "vertex", "p": [v[0], v[1], v[2]]}  # reference


RULES = ("top", "bottom", "front", "back", "left", "right", "axis_x", "axis_y", "axis_z", "origin", "centre")  # rule names


def _rule(rule: str, shape) -> Ref:  # geometry from the bounding box of the shape
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    cx, cy, cz = (x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2  # centre
    table = {"top": Ref("plane", (cx, cy, z1), (0, 0, 1)), "bottom": Ref("plane", (cx, cy, z0), (0, 0, -1)), "front": Ref("plane", (cx, y0, cz), (0, -1, 0)), "back": Ref("plane", (cx, y1, cz), (0, 1, 0)),  # faces of the box
             "left": Ref("plane", (x0, cy, cz), (-1, 0, 0)), "right": Ref("plane", (x1, cy, cz), (1, 0, 0)), "axis_x": Ref("axis", (cx, cy, cz), (1, 0, 0)), "axis_y": Ref("axis", (cx, cy, cz), (0, 1, 0)),  # axes through the centre
             "axis_z": Ref("axis", (cx, cy, cz), (0, 0, 1)), "origin": Ref("point", (0, 0, 0)), "centre": Ref("point", (cx, cy, cz))}  # points
    return table[rule]  # chosen


def _face_geometry(topo, idx: int) -> Ref:  # plane, cylinder axis, cone axis or sphere centre of a face
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere  # types
    f = topo.faces[idx]  # facts
    surf = BRepAdaptor_Surface(topo.face_shapes[idx])  # surface
    t = surf.GetType()  # kind
    if t == GeomAbs_Plane:  # flat
        return Ref("plane", f.centre, f.normal)  # centre lies on the plane
    if t == GeomAbs_Cylinder:  # round wall
        ax = surf.Cylinder().Axis()  # axis
        return Ref("axis", (ax.Location().X(), ax.Location().Y(), ax.Location().Z()), (ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()))  # axis
    if t == GeomAbs_Cone:  # cone
        ax = surf.Cone().Axis()  # axis
        return Ref("axis", (ax.Location().X(), ax.Location().Y(), ax.Location().Z()), (ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z()))  # axis
    if t == GeomAbs_Sphere:  # ball
        c = surf.Sphere().Location()  # centre
        return Ref("point", (c.X(), c.Y(), c.Z()))  # point
    raise FeatureError(f"Face {idx + 1} is {f.type}: mates need a flat, cylindrical, conical or spherical face. Pick another face or an edge.")  # clear error


def _edge_geometry(topo, idx: int) -> Ref:  # straight edge line or circle axis
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    e = topo.edges[idx]  # facts
    if e.type == "line":  # straight
        return Ref("axis", e.centre, e.direction)  # line through its middle
    if e.type == "circle":  # arc or circle
        c = BRepAdaptor_Curve(topo.edge_shapes[idx]).Circle()  # circle
        loc, d = c.Location(), c.Axis().Direction()  # centre and normal
        return Ref("axis", (loc.X(), loc.Y(), loc.Z()), (d.X(), d.Y(), d.Z()))  # axis through the centre, along the normal
    raise FeatureError(f"Edge {idx + 1} is {e.type}: mates need a straight or circular edge. Pick another edge.")  # clear error


def resolve_ref(ref: dict | None, shape) -> Ref:  # geometry of a stored reference in the component's own coordinates; FeatureError when it no longer exists
    if not ref:  # nothing stored
        raise FeatureError("This mate needs a picked face, edge or rule on both components")  # clear error
    kind = ref.get("kind")  # how it was defined
    if kind == "datum":  # explicit
        return Ref(ref["type"], tuple(ref["p"]), m3.unit(tuple(ref.get("d", (0, 0, 1)))) if ref["type"] != "point" else (0.0, 0.0, 0.0))  # as stored
    if kind == "rule":  # by rule
        return _rule(ref["rule"], shape)  # bounding box
    if kind in ("face", "edge"):  # picked
        topo = topology_of(shape)  # numbering
        idx = topo.resolve(ref["desc"])  # follow the pick
        g = _face_geometry(topo, idx) if kind == "face" else _edge_geometry(topo, idx)  # geometry
        return Ref(g.type, tuple(g.p), m3.unit(g.d) if g.type != "point" else (0.0, 0.0, 0.0))  # normalised
    if kind == "vertex":  # a picked vertex, found again by position
        verts = _vertices(shape)  # all
        best = min(verts, key=lambda q: m3.norm(m3.sub(q, tuple(ref["p"])))) if verts else None  # nearest
        if best is None or m3.norm(m3.sub(best, tuple(ref["p"]))) > VERTEX_TOL_MM:  # moved away or gone
            raise FeatureError(f"The picked vertex at {tuple(round(v, 3) for v in ref['p'])} no longer exists (nothing within {VERTEX_TOL_MM} mm). Pick it again.")  # clear error
        return Ref("point", tuple(best), (0.0, 0.0, 0.0))  # point
    raise FeatureError(f"Unknown reference kind '{kind}'")  # corrupt file


# ---- poses -----------------------------------------------------------------------------
def pose_of(c: Component) -> Pose:  # rotation matrix and translation of a component
    return (m3.euler_to_mat(c.rx, c.ry, c.rz), (c.x, c.y, c.z))  # as placed by assembly.place


def set_pose(c: Component, pose: Pose) -> None:  # write a pose back to the component
    c.rx, c.ry, c.rz = m3.mat_to_euler(pose[0])  # Euler angles
    c.x, c.y, c.z = pose[1]  # translation


def _w(pose: Pose, r: Ref) -> tuple[tuple, tuple]:  # a reference in world coordinates (point, direction)
    return (m3.add(m3.matvec(pose[0], r.p), pose[1]), m3.matvec(pose[0], r.d))  # rotate and move


# ---- residuals ---------------------------------------------------------------------------
def _dirs_ok(m: Mate, ra: Ref, rb: Ref) -> None:  # both picks must carry a direction
    for r, side in ((ra, "first"), (rb, "second")):  # each
        if r.type == "point":  # no direction
            raise FeatureError(f"Mate '{m.kind}' needs a direction (flat face, cylinder, straight edge or circle) on the {side} component, but the pick is a point")  # clear error


def _axis_sign(pa: Pose, ra: Ref, pb: Pose, rb: Ref) -> float:  # +1 when the axes point the same way now, -1 when opposite (an axis has no sign, so keep what is nearest)
    da, db = m3.matvec(pa[0], ra.d), m3.matvec(pb[0], rb.d)  # world directions
    return 1.0 if m3.dot(da, db) >= 0 else -1.0  # nearest sense


def _residual(m: Mate, pa: Pose, pb: Pose, ra: Ref, rb: Ref, L: float, sigma: float | None, vals: dict) -> list[float]:  # residuals of one geometric mate, mm-equivalent
    if m.kind in MATE_KINDS:  # legacy position mate
        return _position_residual(m, pa, pb, vals)  # on the bounding boxes
    pwa, dwa = _w(pa, ra)  # a in the world
    pwb, dwb = _w(pb, rb)  # b in the world
    k = m.kind  # shorthand
    out: list[float] = []  # equations
    gap = m.value if k in ("coincident", "distance") else (m.gap if k == "coincident" else 0.0)  # offset
    if k == "coincident" or k == "distance":  # by pair of types
        ta, tb = ra.type, rb.type  # types
        if ta == "point" and tb == "point":  # two points
            if k == "coincident":  # equal
                out += list(m3.sub(pwa, pwb))  # differences
            else:  # a distance
                out.append(m3.norm(m3.sub(pwa, pwb)) - m.value)  # length
        elif ta == "plane" and tb == "plane":  # face to face
            s = 1.0 if not m.flip else -1.0  # opposing normals: na + nb = 0
            out += [L * v for v in m3.add(dwa, m3.scale(dwb, s))]  # normals
            out.append(m3.dot(dwa, m3.sub(pwb, pwa)) - gap)  # distance along a's normal
        elif {ta, tb} == {"point", "plane"}:  # point on plane
            (pp, _), (pl, nl) = ((pwa, dwa), (pwb, dwb)) if ta == "point" else ((pwb, dwb), (pwa, dwa))  # which is which
            out.append(m3.dot(nl, m3.sub(pp, pl)) - gap)  # signed distance
        elif {ta, tb} == {"point", "axis"}:  # point on line
            (pp, _), (pl, dl) = ((pwa, dwa), (pwb, dwb)) if ta == "point" else ((pwb, dwb), (pwa, dwa))  # which is which
            c = m3.cross(dl, m3.sub(pp, pl))  # offset from the line
            if k == "coincident":  # on the line
                out += list(c)  # zero
            else:  # at a distance
                out.append(m3.norm(c) - m.value)  # distance to the line
        elif ta == "axis" and tb == "axis":  # two lines
            s = sigma if sigma is not None else 1.0  # sense
            out += [L * v for v in m3.sub(dwa, m3.scale(dwb, s))]  # parallel
            c = m3.cross(dwa, m3.sub(pwb, pwa))  # b's point from a's line
            if k == "coincident":  # same line
                out += list(c)  # zero
            else:  # parallel at a distance
                out.append(m3.norm(c) - m.value)  # distance between the lines
        else:  # axis and plane
            (pp, dp), (pl, nl) = ((pwa, dwa), (pwb, dwb)) if ta == "axis" else ((pwb, dwb), (pwa, dwa))  # axis first
            out.append(L * m3.dot(dp, nl))  # axis parallel to the plane
            out.append(m3.dot(nl, m3.sub(pp, pl)) - (gap if k == "distance" else 0.0))  # in the plane (or at a distance)
    elif k == "concentric":  # same axis
        if ra.type != "axis" or rb.type != "axis":  # needs axes
            raise FeatureError(f"Concentric needs a cylindrical face, cone or circular or straight edge on both components (got {ra.type} and {rb.type})")  # clear error
        s = sigma if sigma is not None else 1.0  # sense
        out += [L * v for v in m3.sub(dwa, m3.scale(dwb, s))]  # parallel
        out += list(m3.cross(dwa, m3.sub(pwb, pwa)))  # on the same line
    elif k in ("parallel", "perpendicular", "angle"):  # directions only
        _dirs_ok(m, ra, rb)  # need directions
        if k == "parallel":  # parallel
            if ra.type == rb.type:  # two normals or two axes
                out += [L * v for v in m3.cross(dwa, dwb)]  # zero cross product
            else:  # axis and plane: axis lies parallel to the plane
                out.append(L * m3.dot(dwa, dwb))  # at right angles to the normal
        elif k == "perpendicular":  # right angles
            if ra.type == rb.type:  # two normals or two axes
                out.append(L * m3.dot(dwa, dwb))  # zero dot product
            else:  # axis and plane: axis along the normal
                out += [L * v for v in m3.cross(dwa, dwb)]  # parallel to the normal
        else:  # angle between the directions
            ang = math.atan2(math.sqrt(m3.dot(m3.cross(dwa, dwb), m3.cross(dwa, dwb)) + 1e-24), m3.dot(dwa, dwb))  # 0..pi
            out.append(L * (ang - math.radians(m.value)))  # difference
    elif k == "width":  # tab centred in a slot
        ra2, rb2 = vals["ra2"], vals["rb2"]  # second faces
        pa2, _ = _w(pa, ra2)  # second slot wall
        pb2, _ = _w(pb, rb2)  # second tab face
        out += [L * v for v in m3.cross(dwa, dwb)]  # tab faces parallel to the slot walls
        mid_a = m3.scale(m3.add(pwa, pa2), 0.5)  # mid-plane point of the slot
        mid_b = m3.scale(m3.add(pwb, pb2), 0.5)  # mid-plane point of the tab
        out.append(m3.dot(dwa, m3.sub(mid_b, mid_a)) - m.value)  # mid-planes coincide (or differ by the offset)
    elif k == "lock":  # keep the stored relative pose
        st = m.state or {}  # stored
        rrel = [st["R"][0:3], st["R"][3:6], st["R"][6:9]]  # relative rotation
        rr = m3.matmul(m3.transpose(pa[0]), pb[0])  # now
        out += [L * (rr[i][j] - rrel[i][j]) for i in range(3) for j in range(3)]  # matrix difference
        trel = m3.matvec(m3.transpose(pa[0]), m3.sub(pb[1], pa[1]))  # relative translation now
        out += [trel[i] - st["t"][i] for i in range(3)]  # difference
    elif k in JOINT_KINDS:  # hinge or slider
        if ra.type != "axis" or rb.type != "axis":  # needs axes
            raise FeatureError(f"{k.capitalize()} needs a cylindrical face or circular edge (an axis) on both components (got {ra.type} and {rb.type})")  # clear error
        st = m.state or {}  # stored zero
        s = st["sigma"]  # sense of b's axis relative to a's
        out += [L * v for v in m3.sub(dwa, m3.scale(dwb, s))]  # axes parallel
        c = m3.cross(dwa, m3.sub(pwb, pwa))  # b's point off a's line
        out += list(c)  # on the line
        travel = m.value if k == "slider" else 0.0  # slider travel
        out.append(m3.dot(m3.sub(pwb, pwa), dwa) - (st["axial"] + travel))  # along the axis
        ua = m3.matvec(pa[0], tuple(st["ua"]))  # reference direction on a
        ub = m3.matvec(pb[0], tuple(st["ub"]))  # reference direction on b
        turn = math.radians(m.value) if k == "hinge" else 0.0  # hinge angle
        out.append(L * m3.wrap(m3.signed_angle(ua, ub, dwa) - turn))  # angle about the axis
    else:  # nothing geometric
        raise FeatureError(f"Mate '{k}' has no geometry to solve")  # clear error
    return out  # equations


def _joint_state(m: Mate, pa: Pose, pb: Pose, ra: Ref, rb: Ref) -> dict:  # reference data of a hinge or slider, from the poses at the time it is made
    pwa, dwa = _w(pa, ra)  # a axis
    pwb, dwb = _w(pb, rb)  # b axis
    sigma = 1.0 if m3.dot(dwa, dwb) >= 0 else -1.0  # same or opposite sense
    ua_l = m3.perpendicular(ra.d)  # a reference direction
    ua_w = m3.matvec(pa[0], ua_l)  # in the world
    ub_w = m3.unit(m3.sub(ua_w, m3.scale(dwb, m3.dot(ua_w, dwb))))  # the same direction seen by b's axis
    if m3.norm(ub_w) < 1e-9:  # degenerate
        ub_w = m3.perpendicular(dwb)  # any
    ub_l = m3.matvec(m3.transpose(pb[0]), ub_w)  # in b's frame
    return {"sigma": sigma, "ua": list(ua_l), "ub": list(ub_l), "axial": m3.dot(m3.sub(pwb, pwa), dwa)}  # stored zero


def _lock_state(pa: Pose, pb: Pose) -> dict:  # relative pose of b in a's frame
    rr = m3.matmul(m3.transpose(pa[0]), pb[0])  # relative rotation
    return {"R": [v for row in rr for v in row], "t": list(m3.matvec(m3.transpose(pa[0]), m3.sub(pb[1], pa[1])))}  # stored


# ---- the solver --------------------------------------------------------------------------------
def _describe(asm: Assembly, i: int) -> str:  # "mate 3 (concentric: Shaft to Housing)"
    m = asm.mates[i]  # mate
    return f"mate {i + 1} ({m.kind}: {m.b} to {m.a})"  # text


def _held(asm: Assembly) -> set:  # components the solver never moves
    flagged = {c.name for c in asm.components if c.fixed}  # flagged
    if flagged:  # explicit
        return flagged  # those
    return {asm.components[0].name} if asm.components else set()  # the first one


def set_links(asm: Assembly) -> None:  # make linked joint values follow their drivers (driver link_a -> driven link_b)
    joints = {m.name: m for m in asm.mates if m.kind in JOINT_KINDS and m.name}  # by name
    for m in asm.mates:  # each link
        if m.kind in LINK_KINDS and not m.suppressed:  # a link
            if m.link_a not in joints or m.link_b not in joints:  # missing joint
                raise FeatureError(f"{m.kind.replace('_', ' ').capitalize()} link needs two named joints; '{m.link_a}' or '{m.link_b}' does not exist")  # clear error
            joints[m.link_b].value = m.ratio * joints[m.link_a].value  # driven follows


_MIRROR_NORMAL = {"xy": (0.0, 0.0, 1.0), "yz": (1.0, 0.0, 0.0), "xz": (0.0, 1.0, 0.0)}  # world plane normals


def mirror_pose(seed: Pose, plane: str, offset: float) -> Pose:  # pose of a mirror image: world point x -> S x + 2 offset n with S = I - 2 n n^T (an improper rotation, so a mirrored component is a fixed transform of its seed)
    n = _MIRROR_NORMAL.get(plane)  # normal
    if n is None:  # unknown
        raise FeatureError(f"Mirror plane must be xy, yz or xz, not '{plane}'")  # clear error
    s = [[(1.0 if i == j else 0.0) - 2.0 * n[i] * n[j] for j in range(3)] for i in range(3)]  # reflection matrix
    return (m3.matmul(s, seed[0]), m3.add(m3.matvec(s, seed[1]), m3.scale(n, 2.0 * offset)))  # reflected pose


def _source_shape(asm: Assembly, local: dict, name: str):  # the unplaced shape of a component; a mirror image uses its seed's shape
    if name in local:  # known
        return local[name]  # shape
    c = asm.find(name)  # component
    if c.mirror_of and c.mirror_of in local:  # mirror image
        return local[c.mirror_of]  # the seed's part
    raise FeatureError(f"Component '{name}' has no shape yet")  # clear error


def _pose_now(asm: Assembly, c: Component) -> Pose:  # pose of a component, a mirror image through its seed
    return mirror_pose(pose_of(asm.find(c.mirror_of)), c.mirror_plane, c.mirror_offset) if c.mirror_of else pose_of(c)  # reflected or own


def _wbox(pose: Pose, lb: tuple) -> tuple[list[float], list[float]]:  # world box of a component: the 8 corners of its unplaced bounding box moved by the pose (exact for turns of 0, 90, 180, 270 degrees; larger than the exact box for other turns)
    x0, y0, z0, x1, y1, z1 = lb  # local extent
    pts = [m3.add(m3.matvec(pose[0], (x, y, z)), pose[1]) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]  # corners
    return [min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)]  # min and max


def _position_residual(m: Mate, pa: Pose, pb: Pose, vals: dict) -> list[float]:  # a legacy position mate as equations on the bounding boxes, solved in the same pass as every other mate
    lo_a, hi_a = _wbox(pa, vals["ba"])  # a's box now
    lo_b, hi_b = _wbox(pb, vals["bb"])  # b's box now
    k = m.kind  # shorthand
    if k == "rest_on":  # b's bottom on a's top plus the gap
        return [lo_b[2] - (hi_a[2] + m.gap)]  # z
    if k == "under":  # b's top under a's bottom
        return [hi_b[2] - (lo_a[2] - m.gap)]  # z
    if k == "beside_x":  # b's start at a's end
        return [lo_b[0] - (hi_a[0] + m.gap)]  # x
    if k == "beside_y":  # b's start at a's end
        return [lo_b[1] - (hi_a[1] + m.gap)]  # y
    if k == "centre_xy":  # centres level
        return [(lo_b[i] + hi_b[i]) / 2 - (lo_a[i] + hi_a[i]) / 2 for i in (0, 1)]  # x and y
    if k == "flush_bottom":  # bottoms level
        return [lo_b[2] - lo_a[2]]  # z
    raise FeatureError(f"Unknown mate '{k}'")  # clear error


def solve_all(asm: Assembly, local: dict) -> SolveReport:  # solve every mate in ONE pass, in listed order; raises FeatureError on conflict
    report = SolveReport()  # result
    names = {c.name for c in asm.components}  # known
    held = _held(asm)  # not moved
    items: list[tuple[Mate, int]] = []  # (mate to solve, index of the listed mate it comes from), in order
    names_seen: dict[str, int] = {}  # joint names
    for i, m in enumerate(asm.mates):  # validate and collect
        if m.kind not in MATE_KINDS and m.kind not in GEOMETRIC_KINDS:  # unknown
            raise FeatureError(f"Unknown mate '{m.kind}'")  # clear error
        if m.suppressed:  # skipped
            continue  # not solved
        if m.kind in LINK_KINDS:  # joint link: no geometry
            continue  # handled by set_links
        for n in (m.a, m.b):  # names
            if n not in names:  # missing
                raise FeatureError(f"Component '{n}' not found")  # clear error
        if m.a == m.b:  # nonsense
            raise FeatureError("A mate needs two different components")  # clear error
        if m.name:  # joint names must be unique
            if m.name in names_seen:  # twice
                raise FeatureError(f"Two mates are called '{m.name}'; joint names must be unique")  # clear error
            names_seen[m.name] = i  # remember
        items.append((m, i))  # every mate, position or geometric, joins the same pass
    set_links(asm)  # linked joint values
    if items:  # least squares
        _solve_geometric(asm, local, items, held, report)  # move components
    from . import assembly_structure as ast  # patterns
    ast.rebuild_patterns(asm)  # members follow their seed
    seeds = {p.name: p.seed for p in asm.patterns}  # pattern -> seed
    for c in asm.components:  # new members share their seed's shape
        if c.name not in local:  # not loaded yet
            src = c.mirror_of or seeds.get(c.group, "")  # whose shape
            if src in local:  # known
                local[c.name] = local[src]  # same part
    return report  # result


def _scene_size(asm: Assembly, local: dict) -> float:  # model size L used to put directions and distances on one scale
    best = 1.0  # at least 1 mm
    for c in asm.components:  # each
        sh = local.get(c.name)  # shape
        if sh is not None:  # known
            x0, y0, z0, x1, y1, z1 = bbox(sh)  # extent
            best = max(best, math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2))  # diagonal
    return best  # mm


def _forced_sense(m: Mate) -> float | None:  # +1 / -1 when the user (or an alternate) fixed the sense of an axis pair, None for the nearest one
    if m.flip:  # flipped
        return -1.0  # opposite
    return float(m.sense) if m.sense else None  # explicit or free


def _snap(m: Mate, poses: dict, free: set, ra: Ref, rb: Ref) -> None:  # turn a free component so that two face normals or two axes start in the wanted sense (the least-squares step cannot flip a direction)
    forced = _forced_sense(m)  # wanted axis sense
    if m.kind in ("coincident", "distance") and ra.type == "plane" and rb.type == "plane":  # face to face
        sa = -1.0 if not m.flip else 1.0  # b's normal times this should equal a's
    elif forced is not None and ra.type == "axis" and rb.type == "axis" and m.kind in ("coincident", "distance", "concentric"):  # axes
        sa = forced  # b's axis = forced * a's axis
    else:  # nothing to do
        return  # done
    pa, pb = poses[m.a], poses[m.b]  # poses
    na, nb = m3.matvec(pa[0], ra.d), m3.matvec(pb[0], rb.d)  # world directions
    if m.b in free:  # turn b about its picked point (the pick stays where it is)
        r = m3.align(nb, m3.scale(na, sa))  # rotation
        pw = _w(pb, rb)[0]  # the pick in the world
        poses[m.b] = (m3.matmul(r, pb[0]), m3.add(m3.matvec(r, m3.sub(pb[1], pw)), pw))  # turned about the pick
    elif m.a in free:  # turn a about its picked point
        r = m3.align(na, m3.scale(nb, sa))  # rotation
        pw = _w(pa, ra)[0]  # the pick in the world
        poses[m.a] = (m3.matmul(r, pa[0]), m3.add(m3.matvec(r, m3.sub(pa[1], pw)), pw))  # turn


def _solve_geometric(asm: Assembly, local: dict, items: list, held: set, report: SolveReport) -> None:  # incremental least squares over the geometric mates; items = [(mate, listed index)]
    L = _scene_size(asm, local)  # scale
    poses: dict[str, Pose] = {c.name: pose_of(c) for c in asm.components}  # current
    derived = {c.name: c for c in asm.components if c.mirror_of}  # mirror images: a fixed transform of their seed

    def refresh_mirrors(cur: dict) -> None:  # recompute the mirror poses from their seeds
        for n, c in derived.items():  # each
            if c.mirror_of in cur:  # seed known
                cur[n] = mirror_pose(cur[c.mirror_of], c.mirror_plane, c.mirror_offset)  # reflected
    refresh_mirrors(poses)  # start state
    held = set(held) | set(derived)  # a mirror image never moves by itself
    ms = [m for m, _ in items]  # the mates, by position in this pass
    label = [i for _, i in items]  # listed index of each

    def describe(k: int) -> str:  # "mate 3 (concentric: Shaft to Housing)"
        return _describe(asm, label[k])  # the listed mate it belongs to
    refs: dict[int, tuple[Ref, Ref]] = {}  # resolved picks
    extra: dict[int, dict] = {}  # second picks of width mates
    for k, m in enumerate(ms):  # each
        if m.kind == "lock" or m.kind in MATE_KINDS:  # no picks needed
            refs[k] = (Ref("point", (0, 0, 0)), Ref("point", (0, 0, 0)))  # unused
            if m.kind in MATE_KINDS:  # position mates work on the bounding boxes
                extra[k] = {"ba": bbox(_source_shape(asm, local, m.a)), "bb": bbox(_source_shape(asm, local, m.b))}  # unplaced boxes
            continue  # next
        try:  # picks may have vanished
            sa, sb = _source_shape(asm, local, m.a), _source_shape(asm, local, m.b)  # shapes
            refs[k] = (resolve_ref(m.ref_a, sa), resolve_ref(m.ref_b, sb))  # geometry
            if m.kind == "width":  # a slot and a tab: second faces too
                extra[k] = {"ra2": resolve_ref(m.ref_a2, sa), "rb2": resolve_ref(m.ref_b2, sb)}  # geometry
                for r in (refs[k][0], refs[k][1], extra[k]["ra2"], extra[k]["rb2"]):  # all must be flat
                    if r.type != "plane":  # not a flat face
                        raise FeatureError("Width needs two flat faces on each component (the slot walls and the tab faces)")  # clear error
        except FeatureError as exc:  # explain which mate
            raise FeatureError(f"{describe(k).capitalize()}: {exc}") from None  # clear error
    movable: list[str] = []  # components with unknowns, in order
    connected: dict[str, str] = {}  # union-find parent for loop counting

    def root(n: str) -> str:  # find
        connected.setdefault(n, n)  # new
        while connected[n] != n:  # climb
            connected[n] = connected[connected[n]]  # compress
            n = connected[n]  # next
        return n  # root
    for m in ms:  # who may move
        mover = m.b if m.b not in held else (m.a if m.a not in held else None)  # b moves; a only when b is held
        if mover and mover not in movable:  # new
            movable.append(mover)  # keep
    free_set = set(movable)  # lookup
    # reference data for locks and joints comes from the placement before solving
    for k, m in enumerate(ms):  # each
        if m.state is None:  # first time
            if m.kind == "lock":  # relative pose now
                m.state = _lock_state(poses[m.a], poses[m.b])  # store
            elif m.kind in JOINT_KINDS:  # zero position
                m.state = _joint_state(m, poses[m.a], poses[m.b], *refs[k])  # store
    sigma_of: dict[int, float] = {}  # sense of axis pairs, fixed per mate at its first solve this call
    prev_rank = 0  # rank before the mate
    active: list[int] = []  # mates solved so far
    var_names: list[str] = []  # components with unknowns so far
    last_jac = None  # Jacobian at the end
    for k, m in enumerate(ms):  # add the mates one at a time
        active.append(k)  # now included
        for n in (m.a, m.b):  # new unknowns
            if n in free_set and n not in var_names:  # movable and not yet a variable
                var_names.append(n)  # add
        ra, rb = refs[k]  # picks
        _snap(m, poses, free_set, ra, rb)  # turn to the wanted sense if needed
        refresh_mirrors(poses)  # a turned seed moves its images
        if ra.type == "axis" and rb.type == "axis" and k not in sigma_of:  # axis pairs
            forced = _forced_sense(m) if m.kind in ("coincident", "distance", "concentric") else None  # fixed by the user
            sigma_of[k] = forced if forced is not None else _axis_sign(poses[m.a], ra, poses[m.b], rb)  # forced or nearest sense
        base = {n: poses[n] for n in var_names}  # starting poses of the unknowns

        def build(x: list[float], base=base, names_=tuple(var_names), act=tuple(active)) -> list[float]:  # residuals for the unknown vector x
            cur = dict(poses)  # all poses
            for j, n in enumerate(names_):  # each unknown
                v = x[6 * j: 6 * j + 6]  # its six numbers
                r0, t0 = base[n]  # start
                cur[n] = (m3.matmul(m3.rotvec((v[0] / L, v[1] / L, v[2] / L)), r0), (t0[0] + v[3], t0[1] + v[4], t0[2] + v[5]))  # rotate and move
            refresh_mirrors(cur)  # images follow their seeds
            res: list[float] = []  # all equations
            for a in act:  # each active mate
                mm = ms[a]  # mate
                res += _residual(mm, cur[mm.a], cur[mm.b], refs[a][0], refs[a][1], L, sigma_of.get(a), extra.get(a, {}))  # its equations
            return res  # residuals
        nv = len(var_names)  # components with unknowns

        def expand(y: list[float]) -> list[float]:  # translation-only unknowns -> the full vector (no turning)
            return [0.0 if q % 6 < 3 else y[3 * (q // 6) + q % 6 - 3] for q in range(6 * nv)]  # rotation parts zero
        y, r, iters = m3.least_squares(lambda yy: build(expand(yy)), [0.0] * (3 * nv))  # first try to satisfy everything by moving only: the nearest solution turns nothing it need not turn
        x = expand(y)  # as a full vector
        if max((abs(v) for v in r), default=0.0) > 1e-9:  # turning is needed
            x, r, iters = m3.least_squares(build, [0.0] * (6 * nv))  # full six unknowns each
        report.iterations = iters  # note
        for j, n in enumerate(var_names):  # keep the result
            v = x[6 * j: 6 * j + 6]  # numbers
            r0, t0 = base[n]  # start
            poses[n] = (m3.matmul(m3.rotvec((v[0] / L, v[1] / L, v[2] / L)), r0), (t0[0] + v[3], t0[1] + v[4], t0[2] + v[5]))  # new pose
        refresh_mirrors(poses)  # images follow
        err = max((abs(v) for v in r), default=0.0)  # worst equation
        report.max_error = err  # note
        if err > 1e-4:  # cannot be satisfied together
            others = [j for j in active[:-1] if {ms[j].a, ms[j].b} & {m.a, m.b} and label[j] != label[k]]  # earlier mates on the same components
            names_ = list(dict.fromkeys(describe(j) for j in others))  # once each
            raise FeatureError(f"Conflicting mates: {describe(k)} cannot be satisfied together with " + (", ".join(names_) if names_ else "the earlier mates") + f" (remaining error {err:.4g} mm). Remove or suppress one of them.")  # clear error
        jac = m3.jacobian(build, x, r) if var_names else []  # derivatives at the solution
        rank, _null = m3.rank_and_null(jac, 6 * len(var_names), RANK_TOL) if var_names else (0, [])  # independent equations
        a_root, b_root = root(m.a), root(m.b)  # groups
        if a_root == b_root:  # joins parts that are already joined
            report.loops += 1 if label[k] not in label[:k] else 0  # a loop (a mate made of several equations counts once)
        else:  # first connection
            connected[a_root] = b_root  # merge
        if rank == prev_rank and k > 0 and var_names:  # nothing removed
            text = f"{describe(k)} removes no freedom (already implied by the earlier mates)"  # message
            if text not in report.redundant:  # once
                report.redundant.append(text)  # over-defined
        prev_rank, last_jac = rank, (jac, var_names)  # remember
        if m.kind == "width":  # tab and slot: say when the tab does not fit
            ra2, rb2 = extra[k]["ra2"], extra[k]["rb2"]  # second faces
            n = m3.matvec(poses[m.a][0], ra.d)  # slot normal in the world
            w_slot = abs(m3.dot(n, m3.sub(_w(poses[m.a], ra2)[0], _w(poses[m.a], ra)[0])))  # slot width
            w_tab = abs(m3.dot(n, m3.sub(_w(poses[m.b], rb2)[0], _w(poses[m.b], rb)[0])))  # tab width
            if w_tab > w_slot + 1e-6:  # does not fit
                report.warnings.append(f"{describe(k)}: the tab ({w_tab:.3f} mm) is wider than the slot ({w_slot:.3f} mm) by {w_tab - w_slot:.3f} mm")  # note
    for n, p in poses.items():  # write back
        if n in free_set:  # only what moved
            set_pose(asm.find(n), p)  # component
    if last_jac and last_jac[1]:  # freedom left
        jac, vn = last_jac  # final
        _rank, null = m3.rank_and_null(jac, 6 * len(vn), RANK_TOL)  # null space
        report.dof = len(null)  # degrees of freedom
        report.moving = [n for j, n in enumerate(vn) if any(abs(v[6 * j + q]) > 1e-6 for v in null for q in range(6))]  # who can still move


# ---- joints: drive, limits, links -----------------------------------------------------------------
def joint(asm: Assembly, name: str) -> Mate:  # a hinge or slider by name
    for m in asm.mates:  # each
        if m.name == name and m.kind in JOINT_KINDS:  # match
            return m  # found
    raise FeatureError(f"Joint '{name}' not found (hinge or slider mates need a name to be driven)")  # clear error


def _factors(asm: Assembly, name: str) -> dict[str, float]:  # joint name -> k so that value = k * driver value, through the gear and rack links (both directions)
    links = [m for m in asm.mates if m.kind in LINK_KINDS and not m.suppressed]  # all links
    k = {name: 1.0}  # driver itself
    changed = True  # propagate until nothing new
    while changed:  # sweep
        changed = False  # reset
        for ln in links:  # each link: b = ratio * a
            if ln.ratio == 0:  # nonsense
                raise FeatureError("A gear or rack link needs a ratio other than 0")  # clear error
            if ln.link_a in k and ln.link_b not in k:  # forward
                k[ln.link_b], changed = k[ln.link_a] * ln.ratio, True  # b
            elif ln.link_b in k and ln.link_a not in k:  # backward
                k[ln.link_a], changed = k[ln.link_b] / ln.ratio, True  # a
            elif ln.link_a in k and ln.link_b in k and abs(k[ln.link_b] - k[ln.link_a] * ln.ratio) > 1e-9:  # a closed loop that does not agree
                raise FeatureError(f"The gear and rack links around '{ln.link_a}' and '{ln.link_b}' contradict each other (their ratios do not close the loop)")  # clear error
    return k  # factors


def set_joint(asm: Assembly, name: str, value: float) -> tuple[float, bool]:  # set a joint value, move every linked joint, respect all limits; returns (value used, clamped)
    j = joint(asm, name)  # driver
    k = _factors(asm, name)  # coupled joints
    lo, hi = -math.inf, math.inf  # allowed range of the driver value
    for n, f in k.items():  # each coupled joint
        mj = joint(asm, n)  # joint
        a = (mj.lo / f if mj.lo is not None else -math.inf, mj.hi / f if mj.hi is not None else math.inf)  # its limits as driver values
        lo, hi = max(lo, min(a)), min(hi, max(a))  # intersect (a negative factor swaps the ends)
    if lo > hi + 1e-12:  # no common range
        raise FeatureError(f"The limits of the linked joints {', '.join(k)} leave no travel at all")  # clear error
    used = min(max(value, lo), hi)  # clamp
    for n, f in k.items():  # set all
        joint(asm, n).value = f * used  # linked value
    return used, abs(used - value) > 1e-12  # result


def drive(asm: Assembly, local: dict, name: str, value: float) -> tuple[float, bool, SolveReport]:  # move a joint to a value in safe steps and re-solve; returns (value used, clamped, report)
    j = joint(asm, name)  # joint
    start = j.value  # where it is
    step = STEP_DEG if j.kind == "hinge" else STEP_MM  # largest move per solve
    n = max(1, math.ceil(abs(value - start) / step))  # solves
    used, clamped, rep = start, False, SolveReport()  # result
    for s in range(1, n + 1):  # walk there
        target = start + (value - start) * s / n  # next stop
        used, c = set_joint(asm, name, target)  # linked values
        clamped = clamped or c  # remember
        rep = solve_all(asm, local)  # new placement
        if c:  # hit a limit: stop walking
            break  # end
    return used, clamped, rep  # result


@dataclass  # plain record
class MotionSample:  # one stop of a motion sweep
    value: float  # driver value
    overlaps: list  # Overlap records at this stop


@dataclass  # plain record
class MotionResult:  # a swept motion with collision checks
    joint: str  # driver
    samples: list[MotionSample]  # in order
    first_collision: float | None  # driver value of the first stop with an overlap
    clamped: bool  # a limit stopped the motion early
    note: str = "Collisions are checked at the sampled stops only; a thin part can pass through another between stops. More steps give a finer check."  # limit


def sweep(asm: Assembly, local: dict, name: str, v0: float, v1: float, steps: int = 10, ignore: set | None = None, restore: bool = True) -> MotionResult:  # move the driver from v0 to v1 and check interference at every stop
    from .assembly import interference, placed_shapes  # checks
    saved = [(c, (c.x, c.y, c.z, c.rx, c.ry, c.rz)) for c in asm.components]  # poses
    saved_vals = [(mm, mm.value) for mm in asm.mates]  # joint values
    ignore = {frozenset(p) for p in (ignore or set())}  # pairs that may touch
    samples: list[MotionSample] = []  # result
    first, clamped = None, False  # outcome
    try:  # always restore
        drive(asm, local, name, v0)  # go to the start
        for s in range(steps + 1):  # each stop
            target = v0 + (v1 - v0) * s / max(steps, 1)  # value
            used, c, _rep = drive(asm, local, name, target)  # move
            hits = [h for h in interference(placed_shapes(asm, local)) if frozenset((h.a, h.b)) not in ignore]  # clashes
            samples.append(MotionSample(used, hits))  # record
            if hits and first is None:  # first clash
                first = used  # remember
            if c:  # limit reached
                clamped = True  # note
                break  # stop
    finally:  # put everything back
        if restore:  # caller wants the start state back
            for c, v in saved:  # poses
                c.x, c.y, c.z, c.rx, c.ry, c.rz = v  # restore
            for mm, v in saved_vals:  # values
                mm.value = v  # restore
    return MotionResult(name, samples, first, clamped)  # result


def gear_ratio(driver_teeth: int, driven_teeth: int, internal: bool = False) -> float:  # driven angle = ratio * driver angle; external gears turn opposite ways
    if driver_teeth <= 0 or driven_teeth <= 0:  # nonsense
        raise FeatureError("Tooth counts must be positive")  # clear error
    return (1.0 if internal else -1.0) * driver_teeth / driven_teeth  # N_driver / N_driven


def rack_ratio(pitch_radius_mm: float) -> float:  # rack travel per degree of pinion turn: r * pi / 180
    if pitch_radius_mm <= 0:  # nonsense
        raise FeatureError("The pinion pitch radius must be positive")  # clear error
    return pitch_radius_mm * math.pi / 180.0  # mm per degree
