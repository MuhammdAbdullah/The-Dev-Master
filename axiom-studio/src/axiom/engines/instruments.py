"""Virtual instruments: the bench, its sources and the eight instruments, measuring circuits through the SPICE engine."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # maths helpers
import re  # netlist checks
from dataclasses import dataclass, field  # simple records

from . import sigrok  # logic analyser decoders
from .spice import (Analysis, Netlist, SimResult, SpiceEngine, evaluate, format_value, measure,  # SPICE engine pieces
                    parse_value, spectrum)  # helpers

# Fidelity of each instrument as stated in the requirements document.
FIDELITY = {"multimeter": "High", "clamp": "Medium", "scope": "High", "generator": "High", "logic": "High",  # electronics bench
            "psu": "High", "insulation": "Low", "multifunction": "Medium"}  # panel testers

# What each instrument does not model (shown under every reading).
LIMITS = {  # instrument -> honesty text
    "multimeter": "Ideal meter on a simulated circuit: no lead resistance, noise, drift or calibration error; 10 MΩ input when loading is on.",  # DMM
    "clamp": "Reads the simulated conductor current exactly; no jaw position error, stray fields or 10 mA resolution noise beyond rounding.",  # clamp
    "scope": "Ideal probe and front end: no probe loading or bandwidth limit, sample points come from the SPICE time steps.",  # scope
    "generator": "Ideal source behind a 50 Ω output resistor; no output noise, jitter or amplitude flatness error.",  # generator
    "logic": sigrok.DECODE_LIMITS,  # logic analyser
    "psu": "Current limit is checked at the operating point (constant voltage or constant current); limit transients are not modelled.",  # supply
    "insulation": "Resistances from the panel model only; moisture, temperature, surface leakage, dielectric absorption and cable ageing are not modelled.",  # insulation
    "multifunction": "Practice checks on a simulated panel model, not a verification to IEC 60204-1; limits shown are reference values to check against your edition of the standard.",  # MFT
}  # end of limits

NOT_A_CERTIFICATE = ("Readings are for design, learning and fault-finding practice, not a substitute for a calibrated "  # fixed line
                     "instrument or for testing by a competent person. Nothing here certifies safety or compliance.")  # never a certificate

_TIME_VARYING = re.compile(r"\b(SIN|PULSE|PWL|SFFM|AM|EXP|TRNOISE|TRRANDOM)\s*\(", re.IGNORECASE)  # source functions that change over time


@dataclass  # plain record
class Reading:  # one instrument result
    instrument: str  # which instrument
    value: float | None  # main number (None for text-only results)
    unit: str  # unit of the value
    text: str  # display text, e.g. "4.998 V" or "OL"
    engine: str  # what computed it
    fidelity: str  # High, Medium, Low
    limits: str  # what is not modelled
    details: dict = field(default_factory=dict)  # extra values (mode, range, per-test results)

    def label(self) -> str:  # honesty line for the screen and the run report
        return f"{self.engine}. Fidelity: {self.fidelity}. Not modelled: {self.limits}"  # one line


# ----------------------------------------------------------------------------- bench sources


@dataclass  # plain record
class FunctionGenerator:  # sine, square, triangle, ramp, sweep or DC into a node
    node: str = ""  # output node (empty = not connected)
    ref: str = "0"  # return node
    waveform: str = "sine"  # sine, square, triangle, ramp, sweep, dc
    frequency: float = 1000.0  # Hz
    amplitude: float = 1.0  # volts peak-to-peak
    offset: float = 0.0  # DC offset in volts
    duty: float = 50.0  # square duty in percent
    sweep_stop: float = 10000.0  # sweep end frequency
    sweep_time: float = 0.01  # sweep duration in seconds
    output_impedance: float = 50.0  # ohms
    enabled: bool = True  # output on

    def spice_lines(self) -> list[str]:  # netlist lines for the source
        if not (self.enabled and self.node):  # output off or not connected
            return []  # nothing
        a = self.amplitude / 2.0  # peak amplitude
        f = max(self.frequency, 1e-6)  # avoid zero
        period = 1.0 / f  # one cycle
        w = self.waveform  # shape
        if w == "sine":  # sine wave
            src = f"SIN({self.offset:g} {a:g} {f:g})"  # SPICE sine
        elif w == "square":  # square wave
            edge = period * 1e-3  # 0.1 % edges
            high = period * self.duty / 100.0 - edge  # high time
            src = f"PULSE({self.offset - a:g} {self.offset + a:g} 0 {edge:g} {edge:g} {max(high, edge):g} {period:g})"  # SPICE pulse
        elif w == "triangle":  # symmetric triangle
            src = f"PULSE({self.offset - a:g} {self.offset + a:g} 0 {period / 2:g} {period / 2:g} {period * 1e-6:g} {period:g})"  # slow edges
        elif w == "ramp":  # sawtooth rising
            src = f"PULSE({self.offset - a:g} {self.offset + a:g} 0 {period * 0.999:g} {period * 1e-3:g} {period * 1e-6:g} {period:g})"  # slow rise, fast fall
        elif w == "sweep":  # linear chirp written as a PWL table
            pts = []  # time/value pairs
            n = int(min(20000, max(200, 20 * self.sweep_stop * self.sweep_time)))  # points: 20 per cycle of the top frequency, capped
            for k in range(n + 1):  # each point
                t = self.sweep_time * k / n  # time
                phase = 2 * math.pi * (f * t + (self.sweep_stop - f) * t * t / (2 * self.sweep_time))  # chirp phase
                pts.append(f"{t:.9g} {self.offset + a * math.sin(phase):.6g}")  # point
            src = "PWL(" + " ".join(pts) + ")"  # SPICE PWL
        else:  # DC
            src = f"DC {self.offset:g}"  # plain DC
        dc = "" if w == "dc" else f"DC {self.offset:g} "  # DC value for the operating point
        return [f"Vfg fg_int {self.ref} {dc}AC {a:g} {src}".replace("DC DC", "DC"),  # source (AC magnitude for Bode sweeps)
                f"Rfg_out fg_int {self.node} {self.output_impedance:g}"]  # output resistor


@dataclass  # plain record
class PowerSupply:  # bench supply with a current limit
    name: str = "1"  # channel name
    node: str = ""  # + terminal node (empty = not connected)
    ref: str = "0"  # - terminal node
    voltage: float = 5.0  # set voltage
    current_limit: float = 1.0  # amps
    enabled: bool = True  # output on
    mode: str = "CV"  # CV or CC after the last check

    def spice_lines(self) -> list[str]:  # netlist lines for the present mode
        if not (self.enabled and self.node):  # off or not connected
            return []  # nothing
        if self.mode == "CC":  # in current limit
            return [f"Ipsu{self.name} {self.ref} {self.node} DC {self.current_limit:g}"]  # pushes the limit current into the node
        return [f"Vpsu{self.name} {self.node} {self.ref} DC {self.voltage:g}"]  # constant voltage


# ----------------------------------------------------------------------------- the bench


class Bench:  # the circuit under test plus the bench sources; every instrument measures through it
    """One bench per project. Instruments read the circuit by running the SPICE engine."""  # class purpose

    def __init__(self, engine: SpiceEngine | None = None, netlist: str = "") -> None:  # set up
        self.engine = engine or SpiceEngine()  # SPICE engine
        self.netlist = netlist  # circuit under test
        self.generator = FunctionGenerator()  # one function generator
        self.supplies = [PowerSupply("1"), PowerSupply("2")]  # two supply channels
        self.last_result: SimResult | None = None  # latest run (for the logic analyser and reports)

    def source_lines(self) -> list[str]:  # netlist lines added by bench sources
        lines = list(self.generator.spice_lines())  # generator
        for psu in self.supplies:  # each supply
            lines += psu.spice_lines()  # its source
        return lines  # all lines

    def nets(self) -> list[str]:  # nets a probe can touch
        return Netlist(self.netlist).nodes() if self.netlist else []  # from the circuit

    def components(self) -> list[str]:  # components a clamp can go round
        return [e.name for e in Netlist(self.netlist).elements()] if self.netlist else []  # designators

    def time_varying(self) -> bool:  # does anything change over time?
        return bool(_TIME_VARYING.search(self.netlist)) or (self.generator.enabled and bool(self.generator.node) and self.generator.waveform != "dc")  # sources

    def window(self) -> float:  # default measuring window for AC readings
        if self.generator.enabled and self.generator.node and self.generator.waveform not in ("dc", "sweep"):  # generator running
            return 10.0 / max(self.generator.frequency, 1e-3)  # ten cycles
        m = re.search(r"SIN\s*\(\s*\S+\s+\S+\s+(\S+)", self.netlist, re.IGNORECASE)  # first sine source frequency
        if m:  # found
            try:  # may be a parameter
                return 10.0 / parse_value(m.group(1))  # ten cycles
            except ValueError:  # not a number
                pass  # fall through
        return 0.02  # one 50 Hz cycle

    def run(self, analyses: list[Analysis], extra: list[str] | None = None, base: str | None = None) -> SimResult:  # simulate the bench
        self._check_supplies(base)  # settle CV/CC first
        lines = self.source_lines() + list(extra or [])  # sources and instrument loads
        result = self.engine.simulate(base if base is not None else self.netlist, analyses, lines)  # run
        self.last_result = result  # remember
        return result  # done

    def _check_supplies(self, base: str | None = None) -> None:  # decide constant voltage or constant current for each supply
        active = [p for p in self.supplies if p.enabled and p.node]  # connected supplies
        if not active:  # nothing to check
            return  # done
        for p in active:  # start in CV
            p.mode = "CV"  # constant voltage
        res = self.engine.simulate(base if base is not None else self.netlist, [Analysis.op()], self.source_lines())  # operating point
        op = res.plot("op")  # its values
        for p in active:  # each supply
            delivered = -op.current(f"vpsu{p.name}")[0].real  # SPICE current into + is negative when supplying
            if abs(delivered) > p.current_limit:  # over the limit
                p.mode = "CC"  # switch to constant current

    def supply_status(self) -> list[dict]:  # voltage and current shown on the supply front panel
        out = []  # one row per supply
        active = [p for p in self.supplies if p.enabled and p.node]  # connected supplies
        if not active:  # none
            return out  # empty
        self._check_supplies()  # settle the modes
        op = self.engine.simulate(self.netlist, [Analysis.op()], self.source_lines()).plot("op")  # operating point
        for p in active:  # each supply
            v = op.voltage(p.node, p.ref)[0].real  # terminal voltage
            i = p.current_limit if p.mode == "CC" else -op.current(f"vpsu{p.name}")[0].real  # output current
            out.append({"name": p.name, "mode": p.mode, "voltage": v, "current": i})  # row
        return out  # rows


# ----------------------------------------------------------------------------- instruments


def _reading(inst: str, value: float | None, unit: str, text: str, engine: str, details: dict | None = None) -> Reading:  # build a reading
    return Reading(inst, value, unit, text, engine, FIDELITY[inst], LIMITS[inst], details or {})  # fill in fidelity and limits


class Multimeter:  # V, A, Ω, continuity and diode test
    """Digital multimeter. Voltage readings can include the 10 MΩ input load."""  # class purpose

    MODES = ("DC V", "AC V", "DC A", "AC A", "Ω", "Continuity", "Diode")  # dial positions
    COUNTS = 60000  # display counts (6000-count class meter shown with extra digit)

    def __init__(self, bench: Bench) -> None:  # attach to the bench
        self.bench = bench  # bench
        self.loading = True  # include 10 MΩ input resistance
        self.input_resistance = 10e6  # ohms

    def measure(self, mode: str, red: str, black: str = "0") -> Reading:  # read the meter
        b = self.bench  # bench
        if mode in ("Ω", "Continuity", "Diode"):  # source-free tests
            return self._ohms(mode, red, black)  # separate path
        if mode in ("DC A", "AC A"):  # current: red is a component name (meter in series with it)
            return self._amps(mode, red)  # separate path
        load = [f"Rdmm {red} {black} {self.input_resistance:g}"] if self.loading else []  # meter input load
        if not b.time_varying() and mode == "DC V":  # steady circuit
            res = b.run([Analysis.op()], load)  # operating point
            v = res.plot("op").voltage(red, black)[0].real  # voltage
        else:  # changing circuit: average or true RMS over the window
            win = b.window()  # measuring window
            res = b.run([Analysis.tran(2 * win, win / 2000)], load)  # settle one window, measure the next
            tr = res.plot("tran")  # transient
            x, y = tr.x, tr.voltage(red, black)  # waveform
            keep = [i for i, t in enumerate(x) if t >= win]  # second window only
            xs, ys = [x[i] for i in keep], [y[i] for i in keep]  # trimmed waveform
            if mode == "DC V":  # average
                v = measure(xs, ys, "avg")  # mean
            else:  # true RMS of the AC part
                mean = measure(xs, ys, "avg")  # DC part
                v = math.sqrt(max(measure(xs, ys, "rms") ** 2 - mean ** 2, 0.0))  # AC RMS
        return self._display("multimeter", v, "V", res.engine, {"mode": mode, "red": red, "black": black, "loading": self.loading})  # show it

    def _amps(self, mode: str, element: str) -> Reading:  # current through a component
        b = self.bench  # bench
        if not b.time_varying() and mode == "DC A":  # steady circuit
            res = b.run([Analysis.op()])  # operating point
            i = res.plot("op").current(element)[0].real  # current
        else:  # changing circuit
            win = b.window()  # window
            res = b.run([Analysis.tran(2 * win, win / 2000)])  # transient
            tr = res.plot("tran")  # result
            keep = [k for k, t in enumerate(tr.x) if t >= win]  # second window
            xs, ys = [tr.x[k] for k in keep], [tr.current(element)[k] for k in keep]  # trimmed
            mean = measure(xs, ys, "avg")  # DC part
            i = mean if mode == "DC A" else math.sqrt(max(measure(xs, ys, "rms") ** 2 - mean ** 2, 0.0))  # DC or AC RMS
        return self._display("multimeter", i, "A", res.engine, {"mode": mode, "element": element, "burden": "0 V (ideal)"})  # show it

    def _ohms(self, mode: str, red: str, black: str) -> Reading:  # resistance, continuity or diode drop with power removed
        net = Netlist(self.bench.netlist)  # copy of the circuit
        for el in net.elements():  # switch every source off, as a meter needs a dead circuit
            if el.kind == "V":  # voltage source -> short
                net.lines[el.index] = f"{el.name} {el.nodes[0]} {el.nodes[1]} DC 0"  # 0 V
            elif el.kind == "I":  # current source -> open
                net.lines[el.index] = f"{el.name} {el.nodes[0]} {el.nodes[1]} DC 0"  # 0 A
        test_i = 1e-3 if mode != "Ω" else 1e-4  # test current
        line = [f"Idmm {black} {red} DC {test_i:g}", f"Rdmm_leak {red} {black} 1e12"]  # current into red; tiny leak keeps the matrix solvable
        res = self.bench.engine.simulate(net.text(), [Analysis.op()], line)  # operating point without bench sources
        v = res.plot("op").voltage(red, black)[0].real  # voltage across the probes
        details = {"mode": mode, "red": red, "black": black, "test_current": test_i}  # what was done
        if mode == "Diode":  # diode test shows the drop
            if v > 3.0:  # open circuit voltage of the meter
                return _reading("multimeter", None, "V", "OL", res.engine, details)  # over limit
            return self._display("multimeter", v, "V", res.engine, details)  # forward drop
        r = v / test_i  # resistance
        if mode == "Continuity":  # beep below 50 Ω
            details["beep"] = r < 50.0  # threshold
            text = ("Beep " if r < 50.0 else "") + ("OL" if r > 60e6 else format_value(r, "Ω"))  # display
            return _reading("multimeter", None if r > 60e6 else r, "Ω", text, res.engine, details)  # result
        if r > 60e6 or r < 0:  # above the top range or nonsense
            return _reading("multimeter", None, "Ω", "OL", res.engine, details)  # over limit
        return self._display("multimeter", r, "Ω", res.engine, details)  # resistance

    def _display(self, inst: str, value: float, unit: str, engine: str, details: dict) -> Reading:  # round like a real display
        if abs(value) > 1000 and unit == "V":  # top voltage range
            return _reading(inst, None, unit, "OL", engine, details)  # over limit
        digits = 5 if abs(value) >= 1e-9 else 1  # 60000 counts is about 4.8 digits
        rounded = float(f"{value:.{digits}g}")  # display rounding
        return _reading(inst, rounded, unit, format_value(rounded, unit, digits), engine, details)  # reading


class CurrentClamp:  # clamp meter round a component lead or wire
    """DC, AC (true RMS) and inrush (peak over the first 100 ms)."""  # class purpose

    MODES = ("DC A", "AC A", "Inrush")  # dial positions
    RESOLUTION = 0.01  # amps

    def __init__(self, bench: Bench) -> None:  # attach to the bench
        self.bench = bench  # bench

    def measure(self, mode: str, element: str) -> Reading:  # read the clamp
        b = self.bench  # bench
        if mode == "Inrush":  # peak current after switch-on
            res = b.run([Analysis.tran(0.1, 1e-5)])  # first 100 ms
            tr = res.plot("tran")  # result
            i = max((abs(v.real if isinstance(v, complex) else v) for v in tr.current(element)), default=0.0)  # peak
        elif not b.time_varying() and mode == "DC A":  # steady circuit
            res = b.run([Analysis.op()])  # operating point
            i = res.plot("op").current(element)[0].real  # current
        else:  # changing circuit
            win = b.window()  # window
            res = b.run([Analysis.tran(2 * win, win / 2000)])  # transient
            tr = res.plot("tran")  # result
            keep = [k for k, t in enumerate(tr.x) if t >= win]  # second window
            xs, ys = [tr.x[k] for k in keep], [tr.current(element)[k] for k in keep]  # trimmed
            mean = measure(xs, ys, "avg")  # DC part
            i = mean if mode == "DC A" else math.sqrt(max(measure(xs, ys, "rms") ** 2 - mean ** 2, 0.0))  # DC or AC RMS
        rounded = round(i / self.RESOLUTION) * self.RESOLUTION  # clamp resolution
        return _reading("clamp", rounded, "A", format_value(rounded, "A", 4), res.engine, {"mode": mode, "element": element})  # reading


@dataclass  # plain record
class ScopeChannel:  # one oscilloscope channel
    source: str = ""  # probe expression, e.g. "V(out)" or "I(R1)" (empty = off)
    volts_per_div: float = 1.0  # vertical scale
    offset: float = 0.0  # vertical position in volts
    coupling: str = "DC"  # DC or AC
    enabled: bool = True  # shown


@dataclass  # plain record
class ScopeCapture:  # one triggered acquisition
    t: list[float]  # time relative to the trigger
    traces: dict[str, list[float]]  # channel label -> values
    triggered: bool  # trigger found
    measurements: dict[str, dict[str, float]]  # channel -> name -> value
    reading: Reading  # honesty and engine


class Oscilloscope:  # four channels, edge trigger, cursors and measurements
    """Runs a transient long enough for the timebase, then finds the trigger like a real scope."""  # class purpose

    def __init__(self, bench: Bench) -> None:  # attach to the bench
        self.bench = bench  # bench
        self.channels = [ScopeChannel() for _ in range(4)]  # CH1..CH4
        self.time_per_div = 1e-3  # seconds per division (10 divisions)
        self.trigger_channel = 0  # CH1
        self.trigger_level = 0.0  # volts
        self.trigger_slope = "rising"  # rising or falling
        self.trigger_mode = "auto"  # auto, normal, single
        self.pretrigger = 0.5  # fraction of the screen before the trigger
        self.settle_time = 0.0  # seconds to skip before looking for a trigger
        self.math = ""  # math channel expression, e.g. "V(in)-V(out)"

    def acquire(self) -> ScopeCapture:  # run and capture one screen
        span = 10 * self.time_per_div  # screen width
        tstop = self.settle_time + 3 * span  # room to find a trigger
        res = self.bench.run([Analysis.tran(tstop, span / 1000)])  # transient
        tr = res.plot("tran")  # result
        x = tr.x  # time
        raw: dict[str, list[float]] = {}  # channel values over the whole run
        for n, ch in enumerate(self.channels, start=1):  # each channel
            if ch.enabled and ch.source:  # in use
                vals = [v.real if isinstance(v, complex) else v for v in evaluate(tr, ch.source)]  # probe values
                if ch.coupling == "AC":  # remove the DC part
                    mean = measure(x, vals, "avg")  # average
                    vals = [v - mean for v in vals]  # AC only
                raw[f"CH{n}"] = vals  # keep
        if self.math:  # math channel
            raw["MATH"] = [v.real if isinstance(v, complex) else v for v in evaluate(tr, self.math)]  # computed trace
        trig_key = f"CH{self.trigger_channel + 1}"  # trigger source
        t_trig = None  # trigger time
        if trig_key in raw:  # trigger channel in use
            y = raw[trig_key]  # its values
            earliest = self.settle_time + self.pretrigger * span  # need room before the trigger
            for i in range(1, len(x)):  # look for the edge
                if x[i] < earliest:  # too early
                    continue  # skip
                a, b = y[i - 1] - self.trigger_level, y[i] - self.trigger_level  # offsets
                if (self.trigger_slope == "rising" and a < 0 <= b) or (self.trigger_slope == "falling" and a > 0 >= b):  # edge found
                    t_trig = x[i - 1] + (x[i] - x[i - 1]) * (-a) / (b - a) if b != a else x[i]  # interpolated time
                    break  # first edge only
        triggered = t_trig is not None  # found?
        if not triggered:  # no edge
            if self.trigger_mode == "normal" or self.trigger_mode == "single":  # wait for trigger
                t_trig = None  # nothing shown
            t_trig = self.settle_time + self.pretrigger * span  # auto: free-run screen
        t0 = t_trig - self.pretrigger * span  # left edge
        t1 = t0 + span  # right edge
        idx = [i for i, t in enumerate(x) if t0 <= t <= t1]  # samples on screen
        t_rel = [x[i] - t_trig for i in idx]  # time from trigger
        traces = {k: [v[i] for i in idx] for k, v in raw.items()}  # on-screen values
        if not triggered and self.trigger_mode in ("normal", "single"):  # nothing to show
            traces = {k: [] for k in raw}  # blank screen
            t_rel = []  # no time axis
        meas = {}  # measurements per channel
        for k, v in traces.items():  # each trace
            if len(v) > 2:  # enough data
                meas[k] = {m: measure(t_rel, v, m) for m in ("pp", "avg", "rms", "freq", "duty", "rise", "fall")}  # standard set
        reading = _reading("scope", None, "", "Triggered" if triggered else ("Auto (no trigger)" if self.trigger_mode == "auto" else "Waiting for trigger"),  # status
                           res.engine, {"t_trigger": t_trig})  # details
        return ScopeCapture(t_rel, traces, triggered, meas, reading)  # capture

    def fft(self, capture: ScopeCapture, channel: str) -> tuple[list[float], list[float]]:  # spectrum of one trace
        return spectrum(capture.t, capture.traces[channel], 2048)  # dBV per frequency


class LogicAnalyser:  # 16 channels from simulated nets, decoded with sigrok or built-in decoders
    """Digitises transient node voltages and decodes protocols."""  # class purpose

    def __init__(self, bench: Bench) -> None:  # attach to the bench
        self.bench = bench  # bench
        self.probes: dict[str, str] = {}  # channel name -> net
        self.threshold = 1.65  # volts (3.3 V logic)
        self.samplerate = 1e6  # samples per second
        self.duration = 0.01  # seconds

    def capture(self) -> tuple[sigrok.DigitalCapture, Reading]:  # run and digitise
        res = self.bench.run([Analysis.tran(self.duration, 1.0 / self.samplerate)])  # transient
        tr = res.plot("tran")  # result
        cap = sigrok.DigitalCapture(self.samplerate)  # capture
        for chan, net in self.probes.items():  # each probe
            cap.add(chan, sigrok.digitise(tr.x, tr.voltage(net), self.samplerate, self.threshold))  # digitise
        return cap, _reading("logic", None, "", f"{len(self.probes)} channels at {format_value(self.samplerate, 'S/s')}", res.engine)  # capture

    @staticmethod  # no instance needed
    def decode(cap: sigrok.DigitalCapture, protocol: str, pins: dict[str, str], options: dict | None = None) -> tuple[list[sigrok.Annotation], Reading]:  # decode
        ann, engine = sigrok.decode(cap, protocol, pins, options)  # run the decoder
        return ann, _reading("logic", None, "", f"{len(ann)} items decoded", engine, {"protocol": protocol})  # result


# ----------------------------------------------------------------------------- machine panel testers


COPPER_RHO = 0.0175  # copper resistivity in Ω·mm²/m at 20 °C


@dataclass  # plain record
class Conductor:  # one live conductor in the panel (L1, L2, L3, N, 24V, ...)
    name: str  # conductor name
    insulation_to_pe: float = 200e6  # ohms between this conductor and PE
    capacitance_to_pe: float = 1e-9  # farads to PE (charging time of the test)


@dataclass  # plain record
class BondingPath:  # one protective bonding connection to the PE terminal
    name: str  # e.g. "Door hinge strap"
    length_m: float = 1.0  # conductor length
    cross_section_mm2: float = 2.5  # conductor size
    joint_resistance: float = 0.005  # contact resistance of terminals
    resistance: float | None = None  # measured or forced value (fault injection), overrides the calculation

    def ohms(self) -> float:  # resistance of the path
        if self.resistance is not None:  # forced value
            return self.resistance  # use it
        return COPPER_RHO * self.length_m / self.cross_section_mm2 + self.joint_resistance  # copper plus joints


@dataclass  # plain record
class FunctionCheck:  # one expected behaviour (e.g. "E-stop drops K1")
    name: str  # what is checked
    expected: str  # expected result
    actual: str = ""  # observed result (from PLC/factory simulation or entered by the user)


@dataclass  # plain record
class PanelModel:  # the parts of a machine panel the testers need
    name: str = "Panel"  # panel name
    supply_voltage: float = 400.0  # nominal line-to-line volts
    conductors: list[Conductor] = field(default_factory=list)  # live conductors
    bonding: list[BondingPath] = field(default_factory=list)  # PE bonding paths
    dc_link_capacitance: float = 0.0  # farads of stored energy (drives, power supplies)
    discharge_resistance: float = 1e6  # ohms that discharge it
    measured_voltages: dict[str, float] = field(default_factory=dict)  # "L1-L2" -> volts (from simulation if linked)
    functions: list[FunctionCheck] = field(default_factory=list)  # function test list

    @classmethod  # constructor
    def demo(cls) -> "PanelModel":  # factory cell FC-1 style example
        return cls("FC-1 control panel", 400.0,  # name and supply
                   [Conductor("L1", 250e6), Conductor("L2", 300e6), Conductor("L3", 280e6), Conductor("N", 500e6), Conductor("24V", 1e9)],  # conductors
                   [BondingPath("Main PE bar", 0.5, 10.0), BondingPath("Door strap", 0.6, 6.0), BondingPath("Conveyor frame", 8.0, 2.5),  # bonding
                    BondingPath("Motor M1 frame", 12.0, 2.5)],  # bonding
                   dc_link_capacitance=470e-6, discharge_resistance=3.3e3,  # VFD DC link with bleeder
                   measured_voltages={"L1-L2": 401.0, "L2-L3": 399.0, "L3-L1": 400.0, "L1-N": 231.0},  # nominal readings
                   functions=[FunctionCheck("E-stop drops main contactor K1", "K1 off", "K1 off"),  # function checks
                              FunctionCheck("Guard door open stops conveyor", "conveyor stopped", "conveyor stopped")])  # function checks


class InsulationTester:  # 250, 500 or 1000 V DC insulation resistance
    """Applies the test voltage between the joined live conductors and PE (or one conductor and PE)."""  # class purpose

    VOLTAGES = (250, 500, 1000)  # test voltages
    MAX_DISPLAY = 2e9  # ohms; above this the display shows ">2 GΩ"

    def __init__(self, panel: PanelModel) -> None:  # attach to a panel
        self.panel = panel  # panel model

    def measure(self, voltage: int = 500, conductor: str | None = None, duration: float = 60.0) -> Reading:  # one test
        if voltage not in self.VOLTAGES:  # not a tester range
            raise ValueError(f"Test voltage must be one of {self.VOLTAGES} V")  # refuse
        group = [c for c in self.panel.conductors if conductor in (None, c.name)]  # conductors under test
        if not group:  # unknown conductor
            raise KeyError(conductor)  # refuse
        g = sum(1.0 / c.insulation_to_pe for c in group)  # parallel conductance
        r = 1.0 / g  # parallel resistance
        cap = sum(c.capacitance_to_pe for c in group)  # parallel capacitance
        tau = r * cap  # charging time constant
        charge = 1.0 - math.exp(-duration / tau) if tau > 0 else 1.0  # fraction charged at the reading time
        leakage = voltage / r  # leakage current
        details = {"voltage": voltage, "conductors": [c.name for c in group], "leakage_A": leakage, "time_constant_s": tau,  # numbers
                   "charged_fraction": charge, "duration_s": duration}  # charging
        text = f">{format_value(self.MAX_DISPLAY, 'Ω')}" if r > self.MAX_DISPLAY else format_value(r, "Ω", 3)  # display
        return _reading("insulation", r, "Ω", text, "Axiom panel model (resistive network)", details)  # reading


@dataclass  # plain record
class TestResult:  # one line of the multifunction test report
    name: str  # test name
    value: float | None  # measured value
    unit: str  # unit
    limit: str  # reference limit text
    passed: bool | None  # True, False, or None when there is nothing to judge


class MultifunctionTester:  # PE bonding, insulation, voltage, residual voltage and function checks for machine panels
    """Practice checks modelled on the IEC 60204-1 verification list. Not a verification and not a certificate."""  # class purpose

    def __init__(self, panel: PanelModel) -> None:  # attach to a panel
        self.panel = panel  # panel model
        self.pe_test_current = 10.0  # amps (the standard allows 0.2 A to 10 A)
        self.pe_limit_ohm = 0.1  # user limit for each bonding path (check your edition and your design)
        self.insulation_limit_ohm = 1e6  # reference value at 500 V DC
        self.residual_limit_v = 60.0  # reference residual voltage
        self.residual_time_s = 5.0  # reference time after disconnection
        self.voltage_tolerance = 0.10  # ±10 % of nominal

    def pe_continuity(self) -> list[TestResult]:  # protective bonding path resistance
        out = []  # results
        for path in self.panel.bonding:  # each path
            r = path.ohms()  # resistance
            out.append(TestResult(f"PE continuity: {path.name} ({format_value(r * self.pe_test_current, 'V')} at {self.pe_test_current:g} A)",  # name with drop
                                  r, "Ω", f"≤ {self.pe_limit_ohm:g} Ω (your limit)", r <= self.pe_limit_ohm))  # verdict
        return out  # all paths

    def insulation(self) -> TestResult:  # all live conductors to PE at 500 V DC
        rd = InsulationTester(self.panel).measure(500)  # reuse the insulation tester
        return TestResult("Insulation, live conductors to PE at 500 V DC", rd.value, "Ω",  # name
                          f"≥ {format_value(self.insulation_limit_ohm, 'Ω')} (reference)", (rd.value or 0) >= self.insulation_limit_ohm)  # verdict

    def voltages(self) -> list[TestResult]:  # supply voltage readings
        out = []  # results
        for pair, v in self.panel.measured_voltages.items():  # each reading
            nominal = self.panel.supply_voltage if "N" not in pair else self.panel.supply_voltage / math.sqrt(3)  # line-line or line-neutral
            ok = abs(v - nominal) <= self.voltage_tolerance * nominal  # within tolerance
            out.append(TestResult(f"Voltage {pair}", v, "V", f"{nominal:.0f} V ± {self.voltage_tolerance * 100:.0f} %", ok))  # verdict
        return out  # all readings

    def residual_voltage(self) -> TestResult:  # stored charge after switching off
        c, r = self.panel.dc_link_capacitance, self.panel.discharge_resistance  # capacitor and bleeder
        peak = self.panel.supply_voltage * math.sqrt(2)  # DC link charges to the line peak
        if c <= 0:  # nothing stored
            return TestResult("Residual voltage", 0.0, "V", f"≤ {self.residual_limit_v:g} V after {self.residual_time_s:g} s (reference)", True)  # trivially fine
        v = peak * math.exp(-self.residual_time_s / (r * c))  # RC discharge
        return TestResult(f"Residual voltage {self.residual_time_s:g} s after disconnection", v, "V",  # name
                          f"≤ {self.residual_limit_v:g} V (reference)", v <= self.residual_limit_v)  # verdict

    def function_tests(self) -> list[TestResult]:  # expected behaviours
        return [TestResult(f"Function: {f.name}", None, "", f"expect {f.expected}",  # name and expectation
                           None if not f.actual else f.actual.strip().lower() == f.expected.strip().lower())  # verdict (None if not run)
                for f in self.panel.functions]  # each check

    def run_all(self) -> Reading:  # the full sequence
        results = self.pe_continuity() + [self.insulation()] + self.voltages() + [self.residual_voltage()] + self.function_tests()  # every test
        failed = [r for r in results if r.passed is False]  # failures
        pending = [r for r in results if r.passed is None]  # not judged
        text = f"{len(results) - len(failed) - len(pending)} of {len(results)} checks within the reference limits"  # summary
        return _reading("multifunction", None, "", text, "Axiom panel model (resistive and RC)",  # reading
                        {"results": results, "failed": len(failed), "not_run": len(pending), "note": NOT_A_CERTIFICATE})  # details
