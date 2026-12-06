"""Sketch text as outline curves, so that text can be extruded or cut like any other closed profile.

The glyph outlines come from Qt: QPainterPath.addText with the chosen font at a 1000-unit em, flattened by QPainterPath.toSubpathPolygons (Qt's Bezier flattening threshold of 0.5 unit, so the polygon stays within about 0.0005 x size of the true glyph curves). Outer contours and counters (the hole of an "o") are told apart by containment.
Font dependence, honestly: the outline depends on the fonts installed on the machine that created the text (Qt substitutes another font when the family is missing). The outline is therefore stored in the entity (`meta["outline"]`, in em units) when the text is created, so a saved sketch rebuilds exactly the same shape on any machine; it is only recomputed when the text or the font is changed with Sketch.set_text. Tests check the geometry of the polygons that Qt gives (counts of contours, the area of a glyph made of straight lines), not the look of a particular font.
Entity: kind "text", position (a, b) = baseline start, c = em size (mm), e = rotation (degrees, anticlockwise about the position), meta = text, font, bold, italic, outline, holes.
Limits: one line of text (newlines are not laid out), no kerning controls, the extrude in the exact OpenCASCADE features cuts the counters; the triangle-mesh extrude joins each counter to its outer contour by a zero-width bridge (volume exact for the polygon, no slit visible). Text has no relations and no dimensions (position, size and rotation are edited through move, rotate and scale).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

EM_UNITS = 1000  # path units per em while the outline is made
Contour = list  # [(x, y), ...] in em units, y up


def _area(poly) -> float:  # signed area
    return 0.5 * sum(poly[i][0] * poly[(i + 1) % len(poly)][1] - poly[(i + 1) % len(poly)][0] * poly[i][1] for i in range(len(poly)))  # shoelace


def _inside(pt, poly) -> bool:  # point in polygon (ray casting)
    x, y = pt  # point
    n, hit = len(poly), False  # state
    for i in range(n):  # each edge
        x1, y1, x2, y2 = poly[i][0], poly[i][1], poly[(i + 1) % n][0], poly[(i + 1) % n][1]  # edge
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:  # crossing to the right
            hit = not hit  # toggle
    return hit  # inside


def make_outline(text: str, font: str = "Arial", bold: bool = False, italic: bool = False) -> tuple[list, list]:  # contours in em units (y up) and a hole flag per contour
    if not text.strip():  # nothing to draw
        raise ValueError("The text is empty")  # clear error
    from PySide6.QtGui import QFont, QGuiApplication, QPainterPath, QTransform  # Qt
    if QGuiApplication.instance() is None:  # fonts need the GUI application
        raise ValueError("Sketch text needs the Qt GUI to read font outlines (run it inside the application)")  # clear error
    f = QFont(font)  # family
    f.setPixelSize(EM_UNITS)  # em size
    f.setBold(bold)  # weight
    f.setItalic(italic)  # slant
    path = QPainterPath()  # outline
    path.addText(0.0, 0.0, f, text.replace("\n", " "))  # glyphs on one baseline at y = 0, y down
    polys = [[(p.x() / EM_UNITS, -p.y() / EM_UNITS) for p in poly] for poly in path.toSubpathPolygons(QTransform())]  # flip to y up, em units
    contours = []  # usable ones
    for poly in polys:  # each subpath
        if len(poly) > 1 and math.hypot(poly[0][0] - poly[-1][0], poly[0][1] - poly[-1][1]) < 1e-9:  # closed by repeating the first point
            poly = poly[:-1]  # drop the repeat
        if len(poly) >= 3 and abs(_area(poly)) > 1e-9:  # a real area
            contours.append(poly)  # keep
    if not contours:  # the font gave nothing
        raise ValueError("No outline could be made from this text and font")  # clear error
    holes = [sum(1 for j, other in enumerate(contours) if j != i and _inside(c[0], other)) % 2 == 1 for i, c in enumerate(contours)]  # odd nesting depth = counter
    return contours, holes  # result


def add_text(sketch, text: str, x: float, y: float, size: float, rotation_deg: float = 0.0, font: str = "Arial", bold: bool = False, italic: bool = False):  # text entity with its outline stored
    if size <= 0:  # nonsense
        raise ValueError("The text size must be greater than zero")  # clear error
    contours, holes = make_outline(text, font, bold, italic)  # outline
    ent = sketch.add("text", x, y, size, 0.0, rotation_deg % 360.0)  # entity
    ent.meta = {"text": text, "font": font, "bold": bold, "italic": italic, "outline": [[list(p) for p in c] for c in contours], "holes": holes}  # facts
    sketch.last_note = f"Text '{text}' in {font}: {len(contours)} contour(s); the outline is stored in the sketch, so it does not change if the font is missing later"  # report
    return ent  # entity


def set_text(sketch, ent, text: str | None = None, font: str | None = None, size: float | None = None) -> None:  # change the string, the font or the size (the outline is made again)
    if ent.kind != "text":  # wrong entity
        raise ValueError("Pick a text entity")  # clear error
    m = ent.meta  # facts
    new_text, new_font = text if text is not None else m["text"], font if font is not None else m["font"]  # values
    if size is not None:  # size
        if size <= 0:  # nonsense
            raise ValueError("The text size must be greater than zero")  # clear error
        ent.c = size  # new size
    contours, holes = make_outline(new_text, new_font, m.get("bold", False), m.get("italic", False))  # new outline (raises before anything changes)
    m.update({"text": new_text, "font": new_font, "outline": [[list(p) for p in c] for c in contours], "holes": holes})  # store


def text_contours(ent) -> list[tuple[list, bool]]:  # [(points in sketch coordinates, is_hole)] for a text entity
    m = ent.meta  # facts
    if not m.get("outline"):  # not made yet
        contours, holes = make_outline(m.get("text", ""), m.get("font", "Arial"), m.get("bold", False), m.get("italic", False))  # from the font
        m["outline"], m["holes"] = [[list(p) for p in c] for c in contours], holes  # keep
    r = math.radians(ent.e)  # rotation
    c, s = math.cos(r), math.sin(r)  # turn
    out = []  # result
    for pts, hole in zip(m["outline"], m["holes"]):  # each contour
        out.append(([(ent.a + ent.c * (c * px - s * py), ent.b + ent.c * (s * px + c * py)) for px, py in pts], bool(hole)))  # scaled, turned, placed
    return out  # contours


def text_groups(ent) -> list[tuple[list, list]]:  # [(outer contour, [counters inside it])] in sketch coordinates; outer anticlockwise, counters clockwise
    cs = text_contours(ent)  # contours
    outers = [p for p, h in cs if not h]  # outer ones
    groups = [(p if _area(p) > 0 else p[::-1], []) for p in outers]  # oriented
    for p, h in cs:  # counters go to the outer contour that contains them
        if not h:  # skip outer
            continue  # next
        for o, inner in groups:  # find its owner
            if _inside(p[0], o):  # inside
                inner.append(p if _area(p) < 0 else p[::-1])  # clockwise
                break  # done
    return groups  # grouped


def text_polygons(ent) -> list[list]:  # simple polygons for the mesh extrude: each counter joined to its outer contour by a zero-width bridge
    out = []  # polygons
    for outer, inners in text_groups(ent):  # each glyph part
        poly = list(outer)  # start with the outer contour
        for hole in sorted(inners, key=lambda h: -max(p[0] for p in h)):  # right-most counter first
            best = min(((i, j) for i in range(len(poly)) for j in range(len(hole))), key=lambda ij: math.hypot(poly[ij[0]][0] - hole[ij[1]][0], poly[ij[0]][1] - hole[ij[1]][1]))  # closest pair
            i, j = best  # indexes
            poly = poly[: i + 1] + hole[j:] + hole[:j] + [hole[j], poly[i]] + poly[i + 1:]  # splice the counter in
        out.append(poly)  # polygon
    return out  # list
