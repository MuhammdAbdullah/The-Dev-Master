"""Associative drawings: a drawing is stored as a definition (views with projection, section planes, scale and position; dimensions and annotations attached to model references) and is rebuilt from the exact solid every time the model changes. References are re-attached to the changed model where possible and flagged dangling where not. Builds the sheet with ISO A0-A4 or ANSI frames, zone letters and the full title block."""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # definitions are copied, not shared
import json  # saving
import math  # geometry
from dataclasses import dataclass, field

from . import drawing_gdt as gdt  # feature control frames
from . import drawing_hatch as hatch  # material hatch
from . import drawing_layout as lay_out  # label placement
from . import drawing_refs as refs  # references and holes
from . import drawing_sections as sec  # section variants, break, iso
from . import drawing_std as std  # fits, sheets, title block
from . import drawing_symbols as sym  # dimensions and symbols
from . import drawing_views as dvw  # base views
from .drawing_hlr import dashed, lines_for  # projection
from .features import FeatureError, bbox  # solid helpers
from .manufacturing import Sheet  # drawing sheet

LIMITS_DEF = ("The drawing is rebuilt from the solid each time; dimensions and symbols stay attached to model points and circles that are still found within the snap distance, otherwise they are listed as dangling and drawn in red at their last place. "
              "Dimension texts avoid each other and parallel dimension lines are stacked at 7 mm (they do not avoid view linework): drag views and change offsets to tidy a sheet. Not a certified manufacturing drawing.")  # honest note

VIEWSET = dict(dvw.VIEWSET, **{"Back": ((0, 1, 0), (-1, 0, 0)), "Bottom": ((0, 0, -1), (1, 0, 0))})  # name -> (toward viewer, screen x)
GRID = {"first": {"Front": (0, 1), "Left side": (1, 1), "Top": (0, 0)}, "third": {"Top": (0, 1), "Front": (0, 0), "Right side": (1, 0)}}  # primary views' cells (col, row), row 1 above row 0
KINDS = ("standard", "section", "aux", "detail", "iso")  # view kinds


@dataclass
class DrawingDef:  # everything needed to rebuild a drawing
    fmt: str = "A3"
    orientation: str = "landscape"
    projection: str | None = None  # first or third; default from the format
    title: str = ""
    number: str = ""
    scale: float | None = None  # sheet scale (None: largest standard scale that fits)
    views: list = field(default_factory=list)
    dims: list = field(default_factory=list)
    notes: list = field(default_factory=list)  # annotations: notes, welds, surface finish, centre marks and lines, GD&T frames
    revisions: list = field(default_factory=list)
    info: dict = field(default_factory=dict)  # title block fields (drawn, checked, approved, material, finish, weight, tolerances, company)
    auto_dims: bool = True  # overall sizes and hole positions from the model
    zones: bool = True
    hole_table: dict | None = None  # {"view": "Top"} adds tags and a table
    hole_callouts: bool = False  # one "4x Ø3.4 THRU" note per group of equal holes instead of single diameters (plus "CBORE Ø8 x 3 DEEP" or "CSK Ø8 x 90" for counterbores and countersinks, "M3x0.5 THRU" for threads)
    hole_specs: list = field(default_factory=list)  # threads the solid does not carry: [{"thread": "M3", "centre": [x, y, z]}] or [{"thread": "M3", "diameter": 2.5}]
    recognise_threads: bool = False  # call a hole tapped when its diameter equals the coarse metric tap drill (M3 2.5, M4 3.3, M5 4.2, M6 5, M8 6.8, M10 8.5, M12 10.2)
    snap_tol: float = 3.0  # mm: how far a reference may move and still re-attach
    bbox: list | None = None  # model extent at the last build (used to re-attach references)

    def to_dict(self) -> dict:
        return copy.deepcopy(self.__dict__)

    @classmethod
    def from_dict(cls, d: dict) -> "DrawingDef":
        known = {k: copy.deepcopy(v) for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)


def standard_views(projection: str = "first") -> list[dict]:  # the three standard views
    names = ["Front", "Top", "Left side" if projection == "first" else "Right side"]
    return [{"id": n.split()[0].lower(), "kind": "standard", "view": n} for n in names]


def new_definition(fmt: str = "A3", orientation: str = "landscape", **kw) -> DrawingDef:  # a definition with the three standard views
    d = DrawingDef(fmt=fmt, orientation=orientation, **kw)
    d.views = standard_views(d.projection or ("third" if fmt.startswith("ANSI") else "first"))
    return d


def _next_id(items: list, prefix: str) -> str:
    n = 1
    ids = {i.get("id") for i in items}
    while f"{prefix}{n}" in ids:
        n += 1
    return f"{prefix}{n}"


def add_view(d: DrawingDef, spec: dict) -> dict:  # add a view and give it an id
    if spec.get("kind") not in KINDS:
        raise FeatureError(f"View kind must be one of {', '.join(KINDS)}")
    spec = dict(spec)
    spec.setdefault("id", _next_id(d.views, spec["kind"][:3]))
    d.views.append(spec)
    return spec


def add_dimension(d: DrawingDef, spec: dict) -> dict:
    spec = dict(spec)
    spec.setdefault("id", _next_id(d.dims, "d"))
    d.dims.append(spec)
    return spec


def add_note(d: DrawingDef, spec: dict) -> dict:
    spec = dict(spec)
    spec.setdefault("id", _next_id(d.notes, "a"))
    d.notes.append(spec)
    return spec


@dataclass
class BuildResult:
    sheet: Sheet
    defn: DrawingDef  # with re-attached references
    report: dict  # {"dangling": [...], "moved": [...], "ok": n, "warnings": [...]}
    layout: dict  # view id -> {"bbox", "scale", "to3", "from_sheet", "normal", "xdir", "ydir", "kind"}


# ---- view data ------------------------------------------------------------------------------------
def _axes(spec: dict):  # (normal, xdir) of a view spec
    if spec["kind"] == "iso":
        return sec.ISO_NORMAL, sec.ISO_XDIR
    if spec["kind"] == "aux":
        return sec.aux_axes(spec["normal"], spec.get("xdir"))
    if spec["kind"] == "section":
        return dvw.AXES[spec["axis"]]
    return VIEWSET[spec["view"]]


def _section_data(shape, spec: dict, name: str) -> dvw.ViewData:
    style, axis = spec.get("style", "plain"), spec["axis"]
    if style == "plain":
        if spec.get("per_body"):  # compound of bodies: each its own hatch region
            return sec.section_by_bodies(shape, axis, float(spec["at"]), name, spec.get("materials"), spec.get("material"))
        return dvw.section_view(shape, axis, float(spec["at"]), name)
    if style == "offset":
        return sec.offset_section(shape, axis, [float(a) for a in spec["ats"]], [float(b) for b in spec["breaks"]], name)
    if style == "half":
        return sec.half_section(shape, axis, float(spec["at"]), float(spec["mid"]), spec.get("side", "left"), name)
    if style == "aligned":
        return sec.aligned_section(shape, axis, float(spec["at"]), tuple(spec["pivot"]), float(spec["angle"]), float(spec["mid"]), name, spec.get("rot_axis", "z"))
    raise FeatureError("Section style must be plain, offset, half or aligned")


def _volume(shape) -> float:  # volume of a solid or compound, mm3
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from .features import _s
    props = GProp_GProps()
    _s(BRepGProp, "VolumeProperties")(shape, props)
    return props.Mass()


def _draw_hatch(sheet: Sheet, vd, pitch: float, to_uv, material: str | None) -> None:  # hatch of a section view: one pattern per region, in the material's style
    regions = vd.regions or [{"loops": vd.loops, "material": material, "angle": None, "spacing": 1.0}]
    for r in regions:
        for kind, x1, y1, x2, y2 in hatch.primitives(r["loops"], pitch, r.get("material") or material, r.get("angle"), r.get("spacing", 1.0)):
            a, b = to_uv(x1, y1), to_uv(x2, y2)
            if kind == "line":
                sheet.line(*a, *b)
            elif kind == "dash":
                for seg in dashed([a, b]):
                    sheet.line(*seg)
            elif kind == "chain":
                for seg in sym.chain_line(a, b, 6.0, 1.0, 0.6):
                    sheet.line(*seg)
            elif kind == "dot":
                sheet.circle(a[0], a[1], 0.22)


def _make_piece(shape, spec: dict, letter: str) -> dict:  # linework and mapping of one view
    kind = spec["kind"]
    normal, xdir = _axes(spec)
    ydir = sec._cross(normal, xdir)
    label = spec.get("label_text", "")
    if kind == "section":
        vd = _section_data(shape, spec, f"Section {letter}-{letter}")
        label = label or f"SECTION {letter}-{letter}"
    elif kind == "iso":
        vd = sec.iso_view(shape, spec.get("style", "hidden"))
        label = label or f"ISOMETRIC ({spec.get('style', 'hidden')})"
    elif kind == "aux":
        vis, hid = lines_for(shape, normal, xdir)
        vd = dvw.ViewData("Aux", vis, hid)
        label = label or f"VIEW {letter}"
    else:
        vis, hid = lines_for(shape, normal, xdir)
        vd = dvw.ViewData(spec["view"], vis, hid)
        label = label or spec["view"]
        if spec.get("broken_out"):
            bo = spec["broken_out"]
            vd = sec.broken_out(shape, normal, xdir, tuple(bo["region"]), float(bo["depth"]), vd, f"Broken-out {spec['view']}")
    brk = None
    if spec.get("break"):
        b = spec["break"]
        vd, f = sec.break_view(vd, b.get("axis", "u"), float(b["from"]), float(b["to"]), float(b.get("gap", 4.0)))
        brk = (b.get("axis", "u"), float(b["from"]), float(b["to"]), float(b.get("gap", 4.0)), f)
    return {"id": spec["id"], "spec": spec, "vd": vd, "normal": normal, "xdir": xdir, "ydir": ydir, "label": label, "letter": letter, "brk": brk, "kind": kind}


def _uv(piece: dict, p) -> tuple[float, float]:  # model point -> view coordinates (before any break)
    x, y = piece["xdir"], piece["ydir"]
    return (sum(p[i] * x[i] for i in range(3)), sum(p[i] * y[i] for i in range(3)))


def _uv_broken(piece: dict, p) -> tuple[float, float]:  # ... after the break closed the gap
    u, v = _uv(piece, p)
    if piece["brk"]:
        axis, a, b, gap, f = piece["brk"]
        if axis == "u":
            u = f(u) if f(u) is not None else a
        else:
            v = f(v) if f(v) is not None else a
    return u, v


def _unbreak(piece: dict, u: float, v: float) -> tuple[float, float]:  # inverse of the break
    if piece["brk"]:
        axis, a, b, gap, _f = piece["brk"]
        def inv(c):
            return c if c <= a else (c + (b - a) - gap if c >= a + gap else a)
        return (inv(u), v) if axis == "u" else (u, inv(v))
    return u, v


# ---- the build -------------------------------------------------------------------------------------------
def _ref_pts(ref: dict) -> list:
    return [tuple(ref["c"])] if ref["kind"] == "circle" else ([tuple(ref["p"])] if ref["kind"] == "point" else [tuple(ref["p"]), tuple(ref["q"])])


def _fmt_val(v: float, nd: int = 2) -> str:
    return f"{v:.{nd}f}".rstrip("0").rstrip(".") or "0"


def _anchor(ref: dict):  # the 3D point an annotation hangs on
    return refs.ref_point(ref)


def build(project: str, defn: DrawingDef, shape) -> BuildResult:  # rebuild the sheet from the definition and the current solid
    d = DrawingDef.from_dict(defn.to_dict())  # work on a copy, returned with re-attached references
    feat = refs.Features(shape)
    old_box = tuple(d.bbox) if d.bbox else feat.bbox
    report = {"dangling": [], "moved": [], "ok": 0, "warnings": []}
    projection = d.projection or ("third" if d.fmt.startswith("ANSI") else "first")
    if projection not in ("first", "third"):
        raise FeatureError("Projection must be first or third")
    w, h = std.sheet_size(d.fmt, d.orientation)
    sheet = Sheet(d.title or "CAD part", d.number or "MFG-CAD", width=w, height=h)

    def attach(owner: dict, key: str, kind: str) -> bool:  # re-attach one reference of a dimension or annotation
        r, status = refs.resolve(owner[key], feat, old_box, d.snap_tol)
        if status == "dangling":
            owner["dangling"] = True
            report["dangling"].append({"id": owner.get("id", "?"), "type": owner.get("type", kind), "what": key})
            return False
        owner[key] = r
        if status == "moved":
            report["moved"].append(owner.get("id", "?"))
        return True

    def attach_all(owner: dict, kind: str) -> bool:  # all references of an item
        owner.pop("dangling", None)
        ok = True
        if "anchor" in owner and owner["anchor"]:
            ok &= attach(owner, "anchor", kind)
        if "ref" in owner:
            ok &= attach(owner, "ref", kind)
        if "refs" in owner:
            for i in range(len(owner["refs"])):
                tmp = {"id": owner.get("id"), "type": owner.get("type", kind), "r": owner["refs"][i]}
                r, status = refs.resolve(tmp["r"], feat, old_box, d.snap_tol)
                if status == "dangling":
                    owner["dangling"] = True
                    report["dangling"].append({"id": owner.get("id", "?"), "type": owner.get("type", kind), "what": f"refs[{i}]"})
                    ok = False
                else:
                    owner["refs"][i] = r
                    if status == "moved":
                        report["moved"].append(owner.get("id", "?"))
        return ok

    # ---- views -----
    letters = iter(dvw.LETTERS)
    pieces: dict[str, dict] = {}
    order: list[str] = []
    for spec in d.views:
        spec.setdefault("id", _next_id(list(pieces.values()), spec["kind"][:3]))
        letter = spec.get("label") or (next(letters) if spec["kind"] in ("section", "aux", "detail") else "")
        if spec["kind"] == "detail":
            continue  # after the other views
        try:
            p = _make_piece(shape, spec, letter)
        except FeatureError as exc:
            report["warnings"].append(f"View {spec['id']} skipped: {exc}")
            continue
        pieces[spec["id"]] = p
        order.append(spec["id"])
    by_name = {p["spec"].get("view"): p for p in pieces.values() if p["kind"] == "standard"}
    for spec in d.views:  # details cut a circle out of another view
        if spec["kind"] != "detail":
            continue
        src = pieces.get(spec.get("source", "")) or by_name.get(spec.get("source", "Front"))
        if src is None:
            report["warnings"].append(f"Detail {spec['id']} skipped: its source view is not on the sheet")
            continue
        letter = spec.get("label") or next(letters)
        zoom = float(spec.get("zoom", 4.0))
        dd = dvw.detail_view(src["vd"], (float(spec["u"]), float(spec["v"])), float(spec["radius"]), zoom, dvw.HATCH_PITCH, 1.0)
        pieces[spec["id"]] = {"id": spec["id"], "spec": spec, "vd": dd, "normal": src["normal"], "xdir": src["xdir"], "ydir": src["ydir"], "label": f"DETAIL {letter}", "letter": letter,
                              "brk": None, "kind": "detail", "src": src, "centre": (float(spec["u"]), float(spec["v"])), "zoom": zoom, "radius": float(spec["radius"])}
        order.append(spec["id"])

    # ---- free area (frame measured on a scratch sheet) -----
    info = dict(d.info)
    info.setdefault("company", project)
    info.setdefault("title", d.title or "CAD part")
    info.setdefault("number", d.number or "MFG-CAD")
    info.setdefault("size", d.fmt)
    if "mass" not in info and "weight" not in info:  # estimate from the solid's volume and the density of the named material
        try:
            m = hatch.mass_kg(_volume(shape), info.get("material"))
        except Exception:
            m = None
        if m is not None:
            info["mass"] = f"{m:.3g} (calc.)"
    info["rev"] = d.revisions[-1].get("rev", "A") if d.revisions else info.get("rev", "A")
    info.setdefault("sheet", "1 of 1")
    probe = Sheet("p", "p", width=w, height=h)
    ax0, ay0, ax1, ay1 = std.draw_frame(probe, d.fmt, info, projection, dvw.LIMITS_VIEWS + " " + LIMITS_DEF, d.revisions, d.zones)
    holes = refs.mark_threads(refs.find_holes(shape, feat), d.hole_specs, d.recognise_threads)
    table_rows: list[dict] = []
    if d.hole_table:
        vname = d.hole_table.get("view", "Top")
        n, xd = VIEWSET[vname]
        yd = sec._cross(n, xd)
        corners = [(x, y, z) for x in (feat.bbox[0], feat.bbox[3]) for y in (feat.bbox[1], feat.bbox[4]) for z in (feat.bbox[2], feat.bbox[5])]
        umin = min(refs._project(c, xd, yd)[0] for c in corners)
        vmin = min(refs._project(c, xd, yd)[1] for c in corners)
        axis_letter = {"Top": "z", "Bottom": "z", "Front": "y", "Back": "y", "Left side": "x", "Right side": "x"}[vname]
        for k, hole in enumerate([x for x in holes if x["axis"] == axis_letter]):
            u, v = refs._project(hole["centre"], xd, yd)
            table_rows.append({"tag": std.zone_letters(26)[k % 24] + (str(k // 24 + 1) if k >= 24 else ""), "x": u - umin, "y": v - vmin, "diameter": hole["diameter"],
                               "note": ((hole["thread"] + " ") if hole.get("thread") else "") + {"cbore": "CBORE ", "csk": "CSK "}.get(hole.get("style"), "") + ("THRU" if hole["through"] else (f"DEEP {hole['depth']:g}" if hole["depth"] else "")), "uv": (u, v), "view": vname, "hole": hole})
        ay1 -= (len(table_rows) + 1) * 5.0 + 6.0
    pad = 24.0 if d.auto_dims else 14.0
    area_w, area_h = ax1 - ax0 - 16, ay1 - ay0 - 14

    # ---- cells and scale -----
    def piece_size(p: dict, s: float) -> tuple[float, float]:
        e = p["vd"].extent()
        if p["kind"] == "detail":
            return (2 * p["radius"] * p["zoom"] * s, 2 * p["radius"] * p["zoom"] * s)
        return ((e[2] - e[0]) * s, (e[3] - e[1]) * s)
    own = lambda p, s: float(p["spec"].get("scale") or s)
    extras = 0
    for pid in order:
        p = pieces[pid]
        name = p["spec"].get("view") if p["kind"] == "standard" else None
        cell = GRID[projection].get(name) if name else None
        if cell is None:
            cell = (2 + extras // 2, 1 - extras % 2)
            extras += 1
        p["col"], p["row"] = cell
    def layout_sizes(s: float):
        cols, rows = {}, {}
        for pid in order:
            p = pieces[pid]
            ww, hh = piece_size(p, own(p, s))
            cols[p["col"]] = max(cols.get(p["col"], 0.0), ww)
            rows[p["row"]] = max(rows.get(p["row"], 0.0), hh)
        return cols, rows, sum(cols.values()) + pad * (len(cols) - 1), sum(rows.values()) + pad * (len(rows) - 1)
    if d.scale:
        scale = float(d.scale)
    else:
        scale = next((s for s in dvw.SCALES if (lambda c: c[2] <= area_w and c[3] <= area_h)(layout_sizes(s))), dvw.SCALES[-1])
    cols, rows, tw, th = layout_sizes(scale)
    cx_, x = {}, ax0 + 8 + max(0.0, (area_w - tw) / 2)
    for c in sorted(cols):
        cx_[c] = x
        x += cols[c] + pad
    ry, y = {}, ay0 + 4 + max(0.0, (area_h - th) / 2)
    for r in sorted(rows):
        ry[r] = y
        y += rows[r] + pad
    if tw > area_w + 1e-6 or th > area_h + 1e-6:
        report["warnings"].append("The views are larger than the free area of the sheet at this scale; choose a smaller scale or a larger sheet")
    info["scale"] = dvw.scale_text(scale)

    # ---- draw the frame for real -----
    std.draw_frame(sheet, d.fmt, info, projection, dvw.LIMITS_VIEWS + " " + LIMITS_DEF, d.revisions, d.zones)
    sheet.scale = info["scale"]
    lay_out.attach(sheet, (ax0, ay0, ax1, ay1))  # dimension texts avoid each other
    layout: dict = {}
    # ---- draw views -----
    for pid in order:
        p = pieces[pid]
        s = own(p, scale)
        ww, hh = piece_size(p, s)
        if p["spec"].get("pos"):
            ox, oy = p["spec"]["pos"][0] - ww / 2, p["spec"]["pos"][1] - hh / 2
        else:
            ox = cx_[p["col"]] + (cols[p["col"]] - ww) / 2
            oy = ry[p["row"]]
        e = p["vd"].extent()
        if p["kind"] == "detail":
            cu, cv = p["centre"]
            zoom = p["zoom"]
            mid = (ox + ww / 2, oy + hh / 2)
            to_uv = lambda u, v, mid=mid, cu=cu, cv=cv, k=s * zoom: (mid[0] + (u - cu) * k, mid[1] + (v - cv) * k)
            tr = lambda a, mid=mid, k=s: (mid[0] + a[0] * k, mid[1] + a[1] * k)  # detail linework is relative to the centre and already enlarged
            from_sheet = lambda sx, sy, mid=mid, cu=cu, cv=cv, k=s * zoom: (cu + (sx - mid[0]) / k, cv + (sy - mid[1]) / k)
        else:
            to_uv = lambda u, v, ox=ox, oy=oy, e=e, s=s: (ox + (u - e[0]) * s, oy + (v - e[1]) * s)
            tr = lambda a, to_uv=to_uv: to_uv(*a)
            from_sheet = lambda sx, sy, ox=ox, oy=oy, e=e, s=s, p=p: _unbreak(p, e[0] + (sx - ox) / s, e[1] + (sy - oy) / s)
        p["to_uv"], p["tr"] = to_uv, tr
        to3 = lambda P, p=p, to_uv=to_uv: to_uv(*_uv_broken(p, P))
        vd = p["vd"]
        sheet.layer = "SHADE"
        for poly, gray in vd.fills:
            sheet.fill([tr(q) for q in poly], gray)
        sheet.layer = "OUTLINE"
        for poly in vd.visible:
            for a, b in zip(poly, poly[1:]):
                sheet.line(*tr(a), *tr(b))
        sheet.layer = "HIDDEN"
        for poly in vd.hidden:
            for seg in dashed([tr(q) for q in poly]):
                sheet.line(*seg)
        if vd.loops:
            sheet.layer = "HATCH"
            pitch = dvw.HATCH_PITCH / (s if p["kind"] != "detail" else 1.0)
            if p["kind"] == "detail":
                for x1, y1, x2, y2 in vd.hatch:
                    sheet.line(*tr((x1, y1)), *tr((x2, y2)))
            else:
                _draw_hatch(sheet, vd, pitch, to_uv, p["spec"].get("material") or d.info.get("material"))
        if p["kind"] == "detail":
            sheet.layer = "OUTLINE"
            sheet.circle(mid[0], mid[1], p["radius"] * p["zoom"] * s)
        if p["brk"]:  # break lines at both ends of the removed band
            axis, a, b, gap, f = p["brk"]
            sheet.layer = "DIM"
            for c in (a, a + gap):
                if axis == "u":
                    sym.break_line(sheet, to_uv(c, e[1] - 1 / s), to_uv(c, e[3] + 1 / s))
                else:
                    sym.break_line(sheet, to_uv(e[0] - 1 / s, c), to_uv(e[2] + 1 / s, c))
        sheet.layer = "TEXT"
        lab = p["label"] + (f"  SCALE {dvw.scale_text(s * (p['zoom'] if p['kind'] == 'detail' else 1))}" if (p["kind"] == "detail" or p["spec"].get("scale")) else "")
        sheet.text(ox, oy + hh + 3 + (9 if d.auto_dims and p["kind"] == "standard" and p["spec"].get("view") in ("Front", "Top") else 0), lab, 3.5)  # room for dimension lines above
        sheet.layer = "OUTLINE"
        layout[pid] = {"bbox": (ox, oy, ox + ww, oy + hh), "scale": s, "to3": to3, "from_sheet": from_sheet, "normal": p["normal"], "xdir": p["xdir"], "ydir": p["ydir"], "kind": p["kind"], "name": p["spec"].get("view", pid)}
    # detail circles on their source views
    for pid in order:
        p = pieces[pid]
        if p["kind"] != "detail" or p["src"]["id"] not in layout:
            continue
        sp = pieces[p["src"]["id"]]
        cx, cy = sp["to_uv"](*p["centre"])
        sheet.layer = "OUTLINE"
        sheet.circle(cx, cy, p["radius"] * layout[sp["id"]]["scale"])
        sheet.layer = "TEXT"
        sheet.text(cx + p["radius"] * layout[sp["id"]]["scale"] + 1, cy + p["radius"] * layout[sp["id"]]["scale"] + 1, p["letter"], 3.5)
    # cutting planes and view arrows
    for pid in order:
        p = pieces[pid]
        if p["kind"] == "section":
            _draw_cut_line(sheet, p, pieces, layout, feat, by_name)
        elif p["kind"] == "aux":
            _draw_aux_arrow(sheet, p, layout, feat, by_name)

    # ---- dimensions -----
    sheet.layer = "DIM"
    if d.auto_dims:
        _auto_dimensions(sheet, d, shape, feat, holes, pieces, layout, projection, by_name)
    for dim in d.dims:
        dim.setdefault("id", _next_id(d.dims, "d"))
        if not attach_all(dim, "dimension"):
            continue
        view = layout.get(dim.get("view", "front")) or layout.get(next(iter(layout), ""), None)
        if view is None:
            continue
        try:
            _draw_dim(sheet, dim, view)
            report["ok"] += 1
        except (ValueError, KeyError, IndexError) as exc:
            report["warnings"].append(f"Dimension {dim['id']} skipped: {exc}")
    sheet.layer = "OUTLINE"
    # ---- hole callouts, hole table -----
    if d.hole_callouts:
        _hole_callouts(sheet, holes, layout, by_name, feat)
    if table_rows:
        _hole_table(sheet, table_rows, layout, by_name, ax1, ay1 + (len(table_rows) + 1) * 5.0 + 6.0)
    # ---- annotations -----
    for note in d.notes:
        note.setdefault("id", _next_id(d.notes, "a"))
        ok = attach_all(note, note.get("type", "note"))
        view = layout.get(note.get("view", "front")) or next(iter(layout.values()), None)
        if view is None:
            continue
        if not ok:  # dangling: red marker at the last place
            lx, ly = note.get("last_xy", (ax0 + 5, ay1 - 5))
            sheet.layer = "DANGLING"
            sheet.text(lx, ly, f"DANGLING {note.get('type', 'note')} {note['id']}", 3.0)
            sheet.line(lx - 2, ly - 2, lx + 2, ly + 2); sheet.line(lx - 2, ly + 2, lx + 2, ly - 2)
            sheet.layer = "OUTLINE"
            continue
        try:
            pos = _draw_annotation(sheet, note, view, layout)
            if pos is not None:
                note["last_xy"] = [round(pos[0], 3), round(pos[1], 3)]
            report["ok"] += 1
        except (ValueError, KeyError) as exc:
            report["warnings"].append(f"Annotation {note['id']} skipped: {exc}")
        sheet.layer = "OUTLINE"
    d.bbox = [round(v, 6) for v in feat.bbox]
    return BuildResult(sheet, d, report, layout)


# ---- cut lines ----------------------------------------------------------------------------------------------------------
def _draw_cut_line(sheet: Sheet, p: dict, pieces: dict, layout: dict, feat, by_name: dict) -> None:
    spec, axis, letter = p["spec"], p["spec"]["axis"], p["letter"]
    base = by_name.get("Front" if axis == "z" else "Top")
    if base is None or base["id"] not in layout:
        return
    lay = layout[base["id"]]
    box = feat.bbox
    m = 6.0 / lay["scale"]  # overshoot in model mm
    style = spec.get("style", "plain")
    xs, xe, ys, ye = box[0] - m, box[3] + m, box[1] - m, box[4] + m
    if axis == "z":  # Front view: horizontal line at height at
        at = float(spec["at"])
        pts = [(xs, 0.0, at), (xe, 0.0, at)]
    else:
        pts3 = []
        if style in ("plain", "half"):
            at = float(spec["at"])
            pts3 = [(xs, at), (xe, at)] if axis == "y" else [(at, ys), (at, ye)]
        elif style == "offset":
            ats, brks = [float(a) for a in spec["ats"]], [float(b) for b in spec["breaks"]]
            edges = [-1e6] + brks + [1e6]
            strips = [(edges[i], edges[i + 1], ats[i]) for i in range(len(ats))]
            if axis == "y":  # u = -x
                for lo, hi, a in reversed(strips):
                    xa, xb = max(-hi, xs), min(-lo, xe)
                    pts3 += [(xa, a), (xb, a)]
            else:  # u = y
                for lo, hi, a in strips:
                    ya, yb = max(lo, ys), min(hi, ye)
                    pts3 += [(a, ya), (a, yb)]
        elif style == "aligned" and (spec.get("rot_axis", "z") != "z" or len(spec["pivot"]) != 2):  # bend line other than vertical: only the main plane is drawn, the bend is not
            at = float(spec["at"])
            pts3 = [(xs, at), (xe, at)] if axis == "y" else [(at, ys), (at, ye)]
        elif style == "aligned":
            px, py = spec["pivot"]
            at, ang = float(spec["at"]), float(spec["angle"])
            if axis == "y":  # main plane beyond the pivot at +x, inclined part toward -x
                far = (xe, at)
                inc_dir = math.radians(180 + ang)
            else:
                far = (at, ye)
                inc_dir = math.radians(90 + ang)
            length = math.hypot(box[3] - box[0], box[4] - box[1]) / 1.5
            pts3 = [far, (px, py), (px + length * math.cos(inc_dir), py + length * math.sin(inc_dir))]
        pts = [(x, y, 0.0) for x, y in pts3]
    sp = [lay["to3"](q) for q in pts]
    sheet.layer = "SYMBOLS"
    for a, b in zip(sp, sp[1:]):
        sheet.line(*a, *b)
    # arrows point the way we look: against the section's normal, seen in the base view
    n = dvw.AXES[axis][0]
    base_x, base_y = lay["xdir"], lay["ydir"]
    dirn = (-sum(n[i] * base_x[i] for i in range(3)), -sum(n[i] * base_y[i] for i in range(3)))
    for k, (pt, nxt) in enumerate(((sp[0], sp[1]), (sp[-1], sp[-2]))):
        sx, sy = nxt[0] - pt[0], nxt[1] - pt[1]
        ln = math.hypot(sx, sy) or 1.0
        along = (-sx / ln, -sy / ln)  # outward along the line
        perp = (-along[1], along[0])
        if perp[0] * dirn[0] + perp[1] * dirn[1] < 0:
            perp = (-perp[0], -perp[1])
        tip = (pt[0] + perp[0] * 7, pt[1] + perp[1] * 7)
        sheet.line(*pt, *tip)
        sym.arrow(sheet, *tip, perp[0], perp[1], 3.0)
        sheet.layer = "TEXT"
        sheet.text(tip[0] + perp[0] * 3 + along[0] * 1.5 - 1.2, tip[1] + perp[1] * 3 + along[1] * 1.5 - 1.5, letter, 3.5)
        sheet.layer = "SYMBOLS"
    sheet.layer = "OUTLINE"


def _draw_aux_arrow(sheet: Sheet, p: dict, layout: dict, feat, by_name: dict) -> None:  # arrow on the view it is projected from, pointing the way we look
    src = by_name.get(p["spec"].get("from", "Front"))
    if src is None or src["id"] not in layout:
        return
    lay = layout[src["id"]]
    n = p["normal"]
    dx = -sum(n[i] * lay["xdir"][i] for i in range(3))
    dy = -sum(n[i] * lay["ydir"][i] for i in range(3))
    ln = math.hypot(dx, dy)
    if ln < 1e-6:
        return
    dx, dy = dx / ln, dy / ln
    x0, y0, x1, y1 = lay["bbox"]
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    r = max(x1 - x0, y1 - y0) / 2 + 12  # start outside the view, on the far side from the arrow tip
    start = (cx - dx * r, cy - dy * r)
    tip = (start[0] + dx * 9, start[1] + dy * 9)
    sheet.layer = "SYMBOLS"
    sheet.line(*start, *tip)
    sym.arrow(sheet, *tip, dx, dy, 3.0)
    sheet.layer = "TEXT"
    sheet.text(start[0] - 4 * dy - 1.2, start[1] + 4 * dx - 1.5, p["letter"], 3.5)
    sheet.layer = "OUTLINE"


# ---- dimensions ----------------------------------------------------------------------------------------------------------------
def _point_of(ref: dict):
    return refs.ref_point(ref)


def _dim_text(value: float, dim: dict, prefix: str = "") -> tuple:
    nd = int(dim.get("decimals", 2))
    tol = dim.get("tol")
    if dim.get("text"):
        return (dim["text"], "", "")
    return std.tolerance_text(value, tol, prefix, nd)


def _draw_dim(sheet: Sheet, dim: dict, view: dict) -> None:  # draw one dimension in a view
    t = dim["type"]
    to3 = view["to3"]
    xd, yd = view["xdir"], view["ydir"]
    uvm = lambda P: (sum(P[i] * xd[i] for i in range(3)), sum(P[i] * yd[i] for i in range(3)))
    off = float(dim.get("offset", 8.0))
    sheet.layer = "DIM"
    rs = dim["refs"] if "refs" in dim else [dim["ref"]]
    if t == "linear":
        a, b = _point_of(rs[0]), _point_of(rs[1])
        orient = dim.get("orient", "a")
        ua, ub = uvm(a), uvm(b)
        value = abs(ua[0] - ub[0]) if orient == "h" else (abs(ua[1] - ub[1]) if orient == "v" else math.dist(ua, ub))
        sym.dim_linear(sheet, to3(a), to3(b), off, orient, _dim_text(value, dim))
    elif t in ("diameter", "radius"):
        c = rs[0]
        if c["kind"] != "circle":
            raise ValueError("a diameter or radius dimension needs a circle")
        centre, r = tuple(c["c"]), float(c["r"])
        facing = abs(sum(c["axis"][i] * view["normal"][i] for i in range(3))) > 0.999
        sc = view["scale"]
        if facing:
            cs = to3(centre)
            if t == "diameter":
                sym.dim_diameter(sheet, cs, r * sc, float(dim.get("angle", 45)), _dim_text(2 * r, dim, "Ø"))
            else:
                sym.dim_radius(sheet, cs, r * sc, float(dim.get("angle", 45)), _dim_text(r, dim, "R"))
        else:  # seen edge-on: the diameter is a width
            if t == "radius":
                raise ValueError("a radius is dimensioned on the view where the circle is round")
            w = sec._cross(c["axis"], view["normal"])
            n = math.sqrt(sum(v * v for v in w)) or 1.0
            w = tuple(v / n * r for v in w)
            p1 = tuple(centre[i] - w[i] for i in range(3))
            p2 = tuple(centre[i] + w[i] for i in range(3))
            u1, u2 = uvm(p1), uvm(p2)
            orient = "h" if abs(u1[0] - u2[0]) >= abs(u1[1] - u2[1]) else "v"
            sym.dim_linear(sheet, to3(p1), to3(p2), off, orient, _dim_text(2 * r, dim, "Ø"))
    elif t == "angular":
        v, a, b = [_point_of(r) for r in rs[:3]]
        va = tuple(a[i] - v[i] for i in range(3))
        vb = tuple(b[i] - v[i] for i in range(3))
        cosang = sum(x * y for x, y in zip(va, vb)) / (math.sqrt(sum(x * x for x in va)) * math.sqrt(sum(x * x for x in vb)))
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
        sym.dim_angular(sheet, to3(v), to3(a), to3(b), float(dim.get("radius", 15.0)), f"{_fmt_val(ang, int(dim.get('decimals', 1)))}°")
    elif t == "ordinate":
        horizontal = dim.get("dir", "h") == "h"
        pts = [_point_of(r) for r in rs]
        u0 = uvm(pts[0])
        sp = [to3(q) for q in pts]
        k = 0 if horizontal else 1
        items = [(sp[i], _fmt_val(abs(uvm(pts[i])[k] - u0[k]), int(dim.get("decimals", 2)))) for i in range(1, len(pts))]
        line_at = (max(q[1] for q in sp) + off) if horizontal else (max(q[0] for q in sp) + off)
        sym.dim_ordinate(sheet, sp[0], items, horizontal, line_at)
    elif t in ("chain", "baseline"):
        pts = [_point_of(r) for r in rs]
        horizontal = dim.get("dir", "h") == "h"
        k = 0 if horizontal else 1
        pts.sort(key=lambda P: uvm(P)[k])
        sp = [to3(q) for q in pts]
        orient = "h" if horizontal else "v"
        for i in range(len(pts) - 1):
            if t == "chain":
                val = abs(uvm(pts[i + 1])[k] - uvm(pts[i])[k])
                sym.dim_linear(sheet, sp[i], sp[i + 1], off, orient, _dim_text(val, dim))
            else:
                val = abs(uvm(pts[i + 1])[k] - uvm(pts[0])[k])
                sym.dim_linear(sheet, sp[0], sp[i + 1], off + 7.0 * i, orient, _dim_text(val, dim))
    else:
        raise ValueError(f"unknown dimension type '{t}'")


def _auto_dimensions(sheet: Sheet, d: DrawingDef, shape, feat, holes, pieces, layout, projection, by_name) -> None:  # overall sizes and hole positions
    box = feat.bbox
    front, top = by_name.get("Front"), by_name.get("Top")
    if front and front["id"] in layout:
        lay = layout[front["id"]]
        a, b, c = (box[0], box[1], box[2]), (box[3], box[1], box[2]), (box[0], box[1], box[5])
        sym.dim_linear(sheet, lay["to3"](a), lay["to3"](b), -8, "h", _fmt_val(box[3] - box[0]))
        sym.dim_linear(sheet, lay["to3"](a), lay["to3"](c), -8, "v", _fmt_val(box[5] - box[2]))
    if top and top["id"] in layout:
        lay = layout[top["id"]]
        a, c = (box[0], box[1], box[5]), (box[0], box[4], box[5])
        sym.dim_linear(sheet, lay["to3"](a), lay["to3"](c), -8, "v", _fmt_val(box[4] - box[1]))
    count: dict[str, int] = {}
    side_name = "Left side" if projection == "first" else "Right side"
    for hole in holes:
        vname = {"z": "Top", "y": "Front", "x": side_name}[hole["axis"]]
        pc = by_name.get(vname)
        if pc is None or pc["id"] not in layout:
            continue
        lay = layout[pc["id"]]
        cs = lay["to3"](hole["centre"])
        rr = hole["diameter"] / 2 * lay["scale"]
        if not d.hole_callouts:
            sheet.layer = "DIM"
            sym.place_text(sheet, cs[0] + rr + 2.5, cs[1] + 1, "\n".join(sym.hole_callout_lines(dict(hole, count=1, through=hole["through"]))), 3.0, {"slide": (0.0, 1.0), "push": (1.0, 0.0), "attach": (cs[0] + rr, cs[1])})
        sym.centre_mark(sheet, cs[0], cs[1], rr)
        i = count.get(vname, 0)
        count[vname] = i + 1
        if vname in ("Front", "Top") and i < 3:
            e = pc["vd"].extent()
            u, v = refs._project(hole["centre"], pc["xdir"], pc["ydir"])
            left_pt = (lay["bbox"][0], cs[1])
            bot_pt = (cs[0], lay["bbox"][1])
            sym.dim_linear(sheet, (left_pt[0], cs[1]), (cs[0], cs[1]), rr + 6 + 6 * i, "h", _fmt_val(u - e[0]))
            sym.dim_linear(sheet, (cs[0], cs[1]), bot_pt, -(rr + 8 + 6 * i), "v", _fmt_val(v - e[1]))
    sheet.layer = "OUTLINE"


def _hole_callouts(sheet: Sheet, holes: list, layout: dict, by_name: dict, feat) -> None:
    groups = refs.hole_groups(holes)
    side = "Left side" if "Left side" in by_name else "Right side"
    for g in groups:
        vname = {"z": "Top", "y": "Front", "x": side}[g["axis"]]
        pc = by_name.get(vname)
        if pc is None or pc["id"] not in layout:
            continue
        lay = layout[pc["id"]]
        first = next(h for h in holes if h["axis"] == g["axis"] and abs(h["diameter"] - g["diameter"]) < 1e-6 and h.get("style", "plain") == g["style"] and h.get("thread") == g["thread"])
        cs = lay["to3"](first["centre"])
        rr = g["diameter"] / 2 * lay["scale"]
        x0, y0, x1, y1 = lay["bbox"]
        text = "\n".join(sym.hole_callout_lines(g))
        tx, ty = x1 + 6, cs[1] + 10
        sheet.layer = "DIM"
        a = math.atan2(ty - cs[1], tx - cs[0])
        tip = (cs[0] + rr * math.cos(a), cs[1] + rr * math.sin(a))
        sheet.line(*tip, tx, ty)
        sym.arrow(sheet, *tip, -math.cos(a), -math.sin(a), 3.0)
        sym.place_text(sheet, tx + 1, ty - 1, text, 3.0, {"slide": (0.0, -1.0), "push": (1.0, 0.0), "attach": (tx, ty)})
    sheet.layer = "OUTLINE"


def _hole_table(sheet: Sheet, rows: list, layout: dict, by_name: dict, ax1: float, top: float) -> None:
    vname = rows[0]["view"]
    pc = by_name.get(vname)
    if pc is not None and pc["id"] in layout:  # tags beside the holes
        lay = layout[pc["id"]]
        for r in rows:
            cs = lay["to3"](r["hole"]["centre"])
            sheet.layer = "TEXT"
            sheet.text(cs[0] + r["diameter"] / 2 * lay["scale"] + 1.5, cs[1] + r["diameter"] / 2 * lay["scale"] + 1.5, r["tag"], 3.0)
    sym.hole_table(sheet, ax1 - 92.0, top, rows)


# ---- annotations ---------------------------------------------------------------------------------------------------------------------
def _draw_annotation(sheet: Sheet, a: dict, view: dict, layout: dict):  # draw one annotation; returns the sheet point it is drawn at
    t = a.get("type", "note")
    to3 = view["to3"]
    anchor = to3(refs.ref_point(a["anchor"])) if a.get("anchor") else None
    off = a.get("offset", [12.0, 12.0])
    if anchor is not None:
        pos = (anchor[0] + off[0], anchor[1] + off[1])
    else:
        pos = tuple(a.get("pos", (30.0, 30.0)))
    if t == "note":
        sym.note(sheet, pos[0], pos[1], a["text"], float(a.get("size", 3.5)), anchor)
    elif t == "weld":
        if anchor is None:
            raise ValueError("a weld symbol needs an anchor on the joint")
        sym.weld_symbol(sheet, pos[0], pos[1], anchor, a["spec"])
    elif t == "finish":
        sym.surface_finish(sheet, pos[0], pos[1], str(a.get("ra", "")), a.get("kind", "any"), 3.5, a.get("lay", ""), anchor)
    elif t == "centre_mark":
        c = a["ref"]
        cs = to3(tuple(c["c"]))
        sym.centre_mark(sheet, cs[0], cs[1], float(c["r"]) * view["scale"], style=a.get("style", "lines"))
        pos = cs
    elif t == "centre_line":
        p, q = [to3(refs.ref_point(r)) for r in a["refs"]]
        sym.centre_line(sheet, p, q)
        pos = p
    elif t == "gdt":
        gdt.feature_control_frame(sheet, pos[0], pos[1], **a["frame"])
        if anchor is not None:
            gdt.leader(sheet, pos[0], pos[1], *anchor)
    else:
        raise ValueError(f"unknown annotation type '{t}'")
    return pos


def pick_reference(result: BuildResult, shape, view_id: str, sx: float, sy: float, want: str = "point", tol_mm: float = 3.0) -> dict | None:  # reference under a clicked sheet point in a view, or None
    lay = result.layout.get(view_id)
    if lay is None:
        return None
    feat = refs.Features(shape)
    u, v = lay["from_sheet"](sx, sy)
    return refs.pick(feat, (u, v), lay["xdir"], lay["ydir"], tol_mm / lay["scale"], want)


def move_view(defn: DrawingDef, result: BuildResult, view_id: str, dx: float, dy: float) -> None:  # drag a view by (dx, dy) sheet mm: stores its new centre
    for spec in defn.views:
        if spec["id"] == view_id:
            x0, y0, x1, y1 = result.layout[view_id]["bbox"]
            spec["pos"] = [round((x0 + x1) / 2 + dx, 3), round((y0 + y1) / 2 + dy, 3)]
            return
    raise KeyError(view_id)


def view_at(result: BuildResult, x: float, y: float) -> str | None:  # id of the view whose box holds a sheet point (the smallest wins)
    hits = [(((b[2] - b[0]) * (b[3] - b[1])), vid) for vid, l in result.layout.items() for b in [l["bbox"]] if b[0] <= x <= b[2] and b[1] <= y <= b[3]]
    return min(hits)[1] if hits else None
