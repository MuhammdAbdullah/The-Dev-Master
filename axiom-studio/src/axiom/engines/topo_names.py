"""Persistent names for faces and edges (topological naming) built from OpenCASCADE operation history.

Every face and edge of the part gets a text name while the feature list is built. Names are created where a feature makes geometry (an extrude names its caps and one side face per sketch edge) and are carried through every boolean, fillet, chamfer, transform and pattern with the kernel's own history (`Modified`, `Generated`, `IsDeleted`). Edges that no history names are named from the faces they join. A pick stores the NAME; after any rebuild the name is looked up in the new shape. Names that the history says were deleted give a clear error; names the build has never seen fall back to the position/size matching in `picking.py`."""  # module purpose

from __future__ import annotations  # modern hints

LIMITS = ("Names follow the kernel's operation history, so a pick survives moved, resized or split faces and edges as long as the features that made them keep their order. "
          "Side faces of a sketch feature are named by the sketch entity number and its role (for example o0.e3.side, or o0.e2.side1 for the second side of a rectangle), so adding, reordering or deleting OTHER sketch entities does not re-point a name; the geometric match from profile edge to entity can fail when two entities overlap exactly (the lower number wins) and a name is lost when its own entity is deleted. "
          "A face merged into another can still make a stored name point at a different face (the pick is reported when its name is deleted, not when it is re-used). "
          "A picked face that was split into several resolves to all pieces for fillet, chamfer and shell, and is reported as ambiguous for a hole.")  # honest limits
MAX_NAME = 160  # longer names are shortened with a hash so they stay readable in the Properties page


def _shorten(name: str) -> str:  # keep names bounded
    if len(name) <= MAX_NAME:  # fine
        return name  # as is
    import hashlib  # short digest
    return name[:60] + "~" + hashlib.md5(name.encode()).hexdigest()[:10]  # shortened


def profile_roles(sketch, edges: list) -> list[tuple[int, str]]:  # for each profile edge (in sketch coordinates): (entity number, role) found by where the edge's middle lies on the sketch's entities
    import math  # distances
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve of an edge
    from . import sketch_geom as sg  # primitives of entities
    out: list[tuple[int, str]] = []  # result
    for edge in edges:  # each profile edge
        c = BRepAdaptor_Curve(edge)  # its curve
        pt = c.Value((c.FirstParameter() + c.LastParameter()) / 2.0)  # a point in its middle
        x, y = pt.X(), pt.Y()  # sketch plane coordinates
        best = (1e18, -1, "side")  # distance, entity, role
        for ent in sorted(sketch.entities, key=lambda q: q.id):  # lowest number wins a tie
            for k, prim in enumerate(sg.primitives(ent)):  # pieces
                if prim[0] == "seg":  # straight piece
                    x1, y1, x2, y2 = prim[1:5]  # ends
                    dx, dy = x2 - x1, y2 - y1  # direction
                    n2 = dx * dx + dy * dy  # squared length
                    t = 0.0 if n2 == 0 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / n2))  # nearest point on the piece
                    d = math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))  # distance
                else:  # circle or arc
                    d = abs(math.hypot(x - prim[1], y - prim[2]) - prim[3])  # distance to the circle
                    if prim[5] < 359.999 and not sg._on_arc(prim, x, y):  # outside the arc's range
                        d = 1e9  # not this one
                if d < best[0] - 1e-7:  # clearly closer
                    role = f"side{k}" if ent.kind == "rect" else "side"  # a rectangle has four sides
                    best = (d, ent.id, role)  # keep
        out.append((best[1], best[2]))  # winner
    return out  # roles


def _centre(shape) -> tuple[float, float, float]:  # a repeatable sort key for pieces of one split shape
    from .features import bbox  # extent
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # box
    return (round((x0 + x1) / 2, 4), round((y0 + y1) / 2, 4), round((z0 + z1) / 2, 4))  # centre of the box


class NameMap:  # shape -> names, name -> shapes, and what was deleted by which feature
    def __init__(self) -> None:  # empty
        self._by_hash: dict[int, list[tuple[object, list[str]]]] = {}  # hash bucket -> (shape, names)
        self.deleted: dict[str, str] = {}  # name -> feature that deleted it

    # ---- lookup ---------------------------------------------------------------------
    def _slot(self, shape, create: bool = False):  # the (shape, names) entry for a shape (same TShape and location)
        bucket = self._by_hash.setdefault(hash(shape), []) if create else self._by_hash.get(hash(shape), [])  # bucket
        for entry in bucket:  # each
            if entry[0].IsSame(shape):  # same shape
                return entry  # found
        if create:  # new
            entry = (shape, [])  # record
            bucket.append(entry)  # keep
            return entry  # new entry
        return None  # unknown

    def names_of(self, shape) -> list[str]:  # names of one face or edge (first is the main one)
        e = self._slot(shape)  # entry
        return list(e[1]) if e else []  # copy

    def name_of(self, shape) -> str | None:  # main name
        n = self.names_of(shape)  # all
        return n[0] if n else None  # first

    def add(self, shape, name: str) -> None:  # give a shape a name
        name = _shorten(name)  # bounded
        e = self._slot(shape, True)  # entry
        if name not in e[1]:  # new for it
            e[1].append(name)  # keep
        self.deleted.pop(name, None)  # it exists again

    def all_names(self) -> set[str]:  # every name in use
        return {n for bucket in self._by_hash.values() for _s, names in bucket for n in names}  # set

    def find(self, name: str) -> list:  # shapes carrying the name, or a piece of it ("name#0", "name#1" after a split)
        out = []  # result
        for bucket in self._by_hash.values():  # all
            for shape, names in bucket:  # each
                if any(n == name or n.startswith(name + "#") for n in names):  # exact or a piece
                    out.append(shape)  # keep
        return out  # shapes

    def prune(self, result) -> None:  # forget shapes that are not in the result any more
        from .features import _edges, _faces  # explorers
        keep: dict[int, list[tuple[object, list[str]]]] = {}  # new table
        for s in _faces(result) + _edges(result):  # what is left
            e = self._slot(s)  # known?
            if e is not None:  # yes
                keep.setdefault(hash(s), []).append(e)  # keep
        self._by_hash = keep  # replace

    # ---- history ----------------------------------------------------------------------
    def transfer(self, maker, inputs: list, feature: str, suffix: str = "") -> None:  # carry names through one kernel operation (boolean, fillet, transform...) using its history
        from OCP.TopAbs import TopAbs_FACE  # type test
        from .features import _edges, _faces  # explorers
        pending: list[tuple[object, str]] = []  # new (shape, name) pairs, applied after the loop so lookups stay on the old state
        for src in inputs:  # each input shape
            for s in _faces(src) + _edges(src):  # its faces and edges
                names = self.names_of(s)  # known names
                if not names:  # unnamed
                    continue  # nothing to carry
                if maker.IsDeleted(s):  # removed by the operation
                    for n in names:  # all its names
                        self.deleted[n] = feature  # remember who
                    continue  # next
                mods = [m for m in maker.Modified(s)]  # what it became
                if not mods and suffix:  # a copy keeps no shared shapes: nothing to carry
                    continue  # next
                if len(mods) > 1:  # split into pieces: repeatable order
                    mods.sort(key=_centre)  # by position
                for k, m in enumerate(mods):  # each piece
                    for n in names:  # each name
                        pending.append((m, n + suffix + (f"#{k}" if len(mods) > 1 else "")))  # piece name
                gens = [g for g in maker.Generated(s) if g.ShapeType() == TopAbs_FACE]  # faces born from this shape (a filleted edge makes the fillet face)
                if len(gens) > 1:  # order
                    gens.sort(key=_centre)  # by position
                for k, g in enumerate(gens):  # each
                    pending.append((g, f"{names[0]}{suffix}>{feature}" + (f"#{k}" if len(gens) > 1 else "")))  # generated name
        for shape, name in pending:  # apply
            if self._slot(shape) is None or name not in self.names_of(shape):  # a face generated twice keeps its first name first
                if name.endswith(f">{feature}") and self.names_of(shape):  # already named: keep the older name as main
                    continue  # skip
                self.add(shape, name)  # name it

    def name_unnamed_faces(self, shape, prefix: str) -> None:  # last resort: ordinal names in position order
        from .features import _faces  # explorer
        todo = [f for f in _faces(shape) if not self.names_of(f)]  # unnamed
        todo.sort(key=_centre)  # repeatable
        taken = self.all_names()  # avoid clashes
        k = 0  # counter
        for f in todo:  # each
            while f"{prefix}{k}" in taken:  # used already
                k += 1  # next
            self.add(f, f"{prefix}{k}")  # name it
            taken.add(f"{prefix}{k}")  # used
            k += 1  # next

    def name_unnamed_edges(self, shape) -> None:  # edges are named from the two faces they join, which survives anything that keeps the faces
        from .features import _edges, _faces  # explorers
        faces = _faces(shape)  # faces
        adjacent: dict[int, list[str]] = {}  # edge hash -> face names
        owners: dict[int, list[object]] = {}  # edge hash -> edges
        for f in faces:  # each face
            fname = self.name_of(f) or "?"  # its name
            for e in _edges(f):  # its edges
                adjacent.setdefault(hash(e), []).append(fname)  # joined faces
        todo = [e for e in _edges(shape) if not self.names_of(e)]  # unnamed edges
        groups: dict[str, list] = {}  # base name -> edges
        for e in todo:  # each
            base = "E(" + "|".join(sorted(set(adjacent.get(hash(e), ["?"])))) + ")"  # name from the faces
            groups.setdefault(base, []).append(e)  # group
        taken = self.all_names()  # avoid clashes
        for base, edges in groups.items():  # each group
            edges.sort(key=_centre)  # repeatable order
            k = 0  # counter
            for e in edges:  # each edge
                cand = base if k == 0 else f"{base}~{k}"  # name
                while _shorten(cand) in taken:  # used already
                    k += 1  # next
                    cand = f"{base}~{k}"  # try again
                self.add(e, cand)  # name it
                taken.add(_shorten(cand))  # used
                k += 1  # next

    def finish(self, result, feature: str) -> None:  # after one feature: forget what is gone, name what is new
        self.prune(result)  # only the live shapes
        self.name_unnamed_faces(result, f"{feature}.u")  # faces nothing named
        self.name_unnamed_edges(result)  # edges from their faces


def describe(names: NameMap, shape) -> str:  # one line for the Properties page
    n = names.names_of(shape)  # names
    return n[0] if n else "(unnamed)"  # main name
