"""Quick signal-integrity checks from closed-form formulas: trace impedance, delay, near-end crosstalk and a simple eye.

These are the "quick check" tier (fidelity Low/Medium). The openEMS field solver is the detailed tier.
Lengths are mm, times ps or ns as named, impedances ohm.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # formulas
from dataclasses import dataclass, field  # simple records

ETA0 = 376.730313668  # impedance of free space, ohm
C_MM_PER_PS = 0.299792458  # speed of light, mm per ps

SI_LIMITS = [  # what the quick checks do not model
    "Closed-form formulas (Hammerstad-Jensen, Wheeler, IPC-2141): typically within 2-5 % for normal geometries, worse for very wide or very thin traces.",  # formulas
    "Solder mask, copper roughness and etch trapezoid are ignored; real boards often read a few ohms lower.",  # fabrication
    "Laminate Dk varies with frequency and supplier; use the value your fabricator quotes.",  # material
    "Crosstalk is the saturated near-end estimate for two parallel lines; far-end crosstalk needs the field solver.",  # crosstalk
]  # end limits


@dataclass  # plain record
class Stackup:  # the layer pair a trace sits on
    kind: str = "microstrip"  # microstrip (outer layer over a plane) or stripline (between two planes)
    height_mm: float = 0.2  # dielectric height to the plane (microstrip), or total plane-to-plane gap (stripline)
    er: float = 4.3  # relative permittivity (Dk)
    copper_mm: float = 0.035  # copper thickness (1 oz = 0.035 mm)
    loss_tangent: float = 0.02  # Df, used for loss estimates


def _microstrip_z_eeff(w: float, h: float, t: float, er: float) -> tuple[float, float]:  # Hammerstad-Jensen with thickness
    u = w / h  # width over height
    if t > 0:  # thickness correction
        tn = t / h  # normalised thickness
        du1 = tn / math.pi * math.log(1 + 4 * math.e / (tn * (1 / math.tanh(math.sqrt(6.517 * u))) ** 2))  # air correction
        dur = 0.5 * (1 + 1 / math.cosh(math.sqrt(er - 1))) * du1  # dielectric correction
        u = u + dur  # effective width ratio
    a = 1 + math.log((u ** 4 + (u / 52) ** 2) / (u ** 4 + 0.432)) / 49 + math.log(1 + (u / 18.1) ** 3) / 18.7  # fit term a
    b = 0.564 * ((er - 0.9) / (er + 3)) ** 0.053  # fit term b
    eeff = (er + 1) / 2 + (er - 1) / 2 * (1 + 10 / u) ** (-a * b)  # effective permittivity
    f = 6 + (2 * math.pi - 6) * math.exp(-((30.666 / u) ** 0.7528))  # fit term f
    z_air = ETA0 / (2 * math.pi) * math.log(f / u + math.sqrt(1 + (2 / u) ** 2))  # impedance in air
    return z_air / math.sqrt(eeff), eeff  # impedance and effective permittivity


def _stripline_z(w: float, b: float, t: float, er: float) -> float:  # Wheeler's centred stripline with thickness
    if t <= 0:  # zero-thickness limit
        t = 1e-6  # tiny thickness keeps the formula finite
    x = t / b  # normalised thickness
    m = 6 / (3 + 2 * x / (1 - x))  # exponent
    dw = (b - t) * x / (math.pi * (1 - x)) * (1 - 0.5 * math.log((x / (2 - x)) ** 2 + (0.0796 * x / (w / b + 1.1 * x)) ** m))  # width correction
    wp = w + dw  # effective width
    k = 4 * (b - t) / (math.pi * wp)  # helper
    return 30 / math.sqrt(er) * math.log(1 + k * (2 * k + math.sqrt((2 * k) ** 2 + 6.27)))  # impedance


@dataclass  # plain record
class TraceResult:  # one trace's quick check
    z0: float  # single-ended impedance, ohm
    eeff: float  # effective permittivity
    delay_ps_per_mm: float  # propagation delay
    zdiff: float | None = None  # differential impedance when a gap is given
    method: str = ""  # which formula


def trace_impedance(width_mm: float, st: Stackup, gap_mm: float | None = None) -> TraceResult:  # impedance and delay
    if st.kind == "stripline":  # buried trace
        z0 = _stripline_z(width_mm, st.height_mm, st.copper_mm, st.er)  # Wheeler
        eeff = st.er  # homogeneous dielectric
        method = "Wheeler stripline"  # label
        zdiff = 2 * z0 * (1 - 0.347 * math.exp(-2.9 * gap_mm / st.height_mm)) if gap_mm else None  # IPC-2141 edge-coupled
    else:  # outer layer
        z0, eeff = _microstrip_z_eeff(width_mm, st.height_mm, st.copper_mm, st.er)  # Hammerstad-Jensen
        method = "Hammerstad-Jensen microstrip"  # label
        zdiff = 2 * z0 * (1 - 0.48 * math.exp(-0.96 * gap_mm / st.height_mm)) if gap_mm else None  # IPC-2141 edge-coupled
    return TraceResult(z0, eeff, math.sqrt(eeff) / C_MM_PER_PS, zdiff, method + (" + IPC-2141 differential" if gap_mm else ""))  # result


def width_for_impedance(target_ohm: float, st: Stackup, gap_mm: float | None = None) -> float:  # bisection on width
    lo, hi = 0.01, 20.0  # search range, mm
    for _ in range(80):  # plenty of halvings
        mid = math.sqrt(lo * hi)  # geometric midpoint (impedance is roughly log in width)
        r = trace_impedance(mid, st, gap_mm)  # evaluate
        z = r.zdiff if gap_mm else r.z0  # the impedance being matched
        if z > target_ohm:  # too narrow
            lo = mid  # go wider
        else:  # too wide
            hi = mid  # go narrower
    return math.sqrt(lo * hi)  # width, mm


@dataclass  # plain record
class CrosstalkResult:  # near-end crosstalk estimate
    coupling: float  # coupling coefficient k
    next_saturated: float  # saturated NEXT as a fraction of the aggressor swing
    next_actual: float  # NEXT for this coupled length
    saturation_length_mm: float  # length at which NEXT stops growing
    victim_mv: float  # NEXT in mV for the given swing


def near_end_crosstalk(width_mm: float, spacing_mm: float, st: Stackup, length_mm: float,  # two parallel traces
                       rise_ps: float, swing_v: float = 3.3) -> CrosstalkResult:  # aggressor edge and swing
    single = trace_impedance(width_mm, st)  # isolated line
    pair = trace_impedance(width_mm, st, spacing_mm)  # coupled pair
    z_odd = (pair.zdiff or 2 * single.z0) / 2  # odd-mode impedance
    z_even = single.z0 ** 2 / z_odd  # even mode from Z0 ≈ sqrt(Ze Zo)
    k = (z_even - z_odd) / (z_even + z_odd)  # coupling coefficient
    sat = k / 2  # saturated backward crosstalk for weakly coupled lines
    lsat = rise_ps / (2 * single.delay_ps_per_mm)  # saturation length: half the rise distance
    actual = sat * min(1.0, length_mm / lsat) if lsat > 0 else sat  # scaled below saturation
    return CrosstalkResult(k, sat, actual, lsat, actual * swing_v * 1000)  # result


# ---- eye diagram -----------------------------------------------------------------------------------------
@dataclass(frozen=True)  # immutable record
class EyeMask:  # simplified eye opening requirement
    name: str  # interface
    bit_rate: float  # bits per second
    min_height_frac: float  # required vertical opening as a fraction of the swing
    min_width_ui: float  # required horizontal opening in unit intervals
    source_ohm: float  # typical driver impedance
    load_ohm: float  # typical termination
    swing_v: float  # signal swing


MASKS = {m.name: m for m in (  # simplified masks: NOT the official compliance masks
    EyeMask("USB 2.0 Full Speed (12 Mb/s)", 12e6, 0.5, 0.6, 45.0, 1e6, 3.3),  # unterminated FS driver
    EyeMask("USB 2.0 High Speed (480 Mb/s)", 480e6, 0.4, 0.5, 45.0, 45.0, 0.4),  # source and load terminated
    EyeMask("CAN 1 Mb/s", 1e6, 0.5, 0.7, 30.0, 60.0, 2.0),  # 120 ohm at each end gives 60 ohm seen
    EyeMask("RS-485 10 Mb/s", 10e6, 0.4, 0.6, 30.0, 60.0, 2.0),  # terminated both ends
    EyeMask("SPI 20 MHz (3.3 V CMOS)", 20e6, 0.6, 0.6, 30.0, 1e6, 3.3),  # unterminated
)}  # end masks


@dataclass  # plain record
class EyeResult:  # eye diagram data and verdict
    traces: list[list[float]] = field(default_factory=list)  # each two-UI slice of the waveform (volts)
    samples_per_ui: int = 32  # resolution
    height_v: float = 0.0  # vertical opening at the best sampling point
    width_ui: float = 0.0  # horizontal opening at mid level
    passes: bool = False  # meets the simplified mask
    note: str = ""  # plain explanation
    centre_frac: float = 0.5  # best sampling point as a fraction of the two-UI trace


def _prbs7(n: int) -> list[int]:  # pseudo-random bit sequence x^7 + x^6 + 1
    reg = 0x7F  # non-zero seed
    out = []  # bits
    for _ in range(n):  # each bit
        bit = ((reg >> 6) ^ (reg >> 5)) & 1  # feedback taps
        reg = ((reg << 1) | bit) & 0x7F  # shift
        out.append(bit)  # keep
    return out  # sequence


def step_response(t_ps: float, delay_ps: float, rs: float, rl: float, z0: float, rise_ps: float, bounces: int = 12) -> float:  # lattice diagram
    vs = z0 / (rs + z0)  # launched fraction
    gs = (rs - z0) / (rs + z0)  # source reflection
    gl = (rl - z0) / (rl + z0)  # load reflection
    v = 0.0  # load voltage
    amp = vs * (1 + gl)  # first arrival at the load
    for n in range(bounces):  # each round trip
        arrival = delay_ps * (2 * n + 1)  # time of the n-th arrival
        x = (t_ps - arrival) / max(rise_ps, 1e-3)  # normalised time from the edge
        v += amp * 0.5 * (1 + math.erf(x * 1.8))  # Gaussian-edged step (10-90 % ≈ rise)
        amp *= gs * gl  # next bounce
    return v  # fraction of the swing


def eye_diagram(z0: float, length_mm: float, delay_ps_per_mm: float, mask: EyeMask, rise_ps: float,  # build an eye
                bits: int = 127, samples_per_ui: int = 32) -> EyeResult:  # resolution
    ui = 1e12 / mask.bit_rate  # unit interval, ps
    td = length_mm * delay_ps_per_mm  # one-way delay
    seq = _prbs7(bits)  # data
    dt = ui / samples_per_ui  # sample step
    total = (bits + 2) * samples_per_ui  # samples
    wave = []  # waveform
    for s in range(total):  # each sample time
        t = s * dt  # time
        v = 0.0  # sum of edges
        prev = 0  # line starts low
        for i, b in enumerate(seq):  # each bit edge
            if b != prev:  # an edge
                v += (b - prev) * step_response(t - i * ui, td, mask.source_ohm, mask.load_ohm, z0, rise_ps)  # superpose
                prev = b  # new level
        wave.append(v * mask.swing_v)  # volts
    settle = int(math.ceil((td * 25) / dt))  # skip start-up until reflections settle
    traces = [wave[s:s + 2 * samples_per_ui] for s in range(max(settle, samples_per_ui), total - 2 * samples_per_ui, samples_per_ui)]  # two-UI slices
    if not traces:  # bits too few for the reflections
        return EyeResult(note="Line too long for this bit pattern; raise the bit count.")  # say so
    hi_ref = max(max(t) for t in traces) or 1.0  # top level
    heights = []  # opening per sampling phase
    for col in range(2 * samples_per_ui):  # each sampling phase
        ones = [t[col] for t in traces if t[col] > hi_ref / 2]  # upper rail samples
        zeros = [t[col] for t in traces if t[col] <= hi_ref / 2]  # lower rail samples
        heights.append(min(ones) - max(zeros) if ones and zeros else 0.0)  # opening (0 when a rail is missing)
    best_h = max(heights)  # widest vertical opening
    good = [h >= 0.95 * best_h for h in heights]  # phases close to the best
    run_start, run_len, best_start, best_len = 0, 0, 0, 0  # longest run of good phases
    for col, ok in enumerate(good):  # scan
        if ok:  # extend the run
            run_start = col if run_len == 0 else run_start  # start of this run
            run_len += 1  # longer
            if run_len > best_len:  # new longest
                best_start, best_len = run_start, run_len  # keep
        else:  # run broken
            run_len = 0  # reset
    best_col = best_start + best_len // 2  # middle of the open region = eye centre
    level = hi_ref / 2  # crossing level
    start = max(settle, samples_per_ui)  # first settled sample
    phases = []  # crossing times within the UI, ps
    for k in range(start, total - 1):  # each sample pair
        a, b = wave[k] - level, wave[k + 1] - level  # distance from the level
        if a == 0 or a * b < 0:  # crossing between samples
            frac = a / (a - b) if a != b else 0.0  # linear interpolation
            phases.append(((k + frac) * dt) % ui)  # phase in the UI
    if phases:  # some edges
        ref = phases[0]  # wrap around the first crossing
        wrapped = [((p - ref + ui / 2) % ui) - ui / 2 for p in phases]  # centred phases
        jitter = max(wrapped) - min(wrapped)  # peak-to-peak spread
    else:  # no edges at all
        jitter = 0.0  # nothing to spread
    width_ui = max(0.0, 1.0 - (jitter + 0.25 * rise_ps) / ui)  # open time at the crossing band
    swing = mask.swing_v * (mask.load_ohm / (mask.load_ohm + mask.source_ohm)) if mask.load_ohm < 1e5 else mask.swing_v  # settled swing
    passes = best_h >= mask.min_height_frac * swing and width_ui >= mask.min_width_ui  # simplified mask
    note = (f"Eye height {best_h * 1000:.0f} mV (needs {mask.min_height_frac * swing * 1000:.0f} mV), "  # vertical
            f"width {width_ui:.2f} UI (needs {mask.min_width_ui:.2f} UI). Simplified mask, not the official compliance mask; "  # horizontal
            "lossless line with reflections and driver edge only.")  # model limits
    return EyeResult(traces, samples_per_ui, best_h, width_ui, passes, note, best_col / (2 * samples_per_ui - 1))  # result


def trace_inductance_nh(length_mm: float, width_mm: float, thickness_mm: float) -> float:  # straight bar (Ruehli/Grover)
    wt = width_mm + thickness_mm  # perimeter term
    return 0.2 * length_mm * (math.log(2 * length_mm / wt) + 0.5 + 0.2235 * wt / length_mm)  # nH
