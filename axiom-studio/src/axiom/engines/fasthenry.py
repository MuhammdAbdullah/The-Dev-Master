"""FastHenry2 adapter: inductance and resistance of PCB traces and loops. FasterCap is not wrapped yet (see progress.md)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # 2 pi f
import re  # output parsing
from dataclasses import dataclass  # simple record
from pathlib import Path  # file paths

from .solver import StudyResult, run_process, tail  # shared helpers
from .transmission_line import trace_inductance_nh  # closed-form check

COPPER_SIGMA_PER_MM = 5.8e4  # copper conductivity, S/mm

FH_LIMITS = [  # what the FastHenry result does not model
    "Magneto-quasi-static: no capacitance or wave effects; valid while the path is short against the wavelength.",  # physics
    "Return path is only what you draw; a missing ground plane changes inductance a lot.",  # geometry
    "Skin effect is resolved only as far as the filament count allows (nwinc/nhinc).",  # discretisation
]  # end limits


@dataclass  # plain record
class TracePath:  # a polyline trace (mm)
    points: list[tuple[float, float, float]]  # corner points
    width_mm: float = 0.3  # trace width
    thickness_mm: float = 0.035  # copper thickness


def write_inp(path_: TracePath, freqs: tuple[float, float], out: Path, filaments: int = 3) -> Path:  # FastHenry input file
    lines = ["* Axiom Studio trace", ".units mm", f".default sigma={COPPER_SIGMA_PER_MM} w={path_.width_mm} h={path_.thickness_mm} "  # defaults
             f"nwinc={filaments} nhinc={max(1, filaments // 2)}"]  # filament counts
    for i, (x, y, z) in enumerate(path_.points, start=1):  # each node
        lines.append(f"N{i} x={x} y={y} z={z}")  # node
    for i in range(1, len(path_.points)):  # each segment
        lines.append(f"E{i} N{i} N{i + 1}")  # segment
    lines += [f".external N1 N{len(path_.points)}", f".freq fmin={freqs[0]:g} fmax={freqs[1]:g} ndec=1", ".end"]  # port and sweep
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")  # save
    return out  # file path


def read_zc(path: Path) -> list[tuple[float, complex]]:  # (frequency, impedance) rows from Zc.mat (1x1)
    rows = []  # result
    freq = None  # current frequency
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():  # each line
        m = re.search(r"frequency\s*=\s*([\d.eE+-]+)", line)  # header line
        if m:  # new frequency
            freq = float(m.group(1))  # remember
            continue  # next line
        m = re.match(r"\s*([-\d.eE+]+)\s*([+-]\s*[\d.eE+-]+)j", line)  # "  0.01 +0.002j"
        if m and freq is not None:  # data line
            rows.append((freq, complex(float(m.group(1)), float(m.group(2).replace(" ", "")))))  # value
            freq = None  # one value per frequency for a 1x1 matrix
    return rows  # table


def path_length(p: TracePath) -> float:  # polyline length, mm
    return sum(math.dist(a, b) for a, b in zip(p.points, p.points[1:]))  # sum of segments


def run(exe: str, trace: TracePath, workdir: Path, f_hz: float = 1e6) -> StudyResult:  # run FastHenry at one frequency decade
    workdir.mkdir(parents=True, exist_ok=True)  # folder
    inp = write_inp(trace, (f_hz, f_hz), workdir / "trace.inp")  # input
    out = run_process([exe, inp.name], workdir, memory_gb=2)  # run
    zc = workdir / "Zc.mat"  # output
    if out.returncode != 0 or not zc.exists():  # failed
        return StudyResult(False, "FastHenry2", "Medium", list(FH_LIMITS), log=tail(out.output), message="FastHenry failed (see the log).")  # say so
    f, z = read_zc(zc)[0]  # first frequency
    values = {"inductance_nh": z.imag / (2 * math.pi * f) * 1e9, "resistance_mohm": z.real * 1000}  # Zc.mat is in ohms whatever the length unit
    return StudyResult(True, "FastHenry2", "Medium", list(FH_LIMITS), values, {"inductance_nh": "nH", "resistance_mohm": "mΩ"},  # success
                       log=tail(out.output), files=[str(inp), str(zc)], message="Solved.")  # files


def quick_inductance(trace: TracePath) -> StudyResult:  # closed-form estimate (straight segments, no mutual terms)
    total = sum(trace_inductance_nh(math.dist(a, b), trace.width_mm, trace.thickness_mm) for a, b in zip(trace.points, trace.points[1:]))  # sum
    r = path_length(trace) / (COPPER_SIGMA_PER_MM * trace.width_mm * trace.thickness_mm)  # DC resistance, ohm
    return StudyResult(True, "Closed form (Ruehli partial self-inductance)", "Low",  # result
                       ["Partial self-inductance of each straight piece only; mutual terms and the return path are ignored.",  # limits
                        "DC resistance at 20 °C; skin effect raises it at high frequency."],  # limits
                       {"inductance_nh": total, "resistance_mohm": r * 1000}, {"inductance_nh": "nH", "resistance_mohm": "mΩ"}, message="Estimated.")  # values
