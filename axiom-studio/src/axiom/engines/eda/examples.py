"""Ready-made example designs for the Circuit and PCB workspace (File > Open example, tests and screenshots)."""  # module purpose

from __future__ import annotations  # modern type hints

from .board import Board  # board document
from .library import Library  # parts
from .schematic import NetLabel, SchSymbol, Schematic  # sheet document

EXAMPLES = {"led_driver": "Two-channel LED driver (RB-1 status lights)"}  # id -> title shown in the menu


def _pin(sch: Schematic, sym: SchSymbol, number: str) -> tuple[float, float]:  # world position of one pin
    return dict((p.number, xy) for p, xy in sch.pins_of(sym))[number]  # look it up


def _put(sch: Schematic, lib_id: str, pin: str, target: tuple[float, float], rot: float = 0.0, value: str | None = None) -> SchSymbol:  # place a part so one of its pins lands on a point
    sym = sch.place(lib_id, 0.0, 0.0, rot, value=value)  # place at the origin first
    px, py = _pin(sch, sym, pin)  # where that pin ended up
    sch.move([sym], target[0] - px, target[1] - py)  # shift the part (and its text fields) so the pin sits on the target
    return sym  # placed part


def led_driver(lib: Library | None = None) -> Schematic:  # two NPN switches, each lighting an LED, fed from a 4-pin header
    sch = Schematic(lib)  # empty sheet
    roles: dict[str, SchSymbol] = {}  # role name -> placed part (refs are only known after annotation)
    j1 = sch.place("Axiom:Conn_01x04", 38.1, 76.2, value="Conn_01x04")  # power and control header
    for number, text in zip("1234", ["+5V", "CTRL1", "CTRL2", "GND"]):  # header pinout: supply on the outside pins, controls in the middle
        x, y = _pin(sch, j1, number)  # pin end
        if text in ("+5V", "GND"):  # supply pins: wire left, then up to +5V or down to GND
            corner = (round(x - 7.62, 4), y)  # where the wire turns (far enough out that the flag text clears the header)
            end = (corner[0], round(y + (-5.08 if text == "+5V" else 5.08), 4))  # port position
            sch.add_wire([(x, y), corner, end])  # two-segment wire
            sch.place(f"power:{text}", end[0], end[1])  # port: +5V arrow up, GND bars down
            sch.place("power:PWR_FLAG", corner[0], corner[1], rot=90)  # flag at the corner tells ERC the header feeds this net
        else:  # control pins get net labels
            end = (round(x - 10.16, 4), y)  # stub end to the left
            sch.add_wire([(x, y), end])  # stub wire
            sch.labels.append(NetLabel(text, end, rot=180))  # label reading to the left of the stub end
    c1 = sch.place("Axiom:C", 58.42, 78.74, value="100n")  # supply decoupling
    for number, port in (("1", "power:+5V"), ("2", "power:GND")):  # top to +5V, bottom to ground
        x, y = _pin(sch, c1, number)  # pin end
        sch.place(port, x, y)  # port right on the pin
    for ch, x0 in ((1, 88.9), (2, 129.54)):  # two identical channels
        q = sch.place("Axiom:Q_NPN_BCE", x0, 101.6, value="MMBT3904")  # switching transistor
        bx, by = _pin(sch, q, "1")  # base pin
        rb = _put(sch, "Axiom:R", "1", (bx - 5.08, by), rot=90, value="4k7")  # base resistor, lying down
        if _pin(sch, rb, "2")[0] > _pin(sch, rb, "1")[0]:  # pin 2 ended up on the right side
            rb = (sch.symbols.remove(rb), _put(sch, "Axiom:R", "2", (bx - 5.08, by), rot=90, value="4k7"))[1]  # re-place it with pin 2 towards the base
        sch.add_wire([_pin(sch, rb, "1") if _pin(sch, rb, "1")[0] > _pin(sch, rb, "2")[0] else _pin(sch, rb, "2"), (bx, by)])  # resistor to base
        outer = "2" if _pin(sch, rb, "1")[0] > _pin(sch, rb, "2")[0] else "1"  # the resistor end away from the base
        ox, oy = _pin(sch, rb, outer)  # its position
        sch.add_wire([(ox, oy), (ox - 2.54, oy)])  # stub to the left
        sch.labels.append(NetLabel(f"CTRL{ch}", (round(ox - 2.54, 4), oy), rot=180))  # control label reading to the left
        cx, cy = _pin(sch, q, "2")  # collector
        led = _put(sch, "Axiom:LED", "1", (cx, cy - 5.08), rot=270, value="LED")  # LED standing up, cathode down
        if _pin(sch, led, "2")[1] > _pin(sch, led, "1")[1]:  # anode ended up below the cathode
            led = (sch.symbols.remove(led), _put(sch, "Axiom:LED", "1", (cx, cy - 5.08), rot=90, value="LED"))[1]  # turn the other way
        sch.add_wire([(cx, cy), _pin(sch, led, "1")])  # collector to cathode
        ax, ay = _pin(sch, led, "2")  # anode
        rc = _put(sch, "Axiom:R", "2", (ax, ay - 5.08), value="330")  # LED current resistor, standing
        sch.add_wire([(ax, ay), _pin(sch, rc, "2")])  # anode to resistor
        tx, ty = _pin(sch, rc, "1")  # resistor top
        sch.place("power:+5V", tx, ty)  # supply port
        ex, ey = _pin(sch, q, "3")  # emitter
        sch.place("power:GND", ex, ey)  # ground port
        roles.update({f"Q{ch}": q, f"RB{ch}": rb, f"D{ch}": led, f"RC{ch}": rc})  # remember this channel's parts
    roles.update({"J1": j1, "C1": c1})  # header and capacitor
    sch.annotate(reset=True)  # R1, R2 ... in order
    sch.example_roles = {role: sym.ref for role, sym in roles.items()}  # role -> reference, used to place the board
    return sch  # finished sheet


def led_driver_board(sch: Schematic, lib: Library | None = None) -> Board:  # 40 x 30 mm board with the parts placed in rows (not routed)
    board = Board(lib or sch.library)  # empty board
    board.set_rect_outline(100.0, 80.0, 140.0, 110.0)  # board edge
    board.update_from_schematic(sch, apply=True)  # parts and nets from the sheet
    roles = getattr(sch, "example_roles", {})  # role -> reference from led_driver()
    by_role = {"J1": (104.0, 95.0, 0), "C1": (110.0, 86.0, 90)}  # header on the left, capacitor near it
    for ch, x in ((1, 121.0), (2, 133.0)):  # channel columns
        by_role[f"Q{ch}"] = (x, 102.0, 0)  # transistor
        by_role[f"D{ch}"] = (x, 94.0, 90)  # LED above it
        by_role[f"RB{ch}"] = (x - 6.0, 102.0, 0)  # base resistor beside it
        by_role[f"RC{ch}"] = (x, 86.0, 90)  # LED resistor on top
    spots = {roles.get(role, role): spot for role, spot in by_role.items()}  # reference -> spot
    for fp in board.footprints:  # each part
        if fp.ref in spots:  # known spot
            fp.x, fp.y, fp.rot = spots[fp.ref]  # move it there
    return board  # placed board
