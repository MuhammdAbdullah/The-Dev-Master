"""More view types for drawings: offset, aligned and half sections (built from strips of ordinary sections), broken-out sections, break views, auxiliary views and the isometric view (hidden-line or shaded). All geometry comes from the exact OpenCASCADE solid through drawing_views / drawing_hlr."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from . import drawing_views as dvw  # section views, ViewData
from .drawing_hlr import lines_for  # hidden-line projection
from .features import FeatureError, _faces, bbox  # solid helpers

LIMITS_SECTIONS = ("Offset, aligned and half sections are assembled from ordinary sections of the same solid, one strip of the view each; the bends of an offset cutting plane are not drawn in the section (ISO 128-40). "  # part 1
                   "Aligned sections rotate the solid about an x, y or z axis through the pivot. Broken-out and break views need axis-aligned views. Shaded views use a depth buffer of 500 samples along the longer side, so concave and interlocking parts hide correctly, but the edges of the shaded areas are stepped by one sample (the outline is drawn exactly on top); gray is quantised to 40 levels.")  # part 2

ISO_NORMAL = (1 / math.sqrt(3), -1 / math.sqrt(3), 1 / math.sqrt(3))  # toward the viewer for the isometric view
ISO_XDIR = (1 / math.sqrt(2), 1 / math.sqrt(2), 0.0)  # screen right
LIGHT = (-0.3, -0.5, 0.8)  # light direction (toward the light) for shading


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / n for c in v)


# ---- clipping helpers ----------------------------------------------------------------
def clip_rect(poly: list, lo: tuple, hi: tuple, inside: bool = True) -> list[list]:  # runs of a polyline inside (or outside) the rectangle lo..hi
    runs, cur = [], []
    def inside_pt(p):
        return lo[0] - 1e-9 <= p[0] <= hi[0] + 1e-9 and lo[1] - 1e-9 <= p[1] <= hi[1] + 1e-9
    def cuts(p, q):  # parameters where the segment crosses the rectangle border, sorted
        ts = {0.0, 1.0}
        for k in (0, 1):
            d = q[k] - p[k]
            if abs(d) < 1e-15:
                continue
            for edge in (lo[k], hi[k]):
                t = (edge - p[k]) / d
                if 0 < t < 1:
                    ts.add(t)
        return sorted(ts)
    for p, q in zip(poly, poly[1:]):
        ts = cuts(p, q)
        for t0, t1 in zip(ts, ts[1:]):
            a = (p[0] + (q[0] - p[0]) * t0, p[1] + (q[1] - p[1]) * t0)
            b = (p[0] + (q[0] - p[0]) * t1, p[1] + (q[1] - p[1]) * t1)
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if inside_pt(mid) == inside:  # keep this piece
                if cur and math.dist(cur[-1], a) < 1e-9:
                    cur.append(b)
                else:
                    if len(cur) > 1:
                        runs.append(cur)
                    cur = [a, b]
            else:
                if len(cur) > 1:
                    runs.append(cur)
                cur = []
    if len(cur) > 1:
        runs.append(cur)
    return runs


BIG = 1e9  # an unbounded strip edge


def _box_solid(lo: tuple, hi: tuple):  # axis-aligned box solid
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeBox(gp_Pnt(*lo), *(h - l for l, h in zip(lo, hi))).Shape()


def _common(a, b):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    c = BRepAlgoAPI_Common(a, b)
    c.Build()
    return c.Shape()


def _loops_of(face, xdir, ydir) -> list[list]:  # outline polylines of faces, projected
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_TangentialDeflection
    from .features import _edges
    out = []
    for e in _edges(face):
        pts = GCPnts_TangentialDeflection(BRepAdaptor_Curve(e), 0.2, 0.02)
        out.append([dvw._project3(pts.Value(i), xdir, ydir) for i in range(1, pts.NbPoints() + 1)])
    return out


def _area(face) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from .features import _s
    props = GProp_GProps()
    _s(BRepGProp, "SurfaceProperties")(face, props)
    return props.Mass()


def _rotate(shape, px: float, py: float, degrees: float):  # copy turned about the vertical axis through (px, py)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(px, py, 0), gp_Dir(0, 0, 1)), math.radians(degrees))
    return BRepBuilderAPI_Transform(shape, t, True).Shape()


def _u_to_world(axis: str, lo: float, hi: float) -> tuple[int, float, float]:  # screen u range -> (world axis index, world low, world high)
    if axis == "z":
        return 0, lo, hi  # u = x
    if axis == "y":
        return 0, -hi, -lo  # u = -x
    return 1, lo, hi  # axis x: u = y


# ---- strip sections ------------------------------------------------------------------------------
def strip_section(shape, axis: str, strips: list[dict], name: str = "") -> dvw.ViewData:  # a section view assembled from strips along the screen's u direction. Each strip: {"u": (lo, hi) (None = unbounded), "mode": "cut" (default) or "exterior", "at": plane position, "rotate": (px, py, degrees) or None}
    if axis not in dvw.AXES:
        raise FeatureError("Section plane must be x, y or z")
    normal, xdir = dvw.AXES[axis]
    ydir = _cross(normal, xdir)
    box = bbox(shape)
    out = dvw.ViewData(name or f"Section {axis}")
    area = 0.0
    for st in strips:
        lo, hi = st.get("u") or (-BIG, BIG)
        lo = -BIG if lo is None else lo
        hi = BIG if hi is None else hi
        src = _rotate(shape, *st["rotate"]) if st.get("rotate") else shape  # aligned: turn the inclined part into the plane
        if st.get("mode", "cut") == "exterior":  # outside view of the whole part
            vis, _h = lines_for(src, normal, xdir)
            for poly in vis:
                out.visible.extend(clip_rect(poly, (lo, -BIG), (hi, BIG)))
            continue
        vd = dvw.section_view(src, axis, float(st["at"]))
        for poly in vd.visible:
            out.visible.extend(clip_rect(poly, (lo, -BIG), (hi, BIG)))
        wi, wlo, whi = _u_to_world(axis, max(lo, -1e6), min(hi, 1e6))  # slab of the cut face to keep
        blo, bhi = [-1e4] * 3, [1e4] * 3
        blo[wi], bhi[wi] = wlo, whi
        face = _common(dvw._cut_face(src, axis, float(st["at"])), _box_solid(tuple(blo), tuple(bhi)))
        out.loops.extend(_loops_of(face, xdir, ydir))
        area += _area(face)
    out.face_area = area
    return out


def offset_section(shape, axis: str, ats: list[float], breaks: list[float], name: str = "") -> dvw.ViewData:  # cutting plane that steps: plane ats[i] applies between breaks[i-1] and breaks[i] (screen u)
    if len(ats) != len(breaks) + 1 or len(ats) < 2:
        raise FeatureError("An offset section needs n plane positions and n - 1 break positions (n >= 2)")
    if sorted(breaks) != list(breaks):
        raise FeatureError("Break positions must increase")
    edges = [None] + list(breaks) + [None]
    return strip_section(shape, axis, [{"u": (edges[i], edges[i + 1]), "at": a} for i, a in enumerate(ats)], name or f"Offset section {axis}")


def half_section(shape, axis: str, at: float, mid: float, side: str = "left", name: str = "") -> dvw.ViewData:  # one half cut, the other half an outside view; `mid` is the symmetry line (screen u); the cut half is on `side`
    if side not in ("left", "right"):
        raise FeatureError("The cut half is on the left or right side")
    cut, ext = ({"u": (None, mid)}, {"u": (mid, None)}) if side == "left" else ({"u": (mid, None)}, {"u": (None, mid)})
    return strip_section(shape, axis, [dict(cut, at=at), dict(ext, mode="exterior")], name or f"Half section {axis}")


def aligned_section(shape, axis: str, at: float, pivot: tuple, angle: float, mid: float, name: str = "") -> dvw.ViewData:  # the plane bends at the pivot (world x, y); the part beyond `mid` (screen u) lies in a plane turned by `angle` degrees about the vertical axis, and is rotated back into the main plane
    if axis not in ("x", "y"):
        raise FeatureError("An aligned section needs a plane that contains the vertical axis (x or y)")
    return strip_section(shape, axis, [{"u": (None, mid), "at": at}, {"u": (mid, None), "at": at, "rotate": (pivot[0], pivot[1], -angle)}], name or f"Aligned section {axis}")


# ---- broken-out section --------------------------------------------------------------------------------
def broken_out(shape, normal, xdir, region: tuple, depth: float, base: dvw.ViewData | None = None, name: str = "") -> dvw.ViewData:  # in an axis-aligned view, the rectangle region (u0, v0, u1, v1) is cut away down to `depth` (world coordinate along the view axis) and the cut face hatched
    ydir = _cross(normal, xdir)
    ax = max(range(3), key=lambda i: abs(normal[i]))
    sign = 1 if normal[ax] > 0 else -1
    if any(abs(abs(c) - 1) > 1e-9 and abs(c) > 1e-9 for c in list(normal) + list(xdir)):
        raise FeatureError("Broken-out sections need an axis-aligned view")
    u0, v0, u1, v1 = region
    if u1 <= u0 or v1 <= v0:
        raise FeatureError("The broken-out region must have a positive size")
    letter = "xyz"[ax]
    from .features import section as cut_section
    cut = cut_section(shape, letter, depth, "below" if sign > 0 else "above")  # remove the material toward the viewer
    vis, _hid = lines_for(cut, normal, xdir)
    base = base or dvw.ViewData("base", *lines_for(shape, normal, xdir))
    out = dvw.ViewData(name or "Broken-out section")
    for poly in base.visible:  # outside the region the normal view stays
        out.visible.extend(clip_rect(poly, (u0, v0), (u1, v1), inside=False))
    for poly in base.hidden:
        out.hidden.extend(clip_rect(poly, (u0, v0), (u1, v1), inside=False))
    for poly in vis:  # inside: the lines of the cut part
        out.visible.extend(clip_rect(poly, (u0, v0), (u1, v1), inside=True))
    corners = [tuple(u * xdir[i] + v * ydir[i] for i in range(3)) for u in (u0, u1) for v in (v0, v1)]  # region corners in the world
    lo, hi = [-1e4] * 3, [1e4] * 3
    for i in range(3):
        if i != ax:
            lo[i], hi[i] = min(c[i] for c in corners), max(c[i] for c in corners)
    face = _common(dvw._cut_face(shape, letter, depth), _box_solid(tuple(lo), tuple(hi)))
    out.loops = _loops_of(face, xdir, ydir)
    out.face_area = _area(face)
    out.visible.append([(u0, v0), (u1, v0), (u1, v1), (u0, v1), (u0, v0)])  # boundary of the break-out
    return out


# ---- break view ---------------------------------------------------------------------------------------
def break_view(src: dvw.ViewData, axis: str, a: float, b: float, gap: float = 4.0) -> tuple[dvw.ViewData, "callable"]:  # remove the band a..b of the view along u or v and close it up to `gap`; returns the new view and the coordinate map old -> new (None inside the band)
    if b <= a:
        raise FeatureError("A break needs a start smaller than its end")
    if axis not in ("u", "v"):
        raise FeatureError("A view breaks along u or v")
    k = 0 if axis == "u" else 1
    def f(c: float):
        if c <= a + 1e-12:
            return c
        if c >= b - 1e-12:
            return c - (b - a) + gap
        return None
    def apply(polys: list) -> list:
        out = []
        for poly in polys:
            big = (BIG, BIG)
            lo_run = clip_rect(poly, (-BIG, -BIG), (a, BIG) if k == 0 else (BIG, a))
            hi_run = clip_rect(poly, (b, -BIG) if k == 0 else (-BIG, b), (BIG, BIG))
            out.extend(lo_run)
            for run in hi_run:
                out.append([((p[0] - (b - a) + gap, p[1]) if k == 0 else (p[0], p[1] - (b - a) + gap)) for p in run])
        return out
    res = dvw.ViewData(src.name, apply(src.visible), apply(src.hidden), [], [], 0.0)
    return res, f


# ---- auxiliary view ---------------------------------------------------------------------------------------
def aux_axes(normal: tuple, xdir: tuple | None = None) -> tuple[tuple, tuple]:  # (toward the viewer, screen x) for an auxiliary view looking along -normal; screen x defaults to the horizontal direction perpendicular to the normal
    n = _unit(normal)
    if xdir is None:
        up = (0.0, 0.0, 1.0) if abs(n[2]) < 0.99 else (0.0, 1.0, 0.0)
        xdir = _cross(up, n)
    x = _unit(xdir)
    d = sum(a * b for a, b in zip(x, n))
    x = _unit(tuple(a - d * b for a, b in zip(x, n)))  # make it exactly perpendicular
    return n, x


def face_normal_near(shape, point: tuple, tol: float = 1e-3) -> tuple | None:  # outward normal of the planar face that contains `point` (for picking an inclined face)
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopAbs import TopAbs_ON, TopAbs_IN
    for f in _faces(shape):
        s = BRepAdaptor_Surface(f)
        if s.GetType() != GeomAbs_Plane:
            continue
        pl = s.Plane()
        n = pl.Axis().Direction()
        nv = (n.X(), n.Y(), n.Z())
        if f.Orientation() == TopAbs_REVERSED:
            nv = tuple(-c for c in nv)
        o = pl.Location()
        if abs(sum((point[i] - c) * nv[i] for i, c in enumerate((o.X(), o.Y(), o.Z())))) > tol:
            continue
        clf = BRepClass_FaceClassifier(f, gp_Pnt(*point), tol)
        if clf.State() in (TopAbs_IN, TopAbs_ON):
            return nv
    return None


# ---- shaded view -------------------------------------------------------------------------------------------
SHADE_PIXELS = 500  # depth buffer resolution along the longer side of the view
SHADE_LEVELS = 40  # gray levels kept (neighbouring pixels of one level are merged into rectangles)


def _front_triangles(shape, normal, xdir, deflection: float | None):  # front-facing triangles of the solid as screen coordinates, depth toward the viewer and gray
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    x0, y0, z0, x1, y1, z1 = bbox(shape)
    size = max(x1 - x0, y1 - y0, z1 - z0, 1.0)
    BRepMesh_IncrementalMesh(shape, deflection or size / 200.0, False, 0.3, True)
    n = _unit(normal)
    ydir = _cross(n, xdir)
    light = _unit(LIGHT)
    out = []
    for f in _faces(shape):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        pts = []
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(tr)
            pts.append((p.X(), p.Y(), p.Z()))
        rev = f.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            pa, pb, pc = pts[a - 1], pts[b - 1], pts[c - 1]
            if rev:
                pb, pc = pc, pb
            nv = _cross(tuple(pb[k] - pa[k] for k in range(3)), tuple(pc[k] - pa[k] for k in range(3)))
            ln = math.sqrt(sum(v * v for v in nv))
            if ln < 1e-12:
                continue
            nv = tuple(v / ln for v in nv)
            if sum(nv[k] * n[k] for k in range(3)) <= 1e-9:  # faces away from the viewer
                continue
            gray = min(1.0, 0.35 + 0.6 * max(0.0, sum(nv[k] * light[k] for k in range(3))))
            uv = [(sum(p[k] * xdir[k] for k in range(3)), sum(p[k] * ydir[k] for k in range(3))) for p in (pa, pb, pc)]
            dep = [sum(p[k] * n[k] for k in range(3)) for p in (pa, pb, pc)]
            out.append((uv, dep, gray))
    return out


def shaded_fills(shape, normal, xdir, deflection: float | None = None, pixels: int = SHADE_PIXELS) -> list[tuple[list, float]]:  # shaded polygons of the visible surface as (polygon, gray). A depth buffer (z-buffer) of `pixels` samples along the longer side decides, per pixel centre, which triangle is nearest to the viewer; equal-gray runs are merged into rectangles, so the polygons never overlap and the order of drawing does not matter
    import numpy as np
    tris = _front_triangles(shape, normal, xdir, deflection)
    if not tris:
        return []
    allu = [p[0] for uv, _d, _g in tris for p in uv]
    allv = [p[1] for uv, _d, _g in tris for p in uv]
    u0, v0 = min(allu), min(allv)
    ps = max(max(allu) - u0, max(allv) - v0, 1e-9) / pixels  # pixel size in model mm
    w, h = int((max(allu) - u0) / ps) + 1, int((max(allv) - v0) / ps) + 1
    zbuf = np.full((h, w), -np.inf)
    level = np.full((h, w), -1, dtype=np.int32)
    for uv, dep, gray in tris:
        xs = [(p[0] - u0) / ps - 0.5 for p in uv]  # pixel-centre coordinates of the corners
        ys = [(p[1] - v0) / ps - 0.5 for p in uv]
        ix0, ix1 = max(0, int(math.floor(min(xs)))), min(w - 1, int(math.ceil(max(xs))))
        iy0, iy1 = max(0, int(math.floor(min(ys)))), min(h - 1, int(math.ceil(max(ys))))
        if ix1 < ix0 or iy1 < iy0:
            continue
        den = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(den) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(ix0, ix1 + 1, dtype=float), np.arange(iy0, iy1 + 1, dtype=float))
        l1 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / den
        l2 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / den
        l3 = 1.0 - l1 - l2
        eps = -1e-9
        inside = (l1 >= eps) & (l2 >= eps) & (l3 >= eps)
        if not inside.any():
            continue
        z = l1 * dep[0] + l2 * dep[1] + l3 * dep[2]
        sub = zbuf[iy0:iy1 + 1, ix0:ix1 + 1]
        win = inside & (z > sub + 1e-9)  # nearer to the viewer wins (depth grows toward the viewer)
        sub[win] = z[win]
        level[iy0:iy1 + 1, ix0:ix1 + 1][win] = int(round(gray * SHADE_LEVELS))
    # runs of equal level per row, then rows with the same run merged into taller rectangles
    rects, open_runs = [], {}
    for j in range(h + 1):
        row = level[j] if j < h else np.full(w, -1, dtype=np.int32)
        runs = set()
        i = 0
        while i < w:
            q = int(row[i])
            if q < 0:
                i += 1
                continue
            k = i
            while k + 1 < w and row[k + 1] == q:
                k += 1
            runs.add((i, k + 1, q))
            i = k + 1
        for key in list(open_runs):
            if key not in runs:  # this rectangle ends at row j
                j0 = open_runs.pop(key)
                rects.append((key[0], j0, key[1], j, key[2]))
        for key in runs:
            open_runs.setdefault(key, j)
    out = []
    for xa, ya, xb, yb, q in rects:
        a, b, c, d = u0 + xa * ps, v0 + ya * ps, u0 + xb * ps, v0 + yb * ps
        out.append(([(a, b), (c, b), (c, d), (a, d)], q / SHADE_LEVELS))
    return out


def iso_view(shape, style: str = "hidden", name: str = "Isometric") -> dvw.ViewData:  # isometric view: 'hidden' (visible lines plus dashed hidden lines), 'visible' (hidden lines removed) or 'shaded' (filled faces with visible edges)
    if style not in ("hidden", "visible", "shaded"):
        raise FeatureError("Isometric style must be hidden, visible or shaded")
    vis, hid = lines_for(shape, ISO_NORMAL, ISO_XDIR)
    vd = dvw.ViewData(name, vis, hid if style == "hidden" else [])
    if style == "shaded":
        vd.fills = shaded_fills(shape, ISO_NORMAL, ISO_XDIR)
    return vd


# ---- assembly section: one hatch region per body -------------------------------------------------------
def _solids(shape) -> list:  # the solids of a shape (a compound of bodies gives one each)
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    out, ex = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


def section_by_bodies(shape, axis: str, at: float, name: str = "", materials: list | None = None, default_material: str | None = None) -> dvw.ViewData:  # section of a compound of bodies; every body's cut face is its own hatch region, and bodies that touch get different hatch directions or spacings (ISO 128-50)
    from . import drawing_hatch as hatch
    vd = dvw.section_view(shape, axis, at, name)
    normal, xdir = dvw.AXES[axis]
    ydir = _cross(normal, xdir)
    solids = _solids(shape)
    if len(solids) < 2:
        vd.regions = [{"loops": vd.loops, "material": (materials or [default_material])[0] if materials else default_material, "angle": None, "spacing": 1.0, "name": "body 1"}]
        return vd
    styles = hatch.touching_styles([bbox(s) for s in solids])
    regions, loops, area = [], [], 0.0
    for k, sol in enumerate(solids):
        face = dvw._cut_face(sol, axis, at)
        ls = _loops_of(face, xdir, ydir)
        if not ls:
            continue  # this body is not cut by the plane
        mat = materials[k] if materials and k < len(materials) and materials[k] else default_material
        regions.append({"loops": ls, "material": mat, "angle": styles[k][0], "spacing": styles[k][1], "name": f"body {k + 1}"})
        loops.extend(ls)
        area += _area(face)
    vd.regions, vd.loops, vd.face_area = regions, loops, area
    return vd
