"""2D drawings from real 3D geometry: standard, isometric, section and detail views projected by OpenCASCADE's hidden-line removal (the algorithm FreeCAD TechDraw uses), dimensions measured from the model, hole callouts, GD&T frames and datums, balloons, BOM table, ISO and ANSI sheets with title blocks. Exports SVG, DXF and PDF."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # save and load
import math  # geometry
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # files

from . import cad_geom as g  # vectors and OCP helpers

LIMITS = ("Views by OpenCASCADE hidden-line removal on the exact model (FreeCAD TechDraw itself is not hosted yet). Dimensions are measured from the model; "  # part 1
          "auto-placed dimensions may overlap on busy views; threads are not drawn. Not a certified drawing: check before manufacture.")  # part 2

# ---- sheets, standards and line styles ---------------------------------------------------------
SHEETS = {"ISO A4": (297.0, 210.0), "ISO A3": (420.0, 297.0), "ISO A2": (594.0, 420.0), "ISO A1": (841.0, 594.0), "ISO A0": (1189.0, 841.0),  # ISO 216 landscape sizes (mm)
          "ANSI A": (279.4, 215.9), "ANSI B": (431.8, 279.4), "ANSI C": (558.8, 431.8), "ANSI D": (863.6, 558.8), "ANSI E": (1117.6, 863.6)}  # ANSI/ASME Y14.1 sizes (mm)
SCALES = [(10, 1), (5, 1), (4, 1), (2, 1), (1, 1), (1, 2), (1, 2.5), (1, 5), (1, 10), (1, 20), (1, 50)]  # preferred scales (ISO 5455)
LAYERS = {  # layer -> (line width mm, dash pattern mm or empty, DXF colour number)
    "VISIBLE": (0.5, [], 7), "HIDDEN": (0.25, [3.0, 1.5], 1), "CENTER": (0.25, [8.0, 1.5, 1.5, 1.5], 5), "DIM": (0.25, [], 3),  # model lines and dimensions
    "HATCH": (0.18, [], 8), "TEXT": (0.25, [], 7), "FRAME": (0.7, [], 7), "THIN": (0.25, [], 7), "SECTION": (0.5, [8.0, 1.5, 1.5, 1.5], 6),  # sheet lines
}  # end of layers

VIEW_DIRS = {  # view name -> (direction towards the viewer, sheet-right direction); world z is up, the front view looks along +y
    "Front": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)), "Back": ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),  # front and back
    "Top": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)), "Bottom": ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),  # top and bottom
    "Right": ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)), "Left": ((-1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),  # sides
    "Isometric": (g.unit((1.0, -1.0, 1.0)), g.unit((1.0, 1.0, 0.0))),  # isometric from front-right-top
}  # end of view directions

GDT_SYMBOLS = {  # characteristic -> label (the symbol itself is drawn as vector strokes so it survives every export)
    "straightness": "Straightness", "flatness": "Flatness", "circularity": "Circularity", "cylindricity": "Cylindricity",  # form
    "profile_line": "Profile of a line", "profile_surface": "Profile of a surface",  # profile
    "perpendicularity": "Perpendicularity", "angularity": "Angularity", "parallelism": "Parallelism",  # orientation
    "position": "Position", "concentricity": "Concentricity", "symmetry": "Symmetry",  # location
    "circular_runout": "Circular runout", "total_runout": "Total runout",  # runout
}  # end of GD&T symbols


# ---- the sheet: drawing primitives shared by the screen, SVG, DXF and PDF -------------------------
@dataclass  # plain record
class Sheet2D:  # one drawing sheet in mm, origin at the lower-left corner
    width: float  # sheet width
    height: float  # sheet height
    items: list[tuple] = field(default_factory=list)  # ("line", layer, x1, y1, x2, y2) / ("circle", layer, x, y, r) / ("arc", layer, x, y, r, a0, a1) / ("text", layer, x, y, text, size, align, angle) / ("fill", layer, [(x, y)...])

    def line(self, x1: float, y1: float, x2: float, y2: float, layer: str = "THIN") -> None:  # straight line
        self.items.append(("line", layer, x1, y1, x2, y2))  # store

    def poly(self, pts: list[tuple[float, float]], layer: str = "THIN", closed: bool = False) -> None:  # chain of lines
        for a, b in zip(pts, pts[1:] + ([pts[0]] if closed else [])):  # each segment
            self.line(a[0], a[1], b[0], b[1], layer)  # one line

    def rect(self, x: float, y: float, w: float, h: float, layer: str = "THIN") -> None:  # rectangle
        self.poly([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], layer, True)  # four sides

    def circle(self, x: float, y: float, r: float, layer: str = "THIN") -> None:  # full circle
        self.items.append(("circle", layer, x, y, r))  # store

    def arc(self, x: float, y: float, r: float, a0: float, a1: float, layer: str = "THIN") -> None:  # arc, counter-clockwise from a0 to a1 (degrees)
        self.items.append(("arc", layer, x, y, r, a0, a1))  # store

    def text(self, x: float, y: float, text: str, size: float = 3.5, align: str = "left", angle: float = 0.0, layer: str = "TEXT") -> None:  # text, baseline at y; align left, centre or right
        self.items.append(("text", layer, x, y, str(text), size, align, angle))  # store

    def fill(self, pts: list[tuple[float, float]], layer: str = "DIM") -> None:  # filled polygon (arrowheads, datum triangles)
        self.items.append(("fill", layer, list(pts)))  # store

    def texts(self) -> list[str]:  # every text on the sheet (tests and search)
        return [it[4] for it in self.items if it[0] == "text"]  # strings


def text_width(text: str, size: float) -> float:  # approximate width of sans-serif text (mm)
    return 0.6 * size * len(text)  # average character width is about 0.6 of the height


# ---- projected views ------------------------------------------------------------------------------
@dataclass  # plain record
class Projection:  # 2D geometry of one view in model millimetres (before scaling onto the sheet)
    visible: list[list[tuple[float, float]]] = field(default_factory=list)  # visible polylines
    hidden: list[list[tuple[float, float]]] = field(default_factory=list)  # hidden polylines
    circles: list[tuple[float, float, float, bool]] = field(default_factory=list)  # exact circles seen end-on (x, y, r, visible)
    hatch_loops: list[list[tuple[float, float]]] = field(default_factory=list)  # section boundary segments (pairs) for hatching
    centre_marks: list[tuple[float, float, float]] = field(default_factory=list)  # hole centres seen end-on (x, y, r)
    vertices: list[tuple[float, float]] = field(default_factory=list)  # snap points for picking dimensions

    def bbox(self) -> tuple[float, float, float, float]:  # (xmin, ymin, xmax, ymax) of everything visible or hidden
        xs, ys = [], []  # coordinates
        for pl in self.visible + self.hidden:  # each polyline
            xs += [p[0] for p in pl]  # x values
            ys += [p[1] for p in pl]  # y values
        for x, y, r, _ in self.circles:  # circles
            xs += [x - r, x + r]  # left and right
            ys += [y - r, y + r]  # bottom and top
        if not xs:  # empty view
            return 0.0, 0.0, 1.0, 1.0  # unit box
        return min(xs), min(ys), max(xs), max(ys)  # box


def view_axes(name_or_dir) -> tuple[g.Vec, g.Vec, g.Vec]:  # (towards viewer N, sheet right X, sheet up Y) for a named view or (N, X) pair
    n, x = VIEW_DIRS[name_or_dir] if isinstance(name_or_dir, str) else name_or_dir  # look up
    n, x = g.unit(n), g.unit(x)  # unit vectors
    return n, x, g.unit(g.cross(n, x))  # up is N cross X


def to_view(p: g.Vec, axes: tuple[g.Vec, g.Vec, g.Vec]) -> tuple[float, float]:  # orthographic projection of a 3D point into a view
    return g.dot(p, axes[1]), g.dot(p, axes[2])  # sheet-right and sheet-up coordinates


def _edges_to_2d(compound, out_lines: list, out_circles: list | None, visible: bool, axes) -> None:  # walk HLR result edges into polylines (circles kept exact)
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve access
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection  # sampling
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line  # curve kinds
    from OCP.TopAbs import TopAbs_EDGE  # edge walking
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.TopoDS import TopoDS  # casts
    if compound is None or compound.IsNull():  # nothing of this kind
        return  # done
    exp = TopExp_Explorer(compound, TopAbs_EDGE)  # every edge
    while exp.More():  # each edge
        edge = g.static(TopoDS, "Edge")(exp.Current())  # cast
        cu = BRepAdaptor_Curve(edge)  # its curve
        t0, t1 = cu.FirstParameter(), cu.LastParameter()  # range
        kind = cu.GetType()  # line, circle or other
        if kind == GeomAbs_Line:  # straight
            a, b = cu.Value(t0), cu.Value(t1)  # ends
            out_lines.append([(a.X(), a.Y()), (b.X(), b.Y())])  # one segment
        elif kind == GeomAbs_Circle and out_circles is not None and abs((t1 - t0) - 2 * math.pi) < 1e-6:  # full circle: keep it exact
            c = cu.Circle()  # circle
            out_circles.append((c.Location().X(), c.Location().Y(), c.Radius(), visible))  # centre and radius
        else:  # arcs, ellipses and splines: sample within 0.02 mm
            sampler = GCPnts_QuasiUniformDeflection(cu, 0.02, t0, t1)  # sampler
            pts = [sampler.Value(i) for i in range(1, sampler.NbPoints() + 1)] if sampler.IsDone() else [cu.Value(t0), cu.Value(t1)]  # points
            out_lines.append([(p.X(), p.Y()) for p in pts])  # polyline
        exp.Next()  # next edge


def project(shape, view, hidden: bool = True) -> Projection:  # hidden-line projection of a shape into a view (named or (N, X))
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    from OCP.HLRAlgo import HLRAlgo_Projector  # projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape  # hidden-line removal
    axes = view_axes(view)  # view directions
    algo = HLRBRep_Algo()  # exact HLR
    algo.Add(shape)  # the model
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*axes[0]), gp_Dir(*axes[1]))))  # orthographic, through the origin
    algo.Update()  # compute
    algo.Hide()  # hidden-line removal
    hlr = HLRBRep_HLRToShape(algo)  # result shapes
    out = Projection()  # result
    for comp in (hlr.VCompound(), hlr.OutLineVCompound(), hlr.Rg1LineVCompound()):  # sharp edges, silhouettes, smooth seams
        _edges_to_2d(comp, out.visible, out.circles, True, axes)  # visible lines
    if hidden:  # hidden lines wanted
        for comp in (hlr.HCompound(), hlr.OutLineHCompound()):  # hidden sharp edges and silhouettes
            _edges_to_2d(comp, out.hidden, out.circles, False, axes)  # hidden lines
    out.centre_marks = _holes_end_on(shape, axes)  # centre marks for holes seen end-on
    out.vertices = _snap_points(out)  # pickable points
    return out  # projection


def _snap_points(pr: Projection) -> list[tuple[float, float]]:  # ends of visible lines and circle centres (rounded, unique)
    pts = {}  # unique points
    for pl in pr.visible:  # visible polylines
        for p in (pl[0], pl[-1]):  # both ends
            pts[(round(p[0], 4), round(p[1], 4))] = p  # dedupe
    for x, y, r, vis in pr.circles:  # circles
        if vis:  # visible ones
            pts[(round(x, 4), round(y, 4))] = (x, y)  # centre
    return list(pts.values())  # points


@dataclass  # plain record
class Hole:  # a round feature found on the model
    centre: g.Vec  # a point on its axis (world)
    axis: g.Vec  # its direction
    diameter: float  # mm
    is_hole: bool  # True when material surrounds it (a hole), False for a boss or round outside face
    through: bool  # True when it runs right through the part


def find_holes(shape) -> list[Hole]:  # every cylindrical face of the model, classified as hole or boss
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface access
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier  # inside or outside test
    from OCP.BRepGProp import BRepGProp  # face centre
    from OCP.GeomAbs import GeomAbs_Cylinder  # cylinder kind
    from OCP.GProp import GProp_GProps  # properties
    from OCP.TopAbs import TopAbs_FACE, TopAbs_IN  # walking and states
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.TopoDS import TopoDS  # casts
    from OCP.gp import gp_Pnt  # point
    holes: list[Hole] = []  # result
    lo, hi = g.occt_bbox(shape)  # model extent
    exp = TopExp_Explorer(shape, TopAbs_FACE)  # every face
    while exp.More():  # each face
        face = g.static(TopoDS, "Face")(exp.Current())  # cast
        surf = BRepAdaptor_Surface(face)  # its surface
        if surf.GetType() == GeomAbs_Cylinder:  # round face
            cyl = surf.Cylinder()  # cylinder
            loc, d = cyl.Axis().Location(), cyl.Axis().Direction()  # axis
            axis = g.unit((d.X(), d.Y(), d.Z()))  # direction
            props = GProp_GProps()  # face centre
            g.static(BRepGProp, "SurfaceProperties")(face, props)  # compute
            c = props.CentreOfMass()  # centre of the face
            p0 = (loc.X(), loc.Y(), loc.Z())  # axis point
            centre = g.add(p0, g.mul(axis, g.dot(g.sub((c.X(), c.Y(), c.Z()), p0), axis)))  # axis point level with the face
            if not any(g.norm(g.sub(h.centre, centre)) < 1e-4 and abs(h.diameter - 2 * cyl.Radius()) < 1e-6 for h in holes):  # not a second half of the same hole
                cls = BRepClass3d_SolidClassifier(shape, gp_Pnt(*centre), 1e-6)  # is the axis point inside material?
                is_hole = cls.State() != TopAbs_IN  # a hole has no material on its axis
                v0, v1 = surf.FirstVParameter(), surf.LastVParameter()  # extent along the axis
                span = abs(v1 - v0)  # hole depth
                extent = abs(g.dot(g.sub(hi, lo), tuple(abs(a) for a in axis)))  # model thickness along the axis
                holes.append(Hole(centre, axis, 2 * cyl.Radius(), is_hole, span >= extent - 1e-3))  # keep it
        exp.Next()  # next face
    return holes  # round features


def _holes_end_on(shape, axes) -> list[tuple[float, float, float]]:  # holes whose axis points at the viewer: centre and radius in the view
    out = []  # result
    for h in find_holes(shape):  # each round feature
        if h.is_hole and abs(abs(g.dot(h.axis, axes[0])) - 1.0) < 1e-6:  # a hole seen end-on
            x, y = to_view(h.centre, axes)  # its centre in the view
            if not any(abs(x - a) < 1e-4 and abs(y - b) < 1e-4 for a, b, _ in out):  # once per hole
                out.append((x, y, h.diameter / 2))  # keep
    return out  # centres


def section(shape, point: g.Vec, normal: g.Vec, view_x: g.Vec) -> Projection:  # cut the model by a plane, keep the far side, look at the cut face
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Section  # booleans
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # plane face
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace  # half space
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # geometry
    n = g.unit(normal)  # towards the viewer
    pln = gp_Pln(gp_Pnt(*point), gp_Dir(*n))  # cutting plane
    keep_side = g.sub(point, g.mul(n, 1.0))  # a point on the side that stays
    half = BRepPrimAPI_MakeHalfSpace(BRepBuilderAPI_MakeFace(pln).Face(), gp_Pnt(*keep_side)).Solid()  # material that stays
    kept = BRepAlgoAPI_Common(shape, half).Shape()  # model behind the plane
    pr = project(kept, (n, view_x), hidden=False)  # hidden lines are left out of section views, as usual
    cut = BRepAlgoAPI_Section(shape, pln).Shape()  # edges of the cut face
    segs: list[list[tuple[float, float]]] = []  # boundary of the cut face in the view
    axes = view_axes((n, view_x))  # view directions
    _edges_3d_to_view(cut, segs, axes)  # project the boundary
    pr.hatch_loops = segs  # for hatching
    pr.visible += segs  # the cut outline is a visible edge too
    return pr  # section projection


def _edges_3d_to_view(compound, out: list, axes) -> None:  # sample 3D edges and project them orthographically
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve access
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection  # sampling
    from OCP.TopAbs import TopAbs_EDGE  # edge walking
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.TopoDS import TopoDS  # casts
    exp = TopExp_Explorer(compound, TopAbs_EDGE)  # every edge
    while exp.More():  # each edge
        cu = BRepAdaptor_Curve(g.static(TopoDS, "Edge")(exp.Current()))  # curve
        s = GCPnts_QuasiUniformDeflection(cu, 0.02, cu.FirstParameter(), cu.LastParameter())  # sampler
        pts = [s.Value(i) for i in range(1, s.NbPoints() + 1)] if s.IsDone() else [cu.Value(cu.FirstParameter()), cu.Value(cu.LastParameter())]  # points
        out.append([to_view((p.X(), p.Y(), p.Z()), axes) for p in pts])  # projected polyline
        exp.Next()  # next edge


def hatch_lines(loops: list[list[tuple[float, float]]], spacing: float, angle_deg: float = 45.0) -> list[tuple[tuple[float, float], tuple[float, float]]]:  # 45 degree hatch inside closed boundaries (even-odd rule)
    segs = [(a, b) for pl in loops for a, b in zip(pl, pl[1:])]  # boundary segments
    if not segs:  # nothing to hatch
        return []  # none
    ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))  # hatch direction
    rot = lambda p: (p[0] * ca + p[1] * sa, -p[0] * sa + p[1] * ca)  # noqa: E731  into hatch coordinates (hatch lines run along u)
    back = lambda u, v: (u * ca - v * sa, u * sa + v * ca)  # noqa: E731  back to view coordinates
    rs = [(rot(a), rot(b)) for a, b in segs]  # rotated segments
    vmin = min(min(a[1], b[1]) for a, b in rs)  # lowest
    vmax = max(max(a[1], b[1]) for a, b in rs)  # highest
    out = []  # hatch segments
    v = vmin + spacing / 2  # first hatch line
    while v < vmax:  # every hatch line
        us = []  # crossings
        for (u0, v0), (u1, v1) in rs:  # each boundary segment
            if (v0 <= v < v1) or (v1 <= v < v0):  # crosses this hatch line (half-open so shared ends count once)
                us.append(u0 + (v - v0) * (u1 - u0) / (v1 - v0))  # crossing point
        us.sort()  # left to right
        for i in range(0, len(us) - 1, 2):  # inside spans
            out.append((back(us[i], v), back(us[i + 1], v)))  # one hatch segment
        v += spacing  # next line
    return out  # segments


def clip_to_circle(pl: list[tuple[float, float]], cx: float, cy: float, r: float) -> list[list[tuple[float, float]]]:  # parts of a polyline inside a circle (detail views)
    out: list[list[tuple[float, float]]] = []  # pieces
    cur: list[tuple[float, float]] = []  # piece being built
    inside = lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2 <= r * r  # noqa: E731  inside test
    for a, b in zip(pl, pl[1:]):  # each segment
        dx, dy = b[0] - a[0], b[1] - a[1]  # direction
        fx, fy = a[0] - cx, a[1] - cy  # from centre
        A, B, C = dx * dx + dy * dy, 2 * (fx * dx + fy * dy), fx * fx + fy * fy - r * r  # quadratic for crossings
        ts = [0.0, 1.0]  # segment ends
        disc = B * B - 4 * A * C  # discriminant
        if A > 0 and disc > 0:  # crosses the circle line
            for t in ((-B - math.sqrt(disc)) / (2 * A), (-B + math.sqrt(disc)) / (2 * A)):  # crossings
                if 0 < t < 1:  # within the segment
                    ts.append(t)  # split here
        ts.sort()  # in order
        for t0, t1 in zip(ts, ts[1:]):  # each piece
            p0 = (a[0] + dx * t0, a[1] + dy * t0)  # start
            p1 = (a[0] + dx * t1, a[1] + dy * t1)  # end
            mid = ((p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2)  # middle
            if inside(mid):  # inside piece
                if not cur or abs(cur[-1][0] - p0[0]) > 1e-9 or abs(cur[-1][1] - p0[1]) > 1e-9:  # not continuing
                    if len(cur) > 1:  # finish the last piece
                        out.append(cur)  # keep
                    cur = [p0]  # start a new piece
                cur.append(p1)  # extend
            elif len(cur) > 1:  # left the circle
                out.append(cur)  # keep
                cur = []  # reset
            else:  # nothing collected
                cur = []  # reset
    if len(cur) > 1:  # last piece
        out.append(cur)  # keep
    return out  # pieces


def circle_points(x: float, y: float, r: float, a0: float = 0.0, a1: float = 360.0, n: int = 72) -> list[tuple[float, float]]:  # circle or arc as a polyline
    steps = max(4, int(n * abs(a1 - a0) / 360.0))  # segments
    return [(x + r * math.cos(math.radians(a0 + (a1 - a0) * i / steps)), y + r * math.sin(math.radians(a0 + (a1 - a0) * i / steps))) for i in range(steps + 1)]  # points


# ---- the drawing document ------------------------------------------------------------------------------
@dataclass  # plain record
class ViewSpec:  # one view on the sheet
    id: str  # "V1"
    kind: str  # "standard", "section" or "detail"
    orientation: str = "Front"  # named direction for standard views
    x: float = 0.0  # centre on the sheet (mm); 0 = place automatically
    y: float = 0.0  # centre on the sheet (mm)
    scale: float = 0.0  # 0 = sheet scale
    label: str = ""  # "A" for sections and details
    parent: str = ""  # parent view id (section and detail)
    offset: float = 0.0  # section: position of the cutting line along the parent view (model mm from the origin)
    vertical: bool = True  # section: cutting line runs up the parent view (True) or across it (False)
    flip: bool = False  # section: look the other way
    cx: float = 0.0  # detail: circle centre in the parent view (model mm)
    cy: float = 0.0  # detail: circle centre
    radius: float = 10.0  # detail: circle radius (model mm)
    hidden_lines: bool = True  # draw hidden lines (standard views)


@dataclass  # plain record
class DimSpec:  # a dimension the user placed, measured from the model every time the drawing is built
    view: str  # view id
    kind: str  # "horizontal", "vertical", "aligned", "diameter", "radius"
    p1: tuple[float, float]  # first point in the view (model mm, from a snap point)
    p2: tuple[float, float] = (0.0, 0.0)  # second point (linear) or unused
    offset: float = 10.0  # distance of the dimension line from the geometry (sheet mm)
    tolerance: str = ""  # "±0.1", "+0.05/-0", "H7" ...
    radius: float = 0.0  # diameter / radius dimensions: the circle radius (model mm)


@dataclass  # plain record
class GdtSpec:  # a feature control frame
    view: str  # view id
    at: tuple[float, float]  # leader end on the feature (model mm in the view)
    characteristic: str  # key of GDT_SYMBOLS
    tolerance: float  # tolerance zone size (mm)
    diameter_zone: bool = False  # Ø before the tolerance (cylindrical zone)
    modifier: str = ""  # "M" (maximum material), "L" (least material) or ""
    datums: list[str] = field(default_factory=list)  # datum letters in order of precedence
    dx: float = 15.0  # frame offset from the leader end (sheet mm)
    dy: float = 12.0  # frame offset (sheet mm)


@dataclass  # plain record
class DatumSpec:  # a datum feature symbol
    view: str  # view id
    at: tuple[float, float]  # point on the feature (model mm in the view)
    letter: str  # "A"
    dx: float = 0.0  # symbol offset (sheet mm)
    dy: float = -12.0  # symbol offset (sheet mm)


@dataclass  # plain record
class DrawingDoc:  # everything needed to rebuild a drawing from the model
    title: str = "Drawing"  # title block title
    number: str = "AX-0001"  # drawing number
    revision: str = "A"  # revision
    sheet: str = "ISO A3"  # sheet format key of SHEETS
    standard: str = "ISO"  # "ISO" (first-angle) or "ANSI" (third-angle)
    units: str = "mm"  # "mm" or "in" (dimension values only; the sheet is always laid out in mm)
    scale: float = 0.0  # 0 = choose automatically
    drawn_by: str = ""  # title block
    checked_by: str = ""  # title block
    date: str = ""  # title block
    material: str = ""  # title block
    company: str = "Axiom Studio"  # title block owner field
    general_tolerance: str = "ISO 2768-m"  # general tolerance note (ANSI sheets show their own block text)
    source: dict = field(default_factory=lambda: {"kind": "assembly"})  # {"kind": "assembly"} or {"kind": "component", "name": ...} or {"kind": "step", "path": ...}
    views: list[ViewSpec] = field(default_factory=list)  # views
    dims: list[DimSpec] = field(default_factory=list)  # user dimensions
    gdt: list[GdtSpec] = field(default_factory=list)  # feature control frames
    datums: list[DatumSpec] = field(default_factory=list)  # datum symbols
    auto_dimensions: bool = True  # overall sizes and hole callouts
    balloons: bool = False  # balloons on the first view that shows the assembly
    bom: bool = False  # BOM table above the title block
    explode: float = 0.0  # exploded amount for assembly views (0..1)
    notes: list[str] = field(default_factory=list)  # free notes

    def third_angle(self) -> bool:  # ANSI uses third-angle projection, ISO first-angle
        return self.standard.upper() == "ANSI"  # third-angle for ANSI

    def view(self, vid: str) -> ViewSpec:  # find a view
        for v in self.views:  # each view
            if v.id == vid:  # match
                return v  # found
        raise KeyError(vid)  # missing

    def next_id(self) -> str:  # free view id
        n = 1  # counter
        while any(v.id == f"V{n}" for v in self.views):  # taken
            n += 1  # next
        return f"V{n}"  # free

    def next_label(self) -> str:  # next free letter for sections and details (I, O and Q skipped, as the standards advise)
        used = {v.label for v in self.views}  # taken letters
        for ch in "ABCDEFGHJKLMNPRSTUVWXYZ":  # allowed letters
            if ch not in used:  # free
                return ch  # use it
        return "Z"  # out of letters

    def add_standard_views(self, iso: bool = True) -> None:  # front, top, side (and isometric) like the familiar "Standard 3 views"
        side = "Right" if self.third_angle() else "Left"  # first-angle draws the left view on the right of the front view
        for o in ["Front", "Top", side] + (["Isometric"] if iso else []):  # each view
            self.views.append(ViewSpec(self.next_id(), "standard", o, hidden_lines=(o != "Isometric")))  # add it

    def add_section(self, parent: str, offset: float, vertical: bool = True, flip: bool = False) -> ViewSpec:  # section view from a cutting line on a parent view
        v = ViewSpec(self.next_id(), "section", parent=parent, offset=offset, vertical=vertical, flip=flip, label=self.next_label())  # record
        self.views.append(v)  # keep
        return v  # it

    def add_detail(self, parent: str, cx: float, cy: float, radius: float, scale_factor: float = 2.0) -> ViewSpec:  # enlarged detail of a parent view
        v = ViewSpec(self.next_id(), "detail", parent=parent, cx=cx, cy=cy, radius=radius, scale=scale_factor, label=self.next_label())  # scale = enlargement over the sheet scale
        self.views.append(v)  # keep
        return v  # it

    def to_json(self) -> dict:  # saved form
        return {"schema": 1, **asdict(self), "limits": LIMITS}  # everything

    def save(self, path: Path) -> Path:  # write the drawing file
        Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
        Path(path).write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")  # JSON
        return Path(path)  # file

    @staticmethod  # read a saved drawing
    def load(path: Path) -> "DrawingDoc":  # inverse of save
        d = json.loads(Path(path).read_text(encoding="utf-8"))  # parse
        d.pop("schema", None)  # not a field
        d.pop("limits", None)  # not a field
        d["views"] = [ViewSpec(**v) for v in d.get("views", [])]  # views
        d["dims"] = [DimSpec(**{**x, "p1": tuple(x["p1"]), "p2": tuple(x["p2"])}) for x in d.get("dims", [])]  # dimensions
        d["gdt"] = [GdtSpec(**{**x, "at": tuple(x["at"])}) for x in d.get("gdt", [])]  # frames
        d["datums"] = [DatumSpec(**{**x, "at": tuple(x["at"])}) for x in d.get("datums", [])]  # datums
        return DrawingDoc(**d)  # record


# ---- building the sheet ----------------------------------------------------------------------------------
@dataclass  # plain record
class PlacedView:  # a view after layout: where its model coordinates land on the sheet
    spec: ViewSpec  # the view
    proj: Projection  # its geometry (model mm)
    axes: tuple[g.Vec, g.Vec, g.Vec]  # its directions
    scale: float  # sheet mm per model mm
    centre: tuple[float, float]  # model point at the view centre
    sheet_xy: tuple[float, float]  # where that point is on the sheet
    clip: tuple[float, float, float] | None = None  # detail views: circle in model mm

    def to_sheet(self, p: tuple[float, float]) -> tuple[float, float]:  # model view coordinates to sheet mm
        return self.sheet_xy[0] + (p[0] - self.centre[0]) * self.scale, self.sheet_xy[1] + (p[1] - self.centre[1]) * self.scale  # scale and move

    def from_sheet(self, p: tuple[float, float]) -> tuple[float, float]:  # sheet mm back to model view coordinates (picking)
        return self.centre[0] + (p[0] - self.sheet_xy[0]) / self.scale, self.centre[1] + (p[1] - self.sheet_xy[1]) / self.scale  # inverse

    def sheet_box(self) -> tuple[float, float, float, float]:  # the view's extent on the sheet
        if self.clip:  # detail view: the circle
            cx, cy, r = self.clip  # circle
            (x0, y0), (x1, y1) = self.to_sheet((cx - r, cy - r)), self.to_sheet((cx + r, cy + r))  # corners
            return x0, y0, x1, y1  # box
        bx0, by0, bx1, by1 = self.proj.bbox()  # model box
        (x0, y0), (x1, y1) = self.to_sheet((bx0, by0)), self.to_sheet((bx1, by1))  # corners
        return x0, y0, x1, y1  # box


@dataclass  # plain record
class BuiltDrawing:  # the sheet plus where every view landed (the screen uses this for picking)
    sheet: Sheet2D  # primitives
    views: dict[str, PlacedView]  # by id
    scale: float  # sheet scale
    scale_text: str  # "1:2"
    limits: str = LIMITS  # honest limits


def format_scale(s: float) -> str:  # 0.5 -> "1:2", 2 -> "2:1"
    if s >= 1:  # enlargement
        return f"{s:g}:1"  # n:1
    return f"1:{1 / s:g}"  # 1:n


def fmt_len(value_mm: float, units: str) -> str:  # dimension text in the drawing units
    if units == "in":  # inches, three decimals (ASME Y14.5 style without a leading zero is optional; we keep it for clarity)
        return f"{value_mm / 25.4:.3f}"  # inches
    text = f"{value_mm:.2f}".rstrip("0").rstrip(".")  # millimetres without trailing zeros (ISO 129)
    return text or "0"  # never empty


def build(doc: DrawingDoc, shape, parts: list[tuple[str, object]] | None = None, bom_rows: list[dict] | None = None) -> BuiltDrawing:  # lay out and draw the whole sheet
    w, h = SHEETS[doc.sheet]  # sheet size
    sheet = Sheet2D(w, h)  # empty sheet
    tb_w, tb_h = (180.0, 40.0) if not doc.third_angle() else (178.0, 44.0)  # title block size
    frame = (20.0, 10.0, w - 10.0, h - 10.0)  # drawing frame: 20 mm filing margin on the left (ISO 5457)
    bom_h = (7.0 * (len(bom_rows or []) + 1)) if (doc.bom and bom_rows) else 0.0  # BOM table height
    projs: dict[str, tuple[Projection, tuple]] = {}  # view id -> (model projection, axes)
    for v in doc.views:  # project every base view (sections and details depend on their parents)
        if v.kind == "standard":  # plain view
            axes = view_axes(v.orientation)  # directions
            projs[v.id] = (project(shape, v.orientation, v.hidden_lines), axes)  # projection
    for v in doc.views:  # sections need their parent's axes
        if v.kind == "section":  # section view
            pax = projs[v.parent][1]  # parent directions
            n = pax[1] if v.vertical else pax[2]  # a vertical cutting line has the parent's sheet-right as its plane normal
            n = g.mul(n, -1.0) if v.flip else n  # look the other way
            view_x = pax[2] if v.vertical else pax[1]  # keep the parent's up (vertical line) or right (horizontal line) on the sheet
            view_x = g.unit(g.cross(view_x, n)) if v.vertical else view_x  # sheet-right of the section view, so its up matches the parent's up
            point = g.mul(n, v.offset * (-1.0 if v.flip else 1.0))  # a point on the plane (offset measured along the parent axis)
            projs[v.id] = (section(shape, point, n, view_x), view_axes((n, view_x)))  # projection
    scale = doc.scale or _auto_scale(doc, projs, frame, tb_h + bom_h)  # sheet scale
    placed: dict[str, PlacedView] = {}  # laid-out views
    _layout(doc, projs, placed, scale, frame, tb_w, tb_h + bom_h)  # positions
    for v in doc.views:  # details copy their parent's geometry, enlarged
        if v.kind == "detail" and v.parent in placed:  # detail view
            par = placed[v.parent]  # parent
            k = scale * (v.scale or 2.0)  # detail scale
            placed[v.id] = PlacedView(v, par.proj, par.axes, k, (v.cx, v.cy), (v.x or 0.0, v.y or 0.0), (v.cx, v.cy, v.radius))  # placement
    _place_details(doc, placed, frame, tb_w, tb_h + bom_h)  # find room for details
    for pv in placed.values():  # draw every view
        _draw_view(sheet, pv, doc)  # geometry, hatching, centre marks, labels
    _draw_section_lines(sheet, doc, placed)  # cutting lines and detail circles on parents
    if doc.auto_dimensions:  # overall sizes and hole callouts
        _auto_dimensions(sheet, doc, placed)  # dimensions
    for d in doc.dims:  # user dimensions
        if d.view in placed:  # view exists
            draw_dimension(sheet, placed[d.view], d, doc.units)  # draw it
    for f in doc.gdt:  # feature control frames
        if f.view in placed:  # view exists
            draw_gdt_frame(sheet, placed[f.view], f)  # draw it
    for dt in doc.datums:  # datum symbols
        if dt.view in placed:  # view exists
            draw_datum(sheet, placed[dt.view], dt)  # draw it
    if doc.balloons and parts and bom_rows:  # balloons on the first non-section view
        target = next((pv for pv in placed.values() if pv.spec.kind == "standard" and pv.spec.orientation == "Isometric"), None) or next(iter(placed.values()), None)  # isometric preferred
        if target:  # a view to balloon
            draw_balloons(sheet, target, parts, bom_rows, (frame[0] + 8, frame[1] + tb_h + bom_h + 8, frame[2] - 8, frame[3] - 8))  # balloons kept inside the frame
    _frame_and_title(sheet, doc, frame, tb_w, tb_h, format_scale(scale))  # border, zones and title block
    if doc.bom and bom_rows:  # BOM table
        draw_bom(sheet, bom_rows, frame[2] - tb_w, frame[1] + tb_h, tb_w, doc.third_angle())  # above the title block
    y = frame[1] + 3  # notes start low on the left
    for note in reversed(doc.notes + [f"Limits: {LIMITS}"]):  # notes, limits last
        for row in reversed(_wrap(note, int((frame[2] - frame[0] - tb_w - 10) / (0.6 * 2.5)))):  # wrapped
            sheet.text(frame[0] + 4, y, row, 2.5)  # one line
            y += 3.5  # next line up
    return BuiltDrawing(sheet, placed, scale, format_scale(scale))  # result


def _wrap(text: str, width: int) -> list[str]:  # wrap text to a width in characters
    rows, cur = [], ""  # result and current line
    for word in text.split():  # each word
        if cur and len(cur) + 1 + len(word) > width:  # line full
            rows.append(cur)  # keep
            cur = word  # start a new line
        else:  # room left
            cur = f"{cur} {word}".strip()  # add the word
    if cur:  # last line
        rows.append(cur)  # keep
    return rows  # lines


def _auto_scale(doc: DrawingDoc, projs, frame, reserved_h: float) -> float:  # biggest preferred scale that fits the base views in their grid cells
    fw, fh = frame[2] - frame[0], frame[3] - frame[1] - reserved_h  # usable area above the title block
    cells_w, cells_h = fw * 0.62 / 2.0, fh / 2.0  # 2 x 2 grid on the left 62 % (the right side is for the isometric, sections and details)
    if _single_view(doc):  # one pictorial view gets the whole sheet (assembly and exploded drawings)
        cells_w, cells_h = fw - 60.0, fh - 50.0  # room for balloons all round
    need = 0.0  # largest view extent
    for vid, (pr, _) in projs.items():  # each base view
        x0, y0, x1, y1 = pr.bbox()  # size
        need = max(need, (x1 - x0) / cells_w, (y1 - y0) / cells_h)  # how much it must shrink
    target = 1.0 / need * 0.8 if need else 1.0  # leave 20 % for dimensions
    for num, den in SCALES:  # largest first
        if num / den <= target:  # fits
            return num / den  # use it
    return SCALES[-1][0] / SCALES[-1][1]  # smallest


def _single_view(doc: DrawingDoc) -> bool:  # True when the sheet has just one projected view
    return len([v for v in doc.views if v.kind != "detail"]) == 1  # one view


def _layout(doc: DrawingDoc, projs, placed: dict, scale: float, frame, tb_w: float, reserved_h: float) -> None:  # place standard and section views
    fx0, fy0, fx1, fy1 = frame  # frame
    fy0 += reserved_h  # keep the title block and BOM clear
    gw = (fx1 - fx0) * 0.62  # grid width for the three main views
    col = [fx0 + gw * 0.25, fx0 + gw * 0.75]  # two grid columns
    row = [fy0 + (fy1 - fy0) * 0.25, fy0 + (fy1 - fy0) * 0.72]  # two grid rows (lower, upper)
    third = doc.third_angle()  # projection method
    slots = {"Front": (col[0], row[1] if not third else row[0]),  # first-angle: front at the top left; third-angle: front at the bottom left
             "Top": (col[0], row[0] if not third else row[1]),  # first-angle: top view below the front; third-angle: above it
             "Left": (col[1], row[1] if not third else row[0]), "Right": (col[1], row[1] if not third else row[0])}  # side view beside the front
    right_x = fx0 + gw + (fx1 - fx0 - gw) / 2  # right column for isometric and sections
    right_y = fy1 - 10  # top of the right column
    for v in doc.views:  # each projected view
        if v.id not in projs:  # details come later
            continue  # skip
        pr, axes = projs[v.id]  # geometry
        x0, y0, x1, y1 = pr.bbox()  # model box
        centre = ((x0 + x1) / 2, (y0 + y1) / 2)  # model centre
        k = scale * (v.scale or 1.0) if v.kind != "standard" or v.orientation == "Isometric" else scale  # main views share the sheet scale
        if v.x and v.y:  # placed by the user
            pos = (v.x, v.y)  # as chosen
        elif _single_view(doc):  # the only view: centre of the free area
            pos = ((fx0 + fx1) / 2, (fy0 + fy1) / 2)  # middle
        elif v.kind == "standard" and v.orientation in slots:  # grid slot
            pos = slots[v.orientation]  # grid
        else:  # isometric and sections stack down the right column
            hh = (y1 - y0) * k  # height on the sheet
            pos = (right_x, right_y - hh / 2 - 6)  # next free place
            right_y -= hh + 22  # move down
        placed[v.id] = PlacedView(v, pr, axes, k, centre, pos)  # placement
    _align_projected(doc, placed)  # line the views up along their projection lines


def _align_projected(doc: DrawingDoc, placed: dict) -> None:  # make the top view share the front view's x, and the side view share its y (projection lines)
    front = next((p for p in placed.values() if p.spec.kind == "standard" and p.spec.orientation == "Front" and not (p.spec.x and p.spec.y)), None)  # front view
    if not front:  # no front view
        return  # nothing to align
    for pv in placed.values():  # every other main view
        if pv is front or pv.spec.kind != "standard" or (pv.spec.x and pv.spec.y):  # skip the front view, sections and user-placed views
            continue  # skip
        if pv.spec.orientation in ("Top", "Bottom"):  # same x as the front view (the model x axis is shared)
            pv.centre = (front.centre[0], pv.centre[1])  # share the model x centre
            pv.sheet_xy = (front.sheet_xy[0], pv.sheet_xy[1])  # same sheet x
        elif pv.spec.orientation in ("Left", "Right"):  # same height as the front view (the model z axis is shared)
            pv.centre = (pv.centre[0], front.centre[1])  # share the model z centre
            pv.sheet_xy = (pv.sheet_xy[0], front.sheet_xy[1])  # same sheet y


def _place_details(doc: DrawingDoc, placed: dict, frame, tb_w: float, reserved_h: float) -> None:  # details without a position go to the lowest free spot of the right column
    taken = [pv.sheet_box() for pv in placed.values() if pv.spec.kind != "detail"]  # occupied boxes
    for pv in placed.values():  # each detail
        if pv.spec.kind != "detail" or (pv.spec.x and pv.spec.y):  # placed already
            continue  # skip
        r = pv.clip[2] * pv.scale  # radius on the sheet
        x = frame[2] - r - 12  # right edge of the frame
        y = frame[1] + reserved_h + r + 14  # just above the title block
        for _ in range(40):  # walk up until it does not overlap
            box = (x - r, y - r, x + r, y + r)  # its box
            if not any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in taken):  # free
                break  # found
            y += 8  # try higher
        pv.sheet_xy = (x, y)  # place it
        taken.append((x - r, y - r, x + r, y + r))  # now taken


def _draw_view(sheet: Sheet2D, pv: PlacedView, doc: DrawingDoc) -> None:  # one view's lines, circles, hatching, centre marks and label
    clip = pv.clip  # detail circle or None
    def emit(pl, layer):  # draw a polyline, clipped for detail views
        pieces = clip_to_circle(pl, *clip) if clip else [pl]  # clip
        for piece in pieces:  # each piece
            sheet.poly([pv.to_sheet(p) for p in piece], layer)  # draw
    for pl in pv.proj.hidden:  # hidden lines first (thin, dashed)
        emit(pl, "HIDDEN")  # draw
    for pl in pv.proj.visible:  # visible lines
        emit(pl, "VISIBLE")  # draw
    shown = {(round(x, 4), round(y, 4), round(r, 4)) for x, y, r, vis in pv.proj.circles if vis}  # visible circles
    for x, y, r, vis in pv.proj.circles:  # exact circles
        if not vis and (round(x, 4), round(y, 4), round(r, 4)) in shown:  # hidden copy of a visible circle (far end of a hole)
            continue  # skip
        layer = "VISIBLE" if vis else "HIDDEN"  # style
        if clip:  # detail: clip as a polyline
            emit(circle_points(x, y, r), layer)  # draw
        else:  # exact circle
            sx, sy = pv.to_sheet((x, y))  # centre
            sheet.circle(sx, sy, r * pv.scale, layer)  # draw
    if pv.proj.hatch_loops and pv.spec.kind == "section":  # section hatching
        for a, b in hatch_lines(pv.proj.hatch_loops, 3.0 / pv.scale):  # 3 mm on the sheet
            sheet.line(*pv.to_sheet(a), *pv.to_sheet(b), "HATCH")  # hatch line
    for x, y, r in pv.proj.centre_marks:  # centre marks on holes seen end-on
        if clip and (x - clip[0]) ** 2 + (y - clip[1]) ** 2 > clip[2] ** 2:  # outside a detail
            continue  # skip
        sx, sy = pv.to_sheet((x, y))  # centre on the sheet
        e = r * pv.scale + 2.0  # mark extends 2 mm past the circle
        sheet.line(sx - e, sy, sx + e, sy, "CENTER")  # horizontal centre line
        sheet.line(sx, sy - e, sx, sy + e, "CENTER")  # vertical centre line
    if clip:  # detail boundary
        sx, sy = pv.sheet_xy  # centre
        sheet.circle(sx, sy, clip[2] * pv.scale, "THIN")  # boundary circle
    x0, y0, x1, y1 = pv.sheet_box()  # where the view is
    label = ""  # caption under the view
    if pv.spec.kind == "section":  # section caption
        label = f"SECTION {pv.spec.label}-{pv.spec.label}"  # ISO and ASME wording
    elif pv.spec.kind == "detail":  # detail caption
        label = f"DETAIL {pv.spec.label} ({format_scale(pv.scale)})"  # with its scale
    elif pv.spec.orientation == "Isometric":  # isometric caption
        label = "ISOMETRIC VIEW"  # caption
    if label:  # draw it
        sheet.text((x0 + x1) / 2, min(y0, y1) - 7, label, 3.5, "centre")  # below the view


def _draw_section_lines(sheet: Sheet2D, doc: DrawingDoc, placed: dict) -> None:  # cutting lines with arrows and letters, detail circles with letters
    for v in doc.views:  # each view
        if v.parent not in placed or v.kind not in ("section", "detail"):  # only sections and details
            continue  # skip
        par = placed[v.parent]  # parent view
        x0, y0, x1, y1 = par.sheet_box()  # parent extent
        if v.kind == "detail":  # circle on the parent
            sx, sy = par.to_sheet((v.cx, v.cy))  # centre
            r = v.radius * par.scale  # radius on the sheet
            sheet.circle(sx, sy, r, "THIN")  # detail circle
            sheet.text(sx + r * 0.75 + 1.5, sy + r * 0.75 + 1.5, v.label, 5.0)  # its letter
            continue  # next view
        if v.vertical:  # cutting line up the parent view
            sx, _ = par.to_sheet((v.offset, 0.0))  # line position
            a, b = (sx, min(y0, y1) - 6), (sx, max(y0, y1) + 6)  # line ends past the view
            look = (1.0 if not v.flip else -1.0, 0.0)  # arrow direction: the viewing direction is opposite the kept side
            look = (-look[0], 0.0)  # arrows point towards the material that is kept
        else:  # cutting line across the parent view
            _, sy = par.to_sheet((0.0, v.offset))  # line position
            a, b = (min(x0, x1) - 6, sy), (max(x0, x1) + 6, sy)  # line ends past the view
            look = (0.0, -1.0 if not v.flip else 1.0)  # arrows towards the kept material
        sheet.line(*a, *b, "SECTION")  # chain line
        for end in (a, b):  # arrows and letters at both ends
            tip = (end[0] + look[0] * 1.0, end[1] + look[1] * 1.0)  # arrow tip
            tail = (end[0] - look[0] * 7.0, end[1] - look[1] * 7.0)  # arrow tail
            sheet.line(*tail, *end, "VISIBLE")  # shaft
            _arrowhead(sheet, tip, (look[0], look[1]), 3.5)  # head
            sheet.text(tail[0] - look[0] * 2 - (1.5 if look[1] else 0), tail[1] - look[1] * 5 - 1.5, v.label, 5.0, "centre")  # letter behind the arrow


# ---- dimensions ------------------------------------------------------------------------------------
def _arrowhead(sheet: Sheet2D, tip: tuple[float, float], direction: tuple[float, float], length: float = 3.0, layer: str = "DIM") -> None:  # filled arrowhead pointing along direction (ISO 129: 3 mm, 15 degree flank)
    dx, dy = direction  # direction
    n = math.hypot(dx, dy) or 1.0  # length
    dx, dy = dx / n, dy / n  # unit
    half = length * math.tan(math.radians(15))  # half width
    base = (tip[0] - dx * length, tip[1] - dy * length)  # base centre
    sheet.fill([tip, (base[0] - dy * half, base[1] + dx * half), (base[0] + dy * half, base[1] - dx * half)], layer)  # triangle


def _dim_line(sheet: Sheet2D, a: tuple[float, float], b: tuple[float, float], text: str, size: float = 3.5) -> None:  # dimension line with arrowheads at both ends and text above its middle
    sheet.line(*a, *b, "DIM")  # the line
    d = (b[0] - a[0], b[1] - a[1])  # direction a -> b
    if math.hypot(*d) < 1e-9:  # zero length
        return  # nothing more
    _arrowhead(sheet, b, d)  # arrow at b
    _arrowhead(sheet, a, (-d[0], -d[1]))  # arrow at a
    ang = math.degrees(math.atan2(d[1], d[0]))  # text angle
    if ang > 90.01 or ang < -89.99:  # keep text readable from the bottom or the right
        ang += 180.0 if ang < 0 else -180.0  # flip
    mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2  # middle
    nx, ny = -math.sin(math.radians(ang)), math.cos(math.radians(ang))  # text normal (above the line)
    sheet.text(mx + nx * 1.0, my + ny * 1.0, text, size, "centre", ang, "DIM")  # value


def linear_dimension(sheet: Sheet2D, p1: tuple[float, float], p2: tuple[float, float], kind: str, offset: float, text: str) -> None:  # linear dimension between two sheet points
    if kind == "horizontal":  # along x
        y = (max(p1[1], p2[1]) if offset >= 0 else min(p1[1], p2[1])) + offset  # dimension line height
        a, b = (p1[0], y), (p2[0], y)  # line ends
    elif kind == "vertical":  # along y
        x = (max(p1[0], p2[0]) if offset >= 0 else min(p1[0], p2[0])) + offset  # dimension line position
        a, b = (x, p1[1]), (x, p2[1])  # line ends
    else:  # aligned
        d = (p2[0] - p1[0], p2[1] - p1[1])  # direction
        n = math.hypot(*d) or 1.0  # length
        nx, ny = -d[1] / n, d[0] / n  # normal
        a, b = (p1[0] + nx * offset, p1[1] + ny * offset), (p2[0] + nx * offset, p2[1] + ny * offset)  # offset line
    for p, q in ((p1, a), (p2, b)):  # extension lines: 1 mm gap from the part, 2 mm past the dimension line
        d = (q[0] - p[0], q[1] - p[1])  # direction
        n = math.hypot(*d)  # length
        if n > 1.0:  # long enough to draw
            ux, uy = d[0] / n, d[1] / n  # unit
            sheet.line(p[0] + ux * 1.0, p[1] + uy * 1.0, q[0] + ux * 2.0, q[1] + uy * 2.0, "DIM")  # extension line
    _dim_line(sheet, a, b, text)  # the dimension line and its value


def measure(pv: PlacedView, d: DimSpec) -> float:  # the model value of a dimension (mm), from the view geometry
    if d.kind == "horizontal":  # along the view's right direction
        return abs(d.p2[0] - d.p1[0])  # model mm
    if d.kind == "vertical":  # along the view's up direction
        return abs(d.p2[1] - d.p1[1])  # model mm
    if d.kind == "aligned":  # straight distance
        return math.hypot(d.p2[0] - d.p1[0], d.p2[1] - d.p1[1])  # model mm
    if d.kind == "diameter":  # circle size
        return 2 * d.radius  # model mm
    return d.radius  # radius


def draw_dimension(sheet: Sheet2D, pv: PlacedView, d: DimSpec, units: str) -> None:  # a user dimension, value measured from the model
    value = measure(pv, d)  # model value
    text = fmt_len(value, units)  # formatted
    if d.kind in ("diameter", "radius"):  # leader dimension on a circle
        text = ("Ø" if d.kind == "diameter" else "R") + text + (f" {d.tolerance}" if d.tolerance else "")  # prefix
        cx, cy = pv.to_sheet(d.p1)  # circle centre on the sheet
        r = d.radius * pv.scale  # radius on the sheet
        ang = math.radians(45)  # leader at 45 degrees
        tip = (cx + r * math.cos(ang), cy + r * math.sin(ang))  # on the circle
        elbow = (tip[0] + d.offset * 0.7, tip[1] + d.offset * 0.7)  # leader bend
        sheet.line(*tip, *elbow, "DIM")  # leader
        sheet.line(*elbow, elbow[0] + text_width(text, 3.5) + 2, elbow[1], "DIM")  # shoulder
        _arrowhead(sheet, tip, (tip[0] - elbow[0], tip[1] - elbow[1]))  # arrow on the circle
        sheet.text(elbow[0] + 1, elbow[1] + 1, text, 3.5, "left", 0.0, "DIM")  # value
        return  # done
    if d.tolerance:  # tolerance after the value
        text += f" {d.tolerance}"  # appended
    linear_dimension(sheet, pv.to_sheet(d.p1), pv.to_sheet(d.p2), d.kind, d.offset, text)  # draw


def _auto_dimensions(sheet: Sheet2D, doc: DrawingDoc, placed: dict) -> None:  # overall sizes on the main views and one callout per hole size
    done_axes: set[str] = set()  # model axes already dimensioned
    for pv in placed.values():  # each main view
        if pv.spec.kind != "standard" or pv.spec.orientation == "Isometric":  # only orthographic main views
            continue  # skip
        x0, y0, x1, y1 = pv.proj.bbox()  # model box in the view
        right_axis = "xyz"[max(range(3), key=lambda k: abs(pv.axes[1][k]))]  # which model axis runs across
        up_axis = "xyz"[max(range(3), key=lambda k: abs(pv.axes[2][k]))]  # which model axis runs up
        if right_axis not in done_axes:  # width not shown yet
            linear_dimension(sheet, pv.to_sheet((x0, y0)), pv.to_sheet((x1, y0)), "horizontal", -10.0, fmt_len(x1 - x0, doc.units))  # below the view
            done_axes.add(right_axis)  # done
        if up_axis not in done_axes:  # height not shown yet
            linear_dimension(sheet, pv.to_sheet((x1, y0)), pv.to_sheet((x1, y1)), "vertical", 10.0, fmt_len(y1 - y0, doc.units))  # right of the view
            done_axes.add(up_axis)  # done
        groups: dict[float, list[tuple[float, float, float]]] = {}  # hole diameter -> centres
        for x, y, r in pv.proj.centre_marks:  # holes seen end-on in this view
            groups.setdefault(round(2 * r, 3), []).append((x, y, r))  # group by size
        for dia, holes in groups.items():  # one callout per size
            x, y, r = max(holes, key=lambda hh: (hh[0], hh[1]))  # the upper-right hole carries the callout
            count = f"{len(holes)}x " if len(holes) > 1 else ""  # "4x"
            text = f"{count}Ø{fmt_len(dia, doc.units)} THRU"  # callout (holes found here run along the view direction)
            cx, cy = pv.to_sheet((x, y))  # centre on the sheet
            rr = r * pv.scale  # radius on the sheet
            tip = (cx + rr * 0.7071, cy + rr * 0.7071)  # on the circle at 45 degrees
            elbow = (tip[0] + 8.0, tip[1] + 8.0)  # leader bend
            sheet.line(*tip, *elbow, "DIM")  # leader
            sheet.line(*elbow, elbow[0] + text_width(text, 3.5) + 2, elbow[1], "DIM")  # shoulder
            _arrowhead(sheet, tip, (tip[0] - elbow[0], tip[1] - elbow[1]))  # arrow
            sheet.text(elbow[0] + 1, elbow[1] + 1, text, 3.5, "left", 0.0, "DIM")  # callout


# ---- GD&T ------------------------------------------------------------------------------------
def gdt_symbol(sheet: Sheet2D, kind: str, x: float, y: float, s: float) -> None:  # draw a GD&T characteristic symbol in a box of size s at lower-left (x, y)
    c = (x + s / 2, y + s / 2)  # box centre
    q = s * 0.3  # symbol half size
    L = lambda x1, y1, x2, y2: sheet.line(c[0] + x1 * q, c[1] + y1 * q, c[0] + x2 * q, c[1] + y2 * q, "TEXT")  # noqa: E731  stroke in symbol units
    if kind == "straightness":  # single horizontal line
        L(-1, 0, 1, 0)  # line
    elif kind == "flatness":  # parallelogram
        sheet.poly([(c[0] - q, c[1] - q * 0.5), (c[0] + q * 0.5, c[1] - q * 0.5), (c[0] + q, c[1] + q * 0.5), (c[0] - q * 0.5, c[1] + q * 0.5)], "TEXT", True)  # shape
    elif kind == "circularity":  # circle
        sheet.circle(c[0], c[1], q, "TEXT")  # circle
    elif kind == "cylindricity":  # circle with two slanted tangents
        sheet.circle(c[0], c[1], q * 0.75, "TEXT")  # circle
        L(-1.1, -1, 0.1, 1)  # left slant
        L(-0.1, -1, 1.1, 1)  # right slant
    elif kind == "profile_line":  # open arc
        sheet.arc(c[0], c[1] - q * 0.5, q, 0, 180, "TEXT")  # arc
    elif kind == "profile_surface":  # closed arc
        sheet.arc(c[0], c[1] - q * 0.5, q, 0, 180, "TEXT")  # arc
        L(-1, -0.5, 1, -0.5)  # base
    elif kind == "perpendicularity":  # upside-down T
        L(-1, -1, 1, -1)  # base
        L(0, -1, 0, 1)  # upright
    elif kind == "angularity":  # angle mark
        L(-1, -1, 1, -1)  # base
        L(-1, -1, 0.8, 0.8)  # slant
    elif kind == "parallelism":  # two slanted lines
        L(-1, -1, -0.2, 1)  # first
        L(0.2, -1, 1, 1)  # second
    elif kind == "position":  # circle with a cross
        sheet.circle(c[0], c[1], q * 0.7, "TEXT")  # circle
        L(-1, 0, 1, 0)  # horizontal
        L(0, -1, 0, 1)  # vertical
    elif kind == "concentricity":  # two circles
        sheet.circle(c[0], c[1], q, "TEXT")  # outer
        sheet.circle(c[0], c[1], q * 0.5, "TEXT")  # inner
    elif kind == "symmetry":  # three lines, the middle one longer
        L(-0.6, 0.5, 0.6, 0.5)  # top
        L(-1, 0, 1, 0)  # middle
        L(-0.6, -0.5, 0.6, -0.5)  # bottom
    elif kind in ("circular_runout", "total_runout"):  # slanted arrow(s)
        tips = [(-0.6, 1)] if kind == "circular_runout" else [(-0.9, 1), (0.1, 1)]  # arrow tips
        for tx, ty in tips:  # each arrow
            L(tx + 0.9, -1, tx, ty)  # shaft
            _arrowhead(sheet, (c[0] + tx * q, c[1] + ty * q), (-0.9, 2.0), q * 0.8, "TEXT")  # head
        if kind == "total_runout":  # base line
            L(-0.2, -1, 1.2, -1)  # base
    else:  # unknown
        raise ValueError(f"Unknown GD&T characteristic {kind}")  # clear error


def gdt_text(f: GdtSpec) -> str:  # the frame as plain text, for lists and the assistant (for example "position | Ø0.1 M | A | B")
    tol = ("Ø" if f.diameter_zone else "") + fmt_len(f.tolerance, "mm") + (f" {f.modifier}" if f.modifier else "")  # tolerance cell
    return " | ".join([f.characteristic, tol, *f.datums])  # cells


def draw_gdt_frame(sheet: Sheet2D, pv: PlacedView, f: GdtSpec) -> None:  # feature control frame with a leader (ISO 1101 / ASME Y14.5 layout)
    if f.characteristic not in GDT_SYMBOLS:  # unknown symbol
        raise ValueError(f"Unknown GD&T characteristic {f.characteristic}")  # clear error
    h = 7.0  # frame height (2 x text height)
    tx, ty = pv.to_sheet(f.at)  # leader end on the feature
    x, y = tx + f.dx, ty + f.dy  # frame lower-left
    tol = ("Ø" if f.diameter_zone else "") + fmt_len(f.tolerance, "mm")  # tolerance text
    tol_w = text_width(tol, 3.5) + 4 + (6.0 if f.modifier else 0.0)  # tolerance cell width
    cells = [h, tol_w] + [h] * len(f.datums)  # cell widths
    total = sum(cells)  # frame width
    sheet.rect(x, y, total, h, "THIN")  # outer frame
    cx = x  # running cell edge
    for wcell in cells[:-1]:  # dividers
        cx += wcell  # next edge
        sheet.line(cx, y, cx, y + h, "THIN")  # divider
    gdt_symbol(sheet, f.characteristic, x, y, h)  # symbol cell
    sheet.text(x + h + 2, y + 2, tol, 3.5)  # tolerance
    if f.modifier:  # circled M or L
        mx = x + h + text_width(tol, 3.5) + 5.5  # its place
        sheet.circle(mx, y + h / 2, 2.2, "TEXT")  # circle
        sheet.text(mx, y + 2.2, f.modifier, 2.8, "centre")  # letter
    cx = x + h + tol_w  # first datum cell
    for letter in f.datums:  # datum cells
        sheet.text(cx + h / 2, y + 2, letter, 3.5, "centre")  # letter
        cx += h  # next cell
    sheet.line(x, y + h / 2, tx, ty, "THIN")  # leader from the frame to the feature
    _arrowhead(sheet, (tx, ty), (tx - x, ty - (y + h / 2)), 3.0, "THIN")  # arrow on the feature


def draw_datum(sheet: Sheet2D, pv: PlacedView, dt: DatumSpec) -> None:  # datum feature symbol: boxed letter joined to a filled triangle on the feature
    tx, ty = pv.to_sheet(dt.at)  # on the feature
    bx, by = tx + dt.dx, ty + dt.dy  # box centre
    s = 7.0  # box size
    sheet.rect(bx - s / 2, by - s / 2, s, s, "THIN")  # box
    sheet.text(bx, by - 1.75, dt.letter, 3.5, "centre")  # letter
    top = (bx, by + s / 2) if dt.dy < 0 else (bx, by - s / 2)  # box edge facing the feature
    sheet.line(*top, tx, ty, "THIN")  # connecting line
    d = (tx - top[0], ty - top[1])  # direction to the feature
    n = math.hypot(*d) or 1.0  # length
    ux, uy = d[0] / n, d[1] / n  # unit
    half = 1.75  # triangle half width
    sheet.fill([(tx + uy * half, ty - ux * half), (tx - uy * half, ty + ux * half), (tx - ux * 3.0, ty - uy * 3.0)], "THIN")  # filled datum triangle on the feature


# ---- balloons and BOM -----------------------------------------------------------------------------------
def draw_balloons(sheet: Sheet2D, pv: PlacedView, parts: list[tuple[str, object]], bom_rows: list[dict], bounds: tuple[float, float, float, float] | None = None) -> None:  # numbered balloons pointing at each BOM line's first part
    item_of = {}  # component name -> item number
    for row in bom_rows:  # each BOM line
        for name in row.get("components", []):  # its parts
            item_of[name] = row["item"]  # item number
    targets = []  # (item, sheet point)
    seen = set()  # one balloon per item
    for name, shape in parts:  # each placed part
        item = item_of.get(name)  # its item
        if item is None or item in seen:  # unknown or done
            continue  # skip
        seen.add(item)  # done
        targets.append((item, shape))  # point chosen below, once the view centre is known
    if not targets:  # nothing to balloon
        return  # done
    x0, y0, x1, y1 = pv.sheet_box()  # view extent
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2  # view centre
    targets = [(item, _outer_point(shape, pv, (cx, cy))) for item, shape in targets]  # leader ends on an outer corner of each part (likely visible)
    rad = max(x1 - x0, y1 - y0) / 2 + 12  # balloon ring radius
    placed: list[tuple[float, float]] = []  # balloon centres so far
    for item, (tx, ty) in sorted(targets, key=lambda t: math.atan2(t[1][1] - cy, t[1][0] - cx)):  # round the view in angle order
        ang = math.atan2(ty - cy, tx - cx) if (tx, ty) != (cx, cy) else math.pi / 2  # outward angle
        def spot(a: float) -> tuple[float, float]:  # balloon centre on the ring, kept inside the frame
            x, y = cx + rad * math.cos(a), cy + rad * math.sin(a)  # on the ring
            if bounds:  # clamp
                x, y = min(max(x, bounds[0]), bounds[2]), min(max(y, bounds[1]), bounds[3])  # inside
            return x, y  # spot
        bx, by = spot(ang)  # first try
        for _ in range(60):  # nudge round the ring until it does not touch another balloon
            if all(math.hypot(bx - px, by - py) > 11 for px, py in placed):  # clear
                break  # done
            ang += math.radians(6)  # move round
            bx, by = spot(ang)  # new spot
        placed.append((bx, by))  # taken
        r = 5.0  # balloon radius
        sheet.circle(bx, by, r, "THIN")  # balloon
        sheet.text(bx, by - 1.75, str(item), 3.5, "centre")  # item number
        d = (tx - bx, ty - by)  # leader direction
        n = math.hypot(*d) or 1.0  # length
        sheet.line(bx + d[0] / n * r, by + d[1] / n * r, tx, ty, "THIN")  # leader
        sheet.fill(circle_points(tx, ty, 0.6, n=8), "THIN")  # dot on the part


def _outer_point(shape, pv: PlacedView, centre: tuple[float, float]) -> tuple[float, float]:  # the part's corner furthest out from the view centre, in the direction of the part (sheet mm)
    from OCP.BRep import BRep_Tool  # vertex position
    from OCP.TopAbs import TopAbs_VERTEX  # vertex walking
    from OCP.TopExp import TopExp_Explorer  # walker
    from OCP.TopoDS import TopoDS  # casts
    lo, hi = g.occt_bbox(shape)  # part box
    mid = pv.to_sheet(to_view(g.mul(g.add(lo, hi), 0.5), pv.axes))  # part centre on the sheet
    d = (mid[0] - centre[0], mid[1] - centre[1])  # outward direction
    n = math.hypot(*d)  # length
    d = (d[0] / n, d[1] / n) if n > 1e-6 else (0.0, 1.0)  # unit (straight up for a part at the centre)
    best, score = mid, -1e18  # best corner so far
    exp = TopExp_Explorer(shape, TopAbs_VERTEX)  # every vertex
    count = 0  # cap the work on big parts
    while exp.More() and count < 400:  # each vertex
        p = g.static(BRep_Tool, "Pnt")(g.static(TopoDS, "Vertex")(exp.Current()))  # position
        q = pv.to_sheet(to_view((p.X(), p.Y(), p.Z()), pv.axes))  # on the sheet
        sc = (q[0] - centre[0]) * d[0] + (q[1] - centre[1]) * d[1]  # how far out
        if sc > score:  # further out
            best, score = q, sc  # keep
        exp.Next()  # next vertex
        count += 1  # counted
    return (best[0] * 0.85 + mid[0] * 0.15, best[1] * 0.85 + mid[1] * 0.15)  # just inside the corner, so the dot sits on the part


def draw_bom(sheet: Sheet2D, rows: list[dict], x: float, y: float, width: float, top_down: bool) -> None:  # parts list; ISO 7573 grows upward from the title block, ANSI lists top-down under a header
    cols = [("ITEM", 12), ("PART NUMBER", 42), ("DESCRIPTION", width - 12 - 42 - 28 - 12), ("MATERIAL", 28), ("QTY", 12)]  # columns and widths
    rh = 7.0  # row height
    order = list(rows)  # rows in item order
    lines = [None] + order if not top_down else order + [None]  # header at the bottom (ISO) or top (ANSI)
    if top_down:  # ANSI: header on top, item 1 under it
        lines = list(reversed(order)) + [None]  # drawn bottom-up, so reverse
    for i, row in enumerate(lines):  # each row, bottom up
        ry = y + i * rh  # row bottom
        sheet.rect(x, ry, width, rh, "THIN")  # row box
        cx = x  # running column edge
        for (name, cw), key in zip(cols, ("item", "part_no", "description", "material", "qty")):  # each cell
            text = name if row is None else str(row.get(key, ""))  # header or value
            max_chars = max(1, int((cw - 2) / (0.6 * 2.5)))  # what fits
            sheet.text(cx + 1.5, ry + 2.2, text[:max_chars], 2.5)  # cell text
            cx += cw  # next column
            if cx < x + width - 0.01:  # inner divider
                sheet.line(cx, ry, cx, ry + rh, "THIN")  # divider


# ---- frame and title block ------------------------------------------------------------------------------
def projection_symbol(sheet: Sheet2D, x: float, y: float, third_angle: bool) -> None:  # ISO 5456-2 projection method symbol (truncated cone) with lower-left at (x, y)
    h = 6.0  # symbol height
    cone = [(x, y + h * 0.25), (x + h * 1.2, y), (x + h * 1.2, y + h), (x, y + h * 0.75)]  # trapezoid: small end left, large end right
    circles_x = x - h * 0.9 if third_angle else x + h * 1.2 + h * 0.9  # third-angle draws the end view on the left, first-angle on the right
    sheet.poly(cone, "THIN", True)  # side view of the cone
    sheet.circle(circles_x, y + h / 2, h / 2, "THIN")  # large end
    sheet.circle(circles_x, y + h / 2, h / 4, "THIN")  # small end
    sheet.line(x - 1, y + h / 2, x + h * 1.2 + 1, y + h / 2, "CENTER")  # axis


def _frame_and_title(sheet: Sheet2D, doc: DrawingDoc, frame, tb_w: float, tb_h: float, scale_text: str) -> None:  # border with zone marks and the title block
    w, h = sheet.width, sheet.height  # sheet size
    x0, y0, x1, y1 = frame  # frame
    sheet.rect(x0, y0, x1 - x0, y1 - y0, "FRAME")  # drawing frame
    for k, xs in enumerate(_zones(x0, x1)):  # column zones along the top and bottom
        if k:  # divider
            sheet.line(xs, y1, xs, y1 + 5, "THIN")  # top tick
            sheet.line(xs, y0, xs, y0 - 5, "THIN")  # bottom tick
    for k, (a, b) in enumerate(zip(_zones(x0, x1), _zones(x0, x1)[1:])):  # column numbers
        sheet.text((a + b) / 2, y1 + 1.5, str(k + 1), 2.5, "centre")  # top number
    rows = _zones(y0, y1)  # row zones
    for k, (a, b) in enumerate(zip(rows, rows[1:])):  # row letters, A at the top
        letter = "ABCDEFGHJKLMNP"[len(rows) - 2 - k]  # letters count down from the top
        sheet.text(x0 - 5, (a + b) / 2 - 1, letter, 2.5, "centre")  # left letter
        sheet.text(x1 + 5, (a + b) / 2 - 1, letter, 2.5, "centre")  # right letter
    for xm in ((x0 + x1) / 2,):  # centring mark at the top and bottom (ISO 5457)
        sheet.line(xm, y1, xm, h - 2, "FRAME")  # top
        sheet.line(xm, y0, xm, 2, "FRAME")  # bottom
    tx, ty = x1 - tb_w, y0  # title block lower-left
    sheet.rect(tx, ty, tb_w, tb_h, "FRAME")  # outer box
    size_name = doc.sheet.split()[-1]  # "A3" or "B"
    if not doc.third_angle():  # ISO 7200 style: identification zone at the bottom right
        rows_y = [ty + 10, ty + 20, ty + 30]  # row lines
        for ry in rows_y:  # each row line
            sheet.line(tx, ry, tx + tb_w, ry, "THIN")  # line
        sheet.line(tx + 110, ty, tx + 110, ty + 30, "THIN")  # column line
        sheet.line(tx + 145, ty, tx + 145, ty + 20, "THIN")  # column line
        cells = [(tx, ty + 30, "Owner", doc.company), (tx, ty + 20, "Title", doc.title), (tx, ty + 10, "Material", doc.material or "-"), (tx, ty, "Drawing number", doc.number),  # left column
                 (tx + 110, ty + 20, "Created by", doc.drawn_by or "-"), (tx + 110, ty + 10, "Scale", scale_text), (tx + 145, ty + 10, "Size", size_name),  # right side
                 (tx + 110, ty, "Rev / Date", f"{doc.revision}  {doc.date}"), (tx + 145, ty, "Sheet", "1/1")]  # bottom right
        for cx, cy, label, value in cells:  # each field
            sheet.text(cx + 1.5, cy + 6.8, label, 1.8)  # small field name
            sheet.text(cx + 1.5, cy + 1.8, value[:60], 3.5 if label in ("Title", "Drawing number") else 2.8)  # value
        projection_symbol(sheet, tx + 155, ty + 22, False)  # first-angle symbol
        sheet.text(tx + 115, ty + 32, f"Dimensions in {'mm' if doc.units == 'mm' else 'inches'}. General tolerances {doc.general_tolerance}. Not certified.", 2.0)  # notes row
    else:  # ASME Y14.1 style block
        sheet.line(tx, ty + 12, tx + tb_w, ty + 12, "THIN")  # row line
        sheet.line(tx, ty + 24, tx + tb_w, ty + 24, "THIN")  # row line
        sheet.line(tx + 70, ty + 24, tx + 70, ty + tb_h, "THIN")  # tolerance block divider
        sheet.line(tx + 20, ty, tx + 20, ty + 12, "THIN")  # size cell
        sheet.line(tx + 130, ty, tx + 130, ty + 12, "THIN")  # number / rev divider
        sheet.line(tx + 150, ty, tx + 150, ty + 12, "THIN")  # rev / scale divider
        unit_word = "INCHES" if doc.units == "in" else "MILLIMETERS"  # unit wording
        tol = "±.01" if doc.units == "in" else "±0.25"  # default block tolerance
        for i, row in enumerate(["UNLESS OTHERWISE SPECIFIED", f"DIMENSIONS ARE IN {unit_word}", f"TOLERANCES: {tol}  ANGLES ±0.5°", "THIRD ANGLE PROJECTION", "NOT CERTIFIED"]):  # tolerance block text
            sheet.text(tx + 2, ty + tb_h - 4 - i * 3.4, row, 2.0)  # line
        projection_symbol(sheet, tx + 56, ty + 26, True)  # third-angle symbol
        sheet.text(tx + 72, ty + tb_h - 6, doc.company.upper(), 3.0)  # company
        sheet.text(tx + 72, ty + 28, (doc.title or "").upper()[:40], 3.5)  # title
        sheet.text(tx + 72, ty + 33.5, "TITLE", 1.8)  # label
        sheet.text(tx + 2, ty + 18, f"DRAWN {doc.drawn_by or '-'}   CHECKED {doc.checked_by or '-'}   DATE {doc.date or '-'}   MATERIAL {doc.material or '-'}", 2.2)  # people row
        for cx, label, value in ((tx, "SIZE", size_name), (tx + 20, "DWG NO", doc.number), (tx + 130, "REV", doc.revision), (tx + 150, "SCALE", scale_text)):  # bottom row
            sheet.text(cx + 1.5, ty + 8.5, label, 1.8)  # label
            sheet.text(cx + 1.5, ty + 2.5, value, 3.5)  # value
        sheet.text(tx + 152, ty + 14.5, "SHEET 1 OF 1", 2.2)  # sheet count


def _zones(a: float, b: float) -> list[float]:  # zone boundaries roughly every 50 mm (an even count, as ISO 5457 asks)
    n = max(2, int(round((b - a) / 50.0 / 2)) * 2)  # even number of zones
    return [a + (b - a) * i / n for i in range(n + 1)]  # boundaries


# ---- exports ---------------------------------------------------------------------------------------------
def to_svg(sheet: Sheet2D) -> str:  # SVG text in mm, y flipped so the drawing origin is lower-left
    H = sheet.height  # for flipping
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{sheet.width}mm" height="{H}mm" viewBox="0 0 {sheet.width} {H}">', '<rect width="100%" height="100%" fill="white"/>']  # root
    for it in sheet.items:  # each primitive
        lw, dash, _ = LAYERS.get(it[1], LAYERS["THIN"])  # style
        style = f'stroke="black" stroke-width="{lw}" fill="none"' + (f' stroke-dasharray="{",".join(str(d) for d in dash)}"' if dash else "")  # stroke style
        if it[0] == "line":  # line
            out.append(f'<line x1="{it[2]:.3f}" y1="{H - it[3]:.3f}" x2="{it[4]:.3f}" y2="{H - it[5]:.3f}" {style}/>')  # flipped y
        elif it[0] == "circle":  # circle
            out.append(f'<circle cx="{it[2]:.3f}" cy="{H - it[3]:.3f}" r="{it[4]:.3f}" {style}/>')  # flipped y
        elif it[0] == "arc":  # arc as a path (counter-clockwise on the drawing = clockwise in SVG's flipped y)
            x, y, r, a0, a1 = it[2:7]  # parts
            p0 = (x + r * math.cos(math.radians(a0)), H - (y + r * math.sin(math.radians(a0))))  # start
            p1 = (x + r * math.cos(math.radians(a1)), H - (y + r * math.sin(math.radians(a1))))  # end
            large = 1 if (a1 - a0) % 360 > 180 else 0  # long way round?
            out.append(f'<path d="M {p0[0]:.3f} {p0[1]:.3f} A {r:.3f} {r:.3f} 0 {large} 0 {p1[0]:.3f} {p1[1]:.3f}" {style}/>')  # arc path
        elif it[0] == "fill":  # filled polygon
            pts = " ".join(f"{x:.3f},{H - y:.3f}" for x, y in it[2])  # points
            out.append(f'<polygon points="{pts}" fill="black" stroke="none"/>')  # filled
        elif it[0] == "text":  # text
            x, y, text, size, align, angle = it[2:8]  # parts
            anchor = {"left": "start", "centre": "middle", "right": "end"}[align]  # alignment
            t = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # escape
            rot = f' transform="rotate({-angle:.2f} {x:.3f} {H - y:.3f})"' if angle else ""  # rotation
            out.append(f'<text x="{x:.3f}" y="{H - y:.3f}" font-size="{size}" font-family="DejaVu Sans, Arial, sans-serif" text-anchor="{anchor}" fill="black"{rot}>{t}</text>')  # text
    out += ["</svg>", ""]  # close
    return "\n".join(out)  # text


def _dxf_text(text: str) -> str:  # DXF R12 control codes for the symbols drawings use
    return text.replace("Ø", "%%c").replace("±", "%%p").replace("°", "%%d")  # diameter, plus-minus and degree


def to_dxf(sheet: Sheet2D) -> str:  # DXF R12 ASCII with layers and line types (opens in LibreCAD, QCAD, FreeCAD, DraftSight and most CAD tools)
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", "4", "9", "$LTSCALE", "40", "1.0", "0", "ENDSEC"]  # header: R12, millimetres
    out += ["0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LTYPE", "70", "3"]  # line type table
    out += ["0", "LTYPE", "2", "CONTINUOUS", "70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0.0"]  # solid
    out += ["0", "LTYPE", "2", "DASHED", "70", "0", "3", "__ __ __", "72", "65", "73", "2", "40", "4.5", "49", "3.0", "49", "-1.5"]  # dashed (hidden lines)
    out += ["0", "LTYPE", "2", "CENTER", "70", "0", "3", "____ _ ____", "72", "65", "73", "4", "40", "12.5", "49", "8.0", "49", "-1.5", "49", "1.5", "49", "-1.5"]  # chain (centre lines)
    out += ["0", "ENDTAB", "0", "TABLE", "2", "LAYER", "70", str(len(LAYERS))]  # layer table
    for name, (_, dash, colour) in LAYERS.items():  # each layer
        ltype = "CONTINUOUS" if not dash else ("DASHED" if len(dash) == 2 else "CENTER")  # its line type
        out += ["0", "LAYER", "2", name, "70", "0", "62", str(colour), "6", ltype]  # layer
    out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]  # entities
    for it in sheet.items:  # each primitive
        layer = it[1]  # layer name
        if it[0] == "line":  # LINE
            out += ["0", "LINE", "8", layer, "10", f"{it[2]:.4f}", "20", f"{it[3]:.4f}", "11", f"{it[4]:.4f}", "21", f"{it[5]:.4f}"]  # line
        elif it[0] == "circle":  # CIRCLE
            out += ["0", "CIRCLE", "8", layer, "10", f"{it[2]:.4f}", "20", f"{it[3]:.4f}", "40", f"{it[4]:.4f}"]  # circle
        elif it[0] == "arc":  # ARC (counter-clockwise, degrees)
            out += ["0", "ARC", "8", layer, "10", f"{it[2]:.4f}", "20", f"{it[3]:.4f}", "40", f"{it[4]:.4f}", "50", f"{it[5]:.4f}", "51", f"{it[6]:.4f}"]  # arc
        elif it[0] == "fill":  # SOLID (three or four corners; DXF orders the fourth corner before the third)
            pts = it[2][:4] if len(it[2]) <= 4 else it[2][:3]  # corners (larger polygons such as dots are reduced to a triangle)
            p = pts + [pts[-1]] * (4 - len(pts))  # pad to four
            order = [p[0], p[1], p[3], p[2]]  # DXF corner order
            out += ["0", "SOLID", "8", layer] + [v for k, (x, y) in enumerate(order) for v in (str(10 + k), f"{x:.4f}", str(20 + k), f"{y:.4f}")]  # solid
        elif it[0] == "text":  # TEXT with alignment
            x, y, text, size, align, angle = it[2:8]  # parts
            h_just = {"left": 0, "centre": 1, "right": 2}[align]  # horizontal justification
            out += ["0", "TEXT", "8", layer, "10", f"{x:.4f}", "20", f"{y:.4f}", "40", f"{size}", "1", _dxf_text(text), "50", f"{angle:.3f}", "72", str(h_just)]  # text
            if h_just:  # aligned text needs the alignment point too
                out += ["11", f"{x:.4f}", "21", f"{y:.4f}"]  # alignment point
    out += ["0", "ENDSEC", "0", "EOF", ""]  # end
    return "\n".join(out)  # text


def to_pdf(sheets: list[Sheet2D], path: Path) -> Path:  # vector PDF, one page per sheet, written by Axiom's own small PDF writer (no Qt needed)
    from .cad_pdf import write_pdf  # PDF writer
    return write_pdf(sheets, LAYERS, Path(path))  # write
