"""Touchstone (.sNp) reader and simple S-parameter checks. Uses scikit-rf when it is installed, else a built-in reader."""  # module purpose

from __future__ import annotations  # allow modern type hints

import cmath  # complex maths
import math  # logs and angles
import re  # file extension
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

_UNITS = {"hz": 1.0, "khz": 1e3, "mhz": 1e6, "ghz": 1e9}  # frequency multipliers


@dataclass  # plain record
class SParams:  # n-port S-parameters
    ports: int  # number of ports
    z0: float  # reference impedance, ohm
    freqs: list[float] = field(default_factory=list)  # Hz
    s: list[list[list[complex]]] = field(default_factory=list)  # per frequency: n x n matrix
    engine: str = "Axiom Touchstone reader"  # what read it

    def sij_db(self, i: int, j: int) -> list[float]:  # |Sij| in dB over frequency (1-based ports)
        return [20 * math.log10(max(abs(m[i - 1][j - 1]), 1e-15)) for m in self.s]  # magnitudes

    def at(self, i: int, j: int, f_hz: float) -> complex:  # Sij at a frequency (linear interpolation)
        fs = self.freqs  # frequencies
        if f_hz <= fs[0]:  # below range
            return self.s[0][i - 1][j - 1]  # first point
        for k in range(1, len(fs)):  # find the interval
            if f_hz <= fs[k]:  # inside it
                w = (f_hz - fs[k - 1]) / (fs[k] - fs[k - 1])  # weight
                return self.s[k - 1][i - 1][j - 1] * (1 - w) + self.s[k][i - 1][j - 1] * w  # blend
        return self.s[-1][i - 1][j - 1]  # above range


def read_touchstone(path: Path) -> SParams:  # parse a .sNp file
    try:  # prefer scikit-rf when present
        import skrf  # type: ignore[import-not-found]  # optional dependency
        net = skrf.Network(str(path))  # read it
        return SParams(net.nports, float(net.z0[0][0].real), list(net.f), [[[complex(v) for v in row] for row in m] for m in net.s],  # convert
                       f"scikit-rf {skrf.__version__}")  # label
    except ImportError:  # not installed
        pass  # use the built-in reader
    m = re.search(r"\.s(\d+)p$", path.name.lower())  # port count from the extension
    n = int(m.group(1)) if m else 2  # default two-port
    unit, fmt, z0 = 1e9, "ma", 50.0  # Touchstone defaults
    numbers: list[float] = []  # every data number
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():  # each line
        line = raw.split("!")[0].strip()  # drop comments
        if not line:  # empty
            continue  # skip
        if line.startswith("#"):  # option line: # GHz S MA R 50
            toks = line[1:].lower().split()  # words
            for k, tok in enumerate(toks):  # each word
                if tok in _UNITS:  # frequency unit
                    unit = _UNITS[tok]  # multiplier
                elif tok in ("ma", "db", "ri"):  # number format
                    fmt = tok  # keep
                elif tok == "r" and k + 1 < len(toks):  # reference impedance
                    z0 = float(toks[k + 1])  # value
            continue  # next line
        if line.startswith("["):  # Touchstone 2 keywords are not handled
            continue  # skip
        numbers += [float(v) for v in line.split()]  # data
    per = 1 + 2 * n * n  # numbers per frequency
    out = SParams(n, z0)  # result
    for k in range(0, len(numbers) - per + 1, per):  # each frequency block
        block = numbers[k:k + per]  # one frequency
        out.freqs.append(block[0] * unit)  # Hz
        vals = []  # complex values in file order
        for a, b in zip(block[1::2], block[2::2]):  # pairs
            if fmt == "ri":  # real/imaginary
                vals.append(complex(a, b))  # direct
            elif fmt == "ma":  # magnitude/angle
                vals.append(cmath.rect(a, math.radians(b)))  # polar
            else:  # dB/angle
                vals.append(cmath.rect(10 ** (a / 20), math.radians(b)))  # polar from dB
        if n == 2:  # two-port files list S11 S21 S12 S22
            out.s.append([[vals[0], vals[2]], [vals[1], vals[3]]])  # column order quirk of the format
        else:  # row order
            out.s.append([vals[r * n:(r + 1) * n] for r in range(n)])  # matrix
    return out  # parsed data


def write_touchstone(sp: SParams, path: Path) -> Path:  # save as RI format (used by tests and by openEMS results)
    lines = [f"! Axiom Studio", f"# Hz S RI R {sp.z0:g}"]  # header
    for f, m in zip(sp.freqs, sp.s):  # each frequency
        if sp.ports == 2:  # two-port column order
            vals = [m[0][0], m[1][0], m[0][1], m[1][1]]  # S11 S21 S12 S22
        else:  # row order
            vals = [v for row in m for v in row]  # flatten
        lines.append(f"{f:.9g} " + " ".join(f"{v.real:.9g} {v.imag:.9g}" for v in vals))  # data line
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")  # save
    return path  # file path


def channel_summary(sp: SParams, nyquist_hz: float) -> dict[str, float]:  # insertion and return loss at Nyquist
    il = -20 * math.log10(max(abs(sp.at(2, 1, nyquist_hz)), 1e-15))  # insertion loss, dB (positive)
    rl = -20 * math.log10(max(abs(sp.at(1, 1, nyquist_hz)), 1e-15))  # return loss, dB (positive)
    return {"insertion_loss_db": il, "return_loss_db": rl}  # results
