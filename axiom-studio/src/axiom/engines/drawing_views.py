"""Drawing views built from an exact OpenCASCADE solid: section views with hatched cut faces, circular detail views at a larger scale, automatic dimensions from the model (overall sizes, hole diameters and positions), GD&T frames and ISO / ANSI sheet formats. Hidden-line projection comes from drawing_hlr."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry
from dataclasses import dataclass, field  # records

from . import drawing_gdt as gdt  # feature control frames
from .drawing_hlr import _polyline, dashed, hole_circles, lines_for  # projection helpers
from .features import FeatureError, _edges, bbox, section  # solid helpers
from .manufacturing import Sheet  # drawing sheet

LIMITS_VIEWS = ("Hidden-line projection of the exact solid. Dimensions: overall sizes, hole diameters and hole positions from the model; no tolerances or threads. "  # part 1
                "Section hatch is a plain 45 degree pattern (not material specific). GD&T frames are annotations only. Not a certified manufacturing drawing.")  # part 2

# sheet sizes in mm, landscape (width, height); ISO A3 and the ANSI / ASME Y14.1 sizes
FORMATS = {"A3": (420.0, 297.0), "ANSI A": (279.4, 215.9), "ANSI B": (431.8, 279.4), "ANSI C": (558.8, 431.8), "ANSI D": (863.6, 558.8)}  # mm
HATCH_PITCH = 2.5  # hatch line spacing on the sheet, mm
AXES = {"z": ((0, 0, 1), (1, 0, 0)), "y": ((0, 1, 0), (-1, 0, 0)), "x": ((1, 0, 0), (0, 1, 0))}  # section axis -> (direction toward the viewer, screen x)
VIEWSET = {"Front": ((0, -1, 0), (1, 0, 0)), "Top": ((0, 0, 1), (1, 0, 0)), "Left side": ((-1, 0, 0), (0, -1, 0)), "Right side": ((1, 0, 0), (0, 1, 0))}  # name -> (toward viewer, screen x)
BASE_OF_SECTION = {"z": "Front", "y": "Top", "x": "Front"}  # view in which the cutting plane is seen edge-on
SCALES = (10, 5, 2, 1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01)  # standard scales tried from large to small
LETTERS = "ABCDEFGHJKLMNPRSTUVWXYZ"  # section and detail letters (I, O and Q are skipped)


def _cross(a, b):  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # vector


def scale_text(s: float) -> str:  # "2:1" or "1:5"
    return f"{s:g}:1" if s >= 1 else f"1:{round(1 / s):d}"  # ratio


@dataclass  # plain record
class ViewData:  # linework of one view in model millimetres (screen u right, v up)
    name: str  # label
    visible: list = field(default_factory=list)  # polylines
    hidden: list = field(default_factory=list)  # polylines (dashed on the sheet)
    loops: list = field(default_factory=list)  # outline polylines of cut faces (section views)
    hatch: list = field(default_factory=list)  # hatch segments (u1, v1, u2, v2)
    face_area: float = 0.0  # area of the cut face, mm^2 (section views)

    def extent(self) -> tuple[float, float, float, float]:  # umin, vmin, umax, vmax
        pts = [p for poly in self.visible + self.hidden + self.loops for p in poly]  # all points
        if not pts:  # empty view
            return (0.0, 0.0, 1.0, 1.0)  # dummy box
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))  # box


# ---- hatching -----------------------------------------------------------------------
def hatch_segments(loops: list, pitch: float) -> list[tuple[float, float, float, float]]:  # 45 degree hatch lines (even-odd fill) inside closed outlines
    segs = [(p, q) for poly in loops for p, q in zip(poly, poly[1:])]  # all outline segments
    if not segs:  # nothing
        return []  # no hatch
    r2 = math.sqrt(2)  # rotation factor
    to_ts = lambda p: ((p[1] - p[0]) / r2, (p[0] + p[1]) / r2)  # (t across the hatch lines, s along them)
    ts = [(to_ts(p), to_ts(q)) for p, q in segs]  # rotated segments
    tmin = min(min(a[0], b[0]) for a, b in ts)  # t range
    tmax = max(max(a[0], b[0]) for a, b in ts)  # t range
    out = []  # hatch lines
    k = math.floor(tmin / pitch)  # first line index
    t = (k + 0.5) * pitch  # first level (half pitch off the grid so lines never run exactly along an edge)
    while t < tmax:  # each level
        crossings = []  # s positions where the level meets the outline
        for (t1, s1), (t2, s2) in ts:  # each segment
            lo, hi = (t1, t2) if t1 <= t2 else (t2, t1)  # t extent
            if hi - lo < 1e-12 or not lo <= t < hi:  # parallel or not crossed (half-open to count vertices once)
                continue  # skip
            crossings.append(s1 + (s2 - s1) * (t - t1) / (t2 - t1))  # crossing
        crossings.sort()  # along the line
        for a, b in zip(crossings[0::2], crossings[1::2]):  # inside pairs
            out.append(((a - t) / r2, (a + t) / r2, (b - t) / r2, (b + t) / r2))  # back to (u, v): u = (s - t)/r2, v = (s + t)/r2
        t += pitch  # next level
    return out  # lines


def hatch_area(hatch: list, pitch: float) -> float:  # area covered by hatch lines: total length x pitch
    return sum(math.hypot(x2 - x1, y2 - y1) for x1, y1, x2, y2 in hatch) * pitch  # mm^2


# ---- section ------------------------------------------------------------------------
def _cut_face(shape, axis: str, at: float):  # the planar faces where the plane axis = at meets the solid
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # intersection
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # plane patch
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # geometry
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    big = 2 * max(x1 - x0, y1 - y0, z1 - z0, 1.0) + 10  # larger than the part
    normal = AXES[axis][0]  # plane normal
    origin = [0.0, 0.0, 0.0]  # a point on the plane
    origin["xyz".index(axis)] = at  # set the coordinate
    patch = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*origin), gp_Dir(*normal)), -big, big, -big, big).Face()  # big plane patch
    common = BRepAlgoAPI_Common(patch, shape)  # keep what is inside the solid
    common.Build()  # run
    return common.Shape()  # faces


def _project3(p, xdir, ydir) -> tuple[float, float]:  # 3D point -> screen (u, v)
    return (p.X() * xdir[0] + p.Y() * xdir[1] + p.Z() * xdir[2], p.X() * ydir[0] + p.Y() * ydir[1] + p.Z() * ydir[2])  # dot products


def section_view(shape, axis: str, at: float, name: str = "") -> ViewData:  # section: cut at axis = at, keep the lower side, look from the upper side
    if axis not in AXES:  # bad
        raise FeatureError("Section plane must be x, y or z")  # clear error
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curves
    from OCP.BRepGProp import BRepGProp  # area
    from OCP.GCPnts import GCPnts_TangentialDeflection  # discretiser
    from OCP.GProp import GProp_GProps  # container
    normal, xdir = AXES[axis]  # sight
    ydir = _cross(normal, xdir)  # screen y
    cut = section(shape, axis, at, "below")  # remaining half (also validates the plane)
    visible, _hidden = lines_for(cut, normal, xdir)  # outline of what is seen (hidden lines are not shown in sections)
    face = _cut_face(shape, axis, at)  # the cut face(s)
    loops = []  # outline polylines of the cut face
    for e in _edges(face):  # each edge
        curve = BRepAdaptor_Curve(e)  # curve
        pts = GCPnts_TangentialDeflection(curve, 0.2, 0.02)  # points
        loops.append([_project3(pts.Value(i), xdir, ydir) for i in range(1, pts.NbPoints() + 1)])  # projected
    props = GProp_GProps()  # container
    BRepGProp.SurfaceProperties_s(face, props)  # area of the cut face
    return ViewData(name or f"Section {axis}={at:g}", visible, [], loops, [], props.Mass())  # data


# ---- detail -------------------------------------------------------------------------
def clip_segment(p, q, c, r):  # part of segment p-q inside the circle (centre c, radius r) or None
    dx, dy = q[0] - p[0], q[1] - p[1]  # direction
    fx, fy = p[0] - c[0], p[1] - c[1]  # from centre
    a = dx * dx + dy * dy  # quadratic
    if a < 1e-18:  # a point
        return (p, q) if fx * fx + fy * fy <= r * r else None  # inside or not
    b = 2 * (fx * dx + fy * dy)  # quadratic
    disc = b * b - 4 * a * (fx * fx + fy * fy - r * r)  # discriminant
    if disc <= 0:  # misses (or touches)
        return None  # nothing
    root = math.sqrt(disc)  # root
    t0, t1 = max(0.0, (-b - root) / (2 * a)), min(1.0, (-b + root) / (2 * a))  # parameters inside the circle
    if t1 <= t0:  # outside the segment
        return None  # nothing
    return ((p[0] + dx * t0, p[1] + dy * t0), (p[0] + dx * t1, p[1] + dy * t1))  # clipped piece


def clip_polyline(poly: list, c, r) -> list[list]:  # runs of the polyline that lie inside the circle
    runs, cur = [], []  # results and current run
    for p, q in zip(poly, poly[1:]):  # each segment
        piece = clip_segment(p, q, c, r)  # inside part
        if piece is None:  # outside
            if len(cur) > 1:  # close the run
                runs.append(cur)
            cur = []  # restart
            continue  # next
        if cur and math.hypot(cur[-1][0] - piece[0][0], cur[-1][1] - piece[0][1]) < 1e-9:  # continues
            cur.append(piece[1])  # extend
        else:  # new run
            if len(cur) > 1:  # keep the old one
                runs.append(cur)
            cur = [piece[0], piece[1]]  # start
    if len(cur) > 1:  # last run
        runs.append(cur)
    return runs  # runs


def detail_view(source: ViewData, centre: tuple[float, float], radius: float, zoom: float, pitch: float = HATCH_PITCH, sheet_scale: float = 1.0, name: str = "") -> ViewData:  # circle (centre, radius in the source's mm) cut out and enlarged `zoom` times; coordinates are relative to the centre and already multiplied by zoom
    if radius <= 0 or zoom <= 0:  # nonsense
        raise FeatureError("A detail view needs a positive radius and zoom")  # clear error
    cx, cy = centre  # circle centre
    move = lambda poly: [((x - cx) * zoom, (y - cy) * zoom) for x, y in poly]  # centre and enlarge
    out = ViewData(name or f"Detail of {source.name}")  # result
    out.visible = [move(run) for poly in source.visible for run in clip_polyline(poly, centre, radius)]  # visible lines
    out.hidden = [move(run) for poly in source.hidden for run in clip_polyline(poly, centre, radius)]  # hidden lines
    if source.loops:  # cut face: hatch again at the sheet pitch, then clip
        hatch = hatch_segments(source.loops, pitch / (sheet_scale * zoom))  # hatch in source mm with the pitch the enlarged view needs
        for x1, y1, x2, y2 in hatch:  # each line
            piece = clip_segment((x1, y1), (x2, y2), centre, radius)  # inside part
            if piece:  # kept
                (a, b), (c, d) = piece  # ends
                out.hatch.append(((a - cx) * zoom, (b - cy) * zoom, (c - cx) * zoom, (d - cy) * zoom))  # moved
        out.loops = [move(run) for poly in source.loops for run in clip_polyline(poly, centre, radius)]  # cut outline
    return out  # data


# ---- automatic dimensions -----------------------------------------------------------
def model_dimensions(shape) -> dict:  # the 'model items' pass: overall sizes and hole diameters / positions (mm)
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # extent
    bounds = {"Front": (x0, z0), "Top": (x0, y0), "Left side": (-y1, z0)}  # lower-left of each view in view coordinates
    holes = []  # circular edges
    for view, hx, hy, dia in hole_circles(shape):  # each circle found
        bu, bv = bounds[view]  # view corner
        holes.append({"view": view, "u": hx, "v": hy, "diameter": dia, "from_left": hx - bu, "from_bottom": hy - bv})  # one item
    holes.sort(key=lambda h: (h["view"], h["u"], h["v"]))  # stable order
    return {"width": x1 - x0, "depth": y1 - y0, "height": z1 - z0, "holes": holes}  # items


# ---- sheet formats ------------------------------------------------------------------
def new_sheet(title: str, number: str, fmt: str = "A3") -> Sheet:  # an empty sheet of the chosen format
    if fmt not in FORMATS:  # unknown
        raise FeatureError(f"Sheet format must be one of {', '.join(FORMATS)}")  # clear error
    w, h = FORMATS[fmt]  # size
    return Sheet(title, number, width=w, height=h)  # sheet


def frame(sheet: Sheet, project: str, fmt: str, limits: str = LIMITS_VIEWS, projection: str = "first") -> float:  # border and title block for ISO A3 or ANSI sizes; returns the lowest y free for views
    m = 10.0 if fmt == "A3" else 12.7  # border margin (ISO 10 mm, ANSI 0.5 in)
    bw = 140.0 if sheet.width < 300 else 180.0  # title block width
    x0, y0 = sheet.width - m - bw, m  # block corner
    sheet.rect(m, m, sheet.width - 2 * m, sheet.height - 2 * m)  # border
    sheet.rect(x0, y0, bw, 36)  # block outline
    for y in (y0 + 9, y0 + 18, y0 + 27):  # row lines
        sheet.line(x0, y, x0 + bw, y)
    col = x0 + bw * 0.6  # column line
    sheet.line(col, y0, col, y0 + 27)
    sheet.text(x0 + 2, y0 + 29, f"Project: {project}", 3.5)
    sheet.text(x0 + 2, y0 + 20, f"Title: {sheet.title}", 3.5)
    sheet.text(x0 + 2, y0 + 11, f"Drawing no: {sheet.number}", 3.5)
    sheet.text(col + 2, y0 + 20, f"Scale {sheet.scale}", 3.5)
    sheet.text(col + 2, y0 + 11, f"Rev {sheet.revision}   {fmt}", 3.5)
    sheet.text(x0 + 2, y0 + 2, f"mm. {projection.capitalize()}-angle projection. Not certified.", 2.5)
    chars = max(30, int((x0 - m - 8) / 1.4))  # characters that fit left of the block
    rows, cur = [], ""  # wrapped text
    for w in ("Limits: " + limits).split():  # each word
        if len(cur) + len(w) > chars:  # full
            rows.append(cur)
            cur = ""
        cur = (cur + " " + w).strip()
    rows.append(cur)
    for i, row in enumerate(rows):  # top down
        sheet.text(m + 5, y0 + 4 + 4 * (len(rows) - 1 - i), row, 2.5)
    return max(y0 + 42, y0 + 8 + 4 * len(rows))  # free space starts above the block and the limits text


# ---- composed drawing ---------------------------------------------------------------
def _dim(sheet: Sheet, p1, p2, pos: float, horizontal: bool, label: str) -> None:  # linear dimension between two points: dimension line at y = pos (horizontal) or x = pos (vertical)
    if horizontal:  # measures x
        sign = 1 if pos >= p1[1] else -1  # which side
        sheet.line(p1[0], p1[1], p1[0], pos + 2 * sign); sheet.line(p2[0], p2[1], p2[0], pos + 2 * sign)  # extension lines
        sheet.line(p1[0], pos, p2[0], pos)  # dimension line
        lo, hi = sorted((p1[0], p2[0]))  # ends
        for xa, d in ((lo, 1), (hi, -1)):  # arrow heads
            sheet.line(xa, pos, xa + 3 * d, pos + 1); sheet.line(xa, pos, xa + 3 * d, pos - 1)
        sheet.text((lo + hi) / 2 - len(label) * 0.9, pos + 1, label, 3.0)  # value
    else:  # measures y
        sign = 1 if pos >= p1[0] else -1  # which side
        sheet.line(p1[0], p1[1], pos + 2 * sign, p1[1]); sheet.line(p2[0], p2[1], pos + 2 * sign, p2[1])  # extension lines
        sheet.line(pos, p1[1], pos, p2[1])  # dimension line
        lo, hi = sorted((p1[1], p2[1]))  # ends
        for ya, d in ((lo, 1), (hi, -1)):  # arrow heads
            sheet.line(pos, ya, pos + 1, ya + 3 * d); sheet.line(pos, ya, pos - 1, ya + 3 * d)
        sheet.text(pos - 1.5 - len(label) * 1.7, (lo + hi) / 2, label, 3.0)  # value left of the line


def _cell_layout(pieces: dict, scale: float, gap: float):  # sizes of grid columns and rows at this scale
    cols, rows = {}, {}  # max width per column, max height per row
    for p in pieces.values():  # each piece
        w, h = p["size"](scale)  # sheet size
        cols[p["col"]] = max(cols.get(p["col"], 0.0), w)
        rows[p["row"]] = max(rows.get(p["row"], 0.0), h)
    total_w = sum(cols.values()) + gap * (len(cols) - 1)  # whole width
    total_h = sum(rows.values()) + gap * (len(rows) - 1)  # whole height
    return cols, rows, total_w, total_h  # sizes


def free_spot(sheet: Sheet, occupied: list, preferred: tuple[float, float], w: float, h: float, margin: float, bottom: float) -> tuple[float, float]:  # lower-left corner for a block w x h mm that touches no occupied rectangle; the preferred spot when it is free or when nothing is
    def free(x: float, y: float) -> bool:  # no overlap with any rectangle
        return all(x + w <= rx or rx + rw <= x or y + h <= ry or ry + rh <= y for rx, ry, rw, rh in occupied)  # separated on one axis
    px, py = preferred  # first choice
    if free(px, py):  # fine as it is
        return preferred
    y = bottom + 2.0  # scan rows from just above the title area
    while y + h <= sheet.height - margin - 2:  # inside the border
        x = sheet.width - margin - w - 2  # from the right edge to the left
        while x >= margin + 2:
            if free(x, y):  # found
                return x, y
            x -= 4.0
        y += 4.0
    return preferred  # crowded sheet: keep the old place


def build_drawing(project: str, name: str, shape, number: str = "", fmt: str = "A3", projection: str | None = None, sections: list | None = None,
                  details: list | None = None, frames: list | None = None, datums: list | None = None, dims: bool = True) -> Sheet:  # a sheet with the standard views, optional sections, details, dimensions and GD&T
    projection = projection or ("first" if fmt == "A3" else "third")  # ISO sheets first-angle, ANSI third-angle by default
    if projection not in ("first", "third"):  # bad
        raise FeatureError("Projection must be first or third")  # clear error
    sheet = new_sheet(name, number or f"MFG-{name.upper()}", fmt)  # empty sheet
    bottom = frame(sheet, project, fmt, LIMITS_VIEWS, projection)  # border; sheet.scale set later, so redraw text below
    names = ["Front", "Top", "Left side" if projection == "first" else "Right side"]  # primary views
    datas = {}  # name -> ViewData
    for n in names:  # project each
        vis, hid = lines_for(shape, *VIEWSET[n])  # linework
        datas[n] = ViewData(n, vis, hid)
    pieces = {}  # name -> placement info
    grid = {"first": {"Front": (0, 1), "Left side": (1, 1), "Top": (0, 0)}, "third": {"Top": (0, 1), "Front": (0, 0), "Right side": (1, 0)}}[projection]  # (col, row) with row 1 on top
    for n in names:  # primary pieces
        ext = datas[n].extent()  # extent
        pieces[n] = {"col": grid[n][0], "row": grid[n][1], "ext": ext, "data": datas[n], "size": (lambda s, e=ext: ((e[2] - e[0]) * s, (e[3] - e[1]) * s)), "label": n, "kind": "view"}
    letters = iter(LETTERS)  # labels
    extras = []  # section and detail pieces in order
    for spec in sections or []:  # sections
        letter = spec.get("label") or next(letters)  # letter
        vd = section_view(shape, spec["axis"], float(spec["at"]), f"Section {letter}-{letter}")  # data
        extras.append(("section", letter, spec, vd))
    for spec in details or []:  # details
        letter = spec.get("label") or next(letters)  # letter
        extras.append(("detail", letter, spec, None))
    for i, (kind, letter, spec, vd) in enumerate(extras):  # place extras in columns 2.. alternating rows
        col, row = 2 + i // 2, 1 - i % 2  # cell
        key = f"{kind}:{letter}"
        if kind == "section":  # a cut
            ext = vd.extent()
            pieces[key] = {"col": col, "row": row, "ext": ext, "data": vd, "size": (lambda s, e=ext: ((e[2] - e[0]) * s, (e[3] - e[1]) * s)), "label": f"SECTION {letter}-{letter}", "kind": "section", "spec": spec, "letter": letter}
        else:  # a circle cut out of another view
            r, z = float(spec["radius"]), float(spec.get("zoom", 4.0))
            pieces[key] = {"col": col, "row": row, "ext": (-r * z, -r * z, r * z, r * z), "data": None, "size": (lambda s, r=r, z=z: (2 * r * z * s, 2 * r * z * s)), "label": "", "kind": "detail", "spec": spec, "letter": letter}
    margin = 10.0 if fmt == "A3" else 12.7  # border margin
    pad = 24.0 if dims else 14.0  # gap between cells (room for dimensions and labels)
    area_w, area_h = sheet.width - 2 * margin - 20, sheet.height - margin - 10 - bottom - 16  # space for views (label room at the top)
    scale = next((s for s in SCALES if (lambda c: c[2] <= area_w and c[3] <= area_h)(_cell_layout(pieces, s, pad))), SCALES[-1])  # largest standard scale that fits
    sheet.scale = scale_text(scale)  # stated scale
    cols, rows, total_w, total_h = _cell_layout(pieces, scale, pad)  # final sizes
    left = margin + 10 + (area_w - total_w) / 2  # centre the group
    col_x, x = {}, left  # column origins
    for c in sorted(cols):  # left to right
        col_x[c] = x
        x += cols[c] + pad
    row_y, y = {}, bottom + 4 + (area_h - total_h) / 2  # row origins, bottom row first
    for r in sorted(rows):  # bottom to top
        row_y[r] = y
        y += rows[r] + pad
    where = {}  # name -> (ox, oy, umin, vmin, s_view) for leaders and detail circles
    occupied = []  # rectangles (x, y, w, h) taken by views, sections and details, with room for labels and dimensions
    for n, p in pieces.items():  # draw views and sections first
        if p["kind"] == "detail":  # later
            continue
        e, vd = p["ext"], p["data"]  # extent and data
        ox, oy = col_x[p["col"]], row_y[p["row"]]  # cell corner
        w, h = p["size"](scale)  # view size
        ox += (cols[p["col"]] - w) / 2  # centre within the column
        to = lambda u, v, ox=ox, oy=oy, e=e: (ox + (u - e[0]) * scale, oy + (v - e[1]) * scale)  # model -> sheet
        where[n] = (ox, oy, e[0], e[1], scale, to)
        occupied.append((ox - 16, oy - 16, w + 32, h + 22))  # view, dimensions, label
        for poly in vd.visible:  # solid lines
            for a, b in zip(poly, poly[1:]):
                sheet.line(*to(*a), *to(*b))
        for poly in vd.hidden:  # dashes
            for seg in dashed([to(*pt) for pt in poly]):
                sheet.line(*seg)
        if p["kind"] == "section":  # hatch the cut face
            for x1, y1, x2, y2 in hatch_segments(vd.loops, HATCH_PITCH / scale):
                sheet.line(*to(x1, y1), *to(x2, y2))
        sheet.text(ox, oy + h + 3, p["label"], 3.5)  # label above the view
    for n, p in pieces.items():  # details need their source drawn
        if p["kind"] != "detail":
            continue
        spec, letter = p["spec"], p["letter"]  # request
        src_name = spec.get("view", "Front")  # source view
        if src_name not in where:  # unknown
            raise FeatureError(f"Detail source view '{src_name}' is not on this sheet")  # clear error
        src = pieces[src_name]["data"]  # its linework
        centre, r, z = (float(spec["u"]), float(spec["v"])), float(spec["radius"]), float(spec.get("zoom", 4.0))  # circle and enlargement
        dv = detail_view(src, centre, r, z, HATCH_PITCH, scale)  # cut out
        w, h = p["size"](scale)  # size
        ox = col_x[p["col"]] + (cols[p["col"]] - w) / 2  # centred in the column
        oy = row_y[p["row"]]  # row
        mid = (ox + w / 2, oy + h / 2)  # centre of the detail on the sheet
        k = scale  # sheet mm per detail mm (the zoom is already in dv)
        occupied.append((ox - 4, oy - 4, w + 8, h + 14))  # detail circle and label
        for poly in dv.visible:  # solid
            for a, b in zip(poly, poly[1:]):
                sheet.line(mid[0] + a[0] * k, mid[1] + a[1] * k, mid[0] + b[0] * k, mid[1] + b[1] * k)
        for poly in dv.hidden:  # dashed
            for seg in dashed([(mid[0] + q[0] * k, mid[1] + q[1] * k) for q in poly]):
                sheet.line(*seg)
        for x1, y1, x2, y2 in dv.hatch:  # hatch
            sheet.line(mid[0] + x1 * k, mid[1] + y1 * k, mid[0] + x2 * k, mid[1] + y2 * k)
        sheet.circle(mid[0], mid[1], r * z * k)  # boundary of the detail
        sheet.text(ox, oy + h + 3, f"DETAIL {letter}  SCALE {scale_text(scale * z)}", 3.5)  # label
        ox0, oy0, _u, _v, _s, to = where[src_name]  # circle on the source view
        cxs, cys = to(*centre)  # centre on the sheet
        sheet.circle(cxs, cys, r * scale)  # circle
        sheet.text(cxs + r * scale + 1, cys + r * scale + 1, letter, 3.5)  # letter
    for n, p in pieces.items():  # section lines on their base views
        if p["kind"] != "section":
            continue
        axis, at, letter = p["spec"]["axis"], float(p["spec"]["at"]), p["letter"]  # request
        base = BASE_OF_SECTION[axis]  # where the plane is edge-on
        if base not in where:  # not on this sheet
            continue
        _ox, _oy, _u, _v, _s, to = where[base]  # transform
        e = pieces[base]["ext"]  # extent in model mm
        if axis == "x":  # vertical line at u = at (Front view)
            a, b = to(at, e[1] - 6 / scale), to(at, e[3] + 6 / scale)
            dirn = (-1, 0)  # looking from +x: arrows point toward -u
        else:  # horizontal line at v = at
            a, b = to(e[0] - 6 / scale, at), to(e[2] + 6 / scale, at)
            dirn = (0, -1)  # looking from above/front: arrows point toward -v
        sheet.line(*a, *b)  # cutting plane
        for pt, off in ((a, (-dirn[1], dirn[0])), (b, (dirn[1], -dirn[0]))):  # each end, label pushed outward along the line
            tip = (pt[0] + dirn[0] * 7, pt[1] + dirn[1] * 7)  # arrow tip
            sheet.line(*pt, *tip)  # stem
            for s2 in (1, -1):  # arrow head
                sheet.line(*tip, tip[0] - dirn[0] * 3 + s2 * (-dirn[1]) * 1.2, tip[1] - dirn[1] * 3 + s2 * dirn[0] * 1.2)
            sheet.text(tip[0] + off[0] * 4 - 1, tip[1] + off[1] * 4 - 1.5, letter, 3.5)  # letter
    if dims:  # overall sizes and holes on the primary views
        info = model_dimensions(shape)  # items
        f_ox, f_oy, f_u, f_v, _s, f_to = where["Front"]  # front view transform
        fe = pieces["Front"]["ext"]  # extent
        _dim(sheet, f_to(fe[0], fe[1]), f_to(fe[2], fe[1]), f_to(0, fe[1])[1] - 8, True, f"{info['width']:g}")  # width
        _dim(sheet, f_to(fe[0], fe[1]), f_to(fe[0], fe[3]), f_to(fe[0], 0)[0] - 8, False, f"{info['height']:g}")  # height
        te = pieces["Top"]["ext"]  # top view
        t_to = where["Top"][5]
        _dim(sheet, t_to(te[0], te[1]), t_to(te[0], te[3]), t_to(te[0], 0)[0] - 8, False, f"{info['depth']:g}")  # depth
        count = {}  # holes dimensioned per view
        for hole in info["holes"]:  # each hole
            view = hole["view"]  # which view
            vname = "Right side" if view == "Left side" and projection == "third" else view  # name on this sheet
            if vname not in where:  # not drawn
                continue
            to = where[vname][5]  # transform
            u, v = hole["u"], hole["v"]  # centre in view coordinates (Left side u is -y; Right side u is +y)
            if vname == "Right side":  # mirrored
                u = -u
            cx, cy = to(u, v)  # centre on the sheet
            rr = hole["diameter"] / 2 * scale  # radius on the sheet
            sheet.line(cx - rr - 2, cy, cx + rr + 2, cy); sheet.line(cx, cy - rr - 2, cx, cy + rr + 2)  # centre lines
            sheet.text(cx + rr + 2.5, cy + 1, f"Ø{hole['diameter']:g}", 3.0)  # diameter note
            i = count.get(vname, 0)  # index within the view
            count[vname] = i + 1
            if vname in ("Front", "Top") and i < 3:  # positions from the left and bottom edges
                ve = pieces[vname]["ext"]
                left_pt, bot_pt = to(ve[0], v), to(u, ve[1])  # points on the edges
                _dim(sheet, (left_pt[0], cy), (cx, cy), cy + rr + 6 + 6 * i, True, f"{hole['from_left']:g}")  # from the left edge, above the hole
                _dim(sheet, (cx, cy), (cx, bot_pt[1]), cx - rr - 8 - 6 * i, False, f"{hole['from_bottom']:g}")  # from the bottom edge, left of the hole
    if frames or datums:  # GD&T annotations
        by = bottom + 6  # start above the title block area
        bx = sheet.width - margin - 70  # right side
        for d in datums or []:  # datum feature symbols
            vw = where.get(d.get("view", "Front"))
            if vw:
                px, py = vw[5](*d["at"])
                gdt.datum_feature(sheet, px, py, d["letter"])
        fl = []  # frames with resolved leader targets
        for f in frames or []:
            f = dict(f)
            tgt, vname = f.pop("at", None), f.pop("view", "Front")
            if tgt and vname in where:
                f["to"] = where[vname][5](*tgt)
            fl.append(f)
        bx, by = free_spot(sheet, occupied, (bx, by), 68.0, len(fl) * 10.0 + 6.0, margin, bottom)  # keep clear of the views
        gdt.place_frames(sheet, fl, bx, by)
    # the scale is known only now: refresh the title block text
    sheet.entities = [e for e in sheet.entities if not (e[0] == "text" and str(e[3]).startswith("Scale "))]  # drop the placeholder
    m = margin
    bw = 140.0 if sheet.width < 300 else 180.0
    sheet.text(sheet.width - m - bw + bw * 0.6 + 2, m + 20, f"Scale {sheet.scale}", 3.5)  # real scale
    return sheet  # finished
