"""Design library: a personal folder of reusable parts, assemblies and feature sets. Each entry is a folder with meta.json (name, kind, description, tags, size, volume), a thumbnail and its data (BREP for a part, BREP files plus placement for an assembly, features.json for a feature set). The fastener library stays in fasteners.py and is listed beside these."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # metadata
import math  # thumbnail projection
import os  # environment
import re  # safe names
import shutil  # delete and copy
import time  # created stamp
from dataclasses import dataclass, field  # records
from pathlib import Path  # files

from . import interop  # BREP files, meshes
from .features import Feature, FeatureError, bbox, volume  # shapes

LIMITS = ("Entries are stored as exact BREP in millimetres. A feature set is the recorded steps (sketches are stored inside them; an imported body is copied into the entry) and builds on whatever body it is added to, using the positions it was saved with; inserting it scaled turns it into one body, so it must build on its own. "
          "An assembly entry keeps component placements and mates by name; fastener components are rebuilt from their size. Thumbnails are a quick shaded preview, not a render.")  # honest limits
KINDS = ("part", "assembly", "features")  # entry kinds
ENV = "AXIOM_DESIGN_LIBRARY"  # folder override (tests, shared drives)


def library_dir(root: Path | None = None) -> Path:  # the personal library folder (made when missing)
    path = Path(root) if root else Path(os.environ.get(ENV) or (Path.home() / ".axiom" / "design_library"))  # location
    path.mkdir(parents=True, exist_ok=True)  # make it
    return path  # folder


@dataclass  # plain record
class Entry:  # one library entry
    id: str  # folder name
    name: str  # shown name
    kind: str  # part, assembly or features
    description: str = ""  # free text
    tags: list[str] = field(default_factory=list)  # search words
    created: str = ""  # ISO date
    size_mm: tuple = (0.0, 0.0, 0.0)  # bounding box extent
    volume_mm3: float = 0.0  # volume (parts and assemblies)
    count: int = 0  # faces for a part, components for an assembly, features for a feature set
    path: Path = Path(".")  # entry folder (not saved)

    @property
    def thumbnail(self) -> Path:  # preview image
        return self.path / "thumb.png"  # file

    def meta(self) -> dict:  # what is saved
        return {"id": self.id, "name": self.name, "kind": self.kind, "description": self.description, "tags": self.tags, "created": self.created, "size_mm": list(self.size_mm), "volume_mm3": self.volume_mm3, "count": self.count, "version": 1}  # data


def _new_id(root: Path, name: str) -> str:  # unique folder name from a title
    base = re.sub(r"[^\w-]+", "_", name.strip()).strip("_")[:40] or "item"  # safe
    n, out = 1, base  # counter
    while (root / out).exists():  # taken
        n += 1  # next
        out = f"{base}_{n}"  # numbered
    return out  # free


def _write_meta(entry: Entry) -> None:  # save meta.json
    (entry.path / "meta.json").write_text(json.dumps(entry.meta(), indent=2), encoding="utf-8")  # file


def _tags(tags) -> list[str]:  # clean tag list
    if isinstance(tags, str):  # "a, b"
        tags = tags.split(",")  # split
    return sorted({t.strip().lower() for t in tags if t.strip()})  # unique, sorted


def render_thumbnail(shape, path: Path, size: int = 128, colour: str = "#9AA4B1") -> bool:  # quick shaded preview as PNG; False when it could not be drawn
    try:  # Qt may be missing in a headless engine run
        from PySide6.QtCore import QPointF, Qt  # geometry
        from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF  # drawing
    except ImportError:  # no Qt
        return False  # no thumbnail
    verts, idx = interop.mesh_of(shape, 0.3)  # mesh
    if not idx:  # nothing
        return False  # none
    yaw, pitch = math.radians(-35), math.radians(25)  # same angles as the viewport's start view
    cy, sy, cp, sp = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch)  # trig

    def rot(p):  # world -> view (x right, y up, z towards the viewer)
        x, y, z = p  # parts
        x1, y1 = x * cy - y * sy, x * sy + y * cy  # about z
        return (x1, z * cp + y1 * sp, -z * sp + y1 * cp)  # about x
    pts = [rot(v) for v in verts]  # view coordinates
    lo = [min(p[i] for p in pts) for i in range(3)]  # bounds
    hi = [max(p[i] for p in pts) for i in range(3)]  # bounds
    scale = (size * 0.86) / (max(hi[0] - lo[0], hi[1] - lo[1]) or 1.0)  # fit
    ox, oy = size / 2 - scale * (lo[0] + hi[0]) / 2, size / 2 + scale * (lo[1] + hi[1]) / 2  # centre
    img = QImage(size, size, QImage.Format_ARGB32)  # canvas
    img.fill(QColor("#F3F6FA"))  # light background
    p = QPainter(img)  # painter
    p.setRenderHint(QPainter.Antialiasing, True)  # smooth
    base = QColor(colour)  # body colour
    tris = sorted(idx, key=lambda t: sum(pts[i][2] for i in t))  # far to near
    for a, b, c in tris:  # each triangle
        pa, pb, pc = pts[a], pts[b], pts[c]  # view points
        n = interop._cross(interop._sub(pb, pa), interop._sub(pc, pa))  # normal
        ln = math.sqrt(interop._dot(n, n)) or 1.0  # length
        if n[2] / ln < 0:  # facing away
            continue  # skip
        shade = 0.35 + 0.65 * max(0.0, (n[0] * -0.4 + n[1] * 0.6 + n[2] * 0.7) / ln)  # simple light
        col = QColor(int(base.red() * shade), int(base.green() * shade), int(base.blue() * shade))  # shaded
        p.setPen(col)  # no outline gap
        p.setBrush(col)  # fill
        p.drawPolygon(QPolygonF([QPointF(ox + scale * q[0], oy - scale * q[1]) for q in (pa, pb, pc)]))  # draw
    p.end()  # finish
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    return bool(img.save(str(path), "PNG"))  # write


def _extent(shape) -> tuple:  # size of the bounding box
    x0, y0, z0, x1, y1, z1 = interop.exact_bbox(shape)  # box
    return (x1 - x0, y1 - y0, z1 - z0)  # extent


def save_part(shape, name: str, description: str = "", tags=(), root: Path | None = None, colour: str = "") -> Entry:  # save one body
    if shape is None or shape.IsNull():  # nothing
        raise FeatureError("Nothing to save: build a part first")  # clear error
    lib = library_dir(root)  # folder
    e = Entry(_new_id(lib, name), name.strip() or "Part", "part", description, _tags(tags), time.strftime("%Y-%m-%d"), _extent(shape), volume(shape), interop.count(shape, "face"))  # record
    e.path = lib / e.id  # folder
    e.path.mkdir(parents=True)  # make it
    interop.write_brep(shape, e.path / "part.brep")  # geometry
    (e.path / "colour.txt").write_text(colour, encoding="utf-8")  # colour
    render_thumbnail(shape, e.thumbnail, colour=colour or "#9AA4B1")  # preview
    _write_meta(e)  # metadata
    return e  # entry


def save_features(features: list[Feature], name: str, description: str = "", tags=(), root: Path | None = None) -> Entry:  # save a list of feature steps
    if not features:  # nothing
        raise FeatureError("Nothing to save: the feature list is empty")  # clear error
    lib = library_dir(root)  # folder
    bodies = [(i, f) for i, f in enumerate(features) if f.kind == "imported"]  # imported bodies point at project files: copy them into the entry
    for _i, f in bodies:  # check they can be found before anything is written
        interop.resolve(f.p["file"])  # raises a clear error when the file is missing
    e = Entry(_new_id(lib, name), name.strip() or "Features", "features", description, _tags(tags), time.strftime("%Y-%m-%d"), count=len(features))  # record
    e.path = lib / e.id  # folder
    e.path.mkdir(parents=True)  # make it
    stored = [Feature.from_dict(f.to_dict()) for f in features]  # copies, so the caller's steps keep pointing at the project
    for i, f in bodies:  # each imported body
        (e.path / "bodies").mkdir(exist_ok=True)  # folder
        shutil.copyfile(interop.resolve(f.p["file"]), e.path / "bodies" / f"{i}.brep")  # the exact geometry
        stored[i].p["file"] = f"bodies/{i}.brep"  # relative to the entry
        stored[i].p["library_body"] = True  # marker: copy me into the project when inserted
        colours = f.p.get("colours")  # colour map of the body
        if colours:  # has one
            try:  # a missing colour file only loses colours
                shutil.copyfile(interop.resolve(colours), e.path / "bodies" / f"{i}.colours.json")  # copy
                stored[i].p["colours"] = f"bodies/{i}.colours.json"  # relative
            except (FeatureError, OSError):  # unreadable
                stored[i].p["colours"] = ""  # none
    (e.path / "features.json").write_text(json.dumps({"features": [f.to_dict() for f in stored]}, indent=2), encoding="utf-8")  # steps
    try:  # a preview when the steps build on their own
        from .features import build  # rebuild
        shape = build(load_features(e))  # body (bodies read from the entry)
        e.size_mm, e.volume_mm3 = _extent(shape), volume(shape)  # numbers
        render_thumbnail(shape, e.thumbnail)  # preview
    except FeatureError:  # they need an existing body
        pass  # no thumbnail
    _write_meta(e)  # metadata
    return e  # entry


def save_assembly(parts: list, mates: list, name: str, description: str = "", tags=(), root: Path | None = None) -> Entry:  # parts = [(component name, shape or None, source, placement dict, colour)]; shape None for library fasteners, rebuilt from source
    if not parts:  # nothing
        raise FeatureError("Nothing to save: the assembly has no components")  # clear error
    lib = library_dir(root)  # folder
    e = Entry(_new_id(lib, name), name.strip() or "Assembly", "assembly", description, _tags(tags), time.strftime("%Y-%m-%d"), count=len(parts))  # record
    e.path = lib / e.id  # folder
    (e.path / "parts").mkdir(parents=True)  # make it
    comps, placed = [], []  # records and placed shapes
    for i, (cname, shape, source, placement, colour) in enumerate(parts):  # each component
        rec = {"name": cname, "placement": placement, "colour": colour, "source": source if shape is None else ""}  # record
        if shape is not None:  # real geometry
            interop.write_brep(shape, e.path / "parts" / f"{i}.brep")  # unplaced geometry
            rec["file"] = f"parts/{i}.brep"  # where
            from .assembly import Component, place  # placement
            placed.append(place(shape, Component(cname, "", **{k: placement.get(k, 0.0) for k in ("x", "y", "z", "rx", "ry", "rz")})))  # placed copy for size and preview
        comps.append(rec)  # keep
    (e.path / "assembly.json").write_text(json.dumps({"components": comps, "mates": mates}, indent=2), encoding="utf-8")  # structure
    if placed:  # numbers and preview
        whole = interop.compound(placed)  # all bodies
        e.size_mm, e.volume_mm3 = _extent(whole), sum(volume(s) for s in placed)  # numbers
        render_thumbnail(whole, e.thumbnail)  # preview
    _write_meta(e)  # metadata
    return e  # entry


def list_entries(root: Path | None = None, query: str = "", kind: str = "") -> list[Entry]:  # entries, newest first; damaged folders are skipped
    lib = library_dir(root)  # folder
    out: list[Entry] = []  # result
    for d in sorted(lib.iterdir()):  # each folder
        meta = d / "meta.json"  # file
        if not meta.exists():  # not an entry
            continue  # skip
        try:  # damaged file skips the entry
            m = json.loads(meta.read_text(encoding="utf-8"))  # data
            e = Entry(m["id"], m["name"], m["kind"], m.get("description", ""), list(m.get("tags", [])), m.get("created", ""), tuple(m.get("size_mm", (0, 0, 0))), float(m.get("volume_mm3", 0.0)), int(m.get("count", 0)), d)  # record
        except (OSError, ValueError, KeyError, TypeError):  # unreadable
            continue  # skip
        if kind and e.kind != kind:  # filtered
            continue  # skip
        q = query.strip().lower()  # search text
        if q and q not in " ".join([e.name, e.description, e.kind] + e.tags).lower():  # no match
            continue  # skip
        out.append(e)  # keep
    return sorted(out, key=lambda e: (e.created, e.id), reverse=True)  # newest first


def get(entry_id: str, root: Path | None = None) -> Entry:  # one entry by id
    for e in list_entries(root):  # each
        if e.id == entry_id:  # match
            return e  # found
    raise FeatureError(f"Library entry '{entry_id}' not found")  # clear error


def update(entry_id: str, root: Path | None = None, name: str | None = None, description: str | None = None, tags=None) -> Entry:  # rename or re-tag
    e = get(entry_id, root)  # entry
    if name is not None and name.strip():  # new name
        e.name = name.strip()  # set
    if description is not None:  # new text
        e.description = description  # set
    if tags is not None:  # new tags
        e.tags = _tags(tags)  # set
    _write_meta(e)  # save
    return e  # entry


def delete(entry_id: str, root: Path | None = None) -> None:  # remove an entry and its files
    e = get(entry_id, root)  # entry (checks it is inside the library)
    shutil.rmtree(e.path)  # remove


def load_part(e: Entry):  # (shape, colour) of a part entry
    if e.kind != "part":  # wrong kind
        raise FeatureError(f"'{e.name}' is a {e.kind}, not a part")  # clear error
    colour = ""  # none
    try:  # optional file
        colour = (e.path / "colour.txt").read_text(encoding="utf-8").strip()  # text
    except OSError:  # missing
        pass  # none
    return interop.read_brep(e.path / "part.brep"), colour  # shape and colour


def load_features(e: Entry) -> list[Feature]:  # steps of a feature-set entry
    if e.kind != "features":  # wrong kind
        raise FeatureError(f"'{e.name}' is a {e.kind}, not a feature set")  # clear error
    data = json.loads((e.path / "features.json").read_text(encoding="utf-8"))  # file
    out = [Feature.from_dict(d) for d in data.get("features", [])]  # records
    for f in out:  # bodies stored inside the entry: point at the entry's own files (the workspace copies them into the project on insert)
        if f.p.get("library_body"):  # a stored body
            f.p["file"] = str(e.path / f.p["file"])  # absolute
            if f.p.get("colours"):  # colour map
                f.p["colours"] = str(e.path / f.p["colours"])  # absolute
    return out  # steps


def load_assembly(e: Entry) -> tuple[list, list]:  # (components, mates): components = [{"name", "placement", "colour", "source", "shape"}]
    if e.kind != "assembly":  # wrong kind
        raise FeatureError(f"'{e.name}' is a {e.kind}, not an assembly")  # clear error
    data = json.loads((e.path / "assembly.json").read_text(encoding="utf-8"))  # file
    comps = []  # result
    for c in data.get("components", []):  # each
        c = dict(c)  # copy
        c["shape"] = interop.read_brep(e.path / c["file"]) if c.get("file") else None  # geometry
        comps.append(c)  # keep
    return comps, data.get("mates", [])  # structure


def scale_for_size(e: Entry, target_mm: float, axis: str = "longest") -> float:  # factor that makes the entry's chosen extent (x, y, z or the longest) equal target_mm
    if axis == "longest":  # biggest side
        ref = max(e.size_mm)  # extent
    else:  # one axis
        ref = e.size_mm["xyz".index(axis)]  # extent
    if ref <= 0 or target_mm <= 0:  # nothing to scale by
        raise FeatureError("The entry has no size to scale from, or the target size is not positive")  # clear error
    return target_mm / ref  # factor
