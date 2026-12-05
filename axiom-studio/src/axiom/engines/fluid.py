"""Fluid power: size hydraulic and pneumatic actuators from a brief, and Axiom's own quick lumped solvers."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # formulas
import re  # read numbers out of the brief
from dataclasses import dataclass, field  # plain records

SIZING_LIMITS = (  # stated limits for sizing
    "Rule-of-thumb sizing from textbook formulas (force = pressure x area, flow = area x speed, power = pressure x flow / efficiency) "  # method
    "with assumed efficiencies shown in each step. Check every value against the component data sheets; "  # what to check
    "buckling, pressure rating of hoses and fittings, and guarding are not checked. Not a safety or design certification."  # what it is not
)  # end of limits

SOLVER_LIMITS = (  # stated limits for Axiom's own quick solver
    "Axiom quick solver (Low fidelity): one pump line volume and two cylinder chambers with constant bulk modulus, "  # method
    "sharp-edged orifice valves, proportional relief valve, viscous plus Coulomb friction and a linear workpiece spring. "  # what it includes
    "No line dynamics, leakage, temperature or valve dynamics beyond a first-order lag. Use Hopsan for Medium fidelity."  # what it ignores
)  # end of limits

PNEU_LIMITS = (  # stated limits for the pneumatic solver
    "Axiom quick pneumatic solver (Low fidelity): isothermal ideal gas in two chambers, ISO 6358 style valve flow with one "  # method
    "sonic conductance and critical ratio, no tube volume or cushioning. Use for first sizing only."  # what it ignores
)  # end of limits

ISO_BORES = (25, 32, 40, 50, 63, 80, 100, 125, 140, 160, 180, 200, 220, 250, 280, 320, 360, 400, 450, 500)  # ISO 3320 cylinder bores in mm
ISO_RODS = (12, 14, 16, 18, 20, 22, 25, 28, 32, 36, 40, 45, 50, 56, 63, 70, 80, 90, 100, 110, 125, 140, 160, 180, 200, 220, 250, 280, 320, 360)  # ISO 3320 rod diameters in mm
PNEU_BORES = (12, 16, 20, 25, 32, 40, 50, 63, 80, 100, 125, 160, 200, 250, 320)  # common ISO 15552 / ISO 6432 pneumatic bores in mm
VALVE_SIZES = ((15, "NG6 (CETOP 3)"), (60, "NG6 (CETOP 3)"), (120, "NG10 (CETOP 5)"), (300, "NG16 (CETOP 7)"), (650, "NG25 (CETOP 8)"), (1100, "NG32 (CETOP 10)"))  # typical max flow in L/min per size
PUMP_SIZES = (4, 6, 8, 10, 12, 16, 20, 25, 32, 40, 45, 56, 63, 71, 80, 90, 100, 125, 140, 160, 180, 200, 250)  # common pump displacements in cm3/rev
MOTOR_KW = (0.37, 0.55, 0.75, 1.1, 1.5, 2.2, 3.0, 4.0, 5.5, 7.5, 11, 15, 18.5, 22, 30, 37, 45, 55, 75, 90, 110, 132, 160)  # IEC motor sizes in kW
G = 9.81  # gravity in m/s2


@dataclass  # plain record
class Brief:  # what the user asked for
    force_kn: float = 100.0  # pressing force
    stroke_mm: float = 300.0  # stroke
    cycle_s: float = 10.0  # whole cycle time (advance, hold, return)
    pressure_bar: float = 200.0  # maximum system pressure (relief setting)
    hold_s: float = 0.5  # dwell time at full force
    moving_mass_kg: float = 0.0  # ram and tool mass (0 = estimate)
    vertical: bool = True  # press works downwards
    two_hand: bool = False  # two-hand start asked for
    medium: str = "hydraulic"  # hydraulic or pneumatic
    text: str = ""  # original brief text


def parse_brief(text: str) -> Brief:  # read numbers out of a plain-language brief such as "50 t press, 300 mm stroke, 8 s cycle, two-hand start"
    b = Brief(text=text)  # defaults
    t = text.lower().replace(",", " ")  # easier matching
    num = r"(\d+(?:\.\d+)?)"  # a number
    if m := re.search(num + r"\s*(?:t|tonne|tonnes|ton|tons)\b", t):  # force in tonnes-force
        b.force_kn = float(m.group(1)) * 9.80665  # tonnes to kN
    elif m := re.search(num + r"\s*kn\b", t):  # force in kN
        b.force_kn = float(m.group(1))  # kN
    elif m := re.search(num + r"\s*n\b", t):  # force in N
        b.force_kn = float(m.group(1)) / 1000  # N to kN
    if m := re.search(num + r"\s*mm\s*stroke|stroke\s*(?:of\s*)?" + num + r"\s*mm", t):  # stroke
        b.stroke_mm = float(m.group(1) or m.group(2))  # mm
    if m := re.search(num + r"\s*s(?:ec|econds?)?\s*cycle|cycle\s*(?:time\s*)?(?:of\s*)?" + num + r"\s*s", t):  # cycle time
        b.cycle_s = float(m.group(1) or m.group(2))  # seconds
    if m := re.search(num + r"\s*bar\b", t):  # system pressure
        b.pressure_bar = float(m.group(1))  # bar
    if m := re.search(r"(?:hold|dwell)\s*(?:of\s*)?" + num + r"\s*s|" + num + r"\s*s\s*(?:hold|dwell)", t):  # dwell
        b.hold_s = float(m.group(1) or m.group(2))  # seconds
    b.two_hand = "two-hand" in t or "two hand" in t  # safety control requested (not evaluated)
    b.vertical = "horizontal" not in t  # default vertical
    if "pneumatic" in t or "air" in t.split():  # pneumatic brief
        b.medium = "pneumatic"  # use air
        b.pressure_bar = b.pressure_bar if "bar" in t else 6.0  # typical shop air
    return b  # filled brief


@dataclass  # plain record
class Step:  # one shown sizing step
    name: str  # what is computed
    formula: str  # formula in plain text
    value: float  # result
    unit: str  # unit
    note: str = ""  # assumption or choice made


@dataclass  # plain record
class HydraulicSizing:  # result of sizing a hydraulic press
    brief: Brief  # input
    bore_mm: float = 0.0  # chosen bore
    rod_mm: float = 0.0  # chosen rod
    a1_m2: float = 0.0  # piston area
    a2_m2: float = 0.0  # annulus area
    force_pressure_bar: float = 0.0  # pressure needed for the full force
    relief_bar: float = 0.0  # relief setting
    pump_lpm: float = 0.0  # pump flow
    pump_cc: float = 0.0  # pump displacement chosen
    motor_rpm: float = 1450.0  # motor speed
    motor_kw: float = 0.0  # motor size chosen
    valve: str = ""  # directional valve size
    tank_l: float = 0.0  # tank volume
    pipe_mm: dict[str, float] = field(default_factory=dict)  # inner diameters per line
    advance_s: float = 0.0  # expected advance time
    return_s: float = 0.0  # expected return time
    mass_kg: float = 0.0  # moving mass used
    steps: list[Step] = field(default_factory=list)  # every step shown to the user
    warnings: list[str] = field(default_factory=list)  # plain warnings
    limits: str = SIZING_LIMITS  # stated limits


def _pick(table, value: float) -> float:  # smallest standard size at or above value
    for v in table:  # ascending
        if v >= value:  # big enough
            return v  # pick it
    return table[-1]  # biggest available


def size_hydraulic_press(b: Brief, eta_cyl: float = 0.95, eta_vol: float = 0.95, eta_total: float = 0.85, rpm: float = 1450.0) -> HydraulicSizing:  # size a press cylinder, pump and motor
    s = HydraulicSizing(b, motor_rpm=rpm)  # result
    F = b.force_kn * 1000  # force in N
    p_max = b.pressure_bar * 1e5  # relief pressure in Pa
    p_work = 0.9 * p_max  # leave 10 % margin under the relief
    a_need = F / (p_work * eta_cyl)  # area needed
    s.steps.append(Step("Piston area needed", "A = F / (0.9 x p_relief x eta_cyl)", a_need * 1e4, "cm2", f"eta_cyl = {eta_cyl}, 10 % margin below relief"))  # show it
    d_need = math.sqrt(4 * a_need / math.pi) * 1000  # bore needed
    s.bore_mm = _pick(ISO_BORES, d_need)  # standard bore
    s.steps.append(Step("Bore", "D = sqrt(4 A / pi), rounded up to ISO 3320", s.bore_mm, "mm", f"{d_need:.1f} mm needed"))  # show it
    s.rod_mm = _pick(ISO_RODS, 0.7 * s.bore_mm) if s.bore_mm * 0.7 <= ISO_RODS[-1] else ISO_RODS[-1]  # rod about 0.7 D (area ratio near 2)
    s.steps.append(Step("Rod", "d ~ 0.7 D, rounded to ISO 3320", s.rod_mm, "mm", "area ratio near 2 for a fast return; check buckling for the real mounting"))  # show it
    s.a1_m2 = math.pi * (s.bore_mm / 1000) ** 2 / 4  # piston area
    s.a2_m2 = s.a1_m2 - math.pi * (s.rod_mm / 1000) ** 2 / 4  # annulus area
    s.force_pressure_bar = F / (s.a1_m2 * eta_cyl) / 1e5  # pressure for full force
    s.steps.append(Step("Pressure for full force", "p = F / (A1 x eta_cyl)", s.force_pressure_bar, "bar"))  # show it
    s.relief_bar = b.pressure_bar  # relief setting
    s.steps.append(Step("Relief valve setting", "p_relief = system pressure from the brief", s.relief_bar, "bar"))  # show it
    stroke = b.stroke_mm / 1000  # metres
    t_move = max(0.5, b.cycle_s - b.hold_s - 0.6)  # time left for moving (0.6 s for valve switching and pressure build-up)
    v_total = (s.a1_m2 + s.a2_m2) * stroke  # oil for advance plus return
    q = v_total / t_move  # flow needed in m3/s
    s.pump_lpm = q * 60000  # L/min
    s.steps.append(Step("Pump flow", "Q = (A1 + A2) x stroke / (cycle - hold - 0.6 s)", s.pump_lpm, "L/min", "one fixed pump for advance and return; a real press often adds a fast-approach circuit"))  # show it
    s.pump_cc = _pick(PUMP_SIZES, q / (rpm / 60) / eta_vol * 1e6)  # displacement in cm3/rev
    s.steps.append(Step("Pump displacement", "V = Q / (n x eta_vol), rounded up", s.pump_cc, "cm3/rev", f"n = {rpm:g} rpm, eta_vol = {eta_vol}"))  # show it
    q_real = s.pump_cc * 1e-6 * rpm / 60 * eta_vol  # delivered flow with the chosen pump
    s.pump_lpm = q_real * 60000  # actual flow
    p_kw = p_max * q_real / eta_total / 1000  # power at relief pressure (worst case)
    s.motor_kw = _pick(MOTOR_KW, p_kw)  # standard motor
    s.steps.append(Step("Motor power", "P = p_relief x Q / eta_total, rounded up to IEC size", s.motor_kw, "kW", f"{p_kw:.2f} kW needed at full pressure, eta_total = {eta_total}"))  # show it
    s.valve = next(name for lpm, name in VALVE_SIZES if lpm >= s.pump_lpm) if s.pump_lpm <= VALVE_SIZES[-1][0] else "NG32 or larger"  # valve size
    s.steps.append(Step("Directional valve", "smallest size whose typical rated flow covers Q", s.pump_lpm, "L/min", s.valve))  # show it
    s.tank_l = math.ceil(3 * s.pump_lpm / 10) * 10  # 3 minutes of pump flow
    s.steps.append(Step("Tank volume", "V_tank ~ 3 x Q (per minute), rounded to 10 L", s.tank_l, "L", "rule of thumb for an open circuit without a cooler"))  # show it
    for line, vel in (("pressure", 5.0), ("return", 3.0), ("suction", 1.0)):  # recommended velocities
        d = math.sqrt(4 * q_real / (math.pi * vel)) * 1000  # inner diameter in mm
        s.pipe_mm[line] = round(d, 1)  # keep it
        s.steps.append(Step(f"{line.title()} line inner diameter", f"d = sqrt(4 Q / (pi x {vel:g} m/s))", round(d, 1), "mm", f"flow velocity {vel:g} m/s"))  # show it
    s.mass_kg = b.moving_mass_kg or max(20.0, 0.002 * F)  # estimate ram mass: 2 kg per kN of force
    s.advance_s = s.a1_m2 * stroke / q_real  # time to advance
    s.return_s = s.a2_m2 * stroke / q_real  # time to return
    s.steps.append(Step("Expected cycle", "t = A1 s / Q + hold + A2 s / Q + 0.6 s", s.advance_s + b.hold_s + s.return_s + 0.6, "s", f"advance {s.advance_s:.2f} s, return {s.return_s:.2f} s"))  # show it
    if s.advance_s + b.hold_s + s.return_s + 0.6 > b.cycle_s * 1.05:  # too slow
        s.warnings.append("The rounded sizes do not reach the cycle time; choose a bigger pump or a fast-approach circuit")  # warning
    if s.bore_mm == ISO_BORES[-1] and d_need > ISO_BORES[-1]:  # beyond the table
        s.warnings.append("Force needs a bigger bore than the largest standard size; raise the pressure or use two cylinders")  # warning
    if b.two_hand:  # control asked for
        s.warnings.append("Two-hand control is drawn and simulated as logic only; the real safety function needs a certified two-hand relay and validation by a qualified person")  # honest note
    return s  # finished


@dataclass  # plain record
class SimResult:  # time series from a solver
    t: list[float] = field(default_factory=list)  # time in s
    series: dict[str, list[float]] = field(default_factory=dict)  # name -> values
    units: dict[str, str] = field(default_factory=dict)  # name -> unit
    summary: dict[str, float] = field(default_factory=dict)  # key numbers
    events: list[tuple[float, str]] = field(default_factory=list)  # (time, what happened)
    engine: str = "Axiom quick solver"  # who computed it
    fidelity: str = "Low"  # High, Medium or Low
    limits: str = SOLVER_LIMITS  # stated limits


def _orifice(cq_area: float, dp: float, rho: float = 870.0, dp_lin: float = 2e4) -> float:  # turbulent orifice with a smooth laminar region near zero
    return cq_area * math.sqrt(2 / rho) * dp / math.sqrt(abs(dp) + dp_lin)  # flow in m3/s (sign follows dp)


def simulate_press(s: HydraulicSizing, valve_cmd=None, t_end: float | None = None, dt: float = 1e-4, beta: float = 1.0e9, log_every: int = 50) -> SimResult:  # one press cycle with Axiom's quick solver
    """valve_cmd(t, state) may return -1, 0 or +1 to drive the valve (for PLC co-simulation); by default a built-in sequence runs."""  # how to drive it
    b = s.brief  # brief
    F_target = b.force_kn * 1000  # force wanted
    stroke = b.stroke_mm / 1000  # metres
    a1, a2 = s.a1_m2, s.a2_m2  # areas
    q_pump = s.pump_lpm / 60000  # pump flow in m3/s
    p_relief = s.relief_bar * 1e5  # relief in Pa
    k_relief = q_pump / (0.05 * p_relief)  # full pump flow at 5 % over the setting
    cq_area = q_pump / math.sqrt(2 * 5e5 / 870.0)  # valve opening that drops 5 bar at pump flow
    v_s = max(0.5e-3, 2 * q_pump * 0.5)  # pump line volume (hoses), m3
    v0a = v0b = 0.2e-3 + 0.05 * a1 * stroke  # dead volumes
    m = s.mass_kg  # moving mass
    x_contact = stroke - 0.010  # workpiece 10 mm before end of stroke
    k_work = F_target / 0.002  # full force after 2 mm squeeze
    B = 2.0e4  # viscous friction Ns/m
    Fc = 0.01 * F_target  # seal friction
    t_end = t_end or b.cycle_s * 1.6  # run a little longer than the cycle
    x = v = 0.0  # ram at top, at rest
    p_s = p_a = p_b = 0.0  # gauge pressures (tank = 0)
    spool = 0.0  # actual spool position -1..1
    state, t_state = "idle", 0.0  # sequence state and when it started
    res = SimResult()  # result
    names = (("x", "mm"), ("v", "mm/s"), ("p_pump", "bar"), ("p_a", "bar"), ("p_b", "bar"), ("force", "kN"), ("spool", "-"), ("q_relief", "L/min"))  # logged series
    for n, u in names:  # set up series
        res.series[n], res.units[n] = [], u  # empty list and unit
    cycle_end = None  # when the ram came back
    max_force = 0.0  # highest press force
    steps = int(t_end / dt)  # number of steps
    for i in range(steps):  # time loop
        t = i * dt  # time now
        F_work = k_work * (x - x_contact) if x > x_contact else 0.0  # workpiece reaction
        max_force = max(max_force, F_work)  # remember the peak
        if valve_cmd is not None:  # external control (PLC)
            cmd = valve_cmd(t, {"x": x, "p_a": p_a, "force": F_work})  # ask the controller
        else:  # built-in sequence (stand-in for the PLC program)
            if state == "idle" and t >= 0.2:  # start after 0.2 s
                state, t_state = "advance", t  # go down
                res.events.append((t, "Advance (valve P to A)"))  # note it
            elif state == "advance" and (F_work >= F_target or x >= stroke - 1e-4):  # force reached or end of stroke
                state, t_state = "hold", t  # hold
                res.events.append((t, f"Hold, force {F_work / 1000:.1f} kN"))  # note it
            elif state == "hold" and t - t_state >= b.hold_s:  # dwell over
                state, t_state = "return", t  # go up
                res.events.append((t, "Return (valve P to B)"))  # note it
            elif state == "return" and x <= 0.001:  # back at the top
                state, t_state = "done", t  # finished
                cycle_end = t  # cycle time
                res.events.append((t, "Back at top"))  # note it
            cmd = {"advance": 1, "return": -1}.get(state, 0)  # valve command
        spool += (cmd - spool) * min(1.0, dt / 0.03)  # first-order valve lag (30 ms)
        open_pa = cq_area * max(0.0, spool)  # P->A and B->T opening
        open_pb = cq_area * max(0.0, -spool)  # P->B and A->T opening
        open_pt = cq_area * max(0.0, 1 - abs(spool))  # tandem centre P->T opening
        q_pa = _orifice(open_pa, p_s - p_a)  # pump to A
        q_bt = _orifice(open_pa, p_b)  # B to tank
        q_pb = _orifice(open_pb, p_s - p_b)  # pump to B
        q_at = _orifice(open_pb, p_a)  # A to tank
        q_pt = _orifice(open_pt, p_s)  # pump to tank in neutral
        q_r = k_relief * (p_s - p_relief) if p_s > p_relief else 0.0  # relief flow
        fric = B * v + Fc * math.tanh(v / 0.005)  # friction
        F_net = p_a * a1 - p_b * a2 - fric - F_work + (m * G if b.vertical else 0.0)  # forces downwards
        acc = F_net / m  # acceleration
        v += acc * dt  # semi-implicit Euler: speed first
        if (x <= 0 and v < 0) or (x >= stroke and v > 0):  # end stops
            v = 0.0  # stopped
        x = min(stroke, max(0.0, x + v * dt))  # position
        p_s += beta / v_s * (q_pump - q_pa - q_pb - q_pt - q_r) * dt  # pump line pressure
        p_a += beta / (v0a + a1 * x) * (q_pa - q_at - a1 * v) * dt  # chamber A pressure
        p_b += beta / (v0b + a2 * (stroke - x)) * (q_pb - q_bt + a2 * v) * dt  # chamber B pressure
        p_s, p_a, p_b = max(0.0, p_s), max(0.0, p_a), max(0.0, p_b)  # no negative gauge pressure (cavitation not modelled)
        if i % log_every == 0:  # log a sample
            res.t.append(t)  # time
            for n, val in zip((n for n, _ in names), (x * 1000, v * 1000, p_s / 1e5, p_a / 1e5, p_b / 1e5, F_work / 1000, spool, q_r * 60000)):  # each series
                res.series[n].append(val)  # store it
        if valve_cmd is None and state == "done" and t - t_state > 0.3:  # finished cycle and settled
            break  # stop early
    res.summary = {"max_force_kN": max_force / 1000, "target_force_kN": b.force_kn, "cycle_s": cycle_end if cycle_end is not None else float("nan"), "target_cycle_s": b.cycle_s, "max_pressure_bar": max(res.series["p_pump"]) if res.series["p_pump"] else 0.0}  # key numbers
    res.summary["force_ok"] = float(max_force >= 0.98 * F_target)  # 1 when the force was reached
    res.summary["cycle_ok"] = float(cycle_end is not None and cycle_end <= b.cycle_s)  # 1 when the cycle time was met
    return res  # finished


# ---- pneumatics -------------------------------------------------------------

@dataclass  # plain record
class PneumaticSizing:  # result of sizing a pneumatic cylinder
    force_n: float  # force wanted
    stroke_mm: float  # stroke
    supply_bar: float  # supply gauge pressure
    bore_mm: float = 0.0  # chosen bore
    rod_mm: float = 0.0  # chosen rod
    air_nl_per_cycle: float = 0.0  # free air per double stroke
    steps: list[Step] = field(default_factory=list)  # shown steps
    limits: str = SIZING_LIMITS  # stated limits


def size_pneumatic(force_n: float, stroke_mm: float, supply_bar: float = 6.0, load_ratio: float = 0.7) -> PneumaticSizing:  # size an air cylinder (dynamic load ratio 0.7)
    s = PneumaticSizing(force_n, stroke_mm, supply_bar)  # result
    a_need = force_n / (supply_bar * 1e5 * load_ratio)  # area needed
    s.steps.append(Step("Area needed", "A = F / (p x load ratio)", a_need * 1e4, "cm2", f"load ratio {load_ratio} for a moving load"))  # show it
    s.bore_mm = _pick(PNEU_BORES, math.sqrt(4 * a_need / math.pi) * 1000)  # standard bore
    s.rod_mm = {12: 6, 16: 6, 20: 8, 25: 10, 32: 12, 40: 16, 50: 20, 63: 20, 80: 25, 100: 25, 125: 32, 160: 40, 200: 40, 250: 50, 320: 63}[int(s.bore_mm)]  # usual rod per bore
    s.steps.append(Step("Bore", "rounded up to a common bore", s.bore_mm, "mm", f"rod {s.rod_mm} mm"))  # show it
    a1 = math.pi * (s.bore_mm / 1000) ** 2 / 4  # piston area
    a2 = a1 - math.pi * (s.rod_mm / 1000) ** 2 / 4  # annulus
    s.air_nl_per_cycle = (a1 + a2) * stroke_mm / 1000 * (supply_bar + 1.013) / 1.013 * 1000  # free air litres
    s.steps.append(Step("Air per double stroke", "V = (A1 + A2) x s x (p + 1.013) / 1.013", s.air_nl_per_cycle, "NL", "tube volumes not included"))  # show it
    return s  # finished


def simulate_pneumatic(s: PneumaticSizing, load_kg: float = 5.0, sonic_c: float = 1.5e-8, b_crit: float = 0.3, t_end: float = 3.0, dt: float = 2e-5) -> SimResult:  # extend then retract once
    R, T = 287.0, 293.0  # air gas constant and temperature
    pa0 = 1.013e5  # atmosphere
    ps = s.supply_bar * 1e5 + pa0  # supply absolute
    a1 = math.pi * (s.bore_mm / 1000) ** 2 / 4  # piston area
    a2 = a1 - math.pi * (s.rod_mm / 1000) ** 2 / 4  # annulus
    L = s.stroke_mm / 1000  # stroke
    v0 = 5e-6 + 0.02 * a1 * L  # dead volume per side
    rho0 = 1.185  # reference air density

    def flow(p_up: float, p_down: float) -> float:  # ISO 6358 style mass flow from p_up to p_down (kg/s)
        if p_up < p_down:  # reverse
            return -flow(p_down, p_up)  # same law backwards
        r = p_down / p_up  # pressure ratio
        f = 1.0 if r <= b_crit else math.sqrt(max(0.0, 1 - ((r - b_crit) / (1 - b_crit)) ** 2))  # subsonic factor
        return sonic_c * p_up * rho0 * f  # mass flow

    ma, mb = pa0 * v0 / (R * T), ps * (v0 + a2 * L) / (R * T)  # start: rod side pressurised, ram retracted
    x = v = 0.0  # position and speed
    res = SimResult(engine="Axiom quick pneumatic solver", limits=PNEU_LIMITS)  # result
    for n, u in (("x", "mm"), ("p_a", "bar"), ("p_b", "bar")):  # series
        res.series[n], res.units[n] = [], u  # empty
    t_out = t_back = None  # extend and retract times
    cmd = 1  # extend first
    steps = int(t_end / dt)  # loop count
    for i in range(steps):  # time loop
        t = i * dt  # time
        pa, pb = ma * R * T / (v0 + a1 * x), mb * R * T / (v0 + a2 * (L - x))  # chamber pressures
        if cmd == 1:  # extend: A from supply, B to exhaust
            ma += flow(ps, pa) * dt  # fill A
            mb -= flow(pb, pa0) * dt  # empty B
        else:  # retract
            ma -= flow(pa, pa0) * dt  # empty A
            mb += flow(ps, pb) * dt  # fill B
        F = (pa - pa0) * a1 - (pb - pa0) * a2 - 50 * v - 0.05 * s.force_n * math.tanh(v / 0.005)  # net force (viscous and seal friction)
        v += F / load_kg * dt  # speed
        if (x <= 0 and v < 0) or (x >= L and v > 0):  # end stops
            v = 0.0  # stopped
        x = min(L, max(0.0, x + v * dt))  # position
        if cmd == 1 and x >= L - 1e-4 and t_out is None:  # reached the end
            t_out = t  # extend time
            cmd = -1  # retract
        if cmd == -1 and x <= 1e-4 and t_out is not None and t_back is None and t > t_out + 0.01:  # back home
            t_back = t  # retract done
        if i % 250 == 0:  # log
            res.t.append(t)  # time
            res.series["x"].append(x * 1000)  # position
            res.series["p_a"].append((pa - pa0) / 1e5)  # gauge
            res.series["p_b"].append((pb - pa0) / 1e5)  # gauge
        if t_back is not None and t > t_back + 0.1:  # done
            break  # stop
    res.summary = {"extend_s": t_out if t_out is not None else float("nan"), "retract_s": (t_back - t_out) if t_back and t_out else float("nan")}  # key numbers
    return res  # finished
