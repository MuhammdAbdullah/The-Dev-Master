"""Writers (and read-back checkers) for drawing sheets: SVG with one group per layer, DXF R12 ASCII with a layer table, and PDF through Qt. The readers parse the written files again so exports can be verified without any CAD program."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # arcs
import re  # parsing
from pathlib import Path  # files

LAYERS = {  # layer -> (DXF colour index, line weight mm)
    "OUTLINE": (7, 0.50), "HIDDEN": (8, 0.25), "CENTRE": (1, 0.25), "HATCH": (8, 0.18), "DIM": (3, 0.25),
    "TEXT": (7, 0.18), "SYMBOLS": (5, 0.35), "FRAME": (7, 0.70), "SHADE": (9, 0.10), "DANGLING": (1, 0.35),
}  # standard drawing layers
_keep: list = []  # keeps a script-made application alive
LIMITS_EXPORT = "DXF is written as R12 ASCII (lines, circles, arcs, text, filled polygons as SOLID); dashes and chain lines are drawn as separate short lines, not as DXF line types."  # honest note


def layer_of(e) -> str:  # layer an entity was drawn on
    return getattr(e, "layer", "OUTLINE")  # default


def _weight(layer: str) -> float:  # line weight
    return LAYERS.get(layer, (7, 0.35))[1]  # mm


def _used_layers(sheet) -> list[str]:  # layers present, in the standard order
    present = {layer_of(e) for e in sheet.entities}  # used
    return [n for n in LAYERS if n in present] + sorted(present - set(LAYERS))  # ordered


# ---- SVG --------------------------------------------------------------------------------
def svg_text(sheet) -> str:  # SVG text (y flipped so the drawing origin is lower-left)
    h = sheet.height  # for flipping
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{sheet.width:g}mm" height="{h:g}mm" viewBox="0 0 {sheet.width:g} {h:g}">',  # root
           '<rect width="100%" height="100%" fill="white"/>']  # paper
    esc = lambda t: str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # XML escape
    for name in _used_layers(sheet):  # one group per layer
        out.append(f'<g id="layer-{name}" data-layer="{name}" stroke="black" stroke-width="{_weight(name):g}" fill="none">')  # group
        for e in sheet.entities:  # entities of this layer
            if layer_of(e) != name:
                continue
            if e[0] == "line":  # line
                out.append(f'<line x1="{e[1]:.3f}" y1="{h - e[2]:.3f}" x2="{e[3]:.3f}" y2="{h - e[4]:.3f}"/>')  # flipped y
            elif e[0] == "circle":  # circle
                out.append(f'<circle cx="{e[1]:.3f}" cy="{h - e[2]:.3f}" r="{e[3]:.3f}"/>')  # flipped y
            elif e[0] == "arc":  # arc, counter-clockwise from a0 to a1
                _t, cx, cy, r, a0, a1 = e
                p0 = (cx + r * math.cos(math.radians(a0)), h - (cy + r * math.sin(math.radians(a0))))  # start
                p1 = (cx + r * math.cos(math.radians(a1)), h - (cy + r * math.sin(math.radians(a1))))  # end
                large = 1 if (a1 - a0) % 360 > 180 else 0  # large-arc flag
                out.append(f'<path d="M {p0[0]:.3f} {p0[1]:.3f} A {r:.3f} {r:.3f} 0 {large} 0 {p1[0]:.3f} {p1[1]:.3f}"/>')  # counter-clockwise on screen is sweep 0
            elif e[0] == "fill":  # polygon
                g = int(255 * max(0.0, min(1.0, e[2])))  # gray level
                pts = " ".join(f"{x:.3f},{h - y:.3f}" for x, y in e[1])  # points
                out.append(f'<polygon points="{pts}" fill="rgb({g},{g},{g})" stroke="rgb({g},{g},{g})" stroke-width="0.1"/>')  # filled
            elif e[0] == "text":  # text
                out.append(f'<text x="{e[1]:.3f}" y="{h - e[2]:.3f}" font-size="{e[4]}" font-family="sans-serif" stroke="none" fill="black">{esc(e[3])}</text>')  # text
        out.append("</g>")
    out += ["</svg>", ""]  # close
    return "\n".join(out)  # text


def read_svg(text: str) -> dict:  # parse an SVG written above: sheet size and entities per layer (y flipped back to the drawing's lower-left origin)
    import xml.etree.ElementTree as ET  # XML parser
    root = ET.fromstring(text)  # parse
    ns = "{http://www.w3.org/2000/svg}"  # namespace
    vb = [float(v) for v in root.attrib["viewBox"].split()]  # view box
    h = vb[3]  # height
    layers: dict[str, list] = {}  # layer -> entities
    for g in root.iter(ns + "g"):  # each layer group
        name = g.attrib.get("data-layer", "?")  # layer
        ents = layers.setdefault(name, [])  # list
        for el in g:  # each element
            tag = el.tag.replace(ns, "")  # tag name
            a = el.attrib  # attributes
            if tag == "line":
                ents.append(("line", float(a["x1"]), h - float(a["y1"]), float(a["x2"]), h - float(a["y2"])))
            elif tag == "circle":
                ents.append(("circle", float(a["cx"]), h - float(a["cy"]), float(a["r"])))
            elif tag == "text":
                ents.append(("text", float(a["x"]), h - float(a["y"]), el.text or "", float(a["font-size"])))
            elif tag == "polygon":
                pts = [tuple(float(v) for v in p.split(",")) for p in a["points"].split()]
                ents.append(("fill", tuple((x, h - y) for x, y in pts)))
            elif tag == "path":
                n = [float(v) for v in re.findall(r"-?\d+\.?\d*", a["d"])]
                ents.append(("arc", n[0], h - n[1], n[2], n[-2], h - n[-1]))  # start point, radius, end point
    return {"width": vb[2], "height": h, "layers": layers}  # content


# ---- DXF --------------------------------------------------------------------------------
def dxf_text(sheet) -> str:  # DXF R12 ASCII with LTYPE and LAYER tables
    o = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC"]  # header, millimetres
    names = _used_layers(sheet)  # layers
    o += ["0", "SECTION", "2", "TABLES", "0", "TABLE", "2", "LTYPE", "70", "1", "0", "LTYPE", "2", "CONTINUOUS", "70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0.0", "0", "ENDTAB"]  # line types
    o += ["0", "TABLE", "2", "LAYER", "70", str(len(names))]  # layer table
    for n in names:  # each layer
        o += ["0", "LAYER", "2", n, "70", "0", "62", str(LAYERS.get(n, (7, 0))[0]), "6", "CONTINUOUS"]
    o += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]  # entities
    for e in sheet.entities:  # each entity
        ly = layer_of(e)  # layer
        if e[0] == "line":
            o += ["0", "LINE", "8", ly, "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "11", f"{e[3]:.4f}", "21", f"{e[4]:.4f}"]
        elif e[0] == "circle":
            o += ["0", "CIRCLE", "8", ly, "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "40", f"{e[3]:.4f}"]
        elif e[0] == "arc":
            o += ["0", "ARC", "8", ly, "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "40", f"{e[3]:.4f}", "50", f"{e[4] % 360:.4f}", "51", f"{e[5] % 360:.4f}"]
        elif e[0] == "text":
            o += ["0", "TEXT", "8", ly, "10", f"{e[1]:.4f}", "20", f"{e[2]:.4f}", "40", f"{e[4]}", "1", str(e[3]).replace("\n", " ")]
        elif e[0] == "fill":  # triangles / quads as SOLID (corner order 1, 2, 4, 3)
            pts = list(e[1])
            for k in range(1, len(pts) - 1):  # fan of triangles
                tri = [pts[0], pts[k], pts[k + 1]]
                o += ["0", "SOLID", "8", ly]
                for code, (x, y) in zip((10, 11, 12, 13), (tri[0], tri[1], tri[2], tri[2])):
                    o += [str(code), f"{x:.4f}", str(code + 10), f"{y:.4f}"]
    o += ["0", "ENDSEC", "0", "EOF", ""]  # end
    return "\n".join(o)  # text


def read_dxf(text: str) -> dict:  # parse a DXF written above: layer names and entities (dicts with type, layer and numbers)
    rows = text.splitlines()  # lines
    pairs = [(rows[i].strip(), rows[i + 1]) for i in range(0, len(rows) - 1, 2)]  # (code, value)
    layers, ents, section, table, cur = [], [], None, None, None  # state
    for code, val in pairs:  # walk
        if code == "0":  # new item
            if cur is not None and section == "ENTITIES":
                ents.append(cur)
            cur = None
            if val == "SECTION":
                section = "?"
            elif val in ("LINE", "CIRCLE", "ARC", "TEXT", "SOLID") and section == "ENTITIES":
                cur = {"type": val, "layer": "0", "n": {}}
            elif val == "LAYER" and section == "TABLES":
                cur = {"type": "LAYERDEF"}
            elif val == "TABLE":
                pass
            continue
        if code == "2" and section == "?":
            section = val  # section name
            continue
        if cur is None:
            continue
        if cur["type"] == "LAYERDEF" and code == "2":
            layers.append(val)
            cur = None
        elif cur["type"] != "LAYERDEF":
            if code == "8":
                cur["layer"] = val
            elif code == "1":
                cur["text"] = val
            else:
                try:
                    cur["n"][int(code)] = float(val)
                except ValueError:
                    pass
    if cur is not None and cur["type"] != "LAYERDEF":
        ents.append(cur)
    return {"layers": layers, "entities": ents}  # content


# ---- PDF --------------------------------------------------------------------------------
def write_pdf(sheets: list, path: Path) -> Path:  # one page per sheet, page exactly the sheet size, portrait or landscape as the sheet is
    from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF  # Qt types, imported only when used
    from PySide6.QtGui import QBrush, QColor, QFont, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen, QPolygonF  # Qt drawing
    from PySide6.QtGui import QGuiApplication  # fonts need an application object
    if QGuiApplication.instance() is None:  # exporting from a script: make a hidden one
        _keep.append(QGuiApplication([]))
    writer = QPdfWriter(str(path))  # PDF file
    writer.setResolution(300)  # dots per inch

    def page(sh) -> None:  # set the page like this sheet
        writer.setPageSize(QPageSize(QSizeF(min(sh.width, sh.height), max(sh.width, sh.height)), QPageSize.Millimeter))  # portrait definition
        writer.setPageOrientation(QPageLayout.Portrait if sh.height > sh.width else QPageLayout.Landscape)  # turn it like the sheet
        writer.setPageMargins(QMarginsF(0, 0, 0, 0))  # full sheet

    if sheets:
        page(sheets[0])
    painter = QPainter(writer)  # start drawing
    painter.setRenderHint(QPainter.Antialiasing, True)  # smooth arcs
    for n, sheet in enumerate(sheets):  # each sheet
        if n:  # second sheet onwards
            page(sheet)
            writer.newPage()  # new page
        k = writer.width() / sheet.width  # device units per mm
        h = sheet.height  # for flipping
        pt = lambda x, y: QPointF(x * k, (h - y) * k)  # sheet mm -> device
        for e in sheet.entities:  # each entity
            w = max(1.0, _weight(layer_of(e)) * k)  # pen width
            painter.setPen(QPen(QColor("black"), w))
            if e[0] == "line":
                painter.drawLine(pt(e[1], e[2]), pt(e[3], e[4]))
            elif e[0] == "circle":
                painter.drawEllipse(pt(e[1], e[2]), e[3] * k, e[3] * k)
            elif e[0] == "arc":
                rect = QRectF((e[1] - e[3]) * k, (h - e[2] - e[3]) * k, 2 * e[3] * k, 2 * e[3] * k)
                span = (e[5] - e[4]) % 360 or 360
                painter.drawArc(rect, int(round(e[4] * 16)), int(round(span * 16)))
            elif e[0] == "fill":
                g = int(255 * max(0.0, min(1.0, e[2])))
                painter.setPen(QPen(QColor(g, g, g), 1))
                painter.setBrush(QBrush(QColor(g, g, g)))
                painter.drawPolygon(QPolygonF([pt(x, y) for x, y in e[1]]))
                painter.setBrush(QBrush())
            elif e[0] == "text":
                f = QFont("Sans Serif")  # font
                f.setPixelSize(max(1, int(e[4] * k)))  # height in device units
                painter.setFont(f)
                painter.setPen(QPen(QColor("black"), 1))
                painter.drawText(pt(e[1], e[2]), str(e[3]))  # baseline at the point
    painter.end()  # finish the file
    return Path(path)  # file
