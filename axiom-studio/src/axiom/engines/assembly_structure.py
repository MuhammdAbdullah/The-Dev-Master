"""Assembly structure: sub-assemblies (an assembly used as a component, with cycle detection), component patterns (linear, circular), mirrored components and replacing a component. Pure geometry, no UI."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # trig
from pathlib import Path  # files
from typing import Callable  # type hints

from . import assembly_math as m3  # vectors
from .assembly import Assembly, Component, Pattern, load_assembly, placed_shapes, solve  # data model
from .features import FeatureError  # errors

SUB_PREFIX = "assembly:"  # a component source that is another assembly file, e.g. "assembly:cad/gearbox.json"
LIMITS = "A sub-assembly is used as one rigid solid (a compound of its placed components): its mates are solved inside it, and the host assembly can mate to its faces and edges but not drive its inner joints. Interference with a sub-assembly checks the whole compound."  # honest limits


# ---- sub-assemblies -------------------------------------------------------------------------
def is_sub(source: str) -> bool:  # is this source another assembly
    return source.startswith(SUB_PREFIX)  # prefix test


def sub_key(rel: str) -> str:  # source key of an assembly file
    return SUB_PREFIX + rel.replace("\\", "/")  # normalised


def dependencies(rel: str, path_of: Callable[[str], Path], _stack: tuple = ()) -> list[str]:  # every assembly file that the one at rel uses, directly or deeper (cycle -> FeatureError)
    if rel in _stack:  # already on the way down
        raise FeatureError("Assembly cycle: " + " -> ".join(_stack[_stack.index(rel):] + (rel,)) + ". An assembly cannot contain itself, directly or through other assemblies.")  # clear error
    asm = load_assembly(path_of(rel))  # its content
    out: list[str] = []  # result
    for c in asm.components:  # each component
        if is_sub(c.source):  # nested assembly
            sub = c.source[len(SUB_PREFIX):]  # file
            for d in [sub] + dependencies(sub, path_of, _stack + (rel,)):  # it and what it uses
                if d not in out:  # once
                    out.append(d)  # keep
    return out  # all


def check_insert(host_rel: str, sub_rel: str, path_of: Callable[[str], Path]) -> None:  # raise FeatureError when putting sub_rel into host_rel would make a cycle
    sub_rel = sub_rel.replace("\\", "/")  # normalised
    if sub_rel == host_rel:  # itself
        raise FeatureError(f"Assembly cycle: {host_rel} -> {host_rel}. An assembly cannot contain itself.")  # clear error
    if not path_of(sub_rel).exists():  # missing file
        raise FeatureError(f"Sub-assembly file {sub_rel} does not exist")  # clear error
    deps = dependencies(sub_rel, path_of)  # what the sub uses
    if host_rel in deps:  # it already uses the host
        raise FeatureError(f"Assembly cycle: {host_rel} -> {sub_rel} -> ... -> {host_rel}. {sub_rel} already contains {host_rel}.")  # clear error


def make_compound(shapes: list):  # one shape holding several solids
    from OCP.BRep import BRep_Builder  # builder
    from OCP.TopoDS import TopoDS_Compound  # container
    comp = TopoDS_Compound()  # empty
    b = BRep_Builder()  # builder
    b.MakeCompound(comp)  # initialise
    for s in shapes:  # each solid
        b.Add(comp, s)  # add
    return comp  # compound


def build_local(source: str, leaf: Callable[[str], object], path_of: Callable[[str], Path], stack: tuple = ()):  # the unplaced shape of a source; assemblies are built recursively
    if not is_sub(source):  # ordinary part or file
        return leaf(source)  # its own loader
    rel = source[len(SUB_PREFIX):]  # file
    if rel in stack:  # cycle
        raise FeatureError("Assembly cycle: " + " -> ".join(stack[stack.index(rel):] + (rel,)) + ". An assembly cannot contain itself, directly or through other assemblies.")  # clear error
    path = path_of(rel)  # where
    if not path.exists():  # missing
        raise FeatureError(f"Sub-assembly file {rel} is missing (restore it or remove the component)")  # clear error
    sub = load_assembly(path)  # content
    local = {c.name: build_local(c.source, leaf, path_of, stack + (rel,)) for c in sub.components}  # its parts
    solve(sub, local)  # its own mates
    return make_compound(list(placed_shapes(sub, local).values()))  # one solid-like shape


# ---- patterns ------------------------------------------------------------------------------
def _instances(p: Pattern, seed: Component) -> list[tuple[list, tuple]]:  # (rotation, translation) of instances 1..count-1
    from .assembly_mates import pose_of  # pose helper
    r0, t0 = pose_of(seed)  # seed pose
    out = []  # result
    for i in range(1, p.count):  # skip the seed
        if p.kind == "linear":  # shifted copies
            out.append((r0, (t0[0] + i * p.vector[0], t0[1] + i * p.vector[1], t0[2] + i * p.vector[2])))  # translated
        else:  # turned copies
            step = p.angle / p.count if abs(p.angle) >= 360.0 - 1e-9 else p.angle / max(p.count - 1, 1)  # degrees between instances
            g = m3.rot_axis(p.axis, math.radians(step * i))  # rotation of the instance
            c = p.centre  # point on the axis
            t = m3.add(m3.matvec(g, m3.sub(t0, c)), c)  # seed position turned about the axis
            out.append((m3.matmul(g, r0), t))  # rotated and moved
    return out  # poses


def rebuild_patterns(asm: Assembly) -> None:  # create, move or remove pattern members so that they follow their seed and the pattern settings
    from .assembly_mates import set_pose  # pose helper
    for p in asm.patterns:  # each pattern
        seed = asm.find(p.seed)  # seed component
        if p.kind not in ("linear", "circular"):  # nonsense
            raise FeatureError(f"Unknown pattern kind '{p.kind}'")  # clear error
        if p.count < 1:  # nonsense
            raise FeatureError("A pattern needs at least 1 instance (the seed)")  # clear error
        poses = _instances(p, seed)  # wanted
        members = [c for c in asm.components if c.group == p.name]  # existing
        for k, pose in enumerate(poses):  # each wanted instance
            if k < len(members):  # reuse
                c = members[k]  # component
            else:  # new
                c = Component(asm.unique_name(f"{p.name}"), seed.source, group=p.name)  # new member
                asm.components.append(c)  # add
            c.source, c.lightweight = seed.source, seed.lightweight  # same part
            set_pose(c, pose)  # place
        for extra in members[len(poses):]:  # too many now
            asm.components.remove(extra)  # drop
            asm.mates = [m for m in asm.mates if extra.name not in (m.a, m.b)]  # and its mates


def add_linear_pattern(asm: Assembly, seed: str, count: int, dx: float, dy: float, dz: float, name: str = "") -> Pattern:  # repeat a component along a vector
    asm.find(seed)  # must exist
    p = Pattern(name or _pattern_name(asm, "LinPattern"), "linear", seed, count, vector=(dx, dy, dz))  # record
    asm.patterns.append(p)  # keep
    rebuild_patterns(asm)  # create members
    return p  # pattern


def add_circular_pattern(asm: Assembly, seed: str, count: int, axis=(0.0, 0.0, 1.0), centre=(0.0, 0.0, 0.0), angle: float = 360.0, name: str = "") -> Pattern:  # repeat a component round an axis
    asm.find(seed)  # must exist
    if m3.norm(axis) < 1e-12:  # no direction
        raise FeatureError("The pattern axis needs a direction")  # clear error
    p = Pattern(name or _pattern_name(asm, "CircPattern"), "circular", seed, count, centre=tuple(centre), axis=tuple(axis), angle=angle)  # record
    asm.patterns.append(p)  # keep
    rebuild_patterns(asm)  # create members
    return p  # pattern


def _pattern_name(asm: Assembly, base: str) -> str:  # unused pattern label
    used = {p.name for p in asm.patterns} | {c.name for c in asm.components}  # taken
    n = 1  # counter
    while f"{base}{n}" in used:  # taken
        n += 1  # next
    return f"{base}{n}"  # free


def remove_pattern(asm: Assembly, name: str) -> None:  # delete a pattern and its members (the seed stays)
    asm.patterns = [p for p in asm.patterns if p.name != name]  # gone
    gone = {c.name for c in asm.components if c.group == name}  # members
    asm.components = [c for c in asm.components if c.group != name]  # drop them
    asm.mates = [m for m in asm.mates if not ({m.a, m.b} & gone)]  # and their mates


# ---- mirror and replace ----------------------------------------------------------------------
def mirror_component(asm: Assembly, name: str, plane: str, offset: float = 0.0) -> Component:  # add a mirror image of a component in a world plane
    seed = asm.find(name)  # source
    if seed.mirror_of:  # mirrored copy of a copy
        raise FeatureError(f"{name} is itself a mirror image; mirror the original '{seed.mirror_of}' instead")  # clear error
    if plane not in ("xy", "yz", "xz"):  # unknown
        raise FeatureError("Mirror plane must be xy, yz or xz")  # clear error
    c = Component(asm.unique_name(f"{name}-mirror"), seed.source, mirror_of=name, mirror_plane=plane, mirror_offset=offset)  # copy
    asm.components.append(c)  # add
    return c  # component


def replace_component(asm: Assembly, name: str, new_source: str, new_shape, local: dict) -> list[str]:  # swap the part behind a component, keeping its place and mates; returns the problems (mates whose picks cannot be found on the new part). Nothing is rolled back here.
    from .assembly_mates import resolve_ref  # reference resolver
    c = asm.find(name)  # component
    c.source = new_source  # new part
    local[name] = new_shape  # its shape
    for other in asm.components:  # mirrored copies and pattern members of it follow
        if other.mirror_of == name:  # mirror image
            local[other.name] = new_shape  # same part
            other.source = new_source  # source
    problems: list[str] = []  # result
    for i, m in enumerate(asm.mates):  # each mate on it
        for side, ref, comp in (("a", m.ref_a, m.a), ("b", m.ref_b, m.b)):  # both ends
            if comp == name and ref and ref.get("kind") in ("face", "edge"):  # a pick on the replaced part
                try:  # still there?
                    resolve_ref(ref, new_shape)  # look
                except FeatureError as exc:  # gone
                    problems.append(f"mate {i + 1} ({m.kind}: {m.b} to {m.a}): {exc}")  # explain
        if m.state is not None and m.kind in ("hinge", "slider", "lock") and name in (m.a, m.b):  # stored reference data belongs to the old part
            m.state = None  # recompute from the placement
    return problems  # list
