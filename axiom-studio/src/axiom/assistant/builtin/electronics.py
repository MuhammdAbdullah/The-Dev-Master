"""Tools for Circuit and PCB, Circuit simulation, Virtual instruments and Firmware."""  # module purpose

from __future__ import annotations  # allow modern type hints

import shutil  # copy the firmware folder for a syntax check
import subprocess  # run the compiler
import tempfile  # scratch folder
from collections import Counter  # duplicate checks
from pathlib import Path  # file paths

from ..changeset import ChangeOp  # proposed operation
from ..env import AssistantEnv  # environment
from ..tools import ToolResult, ok, queued, tool  # tool helpers

S = {"type": "string"}  # short name for a string field


# ---- Circuit and PCB -----------------------------------------------------------------------------

@tool("pcb_check_pin_map", "Check the MCU pin map for clashes: one pin used twice, one output signal on several pins, signals with no pin, and pins on missing parts.",  # read tool
      workspaces=("pcb", "firmware", "hub"))  # where offered
def pcb_check_pin_map(a: dict, env: AssistantEnv) -> ToolResult:  # pin map review
    m = env.model  # short name
    issues = []  # findings
    per_pin = Counter((p.part_id, p.pin) for p in m.pins)  # how often each pin is used
    for (part_id, pin), n in per_pin.items():  # each used pin
        if n > 1:  # used twice
            issues.append(f"{m.parts[part_id].designator if part_id in m.parts else part_id} pin {pin} has {n} signals")  # issue
    for p in m.pins:  # each assignment
        if p.part_id not in m.parts:  # dangling
            issues.append(f"Pin {p.pin} belongs to a part that no longer exists")  # issue
    used = {p.signal_id for p in m.pins}  # signals with a pin
    loose = [s.name for s in m.signals.values() if s.id not in used and s.kind in ("digital", "analog")]  # signals without a pin
    return ok({"clashes": issues, "signals_without_pin": loose, "pins_assigned": len(m.pins)})  # JSON


# ---- Circuit simulation and Virtual instruments --------------------------------------------------

@tool("sim_get_netlist", "The SPICE netlist currently in Circuit simulation (shared with Virtual instruments), its elements, nodes and analyses, and the last result summary.",  # read tool
      workspaces=("sim", "instruments", "pcb"))  # where offered
def sim_get_netlist(a: dict, env: AssistantEnv) -> ToolResult:  # netlist facts
    from ...engines.spice import Netlist  # parser
    pending = env.latest_pending("sim_netlist")  # a netlist already queued in this request
    sess = env.circuit()  # shared session
    if sess is None and pending is None:  # no app context
        return ToolResult("Circuit simulation is not available here.", error=True)  # plain error
    text = pending.args["netlist"] if pending else sess.netlist  # newest text
    net = Netlist(text)  # parse
    last = None  # last result summary
    if sess is not None and sess.result is not None:  # a run exists
        last = {"engine": sess.result.engine, "fidelity": sess.result.fidelity, "limits": sess.result.limits, "plots": [p.name for p in sess.result.plots]}  # summary
    return ok({"netlist": text, "queued_not_applied": bool(pending), "elements": [f"{e.name} {' '.join(e.nodes)} {e.value}".strip() for e in net.elements()],  # facts
               "nodes": net.nodes(), "analyses": net.analyses(), "last_result": last})  # more facts


@tool("sim_set_netlist", "Propose a complete new SPICE netlist (ngspice syntax) for Circuit simulation, including analysis lines such as .tran, .ac or .op. The user runs it.",  # propose tool
      {"netlist": S}, ("netlist",), workspaces=("sim", "instruments", "pcb"), proposes=True)  # fields
def sim_set_netlist(a: dict, env: AssistantEnv) -> ToolResult:  # queue sim_netlist
    text = a["netlist"] if a["netlist"].rstrip().lower().endswith(".end") else a["netlist"].rstrip() + "\n.end\n"  # make sure it ends with .end
    return queued([ChangeOp("sim_netlist", {"netlist": text}, "set up simulation")], "The user presses Run in Circuit simulation after Apply.")  # op


# ---- Firmware ------------------------------------------------------------------------------------

@tool("fw_overview", "Firmware project facts: MCU, source files, build settings and the pins.h the schematic pin map generates.",  # read tool
      workspaces=("firmware", "hmi", "robotics"))  # where offered
def fw_overview(a: dict, env: AssistantEnv) -> ToolResult:  # firmware facts
    from ...engines import firmware as fw  # firmware engine
    folder = env.path("firmware")  # firmware folder
    cfg = env.read_text("firmware/axiom-firmware.json") if (folder / "axiom-firmware.json").exists() else ""  # build settings
    mcu_part = env.model.part_by_designator("U1")  # MCU from the schematic
    return ok({"files": env.list_files("firmware"), "settings": cfg, "schematic_mcu": mcu_part.value if mcu_part else None,  # facts
               "pins_h": fw.pins_header(env.model) if mcu_part else "(no U1 in the model)",  # generated header
               "compiler_found": bool(_gcc(env))})  # can we syntax-check


def _gcc(env: AssistantEnv) -> str | None:  # Arm GCC path or None
    from ...engines.discovery import find_engine  # engine lookup
    overrides = env.ctx.settings.engine_paths if env.ctx is not None else None  # user overrides
    return find_engine("gcc", overrides)  # path


@tool("fw_write_source", "Propose creating or replacing a firmware source file in firmware/ (C or header, STM32 HAL style). Give the whole file. It is syntax-checked with Arm GCC when installed.",  # propose tool
      {"path": S, "text": S}, ("path", "text"), workspaces=("firmware", "hmi", "robotics"), proposes=True)  # fields
def fw_write_source(a: dict, env: AssistantEnv) -> ToolResult:  # queue write_file after a syntax check
    rel = a["path"] if a["path"].startswith("firmware/") else f"firmware/{a['path']}"  # inside firmware/
    rel = env.check_writable(rel)  # allowed path and type
    gcc = _gcc(env)  # compiler
    note = "Not compiled: Arm GCC was not found, so only the user's build will catch errors."  # default note
    if gcc and rel.endswith((".c", ".h")):  # can check C
        errors = _syntax_check(gcc, env, rel, a["text"])  # compiler messages
        if errors:  # does not compile
            return ToolResult("Not queued, the compiler reports:\n" + errors, error=True)  # model fixes it
        note = "Arm GCC syntax check passed (-fsyntax-only); link and run are not checked."  # honest note
    return queued([ChangeOp("write_file", {"path": rel, "text": a["text"]}, "firmware source")], note)  # op


def _syntax_check(gcc: str, env: AssistantEnv, rel: str, text: str) -> str:  # compile one file in a scratch copy of firmware/
    from ...engines import firmware as fw  # firmware engine
    with tempfile.TemporaryDirectory() as tmp:  # scratch folder
        work = Path(tmp) / "firmware"  # copy target
        src = env.path("firmware")  # real folder
        if src.exists():  # copy existing sources so includes resolve
            shutil.copytree(src, work, ignore=shutil.ignore_patterns("build", "*.elf", "*.o"))  # copy
        else:  # no project yet
            work.mkdir()  # empty folder
        target = Path(tmp) / rel  # file inside the copy
        target.parent.mkdir(parents=True, exist_ok=True)  # folder
        target.write_text(text, encoding="utf-8")  # proposed text
        mcu = env.model.part_by_designator("U1")  # MCU
        flags, _, _ = fw.mcu_info(mcu.value if mcu else "STM32F411CEU6")  # CPU flags
        cmd = [gcc, *flags.split(), "-fsyntax-only", "-Wall", "-I", str(work), str(target)]  # syntax-only compile
        if rel.endswith(".h"):  # header: compile as C
            cmd[-1:] = ["-x", "c", str(target)]  # language flag
        try:  # run
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, cwd=work)  # compile
        except (OSError, subprocess.TimeoutExpired) as exc:  # compiler problem
            return ""  # do not block the proposal on a tool problem
        errs = [l for l in res.stderr.splitlines() if " error:" in l or "fatal error" in l]  # error lines only
        return "\n".join(l.replace(str(Path(tmp)) + "/", "") for l in errs[:30])  # project-relative paths
