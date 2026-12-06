"""Schematic editor canvas: place parts, wires, net labels, power ports and no-connect flags, with the familiar modal keys."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # arcs
import re  # label auto-increment

from PySide6.QtCore import QPointF, QRectF, Qt, Signal  # geometry, flags and signals
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QTransform  # drawing
from PySide6.QtWidgets import QGraphicsItem, QGraphicsRectItem  # scene items

from ..engines.eda import geom  # point helpers
from ..engines.eda.schematic import Junction, NetLabel, NoConnect, SchSymbol, Schematic, SchText, Wire  # document items
from .pcb_view_base import EditorView  # shared canvas

PAPER = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0)}  # sheet sizes in mm
C = {  # schematic colours (familiar look: cream sheet, blue wires, dark red bodies on pale yellow)
    "sheet": "#FFFFF5", "border": "#8A6D3B", "grid": "#ECE7D8", "wire": "#1F3FBF", "bus": "#1F3FBF", "junction": "#1F3FBF",
    "body": "#8B1A1A", "fill": "#FFFFC2", "pin": "#303030", "text": "#202020", "label": "#202020", "power": "#202020",
    "nc": "#1F3FBF", "select": "#00A3E0", "ghost": "#7A7A7A", "net": "#E040FB", "error": "#E5484D",
    "sim_v": "#0B6E4F", "sim_v_bg": "#E3F6EE", "sim_i": "#8A4B00", "sim_i_bg": "#FFF0DC",  # simulation results written on the sheet
}  # end colours


def symbol_transform(sym: SchSymbol) -> QTransform:  # library coordinates (y up) -> sheet coordinates, same maths as Schematic.to_world
    t = QTransform()  # identity
    t.translate(sym.x, sym.y)  # last: move to the symbol position
    t.scale(-1 if sym.mirror == "y" else 1, -1 if sym.mirror == "x" else 1)  # then mirror
    t.rotate(-sym.rot)  # then rotate (Qt turns clockwise on screen, KiCad counter-clockwise)
    t.scale(1, -1)  # first: flip y (libraries draw y up)
    return t  # combined


class SymbolItem(QGraphicsItem):  # one placed symbol drawn from its library graphics
    """Paints the body, pins and fields. Text is never mirrored, so it stays readable."""  # class purpose

    def __init__(self, view: "SchematicView", sym: SchSymbol, ghost: bool = False) -> None:  # build
        super().__init__()  # Qt item setup
        self.view, self.sym, self.ghost = view, sym, ghost  # what to draw
        self.highlight = False  # selected
        self.net_pins: set = set()  # pin numbers on the highlighted net

    def boundingRect(self) -> QRectF:  # area to repaint
        x0, y0, x1, y1 = self.view.doc.bbox(self.sym)  # body box
        for f in self.sym.fields:  # visible fields
            if not f.hidden:  # shown
                x0, y0, x1, y1 = min(x0, f.x - 1), min(y0, f.y - 2), max(x1, f.x + 2 + 1.0 * len(f.value)), max(y1, f.y + 2)  # grow
        return QRectF(x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)  # padded

    def shape(self) -> QPainterPath:  # click area: the body box
        path = QPainterPath()  # path
        x0, y0, x1, y1 = self.view.doc.bbox(self.sym)  # body box
        path.addRect(QRectF(x0, y0, x1 - x0, y1 - y0))  # rectangle
        return path  # click area

    def paint(self, p: QPainter, _opt, _w=None) -> None:  # draw
        doc = self.view.doc  # document
        lib = doc.lib_symbol(self.sym.lib_id)  # drawing
        body = QColor(C["ghost"] if self.ghost else C["select"] if self.highlight else C["body"])  # outline colour
        fill = QColor(C["fill"])  # body fill
        t = symbol_transform(self.sym)  # placement
        if lib is None:  # unknown symbol: red box with its name
            p.setPen(QPen(QColor(C["error"]), 0.25))  # red
            p.drawRect(QRectF(self.sym.x - 5, self.sym.y - 3, 10, 6))  # box
            p.drawText(QPointF(self.sym.x - 5, self.sym.y + 5), f"? {self.sym.lib_id}")  # name
            return  # done
        p.save()  # keep painter state
        p.setTransform(t, True)  # draw in library coordinates
        for g in lib.unit_graphics(self.sym.unit):  # body drawing
            pen = QPen(body, 0.254 if not lib.power else 0.2)  # line
            p.setPen(pen)  # use it
            p.setBrush(QBrush(fill if (g.fill and not self.ghost) else Qt.NoBrush) if g.fill else Qt.NoBrush)  # filled bodies
            if g.kind == "rectangle":  # box
                (x0, y0), (x1, y1) = g.pts  # corners
                p.setBrush(QBrush(fill) if not self.ghost and not lib.power else Qt.NoBrush)  # IC bodies are filled in the familiar look
                p.drawRect(QRectF(QPointF(x0, y0), QPointF(x1, y1)).normalized())  # draw
            elif g.kind == "polyline":  # lines
                path = QPainterPath(QPointF(*g.pts[0]))  # start
                for pt in g.pts[1:]:  # each point
                    path.lineTo(QPointF(*pt))  # line
                p.drawPath(path)  # draw
            elif g.kind == "circle":  # circle
                (cx, cy), (rx, _ry) = g.pts  # centre and rim
                r = abs(rx - cx)  # radius
                p.drawEllipse(QPointF(cx, cy), r, r)  # draw
            elif g.kind == "arc":  # three-point arc
                path = QPainterPath(QPointF(*g.pts[0]))  # start
                path.quadTo(QPointF(2 * g.pts[1][0] - (g.pts[0][0] + g.pts[2][0]) / 2, 2 * g.pts[1][1] - (g.pts[0][1] + g.pts[2][1]) / 2), QPointF(*g.pts[2]))  # curve through the middle point
                p.drawPath(path)  # draw
        for pin in lib.unit_pins(self.sym.unit):  # pins
            if pin.hidden:  # hidden pins are not drawn
                continue  # skip
            a = math.radians(pin.angle)  # direction into the body
            end = QPointF(pin.x + pin.length * math.cos(a), pin.y + pin.length * math.sin(a))  # body end of the pin
            on_net = pin.number in self.net_pins  # highlighted net
            p.setPen(QPen(QColor(C["net"] if on_net else C["ghost"] if self.ghost else C["pin"]), 0.2 if not on_net else 0.5))  # pin line
            p.drawLine(QPointF(pin.x, pin.y), end)  # pin
        p.restore()  # back to sheet coordinates
        font = QFont("Arial")  # readable sans font
        font.setPixelSize(2)  # text is drawn in mm units, so this is about 1.3 mm cap height
        p.setFont(font)  # use it
        show_numbers = lib.show_pin_numbers and len(lib.unit_pins(self.sym.unit)) > 2 and not lib.power  # passives hide pin numbers
        show_names = lib.show_pin_names and show_numbers  # connectors hide pin names (KiCad pin_names hide)
        for pin in lib.unit_pins(self.sym.unit):  # pin names and numbers (unmirrored text)
            if pin.hidden or lib.power:  # nothing to write
                continue  # skip
            a = math.radians(pin.angle)  # direction into the body
            inner = t.map(QPointF(pin.x + (pin.length + 0.6) * math.cos(a), pin.y + (pin.length + 0.6) * math.sin(a)))  # just inside the body
            mid = t.map(QPointF(pin.x + pin.length / 2 * math.cos(a), pin.y + pin.length / 2 * math.sin(a)))  # middle of the pin
            outer_dir = t.map(QPointF(pin.x, pin.y)) - t.map(QPointF(pin.x + math.cos(a), pin.y + math.sin(a)))  # pointing out of the body
            p.setPen(QColor(C["ghost"] if self.ghost else C["text"]))  # text colour
            vertical = abs(outer_dir.y()) > 0.5  # pin points up or down
            if pin.name not in ("~", "") and show_names:  # named pin
                w = 1.05 * len(pin.name)  # text width guess in mm
                if vertical:  # write the name along the pin, reading upwards
                    p.save()  # keep state
                    p.translate(inner.x() + 0.7, inner.y() + (w if outer_dir.y() < -0.5 else 0))  # start inside the body
                    p.rotate(-90)  # vertical
                    p.drawText(QPointF(0, 0), pin.name)  # name
                    p.restore()  # back
                else:  # horizontal pin
                    pos = QPointF(inner.x() - (w if outer_dir.x() > 0.5 else 0), inner.y() + 0.7)  # left or right of the pin end
                    p.drawText(pos, pin.name)  # name
            if show_numbers:  # pin number beside the pin line
                if vertical:  # vertical pin: number to the left, reading upwards
                    p.save()  # keep state
                    p.translate(mid.x() - 0.3, mid.y() + 0.6)  # beside the pin
                    p.rotate(-90)  # vertical
                    p.drawText(QPointF(0, 0), pin.number)  # number
                    p.restore()  # back
                else:  # horizontal pin: number above the line
                    p.drawText(QPointF(mid.x() - 0.6, mid.y() - 0.4), pin.number)  # number
        font.setPixelSize(2)  # field text
        p.setFont(font)  # use it
        for f in self.sym.fields:  # Reference, Value ...
            if f.hidden or f.name not in ("Reference", "Value"):  # only the two main fields show
                continue  # skip
            p.setPen(QColor(C["ghost"] if self.ghost else C["select"] if self.highlight else C["text"]))  # colour
            if f.angle == 90:  # vertical text
                p.save()  # keep state
                p.translate(f.x, f.y)  # text origin
                p.rotate(-90)  # vertical
                p.drawText(QPointF(0, 0.7), f.value)  # text
                p.restore()  # back
            else:  # horizontal text
                p.drawText(QPointF(f.x, f.y + 0.7), f.value)  # text


class SchematicView(EditorView):  # the schematic canvas
    """Tools: select, place part, wire, net label, power port, no-connect. Keys while placing: Space, Shift+Space, X, Y, Tab, Esc, Backspace."""  # class purpose

    background = C["sheet"]  # cream paper
    grid_colour = C["grid"]  # faint grid
    probed = Signal(str, str, str)  # probe tool click: ("net", net name, "") or ("pin", reference, pin number) or ("part", reference, "")

    def __init__(self, doc: Schematic) -> None:  # build
        super().__init__()  # canvas setup
        self.doc = doc  # document being edited
        self.grid = 1.27  # 50 mil grid
        self.tool = "select"  # current tool
        self.ghost: SymbolItem | None = None  # part following the pointer
        self.ghost_sym: SchSymbol | None = None  # its data
        self.wire_pts: list[tuple[float, float]] = []  # committed corners of the wire being drawn
        self.wire_mode = 0  # 0 = horizontal first, 1 = vertical first, 2 = any angle (Shift+Space cycles)
        self.preview_items: list = []  # temporary items (wire ghost, label ghost)
        self.label_text = "NET1"  # next net label text
        self.power_id = "power:GND"  # next power port
        self.selected: list = []  # selected document items
        self.items_by_obj: dict[int, object] = {}  # id(document item) -> scene item
        self._drag_from: tuple[float, float] | None = None  # select-tool drag start
        self._drag_moved = False  # moved while dragging
        self._band: QGraphicsRectItem | None = None  # rubber band rectangle
        self.on_commit = None  # callback(name, before, after) set by the workspace (undo + save)
        self._before = None  # snapshot before the current edit
        self.highlight_net: str | None = None  # net shown in colour
        self.cursor = (0.0, 0.0)  # last snapped pointer position
        self.sim_voltages: dict[str, str] = {}  # net name -> operating-point text written on the sheet ("4.97 V")
        self.sim_currents: dict[str, str] = {}  # reference -> current text written beside the part ("12.3 mA")
        self.show_sim = True  # results visible on the sheet
        self.rebuild()  # first drawing

    # ---- drawing -------------------------------------------------------------------
    def rebuild(self) -> None:  # redraw every document item
        sc = self.scene()  # scene
        for it in list(sc.items()):  # remove everything (ghosts are re-added below)
            sc.removeItem(it)  # drop it
        self.items_by_obj.clear()  # forget
        w, h = PAPER.get(self.doc.paper, PAPER["A4"])  # sheet size
        sheet = sc.addRect(QRectF(0, 0, w, h), QPen(QColor(C["border"]), 0.35))  # sheet border
        sheet.setZValue(-10)  # behind everything
        inner = sc.addRect(QRectF(5, 5, w - 10, h - 10), QPen(QColor(C["border"]), 0.2))  # inner frame
        inner.setZValue(-10)  # behind
        tb = sc.addRect(QRectF(w - 115, h - 37, 110, 32), QPen(QColor(C["border"]), 0.2))  # title block area (bottom right, familiar place)
        tb.setZValue(-10)  # behind
        title = sc.addSimpleText(self.doc.title or "Axiom Studio schematic (KiCad format)")  # title text
        title.setBrush(QColor(C["text"]))  # dark text
        title.setScale(0.35)  # small
        title.setPos(w - 112, h - 34)  # in the title block
        net = self._net_points()  # points of the highlighted net
        for sym in self.doc.symbols:  # symbols
            item = SymbolItem(self, sym)  # item
            item.highlight = any(s is sym for s in self.selected)  # selected?
            if self.highlight_net:  # mark pins on the net
                item.net_pins = {pin.number for pin, at in self.doc.pins_of(sym) if (int(round(at[0] * 1000)), int(round(at[1] * 1000))) in net}  # pins there
            sc.addItem(item)  # add it
            self.items_by_obj[id(sym)] = item  # remember
        for wire in self.doc.wires:  # wires
            on = self.highlight_net and (int(round(wire.a[0] * 1000)), int(round(wire.a[1] * 1000))) in net  # on the highlighted net
            colour = C["select"] if any(s is wire for s in self.selected) else C["net"] if on else C["bus"] if wire.bus else C["wire"]  # colour
            line = sc.addLine(wire.a[0], wire.a[1], wire.b[0], wire.b[1], QPen(QColor(colour), 0.5 if wire.bus else 0.25 if not on else 0.45, Qt.SolidLine, Qt.RoundCap))  # line
            self.items_by_obj[id(wire)] = line  # remember
        for j in self.doc.junctions:  # dots
            dot = sc.addEllipse(j.at[0] - 0.5, j.at[1] - 0.5, 1.0, 1.0, QPen(Qt.NoPen), QBrush(QColor(C["junction"])))  # dot
            self.items_by_obj[id(j)] = dot  # remember
        for nc in self.doc.no_connects:  # crosses
            pen = QPen(QColor(C["select"] if any(s is nc for s in self.selected) else C["nc"]), 0.25)  # pen
            a = sc.addLine(nc.at[0] - 0.8, nc.at[1] - 0.8, nc.at[0] + 0.8, nc.at[1] + 0.8, pen)  # one stroke
            sc.addLine(nc.at[0] - 0.8, nc.at[1] + 0.8, nc.at[0] + 0.8, nc.at[1] - 0.8, pen)  # other stroke
            self.items_by_obj[id(nc)] = a  # remember
        for lab in self.doc.labels:  # labels
            self._draw_label(lab, any(s is lab for s in self.selected))  # draw it
        for t in self.doc.texts:  # notes
            item = sc.addSimpleText(t.text, _mm_font(1.8))  # text in mm units
            item.setBrush(QColor(C["select"] if any(s is t for s in self.selected) else C["text"]))  # colour
            item.setPos(t.at[0], t.at[1] - 1.5)  # place
            self.items_by_obj[id(t)] = item  # remember
        if self.show_sim and (self.sim_voltages or self.sim_currents):  # simulation results on the sheet
            self._draw_sim_overlay()  # voltage tags on nets, currents beside parts
        if self.ghost_sym is not None:  # keep the placing ghost
            self.ghost = SymbolItem(self, self.ghost_sym, ghost=True)  # ghost item
            self.ghost.setZValue(10)  # on top
            sc.addItem(self.ghost)  # show it
        self.preview_items = []  # previews were removed with the rest
        self._draw_preview()  # redraw previews

    def _draw_label(self, lab: NetLabel, selected: bool, ghost: bool = False) -> list:  # one net label (text above a short flag line)
        sc = self.scene()  # scene
        colour = QColor(C["ghost"] if ghost else C["select"] if selected else C["label"])  # colour
        text = sc.addSimpleText(lab.text, _mm_font(1.8))  # label text, 1.8 mm font like KiCad's 1.27 mm text plus line spacing
        text.setBrush(colour)  # colour
        right = lab.rot in (180, 270)  # text runs left of the point
        w = text.boundingRect().width()  # text width in mm
        text.setPos(lab.at[0] - (w if right else 0), lab.at[1] - 2.2)  # above the connection point
        items = [text]  # parts of the label
        if lab.kind == "global_label":  # flag outline around the text (port shape)
            box = sc.addRect(QRectF(lab.at[0] - (w + 1.2 if right else 0), lab.at[1] - 2.4, w + 1.2, 2.6), QPen(colour, 0.15))  # outline
            items.append(box)  # keep it
        else:  # local label: small tick at the point
            items.append(sc.addLine(lab.at[0], lab.at[1], lab.at[0] + (-1 if right else 1), lab.at[1], QPen(colour, 0.15)))  # tick
        if not ghost:  # real label
            self.items_by_obj[id(lab)] = text  # remember
        return items  # scene items

    def _net_anchor(self, net) -> tuple[float, float] | None:  # where a net's voltage tag goes: its label, else the middle of its longest wire, else a pin
        for lab in self.doc.labels:  # labels first (the familiar place to read a net)
            if (int(round(lab.at[0] * 1000)), int(round(lab.at[1] * 1000))) in net.points:  # on this net
                return (lab.at[0], lab.at[1] + 0.6)  # just under the label text
        wires = [w for w in self.doc.wires if (int(round(w.a[0] * 1000)), int(round(w.a[1] * 1000))) in net.points]  # its wires
        if wires:  # has wires
            w = max(wires, key=lambda w: abs(w.a[0] - w.b[0]) + abs(w.a[1] - w.b[1]))  # longest one
            return ((w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2)  # its middle
        pins = [p for p in net.pins if not p.ref.startswith("#")]  # real pins
        return pins[0].at if pins else (net.pins[0].at if net.pins else None)  # a pin, or nothing

    def _tag(self, text: str, x: float, y: float, fg: str, bg: str) -> None:  # one small boxed result text on the sheet
        sc = self.scene()  # scene
        item = sc.addSimpleText(text, _mm_font(1.6))  # text in mm units
        item.setBrush(QColor(fg))  # colour
        r = item.boundingRect()  # size
        rect = QRectF(x + 0.3, y - r.height() - 0.6, r.width() + 0.6, r.height() + 0.4)  # background box area
        placed = getattr(self, "_tag_rects", None)  # tags already on the sheet in this redraw
        if placed is None:  # first tag
            placed = self._tag_rects = []  # start the list
        for _ in range(12):  # move down until the tag no longer covers another (a few steps at most)
            if not any(rect.intersects(o) for o in placed):  # free spot
                break  # keep it
            rect.translate(0, r.height() + 0.5)  # one row lower
        placed.append(QRectF(rect))  # remember the spot
        item.setPos(rect.x() + 0.3, rect.y() + 0.2)  # text inside the box
        box = sc.addRect(rect, QPen(QColor(fg), 0.12), QBrush(QColor(bg)))  # background box
        box.setZValue(4)  # above wires
        item.setZValue(5)  # above its box

    def _draw_sim_overlay(self) -> None:  # operating-point voltages on nets and currents beside parts (like a simulator's "show operating point")
        self._tag_rects = []  # fresh collision list for this redraw
        for net in self.doc.nets():  # each net
            text = self.sim_voltages.get(net.name)  # its value
            at = self._net_anchor(net) if text else None  # where to write it
            if at is not None:  # has a place
                self._tag(text, at[0], at[1], C["sim_v"], C["sim_v_bg"])  # voltage tag
        for sym in self.doc.symbols:  # each part
            text = self.sim_currents.get(sym.ref)  # its current
            if text:  # known
                x0, y0, x1, y1 = self.doc.bbox(sym)  # body box
                self._tag(text, x1, y1 + 2.6, C["sim_i"], C["sim_i_bg"])  # under the body, right side

    def set_sim_results(self, voltages: dict[str, str], currents: dict[str, str]) -> None:  # show (or clear, with empty dicts) results on the sheet
        self.sim_voltages, self.sim_currents = dict(voltages), dict(currents)  # store
        self.rebuild()  # redraw

    def pin_at(self, p: tuple[float, float], tol: float = 1.0) -> tuple[str, str] | None:  # (reference, pin number) of the pin end under the pointer
        for sym in reversed(self.doc.symbols):  # top-most first
            if sym.ref.startswith("#"):  # power ports and flags are not parts
                continue  # skip
            for pin, at in self.doc.pins_of(sym):  # each pin end
                if abs(at[0] - p[0]) <= tol and abs(at[1] - p[1]) <= tol:  # close
                    return sym.ref, pin.number  # found
        return None  # no pin here

    def probe_at(self, x: float, y: float, alt: bool = False) -> None:  # probe click at a sheet point (tests and the assistant use the mouse code path)
        self.cursor = self.snap(QPointF(x, y))  # snapped point
        self._probe_click((x, y), alt)  # same as a click

    def _probe_click(self, raw: tuple[float, float], alt: bool = False) -> None:  # probe tool: what was clicked, as a net, a pin or a part
        pin = self.pin_at(raw)  # pin end first (current into that pin)
        if pin is not None and alt:  # Alt+click on a pin: its current
            self.probed.emit("pin", pin[0], pin[1])  # tell the workspace
            return  # done
        net = self.doc.net_at(self.cursor)  # net at the snapped point
        hit = self.doc.item_at(raw)  # item under the pointer
        if net is None and isinstance(hit, Wire):  # on the middle of a wire
            net = self.doc.net_at(hit.a)  # its net
        if net is None and isinstance(hit, NetLabel):  # on a label
            net = self.doc.net_at(hit.at)  # its net
        if net is None and pin is not None:  # on a pin end that is on no net
            self.probed.emit("pin", pin[0], pin[1])  # its current
            return  # done
        if net is not None:  # a net: voltage probe (red probe in the familiar simulator)
            self.highlight_net = net.name  # show which net
            self.rebuild()  # redraw
            self.probed.emit("net", net.name, "")  # tell the workspace
            return  # done
        if isinstance(hit, SchSymbol) and not hit.ref.startswith("#"):  # a part body: current probe (clamp probe)
            self.probed.emit("part", hit.ref, "")  # tell the workspace
            return  # done
        self.message.emit("Probe: click a wire for its voltage, a part for its current, or Alt+click a pin end for that pin's current.")  # hint

    def _net_points(self) -> set:  # point keys of the highlighted net
        if not self.highlight_net:  # nothing highlighted
            return set()  # empty
        net = next((n for n in self.doc.nets() if n.name == self.highlight_net), None)  # the net
        return net.points if net else set()  # its points

    def _draw_preview(self) -> None:  # wire and label previews follow the pointer
        sc = self.scene()  # scene
        for it in self.preview_items:  # old preview
            if it.scene() is sc:  # still there
                sc.removeItem(it)  # drop it
        self.preview_items = []  # empty
        if self.tool == "wire" and self.wire_pts:  # wire being drawn
            pts = self.wire_pts + self._wire_tail(self.wire_pts[-1], self.cursor)[1:]  # committed corners plus the moving tail
            for a, b in zip(pts, pts[1:]):  # each leg
                self.preview_items.append(sc.addLine(a[0], a[1], b[0], b[1], QPen(QColor(C["wire"]), 0.25, Qt.DashLine)))  # dashed leg
        elif self.tool == "label":  # label ghost
            self.preview_items += self._draw_label(NetLabel(self.label_text, self.cursor), False, True)  # ghost label
        elif self.tool == "noconnect":  # cross ghost
            x, y = self.cursor  # position
            pen = QPen(QColor(C["ghost"]), 0.25)  # grey
            self.preview_items += [sc.addLine(x - 0.8, y - 0.8, x + 0.8, y + 0.8, pen), sc.addLine(x - 0.8, y + 0.8, x + 0.8, y - 0.8, pen)]  # cross

    def _wire_tail(self, a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]]:  # path from the last corner to the pointer
        if self.wire_mode == 2:  # any angle
            return [a, b]  # straight
        return geom.manhattan_path(a, b, self.wire_mode == 0)  # 90 degree corner

    # ---- editing transactions --------------------------------------------------------------
    def begin(self) -> None:  # remember the state before an edit
        if self._before is None:  # not already inside an edit
            self._before = self.doc.snapshot()  # snapshot

    def commit(self, name: str) -> None:  # finish an edit: one undo step, save, redraw
        before = self._before if self._before is not None else self.doc.snapshot()  # state before
        self._before = None  # edit closed
        after = self.doc.snapshot()  # state after
        if self.on_commit:  # workspace wired undo and saving
            self.on_commit(name, before, after)  # record it
        self.rebuild()  # redraw
        self.changed.emit(name)  # tell listeners

    # ---- tools -----------------------------------------------------------------------
    def set_tool(self, tool: str) -> None:  # switch tool and clear previews
        self.tool = tool  # remember
        self.wire_pts = []  # no wire in progress
        if tool != "place":  # leaving the place tool
            self.ghost_sym = None  # no ghost
        self.rebuild()  # redraw
        hints = {"probe": "Probe: click a wire for its voltage, a part for its current, Alt+click a pin end for that pin's current. Esc stops.", "select": "Select: click a part or wire, drag to move, Delete removes. Alt+click shows a whole net.", "wire": "Wire: click to start, click to add corners, right-click or Esc to finish. Shift+Space changes the corner mode, Backspace removes the last corner.", "place": "Place: Space rotates, X / Y mirror, Tab edits properties, click places, Esc stops.", "label": "Net label: click a wire or pin. Tab changes the name; names ending in a number count up.", "power": "Power port: click to place. Tab chooses the rail.", "noconnect": "No-connect flag: click on an unused pin."}  # hints
        self.message.emit(hints.get(tool, ""))  # status bar
        self.setFocus()  # take keys

    def start_place(self, lib_id: str, value: str | None = None, footprint: str | None = None) -> bool:  # pick a part to place
        lib = self.doc.lib_symbol(lib_id)  # look it up
        if lib is None:  # unknown
            self.message.emit(f"{lib_id} is not in the library")  # explain
            return False  # nothing to place
        tmp = Schematic(self.doc.library)  # scratch document to build the ghost
        tmp.lib_symbols = self.doc.lib_symbols  # share embedded symbols
        tmp._lib_cache = self.doc._lib_cache  # share parsed symbols
        self.ghost_sym = tmp.place(lib_id, self.cursor[0], self.cursor[1], value=value, footprint=footprint)  # ghost data
        self.set_tool("place")  # switch tool
        return True  # placing

    def start_power(self, lib_id: str | None = None) -> None:  # place a power port
        self.power_id = lib_id or self.power_id  # remember the rail
        self.start_place(self.power_id)  # ghost
        self.tool = "power"  # power tool (places like a part)

    def _ghost_follow(self) -> None:  # move the ghost to the pointer
        if self.ghost_sym is None:  # nothing placing
            return  # done
        dx, dy = self.cursor[0] - self.ghost_sym.x, self.cursor[1] - self.ghost_sym.y  # offset
        self.ghost_sym.x, self.ghost_sym.y = self.cursor  # move it
        for f in self.ghost_sym.fields:  # fields follow
            f.x, f.y = round(f.x + dx, 4), round(f.y + dy, 4)  # move
        if self.ghost is not None:  # item exists
            self.ghost.prepareGeometryChange()  # size may change
            self.ghost.update()  # repaint

    def rotate_ghost(self, ccw: bool = True) -> None:  # Space (Shift+Space clockwise) while placing or moving
        if self.ghost_sym is not None:  # placing
            self.doc.rotate(self.ghost_sym, ccw)  # turn the ghost
            self.rebuild()  # redraw
        elif self.selected:  # moving or selected parts
            self.begin()  # undo step
            for s in self.selected:  # each selected part
                if isinstance(s, SchSymbol):  # only symbols turn
                    self.doc.rotate(s, ccw)  # turn it
                elif isinstance(s, NetLabel):  # labels turn their text
                    s.rot = (s.rot + (90 if ccw else 270)) % 360  # new angle
            self.commit("Rotate")  # record

    def mirror_ghost(self, axis: str) -> None:  # X (flip left-right) / Y (flip top-bottom) like the familiar tool
        kicad_axis = "y" if axis == "x" else "x"  # the familiar X key mirrors along the X direction (left to right): KiCad calls that mirror y
        if self.ghost_sym is not None:  # placing
            self.doc.mirror(self.ghost_sym, kicad_axis)  # flip the ghost
            self.rebuild()  # redraw
        elif self.selected:  # selected parts
            self.begin()  # undo step
            for s in self.selected:  # each one
                if isinstance(s, SchSymbol):  # symbols flip
                    self.doc.mirror(s, kicad_axis)  # flip
            self.commit("Mirror")  # record

    def cancel(self) -> None:  # Esc: finish the wire, stop placing, or clear the selection
        if self.tool == "wire" and len(self.wire_pts) > 0:  # wire in progress
            self.wire_pts = []  # drop the unfinished leg
            self.rebuild()  # redraw
            return  # stay in the wire tool (second Esc leaves it)
        if self.tool != "select":  # any other tool
            self.set_tool("select")  # back to select
            return  # done
        self.selected = []  # clear selection
        self.highlight_net = None  # clear net highlight
        self.rebuild()  # redraw
        self.selection_changed.emit([])  # tell the properties panel

    def unwind(self) -> None:  # Backspace while wiring: remove the last corner
        if self.tool == "wire" and self.wire_pts:  # wire in progress
            self.wire_pts.pop()  # drop a corner
            self._draw_preview()  # redraw the preview

    def cycle_corner_mode(self) -> None:  # Shift+Space while wiring: 90 degrees horizontal first, vertical first, any angle
        self.wire_mode = (self.wire_mode + 1) % 3  # next mode
        self.message.emit(["Corner: 90° start horizontal", "Corner: 90° start vertical", "Corner: any angle"][self.wire_mode])  # tell the user
        self._draw_preview()  # redraw

    # ---- mouse --------------------------------------------------------------------------
    def tool_press(self, p: QPointF, event=None) -> None:  # left click
        self.cursor = self.snap(p)  # snapped point
        alt = bool(event and event.modifiers() & Qt.AltModifier)  # Alt held
        if self.tool == "probe":  # simulation probe
            self._probe_click((p.x(), p.y()), alt)  # voltage or current
            return  # done
        if self.tool in ("place", "power") and self.ghost_sym is not None:  # drop the part
            self.begin()  # undo step
            g = self.ghost_sym  # ghost data
            sym = self.doc.place(g.lib_id, g.x, g.y, g.rot, g.mirror, g.unit, value=g.value, footprint=g.footprint)  # real part
            sym.fields = [type(f)(f.name, f.value, f.x, f.y, f.angle, f.hidden) for f in g.fields]  # same field layout as the ghost
            self.doc.annotate()  # new parts and power ports get a number at once (familiar auto-increment)
            self._connect_pins(sym)  # pins dropped on wire ends join them
            self.commit(f"Place {sym.ref}")  # record
            self.start_place(g.lib_id, g.value, g.footprint)  # keep placing the same part
            if self.tool != "power" and self.doc.lib_symbol(g.lib_id).power:  # stay in the power tool
                self.tool = "power"  # restore
            for attr in ("rot", "mirror"):  # keep the orientation for the next one
                setattr(self.ghost_sym, attr, getattr(g, attr))  # copy
            return  # done
        if self.tool == "wire":  # wire tool
            if not self.wire_pts:  # first click starts
                self.wire_pts = [self.cursor]  # start point
            else:  # next click adds the legs up to here
                tail = self._wire_tail(self.wire_pts[-1], self.cursor)[1:]  # new corners
                self.wire_pts += tail  # keep them
                if self._ends_on_connection(self.cursor):  # clicked on a pin or wire: finish like the familiar tool
                    self._finish_wire()  # commit
                    return  # done
            self._draw_preview()  # redraw
            return  # done
        if self.tool == "label":  # net label
            self.begin()  # undo step
            self.doc.labels.append(NetLabel(self.label_text, self.cursor))  # place it
            self.commit(f"Net label {self.label_text}")  # record
            self.label_text = _increment(self.label_text)  # next name counts up
            return  # done
        if self.tool == "noconnect":  # flag
            self.begin()  # undo step
            self.doc.no_connects.append(NoConnect(self.cursor))  # place it
            self.commit("No-connect flag")  # record
            return  # done
        hit = self.doc.item_at((p.x(), p.y()))  # select tool: what is under the pointer
        if alt:  # Alt+click: highlight the whole net
            net = self.doc.net_at(self.cursor)  # net under the pointer
            if net is None and isinstance(hit, Wire):  # on a wire
                net = self.doc.net_at(hit.a)  # its net
            self.highlight_net = net.name if net else None  # remember
            self.rebuild()  # redraw
            self.message.emit(f"Net {net.name}: {len(net.pins)} pins" if net else "No net here")  # status
            return  # done
        shift = bool(event and event.modifiers() & Qt.ShiftModifier)  # add to selection
        if hit is None:  # empty space: start a rubber band
            if not shift:  # replace selection
                self.selected = []  # clear
            self._band = self.scene().addRect(QRectF(p, p), QPen(QColor(C["select"]), 0.2, Qt.DashLine))  # band
            self._drag_from = (p.x(), p.y())  # start
            self.rebuild_selection()  # redraw
            return  # done
        if not any(s is hit for s in self.selected):  # new selection
            self.selected = (self.selected + [hit]) if shift else [hit]  # select it
        self._drag_from = self.cursor  # drag start (snapped)
        self._drag_moved = False  # not moved yet
        self.begin()  # undo step for a possible move
        self._attached = self._attached_wire_ends()  # wire ends that follow the moved pins
        self.rebuild_selection()  # redraw

    def tool_move(self, p: QPointF, event=None) -> None:  # pointer moved
        self.cursor = self.snap(p)  # snapped point
        if self.tool in ("place", "power"):  # ghost follows
            self._ghost_follow()  # move it
            return  # done
        if self.tool in ("wire", "label", "noconnect"):  # previews follow
            self._draw_preview()  # redraw
            return  # done
        if self._band is not None and self._drag_from is not None:  # rubber band
            self._band.setRect(QRectF(QPointF(*self._drag_from), p).normalized())  # grow it
            return  # done
        if self._drag_from is not None and self.selected and event is not None and event.buttons() & Qt.LeftButton or (self._drag_from is not None and event is None and self.selected):  # dragging the selection
            dx, dy = self.cursor[0] - self._drag_from[0], self.cursor[1] - self._drag_from[1]  # snapped offset
            if dx or dy:  # moved
                self.doc.move(self.selected, dx, dy)  # move parts
                for wire, end in getattr(self, "_attached", []):  # drag connected wire ends along (keeps connections)
                    pt = getattr(wire, end)  # current end
                    setattr(wire, end, (round(pt[0] + dx, 4), round(pt[1] + dy, 4)))  # move it
                self._drag_from = self.cursor  # new start
                self._drag_moved = True  # moved
                self.rebuild()  # redraw

    def tool_release(self, p: QPointF, event=None) -> None:  # button released
        if self._band is not None:  # finish the rubber band
            r = self._band.rect()  # area
            self.scene().removeItem(self._band)  # remove band
            self._band = None  # done
            self._drag_from = None  # done
            for obj in self.doc.symbols + self.doc.wires + self.doc.labels + self.doc.no_connects + self.doc.junctions + self.doc.texts:  # everything
                item = self.items_by_obj.get(id(obj))  # its scene item
                if item is not None and r.contains(item.sceneBoundingRect()):  # fully inside the band (familiar rule)
                    if not any(s is obj for s in self.selected):  # not yet selected
                        self.selected.append(obj)  # select it
            self.rebuild_selection()  # redraw
            return  # done
        if self._drag_from is not None:  # finish a move
            self._drag_from = None  # done
            if self._drag_moved:  # really moved
                self.doc.add_needed_junctions()  # new T joins get dots
                self.commit("Move")  # record
            else:  # just a click
                self._before = None  # nothing changed
            self._drag_moved = False  # reset

    def tool_double(self, p: QPointF, event=None) -> None:  # double click
        if self.tool == "wire":  # finish the wire
            self._finish_wire()  # commit
        elif self.tool == "select":  # open properties of the item
            hit = self.doc.item_at((p.x(), p.y()))  # item
            if hit is not None:  # something there
                self.selected = [hit]  # select it
                self.rebuild_selection()  # tell the panel

    def tool_cancel_step(self) -> None:  # right click: end the wire
        if self.tool == "wire" and self.wire_pts:  # wire in progress
            self._finish_wire()  # commit what was drawn
        elif self.tool != "select":  # other tools
            self.set_tool("select")  # leave the tool

    def modal_keys(self) -> list[str]:  # keys the running tool needs now; the shortcut manager lets these through to this view
        placing = self.tool in ("place", "power") or (self.tool == "select" and self._drag_from is not None and self.selected)  # placing or moving
        if placing:  # part or port on the cursor
            return ["Space", "X", "Y", "Tab", "Esc"]  # rotate, mirror, properties, cancel
        if self.tool == "wire":  # drawing a wire
            return ["Shift+Space", "Backspace", "Esc"]  # corner mode, unwind, finish
        if self.tool == "probe":  # probing simulation results
            return ["Esc"]  # stop probing
        if self.tool in ("label", "noconnect"):  # placing a label or flag
            return ["Tab", "Esc"]  # properties, cancel
        if self.tool == "select" and self.selected:  # something picked
            return ["Delete", "Esc"]  # delete, clear
        return []  # idle: every key goes to the shared shortcut list

    def keyPressEvent(self, event) -> None:  # modal keys while a tool runs (the shortcut registry owns the other keys)
        key, mods = event.key(), event.modifiers()  # key and modifiers
        placing = self.tool in ("place", "power") or (self.tool == "select" and self._drag_from is not None and self.selected)  # placing or moving
        if self.tool == "wire" and key == Qt.Key_Space and mods & Qt.ShiftModifier:  # corner mode
            self.cycle_corner_mode()  # next mode
        elif self.tool == "wire" and key == Qt.Key_Backspace:  # unwind
            self.unwind()  # remove a corner
        elif placing and key == Qt.Key_Space:  # rotate
            self.rotate_ghost(not (mods & Qt.ShiftModifier))  # Space anticlockwise, Shift+Space clockwise
        elif placing and key == Qt.Key_X:  # mirror left-right
            self.mirror_ghost("x")  # flip
        elif placing and key == Qt.Key_Y:  # mirror top-bottom
            self.mirror_ghost("y")  # flip
        elif self.tool in ("place", "power", "label") and key == Qt.Key_Tab:  # properties of the object being placed
            self.message.emit("Edit the part in the Properties panel, then click to place")  # hint
            self.selection_changed.emit([self.ghost_sym] if self.ghost_sym else [self.label_text])  # show it in the panel
        elif key == Qt.Key_Escape:  # cancel
            self.cancel()  # step back
        elif key == Qt.Key_Delete and self.tool == "select":  # delete selection
            self.delete_selection()  # remove
        else:  # anything else
            super().keyPressEvent(event)  # default handling

    # ---- helpers ---------------------------------------------------------------------------
    def rebuild_selection(self) -> None:  # redraw and tell the properties panel
        self.rebuild()  # redraw
        self.selection_changed.emit(list(self.selected))  # notify

    def _attached_wire_ends(self) -> list[tuple[Wire, str]]:  # wire ends touching pins of the selected parts
        pts = set()  # pin points
        for s in self.selected:  # selected parts
            if isinstance(s, SchSymbol):  # symbols
                pts |= {(int(round(at[0] * 1000)), int(round(at[1] * 1000))) for _p, at in self.doc.pins_of(s)}  # their pins
        out = []  # (wire, "a" or "b")
        for w in self.doc.wires:  # each wire
            if any(w is s for s in self.selected):  # moved as a whole
                continue  # skip
            for end in ("a", "b"):  # both ends
                pt = getattr(w, end)  # point
                if (int(round(pt[0] * 1000)), int(round(pt[1] * 1000))) in pts:  # on a moved pin
                    out.append((w, end))  # follows
        return out  # list

    def _ends_on_connection(self, p: tuple[float, float]) -> bool:  # a pin, wire or label is at this point
        k = (int(round(p[0] * 1000)), int(round(p[1] * 1000)))  # key
        for s in self.doc.symbols:  # pins
            if any((int(round(at[0] * 1000)), int(round(at[1] * 1000))) == k for _p, at in self.doc.pins_of(s)):  # pin here
                return True  # yes
        return any(geom.on_segment(p, w.a, w.b) for w in self.doc.wires)  # on a wire

    def _finish_wire(self) -> None:  # commit the wire being drawn
        pts = [p for i, p in enumerate(self.wire_pts) if i == 0 or not geom.same(p, self.wire_pts[i - 1])]  # drop repeats
        self.wire_pts = []  # reset
        if len(pts) >= 2:  # at least one leg
            self.begin()  # undo step
            self.doc.add_wire(pts)  # add it
            self.commit("Place wire")  # record
        else:  # nothing drawn
            self.rebuild()  # clear the preview

    def _connect_pins(self, sym: SchSymbol) -> None:  # dots where a new part's pins land on wires
        self.doc.add_needed_junctions()  # dots where needed
        self.doc.split_wires()  # break wires at the new pins' dots

    def delete_selection(self) -> None:  # Delete key
        if not self.selected:  # nothing selected
            return  # done
        self.begin()  # undo step
        self.doc.remove(self.selected)  # remove them
        self.selected = []  # clear
        self.commit("Delete")  # record
        self.selection_changed.emit([])  # tell the panel

    def select_ref(self, ref: str) -> bool:  # cross-probe: select a part by reference and show it
        sym = next((s for s in self.doc.symbols if s.ref == ref), None)  # find it
        if sym is None:  # not here
            return False  # nothing
        self.selected = [sym]  # select it
        self.rebuild_selection()  # redraw
        self.centre_on_mm(sym.x, sym.y)  # show it
        return True  # found

    def fit_document(self) -> None:  # View > Fit document (V, D)
        w, h = PAPER.get(self.doc.paper, PAPER["A4"])  # sheet size
        self.fit(QRectF(0, 0, w, h))  # whole sheet

    def fit_all(self) -> None:  # View > Fit all objects (V, F)
        boxes = [self.doc.bbox(s) for s in self.doc.symbols] + [(min(w.a[0], w.b[0]), min(w.a[1], w.b[1]), max(w.a[0], w.b[0]), max(w.a[1], w.b[1])) for w in self.doc.wires]  # every item
        if not boxes:  # empty sheet
            self.fit_document()  # show the sheet
            return  # done
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)  # top left
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)  # bottom right
        self.fit(QRectF(x0, y0, x1 - x0, y1 - y0))  # zoom to them

    # ---- test and assistant helpers (same code paths as the mouse) ------------------------
    def click(self, x: float, y: float) -> None:  # simulate a left click at a sheet point
        self.tool_move(QPointF(x, y))  # move there first (ghosts follow)
        self.tool_press(QPointF(x, y))  # press
        self.tool_release(QPointF(x, y))  # release

    def drag(self, x0: float, y0: float, x1: float, y1: float) -> None:  # simulate a left drag
        self.tool_press(QPointF(x0, y0))  # press
        self.tool_move(QPointF(x1, y1))  # move (no event: treated as button held)
        self.tool_release(QPointF(x1, y1))  # release


def _mm_font(size_mm: float) -> QFont:  # font whose size is given in scene units (the sheet is drawn in mm)
    font = QFont("Arial")  # readable sans font
    font.setPixelSize(max(1, round(size_mm)))  # Qt needs whole pixels; 1 px = 1 mm here
    return font  # ready


def _increment(text: str) -> str:  # NET1 -> NET2, D0 -> D1 (familiar auto-increment of label names)
    m = re.match(r"^(.*?)(\d+)$", text)  # trailing number
    return f"{m.group(1)}{int(m.group(2)) + 1}" if m else text  # next name
