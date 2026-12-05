"""Hydraulic press from a brief: sizing, Hopsan circuit, wiring for solenoids and sensors, and shared signals."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # fluid data is saved as JSON
from dataclasses import asdict  # records to dicts
from pathlib import Path  # file paths

from ..core.model import Part, Signal, new_id  # shared System Model records
from ..core.undo import Command  # undoable changes
from .fluid import Brief, HydraulicSizing, parse_brief, size_hydraulic_press  # sizing
from .hopsan import HModel  # Hopsan model
from .wiring import Cable, Wiring  # wiring model

FLUID_FILE = "fluid/press.json"  # where the press brief and sizing live in the project
HMF_FILE = "fluid/press.hmf"  # Hopsan model of the press

SIGNALS = (  # signal name, kind, description: the press's shared signal list (PLC tags, wires and HMI events at once)
    ("PRESS_ADV_Y1", "digital", "Valve solenoid Y1: ram advance (P to A)"),  # output
    ("PRESS_RET_Y2", "digital", "Valve solenoid Y2: ram return (P to B)"),  # output
    ("PRESS_PUMP_RUN", "digital", "Pump motor contactor K1"),  # output
    ("PRESS_P_A", "analog", "Cylinder A-side pressure, 4-20 mA, 0-250 bar"),  # analog input
    ("PRESS_TOP_B2", "digital", "Ram at top limit switch B2"),  # input
    ("PRESS_BOTTOM_B3", "digital", "Ram at bottom limit switch B3"),  # input
    ("PRESS_2H_LEFT_S1", "digital", "Two-hand button left S1"),  # input
    ("PRESS_2H_RIGHT_S2", "digital", "Two-hand button right S2"),  # input
    ("PRESS_ESTOP_OK", "digital", "E-stop circuit healthy S0 (monitoring only, not the safety function)"),  # input
)  # end of signals


def hopsan_model(s: HydraulicSizing) -> HModel:  # the press circuit as a Hopsan model (C and Q components alternate)
    b = s.brief  # brief
    stroke = b.stroke_mm / 1000  # metres
    q = s.pump_lpm / 60000  # pump flow in m3/s
    t_adv = 0.2  # advance starts at 0.2 s
    t_ret = 0.2 + s.advance_s + 0.3 + b.hold_s  # return after advance, pressure build-up and hold
    m = HModel("HydraulicPress", stop=max(b.cycle_s * 1.4, t_ret + s.return_s + 1.0), timestep=1e-4)  # model and time settings
    m.add("Tank_S", "HydraulicTankC", 0, 300, "C")  # suction tank
    m.add("Pump", "HydraulicFixedDisplacementPump", 0, 200, "Q", n_p=s.motor_rpm * 2 * 3.14159265 / 60, D_p=s.pump_cc * 1e-6 / (2 * 3.14159265))  # pump (displacement per radian)
    m.add("PumpLine", "HydraulicVolumeMultiPort", 0, 100, "C", V=max(0.5e-3, q), Beta_e=1e9)  # pump line volume
    m.add("Relief", "HydraulicPressureReliefValve", -100, 100, "Q", p_max=s.relief_bar * 1e5)  # relief valve
    m.add("Tank_R", "HydraulicTankC", -100, 200, "C")  # relief tank
    m.add("Check", "HydraulicCheckValve", 0, 50, "Q")  # check valve after the pump
    m.add("ValveLine", "HydraulicVolumeMultiPort", 0, 0, "C", V=0.5e-3, Beta_e=1e9)  # valve supply volume
    m.add("Valve43", "Hydraulic43Valve", 0, -100, "Q", d=max(0.006, min(0.032, 0.01 * (s.pump_lpm / 60) ** 0.5)), x_vmax=0.005)  # 4/3 valve, spool size scaled to flow
    m.add("Tank_V", "HydraulicTankC", 100, -100, "C")  # valve tank
    m.add("Cylinder", "HydraulicCylinderC", 0, -250, "C", A_1=s.a1_m2, A_2=s.a2_m2, s_l=stroke, B_p=2e4)  # press cylinder
    m.add("Ram", "MechanicTranslationalMass", 0, -350, "Q", m=s.mass_kg, x_min=0.0, x_max=stroke)  # ram and tool
    m.add("Load", "MechanicForceTransformer", 0, -450, "C", F=-(s.mass_kg * 9.81 if b.vertical else 0.0))  # gravity on the ram (sign follows Hopsan's port direction)
    m.add("StepAdvance", "SignalStep", -250, -100, "S", y_0=0.0, y_A=0.005, t_step=t_adv)  # open P to A
    m.add("StepReturn", "SignalStep", -250, -50, "S", y_0=0.0, y_A=-0.010, t_step=t_ret)  # switch to P to B
    m.add("SpoolCmd", "SignalAdd", -150, -75, "S")  # sum of the two steps
    for a, ap, bb, bp in (("Tank_S", "P1", "Pump", "P1"), ("Pump", "P2", "PumpLine", "P1"), ("PumpLine", "P1", "Relief", "P1"), ("Relief", "P2", "Tank_R", "P1"), ("PumpLine", "P1", "Check", "P1"), ("Check", "P2", "ValveLine", "P1"), ("ValveLine", "P1", "Valve43", "PP"), ("Valve43", "PT", "Tank_V", "P1"), ("Valve43", "PA", "Cylinder", "P1"), ("Valve43", "PB", "Cylinder", "P2"), ("Cylinder", "P3", "Ram", "P1"), ("Ram", "P2", "Load", "P1"), ("StepAdvance", "out", "SpoolCmd", "in1"), ("StepReturn", "out", "SpoolCmd", "in2"), ("SpoolCmd", "out", "Valve43", "in")):  # every connection
        m.connect(a, ap, bb, bp)  # connect it
    return m  # finished model


def press_wiring(s: HydraulicSizing, wiring: Wiring | None = None) -> Wiring:  # power and control wiring for the press (adds to an existing wiring)
    w = wiring or Wiring("Hydraulic press")  # target wiring
    if len(w.pages) < 2:  # need a power and a control page
        w.pages = ["Power", "Control"]  # default pages
    amps = s.motor_kw * 1000 / (1.732 * 400 * 0.85 * 0.9)  # rough 400 V motor current (cos phi 0.85, eff 0.9)
    q1 = w.add_device("-Q1", "breaker_3p", page=1, x=100, y=150, description="Pump motor protection", rating_a=round(amps * 1.1, 1))  # motor breaker
    k1m = w.add_device("-K1", "main_contacts", page=1, x=100, y=300, description="Pump motor contactor")  # main contacts
    m1 = w.add_device("-M1", "motor_3p", page=1, x=100, y=450, description=f"Pump motor {s.motor_kw:g} kW", part_no=f"IEC motor {s.motor_kw:g} kW 4-pole")  # motor
    sec = 1.5 if amps <= 13 else 2.5 if amps <= 18 else 4.0 if amps <= 24 else 6.0 if amps <= 31 else 10.0 if amps <= 42 else 16.0 if amps <= 56 else 25.0  # indicative copper section
    for i, (a, bterm) in enumerate((("2", "1"), ("4", "3"), ("6", "5"))):  # three phases breaker -> contactor
        w.connect(q1, a, k1m, bterm, section_mm2=sec, colour=("BN", "BK", "GY")[i])  # phase wire
    for i, (a, bterm) in enumerate((("2", "U1"), ("4", "V1"), ("6", "W1"))):  # contactor -> motor
        w.connect(k1m, a, m1, bterm, section_mm2=sec, colour=("BN", "BK", "GY")[i], cable="-W1")  # motor cable core
    w.cables["-W1"] = Cable("-W1", f"H07RN-F 4G{sec:g}", 4, 5.0)  # motor cable
    x0 = {name: w.add_device(f"-X0.{i + 1}", "terminal", page=1, x=40 + 30 * i, y=60, strip="-X0", description=name) for i, name in enumerate(("L1", "L2", "L3", "N", "PE"))}  # incoming supply terminals
    for i, (name, term_) in enumerate((("L1", "1"), ("L2", "3"), ("L3", "5"))):  # supply to the motor breaker
        w.connect(x0[name], "2", q1, term_, signal=name, section_mm2=sec, colour=("BN", "BK", "GY")[i])  # phase feed
    w.connect(x0["PE"], "2", m1, "PE", signal="PE", section_mm2=sec, colour="GNYE", cable="-W1")  # motor earth
    f3 = w.add_device("-F3", "breaker", page=1, x=300, y=150, description="Control supply 230 V", rating_a=6)  # supply breaker for the PSU
    t1 = w.add_device("-T1", "power_supply", page=2, x=60, y=100, description="24 V DC control supply")  # PSU
    w.connect(x0["L1"], "2", f3, "1", signal="L1", section_mm2=1.5, colour="BN")  # L1 for the control supply
    w.connect(f3, "2", t1, "L", signal="L1_CTRL", section_mm2=1.5, colour="BN")  # to the PSU
    w.connect(x0["N"], "2", t1, "N", signal="N", section_mm2=1.5, colour="BU")  # neutral
    w.connect(m1, "PE", t1, "PE", signal="PE", section_mm2=1.5, colour="GNYE")  # PSU earth (looped from the motor earth point)
    f2 = w.add_device("-F2", "breaker", page=2, x=160, y=100, description="24 V control circuit", rating_a=6)  # control breaker
    w.connect(t1, "+", f2, "1", signal="P24_IN", colour="DBU", section_mm2=0.75)  # PSU to breaker
    chain24 = [(f2, "2")]  # last 24 V point; every new consumer is looped from it (two wires per screw at most)
    chain0 = [(t1, "-")]  # last 0 V point

    def feed24(dev, term_) -> None:  # loop 24 V to the next consumer
        a, at = chain24[0]  # previous point
        w.connect(a, at, dev, term_, signal="P24", colour="DBU", section_mm2=0.75)  # 24 V wire
        chain24[0] = (dev, term_)  # this is now the last point

    def feed0(dev, term_) -> None:  # loop 0 V to the next consumer
        a, at = chain0[0]  # previous point
        w.connect(a, at, dev, term_, signal="M24", colour="WHBU", section_mm2=0.75)  # 0 V wire
        chain0[0] = (dev, term_)  # this is now the last point

    plc = {}  # PLC points by address
    for addr, kind, sig in (("%I0.0", "plc_input", "PRESS_2H_LEFT_S1"), ("%I0.1", "plc_input", "PRESS_2H_RIGHT_S2"), ("%I0.2", "plc_input", "PRESS_TOP_B2"), ("%I0.3", "plc_input", "PRESS_BOTTOM_B3"), ("%I0.4", "plc_input", "PRESS_ESTOP_OK"), ("%IW64", "plc_analog_in", "PRESS_P_A"), ("%Q0.0", "plc_output", "PRESS_ADV_Y1"), ("%Q0.1", "plc_output", "PRESS_RET_Y2"), ("%Q0.2", "plc_output", "PRESS_PUMP_RUN")):  # I/O map
        plc[sig] = w.add_device("-A1", kind, page=2, x=500, y=100 + 40 * len(plc), plc_address=addr, description=sig.replace("_", " ").title())  # one PLC point (all share tag -A1)
    n = 0  # terminal counter

    def term() -> object:  # next terminal on strip -X1
        nonlocal n  # update the counter
        n += 1  # next number
        return w.add_device(f"-X1.{n}", "terminal", page=2, x=300, y=60 + 25 * n, strip="-X1")  # new terminal

    for tag, kind, sig, desc in (("-S1", "pushbutton_no", "PRESS_2H_LEFT_S1", "Two-hand left"), ("-S2", "pushbutton_no", "PRESS_2H_RIGHT_S2", "Two-hand right"), ("-B2", "limit_switch", "PRESS_TOP_B2", "Ram top"), ("-B3", "limit_switch", "PRESS_BOTTOM_B3", "Ram bottom"), ("-S0", "estop", "PRESS_ESTOP_OK", "E-stop (monitoring contact)")):  # 24 V inputs through terminals
        dev = w.add_device(tag, kind, page=2, x=200, y=60 + 40 * n, description=desc)  # field device
        x_in, x_feed = term(), term()  # one terminal for the signal, one for the 24 V feed
        first, second = dev.terminals[0], dev.terminals[1]  # contact terminals
        feed24(x_feed, "1")  # 24 V to the feed terminal
        w.connect(x_feed, "2", dev, first, signal="P24", colour="DBU", section_mm2=0.75)  # feed to the device
        w.connect(dev, second, x_in, "2", signal=sig, colour="DBU", section_mm2=0.75)  # device output to terminal
        w.connect(x_in, "1", plc[sig], plc[sig].terminals[0], signal=sig, colour="DBU", section_mm2=0.5)  # terminal to the PLC input
    b1 = w.add_device("-B1", "pressure_sensor", page=2, x=200, y=320, description="Pressure transmitter A side, 4-20 mA")  # pressure sensor
    xs = term()  # sensor signal terminal
    feed24(b1, "1")  # sensor supply
    w.connect(b1, "3", xs, "2", signal="PRESS_P_A", colour="WH", section_mm2=0.5)  # sensor signal
    w.connect(xs, "1", plc["PRESS_P_A"], "AI", signal="PRESS_P_A", colour="WH", section_mm2=0.5)  # to analog input
    feed0(b1, "2")  # sensor 0 V
    for tag, sig, desc in (("-Y1", "PRESS_ADV_Y1", "Valve solenoid advance"), ("-Y2", "PRESS_RET_Y2", "Valve solenoid return")):  # solenoids from PLC outputs
        y = w.add_device(tag, "solenoid", page=2, x=650, y=100 + 60 * (tag == "-Y2"), description=desc, part_no=f"{s.valve} 24 V DC coil")  # solenoid
        xo = term()  # output terminal
        w.connect(plc[sig], "Q", xo, "1", signal=sig, colour="DBU", section_mm2=0.75)  # PLC output to terminal
        w.connect(xo, "2", y, "1", signal=sig, colour="DBU", section_mm2=0.75)  # terminal to coil
        feed0(y, "2")  # coil 0 V
    k1 = w.add_device("-K1", "contactor_coil", page=2, x=650, y=260, description="Pump motor contactor coil")  # contactor coil
    w.connect(plc["PRESS_PUMP_RUN"], "Q", k1, "A1", signal="PRESS_PUMP_RUN", colour="DBU", section_mm2=0.75)  # PLC output to coil
    feed0(k1, "A2")  # coil 0 V
    w.number_wires()  # number every wire
    return w  # finished wiring


def add_press_to_project(project, s: HydraulicSizing, workspace: str = "fluid") -> dict[str, list[str]]:  # cylinder, pump, motor parts and the shared signal list as one undo step
    m = project.model  # short name
    added: dict[str, list[str]] = {"parts": [], "signals": []}  # report
    project.undo.begin_macro("Add hydraulic press")  # one undo step
    try:  # always close
        for tag, value, props in (("-MM1", f"Cylinder {s.bore_mm:g}/{s.rod_mm:g} x {s.brief.stroke_mm:g}", {"fluid": "cylinder", "bore_mm": s.bore_mm, "rod_mm": s.rod_mm, "stroke_mm": s.brief.stroke_mm}), ("-GP1", f"Gear/axial pump {s.pump_cc:g} cm3/rev", {"fluid": "pump"}), ("-QM1", f"4/3 valve {s.valve} tandem centre", {"fluid": "valve"}), ("-FV1", f"Relief valve set {s.relief_bar:g} bar", {"fluid": "relief"}), ("-RM1", "Check valve", {"fluid": "check"}), ("-CM1", f"Tank {s.tank_l:g} L", {"fluid": "tank"})):  # fluid parts (ISO 1219 style tags)
            if m.part_by_designator(tag) is None:  # not there yet
                project.cmd_add_part(Part(new_id("part"), tag, value, props=props), workspace)  # add it
                added["parts"].append(tag)  # note it
        for name, kind, desc in SIGNALS:  # shared signals
            if m.signal_by_name(name) is None:  # new
                sig = Signal(new_id("sig"), name, kind, desc)  # signal
                project.undo.push(Command(f"Add signal {name}", lambda x=sig: m.add_signal(x), lambda x=sig: m.remove_signal(x.id), workspace))  # undoable add
                added["signals"].append(name)  # note it
    finally:  # always
        project.undo.end_macro()  # close the step
    return added  # report


def save_press(project, brief: Brief) -> Path:  # remember the brief in the project
    path = project.path(FLUID_FILE)  # target
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps({"schema": 1, "brief": asdict(brief)}, indent=2), encoding="utf-8")  # write
    project.model.files["fluid"] = FLUID_FILE  # the model knows the file
    return path  # where it went


def load_press(project) -> Brief | None:  # brief saved in the project, if any
    path = project.path(FLUID_FILE)  # where it would be
    if not path.exists():  # nothing saved
        return None  # no brief
    data = json.loads(path.read_text(encoding="utf-8")).get("brief", {})  # stored brief
    return Brief(**{k: v for k, v in data.items() if k in Brief.__dataclass_fields__})  # rebuild it


def from_brief(text: str) -> HydraulicSizing:  # one call: brief text -> sizing
    return size_hydraulic_press(parse_brief(text))  # parse and size
