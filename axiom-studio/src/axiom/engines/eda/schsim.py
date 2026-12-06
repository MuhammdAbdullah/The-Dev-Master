"""Simulate straight from the drawn schematic, LTspice style: netlist from the sheet, ngspice run, results back on the sheet.

The sheet's own text notes that start with a dot (".tran 1m", ".ac dec 50 10 1meg", ".model ...") are SPICE directives,
as in LTspice. Every net keeps its schematic name, so a click on a wire or pin finds its voltage or current again.
Parts without a model are left out and listed; power rails that nothing drives get an ideal supply, and say so.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # name cleaning and rail voltages
from dataclasses import dataclass, field  # plain records

from ..spice import SimResult, format_value  # engine results and number formatting

GROUND_NAMES = ("GND", "0", "GNDA", "GNDD", "VSS", "AGND", "DGND", "GNDPWR")  # nets that become SPICE node 0
DEFAULT_ANALYSIS = ".op"  # what runs when the sheet has no analysis directive (operating point, like a first LTspice run)
SIM_LIMITS = ("Simulated from the drawn schematic with ngspice. Parts without a model are left out (listed). "  # what this run did
              "Generic diode, transistor and MOSFET models are used unless a part has a Sim.Model field; "  # model quality
              "op-amps are ideal (gain 100k, output not limited to the supply). ")  # op-amp limit
GENERIC_MODELS = {  # generic models written by Axiom (not any vendor's part); a Sim.Model field replaces them
    "D": "D(Is=1e-14 N=1.8 Rs=0.5 Cjo=2p)",  # small-signal silicon diode
    "LED": "D(Is=1e-19 N=2 Rs=2 Cjo=10p)",  # red LED, about 1.8 V at 10 mA
    "NPN": "NPN(Is=1e-14 Bf=150 Vaf=100 Cje=8p Cjc=4p Tf=0.4n Tr=200n)",  # small-signal NPN
    "PNP": "PNP(Is=1e-14 Bf=150 Vaf=100 Cje=8p Cjc=4p Tf=0.4n Tr=200n)",  # small-signal PNP
    "NMOS": "NMOS(Level=1 Vto=1.5 Kp=0.2 Lambda=0.01 Cgso=50p Cgdo=20p)",  # small logic-level N-channel MOSFET
    "PMOS": "PMOS(Level=1 Vto=-1.5 Kp=0.1 Lambda=0.01 Cgso=50p Cgdo=20p)",  # small P-channel MOSFET
}  # end of generic models


@dataclass  # plain record
class PinCurrent:  # how to read the current flowing into one pin from the results
    vector: str  # result vector name, e.g. "i(r1)" or "i(@q1[ic])"
    sign: float = 1.0  # +1 when the vector already means "into this pin", -1 when it means "out of it"


@dataclass  # plain record
class SchNetlist:  # the netlist built from a sheet, with the maps that lead back to the drawing
    text: str  # full SPICE netlist (title line to .end)
    node_of_net: dict[str, str]  # schematic net name -> SPICE node ("0" for ground)
    node_of_pin: dict[tuple[str, str], str]  # (reference, pin number) -> SPICE node
    pin_currents: dict[tuple[str, str], PinCurrent]  # (reference, pin number) -> how to read its current
    part_current: dict[str, str]  # reference -> main current vector (two-pin parts, transistor collector/drain)
    skipped: list[str]  # references left out (no model)
    notes: list[str]  # plain notes for the Messages panel (assumed supplies, generic models, no ground ...)
    directives: list[str]  # directives taken from the sheet's text notes

    def analyses(self) -> list[str]:  # analysis directives in the netlist
        return [ln for ln in self.text.splitlines() if ln.split()[:1] and ln.split()[0].lower() in (".op", ".tran", ".ac", ".dc", ".noise", ".tf")]  # analysis lines


def spice_node(name: str) -> str:  # schematic net name -> SPICE node name
    if name.upper() in GROUND_NAMES:  # ground
        return "0"  # SPICE ground
    node = re.sub(r"[^A-Za-z0-9_]", "_", name).strip("_") or "n"  # only safe characters
    return node if not node[0].isdigit() else "n" + node  # SPICE nodes should not start with a digit (avoid clashes with "0")


def rail_voltage(name: str) -> float | None:  # "+5V" -> 5.0, "+3V3" -> 3.3, "-12V" -> -12.0, "VCC" -> None (unknown)
    m = re.fullmatch(r"([+-]?)(\d+)V(\d*)", name.strip().upper())  # KiCad rail naming such as +3V3, +12V, -5V
    if not m:  # not a numbered rail
        return None  # unknown
    value = float(f"{m.group(2)}.{m.group(3) or 0}")  # 3V3 -> 3.3
    return -value if m.group(1) == "-" else value  # sign


def sheet_directives(doc) -> list[str]:  # SPICE lines written as text notes on the sheet (LTspice style ".tran 1m")
    out = []  # directive lines
    for t in doc.texts:  # each note
        for line in t.text.replace("\\n", "\n").splitlines():  # notes can hold several lines
            line = line.strip()  # tidy
            if line.startswith(".") and line.lower() not in (".end", ".control", ".endc"):  # a directive (control blocks are not passed through)
                out.append(line)  # keep it
    return out  # in sheet order


def normalise_directive(line: str) -> str:  # LTspice spellings that ngspice reads differently
    parts = line.split()  # words
    if parts and parts[0].lower() == ".tran":  # transient
        args = parts[1:]  # its arguments
        try:  # numbers in SPICE notation
            from ..spice import parse_value  # "10m" -> 0.01
            if len(args) == 1:  # ".tran 10m" (LTspice: stop time only)
                stop = parse_value(args[0])  # stop time
                return f".tran {stop / 1000:g} {args[0]}"  # 1000 points
            if len(args) >= 2 and parse_value(args[0]) == 0:  # ".tran 0 10m ..." (LTspice: step 0 means automatic)
                stop = parse_value(args[1])  # stop time
                return " ".join([".tran", f"{stop / 1000:g}"] + args[1:])  # ngspice needs a real print step
        except ValueError:  # not a number (a .param name): leave it to ngspice
            return line  # unchanged
    return line  # unchanged


def _pins_in_order(doc, sym) -> list[str]:  # pin numbers in SPICE order for this part
    lib = doc.lib_symbol(sym.lib_id)  # its drawing
    numbers = sorted({p.number for p in (lib.unit_pins(sym.unit) if lib else [])}, key=lambda n: (len(n), n))  # 1, 2, 3 ... 10
    if sym.get("Sim.Pins"):  # explicit order, e.g. "1=+ 2=-" (KiCad's Sim.Pins field)
        numbers = [pair.split("=")[0] for pair in sym.get("Sim.Pins").split()]  # pin numbers in SPICE order
    return numbers  # ordered pins


def _pin_by_name(doc, sym, *names: str) -> str | None:  # pin number of the first pin whose name matches (B, C, E, G, D, S, +, -)
    lib = doc.lib_symbol(sym.lib_id)  # drawing
    for want in names:  # in order of preference
        for p in (lib.unit_pins(sym.unit) if lib else []):  # each pin
            if p.name.upper() == want.upper():  # match
                return p.number  # its number
    return None  # not found


def _spice_value(v: str) -> str:  # "4k7" -> "4.7k", "100nF" -> "100n", "10 Ω" -> "10", "1M" -> "1Meg"
    v = v.replace("Ω", "").replace("ohm", "").replace("Ohm", "").strip()  # drop the ohm sign
    v = re.sub(r"(?<=[\dpnumkKM])[FH]$", "", v).strip()  # drop a trailing farad or henry unit
    m = re.match(r"^(\d+)([pnumkKMR])(\d+)$", v)  # European style 4k7
    if m:  # found
        mult = "" if m.group(2) == "R" else m.group(2)  # R means decimal point only
        v = f"{m.group(1)}.{m.group(3)}{mult}"  # SPICE style
    return re.sub(r"^([\d.]+)M$", r"\1Meg", v)  # M means mega on schematics but milli in SPICE


def _kind(doc, sym) -> str:  # SPICE element kind for a placed part: R, C, L, V, I, D, LED, NPN, PNP, NMOS, PMOS, OPAMP or ""
    explicit = sym.get("Sim.Device").upper()  # KiCad-style field wins
    if explicit in ("R", "C", "L", "V", "I", "D", "NPN", "PNP", "NMOS", "PMOS", "OPAMP", "LED"):  # known
        return explicit  # use it
    name = sym.lib_id.split(":")[-1].upper()  # symbol name such as Q_NPN_BCE
    if name.startswith("LED"):  # LEDs
        return "LED"  # LED
    if "NPN" in name:  # NPN transistors
        return "NPN"  # NPN
    if "PNP" in name:  # PNP transistors
        return "PNP"  # PNP
    if "NMOS" in name or "NFET" in name:  # N-channel MOSFET
        return "NMOS"  # NMOS
    if "PMOS" in name or "PFET" in name:  # P-channel MOSFET
        return "PMOS"  # PMOS
    if "OPAMP" in name or name.startswith("OPA") or name.startswith("LM358"):  # op-amps
        return "OPAMP"  # op-amp
    letter = sym.ref.rstrip("0123456789?")[:1].upper()  # reference letter
    return letter if letter in ("R", "C", "L", "V", "I", "D") else ""  # passives, sources and diodes by letter


def build(doc, title: str = "Axiom schematic", analyses: list[str] | None = None, auto_supplies: bool = True) -> SchNetlist:  # sheet -> netlist with maps
    nets = doc.nets()  # connectivity
    node_of_net: dict[str, str] = {}  # net -> node
    node_of_pin: dict[tuple[str, str], str] = {}  # pin -> node
    used: dict[str, str] = {}  # node -> first net that took it (two nets must not share a node by accident)
    for net in nets:  # each net
        node = spice_node(net.name)  # its node
        if node != "0" and used.get(node, net.name) != net.name:  # another net already cleaned to the same text
            node = f"{node}_{len(used)}"  # make it unique
        used.setdefault(node, net.name)  # remember
        node_of_net[net.name] = node  # keep
        for p in net.pins:  # pins on it
            node_of_pin[(p.ref, p.number)] = node  # keep
    lines, skipped, notes = [title], [], []  # netlist, left-out parts, notes
    models: dict[str, str] = {}  # model name -> .model text
    pin_currents: dict[tuple[str, str], PinCurrent] = {}  # current readers
    part_current: dict[str, str] = {}  # main current per part
    driven: set[str] = set()  # nodes tied to a voltage source
    generic_used: list[str] = []  # parts on generic models

    def node(sym, number: str) -> str:  # node of one pin (unconnected pins get their own node)
        return node_of_pin.get((sym.ref, number), f"nc_{spice_node(sym.ref)}_{number}")  # floating pin node

    for sym in doc.parts():  # each real part
        kind = _kind(doc, sym)  # what it is
        pins = _pins_in_order(doc, sym)  # SPICE pin order
        ref = sym.ref  # reference
        value = (sym.get("Sim.Params") or sym.value).strip()  # parameters or value
        low = ref.lower()  # SPICE vectors are lower case
        if kind in ("R", "C", "L") and len(pins) == 2:  # passives
            lines.append(f"{ref} {node(sym, pins[0])} {node(sym, pins[1])} {_spice_value(value)}")  # element
        elif kind in ("V", "I") and len(pins) == 2:  # sources: pin 1 is +
            text = value if any(c.isalpha() for c in value.replace("e", "")) else f"DC {_spice_value(value)}"  # bare numbers are DC
            name = ref if ref.upper().startswith(kind) else f"{kind}{ref}"  # SPICE needs the right first letter
            lines.append(f"{name} {node(sym, pins[0])} {node(sym, pins[1])} {text}")  # source
            low = name.lower()  # vector name follows the element name
            if kind == "V":  # voltage source
                driven.update({node(sym, pins[0]), node(sym, pins[1])})  # both ends are driven
        elif kind in ("D", "LED") and len(pins) == 2:  # diode: KiCad pin 1 is the cathode, SPICE wants the anode first
            k = _pin_by_name(doc, sym, "K") or pins[0]  # cathode pin
            a = _pin_by_name(doc, sym, "A") or pins[1]  # anode pin
            mname = f"D_{ref}"  # model name
            models[mname] = f".model {mname} {sym.get('Sim.Model') or GENERIC_MODELS[kind]}"  # model
            if not sym.get("Sim.Model"):  # generic
                generic_used.append(ref)  # note it
            lines.append(f"{ref} {node(sym, a)} {node(sym, k)} {mname}")  # element
            pin_currents[(ref, a)] = PinCurrent(f"i(@{low}[id])", 1.0)  # into the anode
            pin_currents[(ref, k)] = PinCurrent(f"i(@{low}[id])", -1.0)  # out of the cathode
            part_current[ref] = f"i(@{low}[id])"  # forward current
            continue  # currents done
        elif kind in ("NPN", "PNP"):  # bipolar transistor
            c, b, e = (_pin_by_name(doc, sym, "C"), _pin_by_name(doc, sym, "B"), _pin_by_name(doc, sym, "E"))  # pins by name
            if not (c and b and e):  # pins not named
                skipped.append(ref)  # cannot map
                continue  # next part
            mname = f"Q_{ref}"  # model name
            models[mname] = f".model {mname} {sym.get('Sim.Model') or GENERIC_MODELS[kind]}"  # model
            if not sym.get("Sim.Model"):  # generic
                generic_used.append(ref)  # note it
            name = ref if ref.upper().startswith("Q") else f"Q{ref}"  # SPICE needs Q
            low = name.lower()  # vector name
            lines.append(f"{name} {node(sym, c)} {node(sym, b)} {node(sym, e)} {mname}")  # element
            for pin, term in ((c, "ic"), (b, "ib"), (e, "ie")):  # each terminal
                pin_currents[(ref, pin)] = PinCurrent(f"i(@{low}[{term}])", 1.0)  # ngspice gives terminal currents flowing in
            part_current[ref] = f"i(@{low}[ic])"  # collector current
            continue  # currents done
        elif kind in ("NMOS", "PMOS"):  # MOSFET (body tied to source)
            d, g, s = (_pin_by_name(doc, sym, "D"), _pin_by_name(doc, sym, "G"), _pin_by_name(doc, sym, "S"))  # pins by name
            if not (d and g and s):  # pins not named
                skipped.append(ref)  # cannot map
                continue  # next part
            mname = f"M_{ref}"  # model name
            models[mname] = f".model {mname} {sym.get('Sim.Model') or GENERIC_MODELS[kind]}"  # model
            if not sym.get("Sim.Model"):  # generic
                generic_used.append(ref)  # note it
            name = ref if ref.upper().startswith("M") else f"M{ref}"  # SPICE needs M
            low = name.lower()  # vector name
            lines.append(f"{name} {node(sym, d)} {node(sym, g)} {node(sym, s)} {node(sym, s)} {mname} W=1m L=2u")  # element
            for pin, term in ((d, "id"), (g, "ig"), (s, "is")):  # each terminal
                pin_currents[(ref, pin)] = PinCurrent(f"i(@{low}[{term}])", 1.0)  # terminal currents flowing in
            part_current[ref] = f"i(@{low}[id])"  # drain current
            continue  # currents done
        elif kind == "OPAMP":  # ideal op-amp as a voltage-controlled voltage source
            plus, minus, out = (_pin_by_name(doc, sym, "+"), _pin_by_name(doc, sym, "-"), _pin_by_name(doc, sym, "~", "OUT"))  # pins by name
            if not (plus and minus and out):  # cannot tell the pins apart
                skipped.append(ref)  # leave it out
                continue  # next part
            lines.append(f"E{ref} {node(sym, out)} 0 {node(sym, plus)} {node(sym, minus)} 100k")  # ideal amplifier
            driven.add(node(sym, out))  # output is driven
            notes.append(f"{ref}: ideal op-amp (gain 100k, no supply limits, no bandwidth limit).")  # honest note
            continue  # no pin currents
        else:  # no model
            skipped.append(ref)  # report it
            continue  # next part
        vec = f"i(@{low}[current])" if kind == "I" else f"i({low})"  # ngspice names current-source currents differently
        pin_currents[(ref, pins[0])] = PinCurrent(vec, 1.0)  # current into the first SPICE pin
        pin_currents[(ref, pins[1])] = PinCurrent(vec, -1.0)  # and out of the second
        part_current[ref] = vec  # main current
    if auto_supplies:  # rails named by power ports but driven by nothing get an ideal supply
        for net in nets:  # each net
            n = node_of_net[net.name]  # its node
            v = rail_voltage(net.name)  # voltage from the name
            if n == "0" or v is None or n in driven or not any(p.ref.startswith("#") for p in net.pins):  # not a power-port rail, or already driven
                continue  # leave it
            src = f"V_RAIL_{n}"  # source name
            lines.append(f"{src} {n} 0 DC {v:g}")  # ideal supply
            notes.append(f"{net.name}: no source drives this rail, so an ideal {v:g} V supply was added for the simulation.")  # honest note
    if generic_used:  # parts on generic models
        notes.append(f"Generic models (not the real parts): {', '.join(generic_used)}. Add a Sim.Model field to use a real model.")  # honest note
    if skipped:  # parts left out
        notes.append(f"Not simulated (no model): {', '.join(skipped)}.")  # honest note
    if "0" not in node_of_net.values():  # nothing tied to ground
        notes.append("No ground net (GND) on the sheet: every voltage needs a reference, so the simulation will fail. Place a GND power port.")  # clear warning
    lines += sorted(models.values())  # models
    directives = sheet_directives(doc)  # LTspice-style text directives
    directives = [normalise_directive(d) for d in directives]  # LTspice spellings to ngspice ones
    chosen = list(analyses) if analyses else [d for d in directives if d.split()[0].lower() in (".op", ".tran", ".ac", ".dc", ".noise", ".tf")]  # analyses
    if not chosen:  # nothing on the sheet
        chosen = [DEFAULT_ANALYSIS]  # operating point
        notes.append("No analysis on the sheet, so a DC operating point (.op) was run. Use Simulate > Edit simulation command to add .tran or .ac.")  # tell the user
    if not any(c.split()[0].lower() == ".op" for c in chosen):  # operating point too, so voltages can be written on the sheet
        chosen = [".op"] + chosen  # cheap extra analysis
    lines += [d for d in directives if d.split()[0].lower() not in (".op", ".tran", ".ac", ".dc", ".noise", ".tf")]  # .model, .param, .ic, .options ...
    lines += chosen  # analyses
    lines.append(".options rshunt=1e12")  # a very large resistor from every node to ground keeps floating pins from stopping the run
    lines.append(".end")  # end of netlist
    return SchNetlist("\n".join(lines) + "\n", node_of_net, node_of_pin, pin_currents, part_current, skipped, notes, directives)  # done


@dataclass  # plain record
class ProbeTrace:  # one curve for the plot pane
    label: str  # legend text, e.g. "V(OUT)" or "I(R1)"
    x: list[float]  # x values
    y: list  # y values (complex for AC)
    unit: str  # V or A
    x_unit: str  # s, Hz or V


@dataclass  # plain record
class SchSimResult:  # one run of the drawn schematic
    netlist: SchNetlist  # what was simulated, with the maps back to the sheet
    result: SimResult  # engine output
    probes: list[str] = field(default_factory=list)  # probe labels added so far

    def label(self) -> str:  # honesty line for every result
        return self.result.label()  # engine, fidelity and limits

    def main_kind(self) -> str:  # analysis whose waveforms the plot shows (tran first, then ac, dc, noise; op as a last resort)
        kinds = self.result.kinds()  # what ran
        return next((k for k in ("tran", "ac", "dc", "noise") if k in kinds), "op")  # first match

    def _op(self):  # the operating-point plot or None
        try:  # .op may have failed
            return self.result.plot("op")  # plot
        except KeyError:  # not there
            return None  # nothing

    def net_voltage(self, net: str) -> float | None:  # DC operating-point voltage of a schematic net
        n = self.netlist.node_of_net.get(net)  # its node
        op = self._op()  # operating point
        if n is None or op is None:  # unknown net or no .op
            return None  # nothing to show
        if n == "0":  # ground
            return 0.0  # by definition
        try:  # vector may be missing
            v = op.get(f"v({n.lower()})")[0]  # one value
        except KeyError:  # not saved
            return None  # nothing
        return v.real if isinstance(v, complex) else float(v)  # volts

    def op_voltages(self) -> dict[str, float]:  # every net's operating-point voltage
        out = {}  # result
        for net in self.netlist.node_of_net:  # each net
            v = self.net_voltage(net)  # its voltage
            if v is not None:  # known
                out[net] = v  # keep
        return out  # net -> volts

    def pin_current(self, ref: str, pin: str) -> float | None:  # DC current flowing into one pin (amps)
        reader = self.netlist.pin_currents.get((ref, pin))  # how to read it
        op = self._op()  # operating point
        if reader is None or op is None:  # unknown pin or no .op
            return None  # nothing
        try:  # vector may be missing
            v = op.get(reader.vector)[0]  # one value
        except KeyError:  # not saved (Xyce, for example)
            return None  # nothing
        return reader.sign * (v.real if isinstance(v, complex) else float(v))  # amps into the pin

    def part_currents(self) -> dict[str, float]:  # main DC current of every part that has one
        out = {}  # result
        op = self._op()  # operating point
        for ref, vec in self.netlist.part_current.items():  # each part
            try:  # vector may be missing
                v = op.get(vec)[0] if op is not None else None  # value
            except KeyError:  # not saved
                v = None  # nothing
            if v is not None:  # known
                out[ref] = v.real if isinstance(v, complex) else float(v)  # amps
        return out  # ref -> amps

    def probe_net(self, net: str) -> ProbeTrace:  # waveform of a net's voltage in the main analysis (click on a wire)
        kind = self.main_kind()  # analysis
        p = self.result.plot(kind)  # its plot
        n = self.netlist.node_of_net.get(net)  # node
        if n is None:  # not a net of this run
            raise KeyError(f"Net {net} was not part of the last simulation; run again after editing the sheet.")  # clear error
        y = [0.0] * len(p.x) if n == "0" else p.get(f"v({n.lower()})")  # values
        self.probes.append(f"V({net})")  # remember
        return ProbeTrace(f"V({net})", p.x, y, "V", _x_unit(kind))  # curve

    def probe_pin(self, ref: str, pin: str | None = None) -> ProbeTrace:  # waveform of a pin's current (click on a part or pin)
        kind = self.main_kind()  # analysis
        p = self.result.plot(kind)  # its plot
        if pin is not None and (ref, pin) in self.netlist.pin_currents:  # a known pin
            reader = self.netlist.pin_currents[(ref, pin)]  # reader
            label = f"I({ref}:{pin})"  # LTspice writes Ix(Q1:C) for transistor pins
        elif ref in self.netlist.part_current:  # whole part
            reader = PinCurrent(self.netlist.part_current[ref], 1.0)  # main current
            label = f"I({ref})"  # legend
        else:  # no current available
            raise KeyError(f"No current is available for {ref} (left out of the simulation, or an ideal op-amp).")  # clear error
        y = [reader.sign * v for v in p.get(reader.vector)]  # values with the right sign
        self.probes.append(label)  # remember
        return ProbeTrace(label, p.x, y, "A", _x_unit(kind))  # curve

    def summary(self) -> str:  # one line for the console
        v = self.op_voltages()  # voltages
        return f"Simulated {len(self.netlist.part_current)} part(s), {len(v)} net voltage(s); analyses: {', '.join(self.result.kinds())}"  # line


def _x_unit(kind: str) -> str:  # x-axis unit of an analysis
    return {"tran": "s", "ac": "Hz", "noise": "Hz", "dc": "V"}.get(kind, "")  # unit


def format_overlay(value: float, unit: str) -> str:  # short text written on the sheet, e.g. "4.97 V" or "12.3 mA"
    return format_value(value, unit, 3)  # three significant digits, like LTspice's cursor readout


def simulate(doc, engine, title: str = "Axiom schematic", analyses: list[str] | None = None, auto_supplies: bool = True) -> SchSimResult:  # build, run, wrap
    net = build(doc, title, analyses, auto_supplies)  # netlist with maps
    result = engine.simulate(net.text)  # run (analyses are already in the text)
    result.limits = SIM_LIMITS + result.limits  # what this kind of run cannot know
    if any("Generic models" in n for n in net.notes):  # generic transistor or diode models
        result.fidelity = "Medium"  # not the real parts
    return SchSimResult(net, result)  # wrapped result
