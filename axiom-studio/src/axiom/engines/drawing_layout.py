"""Placement of dimension text and dimension lines on a drawing sheet with collision avoidance: every text on the sheet gets a box from font metrics (a fixed glyph width of 0.62 x the text height, as the symbols module uses), new labels slide along their dimension line, then are pushed outward in steps and joined to the line by a leader (leaders stagger because each label takes the first free spot), and parallel dimension lines over the same stretch of a view are stacked at a minimum spacing. Pure Python."""  # module purpose

from __future__ import annotations  # allow modern type hints

GLYPH = 0.62  # glyph width as a fraction of the text height (same as drawing_symbols.text_width)
GAP = 0.6  # clear distance kept between two text boxes, mm
LINE_SPACING = 7.0  # minimum distance between parallel dimension lines, mm (ISO 129-1 advises at least 7 mm)

LIMITS_LAYOUT = ("Label placement avoids other texts only: it does not route around view linework or arrowheads, and a label that finds no free spot within 12 steps is drawn where it was first meant to be. "
                 "Stacking moves dimension lines outward and never checks that they stay on the sheet.")  # honest note


def text_box(x: float, y: float, text: str, size: float) -> tuple[float, float, float, float]:  # (x0, y0, x1, y1) of a text with its baseline starting at (x, y)
    return (x, y - 0.15 * size, x + GLYPH * size * len(str(text)), y + 1.0 * size)


def overlap(a: tuple, b: tuple, gap: float = 0.0) -> bool:  # do two boxes come closer than gap
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


class LabelPlacer:  # remembers the text boxes and dimension lines of one sheet
    def __init__(self, area: tuple | None = None, gap: float = GAP, spacing: float = LINE_SPACING) -> None:
        self.gap, self.spacing = gap, spacing
        self.boxes: list[tuple] = []  # text boxes seen so far
        self.lines: list[tuple] = []  # (orient, lo, hi, level)
        self.seen = 0  # entities of the sheet already read
        self.area = area  # free rectangle of the sheet (labels are kept inside when possible)
        self.displaced = 0  # labels that had to move
        self.unplaced = 0  # labels for which no free spot was found (drawn where they were first meant to go)

    # ---- reading the sheet ----------------------------------------------------------------
    def sync(self, sheet) -> None:  # take in the texts drawn since the last call (including ones this class did not place)
        for e in sheet.entities[self.seen:]:
            if e[0] == "text" and str(e[3]).strip():
                self.boxes.append(text_box(e[1], e[2], e[3], e[4]))
        self.seen = len(sheet.entities)

    def free(self, box: tuple) -> bool:
        if self.area is not None:
            ax0, ay0, ax1, ay1 = self.area
            if box[0] < ax0 - 1e-9 or box[1] < ay0 - 1e-9 or box[2] > ax1 + 1e-9 or box[3] > ay1 + 1e-9:
                return False
        return not any(overlap(box, b, self.gap) for b in self.boxes)

    # ---- labels ---------------------------------------------------------------------------------
    def find(self, box: tuple, slide: tuple | None = None, push: tuple | None = None, step: float = 2.0, max_steps: int = 12, first: float | None = None) -> tuple[float, float]:  # offset (dx, dy) for a label box: first free spot in order of increasing displacement; sliding along the line costs less than pushing away from it
        cands = [(0.0, (0.0, 0.0))]
        for k in range(1, max_steps + 1):
            for sgn in (1, -1):
                if slide:
                    cands.append((k * 0.8, (sgn * k * step * slide[0], sgn * k * step * slide[1])))
        if push:
            for j in range(1, max_steps + 1):
                for k in range(0, 5):
                    for sgn in (1, -1):
                        if k == 0 and sgn == -1:
                            continue
                        sx = sgn * k * step * (slide[0] if slide else 0.0)
                        sy = sgn * k * step * (slide[1] if slide else 0.0)
                        d = (first if first is not None else step * 1.2) + (j - 1) * step * 1.2
                        cands.append((j * 1.5 + k * 0.8, (push[0] * d + sx, push[1] * d + sy)))
        cands.sort(key=lambda c: c[0])
        for _cost, (dx, dy) in cands:
            moved = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
            if self.free(moved):
                if (dx, dy) != (0.0, 0.0):
                    self.displaced += 1
                return dx, dy
        best, best_d = None, 1e9  # no free spot on the preferred paths: nearest free spot on a grid around the first place
        for ix in range(-30, 31):
            for iy in range(-30, 31):
                dx, dy = ix * 1.5, iy * 1.5
                d = dx * dx + dy * dy
                if d < best_d and self.free((box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)):
                    best, best_d = (dx, dy), d
        if best is not None:
            self.displaced += 1
            return best
        self.unplaced += 1
        return 0.0, 0.0

    # ---- dimension lines ----------------------------------------------------------------------
    def stack(self, orient: str, lo: float, hi: float, level: float, sign: int = 1) -> float:  # level (y of a horizontal or x of a vertical dimension line) moved outward until it is at least `spacing` from every earlier line over the same stretch
        if orient not in ("h", "v"):
            return level
        moved = True
        guard = 0
        while moved and guard < 50:
            moved = False
            guard += 1
            for o, l2, h2, lev in self.lines:
                if o == orient and min(hi, h2) - max(lo, l2) > 0.5 and abs(level - lev) < self.spacing - 1e-9:
                    level = lev + sign * self.spacing
                    moved = True
        self.lines.append((orient, lo, hi, level))
        return level


def attach(sheet, area: tuple | None = None) -> LabelPlacer:  # create a placer for a sheet and hang it on it (symbols use it when present)
    p = LabelPlacer(area)
    sheet.placer = p
    return p


def text_boxes(sheet, area: tuple | None = None, skip_layers: tuple = ("FRAME",)) -> list[tuple]:  # boxes of the texts of a sheet, for checking (only inside `area` when given)
    out = []
    for e in sheet.entities:
        if e[0] != "text" or not str(e[3]).strip() or getattr(e, "layer", "") in skip_layers:
            continue
        b = text_box(e[1], e[2], e[3], e[4])
        if area is None or (area[0] <= b[0] and b[2] <= area[2] and area[1] <= b[1] and b[3] <= area[3]):
            out.append((b, e[3]))
    return out


def overlaps(items: list[tuple]) -> list[tuple]:  # pairs of (box, text) whose boxes intersect
    bad = []
    for i, (a, ta) in enumerate(items):
        for b, tb in items[i + 1:]:
            if overlap(a, b, 0.0):
                bad.append((ta, tb))
    return bad
