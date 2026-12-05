"""Plot widgets for the Analysis and SI/EMC workspaces: colour result map with legend and probe, line plot and eye plot."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # log scales

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry and signals
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen  # drawing
from PySide6.QtWidgets import QWidget  # base widget

COLOUR_STOPS = ((0.0, "#30123b"), (0.2, "#4662d7"), (0.4, "#1ae4b6"), (0.6, "#a2fc3c"), (0.8, "#faba39"), (1.0, "#7a0403"))  # turbo-like ramp
SERIES = ("#4CC9F0", "#F97316", "#A78BFA", "#4ADE80", "#F472B6")  # line colours


def ramp(t: float) -> QColor:  # colour for a 0..1 value
    t = min(1.0, max(0.0, t))  # clamp
    for (t0, c0), (t1, c1) in zip(COLOUR_STOPS, COLOUR_STOPS[1:]):  # find the segment
        if t <= t1:  # inside it
            a, b = QColor(c0), QColor(c1)  # end colours
            w = (t - t0) / (t1 - t0) if t1 > t0 else 0.0  # weight
            return QColor(round(a.red() + (b.red() - a.red()) * w), round(a.green() + (b.green() - a.green()) * w),  # blend red, green
                          round(a.blue() + (b.blue() - a.blue()) * w))  # blend blue
    return QColor(COLOUR_STOPS[-1][1])  # top colour


VIEWS = {"Front (X-Z)": (0, 2), "Top (X-Y)": (0, 1), "Side (Y-Z)": (1, 2)}  # projection axes per view


class ResultMap(QWidget):  # node or grid values as coloured points, with a legend and a click probe
    probed = Signal(str)  # text of the probed value

    def __init__(self) -> None:  # empty plot
        super().__init__()  # Qt setup
        self.setMinimumSize(360, 260)  # usable size
        self.points: dict[int, tuple[float, float, float]] = {}  # node positions
        self.values: dict[int, float] = {}  # node values
        self.grid: tuple[int, int] = (0, 0)  # grid size for structured data
        self.title = ""  # field name and unit
        self.view = "Front (X-Z)"  # projection
        self.probe_text = ""  # last probe
        self._screen: list[tuple[QPointF, int]] = []  # drawn points for probing

    def set_data(self, title: str, values: dict[int, float], points: dict[int, tuple[float, float, float]] | None = None,  # new data
                 grid: tuple[int, int] = (0, 0)) -> None:  # grid for structured data
        self.title, self.values, self.points, self.grid = title, values, points or {}, grid  # store
        self.probe_text = ""  # clear probe
        self.update()  # repaint

    def set_view(self, view: str) -> None:  # change projection
        self.view = view  # store
        self.update()  # repaint

    def _positions(self) -> dict[int, tuple[float, float]]:  # 2D positions in data units
        if self.grid[0]:  # structured grid: key = i + nx*j
            nx = self.grid[0]  # columns
            return {k: (k % nx + 0.5, k // nx + 0.5) for k in self.values}  # cell centres
        a, b = VIEWS[self.view]  # axes
        return {n: (p[a], p[b]) for n, p in self.points.items() if n in self.values}  # projected

    def paintEvent(self, _event) -> None:  # draw the map
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#11151c"))  # dark canvas
        p.setPen(QColor("#d0d6e0"))  # text colour
        p.drawText(10, 18, self.title or "No result yet. Set up the study and press Run.")  # title
        pos = self._positions()  # data positions
        self._screen = []  # reset probe list
        if not pos:  # nothing to draw
            p.end()  # finish
            return  # done
        vals = [self.values[k] for k in pos]  # values in draw order
        lo, hi = min(vals), max(vals)  # range
        span = hi - lo or 1.0  # avoid divide by zero
        xs, ys = [q[0] for q in pos.values()], [q[1] for q in pos.values()]  # coordinates
        pad = 0.5 if self.grid[0] else 0.0  # grid cells reach half a cell past their centres
        x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad  # extents
        area = QRectF(20, 30, self.width() - 110, self.height() - 50)  # plot area (legend on the right)
        scale = min(area.width() / ((x1 - x0) or 1), area.height() / ((y1 - y0) or 1))  # equal aspect
        dot = scale if self.grid[0] else 4.0  # whole cells for grids, small dots for nodes
        for k, (x, y) in sorted(pos.items(), key=lambda kv: self.values[kv[0]]):  # low values first, peaks on top
            sx = area.left() + (x - x0) * scale  # screen x
            sy = area.bottom() - (y - y0) * scale  # screen y (up is up)
            p.setPen(Qt.NoPen)  # no outline
            p.setBrush(ramp((self.values[k] - lo) / span))  # colour by value
            if self.grid[0]:  # cells
                p.drawRect(QRectF(sx - dot / 2, sy - dot / 2, dot, dot))  # square
            else:  # nodes
                p.drawEllipse(QPointF(sx, sy), dot / 2, dot / 2)  # dot
            self._screen.append((QPointF(sx, sy), k))  # remember for probing
        bar = QRectF(self.width() - 70, 30, 16, self.height() - 60)  # legend bar
        grad = QLinearGradient(bar.bottomLeft(), bar.topLeft())  # bottom to top
        for t, c in COLOUR_STOPS:  # same ramp
            grad.setColorAt(t, QColor(c))  # stop
        p.fillRect(bar, grad)  # draw bar
        p.setPen(QColor("#d0d6e0"))  # text
        p.drawText(QPointF(bar.right() + 4, bar.top() + 8), f"{hi:.4g}")  # max label
        p.drawText(QPointF(bar.right() + 4, bar.bottom()), f"{lo:.4g}")  # min label
        if self.probe_text:  # show probe
            p.drawText(10, self.height() - 6, self.probe_text)  # bottom line
        p.end()  # finish

    def probe_at(self, x: float, y: float) -> str:  # nearest drawn point to a screen position
        if not self._screen:  # nothing drawn
            return ""  # no probe
        best = min(self._screen, key=lambda s: (s[0].x() - x) ** 2 + (s[0].y() - y) ** 2)  # nearest
        k = best[1]  # node or cell
        where = f"node {k} at ({', '.join(f'{c:.1f}' for c in self.points[k])}) mm" if k in self.points else f"cell {k}"  # location
        self.probe_text = f"Probe: {self.values[k]:.4g} at {where}"  # text
        self.probed.emit(self.probe_text)  # tell listeners
        self.update()  # repaint
        return self.probe_text  # text

    def mousePressEvent(self, event) -> None:  # click to probe
        self.probe_at(event.position().x(), event.position().y())  # probe there


class LinePlot(QWidget):  # simple x-y line plot (residuals, sweeps, temperature over time)
    def __init__(self) -> None:  # empty plot
        super().__init__()  # Qt setup
        self.setMinimumSize(320, 180)  # usable size
        self.series: dict[str, tuple[list[float], list[float]]] = {}  # name -> (x, y)
        self.title = ""  # plot title
        self.log_y = False  # log scale for residuals
        self.limit_lines: list[tuple[float, str]] = []  # horizontal guide lines (value, label)

    def set_series(self, title: str, series: dict[str, tuple[list[float], list[float]]], log_y: bool = False,  # new data
                   limit_lines: list[tuple[float, str]] | None = None) -> None:  # guide lines
        self.title, self.series, self.log_y = title, series, log_y  # store
        self.limit_lines = limit_lines or []  # store
        self.update()  # repaint

    def paintEvent(self, _event) -> None:  # draw
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#11151c"))  # dark canvas
        p.setPen(QColor("#d0d6e0"))  # text
        p.drawText(10, 16, self.title)  # title
        tf = (lambda v: math.log10(max(v, 1e-30))) if self.log_y else (lambda v: v)  # y transform
        pts = [(x, tf(y)) for xs, ys in self.series.values() for x, y in zip(xs, ys) if not self.log_y or y > 0]  # every plottable point
        guide = [tf(v) for v, _ in self.limit_lines]  # guide values
        if not pts:  # nothing
            p.end()  # finish
            return  # done
        x0, x1 = min(q[0] for q in pts), max(q[0] for q in pts)  # x range
        y0, y1 = min([q[1] for q in pts] + guide), max([q[1] for q in pts] + guide)  # y range
        area = QRectF(50, 24, self.width() - 60, self.height() - 44)  # plot area
        sx = lambda x: area.left() + (x - x0) / ((x1 - x0) or 1) * area.width()  # x to screen  # noqa: E731
        sy = lambda y: area.bottom() - (y - y0) / ((y1 - y0) or 1) * area.height()  # y to screen  # noqa: E731
        p.setPen(QColor("#3a4150"))  # axis colour
        p.drawRect(area)  # frame
        p.setPen(QColor("#9aa3b2"))  # label colour
        p.drawText(QPointF(4, area.top() + 10), f"{(10 ** y1 if self.log_y else y1):.3g}")  # top label
        p.drawText(QPointF(4, area.bottom()), f"{(10 ** y0 if self.log_y else y0):.3g}")  # bottom label
        for (value, label), g in zip(self.limit_lines, guide):  # guide lines
            p.setPen(QPen(QColor("#F5A524"), 1, Qt.DashLine))  # dashed amber
            p.drawLine(QPointF(area.left(), sy(g)), QPointF(area.right(), sy(g)))  # line
            p.drawText(QPointF(area.left() + 4, sy(g) - 3), label)  # label
        for i, (name, (xs, ys)) in enumerate(self.series.items()):  # each series
            p.setPen(QPen(QColor(SERIES[i % len(SERIES)]), 1.5))  # colour
            pairs = [(x, y) for x, y in zip(xs, ys) if not self.log_y or y > 0]  # zeros cannot go on a log axis
            for a, b in zip(pairs, pairs[1:]):  # segments
                p.drawLine(QPointF(sx(a[0]), sy(tf(a[1]))), QPointF(sx(b[0]), sy(tf(b[1]))))  # segment
            p.drawText(QPointF(area.right() - 120, area.top() + 14 + 14 * i), name)  # legend entry
        p.end()  # finish


class EyePlot(QWidget):  # overlaid two-UI traces with the simplified mask
    def __init__(self) -> None:  # empty plot
        super().__init__()  # Qt setup
        self.setMinimumSize(320, 200)  # usable size
        self.traces: list[list[float]] = []  # two-UI slices
        self.mask: tuple[float, float, float, float] | None = None  # (centre level, height, width UI, centre as a fraction of the plot)
        self.title = ""  # title

    def set_eye(self, title: str, traces: list[list[float]], mask: tuple[float, float, float, float] | None) -> None:  # new data
        self.title, self.traces, self.mask = title, traces, mask  # store
        self.update()  # repaint

    def paintEvent(self, _event) -> None:  # draw
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#11151c"))  # dark canvas
        p.setPen(QColor("#d0d6e0"))  # text
        p.drawText(10, 16, self.title or "Run the eye check to see the eye.")  # title
        if not self.traces:  # nothing
            p.end()  # finish
            return  # done
        lo = min(min(t) for t in self.traces)  # bottom
        hi = max(max(t) for t in self.traces)  # top
        n = len(self.traces[0])  # samples per trace
        area = QRectF(20, 24, self.width() - 40, self.height() - 40)  # plot area
        sx = lambda i: area.left() + i / (n - 1) * area.width()  # sample to screen  # noqa: E731
        sy = lambda v: area.bottom() - (v - lo) / ((hi - lo) or 1) * area.height()  # volts to screen  # noqa: E731
        colour = QColor("#4CC9F0")  # trace colour
        colour.setAlpha(60)  # see-through so density shows
        p.setPen(QPen(colour, 1))  # pen
        for t in self.traces:  # each trace
            for i in range(n - 1):  # segments
                p.drawLine(QPointF(sx(i), sy(t[i])), QPointF(sx(i + 1), sy(t[i + 1])))  # segment
        if self.mask:  # draw the simplified mask as a diamond at the best sampling point
            centre, height, width_ui, frac = self.mask  # mask numbers
            cx = sx((n - 1) * frac)  # eye centre
            half_w = width_ui * area.width() / 4  # one UI is half the plot
            p.setPen(QPen(QColor("#F5A524"), 1.5))  # amber
            pts = [QPointF(cx - half_w, sy(centre)), QPointF(cx, sy(centre + height / 2)),  # left and top
                   QPointF(cx + half_w, sy(centre)), QPointF(cx, sy(centre - height / 2))]  # right and bottom
            for a, b in zip(pts, pts[1:] + pts[:1]):  # edges
                p.drawLine(a, b)  # edge
        p.end()  # finish
