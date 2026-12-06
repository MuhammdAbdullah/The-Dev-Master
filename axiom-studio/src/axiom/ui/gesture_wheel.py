"""Mouse-gesture wheel for a viewport: hold the right button and drag, a radial menu of 4 to 8 commands appears at the press point, release over a sector to run it. A right click without a drag is left alone (the normal shortcut menu)."""  # module purpose

from __future__ import annotations  # modern hints

import math  # angles
from typing import Callable  # callback type

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt  # core
from PySide6.QtGui import QColor, QFont, QPainter, QPen  # drawing
from PySide6.QtWidgets import QWidget  # overlay

RADIUS = 90  # outer radius in pixels
DEAD = 24  # inner radius: releasing inside it cancels
DRAG_START = 10  # pixels of right-drag before the wheel opens


def sector_at(dx: float, dy: float, count: int, dead: float = DEAD) -> int:  # which sector the offset (screen dx, dy) points into; -1 inside the dead zone. Sector 0 is centred straight up, then clockwise.
    if count < 1 or math.hypot(dx, dy) < dead:  # nothing or too close to the centre
        return -1  # none
    angle = math.degrees(math.atan2(dx, -dy)) % 360.0  # 0 = up, clockwise
    width = 360.0 / count  # sector size
    return int(((angle + width / 2) % 360.0) // width)  # nearest centre


class _Overlay(QWidget):  # the drawn wheel, a transparent child of the view
    def __init__(self, view: QWidget, labels: list[str]) -> None:  # build
        super().__init__(view)  # child of the viewport
        self.labels, self.hot, self.centre = labels, -1, QPointF(0, 0)  # state
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)  # the view keeps the mouse
        self.setGeometry(view.rect())  # cover it
        self.hide()  # closed

    def paintEvent(self, _event) -> None:  # draw sectors
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing, True)  # smooth
        n = len(self.labels)  # sectors
        width = 360.0 / n  # sector size
        box = QRectF(self.centre.x() - RADIUS, self.centre.y() - RADIUS, 2 * RADIUS, 2 * RADIUS)  # outer circle
        p.setFont(QFont(p.font().family(), 8))  # small text
        for i, label in enumerate(self.labels):  # each sector
            start = 90 - (i * width + width / 2)  # Qt angles are counter-clockwise from 3 o'clock
            p.setPen(QPen(QColor("#1B1F27"), 1.5))  # outline
            p.setBrush(QColor("#4F8EF7") if i == self.hot else QColor(243, 244, 246, 235))  # active sector is blue (the text also changes weight)
            p.drawPie(box, int(start * 16), int(width * 16))  # sector
            mid = math.radians(i * width)  # centre direction, clockwise from up
            tx, ty = self.centre.x() + 0.62 * RADIUS * math.sin(mid), self.centre.y() - 0.62 * RADIUS * math.cos(mid)  # label point
            p.setPen(QColor("#FFFFFF") if i == self.hot else QColor("#1B1F27"))  # text colour
            p.drawText(QRectF(tx - 36, ty - 10, 72, 20), Qt.AlignCenter, label)  # label
        p.setBrush(QColor(243, 244, 246))  # hub
        p.setPen(QPen(QColor("#1B1F27"), 1.5))  # outline
        p.drawEllipse(self.centre, DEAD, DEAD)  # dead zone


class GestureWheel(QObject):  # event filter on the viewport
    def __init__(self, view: QWidget, commands: list[tuple[str, Callable[[], object]]]) -> None:  # commands: (label, function), 4 to 8
        super().__init__(view)  # owned by the view
        if not 4 <= len(commands) <= 8:  # keep the wheel readable
            raise ValueError("a gesture wheel needs 4 to 8 commands")  # refuse
        self.view, self.commands = view, commands  # inputs
        self.overlay = _Overlay(view, [c[0] for c in commands])  # drawing
        self.start: QPointF | None = None  # right press position
        self.active = False  # wheel open
        view.installEventFilter(self)  # listen

    def eventFilter(self, obj, event) -> bool:  # watch the right button
        t = event.type()  # kind
        if obj is not self.view:  # not ours
            return False  # ignore
        if t == QEvent.MouseButtonPress and event.button() == Qt.RightButton:  # maybe a gesture
            self.start, self.active = event.position(), False  # remember
            return False  # the view sees it too (a plain click still works)
        if self.start is not None and t == QEvent.MouseMove and event.buttons() & Qt.RightButton:  # dragging
            d = event.position() - self.start  # offset
            if not self.active and math.hypot(d.x(), d.y()) >= DRAG_START:  # open the wheel
                self.active = True  # open
                self.overlay.setGeometry(self.view.rect())  # cover
                self.overlay.centre = self.start  # at the press point
                self.overlay.show()  # visible
                self.overlay.raise_()  # on top
            if self.active:  # follow the cursor
                self.overlay.hot = sector_at(d.x(), d.y(), len(self.commands))  # sector
                self.overlay.update()  # repaint
                return True  # the view must not orbit
            return False  # small movement
        if t == QEvent.MouseButtonRelease and event.button() == Qt.RightButton and self.start is not None:  # end
            was_active, self.start = self.active, None  # reset
            self.active = False  # closed
            if not was_active:  # a click
                return False  # normal handling
            hot, self.overlay.hot = self.overlay.hot, -1  # chosen sector
            self.overlay.hide()  # close
            if hasattr(self.view, "_drag"):  # let the view drop its own drag state without handling the click
                self.view._drag = None  # stop any orbit
                self.view._press = None  # not a click
            if hot >= 0:  # a command chosen
                self.commands[hot][1]()  # run it
            return True  # swallowed (no context menu after a gesture)
        return False  # everything else
