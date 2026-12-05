"""Tools for Mechanical CAD and Analysis."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved files
from dataclasses import asdict, fields  # record helpers

from ..changeset import ChangeOp  # proposed operation
from ..env import AssistantEnv  # environment
from ..ops import AnalysisStudies, CadParams, chassis_problems  # file names and checks
from ..tools import ToolResult, ok, queued, tool  # tool helpers

S = {"type": "string"}  # short name for a string field
N = {"type": "number"}  # short name for a number field


# ---- Mechanical CAD -------------------------------------------------------------------------------

def current_params(env: AssistantEnv):  # newest chassis parameters (queued or saved or default)
    from ...engines.cad import ChassisParams  # parameter record
    pending = env.latest_pending("cad_params")  # queued in this request
    if pending:  # build on it
        return ChassisParams(**pending.args["params"])  # record
    path = env.path(CadParams.FILE)  # saved file
    return ChassisParams(**json.loads(path.read_text(encoding="utf-8"))) if path.exists() else ChassisParams()  # saved or default


def _param_schema() -> dict:  # one optional field per chassis parameter
    from ...engines.cad import ChassisParams  # parameter record
    return {f.name: (S if f.type in ("str", str) else N) for f in fields(ChassisParams)}  # name -> type


@tool("cad_get_parameters", "Parameters of the parametric RB-1 chassis plate in Mechanical CAD (mm): size, wheel notches, axle position, board holes, material; plus the build engine.",  # read tool
      workspaces=("cad", "analysis", "robotics", "pcb"))  # where offered
def cad_get_parameters(a: dict, env: AssistantEnv) -> ToolResult:  # CAD facts
    from ...engines import cad  # CAD engine
    p = current_params(env)  # newest values
    return ok({"params_mm": asdict(p), "engine": cad.backend_name(), "board_holes_mm": cad.board_holes(p), "checks": chassis_problems(p) or "ok",  # facts
               "note": "Only this parametric chassis is editable by the assistant; sketches and free features are drawn by hand."})  # honest note


@tool("cad_set_parameters", "Propose new values for the chassis features (any subset of the parameters, mm). The plate is rebuilt with FreeCAD or OpenCASCADE when the user presses Rebuild.",  # propose tool
      {"params": {"type": "object", "properties": _param_schema(), "additionalProperties": False}, "summary": S}, ("params", "summary"), workspaces=("cad",), proposes=True)  # fields
def cad_set_parameters(a: dict, env: AssistantEnv) -> ToolResult:  # queue cad_params
    from ...engines.cad import ChassisParams  # parameter record
    params = asdict(current_params(env)) | a["params"]  # merge the changes
    problems = chassis_problems(ChassisParams(**params))  # geometry checks
    if problems:  # would not build
        return ToolResult("Not queued: " + "; ".join(problems), error=True)  # model fixes it
    return queued([ChangeOp("cad_params", {"params": params, "summary": a["summary"]}, "CAD features")], "The user presses Rebuild in Mechanical CAD to regenerate STEP and STL.")  # op


# ---- Analysis ---------------------------------------------------------------------------------------

def current_studies(env: AssistantEnv) -> list[dict]:  # newest study list (queued or saved)
    pending = env.latest_pending("analysis_studies")  # queued in this request
    if pending:  # build on it
        return [dict(s) for s in pending.args["studies"]]  # copy
    path = env.path(AnalysisStudies.FILE)  # saved file
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []  # saved list


@tool("analysis_list_studies", "Analysis studies in the project (static stress, thermal, CFD) with their setup and last results, plus the material library.",  # read tool
      workspaces=("analysis", "cad", "si"))  # where offered
def analysis_list_studies(a: dict, env: AssistantEnv) -> ToolResult:  # study facts
    from ...engines.calculix import MATERIALS  # material library
    return ok({"studies": current_studies(env), "materials": list(MATERIALS)})  # JSON


@tool("analysis_add_study", "Propose a new analysis study set up from a ready example: static (fixed at xmin, force on xmax), thermal (heat in at zmin, convection at zmax) or cfd (cabinet air flow). "  # propose tool
      "Optional overrides: name, size_mm [x,y,z], material (from the library), force_n (static, downwards), heat_w (thermal), convection_w_m2k (thermal), inlet_velocity_m_s (cfd), step_file (project STEP to use instead of a box).",  # more description
      {"kind": {"type": "string", "enum": ["static", "thermal", "cfd"]}, "name": S, "size_mm": {"type": "array", "items": N}, "material": S,  # fields
       "force_n": N, "heat_w": N, "convection_w_m2k": N, "inlet_velocity_m_s": N, "step_file": S}, ("kind",), workspaces=("analysis",), proposes=True)  # more fields
def analysis_add_study(a: dict, env: AssistantEnv) -> ToolResult:  # queue analysis_studies
    from ...engines import studies  # study records
    from ...engines.calculix import MATERIALS  # material library
    existing = current_studies(env)  # current list
    st = studies.default_study(a["kind"], len(existing) + 1)  # ready example
    if a.get("name"):  # own name
        st.name = a["name"]  # set
    if a.get("size_mm"):  # own size
        if len(a["size_mm"]) != 3 or min(a["size_mm"]) <= 0:  # bad size
            return ToolResult("size_mm needs three positive numbers", error=True)  # error
        st.size_mm = tuple(float(v) for v in a["size_mm"])  # set
    if a.get("material"):  # own material
        if a["material"] not in MATERIALS:  # unknown
            return ToolResult(f"Unknown material. Choose one of: {', '.join(MATERIALS)}", error=True)  # error
        st.material = a["material"]  # set
    if "force_n" in a and st.kind == "static":  # load size
        st.loads = [{"kind": "force", "face": "xmax", "vector": [0.0, 0.0, -abs(float(a["force_n"]))], "magnitude": 0.0}]  # downwards force
    if "heat_w" in a and st.kind == "thermal":  # heat input
        st.thermal_bcs[0]["value"] = float(a["heat_w"])  # watts
    if "convection_w_m2k" in a and st.kind == "thermal":  # film coefficient
        st.thermal_bcs[1]["value"] = float(a["convection_w_m2k"])  # W/m2K
    if "inlet_velocity_m_s" in a and st.kind == "cfd":  # inlet speed
        st.inlet_velocity_m_s = float(a["inlet_velocity_m_s"])  # m/s
    if a.get("step_file"):  # use a project STEP file
        if not env.path(a["step_file"]).is_file():  # missing
            return ToolResult(f"No file {a['step_file']} in the project", error=True)  # error
        st.geometry, st.step_file = "step", env.rel(a["step_file"])  # set
    if any(s.get("name") == st.name for s in existing):  # duplicate name
        return ToolResult(f"A study called {st.name} already exists", error=True)  # error
    return queued([ChangeOp("analysis_studies", {"studies": existing + [st.to_dict()], "summary": f"add {st.kind} study {st.name}"}, "analysis set-up")],  # op
                  "The user presses Run in Analysis; results carry the engine's accuracy limits.")  # honest note
