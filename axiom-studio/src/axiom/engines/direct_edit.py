"""Direct editing of solids without a feature history: move a face, offset a face (a hole's radius, a boss), delete faces and heal the gap, replace a face by another plane, split a body by a plane, and combine, subtract or intersect two bodies. Faces are numbered as in picking.Topology; a feature of kind "direct" stores pick descriptors so the edit survives a rebuild."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from .features import FeatureError, _cast, _cut, _faces, _fuse, _s, _unique, bbox, volume  # shared OCP helpers

LIMITS = ("Move and offset use the kernel's face offset with 'intersection' joins: neighbouring faces are extended or trimmed to meet the moved face, which is exact for planes and cylinders but can fail "
          "when the face would run into another feature (the edit is then refused with a message, the part is left unchanged). Delete face heals by extending the neighbouring faces (BOPAlgo_RemoveFeatures); it works on holes, bosses, "
          "fillets and pockets, not on a face that is the only wall of the body. Replace face swaps a flat face for a plane by adding or removing the material in between, swept along the face's own normal (side walls stay square to it). "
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
def offset_face(shape, index: int, distance: float):  # push one face outward (positive) or inward (negative) along its own normal; neighbours extend or trim
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin  # offset builder
    from OCP.GeomAbs import GeomAbs_Intersection  # join type
    if distance == 0:  # nothing to do
        return shape  # same
    face = _face(shape, index)  # the face
    mo = BRepOffset_MakeOffset()  # builder
    mo.Initialize(shape, 0.0, 1e-5, BRepOffset_Skin, True, False, GeomAbs_Intersection, False, False)  # all faces stay, only the chosen one moves
    mo.SetOffsetOnFace(face, float(distance))  # the move
    mo.MakeOffsetShape()  # run
    if not mo.IsDone():  # failed
        raise FeatureError(f"The kernel could not offset face {index + 1} by {distance:g} mm (it would run into another face, or leave the neighbours without a surface to extend).")  # message
    return finish(mo.Shape(), f"Offset face {index + 1}")  # clean result


def move_face(shape, index: int, vector: Vec):  # move a flat face; only the part of the vector along the face normal counts (the rest would slide the face in its own plane, which changes nothing)
    face = _face(shape, index)  # the face
    _a, _c, normal = _face_facts(face)  # facts
    if normal is None:  # curved
        raise FeatureError(f"Face {index + 1} is not flat; use Offset face to grow or shrink a round face.")  # message
    return offset_face(shape, index, _dot(vector, normal))  # offset by the normal part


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
OPS = ("move_face", "offset_face", "delete_face", "replace_face", "split")  # what a "direct" feature can do


def apply(shape, p: dict):  # run a stored direct edit on the shape built so far
    from .picking import Topology  # robust pick matching
    op = p.get("op")  # which edit
    if op not in OPS:  # unknown
        raise FeatureError(f"Unknown direct edit '{op}'.")  # message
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
    return move_face(shape, idx[0], tuple(c * d for c in (topo.faces[idx[0]].normal or (0, 0, 0)))) if op == "move_face" else offset_face(shape, idx[0], d)  # edit
