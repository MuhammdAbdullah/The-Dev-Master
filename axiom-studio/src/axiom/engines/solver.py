"""Shared helpers for heavy solvers: honest result labels, memory estimates and a capped subprocess runner."""  # module purpose

from __future__ import annotations  # allow modern type hints

import os  # environment for child processes
import subprocess  # run solver programs
import sys  # platform checks
import time  # run timing
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths
from typing import Callable  # callback type

DISCLAIMER = ("Engineering estimate only. This is not a safety, design-code or compliance certification; "  # fixed line, part 1
              "check critical results by test or with a qualified engineer.")  # fixed line, part 2

MAX_FEM_UNKNOWNS = 1_500_000  # direct-solver limit inside the 16 GB budget (estimate, see requirements)
MAX_THERMAL_UNKNOWNS = 2_000_000  # Elmer limit inside the budget (estimate)
MAX_CFD_CELLS = 3_000_000  # CFD cell limit inside the budget (estimate)
MAX_EMS_CELLS = 60_000_000  # FDTD cell limit inside the budget (estimate)


@dataclass  # plain record
class StudyResult:  # what any solver run hands back to a workspace
    ok: bool  # True when the solver finished and results were read
    engine: str  # engine that computed it, for example "CalculiX 2.21"
    fidelity: str  # High, Medium or Low
    limits: list[str] = field(default_factory=list)  # what the result does not model
    values: dict[str, float] = field(default_factory=dict)  # headline numbers, for example {"max_von_mises_mpa": 120.0}
    units: dict[str, str] = field(default_factory=dict)  # unit per value name
    field_data: dict[str, dict[int, float]] = field(default_factory=dict)  # per-node values for plots (node id -> value)
    points: dict[int, tuple[float, float, float]] = field(default_factory=dict)  # node positions (mm) for the plots
    grid: tuple[int, int] = (0, 0)  # (columns, rows) when field values sit on a structured grid instead of nodes
    history: dict[str, list[float]] = field(default_factory=dict)  # residuals or time curves
    log: str = ""  # solver output (shortened)
    files: list[str] = field(default_factory=list)  # result files on disk
    message: str = ""  # plain one-line outcome
    disclaimer: str = DISCLAIMER  # always carried with the result

    def summary(self) -> str:  # one line for the Run record and the console
        if not self.ok:  # failed run
            return f"Failed: {self.message}"  # say why
        parts = [f"{k} = {v:.4g} {self.units.get(k, '')}".strip() for k, v in self.values.items()]  # each value with unit
        return "; ".join(parts)  # joined


@dataclass  # plain record
class MemoryEstimate:  # predicted memory use before a run
    gigabytes: float  # estimated peak memory
    allowed: bool  # False when it is over the solver budget
    note: str  # plain explanation


def estimate_fem_memory(unknowns: int, budget_gb: float = 10.0) -> MemoryEstimate:  # sparse direct solver rule of thumb
    gb = 0.3 + unknowns * 4.0e-6  # about 4 kB per unknown for a 3D direct solve (rough, to be benchmarked)
    allowed = unknowns <= MAX_FEM_UNKNOWNS and gb <= budget_gb  # both limits
    note = f"About {unknowns:,} unknowns, estimated {gb:.1f} GB (rule of thumb, not measured)."  # plain text
    return MemoryEstimate(gb, allowed, note)  # result


def estimate_cfd_memory(cells: int, turbulent: bool, budget_gb: float = 10.0) -> MemoryEstimate:  # finite-volume rule of thumb
    per_cell_kb = 1.6 if turbulent else 1.1  # extra fields for turbulence (rough)
    gb = 0.2 + cells * per_cell_kb / 1.0e6  # kB per cell to GB
    allowed = cells <= MAX_CFD_CELLS and gb <= budget_gb  # both limits
    note = f"About {cells:,} cells, estimated {gb:.1f} GB (rule of thumb, not measured)."  # plain text
    return MemoryEstimate(gb, allowed, note)  # result


def estimate_ems_memory(cells: int, budget_gb: float = 10.0) -> MemoryEstimate:  # FDTD rule of thumb
    gb = 0.2 + cells * 100.0 / 1.0e9  # about 100 bytes per FDTD cell (rough)
    allowed = cells <= MAX_EMS_CELLS and gb <= budget_gb  # both limits
    note = f"About {cells:,} FDTD cells, estimated {gb:.1f} GB (rule of thumb, not measured)."  # plain text
    return MemoryEstimate(gb, allowed, note)  # result


def convergence_change(values: list[float]) -> float | None:  # percent change between the last two mesh levels
    if len(values) < 2 or values[-2] == 0:  # need two levels and a non-zero reference
        return None  # cannot say
    return abs(values[-1] - values[-2]) / abs(values[-2]) * 100.0  # percent change


def convergence_verdict(values: list[float], tolerance_pct: float = 5.0) -> str:  # plain words for the study tree
    change = convergence_change(values)  # percent change
    if change is None:  # not enough levels
        return "Not checked: run at least two mesh sizes."  # plain advice
    if change <= tolerance_pct:  # small change
        return f"Converged within {tolerance_pct:g} % (last change {change:.1f} %)."  # good
    return f"Not converged: last refinement changed the result by {change:.1f} %. Refine the mesh."  # warn


@dataclass  # plain record
class ProcessOutcome:  # what happened to one solver process
    returncode: int  # exit code (negative when killed)
    output: str  # combined stdout and stderr
    seconds: float  # wall time
    cancelled: bool = False  # True when the user pressed Stop


def _limit_memory_posix(limit_bytes: int) -> Callable[[], None]:  # build a pre-exec hook for Linux tests
    def apply() -> None:  # runs in the child before exec
        import resource  # POSIX only
        resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, limit_bytes))  # cap address space
    return apply  # the hook


def _assign_job_windows(proc: subprocess.Popen, limit_bytes: int) -> object | None:  # Windows Job Object memory cap
    try:  # never let the cap stop the run
        import ctypes  # Win32 calls
        from ctypes import wintypes  # Win32 types
        k32 = ctypes.windll.kernel32  # kernel32.dll

        class IO_COUNTERS(ctypes.Structure):  # Win32 struct
            _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]  # six counters

        class BASIC(ctypes.Structure):  # JOBOBJECT_BASIC_LIMIT_INFORMATION
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),  # times
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),  # flags and min set
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),  # max set
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),  # CPU options
                        ("SchedulingClass", wintypes.DWORD)]  # scheduling

        class EXTENDED(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
            _fields_ = [("Basic", BASIC), ("Io", IO_COUNTERS), ("ProcessMemoryLimit", ctypes.c_size_t),  # limits
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),  # job limits
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]  # peaks

        job = k32.CreateJobObjectW(None, None)  # new unnamed job
        info = EXTENDED()  # limits record
        info.Basic.LimitFlags = 0x200 | 0x2000  # JOB_MEMORY limit and kill-on-close
        info.JobMemoryLimit = limit_bytes  # the cap
        k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))  # 9 = extended limit info
        k32.AssignProcessToJobObject(job, int(proc._handle))  # put the solver in the job
        return job  # keep the handle alive while the solver runs
    except Exception:  # not Windows or the call failed
        return None  # run without the nested cap (outer app job still applies)


def run_process(args: list[str], cwd: Path, memory_gb: float = 10.0, timeout_s: float = 6 * 3600,  # run one solver step
                env: dict[str, str] | None = None, should_stop: Callable[[], bool] | None = None,  # options
                on_line: Callable[[str], None] | None = None) -> ProcessOutcome:  # live output callback
    limit = int(memory_gb * 1024 ** 3)  # cap in bytes
    full_env = dict(os.environ)  # start from the app's environment
    full_env.update(env or {})  # add solver settings
    kwargs: dict = {}  # platform-specific options
    if sys.platform != "win32":  # Linux and macOS
        kwargs["preexec_fn"] = _limit_memory_posix(limit)  # address-space cap
    else:  # Windows
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW: no console window pops up
    start = time.monotonic()  # timer
    proc = subprocess.Popen(args, cwd=str(cwd), env=full_env, stdout=subprocess.PIPE,  # start the solver
                            stderr=subprocess.STDOUT, text=True, errors="replace", **kwargs)  # merged text output
    job = _assign_job_windows(proc, limit) if sys.platform == "win32" else None  # nested job on Windows
    lines: list[str] = []  # collected output
    cancelled = False  # stop flag
    assert proc.stdout is not None  # pipe exists
    for line in proc.stdout:  # read as it runs
        lines.append(line)  # keep it
        if on_line:  # live view wanted
            on_line(line.rstrip("\n"))  # send it
        if (should_stop and should_stop()) or time.monotonic() - start > timeout_s:  # user stop or timeout
            proc.kill()  # end the solver
            cancelled = True  # remember why
            break  # stop reading
    proc.wait()  # collect the exit code
    del job  # release the job handle (kill-on-close only fires after the process ended)
    return ProcessOutcome(proc.returncode, "".join(lines), time.monotonic() - start, cancelled)  # outcome


def tail(text: str, lines: int = 60) -> str:  # last lines of a long log for the UI
    return "\n".join(text.splitlines()[-lines:])  # shortened text
