"""Direct editing of solids without a feature history: move a face, offset a face (a hole's radius, a boss), delete faces and heal the gap, replace a face by another plane, split a body by a plane, and combine, subtract or intersect two bodies. Faces are numbered as in picking.Topology; a feature of kind "direct" stores pick descriptors so the edit survives a rebuild."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from .features import FeatureError, _cast, _cut, _faces, _fuse, _s, _unique, bbox, volume  # shared OCP helpers

LIMITS = ("Move and offset use the kernel's face offset with 'intersection' joins: neighbouring faces are extended or trimmed to meet the moved face, which is exact for planes and cylinders. For a flat face the result is checked against the plain extrusion of the face; "
          "when they differ, or the kernel gives nothing, the move runs into another feature: it is refused with the faces in the way and the part is left unchanged, and 'offset and merge' (merge option) adds or removes the swept material and fuses it instead (flat faces and cylinders only). "
          "Delete face heals by extending the neighbouring faces (BOPAlgo_RemoveFeatures); it works on holes, bosses, fillets and pockets, not on a face that is the only wall of a body. Delete boss / pocket finds the connected faces from one pick by walking over convex (boss) or concave (pocket) edges until a ring of the other kind closes the set off; the smaller side of that ring is the feature. "
          "Replace face swaps a flat face for a plane by adding or removing the material in between, swept along the face's own normal (side walls stay square to it). Combine stores a copy of the second body inside the feature, so it rebuilds but does not follow later changes of that body. "
          "Direct edits keep no link to the sketch that made a face, so a later change of that sketch does not move the edited face.")  # honest limits
Vec = tuple[float, float, float]  # 3D point or direction


def _unit(a: Vec) -> Vec:  # unit vector
    n = math.sqrt(sum(c * c for c in a))  # length
    if n < 1e-12:  # zero
        raise FeatureError("A direction must not be zero.")  # message
    return (a[0] / n, a[1] / n, a[2] / n)  # tuple


def _dot(a: Vec, b: Vec) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # sum


def _face(shape, index: int):  # face by index
    faces = _faces(shape)  # distinct faces
    if not 0 <= index < len(faces):  # out of range
        raise FeatureError(f"Face {index + 1} does not exist (the part has {len(faces)} faces).")  # message
    return faces[index]  # face


def _face_facts(face) -> tuple[float, Vec, Vec | None]:  # area, centre, outward normal of a flat face (None when curved)
    from .picking import Topology  # numbering helper with face facts
    info = Topology._face_info(0, face)  # facts
    return info.area, info.centre, info.normal  # tuple


def finish(shape, what: str):  # clean up a result: merge faces on the same surface, require a valid solid with volume
    from OCP.BRepCheck import BRepCheck_Analyzer  # validity
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merge coplanar faces
    from OCP.TopAbs import TopAbs_SOLID  # kind
    if shape is None or shape.IsNull():  # nothing
        raise FeatureError(f"{what}: the kernel returned nothing.")  # message
    solids = _unique(shape, TopAbs_SOLID, "Solid")  # solids
    if not solids:  # an offset returns a closed shell: make a solid of it
        shape = _solid_from_shells(shape)  # solid or None
        solids = _unique(shape, TopAbs_SOLID, "Solid") if shape is not None else []  # again
    if not solids:  # no solid left
        raise FeatureError(f"{what}: no solid is left.")  # message
    merged = shape  # work copy
    try:  # merging is a bonus
        un = ShapeUpgrade_UnifySameDomain(shape, True, True, True)  # edges, faces, concat bsplines
        un.Build()  # run
        merged = un.Shape()  # result
    except Exception:  # keep the unmerged shape
        merged = shape  # unchanged
    if len(solids) == 1:  # a single body: return the solid itself
        solids = _unique(merged, TopAbs_SOLID, "Solid")  # solids of the merged shape
        if len(solids) == 1:  # still one
            merged = solids[0]  # the solid
    if not BRepCheck_Analyzer(merged).IsValid():  # try to repair
        from OCP.ShapeFix import ShapeFix_Shape  # healer
        fixer = ShapeFix_Shape(merged)  # healer
        fixer.Perform()  # run
        merged = fixer.Shape()  # fixed
        if not BRepCheck_Analyzer(merged).IsValid():  # still broken
            raise FeatureError(f"{what}: the result is not a valid solid.")  # message
    if volume(merged) <= 1e-9:  # empty or inverted
        raise FeatureError(f"{what}: the result has no volume.")  # message
    return merged  # ok


def _solid_from_shells(shape):  # closed shell(s) -> solid (None when there is no shell)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid  # builder
    from OCP.ShapeFix import ShapeFix_Solid  # orientation fix
    from OCP.TopAbs import TopAbs_SHELL  # kind
    shells = _unique(shape, TopAbs_SHELL, "Shell")  # shells
    if not shells:  # none
        return None  # nothing
    ms = BRepBuilderAPI_MakeSolid(shells[0])  # first shell
    fixer = ShapeFix_Solid(ms.Solid())  # make the normals point outward
    fixer.Perform()  # run
    return fixer.Solid()  # solid


# ---- face edits ---------------------------------------------------------------------
class OffsetConflict(FeatureError):  # the offset runs into another feature; carries the faces in the way and the volumes involved
    def __init__(self, message: str, blockers: list[int] | None = None) -> None:
        super().__init__(message)  # message
        self.blockers = blockers or []  # face numbers (0-based) in the way


def _swept_prism(shape, index: int, distance: float):  # the footprint of a flat face extruded by `distance` along its outward normal (negative = into the body); None for a curved face
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrude
    from OCP.gp import gp_Vec  # vector
    face = _face(shape, index)  # the face
    _a, _c, normal = _face_facts(face)  # facts
    if normal is None:  # curved
        return None  # no prism
    return BRepPrimAPI_MakePrism(face, gp_Vec(normal[0] * distance, normal[1] * distance, normal[2] * distance)).Shape()  # solid


def _merge_flat(shape, index: int, distance: float):  # "offset and merge": move a flat face by adding (out) or removing (in) the material swept by its footprint, fused with whatever it touches
    prism = _swept_prism(shape, index, distance)  # swept footprint
    if distance > 0:  # grow: the prism joins the body
        return _fuse(shape, prism)  # union
    return _cut(shape, prism)  # shrink: the prism is removed


def _merge_round(shape, index: int, distance: float):  # "offset and merge" for a cylinder face: a ring of material is added or removed
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # ring parts
    from OCP.BRepTools import BRepTools  # bounds
    from OCP.GeomAbs import GeomAbs_Cylinder  # type
    from OCP.gp import gp_Ax2  # frame
    face = _face(shape, index)  # the face
    surf = BRepAdaptor_Surface(face)  # surface
    if surf.GetType() != GeomAbs_Cylinder:  # only cylinders
        raise FeatureError(f"Face {index + 1} is neither flat nor a cylinder; 'offset and merge' cannot move it.")  # message
    cyl = surf.Cylinder()  # geometry
    r, ax = cyl.Radius(), cyl.Position()  # radius and frame
    _u0, _u1, v0, v1 = BRepTools.UVBounds_s(face)  # axial extent
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    loc, d = ax.Location(), ax.Direction()  # a point on the axis and its direction
    outward = face.Orientation() != TopAbs_REVERSED  # the surface normal of a cylinder points away from the axis: True = a boss (material inside), False = a hole
    new_r = r + distance if outward else r - distance  # radius after the move
    if new_r <= 1e-6:  # a hole closed completely
        raise FeatureError(f"The hole would shrink to a radius of {new_r:g} mm.")  # message
    lo, hi = sorted((r, new_r))  # ring
    from OCP.gp import gp_Pnt  # point
    base = gp_Ax2(gp_Pnt(loc.X() + d.X() * v0, loc.Y() + d.Y() * v0, loc.Z() + d.Z() * v0), d)  # at the start of the face
    outer = BRepPrimAPI_MakeCylinder(base, hi, v1 - v0).Shape()  # solid cylinder
    inner = BRepPrimAPI_MakeCylinder(base, lo, v1 - v0).Shape()  # solid cylinder
    ring = _cut(outer, inner)  # the ring of material
    adds = distance > 0  # the face moves along its outward normal: out of the material means more material (a boss grows, a hole shrinks)
    return _fuse(shape, ring) if adds else _cut(shape, ring)  # merge it


def face_normals_of(face) -> list[Vec]:  # outward normals of a face (sampled)
    from .mold import face_normals  # sampler
    return face_normals(face, 3)  # list


def offset_face(shape, index: int, distance: float, on_conflict: str = "refuse"):  # push one face outward (positive) or inward (negative) along its own normal; neighbours extend or trim. on_conflict: "refuse" raises OffsetConflict when the move runs into another feature, "merge" then adds or removes the swept material instead
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin  # offset builder
    from OCP.GeomAbs import GeomAbs_Intersection  # join type
    if on_conflict not in ("refuse", "merge"):  # unknown
        raise FeatureError("on_conflict must be 'refuse' or 'merge'.")  # message
    if distance == 0:  # nothing to do
        return shape  # same
    face = _face(shape, index)  # the face
    flat = _swept_prism(shape, index, distance) is not None  # flat or round
    result, why = None, ""  # outcome of the kernel offset
    try:  # the kernel offset
        mo = BRepOffset_MakeOffset()  # builder
        mo.Initialize(shape, 0.0, 1e-5, BRepOffset_Skin, True, False, GeomAbs_Intersection, False, False)  # all faces stay, only the chosen one moves
        mo.SetOffsetOnFace(face, float(distance))  # the move
        mo.MakeOffsetShape()  # run
        if mo.IsDone():  # built
            result = finish(mo.Shape(), f"Offset face {index + 1}")  # clean result
        else:  # failed
            why = "the kernel could not build the offset"  # reason
    except FeatureError as exc:  # no valid solid came back
        why = str(exc)  # reason
    except Exception as exc:  # kernel failure
        why = f"kernel error: {exc}"  # reason
    reference = None  # what a plain extrusion of the face gives
    if flat:  # compare with the plain swept-prism result: they must agree when nothing is in the way
        reference = _merge_flat(shape, index, distance)  # extrusion result
        if result is not None and abs(volume(result) - volume(reference)) > 1e-6 * max(volume(shape), 1.0):  # differs: the offset moved other features too
            why = f"the kernel result ({volume(result):.1f} mm3) differs from the plain extrusion of the face ({volume(reference):.1f} mm3), so the move changed other features"  # reason
            result = None  # not trusted
    if result is not None:  # fine
        return result  # done
    if on_conflict == "merge":  # fallback requested
        merged = reference if flat else _merge_round(shape, index, distance)  # swept material
        return finish(merged, f"Offset face {index + 1} and merge")  # clean result
    blockers = _faces_in_the_way(shape, index, distance) if flat else []  # which faces
    names = f" It runs into face {', '.join(str(i + 1) for i in blockers)}." if blockers else ""  # detail
    raise OffsetConflict(f"Offset face {index + 1} by {distance:g} mm runs into another feature ({why}).{names} The part is unchanged. Use 'offset and merge' to add or remove the swept material and fuse it with what it touches.", blockers)  # clear message


def _faces_in_the_way(shape, index: int, distance: float) -> list[int]:  # faces whose centre lies inside the region swept by a flat face
    face = _face(shape, index)  # the face
    _a, c0, n = _face_facts(face)  # centre and normal
    prism = _swept_prism(shape, index, distance)  # swept region
    ux0, uy0, uz0, ux1, uy1, uz1 = bbox(prism)  # its box
    out = []  # faces
    lo, hi = sorted((0.0, distance))  # span along the normal
    for i, f in enumerate(_faces(shape)):  # each face
        if i == index:  # itself
            continue  # skip
        _fa, c, _fn = _face_facts(f)  # centre
        s = _dot((c[0] - c0[0], c[1] - c0[1], c[2] - c0[2]), n)  # along the normal
        if lo + 1e-6 < s < hi - 1e-6 and ux0 - 1e-6 <= c[0] <= ux1 + 1e-6 and uy0 - 1e-6 <= c[1] <= uy1 + 1e-6 and uz0 - 1e-6 <= c[2] <= uz1 + 1e-6:  # inside the swept box
            out.append(i)  # in the way
    return out  # list


def _face_normal_at(face, p: Vec) -> Vec:  # outward unit normal of the solid on this face at the point of the face nearest to p
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    from OCP.BRepLProp import BRepLProp_SLProps  # local properties
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf  # projection
    from OCP.BRep import BRep_Tool  # surface access
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    proj = GeomAPI_ProjectPointOnSurf(gp_Pnt(*p), _s(BRep_Tool, "Surface")(face))  # nearest point on the surface
    u, v = proj.LowerDistanceParameters()  # parameters
    sl = BRepLProp_SLProps(BRepAdaptor_Surface(face), u, v, 1, 1e-7)  # properties
    n = sl.Normal()  # normal
    sign = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0  # outward of the solid
    return (sign * n.X(), sign * n.Y(), sign * n.Z())  # tuple


def _edge_convexity(shape, edge, f1, f2) -> bool:  # True when the solid has a convex (outside) edge between the two faces, False for a concave (inside) edge
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # classifier
    from OCP.gp import gp_Pnt  # point
    from OCP.TopAbs import TopAbs_IN  # state
    c = BRepAdaptor_Curve(edge)  # edge curve
    m = c.Value(0.5 * (c.FirstParameter() + c.LastParameter()))  # middle point
    mid = (m.X(), m.Y(), m.Z())  # tuple
    n1, n2 = _face_normal_at(f1, mid), _face_normal_at(f2, mid)  # normals of both faces there
    q = (mid[0] + 0.01 * (n1[0] - n2[0]), mid[1] + 0.01 * (n1[1] - n2[1]), mid[2] + 0.01 * (n1[2] - n2[2]))  # a point across the edge, slightly into one face's side
    q2 = (mid[0] + 0.01 * (n2[0] - n1[0]), mid[1] + 0.01 * (n2[1] - n1[1]), mid[2] + 0.01 * (n2[2] - n1[2]))  # and the other
    inside = [BRepClass3d_SolidClassifier(shape, gp_Pnt(*pt), 1e-7).State() == TopAbs_IN for pt in (q, q2)]  # both in material for an inside corner
    return not all(inside)  # convex unless both are inside


def feature_faces(shape, index: int, kind: str = "boss") -> list[int]:  # all faces of the boss (kind "boss") or pocket/hole (kind "pocket") that the picked face belongs to, found by walking over convex (boss) or concave (pocket) edges until the walk is closed off by a ring of the other kind
    from .mold import _edge_faces  # adjacency
    if kind not in ("boss", "pocket"):  # unknown
        raise FeatureError("kind must be 'boss' or 'pocket'.")  # message
    faces, edges, adj = _edge_faces(shape)  # topology
    if not 0 <= index < len(faces):  # out of range
        raise FeatureError(f"Face {index + 1} does not exist (the part has {len(faces)} faces).")  # message
    want_convex = kind == "boss"  # edges the walk may cross
    cross: dict[int, set[int]] = {i: set() for i in range(len(faces))}  # face -> faces reachable
    boundary_ok: dict[int, bool] = {}  # edge -> is it of the other kind
    for ei, fs in adj.items():  # each edge
        if len(set(fs)) != 2:  # a seam or a free edge
            continue  # skip
        a, b = sorted(set(fs))  # the two faces
        convex = _edge_convexity(shape, edges[ei], faces[a], faces[b])  # kind of edge
        if convex == want_convex:  # may be crossed
            cross[a].add(b)  # link
            cross[b].add(a)  # link
        else:  # closes the feature off
            boundary_ok[ei] = True  # note it
    seen, stack = set(), [index]  # walk
    while stack:  # depth first
        x = stack.pop()  # next
        if x in seen:  # done
            continue  # skip
        seen.add(x)  # mark
        stack += [y for y in cross[x] if y not in seen]  # neighbours
    ring = [ei for ei, fs in adj.items() if len(set(fs)) == 2 and len(seen & set(fs)) == 1]  # edges leaving the set
    area = lambda ids: sum(_face_facts(faces[i])[0] for i in ids)  # total area of some faces
    if ring and area(seen) > area(set(range(len(faces))) - seen):  # the bigger side of the ring is the main body, not the feature
        ring = []  # not a feature
    if not ring or any(ei not in boundary_ok for ei in ring) or len(seen) == len(faces):  # no closed boundary of the other kind: this face is part of the main body
        raise FeatureError(f"Face {index + 1} is not part of a {kind}: the faces joined to it by {'convex' if want_convex else 'concave'} edges are not closed off by a ring of {'concave' if want_convex else 'convex'} edges. Pick a face of the {kind} itself.")  # message
    return sorted(seen)  # indices


def delete_feature(shape, index: int, kind: str = "boss"):  # delete a whole boss (or pocket) from one picked face and heal the body
    return delete_faces(shape, feature_faces(shape, index, kind))  # delete the connected face set


# ---- combine as a history feature ---------------------------------------------------
def shape_to_text(shape) -> str:  # a shape as compact text (compressed BREP) that can be stored in a feature's parameters
    import base64  # text encoding
    import os  # temp file
    import tempfile  # temp file
    import zlib  # compression
    from OCP.BRepTools import BRepTools  # writer
    fd, name = tempfile.mkstemp(suffix=".brep")  # scratch file
    os.close(fd)  # not needed open
    try:  # write and read back
        _s(BRepTools, "Write")(shape, name)  # write
        with open(name, "rb") as fh:  # read it
            data = fh.read()  # bytes
    finally:  # always clean up
        os.unlink(name)  # delete
    return base64.b64encode(zlib.compress(data, 9)).decode("ascii")  # text


def shape_from_text(text: str):  # the shape stored by shape_to_text
    import base64  # text encoding
    import os  # temp file
    import tempfile  # temp file
    import zlib  # compression
    from OCP.BRep import BRep_Builder  # builder
    from OCP.BRepTools import BRepTools  # reader
    from OCP.TopoDS import TopoDS_Shape  # shape
    try:  # decode
        data = zlib.decompress(base64.b64decode(text))  # bytes
    except Exception as exc:  # damaged
        raise FeatureError(f"The stored body of this Combine feature cannot be read ({exc}).") from exc  # message
    fd, name = tempfile.mkstemp(suffix=".brep")  # scratch file
    os.close(fd)  # not needed open
    try:  # write and read
        with open(name, "wb") as fh:  # write
            fh.write(data)  # bytes
        shape = TopoDS_Shape()  # target
        if not _s(BRepTools, "Read")(shape, name, BRep_Builder()):  # parse
            raise FeatureError("The stored body of this Combine feature cannot be read (BREP parse failed).")  # message
    finally:  # always clean up
        os.unlink(name)  # delete
    return shape  # shape


def move_face(shape, index: int, vector: Vec, on_conflict: str = "refuse"):  # move a flat face; only the part of the vector along the face normal counts (the rest would slide the face in its own plane, which changes nothing)
    face = _face(shape, index)  # the face
    _a, _c, normal = _face_facts(face)  # facts
    if normal is None:  # curved
        raise FeatureError(f"Face {index + 1} is not flat; use Offset face to grow or shrink a round face.")  # message
    return offset_face(shape, index, _dot(vector, normal), on_conflict)  # offset by the normal part


def delete_faces(shape, indices: list[int]):  # remove faces and heal: neighbours are extended until they meet
    from OCP.BOPAlgo import BOPAlgo_RemoveFeatures  # feature remover
    if not indices:  # nothing picked
        raise FeatureError("Pick the faces to delete first.")  # message
    rf = BOPAlgo_RemoveFeatures()  # builder
    rf.SetShape(shape)  # input
    for i in indices:  # each face
        rf.AddFaceToRemove(_face(shape, i))  # mark
    rf.Perform()  # run
    if rf.HasErrors():  # failed
        raise FeatureError("The kernel could not delete and heal these faces (they may be the only walls of a body, or the neighbours cannot be extended to close the gap).")  # message
    return finish(rf.Shape(), f"Delete face {', '.join(str(i + 1) for i in indices)}")  # result


def replace_face(shape, index: int, point: Vec, normal: Vec):  # swap a face for the plane through `point` with the given normal: material between them is added (plane outside) or removed (plane inside)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrude
    from OCP.gp import gp_Vec  # vector
    from .weldments import _halfspace  # big half-space box
    face = _face(shape, index)  # the face
    area, centre, fnormal = _face_facts(face)  # facts
    n = _unit(normal)  # plane normal
    if fnormal is not None and _dot(n, fnormal) < 0:  # keep it pointing out of the solid
        n = (-n[0], -n[1], -n[2])  # flip
    if fnormal is not None and _dot(n, fnormal) < 0.2:  # nearly square to the face
        raise FeatureError("The new plane is almost square to the face; replacing it would sweep a huge volume.")  # message
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    diag = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2)  # size
    s = _dot((point[0] - centre[0], point[1] - centre[1], point[2] - centre[2]), n)  # plane distance from the face centre
    length = 3.0 * (diag + abs(s))  # long enough to reach the plane
    big = 4.0 * length  # cutter size
    out = shape  # result
    d = fnormal or n  # the footprint is swept along the face's own normal, so it keeps the side walls square to the face
    grow = BRepPrimAPI_MakePrism(face, gp_Vec(d[0] * length, d[1] * length, d[2] * length)).Shape()  # footprint standing out of the face
    fill = _common(grow, _halfspace(point, (-n[0], -n[1], -n[2]), big))  # the part of it below the plane
    if volume(fill) > 1e-9:  # plane is outside somewhere
        out = _fuse(out, fill)  # add it
    dig = BRepPrimAPI_MakePrism(face, gp_Vec(-d[0] * length, -d[1] * length, -d[2] * length)).Shape()  # footprint going into the solid
    gone = _common(dig, _halfspace(point, n, big))  # the part of it above the plane
    if volume(gone) > 1e-9:  # plane is inside somewhere
        out = _cut(out, gone)  # remove it
    return finish(out, f"Replace face {index + 1}")  # result


def _common(a, b):  # intersection of two shapes
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # boolean
    return BRepAlgoAPI_Common(a, b).Shape()  # result


# ---- bodies -------------------------------------------------------------------------
def split_body(shape, point: Vec, normal: Vec) -> tuple[object, object]:  # (part on the side the normal points to, part on the other side); volumes add up to the original
    from .weldments import _halfspace  # big half-space box
    n = _unit(normal)  # unit
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    big = 4.0 * (math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) + math.dist(point, ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))) + 10.0  # cutter size
    above = _common(shape, _halfspace(point, n, big))  # on the normal side
    below = _common(shape, _halfspace(point, (-n[0], -n[1], -n[2]), big))  # on the other side
    va, vb = volume(above), volume(below)  # volumes
    if va < 1e-9 or vb < 1e-9:  # plane misses the body
        raise FeatureError("The plane does not cut through the body, so there is nothing to split.")  # message
    return finish(above, "Split (upper side)"), finish(below, "Split (lower side)")  # both halves


def combine(a, b, mode: str = "union"):  # union, subtract (a minus b) or intersect two bodies
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse  # booleans
    if mode not in ("union", "subtract", "intersect"):  # unknown
        raise FeatureError("mode must be union, subtract or intersect.")  # message
    op = {"union": BRepAlgoAPI_Fuse, "subtract": BRepAlgoAPI_Cut, "intersect": BRepAlgoAPI_Common}[mode](a, b)  # boolean
    if not op.IsDone():  # failed
        raise FeatureError(f"The kernel could not {mode} the two bodies.")  # message
    return finish(op.Shape(), mode.capitalize())  # clean result


# ---- as a history feature -----------------------------------------------------------
OPS = ("move_face", "offset_face", "delete_face", "delete_boss", "delete_pocket", "replace_face", "split", "combine", "split_mixed")  # what a "direct" feature can do


def apply(shape, p: dict):  # run a stored direct edit on the shape built so far
    from .picking import Topology  # robust pick matching
    op = p.get("op")  # which edit
    if op not in OPS:  # unknown
        raise FeatureError(f"Unknown direct edit '{op}'.")  # message
    if op == "combine":  # a stored second body, no picks
        tool = shape_from_text(p.get("tool", ""))  # the body as it was when the feature was made
        return combine(shape, tool, p.get("mode", "union"))  # boolean
    if op == "split_mixed":  # split every face that changes draft sign along its zero-draft curve (mold tools)
        from .mold import split_mixed_faces  # mold engine
        new, _lines, _bad = split_mixed_faces(shape, tuple(p.get("pull", (0.0, 0.0, 1.0))))  # split
        return new  # same volume, more faces (not merged back)
    if op == "split":  # no picks needed
        up, low = split_body(shape, tuple(p["point"]), tuple(p["normal"]))  # both sides
        keep = p.get("keep", "above")  # which half the part keeps
        if keep == "both":  # a compound of the two halves
            from .weldments import _compound  # helper
            return _compound([up, low])  # two bodies
        return up if keep == "above" else low  # one half
    picked = p.get("picked") or []  # stored descriptors
    if not picked:  # nothing stored
        raise FeatureError("No faces are picked. Select faces in the 3D view first.")  # message
    topo = Topology(shape)  # numbering
    idx = topo.resolve_all(list(picked), "face")  # indices in this shape
    if op == "delete_face":  # any number
        return delete_faces(shape, idx)  # heal
    if op in ("delete_boss", "delete_pocket"):  # the whole feature the picked face belongs to
        faces = sorted({f for i in idx for f in feature_faces(shape, i, "boss" if op == "delete_boss" else "pocket")})  # connected face sets
        return delete_faces(shape, faces)  # heal
    if op == "replace_face":  # first face replaced by the plane of the last
        if len(idx) != 2:  # needs a target
            raise FeatureError("Replace face needs two picks: the face to replace, then the flat face whose plane it takes.")  # message
        tgt = topo.faces[idx[1]]  # target face facts
        if tgt.normal is None:  # curved
            raise FeatureError("The target face must be flat.")  # message
        return replace_face(shape, idx[0], tgt.centre, tgt.normal)  # swap
    if len(idx) != 1:  # one face at a time
        raise FeatureError(f"{op.replace('_', ' ').capitalize()} works on one face at a time; {len(idx)} are picked.")  # message
    d = float(p.get("distance", 0.0))  # mm
    mode = "merge" if p.get("merge") else "refuse"  # what to do when the move runs into another feature
    return move_face(shape, idx[0], tuple(c * d for c in (topo.faces[idx[0]].normal or (0, 0, 0))), mode) if op == "move_face" else offset_face(shape, idx[0], d, "merge" if p.get("merge") else "refuse")  # edit
