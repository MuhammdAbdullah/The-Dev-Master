"""Manufacturing drawings from real geometry: hidden-line projection of an OpenCASCADE solid into front, top and left views (first-angle), visible edges solid, hidden edges dashed, overall dimensions and hole diameters. Produces the same Sheet the bounding-box drawings use."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from .features import _edges, bbox  # shared helpers
from .manufacturing import Sheet, dimension, frame_and_title_block  # sheet primitives

LIMITS_HLR = ("Hidden-line projection of the exact solid (first-angle). Dimensions are overall sizes and hole diameters only; no tolerances, sections or threads. "  # part 1
              "Not a certified manufacturing drawing.")  # part 2

# view name -> (direction toward the viewer, screen x direction); the screen y direction is their cross product
VIEWS = {"Front": ((0, -1, 0), (1, 0, 0)), "Top": ((0, 0, 1), (1, 0, 0)), "Left side": ((-1, 0, 0), (0, -1, 0))}  # first-angle views


def _polyline(edge, deflection: float = 0.05) -> list[tuple[float, float]]:  # an edge as 2D points (the projection lies in the z = 0 plane)
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve of an edge
    from OCP.GCPnts import GCPnts_TangentialDeflection  # discretiser
    curve = BRepAdaptor_Curve(edge)  # curve
    pts = GCPnts_TangentialDeflection(curve, 0.2, deflection)  # points along it
    return [(pts.Value(i).X(), pts.Value(i).Y()) for i in range(1, pts.NbPoints() + 1)]  # 2D points


def view_lines(shape, view: str) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]]]:  # (visible, hidden) polylines of one view, in mm
    normal, xdir = VIEWS[view]  # direction of sight
    return lines_for(shape, normal, xdir)  # project


def lines_for(shape, normal, xdir) -> tuple[list[list[tuple[float, float]]], list[list[tuple[float, float]]]]:  # (visible, hidden) polylines looking from `normal` toward the part, screen x along xdir
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    from OCP.HLRAlgo import HLRAlgo_Projector  # projection
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape  # hidden-line removal
    algo = HLRBRep_Algo()  # algorithm
    algo.Add(shape)  # the solid
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*normal), gp_Dir(*xdir))))  # look along the view direction
    algo.Update()  # prepare
    algo.Hide()  # remove hidden lines
    result = HLRBRep_HLRToShape(algo)  # extract edges
    visible, hidden = [], []  # results
    for names, out in ((("VCompound", "Rg1LineVCompound", "OutLineVCompound"), visible), (("HCompound", "Rg1LineHCompound", "OutLineHCompound"), hidden)):  # sharp, smooth and outline edges
        for name in names:  # each group
            comp = getattr(result, name)()  # edges of this kind
            if comp is None or comp.IsNull():  # none
                continue  # skip
            out.extend(_polyline(e) for e in _edges(comp))  # one polyline per edge
    return visible, hidden  # lines


def dashed(poly: list[tuple[float, float]], on: float = 3.0, off: float = 1.5) -> list[tuple[float, float, float, float]]:  # a polyline cut into dashes (sheet units)
    out, draw, left = [], True, on  # segments, pen state, length left in this dash or gap
    for (x1, y1), (x2, y2) in zip(poly, poly[1:]):  # each segment
        length = math.hypot(x2 - x1, y2 - y1)  # its length
        if length < 1e-9:  # degenerate
            continue  # skip
        pos = 0.0  # distance along this segment
        while pos < length - 1e-9:  # until the segment is used up
            step = min(left, length - pos)  # how far to go
            if draw:  # pen down
                a, b = pos / length, (pos + step) / length  # fractions
                out.append((x1 + (x2 - x1) * a, y1 + (y2 - y1) * a, x1 + (x2 - x1) * b, y1 + (y2 - y1) * b))  # dash
            pos += step  # move on
            left -= step  # used some of it
            if left <= 1e-9:  # pattern switches
                draw, left = not draw, (off if draw else on)  # gap or dash
    return out  # dashes


def hole_circles(shape) -> list[tuple[str, float, float, float]]:  # circular edges as (view, x, y, diameter) in that view's drawing coordinates
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve of an edge
    from OCP.GeomAbs import GeomAbs_Circle  # circle type
    found, seen = [], set()  # results and de-duplication
    for e in _edges(shape):  # each edge
        c = BRepAdaptor_Curve(e)  # curve
        if c.GetType() != GeomAbs_Circle:  # not a circle
            continue  # skip
        circ = c.Circle()  # circle
        d, p = circ.Axis().Direction(), circ.Location()  # axis and centre
        if abs(abs(d.Z()) - 1) < 1e-6:  # axis along z: seen in the top view
            view, x, y = "Top", p.X(), p.Y()  # top view coordinates
        elif abs(abs(d.Y()) - 1) < 1e-6:  # axis along y: seen in the front view
            view, x, y = "Front", p.X(), p.Z()  # front view coordinates
        elif abs(abs(d.X()) - 1) < 1e-6:  # axis along x: seen in the left view
            view, x, y = "Left side", -p.Y(), p.Z()  # left view coordinates
        else:  # tilted: not annotated
            continue  # skip
        key = (view, round(x, 3), round(y, 3), round(circ.Radius(), 3))  # same hole seen at both ends counts once
        if key not in seen:  # new
            seen.add(key)  # remember
            found.append((view, x, y, 2 * circ.Radius()))  # keep it
    return found  # circles


def part_drawing_from_shape(project: str, name: str, shape, number: str = "") -> Sheet:  # three-view drawing of a real solid
    x0, y0, z0, x1, y1, z1 = bbox(shape)  # overall extent
    sx, sy, sz = x1 - x0, y1 - y0, z1 - z0  # overall size
    sheet = Sheet(f"{name}", number or f"MFG-{name.upper()}")  # new sheet
    span = max(sx + sy, sy + sz, sx + sz)  # space needed by the views
    k = min(1.0, 220.0 / max(span, 1e-6))  # shrink big parts to fit
    nice = next((s for s in (1, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01) if s <= k), 0.01)  # standard scale
    sheet.scale = f"1:{round(1 / nice):d}" if nice < 1 else "1:1"  # stated scale
    a, b, c = sx * nice, sy * nice, sz * nice  # scaled sizes
    fx, fy = 60.0, 150.0  # front view corner
    origin = {"Front": (fx, fy), "Top": (fx, fy - 20 - b), "Left side": (fx + a + 30, fy)}  # lower-left corner of each view on the sheet
    bounds = {"Front": (x0, z0), "Top": (x0, y0), "Left side": (-y1, z0)}  # lower-left corner of each view in model mm
    def to_sheet(view: str, x: float, y: float) -> tuple[float, float]:  # model view coordinates -> sheet
        return (origin[view][0] + (x - bounds[view][0]) * nice, origin[view][1] + (y - bounds[view][1]) * nice)  # scaled and shifted
    for view in VIEWS:  # each view
        visible, hidden = view_lines(shape, view)  # lines
        for poly in visible:  # solid lines
            for (xa, ya), (xb, yb) in zip(poly, poly[1:]):  # each segment
                sheet.line(*to_sheet(view, xa, ya), *to_sheet(view, xb, yb))  # draw
        for poly in hidden:  # dashed lines
            for seg in dashed([to_sheet(view, x, y) for x, y in poly]):  # dashes in sheet units
                sheet.line(*seg)  # draw
        tx, ty = origin[view]  # label position
        height = {"Front": c, "Top": b, "Left side": c}[view]  # view height on the sheet
        sheet.text(tx, ty + height + 4 if view != "Top" else ty - 6, view, 3.5)  # label
    for view, hx, hy, dia in hole_circles(shape):  # hole diameters
        px, py = to_sheet(view, hx, hy)  # centre on the sheet
        sheet.text(px + dia * nice / 2 + 1.5, py, f"Ø{dia:g}", 3.0)  # note beside the hole
    dimension(sheet, fx, fy, fx + a, fy, -8, f"{sx:g}")  # width
    dimension(sheet, fx + a, fy, fx + a, fy + c, 8, f"{sz:g}")  # height
    dimension(sheet, fx, fy - 20 - b, fx, fy - 20, -8, f"{sy:g}")  # depth
    frame_and_title_block(sheet, project, LIMITS_HLR)  # border and title block
    return sheet  # finished
