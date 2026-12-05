"""Which workspaces belong next to each other, so the slim navigation strip shows only what matters for the current work."""  # module purpose

from __future__ import annotations  # allow modern type hints

RELATED: dict[str, tuple[str, ...]] = {  # workspace -> related workspaces, most used first
    "hub": ("pcb", "firmware", "cad", "plc", "robotics"),  # start points
    "pcb": ("sim", "firmware", "cad", "si", "parts", "instruments", "docs"),  # electronics design
    "sim": ("pcb", "instruments", "firmware", "si"),  # circuit simulation
    "firmware": ("pcb", "sim", "hmi", "instruments", "robotics"),  # code on the board
    "hmi": ("firmware", "plc", "links", "factory"),  # touchscreens
    "si": ("pcb", "sim", "analysis"),  # signal integrity
    "wiring": ("plc", "fluid", "factory", "links", "docs"),  # panels
    "plc": ("wiring", "factory", "hmi", "links", "fluid", "hwlink"),  # PLC programs
    "fluid": ("wiring", "plc", "factory", "analysis"),  # hydraulics and pneumatics
    "factory": ("plc", "wiring", "robotics", "links", "hmi", "hwlink"),  # factory scene
    "links": ("plc", "pcb", "hmi", "factory", "robotics", "hwlink"),  # comms between everything
    "hwlink": ("factory", "plc", "wiring", "links"),  # real PLC and I/O link
    "cad": ("pcb", "analysis", "robotics", "docs", "parts"),  # mechanical design
    "analysis": ("cad", "si", "fluid"),  # FEM and CFD
    "robotics": ("cad", "firmware", "factory", "links"),  # robots
    "instruments": ("sim", "pcb", "firmware", "wiring"),  # bench
    "docs": ("pcb", "cad", "parts", "wiring"),  # outputs
    "parts": ("pcb", "cad", "sim", "docs"),  # part builder
}  # end of map

SHORT: dict[str, str] = {  # short labels for the slim strip
    "hub": "Hub", "pcb": "PCB", "sim": "Sim", "firmware": "Firmware", "hmi": "Screens", "si": "SI/EMC",  # electronics
    "wiring": "Wiring", "plc": "PLC", "fluid": "Fluid", "factory": "Factory", "links": "Links", "hwlink": "HW link",  # automation
    "cad": "CAD", "analysis": "Analysis", "robotics": "Robot", "instruments": "Bench", "docs": "Docs", "parts": "Parts",  # mechanical and outputs
}  # end of labels


def related_to(workspace_id: str) -> tuple[str, ...]:  # related workspaces (empty for Settings or unknown ids)
    return RELATED.get(workspace_id, ())  # lookup


def short_label(workspace_id: str) -> str:  # short label for the strip
    return SHORT.get(workspace_id, workspace_id)  # lookup
