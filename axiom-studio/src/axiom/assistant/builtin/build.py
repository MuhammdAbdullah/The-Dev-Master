"""Tools for Documents and manufacturing (BOM) and the Part builder."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import asdict  # record to dict

from ..changeset import ChangeOp  # proposed operation
from ..env import AssistantEnv  # environment
from ..ops import _part_folder  # where built parts go
from ..tools import ToolResult, ok, queued, tool  # tool helpers

S = {"type": "string"}  # short name for a string field


@tool("docs_get_bom", "The combined BOM as Documents and manufacturing builds it from the project model (item, designators, qty, value, footprint, mpn, manufacturer, source), plus lines missing an MPN.",  # read tool
      workspaces=("docs", "pcb", "parts", "wiring"))  # where offered
def docs_get_bom(a: dict, env: AssistantEnv) -> ToolResult:  # BOM facts
    from ...engines.manufacturing import build_bom  # BOM builder
    lines = build_bom(env.model)  # BOM from the model (board-only parts appear once the PCB is linked in Documents)
    return ok({"lines": [asdict(l) for l in lines], "missing_mpn": [", ".join(l.designators) for l in lines if not l.mpn and l.source != "Mechanical"],  # facts
               "note": "Use set_part_fields to fill MPN, manufacturer and source; add_parts with source Bought-in for items with no drawing."})  # how to edit


@tool("parts_lookup", "Decode a part number with the Part builder (manufacturer, package, pins, supply range, KiCad library footprint when known) and show which values still need the user's check.",  # read tool
      {"part_number": S}, ("part_number",), workspaces=("parts", "pcb", "docs", "firmware"))  # fields
def parts_lookup(a: dict, env: AssistantEnv) -> ToolResult:  # decoded values
    from ...engines import part_builder as pb  # Part builder engine
    spec = pb.from_part_number(a["part_number"])  # decode
    return ok({"part_number": spec.part_number, "values": {k: {"value": v.value, "confidence": v.confidence, "source": v.source} for k, v in spec.values.items()},  # values
               "pins": [asdict(p) for p in spec.pins], "needs_user_check": spec.flagged(), "already_built": env.path(_part_folder(spec.part_number)).exists()})  # more


@tool("parts_build", "Propose running the Part builder for a part number: KiCad symbol and footprint, 3D STEP body, SPICE behaviour stub and an STM32 HAL driver stub in parts/<PN>/. "  # propose tool
      "You may add values read from a datasheet the user gave you (package, supply_min_v, supply_max_v, i2c_address, pin_count ...); they are marked low confidence for the user to confirm.",  # more description
      {"part_number": S, "values": {"type": "object", "additionalProperties": S}}, ("part_number",), workspaces=("parts", "pcb", "docs"), proposes=True)  # fields
def parts_build(a: dict, env: AssistantEnv) -> ToolResult:  # queue build_part
    return queued([ChangeOp("build_part", {"part_number": a["part_number"].strip(), "values": dict(a.get("values", {}))}, "new library part")],  # op
                  "Values not confirmed in the Part builder stay flagged; the SPICE file is a behaviour stub, not a vendor model.")  # honest note
