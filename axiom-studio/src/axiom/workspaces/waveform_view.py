"""Waveform viewer used by Circuit simulation and the oscilloscope: traces, log axis, Bode panes, two cursors, zoom."""  # module purpose

from __future__ import annotations  # allow modern type hints

import cmath  # phase of complex values
import math  # logs and rounding
from dataclasses import dataclass  # simple record

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen  # drawing
from PySide6.QtWidgets import QSizePolicy, QWidget  # base widget

from ..engines.spice import format_value, value_at  # engineering text and interpolation

TRACE_COLOURS = ("#4CC9F0", "#F8C46A", "#F472B6", "#7FE6A2", "#A78BFA", "#FB923C", "#E879F9", "#84CC16")  # trace palette on the dark canvas


@dataclass  # plain record
class Trace:  # one curve
    label: str  # legend text, e.g. "V(out)"
    x: list[float]  # x values
    y: list  # y values (complex for AC)
    colour: str = ""  # line colour (palette when empty)
    scale: float = 1.0  # divide y by this (scope volts/div)
    offset: float = 0.0  # add after scaling (scope position, in divisions)
    dashed: bool = False  # older runs drawn dashed for comparison


def _nice_ticks(lo: float, hi: float, count: int = 8, log: bool = False) -> list[float]:  # tick positions
    if log:  # decades on a log axis
        a, b = math.floor(math.log10(lo)), math.ceil(math.log10(hi))  # decade range
        return [10.0 ** k for k in range(a, b + 1) if lo <= 10.0 ** k <= hi]  # one tick per decade
    span = hi - lo  # range
    if span <= 0:  # flat
        return [lo]  # one tick
    raw = span / count  # rough step
    mag = 10 ** math.floor(math.log10(raw))  # power of ten
    step = min((m * mag for m in (1, 2, 5, 10)), key=lambda s: abs(s - raw))  # 1-2-5 step
    first = math.ceil(lo / step) * step  # first tick
    ticks = []  # result
    v = first  # running value
    while v <= hi + step * 1e-9:  # up to the top
        ticks.append(0.0 if abs(v) < step * 1e-9 else v)  # avoid -0.0
        v += step  # next
    return ticks  # tick values


class WaveformView(QWidget):  # the plot
    """Left click sets cursor A, right click cursor B, wheel zooms the x-axis, double click resets."""  # class purpose

    cursorsChanged = Signal()  # emitted when a cursor moves

    def __init__(self, parent: QWidget | None = None) -> None:  # build an empty plot
        super().__init__(parent)  # Qt setup
        self.setObjectName("WaveformView")  # name for tests and styling
        self.setMinimumHeight(220)  # usable size
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)  # grow with the window
        self.traces: list[Trace] = []  # curves
        self.log_x = False  # logarithmic x-axis (AC sweeps)
        self.bode = False  # complex traces drawn as dB and phase panes
        self.divisions: tuple[int, int] | None = None  # scope graticule (x divs, y divs) with fixed y range
        self.x_unit = "s"  # x-axis unit
        self.y_unit = "V"  # y-axis unit
        self.view: tuple[float, float] | None = None  # zoomed x range (None = all)
        self.cursor_a: float | None = None  # cursor A x position
        self.cursor_b: float | None = None  # cursor B x position
        self.message = "Run a simulation, then click a net or part to probe it."  # empty-plot hint

    # ------------------------------------------------------------------ data

    def set_traces(self, traces: list[Trace], log_x: bool = False, bode: bool = False, x_unit: str = "s", y_unit: str = "V") -> None:  # new data
        for i, tr in enumerate(traces):  # give each trace a colour
            if not tr.colour:  # none chosen
                tr.colour = TRACE_COLOURS[i % len(TRACE_COLOURS)]  # palette
        self.traces = traces  # store
        self.log_x, self.bode, self.x_unit, self.y_unit = log_x, bode, x_unit, y_unit  # axis settings
        self.view = None  # reset zoom
        self.update()  # repaint

    def x_range(self) -> tuple[float, float]:  # visible x range
        if self.view:  # zoomed
            return self.view  # zoomed range
        xs = [v for t in self.traces for v in (t.x[0], t.x[-1]) if t.x]  # first and last x of each trace
        if not xs:  # no data
            return (1.0, 10.0) if self.log_x else (0.0, 1.0)  # placeholder
        lo, hi = min(xs), max(xs)  # extremes
        if self.log_x:  # log axis must stay positive
            lo = max(lo, 1e-15)  # positive
        return (lo, hi if hi > lo else lo + 1.0)  # avoid zero width

    def _y_values(self, tr: Trace, pane: int) -> list[float]:  # values to draw in a pane
        if self.bode:  # dB or phase
            if pane == 0:  # magnitude pane
                return [20 * math.log10(abs(v)) if abs(v) > 0 else -400.0 for v in tr.y]  # dB
            return [math.degrees(cmath.phase(v)) if isinstance(v, complex) else 0.0 for v in tr.y]  # phase
        return [(v.real if isinstance(v, complex) else v) / tr.scale + tr.offset for v in tr.y]  # real values, scaled

    def _y_range(self, pane: int) -> tuple[float, float]:  # vertical range of a pane
        if self.divisions:  # scope: fixed graticule in divisions
            half = self.divisions[1] / 2  # half the divisions
            return (-half, half)  # centred
        lo_x, hi_x = self.x_range()  # visible x
        vals = []  # visible y values
        for tr in self.traces:  # each trace
            ys = self._y_values(tr, pane)  # its values
            vals += [y for x, y in zip(tr.x, ys) if lo_x <= x <= hi_x and math.isfinite(y) and y > -399]  # visible and finite
        if not vals:  # nothing visible
            return (-1.0, 1.0)  # placeholder
        lo, hi = min(vals), max(vals)  # extremes
        pad = (hi - lo) * 0.08 or max(abs(hi) * 0.1, 1e-12)  # margin
        return (lo - pad, hi + pad)  # padded range

    # ------------------------------------------------------------------ geometry

    def _panes(self) -> list[QRectF]:  # plot rectangles
        left, right, top, bottom = 70, 16, 24, 30  # margins for labels
        w = self.width() - left - right  # plot width
        h = self.height() - top - bottom  # plot height
        if self.bode:  # two stacked panes
            gap = 18  # space between them
            ph = (h - gap) * 0.6  # magnitude gets 60 %
            return [QRectF(left, top, w, ph), QRectF(left, top + ph + gap, w, h - ph - gap)]  # magnitude, phase
        return [QRectF(left, top, w, h)]  # one pane

    def _to_px(self, x: float, rect: QRectF) -> float:  # x value -> pixel
        lo, hi = self.x_range()  # visible range
        if self.log_x:  # log scale
            x = max(x, 1e-15)  # positive only
            f = (math.log10(x) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))  # fraction
        else:  # linear
            f = (x - lo) / (hi - lo)  # fraction
        return rect.left() + f * rect.width()  # pixel

    def _from_px(self, px: float) -> float:  # pixel -> x value
        rect = self._panes()[0]  # x mapping is the same in every pane
        lo, hi = self.x_range()  # visible range
        f = (px - rect.left()) / rect.width()  # fraction
        if self.log_x:  # log scale
            return 10 ** (math.log10(lo) + f * (math.log10(hi) - math.log10(lo)))  # value
        return lo + f * (hi - lo)  # value

    # ------------------------------------------------------------------ painting

    def paintEvent(self, _event) -> None:  # draw everything
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth lines
        p.fillRect(self.rect(), QColor("#0B0D11"))  # dark canvas in both themes
        p.setFont(QFont(self.font().family(), 8))  # small labels
        if not self.traces:  # nothing to show
            p.setPen(QColor("#A9B1BF"))  # muted text
            p.drawText(self.rect(), Qt.AlignCenter, self.message)  # hint
            return  # done
        for pane, rect in enumerate(self._panes()):  # each pane
            self._draw_pane(p, pane, rect)  # grid and traces
        self._draw_cursors(p)  # cursor lines
        self._draw_legend(p)  # trace names
        p.end()  # finish

    def _draw_pane(self, p: QPainter, pane: int, rect: QRectF) -> None:  # grid, labels and traces of one pane
        lo_y, hi_y = self._y_range(pane)  # vertical range
        grid = QPen(QColor("#2A3040"))  # grid colour
        p.setPen(grid)  # use it
        p.drawRect(rect)  # frame
        lo_x, hi_x = self.x_range()  # horizontal range
        if self.divisions:  # scope graticule
            xt = [lo_x + (hi_x - lo_x) * i / self.divisions[0] for i in range(self.divisions[0] + 1)]  # vertical lines
            yt = [lo_y + (hi_y - lo_y) * i / self.divisions[1] for i in range(self.divisions[1] + 1)]  # horizontal lines
        else:  # automatic ticks
            xt = _nice_ticks(lo_x, hi_x, 8, self.log_x)  # x ticks
            yt = _nice_ticks(lo_y, hi_y, 6)  # y ticks
        unit = ("dB" if pane == 0 else "°") if self.bode else ("div" if self.divisions else self.y_unit)  # y unit
        for x in xt:  # vertical grid lines
            px = self._to_px(x, rect)  # pixel
            p.setPen(grid)  # grid colour
            p.drawLine(QPointF(px, rect.top()), QPointF(px, rect.bottom()))  # line
            if pane == len(self._panes()) - 1:  # labels under the last pane only
                p.setPen(QColor("#A9B1BF"))  # label colour
                p.drawText(QPointF(px - 24, rect.bottom() + 14), format_value(x, self.x_unit, 3))  # label
        for y in yt:  # horizontal grid lines
            py = rect.bottom() - (y - lo_y) / (hi_y - lo_y) * rect.height()  # pixel
            p.setPen(grid)  # grid colour
            p.drawLine(QPointF(rect.left(), py), QPointF(rect.right(), py))  # line
            p.setPen(QColor("#A9B1BF"))  # label colour
            p.drawText(QRectF(0, py - 7, rect.left() - 4, 14), Qt.AlignRight | Qt.AlignVCenter, format_value(y, unit, 3))  # label
        p.save()  # clip traces to the pane
        p.setClipRect(rect)  # clip
        for tr in self.traces:  # each trace
            ys = self._y_values(tr, pane)  # values for this pane
            path = QPainterPath()  # polyline
            started = False  # first point flag
            step = max(1, len(tr.x) // int(max(rect.width() * 2, 1)))  # skip points beyond 2 per pixel
            for i in range(0, len(tr.x), step):  # each point
                y = ys[i]  # value
                if not math.isfinite(y):  # gap
                    started = False  # break the line
                    continue  # next
                pt = QPointF(self._to_px(tr.x[i], rect), rect.bottom() - (y - lo_y) / (hi_y - lo_y) * rect.height())  # pixel point
                if started:  # continue the line
                    path.lineTo(pt)  # segment
                else:  # start a new line
                    path.moveTo(pt)  # move
                    started = True  # started
            pen = QPen(QColor(tr.colour), 1.5)  # trace pen
            if tr.dashed or (self.bode and pane == 1):  # older runs and phase are dashed (shape, not only colour)
                pen.setStyle(Qt.DashLine)  # dashed
            p.setPen(pen)  # use it
            p.drawPath(path)  # draw
        p.restore()  # end clipping

    def _draw_cursors(self, p: QPainter) -> None:  # vertical cursor lines with labels
        for name, x in (("A", self.cursor_a), ("B", self.cursor_b)):  # both cursors
            if x is None:  # not placed
                continue  # skip
            pen = QPen(QColor("#E7EAF0"), 1, Qt.DashLine if name == "B" else Qt.SolidLine)  # A solid, B dashed
            p.setPen(pen)  # use it
            for rect in self._panes():  # every pane
                px = self._to_px(x, rect)  # pixel
                p.drawLine(QPointF(px, rect.top()), QPointF(px, rect.bottom()))  # line
            p.drawText(QPointF(self._to_px(x, self._panes()[0]) + 3, 14), name)  # label

    def _draw_legend(self, p: QPainter) -> None:  # trace names across the top
        x = 74  # start position
        for tr in self.traces:  # each trace
            p.setPen(QColor(tr.colour))  # its colour
            p.drawText(QPointF(x, 14), tr.label)  # its name
            x += p.fontMetrics().horizontalAdvance(tr.label) + 16  # next position

    # ------------------------------------------------------------------ mouse

    def mousePressEvent(self, event) -> None:  # place a cursor
        x = self._from_px(event.position().x())  # value under the mouse
        if event.button() == Qt.RightButton:  # right button
            self.cursor_b = x  # cursor B
        else:  # left button
            self.cursor_a = x  # cursor A
        self.cursorsChanged.emit()  # tell listeners
        self.update()  # repaint

    def wheelEvent(self, event) -> None:  # zoom the x-axis around the mouse
        lo, hi = self.x_range()  # visible range
        centre = self._from_px(event.position().x())  # zoom centre
        factor = 0.8 if event.angleDelta().y() > 0 else 1.25  # in or out
        if self.log_x:  # zoom in log space
            a, b, c = math.log10(lo), math.log10(hi), math.log10(max(centre, 1e-15))  # logs
            self.view = (10 ** (c - (c - a) * factor), 10 ** (c + (b - c) * factor))  # new range
        else:  # linear zoom
            self.view = (centre - (centre - lo) * factor, centre + (hi - centre) * factor)  # new range
        self.update()  # repaint

    def mouseDoubleClickEvent(self, _event) -> None:  # reset zoom
        self.view = None  # show everything
        self.update()  # repaint

    # ------------------------------------------------------------------ readout

    def cursor_readout(self) -> list[str]:  # text for the cursor panel
        lines = []  # result
        for tr in self.traces:  # each trace
            parts = [tr.label]  # trace name
            vals = {}  # cursor values
            for name, x in (("A", self.cursor_a), ("B", self.cursor_b)):  # both cursors
                if x is None or not tr.x:  # not placed
                    continue  # skip
                v = value_at(tr.x, tr.y, x)  # value at the cursor
                vals[name] = v  # keep
                if self.bode:  # show dB and phase
                    parts.append(f"{name}: {20 * math.log10(abs(v)) if abs(v) else -400:.2f} dB {math.degrees(cmath.phase(v)):.1f}° @ {format_value(x, self.x_unit)}")  # bode text
                else:  # plain value
                    parts.append(f"{name}: {format_value(v.real if isinstance(v, complex) else v, self.y_unit)} @ {format_value(x, self.x_unit)}")  # value text
            if len(vals) == 2 and not self.bode:  # both cursors: deltas
                dx = self.cursor_b - self.cursor_a  # x difference
                dy = (vals["B"] - vals["A"]).real if isinstance(vals["A"], complex) else vals["B"] - vals["A"]  # y difference
                parts.append(f"Δ {format_value(dy, self.y_unit)} over {format_value(dx, self.x_unit)}" + (f" (1/Δ = {format_value(1 / abs(dx), 'Hz')})" if dx else ""))  # deltas
            lines.append("  ".join(parts))  # one line per trace
        return lines  # all lines
