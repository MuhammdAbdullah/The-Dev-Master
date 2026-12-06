"""Circuit simulation engine: ngspice (shared library, engine host or batch) and Xyce, with results, probing and measurements."""  # module purpose

from __future__ import annotations  # allow modern type hints

import ast  # safe parsing of probe expressions
import cmath  # phase of complex values
import ctypes  # load the ngspice shared library
import ctypes.util  # find the shared library on the system
import glob  # versioned Windows install folders
import json  # engine host messages and saved results
import math  # maths helpers
import os  # environment variables
import random  # Monte Carlo tolerances
import re  # netlist and log parsing
import shutil  # find programs on PATH
import struct  # binary raw files
import subprocess  # run engines as child processes
import sys  # platform and Python path
import tempfile  # scratch folders for batch runs
import threading  # lock around the engine host pipe
import time  # run timing
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from .discovery import bundled_root, find_engine  # shared engine lookup

# Fixed honesty text shown next to every circuit simulation result.
BASE_LIMITS = (  # default accuracy limits for SPICE results
    "Accuracy depends on the device models: parts without a vendor model are ideal. "  # model quality
    "No PCB parasitics, temperature drift, tolerances (unless Monte Carlo) or EMI are included. "  # what is ignored
    "Numerical tolerances are the engine defaults (reltol 1e-3). "  # solver limits
    "Engineering estimate only, not a certification; confirm on the bench."  # never a certification
)  # end of limits text

# SPICE engineering suffixes, longest first so "meg" wins over "m".
_SUFFIXES = (("meg", 1e6), ("mil", 25.4e-6), ("f", 1e-15), ("p", 1e-12), ("n", 1e-9), ("u", 1e-6), ("µ", 1e-6),  # small and special
             ("m", 1e-3), ("k", 1e3), ("g", 1e9), ("t", 1e12))  # large multipliers
_VALUE_RE = re.compile(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)([a-zµ]*)", re.IGNORECASE)  # number then suffix letters
_ANALYSIS_DIRECTIVES = (".op", ".ac", ".dc", ".tran", ".noise", ".tf", ".sens", ".pz", ".disto", ".four")  # analysis lines
_SCALE_NAMES = ("time", "frequency", "v-sweep", "i-sweep", "temp-sweep", "res-sweep", "sweep")  # x-axis vectors


class SimulationError(RuntimeError):  # raised when an engine rejects the circuit or crashes
    """The engine failed; .log holds the engine output for the Console."""  # class purpose

    def __init__(self, message: str, log: str = "") -> None:  # keep the engine log
        super().__init__(message)  # normal exception text
        self.log = log  # engine output


# ----------------------------------------------------------------------------- values


def parse_value(text: str | float | int) -> float:  # "4.7k" -> 4700.0
    if isinstance(text, (int, float)):  # already a number
        return float(text)  # nothing to parse
    s = str(text).strip().strip("{}")  # drop spaces and parameter braces
    match = _VALUE_RE.match(s)  # number with optional suffix
    if not match:  # not a number
        raise ValueError(f"Not a SPICE value: {text!r}")  # tell the caller
    number = float(match.group(1))  # numeric part
    suffix = match.group(2).lower()  # suffix letters (units after the suffix are ignored, like SPICE)
    for name, mult in _SUFFIXES:  # check each known suffix
        if suffix.startswith(name):  # suffix matches
            return number * mult  # scale it
    return number  # no suffix (or only a unit such as "V")


def format_value(value: float, unit: str = "", digits: int = 4) -> str:  # 4700 -> "4.7 k" + unit
    if value == 0 or not math.isfinite(value):  # zero, inf or nan
        return f"{value:g} {unit}".strip()  # plain text
    prefixes = [(1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"), (1e-6, "µ"),  # engineering prefixes
                (1e-9, "n"), (1e-12, "p"), (1e-15, "f")]  # small prefixes
    mag = abs(value)  # size of the number
    for scale, prefix in prefixes:  # biggest prefix that fits
        if mag >= scale * 0.9999999:  # fits this prefix
            return f"{value / scale:.{digits}g} {prefix}{unit}".strip()  # scaled text
    return f"{value:.{digits}g} {unit}".strip()  # tiny values


# ----------------------------------------------------------------------------- analyses


@dataclass  # plain record
class Analysis:  # one SPICE analysis such as ".tran 1u 1m"
    kind: str  # op, dc, ac, tran, noise, tf, sens, pz
    args: tuple[str, ...] = ()  # directive arguments in SPICE order

    def directive(self) -> str:  # SPICE text for the netlist
        return " ".join((f".{self.kind}",) + tuple(str(a) for a in self.args))  # ".kind arg arg"

    @classmethod  # constructor
    def op(cls) -> "Analysis":  # DC operating point
        return cls("op")  # no arguments

    @classmethod  # constructor
    def dc(cls, source: str, start: float, stop: float, step: float) -> "Analysis":  # DC sweep of a source
        return cls("dc", (source, f"{start:g}", f"{stop:g}", f"{step:g}"))  # ".dc V1 0 5 0.1"

    @classmethod  # constructor
    def ac(cls, fstart: float, fstop: float, points: int = 50, variation: str = "dec") -> "Analysis":  # small-signal AC sweep
        return cls("ac", (variation, str(points), f"{fstart:g}", f"{fstop:g}"))  # ".ac dec 50 10 1meg"

    @classmethod  # constructor
    def tran(cls, tstop: float, tstep: float | None = None, tstart: float = 0.0, tmax: float | None = None) -> "Analysis":  # transient
        step = tstep if tstep else tstop / 1000.0  # default print step: 1000 points
        args = [f"{step:g}", f"{tstop:g}"]  # required arguments
        if tstart or tmax:  # optional start time
            args.append(f"{tstart:g}")  # start saving at tstart
        if tmax:  # optional maximum internal step
            args.append(f"{tmax:g}")  # limit the solver step
        return cls("tran", tuple(args))  # ".tran step stop [start [max]]"

    @classmethod  # constructor
    def noise(cls, output: str, source: str, fstart: float, fstop: float, points: int = 20, ref: str = "0") -> "Analysis":  # noise
        out = f"v({output})" if ref in ("0", "") else f"v({output},{ref})"  # output voltage
        return cls("noise", (out, source, "dec", str(points), f"{fstart:g}", f"{fstop:g}"))  # ".noise v(out) V1 dec 20 10 1meg"

    @classmethod  # constructor
    def tf(cls, output: str, source: str) -> "Analysis":  # DC small-signal transfer function
        return cls("tf", (f"v({output})", source))  # ".tf v(out) V1"

    @classmethod  # constructor
    def sens(cls, output: str) -> "Analysis":  # DC sensitivity of an output to every parameter
        return cls("sens", (f"v({output})",))  # ".sens v(out)"

    @classmethod  # constructor
    def pz(cls, in_p: str, in_n: str, out_p: str, out_n: str, what: str = "pz") -> "Analysis":  # poles and zeros
        return cls("pz", (in_p, in_n, out_p, out_n, "vol", what))  # ".pz in 0 out 0 vol pz"


# ----------------------------------------------------------------------------- netlist


@dataclass  # plain record
class Element:  # one circuit element line
    name: str  # designator such as R1
    kind: str  # first letter, upper case
    nodes: list[str]  # connected nodes
    value: str  # value or model text (may be empty)
    index: int  # line number inside Netlist.lines


_NODE_COUNTS = {"R": 2, "C": 2, "L": 2, "V": 2, "I": 2, "D": 2, "B": 2, "F": 2, "H": 2, "W": 2,  # two-terminal elements
                "E": 4, "G": 4, "S": 4, "T": 4, "Q": 3, "J": 3, "M": 4, "Z": 3, "K": 0}  # multi-terminal elements


class Netlist:  # text netlist with small editing helpers (kept as text so any SPICE feature passes through)
    """A SPICE netlist. Lines are kept as written; continuation lines are joined."""  # class purpose

    def __init__(self, text: str) -> None:  # parse the text
        raw = text.replace("\r\n", "\n").split("\n")  # split into lines
        joined: list[str] = []  # lines with "+" continuations merged
        for line in raw:  # each raw line
            if line.startswith("+") and joined:  # continuation of the previous line
                joined[-1] += " " + line[1:].strip()  # append it
            else:  # a new line
                joined.append(line.rstrip())  # keep it
        while joined and not joined[-1].strip():  # drop trailing blank lines
            joined.pop()  # remove one
        self.lines = joined or ["* untitled"]  # first line is always the title in SPICE

    @property  # read-only
    def title(self) -> str:  # first line
        return self.lines[0]  # SPICE title line

    def text(self) -> str:  # netlist back to text
        out = list(self.lines)  # copy
        if not any(l.strip().lower() == ".end" for l in out):  # no .end yet
            out.append(".end")  # SPICE needs it
        return "\n".join(out) + "\n"  # one string

    def elements(self) -> list[Element]:  # every element line
        result = []  # found elements
        in_control = False  # skip .control blocks
        depth = 0  # skip .subckt bodies
        for i, line in enumerate(self.lines[1:], start=1):  # skip the title
            s = line.strip()  # without spaces
            low = s.lower()  # lower case
            if low.startswith(".control"):  # start of a control block
                in_control = True  # skip until .endc
            elif low.startswith(".endc"):  # end of control block
                in_control = False  # back to circuit lines
            elif low.startswith(".subckt"):  # subcircuit body starts
                depth += 1  # nested level
            elif low.startswith(".ends"):  # subcircuit body ends
                depth -= 1  # back out
            if in_control or depth or not s or s[0] in "*.;":  # comments, directives, hidden lines
                continue  # not a top-level element
            toks = s.split(";")[0].split()  # drop inline comment, split into tokens
            kind = toks[0][0].upper()  # element letter
            if kind == "X":  # subcircuit call: nodes are all tokens before the subcircuit name
                plain = [t for t in toks[1:] if "=" not in t]  # drop parameters
                nodes, value = plain[:-1], plain[-1] if plain else ""  # last plain token is the subcircuit
            else:  # normal element
                count = _NODE_COUNTS.get(kind, 2)  # how many nodes it has
                nodes = toks[1:1 + count]  # its nodes
                value = " ".join(toks[1 + count:])  # rest of the line
            result.append(Element(toks[0], kind, [n.lower() for n in nodes], value, i))  # remember it
        return result  # all elements

    def element(self, name: str) -> Element | None:  # find one element by designator
        for el in self.elements():  # each element
            if el.name.lower() == name.lower():  # same name (SPICE is case-insensitive)
                return el  # found
        return None  # not found

    def nodes(self) -> list[str]:  # every node name except ground
        names = set()  # unique names
        for el in self.elements():  # each element
            names.update(n for n in el.nodes if n not in ("0", "gnd"))  # its nodes
        return sorted(names)  # alphabetical

    def replace_value(self, name: str, value: str) -> None:  # change "R1 a b 1k" to "R1 a b <value>"
        el = self.element(name)  # find it
        if el is None:  # unknown element
            raise KeyError(name)  # tell the caller
        toks = self.lines[el.index].split()  # its tokens
        count = len(el.nodes)  # number of nodes
        self.lines[el.index] = " ".join(toks[:1 + count] + [value])  # rebuild the line

    def set_param(self, name: str, value: str) -> None:  # change or add ".param name=value"
        pattern = re.compile(rf"(\b{re.escape(name)}\s*=\s*)([^\s]+)", re.IGNORECASE)  # name=value inside a .param line
        for i, line in enumerate(self.lines):  # each line
            if line.strip().lower().startswith(".param") and pattern.search(line):  # the right .param line
                self.lines[i] = pattern.sub(lambda m: m.group(1) + value, line, count=1)  # replace the value
                return  # done
        self.lines.insert(1, f".param {name}={value}")  # not present: add after the title

    def strip_analyses(self) -> None:  # remove analysis directives so new ones can be added
        self.lines = [self.lines[0]] + [l for l in self.lines[1:] if not l.strip().lower().startswith(_ANALYSIS_DIRECTIVES)]  # keep the rest

    def analyses(self) -> list[str]:  # analysis directives in the netlist
        return [l.strip() for l in self.lines[1:] if l.strip().lower().startswith(_ANALYSIS_DIRECTIVES)]  # matching lines

    def add_lines(self, lines: list[str]) -> None:  # insert lines before .end
        end = [i for i, l in enumerate(self.lines) if l.strip().lower() == ".end"]  # position of .end
        at = end[0] if end else len(self.lines)  # insert point
        self.lines[at:at] = list(lines)  # insert

    def copy(self) -> "Netlist":  # independent copy
        return Netlist("\n".join(self.lines))  # rebuild from text


def build_netlist(netlist: str, analyses: list[Analysis] | None = None, extra: list[str] | None = None) -> str:  # final text for an engine
    net = Netlist(netlist)  # parse
    if analyses:  # caller chose analyses
        net.strip_analyses()  # drop the ones written in the netlist
        net.add_lines([a.directive() for a in analyses])  # add the chosen ones
    if extra:  # extra lines (instrument sources, options)
        net.add_lines(extra)  # add them
    return net.text()  # final netlist


# ----------------------------------------------------------------------------- results


_KIND_BY_PLOTNAME = (("transient", "tran"), ("ac analysis", "ac"), ("dc transfer", "dc"), ("operating point", "op"),  # raw "Plotname:" text
                     ("noise", "noise"), ("transfer function", "tf"), ("sensitivity", "sens"), ("pole-zero", "pz"),  # more raw names
                     ("dc op", "op"))  # Xyce wording


def plot_kind(name: str) -> str:  # "tran1" or "Transient Analysis" -> "tran"
    low = name.lower()  # lower case
    for key, kind in _KIND_BY_PLOTNAME:  # raw file plot names
        if key in low:  # matches
            return kind  # known kind
    stripped = re.sub(r"\d+$", "", low)  # ngspice plot names: tran1, ac2, ...
    return stripped or "unknown"  # kind from the prefix


def canonical_name(name: str, vtype: str = "") -> str:  # one naming style for every engine: v(node), i(element)
    low = name.strip().lower()  # SPICE names are case-insensitive
    if low in _SCALE_NAMES or low.endswith("-sweep"):  # x-axis vector
        return low  # keep as is
    m = re.fullmatch(r"(?:i\()?@([^\[]+)\[i\]\)?", low)  # ngspice "@r1[i]" device current (or "i(@r1[i])" in raw files)
    if m:  # device current
        return f"i({m.group(1)})"  # i(r1)
    m = re.fullmatch(r"(?:i\()?([^()#]+)#branch\)?", low)  # "v1#branch" or "i(v1#branch)"
    if m:  # branch current
        return f"i({m.group(1)})"  # i(v1)
    if low.startswith(("v(", "i(")):  # already in v()/i() form
        return low  # keep
    if vtype == "voltage":  # bare node name from ngspice
        return f"v({low})"  # v(node)
    if vtype == "current":  # bare current
        return f"i({low})"  # i(name)
    return low  # other vectors (noise spectra, tf results)


@dataclass  # plain record
class Plot:  # one analysis result (one ngspice "plot")
    name: str  # engine plot name, e.g. tran1
    kind: str  # op, dc, ac, tran, noise, tf, sens, pz
    scale: str | None  # name of the x-axis vector, or None for single-point results
    vectors: dict[str, list]  # canonical name -> values (float or complex)

    @property  # read-only
    def x(self) -> list[float]:  # x-axis values (real part)
        if not self.scale or self.scale not in self.vectors:  # single-point result
            return [0.0]  # one point
        return [v.real if isinstance(v, complex) else v for v in self.vectors[self.scale]]  # real x values

    def names(self) -> list[str]:  # every vector except the scale
        return [n for n in self.vectors if n != self.scale]  # result vectors

    def get(self, name: str) -> list:  # vector by any spelling
        key = canonical_name(name, "voltage" if "(" not in name and name.lower() not in self.vectors else "")  # normalise
        if key in self.vectors:  # canonical form exists
            return self.vectors[key]  # found
        if name.lower() in self.vectors:  # raw lower-case name
            return self.vectors[name.lower()]  # found
        raise KeyError(f"No vector {name!r} in {self.name}. Available: {', '.join(self.names())}")  # helpful error

    def voltage(self, node: str, ref: str | None = None) -> list:  # V(node) or V(node, ref)
        a = [0.0] * len(self.x) if node in ("0", "gnd") else self.get(f"v({node.lower()})")  # first node
        if not ref or ref in ("0", "gnd"):  # referenced to ground
            return list(a)  # copy
        b = self.get(f"v({ref.lower()})")  # reference node
        return [p - q for p, q in zip(a, b)]  # difference

    def current(self, element: str) -> list:  # I(element), positive into the first node
        return self.get(f"i({element.lower()})")  # current vector

    def is_complex(self) -> bool:  # AC results are complex
        return any(isinstance(v[0], complex) for v in self.vectors.values() if v)  # any complex vector

    def to_dict(self) -> dict:  # JSON-ready
        def enc(vals: list) -> dict:  # encode one vector
            if vals and isinstance(vals[0], complex):  # complex vector
                return {"re": [v.real for v in vals], "im": [v.imag for v in vals]}  # two lists
            return {"re": [float(v) for v in vals]}  # real list
        return {"name": self.name, "kind": self.kind, "scale": self.scale, "vectors": {k: enc(v) for k, v in self.vectors.items()}}  # record

    @classmethod  # constructor
    def from_dict(cls, d: dict) -> "Plot":  # back from JSON
        vecs = {}  # decoded vectors
        for k, v in d["vectors"].items():  # each vector
            vecs[k] = [complex(a, b) for a, b in zip(v["re"], v["im"])] if "im" in v else list(v["re"])  # complex or real
        return cls(d["name"], d["kind"], d.get("scale"), vecs)  # rebuild


@dataclass  # plain record
class SimResult:  # everything one simulation run produced
    plots: list[Plot]  # one per analysis
    engine: str  # engine and version, e.g. "ngspice 42"
    backend: str  # how it ran: ngspice-shared, ngspice-host, ngspice-cli, xyce
    fidelity: str = "High"  # High for SPICE with real models; the UI lowers it for ideal parts
    limits: str = BASE_LIMITS  # what is not modelled
    log: str = ""  # engine output
    netlist: str = ""  # exact netlist simulated
    elapsed: float = 0.0  # seconds
    params: dict = field(default_factory=dict)  # stepped or Monte Carlo values for this run

    def plot(self, kind: str) -> Plot:  # first plot of a kind
        for p in self.plots:  # each plot
            if p.kind == kind:  # matches
                return p  # found
        raise KeyError(f"No {kind} result. This run has: {', '.join(p.kind for p in self.plots) or 'nothing'}")  # helpful error

    def kinds(self) -> list[str]:  # analysis kinds present
        return [p.kind for p in self.plots]  # in order

    def label(self) -> str:  # honesty line shown with every result
        return f"Engine: {self.engine} ({self.backend}). Fidelity: {self.fidelity}. Limits: {self.limits}"  # one line

    def to_dict(self) -> dict:  # JSON-ready
        return {"plots": [p.to_dict() for p in self.plots], "engine": self.engine, "backend": self.backend,  # main data
                "fidelity": self.fidelity, "limits": self.limits, "log": self.log, "netlist": self.netlist,  # honesty and inputs
                "elapsed": self.elapsed, "params": self.params}  # timing and parameters

    @classmethod  # constructor
    def from_dict(cls, d: dict) -> "SimResult":  # back from JSON
        return cls([Plot.from_dict(p) for p in d["plots"]], d["engine"], d["backend"], d.get("fidelity", "High"),  # main data
                   d.get("limits", BASE_LIMITS), d.get("log", ""), d.get("netlist", ""), d.get("elapsed", 0.0), d.get("params", {}))  # rest

    def save(self, path: Path) -> Path:  # write to the project's runs folder
        path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
        path.write_text(json.dumps(self.to_dict()), encoding="utf-8")  # plain JSON
        return path  # where it went


# ----------------------------------------------------------------------------- raw files (ngspice batch and Xyce)


def parse_raw(data: bytes) -> list[Plot]:  # read a SPICE raw file (ASCII or binary, one or more plots)
    plots: list[Plot] = []  # result
    pos = 0  # read position
    while pos < len(data):  # one plot per loop
        header: dict[str, str] = {}  # header fields
        variables: list[tuple[str, str]] = []  # (name, type) per variable
        mode = None  # "ascii" or "binary"
        while pos < len(data):  # header lines
            end = data.find(b"\n", pos)  # end of line
            if end < 0:  # no more lines
                end = len(data)  # last line
            line = data[pos:end].decode("latin-1").rstrip("\r")  # one header line
            pos = end + 1  # next line
            if not line.strip():  # blank line between plots
                continue  # skip
            low = line.lower()  # lower case
            if low.startswith("variables:"):  # variable list follows
                nvars = int(header.get("no. variables", "0"))  # how many
                rest = line.split(":", 1)[1].split()  # Xyce may put the first variable on the same line
                lines = [rest] if rest else []  # already read variable lines
                while len(lines) < nvars:  # read the remaining variable lines
                    end = data.find(b"\n", pos)  # end of line
                    toks = data[pos:end].decode("latin-1").split()  # index name type
                    pos = end + 1  # next line
                    if toks:  # skip blank lines
                        lines.append(toks)  # keep
                variables = [(t[1], t[2] if len(t) > 2 else "") for t in lines]  # (name, type)
                continue  # next header line
            if low.startswith("values:"):  # ASCII data follows
                mode = "ascii"  # remember
                break  # header done
            if low.startswith("binary:"):  # binary data follows
                mode = "binary"  # remember
                break  # header done
            if ":" in line:  # "Key: value"
                k, v = line.split(":", 1)  # split
                header[k.strip().lower()] = v.strip()  # store
        if mode is None:  # no more plots
            break  # done
        flags = header.get("flags", "real").lower()  # real or complex
        is_complex = "complex" in flags  # complex data (AC)
        npoints = int(header.get("no. points", "0"))  # number of points
        nvars = len(variables)  # number of variables
        values: list[list] = [[] for _ in range(nvars)]  # one list per variable
        if mode == "binary":  # packed doubles
            width = 16 if is_complex else 8  # bytes per value
            if not is_complex and "double" not in flags and "real" not in flags:  # unknown format
                raise SimulationError(f"Unsupported raw file flags: {flags}")  # tell the caller
            for _ in range(npoints):  # each point
                for j in range(nvars):  # each variable
                    if is_complex:  # two doubles
                        re_, im_ = struct.unpack_from("<dd", data, pos)  # real, imag
                        values[j].append(complex(re_, im_))  # store
                    else:  # one double
                        values[j].append(struct.unpack_from("<d", data, pos)[0])  # store
                    pos += width  # advance
        else:  # ASCII numbers
            tokens: list[str] = []  # numbers still needed
            need = npoints * nvars  # total values
            while len(tokens) < need + npoints and pos < len(data):  # read until all values (plus point indices) are in
                end = data.find(b"\n", pos)  # end of line
                if end < 0:  # last line
                    end = len(data)  # to the end
                line = data[pos:end].decode("latin-1").strip()  # one line
                if line.lower().startswith(("title:", "plotname:")):  # next plot started early
                    break  # stop here
                pos = end + 1  # next line
                if line:  # skip blank lines
                    tokens.extend(line.split())  # "index value" or "value"
            k = 0  # token index
            for _ in range(npoints):  # each point
                k += 1  # skip the point index
                for j in range(nvars):  # each variable
                    tok = tokens[k]  # one value
                    k += 1  # next
                    if is_complex:  # "re,im"
                        a, b = tok.split(",")  # parts
                        values[j].append(complex(float(a), float(b)))  # store
                    else:  # real
                        values[j].append(float(tok))  # store
        name = header.get("plotname", "plot")  # analysis name
        kind = plot_kind(name)  # short kind
        vecs: dict[str, list] = {}  # canonical vectors
        scale = None  # x-axis
        for j, (vname, vtype) in enumerate(variables):  # each variable
            cname = canonical_name(vname, vtype.lower())  # one naming style
            vals = values[j]  # its values
            if j == 0 and kind in ("tran", "ac", "dc", "noise"):  # first variable is the x-axis
                scale = cname  # remember the scale
                vals = [v.real if isinstance(v, complex) else v for v in vals]  # x is real
            vecs[cname] = vals  # store
        plots.append(Plot(f"{kind}{len(plots) + 1}", kind, scale, vecs))  # one plot done
    return plots  # every plot in the file


# ----------------------------------------------------------------------------- ngspice shared library


class _VectorInfo(ctypes.Structure):  # struct vector_info from sharedspice.h
    _fields_ = [("v_name", ctypes.c_char_p), ("v_type", ctypes.c_int), ("v_flags", ctypes.c_short),  # name, type, flags
                ("v_realdata", ctypes.POINTER(ctypes.c_double)), ("v_compdata", ctypes.POINTER(ctypes.c_double)),  # data pointers
                ("v_length", ctypes.c_int)]  # number of points


_SV_TYPES = {1: "time", 2: "frequency", 3: "voltage", 4: "current"}  # ngspice vector types we care about


def find_ngspice_library() -> str | None:  # path of ngspice.dll / libngspice.so, or None
    override = os.environ.get("AXIOM_NGSPICE_LIB")  # tests and dev builds can point at a file
    if override and Path(override).exists():  # override present
        return override  # use it
    names = ("ngspice.dll", "libngspice-0.dll", "libngspice.so", "libngspice.so.0", "libngspice.dylib")  # library file names
    for name in names:  # bundled copy first (installer puts it in engines/ngspice/bin)
        for hit in bundled_root().glob(f"ngspice*/bin/{name}"):  # engines/ngspice/bin/<name>
            return str(hit)  # use it
    exe = find_engine("ngspice")  # the ngspice program, if installed
    if exe:  # look next to it (Windows Spice64 layout)
        for name in names:  # each library name
            hit = Path(exe).parent / name  # same folder
            if hit.exists():  # found
                return str(hit)  # use it
    if sys.platform == "win32":  # usual Windows folders for the DLL package
        for pattern in (r"C:\Program Files\Spice64_dll\dll-vs\ngspice.dll", r"C:\Spice64_dll\dll-vs\ngspice.dll"):  # common places
            hits = glob.glob(pattern)  # look
            if hits:  # found
                return hits[0]  # use it
    found = ctypes.util.find_library("ngspice")  # system library search
    if found:  # found by name
        return found  # use it
    for cand in ("/usr/lib/x86_64-linux-gnu/libngspice.so.0", "/usr/lib/libngspice.so.0", "/usr/local/lib/libngspice.so"):  # common Linux places
        if Path(cand).exists():  # present
            return cand  # use it
    return None  # not installed


class NgspiceShared:  # ngspice loaded in this process through ctypes (used inside the engine host)
    """Drives ngspice's shared library. One instance per process: ngspice keeps global state."""  # class purpose

    def __init__(self, path: str | None = None) -> None:  # load and initialise the library
        self.path = path or find_ngspice_library()  # library file
        if not self.path:  # nothing found
            raise SimulationError("ngspice shared library not found. Install ngspice or set its path in Settings.")  # honest error
        if os.name == "nt":  # Windows only searches system folders for a DLL's own dependencies
            self._dll_dir = os.add_dll_directory(str(Path(self.path).parent))  # so libomp140 next to ngspice.dll is found
        self.lib = ctypes.CDLL(self.path, winmode=0) if os.name == "nt" else ctypes.CDLL(self.path)  # load it (winmode=0: standard Windows search incl. its own folder)
        self._out: list[str] = []  # engine text output
        self._exited = False  # ngspice asked to quit
        proto = ctypes.CFUNCTYPE  # C callback type maker
        self._send_char = proto(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)(self._on_char)  # text output callback
        self._send_stat = proto(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)(lambda *_: 0)  # progress callback (ignored)
        self._exit = proto(ctypes.c_int, ctypes.c_int, ctypes.c_bool, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)(self._on_exit)  # quit callback
        self.lib.ngSpice_Init(self._send_char, self._send_stat, self._exit, None, None, None, None)  # start ngspice
        self.lib.ngSpice_AllPlots.restype = ctypes.POINTER(ctypes.c_char_p)  # returns char**
        self.lib.ngSpice_AllVecs.restype = ctypes.POINTER(ctypes.c_char_p)  # returns char**
        self.lib.ngSpice_AllVecs.argtypes = [ctypes.c_char_p]  # takes a plot name
        self.lib.ngGet_Vec_Info.restype = ctypes.POINTER(_VectorInfo)  # returns vector_info*
        self.lib.ngGet_Vec_Info.argtypes = [ctypes.c_char_p]  # takes "plot.vector"
        self.lib.ngSpice_Command.argtypes = [ctypes.c_char_p]  # takes a command string
        self.version = self._read_version()  # e.g. "ngspice 42"

    def _on_char(self, text: bytes, _id: int, _user: object) -> int:  # ngspice printed a line
        self._out.append(text.decode("utf-8", "replace"))  # keep it for the log
        return 0  # ngspice expects 0

    def _on_exit(self, status: int, unload: bool, quit_: bool, _id: int, _user: object) -> int:  # ngspice wants to quit
        self._exited = True  # the library must be reloaded (the host restarts)
        return 0  # acknowledged

    def _read_version(self) -> str:  # ask ngspice for its version
        self._out.clear()  # fresh log
        self.lib.ngSpice_Command(b"version -s")  # short version text
        m = re.search(r"ngspice-?\s*(\d+(?:\.\d+)?)", " ".join(self._out))  # "ngspice-42"
        return f"ngspice {m.group(1)}" if m else "ngspice"  # tidy text

    def _strings(self, ptr: object) -> list[str]:  # turn a NULL-terminated char** into a list
        result, i = [], 0  # output and index
        while ptr and ptr[i]:  # until NULL
            result.append(ptr[i].decode())  # one string
            i += 1  # next
        return result  # all strings

    def run(self, netlist: str) -> SimResult:  # simulate a netlist with the analyses it contains
        if self._exited:  # library asked to quit earlier
            raise SimulationError("ngspice stopped; restarting the engine is needed.")  # caller restarts the host
        start = time.perf_counter()  # timer
        self.lib.ngSpice_Command(b"destroy all")  # drop old results
        self.lib.ngSpice_Command(b"remcirc")  # drop the old circuit
        self._out.clear()  # fresh log (without the clean-up messages)
        lines = [l for l in netlist.split("\n") if l.strip()] or ["* empty"]  # non-empty lines
        arr = (ctypes.c_char_p * (len(lines) + 1))(*[l.encode() for l in lines], None)  # char* array ending in NULL
        status = self.lib.ngSpice_Circ(arr)  # load the circuit
        log = "".join(l + "\n" for l in self._out)  # engine output so far
        if status != 0 or re.search(r"stderr Error|Error on line|circuit not parsed|not a valid .* ignored!", log, re.IGNORECASE):  # rejected (an ignored line silently changes the circuit)
            raise SimulationError("ngspice could not read the circuit. See the Console for the line it rejected.", log)  # honest error
        self.lib.ngSpice_Command(b"run")  # run every analysis (in this thread)
        log = "".join(l + "\n" for l in self._out)  # full output
        plots = []  # results
        for pname in reversed(self._strings(self.lib.ngSpice_AllPlots())):  # oldest first
            if pname == "const":  # built-in constants
                continue  # not a result
            plots.append(self._read_plot(pname))  # read it
        if not plots:  # nothing ran
            raise SimulationError("ngspice produced no results. Check the analyses and the Console.", log)  # honest error
        if re.search(r"stderr Error|singular matrix|timestep too small", log, re.IGNORECASE):  # failed during the run
            raise SimulationError("ngspice stopped with an error during the run (for example a floating node or timestep too small).", log)  # honest error
        return SimResult(plots, self.version, "ngspice-shared", log=log, netlist=netlist, elapsed=time.perf_counter() - start)  # done

    def _read_plot(self, pname: str) -> Plot:  # read one plot's vectors
        kind = plot_kind(pname)  # tran, ac, ...
        vecs: dict[str, list] = {}  # canonical vectors
        scale = None  # x-axis name
        for vname in self._strings(self.lib.ngSpice_AllVecs(pname.encode())):  # each vector in the plot
            info = self.lib.ngGet_Vec_Info(f"{pname}.{vname}".encode())  # its data
            if not info:  # vanished
                continue  # skip
            v = info.contents  # dereference
            n = v.v_length  # point count
            if v.v_realdata:  # real data
                vals = [v.v_realdata[i] for i in range(n)]  # copy out
            elif v.v_compdata:  # complex data (re, im pairs)
                vals = [complex(v.v_compdata[2 * i], v.v_compdata[2 * i + 1]) for i in range(n)]  # copy out
            else:  # no data
                continue  # skip
            vtype = _SV_TYPES.get(v.v_type, "")  # voltage, current, time, ...
            cname = canonical_name(vname, vtype)  # one naming style
            if cname in _SCALE_NAMES or cname.endswith("-sweep"):  # x-axis vector
                scale = cname  # remember
                vals = [x.real if isinstance(x, complex) else x for x in vals]  # x is real
            vecs[cname] = vals  # store
        if kind in ("op", "tf", "sens", "pz"):  # single-point results have no x-axis
            scale = None  # no scale
        return Plot(pname, kind, scale, vecs)  # one plot


# ----------------------------------------------------------------------------- engine host client (ngspice in a child process)


class SpiceHostClient:  # talks JSON-RPC to "python -m axiom.engines.spice_host" so an ngspice crash cannot close the app
    """Starts the spice engine host on first use and restarts it if it dies."""  # class purpose

    def __init__(self, library: str | None = None, memory_limit_gb: float = 16.0) -> None:  # remember settings
        self.library = library  # ngspice library path, or None to search
        self.memory_limit_gb = memory_limit_gb  # child memory cap (Linux RLIMIT_AS; Windows uses the app's Job Object)
        self.proc: subprocess.Popen | None = None  # child process
        self._next_id = 0  # JSON-RPC id counter
        self._lock = threading.Lock()  # one request at a time

    def _start(self) -> None:  # launch the host process
        env = dict(os.environ)  # child environment
        src = str(Path(__file__).resolve().parents[2])  # the folder that holds the axiom package
        env["PYTHONPATH"] = src + os.pathsep + env.get("PYTHONPATH", "")  # make axiom importable
        if self.library:  # explicit library
            env["AXIOM_NGSPICE_LIB"] = self.library  # pass it on
        limit = int(self.memory_limit_gb * 1024 ** 3)  # bytes

        def cap() -> None:  # runs in the child before Python starts (POSIX only)
            import resource  # POSIX resource limits
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))  # cap address space

        self.proc = subprocess.Popen([sys.executable, "-m", "axiom.engines.spice_host"], stdin=subprocess.PIPE,  # start the host
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, text=True, bufsize=1,  # line-based text pipes
                                     preexec_fn=cap if os.name == "posix" else None,  # memory cap on Linux
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no console window on Windows

    def call(self, method: str, params: dict | None = None, timeout: float = 600.0) -> dict:  # one JSON-RPC request
        with self._lock:  # one at a time
            for attempt in (1, 2):  # restart once if the host died
                if self.proc is None or self.proc.poll() is not None:  # not running
                    self._start()  # (re)start it
                self._next_id += 1  # new id
                msg = {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params or {}}  # request
                try:  # the pipe can break if the host crashed
                    self.proc.stdin.write(json.dumps(msg) + "\n")  # send
                    self.proc.stdin.flush()  # push it out
                    line = self.proc.stdout.readline()  # wait for the answer
                except (BrokenPipeError, OSError):  # host is gone
                    line = ""  # treat as crash
                if line:  # got an answer
                    reply = json.loads(line)  # decode
                    if "error" in reply:  # engine error
                        err = reply["error"]  # details
                        raise SimulationError(err.get("message", "engine error"), err.get("data", {}).get("log", ""))  # pass it on
                    return reply["result"]  # success
                self.close()  # host crashed: clean up
                if attempt == 2:  # crashed twice
                    raise SimulationError("The ngspice engine crashed twice on this circuit. The app is fine; check the circuit.")  # honest error
        raise SimulationError("unreachable")  # keeps type checkers happy

    def run(self, netlist: str, workdir: Path) -> SimResult:  # simulate through the host
        out = workdir / f"result-{int(time.time() * 1000)}.json"  # large data goes through a file
        self.call("run", {"netlist": netlist, "out": str(out)})  # run it
        result = SimResult.from_dict(json.loads(out.read_text(encoding="utf-8")))  # read the file
        out.unlink(missing_ok=True)  # tidy up
        result.backend = "ngspice-host"  # say how it ran
        return result  # done

    def version(self) -> str:  # engine version text
        return self.call("version")["version"]  # ask the host

    def close(self) -> None:  # stop the host
        if self.proc is not None:  # running
            try:  # it may already be gone
                self.proc.kill()  # stop it
                self.proc.wait(timeout=5)  # reap it
            except Exception:  # already dead
                pass  # nothing to do
        self.proc = None  # forget it


# ----------------------------------------------------------------------------- command-line engines (ngspice batch, Xyce)


def find_xyce() -> str | None:  # Xyce program path or None
    for hit in bundled_root().glob("xyce*/bin/Xyce*"):  # bundled copy first
        if hit.is_file():  # real file
            return str(hit)  # use it
    found = shutil.which("Xyce") or shutil.which("xyce")  # PATH
    if found:  # on PATH
        return found  # use it
    if sys.platform == "win32":  # usual install folder
        hits = sorted(glob.glob(r"C:\Program Files\Xyce*\bin\Xyce.exe"), reverse=True)  # newest first
        if hits:  # found
            return hits[0]  # use it
    return None  # not installed


def _run_cli(cmd: list[str], netlist: str, workdir: Path, engine: str, backend: str, timeout: float) -> SimResult:  # shared batch runner
    workdir.mkdir(parents=True, exist_ok=True)  # make the folder
    tmp = Path(tempfile.mkdtemp(prefix="spice-", dir=workdir))  # private scratch folder
    cir = tmp / "circuit.cir"  # netlist file
    raw = tmp / "circuit.raw"  # result file
    cir.write_text(netlist, encoding="utf-8")  # write the netlist
    start = time.perf_counter()  # timer
    full = [c.replace("{raw}", str(raw)).replace("{cir}", str(cir)) for c in cmd]  # fill in file names
    try:  # the engine may hang
        proc = subprocess.run(full, capture_output=True, text=True, timeout=timeout, cwd=tmp,  # run the engine
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no console window on Windows
    except subprocess.TimeoutExpired as exc:  # too slow
        raise SimulationError(f"{engine} did not finish within {timeout:g} s.", str(exc.stdout or "")) from exc  # honest error
    log = (proc.stdout or "") + (proc.stderr or "")  # engine output
    if not raw.exists() or raw.stat().st_size == 0:  # no results written
        lines = [l.strip() for l in log.splitlines()]  # engine output lines
        hit = next((i for i, l in enumerate(lines) if "error" in l.lower()), None)  # first line that mentions an error
        reason = (" " + " ".join(x for x in lines[hit:hit + 2] if x)) if hit is not None else ""  # that line plus the next (Xyce puts the reason there)
        raise SimulationError(f"{engine} produced no results (exit code {proc.returncode}).{reason} See the Console.", log)  # honest error
    if re.search(r"not a valid .* ignored!|Error on line", log, re.IGNORECASE):  # engine skipped a circuit line
        raise SimulationError(f"{engine} rejected a circuit line. See the Console for the line.", log)  # honest error
    plots = parse_raw(raw.read_bytes())  # read the raw file
    shutil.rmtree(tmp, ignore_errors=True)  # tidy up
    if not plots:  # empty
        raise SimulationError(f"{engine} wrote an empty result file.", log)  # honest error
    return SimResult(plots, engine, backend, log=log, netlist=netlist, elapsed=time.perf_counter() - start)  # done


def _cli_version(exe: str, flag: str, pattern: str, fallback: str) -> str:  # read a program's version
    try:  # the program may not support the flag
        out = subprocess.run([exe, flag], capture_output=True, text=True, timeout=20).stdout  # run it
    except Exception:  # failed
        return fallback  # plain name
    m = re.search(pattern, out)  # find the number
    return f"{fallback} {m.group(1)}" if m else fallback  # tidy text


XYCE_LIMITS = "Xyce saves node voltages and source currents only; use ngspice for I() probes on other parts. "  # honest note shown with Xyce results


def xyce_netlists(text: str) -> list[str]:  # Xyce runs one analysis per netlist and has no SW model: one translated netlist per analysis
    net = Netlist(text)  # parse
    body = []  # netlist lines without analyses
    for line in net.lines:  # each line
        m = re.match(r"\s*\.model\s+(\S+)\s+sw\s*\((.*)\)\s*$", line, re.IGNORECASE)  # ngspice voltage switch model
        if m:  # translate to Xyce's VSWITCH
            params = dict((k.lower(), v) for k, v in re.findall(r"(\w+)\s*=\s*([^\s,)]+)", m.group(2)))  # name=value pairs
            vt = parse_value(params.get("vt", "0"))  # threshold
            vh = abs(parse_value(params.get("vh", "0"))) or 0.01  # hysteresis; Xyce needs VON > VOFF, so a small band when none is given
            line = f".model {m.group(1)} VSWITCH(RON={params.get('ron', '1')} ROFF={params.get('roff', '1e12')} VON={vt + vh:g} VOFF={vt - vh:g})"  # same switch in Xyce words
        if line.strip().lower().startswith(_ANALYSIS_DIRECTIVES):  # analysis lines are added back one at a time
            continue  # skip here
        if line.strip().lower().startswith(".options savecurrents"):  # ngspice-only option
            continue  # skip
        body.append(line)  # keep
    analyses = net.analyses()  # every analysis asked for
    out = []  # one netlist per analysis
    for a in analyses:  # each analysis
        lines = list(body)  # copy
        end = [i for i, l in enumerate(lines) if l.strip().lower() == ".end"]  # position of .end
        lines.insert(end[0] if end else len(lines), a)  # this analysis only
        out.append("\n".join(lines))  # one netlist
    return out  # list


def run_xyce(exe: str, text: str, workdir: Path, timeout: float) -> SimResult:  # every analysis in turn, results merged into one SimResult
    version = _cli_version(exe, "-v", r"Xyce\s+(?:Release\s+)?(\d+\.\d+(?:\.\d+)?|DEVELOPMENT)", "Xyce")  # label such as "Xyce 7.10"
    plots, logs, elapsed = [], [], 0.0  # merged results
    for net in xyce_netlists(text):  # each analysis
        kind = Netlist(net).analyses()[0].split()[0].lower().lstrip(".")  # op, dc, ac, tran, noise
        res = _run_cli([exe, "-r", "{raw}", "{cir}"], net, workdir, version, "xyce", timeout)  # run it
        for p in res.plots:  # each plot
            if kind == "op" and p.kind == "dc":  # Xyce writes an operating point as a one-point DC plot
                p.kind, p.scale = "op", None  # relabel (checked against real Xyce)
        plots += res.plots  # keep
        logs.append(res.log)  # keep
        elapsed += res.elapsed  # add up
    result = SimResult(plots, version, "xyce", log="\n".join(logs), netlist=text, elapsed=elapsed)  # merged
    result.limits = XYCE_LIMITS + result.limits  # honest note
    return result  # done


# ----------------------------------------------------------------------------- engine facade


BACKENDS = ("auto", "ngspice-host", "ngspice-shared", "ngspice-cli", "xyce")  # choices shown in the UI


class SpiceEngine:  # the one object workspaces use to simulate
    """Chooses a backend, adds ngspice options, and runs single, stepped and Monte Carlo simulations."""  # class purpose

    def __init__(self, backend: str = "auto", workdir: Path | None = None, timeout: float = 600.0) -> None:  # set up
        self.backend = backend  # requested backend
        self.workdir = Path(workdir or tempfile.gettempdir()) / "axiom-spice"  # scratch folder
        self.timeout = timeout  # seconds per batch run
        self._host: SpiceHostClient | None = None  # engine host (lazy)
        self._shared: NgspiceShared | None = None  # in-process library (lazy, tests and host only)

    @staticmethod  # no instance needed
    def available_backends() -> list[str]:  # which engines are installed here
        found = []  # result
        if find_ngspice_library():  # shared library present
            found += ["ngspice-host", "ngspice-shared"]  # both library modes
        if find_engine("ngspice"):  # ngspice program present
            found.append("ngspice-cli")  # batch mode
        if find_xyce():  # Xyce present
            found.append("xyce")  # Xyce
        return found  # list

    def resolve_backend(self) -> str:  # turn "auto" into a real backend
        if self.backend != "auto":  # explicit choice
            return self.backend  # use it
        found = self.available_backends()  # what is installed
        if not found:  # nothing at all
            raise SimulationError("No SPICE engine found. Axiom Studio's installer bundles ngspice; in a source build install ngspice.")  # honest error
        return found[0]  # host first (safest), then batch, then Xyce

    def simulate(self, netlist: str, analyses: list[Analysis] | None = None, extra: list[str] | None = None,  # one run
                 save_currents: bool = True) -> SimResult:  # device currents on by default (for I() probes)
        backend = self.resolve_backend()  # which engine
        lines = list(extra or [])  # extra netlist lines
        if save_currents and backend != "xyce":  # ngspice: keep every device current
            lines.append(".options savecurrents")  # ngspice option
        text = build_netlist(netlist, analyses, lines)  # final netlist
        if not Netlist(text).analyses():  # nothing to run
            raise SimulationError("The netlist has no analysis. Add one (for example .tran or .ac) or pick one in the Analyses panel.")  # honest error
        self.workdir.mkdir(parents=True, exist_ok=True)  # scratch folder
        if backend == "ngspice-host":  # child process (default in the app)
            if self._host is None:  # first use
                self._host = SpiceHostClient()  # create the client
            result = self._host.run(text, self.workdir)  # run
        elif backend == "ngspice-shared":  # in this process
            if self._shared is None:  # first use
                self._shared = NgspiceShared()  # load the library
            result = self._shared.run(text)  # run
        elif backend == "ngspice-cli":  # batch program
            exe = find_engine("ngspice")  # program path
            if not exe:  # missing
                raise SimulationError("ngspice program not found.")  # honest error
            result = _run_cli([exe, "-b", "-r", "{raw}", "{cir}"], text, self.workdir,  # run it
                              _cli_version(exe, "-v", r"ngspice-?\s*(\d+)", "ngspice"), "ngspice-cli", self.timeout)  # version and backend
        elif backend == "xyce":  # Sandia Xyce
            exe = find_xyce()  # program path
            if not exe:  # missing
                raise SimulationError("Xyce not found. Install Xyce or choose ngspice.")  # honest error
            result = run_xyce(exe, text, self.workdir, self.timeout)  # one Xyce run per analysis, results merged
        else:  # unknown name
            raise SimulationError(f"Unknown backend {backend!r}. Choose one of {', '.join(BACKENDS)}.")  # honest error
        result.netlist = text  # exactly what ran
        if not any(el.kind in "DQJMX" for el in Netlist(text).elements()):  # only ideal passives and sources
            result.limits = "Ideal components (no parasitics, ESR or tolerances). " + result.limits  # say so
        return result  # done

    def step(self, netlist: str, target: str, values: list[str], analyses: list[Analysis] | None = None) -> list[SimResult]:  # like LTspice .step
        results = []  # one per value
        for value in values:  # each step value
            net = Netlist(netlist)  # fresh copy
            if net.element(target):  # target is an element (R1)
                net.replace_value(target, value)  # change its value
            else:  # target is a parameter
                net.set_param(target, value)  # change .param
            res = self.simulate(net.text(), analyses)  # run
            res.params = {target: value}  # remember the value
            results.append(res)  # keep
        return results  # all steps

    def monte_carlo(self, netlist: str, runs: int, tolerances: dict[str, float], analyses: list[Analysis] | None = None,  # tolerance study
                    seed: int | None = None, distribution: str = "gauss") -> list[SimResult]:  # gauss (3 sigma = tol) or uniform
        rng = random.Random(seed)  # repeatable if a seed is given
        base = Netlist(netlist)  # parsed once
        results = []  # one per run
        for _ in range(runs):  # each run
            net = base.copy()  # fresh copy
            used = {}  # values used in this run
            for el in base.elements():  # each element
                tol = tolerances.get(el.name.upper(), tolerances.get(el.kind))  # per-part tolerance, else per-type
                if not tol:  # no tolerance for this part
                    continue  # keep nominal
                try:  # value may be a model name or expression
                    nominal = parse_value(el.value.split()[0])  # nominal value
                except (ValueError, IndexError):  # not a plain number
                    continue  # leave it
                if distribution == "uniform":  # flat between the limits
                    factor = 1 + rng.uniform(-tol, tol)  # random factor
                else:  # gaussian with 3 sigma at the tolerance, clipped to it
                    factor = 1 + max(-tol, min(tol, rng.gauss(0, tol / 3)))  # random factor
                val = nominal * factor  # varied value
                net.replace_value(el.name, f"{val:.6g}")  # put it in
                used[el.name] = val  # remember
            res = self.simulate(net.text(), analyses)  # run
            res.params = used  # values used
            res.limits = f"Monte Carlo ({distribution}); tolerances only, no temperature or ageing. " + res.limits  # say what varied
            results.append(res)  # keep
        return results  # all runs

    def close(self) -> None:  # stop the engine host
        if self._host:  # running
            self._host.close()  # stop it
            self._host = None  # forget it


# ----------------------------------------------------------------------------- probe expressions (LTspice-style)


class Wave:  # a list of samples that supports arithmetic, used by probe expressions
    """Element-wise maths on simulation vectors."""  # class purpose

    def __init__(self, values: list) -> None:  # wrap a list
        self.v = list(values)  # samples

    def _op(self, other: object, fn) -> "Wave":  # apply a binary operator
        if isinstance(other, Wave):  # wave with wave
            return Wave([fn(a, b) for a, b in zip(self.v, other.v)])  # pairwise
        return Wave([fn(a, other) for a in self.v])  # wave with number

    def _rop(self, other: object, fn) -> "Wave":  # reversed operator (number op wave)
        return Wave([fn(other, a) for a in self.v])  # each sample

    def __add__(self, o): return self._op(o, lambda a, b: a + b)  # a + b
    def __radd__(self, o): return self._rop(o, lambda a, b: a + b)  # n + wave
    def __sub__(self, o): return self._op(o, lambda a, b: a - b)  # a - b
    def __rsub__(self, o): return self._rop(o, lambda a, b: a - b)  # n - wave
    def __mul__(self, o): return self._op(o, lambda a, b: a * b)  # a * b
    def __rmul__(self, o): return self._rop(o, lambda a, b: a * b)  # n * wave
    def __truediv__(self, o): return self._op(o, lambda a, b: a / b if b != 0 else float("nan"))  # a / b (nan on /0)
    def __rtruediv__(self, o): return self._rop(o, lambda a, b: a / b if b != 0 else float("nan"))  # n / wave
    def __pow__(self, o): return self._op(o, lambda a, b: a ** b)  # a ** b
    def __neg__(self): return Wave([-a for a in self.v])  # -wave


def _db(x: complex | float) -> float:  # magnitude in decibels
    m = abs(x)  # magnitude
    return 20 * math.log10(m) if m > 0 else -400.0  # floor instead of -inf


_FUNCS = {  # functions allowed in probe expressions
    "abs": abs, "mag": abs, "db": _db, "ph": lambda x: math.degrees(cmath.phase(x)) if isinstance(x, complex) else (0.0 if x >= 0 else 180.0),  # magnitude, dB, phase
    "re": lambda x: x.real if isinstance(x, complex) else x, "im": lambda x: x.imag if isinstance(x, complex) else 0.0,  # parts
    "sqrt": lambda x: cmath.sqrt(x) if isinstance(x, complex) or x < 0 else math.sqrt(x), "exp": cmath.exp,  # roots and exp
    "log10": lambda x: math.log10(abs(x)) if abs(x) > 0 else float("nan"), "ln": lambda x: math.log(abs(x)) if abs(x) > 0 else float("nan"),  # logs
}  # end of function table


def evaluate(plot: Plot, expr: str) -> list:  # "V(out)/V(in)", "I(R1)*V(a,b)", "db(V(out))"
    quoted = re.sub(r"\b([vViI])\(([^()]*)\)", lambda m: m.group(1) + "(" + ",".join(repr(a.strip()) for a in m.group(2).split(",")) + ")", expr.strip())  # V(in) -> V('in'): node names may be Python keywords or numbers
    tree = ast.parse(quoted, mode="eval")  # parse safely (no exec)

    def ev(node: ast.AST):  # evaluate one node
        if isinstance(node, ast.Expression):  # top level
            return ev(node.body)  # its body
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):  # number
            return node.value  # plain value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):  # -x or +x
            val = ev(node.operand)  # operand
            return -val if isinstance(node.op, ast.USub) else val  # apply sign
        if isinstance(node, ast.BinOp):  # a op b
            a, b = ev(node.left), ev(node.right)  # operands
            ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Div: lambda: a / b, ast.Pow: lambda: a ** b}  # allowed operators
            if type(node.op) not in ops:  # anything else
                raise ValueError("Only + - * / ** are allowed")  # refuse
            return ops[type(node.op)]()  # apply
        if isinstance(node, ast.Name):  # bare name: x-axis or a vector
            name = node.id.lower()  # lower case
            if name in ("time", "frequency", "freq"):  # x-axis
                return Wave(plot.x)  # scale values
            return Wave(plot.get(name))  # any vector by name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):  # function call
            fname = node.func.id.lower()  # function name
            args = node.args  # arguments
            if fname in ("v", "i"):  # probe
                names = [a.id if isinstance(a, ast.Name) else str(a.value) for a in args]  # node or element names
                if fname == "v":  # voltage
                    return Wave(plot.voltage(names[0], names[1] if len(names) > 1 else None))  # V(a) or V(a,b)
                return Wave(plot.current(names[0]))  # I(x)
            if fname in _FUNCS:  # maths function
                val = ev(args[0])  # argument
                f = _FUNCS[fname]  # function
                return Wave([f(x) for x in val.v]) if isinstance(val, Wave) else f(val)  # apply element-wise
            raise ValueError(f"Unknown function {fname}()")  # refuse
        raise ValueError("Unsupported expression")  # refuse anything else

    result = ev(tree)  # evaluate
    if isinstance(result, Wave):  # a vector
        return result.v  # its samples
    return [result] * len(plot.x)  # a constant stretched over the x-axis


def probe_for_click(kind: str, name: str, ref: str | None = None) -> str:  # LTspice-style: click a net -> V(net), a part -> I(part)
    if kind == "net":  # wire or node
        return f"V({name},{ref})" if ref else f"V({name})"  # voltage probe (differential when a reference is given)
    return f"I({name})"  # current probe on a component


# ----------------------------------------------------------------------------- measurements (scope and .meas style)


def _real(y: list) -> list[float]:  # real part of each sample
    return [v.real if isinstance(v, complex) else float(v) for v in y]  # floats


def _crossings(x: list[float], y: list[float], level: float, rising: bool | None = None) -> list[float]:  # interpolated crossing times
    out = []  # crossing x values
    for i in range(1, len(y)):  # each segment
        a, b = y[i - 1] - level, y[i] - level  # offsets from the level
        if a == b:  # flat segment
            continue  # no crossing
        up = a < 0 <= b  # rising crossing
        down = a >= 0 > b  # falling crossing
        if (up and rising is not False) or (down and rising is not True):  # wanted direction
            out.append(x[i - 1] + (x[i] - x[i - 1]) * (-a) / (b - a))  # linear interpolation
    return out  # all crossings


def _integral(x: list[float], y: list[float]) -> float:  # trapezoidal area (handles uneven SPICE time steps)
    return sum((x[i] - x[i - 1]) * (y[i] + y[i - 1]) / 2 for i in range(1, len(x)))  # sum of trapezoids


def measure(x: list[float], y: list, what: str) -> float:  # one measurement on a waveform
    y = _real(y)  # real samples
    if not y:  # empty
        return float("nan")  # nothing to measure
    span = x[-1] - x[0] if len(x) > 1 else 0.0  # x range
    if what == "min":  # minimum
        return min(y)  # lowest sample
    if what == "max":  # maximum
        return max(y)  # highest sample
    if what in ("pp", "vpp"):  # peak to peak
        return max(y) - min(y)  # range
    if what in ("avg", "mean"):  # time-weighted average
        return _integral(x, y) / span if span else y[0]  # area / time
    if what == "rms":  # time-weighted RMS
        return math.sqrt(_integral(x, [v * v for v in y]) / span) if span else abs(y[0])  # sqrt(mean of squares)
    mid = (max(y) + min(y)) / 2  # 50 % level
    rises = _crossings(x, y, mid, rising=True)  # rising mid crossings
    if what == "period":  # average period
        return (rises[-1] - rises[0]) / (len(rises) - 1) if len(rises) > 1 else float("nan")  # mean spacing
    if what in ("freq", "frequency"):  # frequency
        p = measure(x, y, "period")  # period
        return 1.0 / p if p and math.isfinite(p) else float("nan")  # inverse
    if what == "duty":  # duty cycle in percent
        falls = _crossings(x, y, mid, rising=False)  # falling crossings
        if len(rises) < 2 or not falls:  # need a full cycle
            return float("nan")  # unknown
        r0 = rises[0]  # first rising edge
        f0 = next((f for f in falls if f > r0), None)  # next falling edge
        if f0 is None:  # no falling edge after it
            return float("nan")  # unknown
        return 100.0 * (f0 - r0) / (rises[1] - rises[0])  # high time / period
    lo, hi = min(y), max(y)  # extremes
    if what in ("rise", "fall"):  # 10-90 % edge time
        l10, l90 = lo + 0.1 * (hi - lo), lo + 0.9 * (hi - lo)  # levels
        if what == "rise":  # rising edge
            a = _crossings(x, y, l10, True)  # 10 % crossings
            for t0 in a:  # first one that reaches 90 %
                b = [t for t in _crossings(x, y, l90, True) if t >= t0]  # 90 % after it
                if b:  # found
                    return b[0] - t0  # rise time
        else:  # falling edge
            a = _crossings(x, y, l90, False)  # 90 % crossings going down
            for t0 in a:  # first one that reaches 10 %
                b = [t for t in _crossings(x, y, l10, False) if t >= t0]  # 10 % after it
                if b:  # found
                    return b[0] - t0  # fall time
        return float("nan")  # no edge
    if what == "overshoot":  # percent above the final value
        final = y[-1]  # settled value
        start = y[0]  # starting value
        step = final - start  # step size
        return 100.0 * (max(y) - final) / abs(step) if step else float("nan")  # overshoot percent
    raise ValueError(f"Unknown measurement {what!r}")  # refuse


MEASUREMENTS = ("min", "max", "pp", "avg", "rms", "freq", "period", "duty", "rise", "fall", "overshoot")  # list for the UI


def value_at(x: list[float], y: list, at: float):  # interpolated value at a cursor position
    if not x:  # empty
        return float("nan")  # nothing
    if at <= x[0]:  # before the start
        return y[0]  # first value
    for i in range(1, len(x)):  # find the segment
        if x[i] >= at:  # cursor inside it
            f = (at - x[i - 1]) / (x[i] - x[i - 1]) if x[i] != x[i - 1] else 0.0  # fraction along
            return y[i - 1] + (y[i] - y[i - 1]) * f  # linear interpolation
    return y[-1]  # after the end


def resample(x: list[float], y: list, n: int, x0: float | None = None, x1: float | None = None) -> tuple[list[float], list]:  # uniform steps
    a = x[0] if x0 is None else x0  # start
    b = x[-1] if x1 is None else x1  # end
    if n < 2 or b <= a:  # nothing to do
        return [a], [value_at(x, y, a)]  # one point
    xs = [a + (b - a) * i / (n - 1) for i in range(n)]  # even grid
    ys, j = [], 1  # output and search index
    for t in xs:  # each grid point
        while j < len(x) - 1 and x[j] < t:  # move to the right segment
            j += 1  # next segment
        x_lo, x_hi = x[j - 1], x[j] if len(x) > 1 else x[0]  # segment ends
        f = (t - x_lo) / (x_hi - x_lo) if x_hi != x_lo else 0.0  # fraction along
        f = min(max(f, 0.0), 1.0)  # stay inside
        ys.append(y[j - 1] + (y[j] - y[j - 1]) * f if len(y) > 1 else y[0])  # interpolate
    return xs, ys  # uniform samples


def fft(values: list[complex]) -> list[complex]:  # radix-2 FFT (length must be a power of two)
    n = len(values)  # length
    if n <= 1:  # base case
        return list(values)  # nothing to split
    even = fft(values[0::2])  # even samples
    odd = fft(values[1::2])  # odd samples
    tw = [cmath.exp(-2j * math.pi * k / n) * odd[k] for k in range(n // 2)]  # twiddled odd half
    return [even[k] + tw[k] for k in range(n // 2)] + [even[k] - tw[k] for k in range(n // 2)]  # butterflies


def spectrum(t: list[float], y: list, n: int = 4096, window: str = "hann") -> tuple[list[float], list[float]]:  # scope FFT: freq and dBV
    n = 1 << max(1, (n - 1).bit_length())  # round up to a power of two
    xs, ys = resample(t, _real(y), n)  # even time steps
    dt = xs[1] - xs[0] if len(xs) > 1 else 1.0  # sample spacing
    w = [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)] if window == "hann" else [1.0] * n  # window
    gain = sum(w) / n  # window amplitude correction
    spec = fft([complex(a * b) for a, b in zip(ys, w)])  # transform
    freqs = [k / (n * dt) for k in range(n // 2)]  # frequency of each bin
    mags = [_db(2 * abs(spec[k]) / (n * gain) / math.sqrt(2)) if k else _db(abs(spec[0]) / (n * gain)) for k in range(n // 2)]  # dBV (RMS)
    return freqs, mags  # one-sided spectrum


# ----------------------------------------------------------------------------- filter analysis


@dataclass  # plain record
class FilterReport:  # what an AC sweep says about a filter
    kind: str  # low-pass, high-pass, band-pass, band-stop, flat
    peak_gain_db: float  # highest gain
    peak_freq: float  # where it peaks
    cutoffs: list[float]  # -3 dB frequencies
    bandwidth: float | None  # band-pass/stop width
    center: float | None  # band centre (geometric)
    q: float | None  # quality factor (band-pass)
    rolloff_db_per_decade: float | None  # slope far from the passband
    order_estimate: int | None  # slope / 20 dB per decade
    phase_at_cutoff_deg: float | None  # phase at the first cutoff
    limits: str = "From a small-signal AC sweep: linear, no clipping or slew limits; resolution limited by sweep points."  # honesty

    def lines(self) -> list[str]:  # readable summary
        out = [f"Type: {self.kind}", f"Peak gain: {self.peak_gain_db:.2f} dB at {format_value(self.peak_freq, 'Hz')}"]  # basics
        if self.cutoffs:  # cutoffs found
            out.append("-3 dB: " + ", ".join(format_value(f, "Hz") for f in self.cutoffs))  # cutoff list
        if self.center:  # band filter
            out.append(f"Centre: {format_value(self.center, 'Hz')}, bandwidth {format_value(self.bandwidth or 0, 'Hz')}")  # band
        if self.q:  # quality factor
            out.append(f"Q: {self.q:.3g}")  # Q
        if self.rolloff_db_per_decade is not None:  # slope
            out.append(f"Roll-off: {self.rolloff_db_per_decade:.1f} dB/decade (about order {self.order_estimate})")  # slope
        if self.phase_at_cutoff_deg is not None:  # phase
            out.append(f"Phase at cutoff: {self.phase_at_cutoff_deg:.1f}°")  # phase
        out.append("Limits: " + self.limits)  # honesty
        return out  # lines


def analyse_filter(freq: list[float], response: list, reference: list | None = None) -> FilterReport:  # classify an AC response
    h = [o / r if reference and r != 0 else o for o, r in zip(response, reference or response)] if reference else list(response)  # Vout/Vin
    g = [_db(v) for v in h]  # gain in dB
    ph = [math.degrees(cmath.phase(v)) if isinstance(v, complex) else 0.0 for v in h]  # phase in degrees
    ipk = max(range(len(g)), key=lambda i: g[i])  # index of the peak
    peak = g[ipk]  # peak gain
    level = peak - 3.0103  # half-power level
    logf = [math.log10(f) for f in freq]  # log frequency for interpolation
    cuts = [10 ** c for c in _crossings(logf, g, level)]  # every -3 dB crossing
    lo_end, hi_end = g[0], g[-1]  # gain at the sweep ends
    near = lambda v: v >= level  # inside the passband
    if near(lo_end) and near(hi_end):  # passes at both ends
        dips = [10 ** c for c in _crossings(logf, g, level)]  # dips in the middle
        kind = "band-stop" if dips else "flat"  # notch or all-pass/flat
    elif near(lo_end):  # passes low, blocks high
        kind = "low-pass"  # classic low-pass
    elif near(hi_end):  # blocks low, passes high
        kind = "high-pass"  # classic high-pass
    else:  # peak in the middle
        kind = "band-pass"  # band-pass
    bw = center = q = None  # band values
    if kind in ("band-pass", "band-stop") and len(cuts) >= 2:  # two edges found
        bw = cuts[-1] - cuts[0]  # width
        center = math.sqrt(cuts[0] * cuts[-1])  # geometric centre
        q = center / bw if bw else None  # quality factor
    slope = order = None  # roll-off
    if kind in ("low-pass", "band-pass") and len(freq) > 3:  # slope above the passband
        i0 = max((i for i in range(len(freq)) if freq[i] <= freq[-1] / 10), default=0)  # last point one decade below the top
        if freq[i0] < freq[-1] and i0 > ipk:  # a full decade of stopband
            slope = (g[-1] - g[i0]) / math.log10(freq[-1] / freq[i0])  # dB per decade
    elif kind == "high-pass" and len(freq) > 3:  # slope below the passband
        i1 = min(range(len(freq)), key=lambda i: abs(math.log10(freq[i] / (freq[0] * 10))))  # one decade above the bottom
        if i1 < ipk:  # stopband below the peak
            slope = (g[i1] - g[0]) / math.log10(freq[i1] / freq[0])  # dB per decade
    if slope is not None:  # have a slope
        order = max(1, round(abs(slope) / 20))  # 20 dB/decade per order
    phase = None  # phase at the first cutoff
    if cuts:  # a cutoff exists
        phase = value_at(freq, ph, cuts[0])  # interpolate phase
    return FilterReport(kind, peak, freq[ipk], cuts, bw, center, q, slope, order, phase)  # report
