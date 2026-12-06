"""What the Circuit and PCB workspace can and cannot do yet, compared with a full professional PCB tool. Drives the Roadmap pane, greyed-out menu entries and docs/pcb_todo.md."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # plain record

DONE, PARTIAL, PLANNED = "done", "partial", "planned"  # the three states


@dataclass(frozen=True)  # fixed record
class RoadmapItem:  # one capability
    area: str  # group heading
    name: str  # capability
    status: str  # done, partial or planned
    note: str  # what exactly works or what is missing


ROADMAP: list[RoadmapItem] = [  # ordered by how often people use them
    RoadmapItem("Schematic", "Place parts from the library", DONE, "Built-in parts plus every KiCad symbol library found on the PC; search by name; Space/X/Y while placing; auto-numbering."),  # place parts
    RoadmapItem("Schematic", "Wires with 90° or any-angle corners", DONE, "Click corners, Shift+Space changes the corner mode, Backspace removes the last corner; junction dots added automatically."),  # wires
    RoadmapItem("Schematic", "Net labels and power ports", DONE, "Labels count up (D0, D1...); GND, +3V3, +5V, +12V, VCC, VBAT and PWR_FLAG ports."),  # labels and ports
    RoadmapItem("Schematic", "Move, rotate, mirror, delete with wires following", DONE, "Dragging a part drags the wire ends on its pins."),  # move
    RoadmapItem("Schematic", "Annotation", DONE, "Numbers new parts (R?, U?) by position; reset and renumber all from the Tools menu."),  # annotation
    RoadmapItem("Schematic", "Electrical rules check (ERC)", PARTIAL, "Own checks: unconnected pins, output conflicts, undriven power pins, duplicates, missing footprints, dangling wires and labels. KiCad's full ERC runs too when KiCad 8 or newer is installed."),  # ERC
    RoadmapItem("Schematic", "No-connect flags and free text", PARTIAL, "No-connect flags work; free text is kept from files but cannot be placed yet."),  # NC and text
    RoadmapItem("Schematic", "Buses and bus entries", PLANNED, "Buses in KiCad files are kept and drawn but cannot be drawn or split into nets yet."),  # buses
    RoadmapItem("Schematic", "Hierarchical sheets and multi-sheet projects", PLANNED, "Sub-sheets in KiCad files are kept untouched; editing works on the top sheet only."),  # hierarchy
    RoadmapItem("Schematic", "Multi-unit parts (gates)", PARTIAL, "Unit 1 is placed; choosing other units is planned."),  # gates
    RoadmapItem("Schematic", "Copy, paste and rubber stamp", PARTIAL, "Copy, cut, paste and duplicate work (Ctrl+C/X/V/D) with new references; rubber stamp (repeat paste) is planned."),  # clipboard
    RoadmapItem("Schematic", "Simulate from the schematic", DONE, "F9 builds a netlist from the sheet, runs ngspice and shows node voltages and part currents on the sheet; a probe plots any net or pin."),  # schematic simulation
    RoadmapItem("Schematic", "Find similar objects and global edit", PARTIAL, "Find and replace (Ctrl+F / Ctrl+H) searches references and values and replaces in one undo step; find-similar with filters is planned."),  # find similar
    RoadmapItem("PCB", "Update PCB from schematic (change order)", DONE, "Adds, updates and removes footprints and assigns pad nets; new parts are parked beside the board."),  # ECO
    RoadmapItem("PCB", "Place and move footprints, rotate, flip to bottom", DONE, "Drag to move, Space rotates, L flips to the other side."),  # placement
    RoadmapItem("PCB", "Board outline", PARTIAL, "Redefine as a rectangle by dragging; outlines from KiCad files (lines, arcs, circles, polygons) are read; drawing free-form outlines is planned."),  # outline
    RoadmapItem("PCB", "Interactive routing with clearance", PARTIAL, "45° routing with walkaround, stop-at-obstacle and ignore modes; via and layer change with *; width cycling. Push-and-shove and length tuning are planned."),  # routing
    RoadmapItem("PCB", "Auto-route connections", PARTIAL, "Grid router with clearance and vias for selected or all connections; not an optimiser for whole boards."),  # autoroute
    RoadmapItem("PCB", "Vias and layer stack", PARTIAL, "Through vias; 2, 4 and 6 copper layers. Blind and buried vias and a stack-up editor with materials are planned."),  # vias
    RoadmapItem("PCB", "Copper pours with thermal reliefs", DONE, "Fills around other nets with clearance, thermal spokes on same-net pads, islands removed like KiCad."),  # pours
    RoadmapItem("PCB", "Design rules check (DRC)", PARTIAL, "Clearance, shorts, track width, via ring and hole size, board edge, outside board, unrouted, dangling tracks, courtyard overlap. Results agree with KiCad's DRC on the test boards. Net classes and custom rules are planned."),  # DRC
    RoadmapItem("PCB", "Ratsnest and net highlight", DONE, "Alt+click highlights a net; ratsnest updates after every edit."),  # ratsnest
    RoadmapItem("PCB", "3D board view", PARTIAL, "Board, pads and part bodies as boxes; real 3D part models come with KiCad's STEP export."),  # 3D
    RoadmapItem("PCB", "Differential pairs and length matching", PLANNED, ""),  # diff pairs
    RoadmapItem("PCB", "Teardrops, fanout, glossing", PLANNED, ""),  # finishing
    RoadmapItem("PCB", "Dimensions and free silkscreen text", PLANNED, "Kept from KiCad files but not editable yet."),  # dimensions
    RoadmapItem("Links", "KiCad files (open in KiCad any time)", DONE, "Writes KiCad 7 format (opens in KiCad 7, 8 and 9). Tested by loading the files in real KiCad 7: nets and pad positions match."),  # kicad files
    RoadmapItem("Links", "Simulate the schematic", PARTIAL, "Resistors, capacitors, inductors, diodes, sources and parts with Sim fields go to Circuit simulation; other parts are listed as not simulated."),  # simulation
    RoadmapItem("Links", "BOM and project parts", DONE, "Every save updates the project's parts, so Documents and other workspaces see them."),  # BOM
    RoadmapItem("Links", "Push the board to Mechanical CAD", PARTIAL, "Writes a STEP of the board and part boxes and the outline CAD already reads; KiCad's full STEP with real 3D models when kicad-cli is installed. Changes made in CAD flowing back to the board outline are planned."),  # CAD
    RoadmapItem("Links", "Live pins while debugging", PARTIAL, "Pin map tab shows live levels; drawing them on the schematic is planned."),  # live pins
    RoadmapItem("Outputs", "Gerber, drill, pick-and-place, STEP", PARTIAL, "Through kicad-cli when KiCad is installed; Axiom's own STEP without KiCad."),  # outputs
    RoadmapItem("Interface", "Projects, Components, Navigator, Properties, Messages panels", DONE, "Familiar layout; Tab edits the object being placed."),  # panels
    RoadmapItem("Interface", "Familiar keys (P W, P N, Ctrl+W, Space, X, Y, L, *, Shift+R ...)", PARTIAL, "Modal keys work while placing and routing; menu keys come through the shared shortcut list."),  # keys
    RoadmapItem("Interface", "Example design to learn from", DONE, "File > Open example: RB-1 two-channel LED driver, schematic finished and parts placed on the board, ready to route."),  # example
    RoadmapItem("Interface", "Hosting KiCad's own editors in the window", PLANNED, "Not needed for most work now that Axiom has its own editors; kept as an option for rare tools."),  # kicad hosting
]  # end of roadmap


def markdown() -> str:  # docs/pcb_todo.md text (a test checks the file matches)
    lines = ["# Circuit and PCB: what works and what is planned", "", "Generated from src/axiom/workspaces/pcb_roadmap.py. Status words: done, partial, planned.", ""]  # header
    area = None  # current group
    for item in ROADMAP:  # each item
        if item.area != area:  # new group
            area = item.area  # remember
            lines += [f"## {area}", "", "| Capability | Status | Notes |", "|---|---|---|"]  # table head
        lines.append(f"| {item.name} | {item.status} | {item.note} |")  # row
        if item is ROADMAP[-1] or ROADMAP[ROADMAP.index(item) + 1].area != area:  # last of the group
            lines.append("")  # blank line
    return "\n".join(lines)  # text
