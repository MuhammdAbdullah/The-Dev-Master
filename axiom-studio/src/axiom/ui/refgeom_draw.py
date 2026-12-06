"""Drawing of reference geometry (planes as translucent sheets, axes as lines, points as dots) in a MeshView. The pieces are handed to the view's own back-to-front sort (ref_faces), so a plane that passes through the part is hidden where the part is in front of it and shows where it is in front. Items are in the coordinates of the part and are moved by the same offset the part body is drawn with (the part is shown beside the chassis). Sheets are sized to the part. Labels are drawn on top (paint_refs)."""  # module purpose

from __future__ import annotations  # modern hints

import math  # geometry

from PySide6.QtCore import QPointF  # points
from PySide6.QtGui import QColor, QPen, QPolygonF  # drawing

PLANE_COLOUR = "#3B82F6"  # reference plane tint
BROKEN_COLOUR = "#D7263D"  # a plane or axis that lost its face
AXIS_COLOUR = "#E07B00"  # reference axis
POINT_COLOUR = "#B1008F"  # reference point
GRID = 6  # cells per plane side (each cell is sorted on its own)
SHEET_ALPHA = 55  # see-through
PART_KEY = "part"  # body key of the feature part


def overlay_for(refs, extent: float = 100.0) -> list[dict]:  # drawable items for a RefSet (frames, not corners: the view sizes and places them per paint)
    items = []  # result
    for pl in refs.planes:  # each user plane
        items.append({"kind": "plane", "name": pl.name, "origin": pl.origin, "x": pl.x, "y": pl.y, "normal": pl.normal, "broken": bool(pl.broken)})  # plane
    for ax in refs.axes:  # each axis
        items.append({"kind": "axis", "name": ax.name, "origin": ax.origin, "direction": ax.direction, "broken": bool(ax.broken)})  # line
    for pt in refs.points:  # each point
        items.append({"kind": "point", "name": pt.name, "p": pt.p, "broken": bool(pt.broken)})  # dot
    return items  # list


def _body_frame(view) -> tuple[tuple, tuple, float]:  # (offset the part is drawn with, centre of the part in part coordinates, size of the part); falls back to all bodies
    offset, pts = (0.0, 0.0, 0.0), []  # defaults
    chosen = [i for i, k in enumerate(getattr(view, "body_keys", [])) if k == PART_KEY]  # the part body
    for i in (chosen or range(len(view.bodies))):  # the part, else everything
        tris, _c, off = view.bodies[i]  # body
        if chosen:  # the offset of the part
            offset = tuple(off)  # same shift cad.py applied
        pts.extend(v for t in tris for v in t)  # vertices in body coordinates
    if not pts:  # nothing
        return offset, (0.0, 0.0, 0.0), 100.0  # default
    lo = [min(p[i] for p in pts) for i in range(3)]  # low corner
    hi = [max(p[i] for p in pts) for i in range(3)]  # high corner
    return offset, tuple((lo[i] + hi[i]) / 2 for i in range(3)), max(max(hi[i] - lo[i] for i in range(3)), 20.0)  # frame


def _thin(a, b, width: float, colour: QColor, uid: int, parts: int = 1) -> list[tuple]:  # a screen-space line from a to b (x, y, depth) as thin polygons, each sorted on its own
    dx, dy = b[0] - a[0], b[1] - a[1]  # direction on screen
    m = math.hypot(dx, dy) or 1.0  # length
    nx, ny = -dy / m * width / 2, dx / m * width / 2  # half width, square to the line
    out = []  # pieces
    for k in range(parts):  # each piece
        t0, t1 = k / parts, (k + 1) / parts  # fractions
        p0 = tuple(a[i] + (b[i] - a[i]) * t0 for i in range(3))  # start
        p1 = tuple(a[i] + (b[i] - a[i]) * t1 for i in range(3))  # end
        poly = QPolygonF([QPointF(p0[0] + nx, p0[1] + ny), QPointF(p1[0] + nx, p1[1] + ny), QPointF(p1[0] - nx, p1[1] - ny), QPointF(p0[0] - nx, p0[1] - ny)])  # quad
        out.append((uid - k * 100000, (p0[2] + p1[2]) / 2, poly, colour, None))  # same shape as the view's face tuples
    return out  # pieces


def ref_faces(view, centre, cx: float, cy: float, scale: float, eye) -> list[tuple]:  # (id, depth, polygon, colour, crease) tuples for the view's painter-sorted face list; ids are negative so they never match a body
    items = getattr(view, "ref_overlays", None)  # nothing set: nothing drawn
    if not items:  # empty
        return []  # done
    offset, pc, size = _body_frame(view)  # where the part is drawn and how big
    proj = lambda p: view._project(tuple(p[i] + offset[i] - centre[i] for i in range(3)), cx, cy, scale, eye)  # part coordinates -> screen x, y, depth
    half = size * 0.75  # sheet half side: a bit bigger than the part
    out, uid = [], -1  # result and running id
    view._ref_labels = []  # (text, x, y) drawn after the faces
    for it in items:  # each item
        bad = it.get("broken")  # lost its source
        if it["kind"] == "plane":  # translucent sheet
            o, x, y, n = it["origin"], it["x"], it["y"], it["normal"]  # frame
            d = sum((pc[i] - o[i]) * n[i] for i in range(3))  # distance of the part centre from the plane
            c = tuple(pc[i] - n[i] * d for i in range(3))  # part centre projected onto the plane
            col = QColor(BROKEN_COLOUR if bad else PLANE_COLOUR)  # tint
            fill = QColor(col)  # fill copy
            fill.setAlpha(SHEET_ALPHA)  # see-through
            pt = lambda u, v: tuple(c[i] + u * x[i] + v * y[i] for i in range(3))  # sheet point
            step = 2 * half / GRID  # cell side
            for gi in range(GRID):  # each cell
                for gj in range(GRID):  # each cell
                    u0, v0 = -half + gi * step, -half + gj * step  # corner
                    s = [proj(pt(u, v)) for u, v in ((u0, v0), (u0 + step, v0), (u0 + step, v0 + step), (u0, v0 + step))]  # projected
                    out.append((uid, sum(q[2] for q in s) / 4, QPolygonF([QPointF(q[0], q[1]) for q in s]), fill, None))  # one cell
                    uid -= 1  # next id
            corners = [proj(pt(u, v)) for u, v in ((-half, -half), (half, -half), (half, half), (-half, half))]  # outline
            for k in range(4):  # each side
                out += _thin(corners[k], corners[(k + 1) % 4], 1.6, col, uid, GRID)  # outline pieces
                uid -= 1  # next id (pieces use ids offset by multiples of 100000)
            view._ref_labels.append((it["name"] + (" (BROKEN)" if bad else ""), corners[2][0] - 40, corners[2][1] - 4, col))  # label
        elif it["kind"] == "axis":  # line through the part
            o, d = it["origin"], it["direction"]  # line
            t0 = sum((pc[i] - o[i]) * d[i] for i in range(3))  # where the part centre falls along the axis
            a = proj(tuple(o[i] + d[i] * (t0 - half) for i in range(3)))  # one end
            b = proj(tuple(o[i] + d[i] * (t0 + half) for i in range(3)))  # other end
            col = QColor(BROKEN_COLOUR if bad else AXIS_COLOUR)  # colour
            out += _thin(a, b, 2.2, col, uid, 24)  # pieces
            uid -= 1  # next id
            view._ref_labels.append((it["name"] + (" (BROKEN)" if bad else ""), b[0] + 3, b[1] - 3, col))  # label
        else:  # point: a small octagon
            q = proj(it["p"])  # position
            col = QColor(BROKEN_COLOUR if bad else POINT_COLOUR)  # colour
            poly = QPolygonF([QPointF(q[0] + 4 * math.cos(k * math.pi / 4), q[1] + 4 * math.sin(k * math.pi / 4)) for k in range(8)])  # dot
            out.append((uid, q[2], poly, col, None))  # one piece
            uid -= 1  # next id
            view._ref_labels.append((it["name"], q[0] + 6, q[1] - 4, col))  # label
    return out  # pieces


def paint_refs(view, painter, centre=None, cx: float = 0.0, cy: float = 0.0, scale: float = 1.0) -> None:  # names of the reference items, on top (the shapes were drawn in the sorted face list)
    for text, x, y, col in getattr(view, "_ref_labels", []):  # collected by ref_faces
        painter.setPen(QPen(col, 1))  # colour
        painter.drawText(QPointF(x, y), text)  # label
