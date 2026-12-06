"""Drawing of reference geometry (planes as thin translucent quads, axes as lines, points as dots) on top of a MeshView. Kept apart from mesh_view.py: the view only calls paint_refs() with the items in view.ref_overlays."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtCore import QPointF  # points
from PySide6.QtGui import QColor, QPen, QPolygonF  # drawing

PLANE_COLOUR = "#3B82F6"  # reference plane tint
AXIS_COLOUR = "#E07B00"  # reference axis
POINT_COLOUR = "#B1008F"  # reference point


def overlay_for(refs, extent: float) -> list[dict]:  # drawable items for a RefSet; extent = size of the quad side and axis length in mm
    from ..engines.refgeom import _add, _mul  # vector helpers
    items = []  # result
    h = extent / 2  # half side
    for pl in refs.planes:  # each user plane
        corners = [pl.to_world(u, v) for u, v in ((-h, -h), (h, -h), (h, h), (-h, h))]  # quad around the origin
        items.append({"kind": "plane", "name": pl.name, "corners": corners})  # plane
    for ax in refs.axes:  # each axis
        items.append({"kind": "axis", "name": ax.name, "a": _add(ax.origin, _mul(ax.direction, -h)), "b": _add(ax.origin, _mul(ax.direction, h))})  # line segment
    for pt in refs.points:  # each point
        items.append({"kind": "point", "name": pt.name, "p": pt.p})  # dot
    return items  # list


def paint_refs(view, painter, centre, cx: float, cy: float, scale: float) -> None:  # draw view.ref_overlays; same projection as the bodies
    items = getattr(view, "ref_overlays", None)  # nothing set: nothing drawn
    if not items:  # empty
        return  # done
    proj = lambda p: view._project(tuple(p[i] - centre[i] for i in range(3)), cx, cy, scale)  # world mm -> screen x, y, depth
    for it in items:  # each item
        if it["kind"] == "plane":  # translucent quad with outline
            pts = [proj(p) for p in it["corners"]]  # corners
            col = QColor(PLANE_COLOUR)  # tint
            fill = QColor(col)  # fill copy
            fill.setAlpha(45)  # see-through
            painter.setPen(QPen(col, 1.4))  # outline
            painter.setBrush(fill)  # fill
            painter.drawPolygon(QPolygonF([QPointF(p[0], p[1]) for p in pts]))  # quad
            painter.drawText(QPointF(pts[2][0] - 40, pts[2][1] - 4), it["name"])  # label at a corner
        elif it["kind"] == "axis":  # line
            a, b = proj(it["a"]), proj(it["b"])  # ends
            painter.setPen(QPen(QColor(AXIS_COLOUR), 1.8))  # axis colour
            painter.drawLine(QPointF(a[0], a[1]), QPointF(b[0], b[1]))  # line
            painter.drawText(QPointF(b[0] + 3, b[1] - 3), it["name"])  # label
        else:  # point
            q = proj(it["p"])  # position
            painter.setPen(QPen(QColor(POINT_COLOUR), 1))  # outline
            painter.setBrush(QColor(POINT_COLOUR))  # fill
            painter.drawEllipse(QPointF(q[0], q[1]), 3.5, 3.5)  # dot
            painter.drawText(QPointF(q[0] + 6, q[1] - 4), it["name"])  # label
