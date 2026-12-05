"""Simple line icons drawn in code for the CAD ribbon (Axiom's own drawings; no icons from other products)."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import QPointF, QRectF, Qt  # geometry
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF  # drawing


def _box(p: QPainter, x: float, y: float, w: float, h: float, d: float) -> None:  # small isometric box
    front = QPolygonF([QPointF(x, y + d), QPointF(x + w, y + d), QPointF(x + w, y + d + h), QPointF(x, y + d + h)])  # front face
    top = QPolygonF([QPointF(x, y + d), QPointF(x + d, y), QPointF(x + w + d, y), QPointF(x + w, y + d)])  # top face
    side = QPolygonF([QPointF(x + w, y + d), QPointF(x + w + d, y), QPointF(x + w + d, y + h), QPointF(x + w, y + d + h)])  # side face
    for poly in (front, top, side):  # each face
        p.drawPolygon(poly)  # draw


def make_icon(kind: str, colour: str = "#4F8EF7", size: int = 32) -> QIcon:  # one icon by kind
    pix = QPixmap(size, size)  # canvas
    pix.fill(Qt.transparent)  # clear
    p = QPainter(pix)  # painter
    p.setRenderHint(QPainter.Antialiasing, True)  # smooth
    s = size / 32.0  # scale from the 32 px design grid
    p.scale(s, s)  # use the grid
    ink = QColor(colour)  # main colour
    fill = QColor(colour)  # face colour
    fill.setAlpha(70)  # light fill
    p.setPen(QPen(ink, 1.6))  # outline
    p.setBrush(fill)  # faces
    if kind == "extrude":  # box with an up arrow
        _box(p, 5, 13, 14, 10, 6)  # box
        p.drawLine(QPointF(15, 12), QPointF(15, 3))  # arrow shaft
        p.drawPolygon(QPolygonF([QPointF(11, 7), QPointF(15, 2), QPointF(19, 7)]))  # arrow head
    elif kind == "cut":  # box with a notch
        _box(p, 4, 10, 18, 12, 6)  # box
        p.setBrush(QColor("#ffffff"))  # hole colour
        p.drawRect(QRectF(9, 18, 7, 8))  # notch
    elif kind == "revolve":  # profile and turning arrow
        p.drawRect(QRectF(13, 6, 6, 20))  # profile
        p.setBrush(Qt.NoBrush)  # line only
        p.drawArc(QRectF(4, 10, 24, 12), 200 * 16, 300 * 16)  # turning arc
    elif kind in ("sweep", "loft"):  # curved path between two profiles
        path = QPainterPath(QPointF(5, 24))  # start
        path.cubicTo(QPointF(10, 4), QPointF(22, 28), QPointF(27, 8))  # curve
        p.setBrush(Qt.NoBrush)  # line only
        p.drawPath(path)  # path
        p.setBrush(fill)  # faces
        p.drawEllipse(QRectF(2, 21, 7, 7))  # start profile
        p.drawRect(QRectF(24, 4, 6, 6) if kind == "loft" else QRectF(24, 5, 6, 6))  # end profile
    elif kind == "hole":  # plate with holes
        _box(p, 4, 12, 18, 8, 6)  # plate
        p.setBrush(QColor("#ffffff"))  # hole colour
        p.drawEllipse(QRectF(9, 14, 5, 3))  # hole 1
        p.drawEllipse(QRectF(17, 14, 5, 3))  # hole 2
    elif kind == "fillet":  # rounded corner
        path = QPainterPath(QPointF(5, 27))  # start
        path.lineTo(5, 15)  # up
        path.quadTo(5, 5, 15, 5)  # round corner
        path.lineTo(27, 5)  # across
        path.lineTo(27, 27)  # down
        path.closeSubpath()  # close
        p.drawPath(path)  # draw
    elif kind == "chamfer":  # cut corner
        p.drawPolygon(QPolygonF([QPointF(5, 27), QPointF(5, 13), QPointF(13, 5), QPointF(27, 5), QPointF(27, 27)]))  # shape
    elif kind == "pattern":  # grid of small boxes
        for x in (4, 13, 22):  # columns
            for y in (6, 17):  # rows
                p.drawRect(QRectF(x, y, 6, 6))  # one copy
    elif kind == "cpattern":  # copies round a circle
        p.setBrush(Qt.NoBrush)  # line only
        p.drawEllipse(QRectF(6, 6, 20, 20))  # circle
        p.setBrush(fill)  # faces
        for x, y in ((13, 2), (24, 13), (13, 24), (2, 13)):  # four copies
            p.drawRect(QRectF(x, y, 6, 6))  # one copy
    elif kind == "mirror":  # shape and its mirror
        p.drawPolygon(QPolygonF([QPointF(4, 24), QPointF(13, 6), QPointF(13, 24)]))  # left
        p.drawPolygon(QPolygonF([QPointF(28, 24), QPointF(19, 6), QPointF(19, 24)]))  # right
        p.setPen(QPen(ink, 1.2, Qt.DashLine))  # mirror line
        p.drawLine(QPointF(16, 3), QPointF(16, 29))  # line
    elif kind in ("shell", "rib", "draft"):  # hollow box
        _box(p, 4, 10, 18, 12, 6)  # outer
        p.setBrush(QColor("#ffffff"))  # inside
        p.drawRect(QRectF(7, 19, 12, 6))  # hollow
    elif kind == "plane":  # reference plane
        p.drawPolygon(QPolygonF([QPointF(3, 22), QPointF(11, 8), QPointF(29, 8), QPointF(21, 22)]))  # plane
    elif kind == "rebuild":  # circular arrow
        p.setBrush(Qt.NoBrush)  # line only
        p.drawArc(QRectF(6, 6, 20, 20), 40 * 16, 280 * 16)  # arc
        p.setBrush(ink)  # solid head
        p.drawPolygon(QPolygonF([QPointF(22, 3), QPointF(28, 9), QPointF(21, 11)]))  # head
    elif kind == "params":  # table
        p.drawRect(QRectF(4, 5, 24, 22))  # frame
        for y in (11, 17, 23):  # rows
            p.drawLine(QPointF(4, y), QPointF(28, y))  # row line
        p.drawLine(QPointF(14, 5), QPointF(14, 27))  # column line
    elif kind == "sketch":  # pencil on a plane
        p.drawPolygon(QPolygonF([QPointF(3, 24), QPointF(9, 14), QPointF(29, 14), QPointF(23, 24)]))  # plane
        p.setPen(QPen(ink, 2.4))  # thick pencil
        p.drawLine(QPointF(10, 20), QPointF(24, 4))  # pencil
    elif kind == "line":  # line with end points
        p.drawLine(QPointF(5, 26), QPointF(27, 6))  # line
        p.drawEllipse(QRectF(3, 24, 4, 4))  # start point
        p.drawEllipse(QRectF(25, 4, 4, 4))  # end point
    elif kind == "rect":  # rectangle
        p.drawRect(QRectF(5, 8, 22, 16))  # rectangle
    elif kind == "circle":  # circle with centre
        p.drawEllipse(QRectF(5, 5, 22, 22))  # circle
        p.drawEllipse(QRectF(15, 15, 2, 2))  # centre
    elif kind == "arc":  # arc
        p.setBrush(Qt.NoBrush)  # line only
        p.drawArc(QRectF(5, 8, 22, 22), 0, 180 * 16)  # arc
    elif kind == "spline":  # wavy curve
        path = QPainterPath(QPointF(3, 22))  # start
        path.cubicTo(QPointF(10, 2), QPointF(20, 30), QPointF(29, 9))  # curve
        p.setBrush(Qt.NoBrush)  # line only
        p.drawPath(path)  # draw
    elif kind == "dimension":  # dimension with arrows
        p.drawLine(QPointF(4, 8), QPointF(4, 26))  # extension left
        p.drawLine(QPointF(28, 8), QPointF(28, 26))  # extension right
        p.drawLine(QPointF(4, 17), QPointF(28, 17))  # dimension line
        p.setBrush(ink)  # solid arrows
        p.drawPolygon(QPolygonF([QPointF(4, 17), QPointF(9, 14), QPointF(9, 20)]))  # left arrow
        p.drawPolygon(QPolygonF([QPointF(28, 17), QPointF(23, 14), QPointF(23, 20)]))  # right arrow
    elif kind == "constraint":  # two parallel lines with a link
        p.drawLine(QPointF(5, 10), QPointF(27, 10))  # line 1
        p.drawLine(QPointF(5, 22), QPointF(27, 22))  # line 2
        p.setBrush(Qt.NoBrush)  # ring
        p.drawEllipse(QRectF(12, 12, 8, 8))  # link symbol
    elif kind in ("trim", "offset"):  # line with scissors-like cut
        p.drawLine(QPointF(4, 16), QPointF(28, 16))  # line
        p.drawLine(QPointF(16, 6), QPointF(16, 26))  # crossing line
    elif kind == "component":  # box with plus
        _box(p, 4, 12, 14, 10, 6)  # box
        p.drawLine(QPointF(24, 4), QPointF(24, 12))  # plus vertical
        p.drawLine(QPointF(20, 8), QPointF(28, 8))  # plus horizontal
    elif kind == "mate":  # two parts touching
        p.drawRect(QRectF(4, 6, 12, 20))  # part 1
        p.drawRect(QRectF(16, 10, 12, 12))  # part 2
    elif kind == "pcb":  # green board
        board = QColor("#15803D")  # board colour
        p.setPen(QPen(board.darker(130), 1.6))  # outline
        p.setBrush(board)  # fill
        p.drawRect(QRectF(3, 9, 26, 14))  # board
        p.setBrush(QColor("#E5E7EB"))  # chips
        p.drawRect(QRectF(7, 12, 7, 6))  # chip
        p.drawRect(QRectF(18, 13, 6, 4))  # chip
    elif kind == "check":  # tick in a hole
        p.setBrush(Qt.NoBrush)  # ring
        p.drawEllipse(QRectF(4, 4, 24, 24))  # ring
        p.setPen(QPen(QColor("#2E9E44"), 2.6))  # green tick
        p.drawPolyline(QPolygonF([QPointF(10, 16), QPointF(14, 21), QPointF(23, 10)]))  # tick
    elif kind == "mass":  # weight
        p.drawPolygon(QPolygonF([QPointF(8, 12), QPointF(24, 12), QPointF(28, 27), QPointF(4, 27)]))  # body
        p.setBrush(Qt.NoBrush)  # ring
        p.drawEllipse(QRectF(12, 4, 8, 8))  # handle
    elif kind == "robot":  # wheel and arrow
        p.drawEllipse(QRectF(4, 12, 14, 14))  # wheel
        p.drawLine(QPointF(18, 10), QPointF(28, 10))  # arrow shaft
        p.drawPolygon(QPolygonF([QPointF(24, 6), QPointF(29, 10), QPointF(24, 14)]))  # head
    elif kind == "measure":  # ruler
        p.drawRect(QRectF(3, 11, 26, 10))  # ruler body
        for x in range(6, 28, 4):  # ticks
            p.drawLine(QPointF(x, 11), QPointF(x, 15 if x % 8 else 17))  # tick
    elif kind == "section":  # box cut by a plane
        _box(p, 4, 10, 18, 12, 6)  # box
        p.setPen(QPen(QColor("#D7263D"), 1.6))  # red plane
        p.drawLine(QPointF(14, 4), QPointF(14, 30))  # plane edge
    elif kind == "interference":  # two overlapping boxes
        p.drawRect(QRectF(4, 6, 16, 16))  # box 1
        p.drawRect(QRectF(12, 12, 16, 16))  # box 2
        p.setBrush(QColor("#D7263D"))  # overlap
        p.drawRect(QRectF(12, 12, 8, 10))  # overlap area
    elif kind == "export":  # box with arrow out
        _box(p, 3, 12, 14, 10, 5)  # box
        p.drawLine(QPointF(18, 10), QPointF(28, 4))  # arrow
        p.drawPolygon(QPolygonF([QPointF(23, 3), QPointF(29, 3), QPointF(27, 9)]))  # head
    elif kind == "stress":  # coloured bar
        for i, c in enumerate(("#1F5FD1", "#2E9E44", "#F2C14E", "#D7263D")):  # colour scale
            p.setBrush(QColor(c))  # band colour
            p.drawRect(QRectF(4 + i * 6, 8, 6, 16))  # band
    elif kind in ("drawing", "views", "detail", "exploded", "annotation"):  # sheet
        p.setBrush(QColor("#ffffff"))  # paper
        p.drawRect(QRectF(4, 4, 24, 24))  # sheet
        p.setBrush(fill)  # views
        if kind == "exploded":  # spread parts
            p.drawRect(QRectF(7, 18, 6, 6))  # part 1
            p.drawRect(QRectF(17, 8, 6, 6))  # part 2
        elif kind == "annotation":  # dimension line
            p.drawLine(QPointF(8, 16), QPointF(24, 16))  # line
        else:  # views
            p.drawRect(QRectF(7, 7, 8, 7))  # view 1
            p.drawRect(QRectF(7, 17, 8, 7))  # view 2
            p.drawRect(QRectF(18, 7, 6, 7))  # view 3
    elif kind == "library":  # books
        for x in (5, 12, 19):  # three books
            p.drawRect(QRectF(x, 6, 6, 20))  # book
    elif kind == "folder":  # folder
        p.drawPolygon(QPolygonF([QPointF(3, 9), QPointF(12, 9), QPointF(15, 12), QPointF(29, 12), QPointF(29, 26), QPointF(3, 26)]))  # folder
    elif kind == "appearance":  # colour ball
        for i, c in enumerate(("#D7263D", "#2E9E44", "#1F5FD1")):  # three colours
            p.setBrush(QColor(c))  # colour
            p.drawEllipse(QRectF(4 + i * 7, 8 + (i % 2) * 6, 12, 12))  # blob
    elif kind == "roadmap":  # checklist
        for i, y in enumerate((6, 14, 22)):  # three rows
            p.drawRect(QRectF(4, y, 6, 6))  # box
            p.drawLine(QPointF(13, y + 3), QPointF(28, y + 3))  # text line
            if i == 0:  # first is done
                p.drawLine(QPointF(5, y + 3), QPointF(9, y + 5))  # tick
    elif kind in ("tree", "propman", "config", "display"):  # left panel tab icons
        if kind == "tree":  # tree
            for y in (6, 14, 22):  # rows
                p.drawRect(QRectF(10 if y > 6 else 4, y, 6, 5))  # node
                p.drawLine(QPointF(18 if y > 6 else 12, y + 2), QPointF(28, y + 2))  # label
        elif kind == "propman":  # form
            for y in (6, 14, 22):  # rows
                p.drawLine(QPointF(4, y + 2), QPointF(12, y + 2))  # label
                p.drawRect(QRectF(15, y, 13, 5))  # field
        elif kind == "config":  # two variants
            _box(p, 3, 12, 9, 8, 4)  # variant 1
            _box(p, 16, 8, 9, 12, 4)  # variant 2
        else:  # display
            p.drawEllipse(QRectF(5, 5, 22, 22))  # globe
            p.drawLine(QPointF(5, 16), QPointF(27, 16))  # equator
    elif kind in ("fit", "views3d", "style", "hide"):  # heads-up toolbar
        if kind == "fit":  # magnifier
            p.setBrush(Qt.NoBrush)  # ring
            p.drawEllipse(QRectF(4, 4, 18, 18))  # lens
            p.drawLine(QPointF(19, 19), QPointF(28, 28))  # handle
        elif kind == "views3d":  # cube
            _box(p, 5, 10, 14, 14, 7)  # cube
        elif kind == "style":  # half shaded box
            _box(p, 5, 10, 14, 14, 7)  # box
        else:  # eye
            p.drawEllipse(QRectF(3, 10, 26, 12))  # eye
            p.setBrush(ink)  # pupil
            p.drawEllipse(QRectF(13, 13, 6, 6))  # pupil
    else:  # unknown kind
        p.drawRect(QRectF(6, 6, 20, 20))  # plain square
    p.end()  # finish
    return QIcon(pix)  # icon
