"""Hardware-in-the-loop comparison: put a measured signal from the real board next to the simulated one and say how far apart they are."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved runs
import math  # statistics
import time  # run ids
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # run folder

from .motor_drive import MotorParams, SimulatedMotor  # the simulated motor used by the touchscreen too

DISCLAIMER = ("A comparison, not a validation or certificate. Accuracy is limited by the board's sensors (encoder resolution, current shunt "  # part 1
              "and ADC), the 20 Hz telemetry rate and the simple model. A pass here means the two curves agree within the tolerance you chose.")  # part 2


@dataclass  # plain record
class Series:  # one time series
    name: str  # what it is, for example "left rpm"
    t: list[float]  # times in seconds
    y: list[float]  # values
    unit: str = ""  # unit text
    source: str = ""  # "measured (fake board)", "measured (real board COM5)", "simulated (Axiom DC motor model)"


def interp(t: list[float], y: list[float], at: float) -> float:  # linear interpolation, clamped at the ends
    if at <= t[0]:  # before the start
        return y[0]  # first value
    if at >= t[-1]:  # after the end
        return y[-1]  # last value
    lo, hi = 0, len(t) - 1  # binary search bounds
    while hi - lo > 1:  # narrow down
        mid = (lo + hi) // 2  # middle
        if t[mid] <= at:  # right half
            lo = mid  # move up
        else:  # left half
            hi = mid  # move down
    f = (at - t[lo]) / (t[hi] - t[lo]) if t[hi] != t[lo] else 0.0  # fraction
    return y[lo] + f * (y[hi] - y[lo])  # value


def rise_time(t: list[float], y: list[float]) -> float | None:  # 10 % to 90 % of the final value
    if len(y) < 3 or not y[-1]:  # too short or no step
        return None  # unknown
    final = y[-1]  # settled value
    t10 = next((ti for ti, yi in zip(t, y) if abs(yi) >= 0.1 * abs(final)), None)  # 10 % crossing
    t90 = next((ti for ti, yi in zip(t, y) if abs(yi) >= 0.9 * abs(final)), None)  # 90 % crossing
    return (t90 - t10) if t10 is not None and t90 is not None else None  # difference


@dataclass  # plain record
class Comparison:  # the answer
    rmse: float  # root-mean-square difference
    max_abs: float  # largest difference
    bias: float  # mean (measured - simulated)
    r2: float  # how much of the measured variation the model explains (1 = all)
    lag_s: float  # time shift that best lines them up (positive: measured is late)
    final_measured: float  # last measured value
    final_simulated: float  # last simulated value
    rise_measured: float | None  # 10-90 % rise time, measured
    rise_simulated: float | None  # 10-90 % rise time, simulated
    tolerance: float  # allowed RMS difference (same unit)
    within: bool  # rmse <= tolerance
    points: int  # samples compared
    disclaimer: str = DISCLAIMER  # always attached

    def summary(self, unit: str = "") -> str:  # one line for the panel
        verdict = "within" if self.within else "OUTSIDE"  # word, not only colour
        return (f"RMS difference {self.rmse:.3g} {unit} ({verdict} tolerance {self.tolerance:g}), max {self.max_abs:.3g}, bias {self.bias:+.3g}, "  # part 1
                f"R² {self.r2:.3f}, lag {self.lag_s * 1000:.0f} ms over {self.points} samples")  # part 2


def compare(measured: Series, simulated: Series, tolerance: float, max_lag_s: float = 0.2) -> Comparison:  # line the two up and measure the gap
    if len(measured.t) < 2 or len(simulated.t) < 2:  # not enough data
        raise ValueError("Need at least two samples in each series")  # refuse
    sim_at = [interp(simulated.t, simulated.y, ti) for ti in measured.t]  # simulated on the measured time base
    diff = [m - s for m, s in zip(measured.y, sim_at)]  # differences
    n = len(diff)  # count
    rmse = math.sqrt(sum(d * d for d in diff) / n)  # RMS
    mean_m = sum(measured.y) / n  # mean measured
    ss_tot = sum((m - mean_m) ** 2 for m in measured.y) or 1e-12  # total variation
    r2 = 1.0 - sum(d * d for d in diff) / ss_tot  # coefficient of determination
    dt = (measured.t[-1] - measured.t[0]) / max(1, n - 1)  # mean sample spacing
    best_lag, best_err = 0.0, float("inf")  # search result
    steps = int(max_lag_s / dt) if dt > 0 else 0  # shifts to try
    for k in range(-steps, steps + 1):  # each shift
        lag = k * dt  # seconds
        err = sum((m - interp(simulated.t, simulated.y, ti - lag)) ** 2 for ti, m in zip(measured.t, measured.y))  # squared error
        if err < best_err - 1e-12:  # better
            best_lag, best_err = lag, err  # keep
    return Comparison(rmse, max(abs(d) for d in diff), sum(diff) / n, r2, best_lag, measured.y[-1], sim_at[-1],  # numbers
                      rise_time(measured.t, measured.y), rise_time(simulated.t, simulated.y), tolerance, rmse <= tolerance, n)  # result


def simulate_motor(duty_t: list[float], duty: list[float], params: MotorParams, dt: float = 0.005) -> Series:  # run the model with the same duty the board got
    motor = SimulatedMotor(params)  # model
    t, y = [], []  # result
    now, end = duty_t[0], duty_t[-1]  # time span
    while now <= end + 1e-9:  # each step
        motor.set_duty(interp(duty_t, duty, now))  # same command as the real motor (step-held by interpolation of samples)
        y.append(motor.step(dt))  # speed
        t.append(now)  # time
        now += dt  # next
    return Series(f"{params.name} rpm", t, y, "rpm", "simulated (Axiom DC motor model, first order)")  # series


def fit_time_constant(t: list[float], rpm: list[float]) -> float | None:  # 63 % rise time of a step response (suggested model value)
    if len(rpm) < 3 or not rpm[-1]:  # nothing to fit
        return None  # unknown
    start = next((i for i, v in enumerate(rpm) if abs(v) > 0.02 * abs(rpm[-1])), None)  # motion starts
    hit = next((ti for ti, v in zip(t, rpm) if abs(v) >= 0.632 * abs(rpm[-1])), None)  # 63.2 % point
    if start is None or hit is None:  # never reached
        return None  # unknown
    return max(0.0, hit - t[max(0, start - 1)])  # seconds


@dataclass  # plain record
class HilRun:  # one saved comparison
    id: str  # run id
    motor: str  # which motor
    measured: Series  # from the board
    simulated: Series  # from the model
    result: Comparison  # numbers
    suggested_time_constant_s: float | None = None  # fitted from the measurement, for the user to accept or not
    notes: list[str] = field(default_factory=list)  # honest notes

    def save(self, runs_folder: Path) -> Path:  # write runs/hil-<id>.json
        folder = Path(runs_folder)  # folder
        folder.mkdir(parents=True, exist_ok=True)  # make it
        path = folder / f"hil-{self.id}.json"  # file
        path.write_text(json.dumps(asdict(self), indent=1), encoding="utf-8")  # write
        return path  # where


def motor_step_run(history: list[tuple[float, float, float, float, int]], params: MotorParams, tolerance_rpm: float, source: str) -> HilRun:  # compare a recorded motor test against the model
    if len(history) < 3:  # not enough telemetry
        raise ValueError("Record a motor test first (at least a few telemetry lines)")  # clear message
    t0 = history[0][0]  # start time
    t = [h[0] - t0 for h in history]  # times from zero
    duty = [h[1] for h in history]  # duty the board reported
    rpm = [h[2] for h in history]  # measured speed
    measured = Series(f"{params.name} rpm", t, rpm, "rpm", source)  # measured series
    simulated = simulate_motor(t, duty, params)  # model with the same input
    result = compare(measured, simulated, tolerance_rpm)  # numbers
    tau = fit_time_constant(t, rpm)  # suggestion
    notes = [f"Model: no-load {params.no_load_rpm:g} rpm, time constant {params.time_constant_s:g} s."]  # what was assumed
    if tau is not None and abs(tau - params.time_constant_s) > 0.25 * params.time_constant_s:  # model looks off
        notes.append(f"Measured time constant looks like {tau:.3f} s; update the motor model if you trust this test.")  # suggestion, never applied automatically
    return HilRun(time.strftime("%Y%m%d-%H%M%S"), params.name, measured, simulated, result, tau, notes)  # run
