"""Assembly display helpers: exploded view steps, and the component cache for large assemblies (placed shapes and meshes are rebuilt only for components that changed; lightweight components are drawn as boxes until resolved). Pure geometry plus timing numbers, no UI."""  # module purpose

from __future__ import annotations  # allow modern type hints

import time  # cost numbers
from dataclasses import dataclass, field  # records
from typing import Callable  # type hints

from . import assembly_math as m3  # vectors
from .assembly import Assembly, ExplodeStep, place, placed_shapes  # data model
from .features import FeatureError, bbox  # errors

LIMITS = "Cost numbers are wall-clock times and counts measured on this machine; memory is an estimate of the triangle storage (72 bytes per triangle), not the real process memory. The cache is keyed by component pose and source object: it cannot see edits inside a source that kept the same object, so rebuild after editing a part."  # honest limits
BYTES_PER_TRIANGLE = 72  # 3 points x 3 floats x 8 bytes


# ---- exploded view ---------------------------------------------------------------------------
def add_explode_step(asm: Assembly, name: str, components: list[str], direction, distance: float) -> ExplodeStep:  # append an explode step
    names = {c.name for c in asm.components}  # known
    missing = [n for n in components if n not in names]  # unknown
    if missing:  # typo
        raise FeatureError(f"Explode step '{name}': component {', '.join(missing)} not found")  # clear error
    if not components:  # empty
        raise FeatureError("An explode step needs at least one component")  # clear error
    if m3.norm(direction) < 1e-12:  # no direction
        raise FeatureError("An explode step needs a direction (not 0, 0, 0)")  # clear error
    step = ExplodeStep(name, list(components), tuple(float(v) for v in direction), float(distance))  # record
    asm.explode_steps.append(step)  # keep
    return step  # step


def move_explode_step(asm: Assembly, index: int, new_index: int) -> None:  # change the order of the steps
    if not (0 <= index < len(asm.explode_steps) and 0 <= new_index < len(asm.explode_steps)):  # outside
        raise FeatureError("Explode step number out of range")  # clear error
    asm.explode_steps.insert(new_index, asm.explode_steps.pop(index))  # move


def explode_offsets(asm: Assembly, progress: float) -> dict[str, tuple[float, float, float]]:  # offset of every component at a progress from 0 to the number of steps (step k moves while progress goes from k to k+1)
    n = len(asm.explode_steps)  # steps
    t = max(0.0, min(float(n), progress))  # clamped
    out = {c.name: (0.0, 0.0, 0.0) for c in asm.components}  # nobody moved
    for k, st in enumerate(asm.explode_steps):  # each step in order
        w = max(0.0, min(1.0, t - k))  # how far this step has gone
        if w == 0.0:  # not started
            continue  # skip
        d = m3.scale(m3.unit(st.direction), st.distance * w)  # movement of the step
        for name in st.components:  # who moves
            if name in out:  # still exists
                out[name] = m3.add(out[name], d)  # accumulate
    return out  # offsets


def move_shape(shape, v):  # a copy moved by a vector
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Trsf, gp_Vec  # geometry
    if abs(v[0]) + abs(v[1]) + abs(v[2]) < 1e-12:  # not moved
        return shape  # as is
    t = gp_Trsf()  # transform
    t.SetTranslation(gp_Vec(*v))  # shift
    return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy


def exploded_shapes(asm: Assembly, placed: dict, progress: float) -> dict:  # placed shapes moved by the explode offsets
    off = explode_offsets(asm, progress)  # per component
    return {n: move_shape(s, off.get(n, (0.0, 0.0, 0.0))) for n, s in placed.items()}  # moved


def exploded_items(asm: Assembly, local: dict, progress: float) -> list:  # manufacturing AssemblyItems (bounding boxes, centre positions) of the placed components moved by the SAVED explode steps at a progress; used by the Documents exploded drawing
    from .manufacturing import AssemblyItem  # drawing record
    placed = placed_shapes(asm, local)  # where everything is
    off = explode_offsets(asm, progress)  # saved steps
    items = []  # result
    for i, (n, s) in enumerate(placed.items(), start=1):  # each component
        x0, y0, z0, x1, y1, z1 = bbox(s)  # extent
        o = off.get(n, (0.0, 0.0, 0.0))  # its offset
        items.append(AssemblyItem(n, (x1 - x0, y1 - y0, z1 - z0), ((x0 + x1) / 2 + o[0], (y0 + y1) / 2 + o[1], (z0 + z1) / 2 + o[2]), i))  # box
    return items  # items


# ---- cache and lightweight mode -------------------------------------------------------------------
def box_triangles(bb: tuple) -> list:  # 12 triangles of a bounding box (the lightweight stand-in)
    x0, y0, z0, x1, y1, z1 = bb  # extent
    p = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0), (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]  # corners
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]  # faces, outward winding
    out = []  # triangles
    for a, b, c, d in quads:  # each face
        out += [(p[a], p[b], p[c]), (p[a], p[c], p[d])]  # two triangles
    return out  # 12


@dataclass  # plain record
class CacheStats:  # cost numbers of the last refresh
    components: int = 0  # in the assembly
    placed_rebuilt: int = 0  # placed shapes recomputed
    placed_reused: int = 0  # placed shapes taken from the cache
    meshes_built: int = 0  # tessellations done
    meshes_reused: int = 0  # tessellations taken from the cache
    meshes_deferred: int = 0  # lightweight components drawn as boxes
    meshes_coarse: int = 0  # far components drawn with the simplified (coarse) mesh
    triangles: int = 0  # in all meshes shown
    place_ms: float = 0.0  # time placing
    mesh_ms: float = 0.0  # time tessellating
    per_component: dict = field(default_factory=dict)  # name -> (triangles, ms, "built"|"reused"|"box")

    @property
    def memory_mb(self) -> float:  # estimate
        return self.triangles * BYTES_PER_TRIANGLE / 1e6  # MB

    def text(self) -> str:  # one line
        return (f"{self.components} components: placed {self.placed_rebuilt} rebuilt / {self.placed_reused} reused ({self.place_ms:.1f} ms); "
                f"meshes {self.meshes_built} built ({self.meshes_coarse} coarse) / {self.meshes_reused} reused / {self.meshes_deferred} lightweight boxes ({self.mesh_ms:.1f} ms); "
                f"{self.triangles} triangles, about {self.memory_mb:.2f} MB")  # summary


LOD_BOX_RATIO = 0.02  # a component whose size is below this fraction of its distance is drawn as a box
LOD_COARSE_RATIO = 0.10  # below this fraction it is drawn with the coarse mesh
COARSE_DEFLECTION_FACTOR = 0.02  # coarse mesh chord error = this fraction of the component size


def lod_levels(boxes: dict, eye: tuple[float, float, float]) -> dict[str, str]:  # level of detail per component from the apparent size = size / distance to the eye: "full", "coarse" or "box". boxes: name -> bounding box. A rule of thumb, not a screen-space error bound.
    out = {}  # result
    for n, bb in boxes.items():  # each component
        c = ((bb[0] + bb[3]) / 2, (bb[1] + bb[4]) / 2, (bb[2] + bb[5]) / 2)  # centre
        size = ((bb[3] - bb[0]) ** 2 + (bb[4] - bb[1]) ** 2 + (bb[5] - bb[2]) ** 2) ** 0.5  # diagonal
        dist = max(((c[0] - eye[0]) ** 2 + (c[1] - eye[1]) ** 2 + (c[2] - eye[2]) ** 2) ** 0.5 - size / 2, 1e-9)  # to the nearest point of its sphere
        ratio = size / dist  # apparent size
        out[n] = "box" if ratio < LOD_BOX_RATIO else ("coarse" if ratio < LOD_COARSE_RATIO else "full")  # level
    return out  # levels


def coarse_deflection(shape) -> float:  # chord error of the simplified mesh for a shape
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    return max(0.2, COARSE_DEFLECTION_FACTOR * ((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2) ** 0.5)  # at least the normal 0.2 mm


class ComponentCache:  # remembers placed shapes and meshes per component
    def __init__(self) -> None:  # empty
        self._placed: dict[str, tuple] = {}  # name -> (key, shape)
        self._mesh: dict[str, tuple] = {}  # name -> (key, mesh)
        self.stats = CacheStats()  # last numbers

    @staticmethod
    def pose_key(c, src_shape) -> tuple:  # what decides the placed shape
        return (id(src_shape), round(c.x, 7), round(c.y, 7), round(c.z, 7), round(c.rx, 7), round(c.ry, 7), round(c.rz, 7), c.mirror_of, c.mirror_plane, c.mirror_offset)  # identity of the result

    def placed(self, asm: Assembly, local: dict) -> dict:  # placed shapes, rebuilding only the components whose pose or source changed
        from .assembly import mirror_shape  # mirror
        st = CacheStats(components=len(asm.components))  # fresh numbers
        t0 = time.perf_counter()  # start
        out: dict = {}  # result
        for c in asm.components:  # ordinary first
            if c.mirror_of:  # later
                continue  # skip
            key = self.pose_key(c, local[c.name])  # identity
            hit = self._placed.get(c.name)  # cached
            if hit and hit[0] == key:  # unchanged
                out[c.name] = hit[1]  # reuse
                st.placed_reused += 1  # count
            else:  # rebuild
                out[c.name] = place(local[c.name], c)  # place
                self._placed[c.name] = (key, out[c.name])  # keep
                st.placed_rebuilt += 1  # count
        for c in asm.components:  # mirrored copies
            if not c.mirror_of:  # ordinary
                continue  # done
            seed_key = self.pose_key(asm.find(c.mirror_of), local[c.mirror_of])  # seed identity
            key = (seed_key, c.mirror_plane, c.mirror_offset)  # identity
            hit = self._placed.get(c.name)  # cached
            if hit and hit[0] == key:  # unchanged
                out[c.name] = hit[1]  # reuse
                st.placed_reused += 1  # count
            else:  # rebuild
                out[c.name] = mirror_shape(out[c.mirror_of], c.mirror_plane, c.mirror_offset)  # reflect
                self._placed[c.name] = (key, out[c.name])  # keep
                st.placed_rebuilt += 1  # count
        for gone in set(self._placed) - {c.name for c in asm.components}:  # removed components
            self._placed.pop(gone, None)  # forget
            self._mesh.pop(gone, None)  # forget
        st.place_ms = (time.perf_counter() - t0) * 1000.0  # time
        self.stats = st  # keep
        return {c.name: out[c.name] for c in asm.components}  # in order

    def begin_draw(self) -> None:  # start counting a new redraw (the placed numbers stay from the last solve)
        st = self.stats  # numbers
        st.meshes_built = st.meshes_reused = st.meshes_deferred = st.triangles = 0  # counters
        st.mesh_ms = 0.0  # time
        st.per_component = {}  # per component

    def mesh(self, name: str, shape, tessellate: Callable[[object], object], lightweight: bool = False, size: Callable[[object], int] | None = None, lod: str = "full", coarse: Callable[[object], object] | None = None):  # the mesh of one placed shape; lightweight components (or lod "box") give a box and the shape is not meshed; lod "coarse" uses the simplified mesh (coarse callable, a tessellation with a larger chord error)
        st = self.stats  # numbers
        t0 = time.perf_counter()  # start
        if lightweight or lod == "box":  # defer
            tris = box_triangles(bbox(shape))  # 12 triangles
            st.meshes_deferred += 1  # count
            st.triangles += len(tris)  # count
            st.per_component[name] = (len(tris), 0.0, "box")  # record
            return tris  # box only
        level = "coarse" if (lod == "coarse" and coarse is not None) else "full"  # what is built
        hit = self._mesh.get(name)  # cached
        if hit and hit[0] is shape and hit[2] == level:  # same placed shape object at the same level
            mesh = hit[1]  # reuse
            st.meshes_reused += 1  # count
            state = "reused"  # label
        else:  # build
            mesh = (coarse if level == "coarse" else tessellate)(shape)  # mesh
            self._mesh[name] = (shape, mesh, level)  # keep the shape so the comparison stays valid
            st.meshes_built += 1  # count
            st.meshes_coarse += 1 if level == "coarse" else 0  # count
            state = "built"  # label
        ms = (time.perf_counter() - t0) * 1000.0  # time
        n = size(mesh) if size else len(getattr(mesh, "triangles", mesh))  # triangles
        st.mesh_ms += ms if state == "built" else 0.0  # only real work
        st.triangles += n  # count
        st.per_component[name] = (n, ms, state)  # record
        return mesh  # result

    def clear(self) -> None:  # forget everything
        self._placed.clear()  # shapes
        self._mesh.clear()  # meshes
