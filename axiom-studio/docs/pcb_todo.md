# Circuit and PCB: what works and what is planned

Generated from src/axiom/workspaces/pcb_roadmap.py. Status words: done, partial, planned.

## Schematic

| Capability | Status | Notes |
|---|---|---|
| Place parts from the library | done | Built-in parts plus every KiCad symbol library found on the PC; search by name; Space/X/Y while placing; auto-numbering. |
| Wires with 90° or any-angle corners | done | Click corners, Shift+Space changes the corner mode, Backspace removes the last corner; junction dots added automatically. |
| Net labels and power ports | done | Labels count up (D0, D1...); GND, +3V3, +5V, +12V, VCC, VBAT and PWR_FLAG ports. |
| Move, rotate, mirror, delete with wires following | done | Dragging a part drags the wire ends on its pins. |
| Annotation | done | Numbers new parts (R?, U?) by position; reset and renumber all from the Tools menu. |
| Electrical rules check (ERC) | partial | Own checks: unconnected pins, output conflicts, undriven power pins, duplicates, missing footprints, dangling wires and labels. KiCad's full ERC runs too when KiCad 8 or newer is installed. |
| No-connect flags and free text | partial | No-connect flags work; free text is kept from files but cannot be placed yet. |
| Buses and bus entries | planned | Buses in KiCad files are kept and drawn but cannot be drawn or split into nets yet. |
| Hierarchical sheets and multi-sheet projects | planned | Sub-sheets in KiCad files are kept untouched; editing works on the top sheet only. |
| Multi-unit parts (gates) | partial | Unit 1 is placed; choosing other units is planned. |
| Copy, paste and rubber stamp | partial | Copy, cut, paste and duplicate work (Ctrl+C/X/V/D) with new references; rubber stamp (repeat paste) is planned. |
| Simulate from the schematic | done | F9 builds a netlist from the sheet, runs ngspice and shows node voltages and part currents on the sheet; a probe plots any net or pin. |
| Find similar objects and global edit | partial | Find and replace (Ctrl+F / Ctrl+H) searches references and values and replaces in one undo step; find-similar with filters is planned. |

## PCB

| Capability | Status | Notes |
|---|---|---|
| Update PCB from schematic (change order) | done | Adds, updates and removes footprints and assigns pad nets; new parts are parked beside the board. |
| Place and move footprints, rotate, flip to bottom | done | Drag to move, Space rotates, L flips to the other side. |
| Board outline | partial | Redefine as a rectangle by dragging; outlines from KiCad files (lines, arcs, circles, polygons) are read; drawing free-form outlines is planned. |
| Interactive routing with clearance | partial | 45° routing with walkaround, stop-at-obstacle and ignore modes; via and layer change with *; width cycling. Push-and-shove and length tuning are planned. |
| Auto-route connections | partial | Grid router with clearance and vias for selected or all connections; not an optimiser for whole boards. |
| Vias and layer stack | partial | Through vias; 2, 4 and 6 copper layers. Blind and buried vias and a stack-up editor with materials are planned. |
| Copper pours with thermal reliefs | done | Fills around other nets with clearance, thermal spokes on same-net pads, islands removed like KiCad. |
| Design rules check (DRC) | partial | Clearance, shorts, track width, via ring and hole size, board edge, outside board, unrouted, dangling tracks, courtyard overlap. Results agree with KiCad's DRC on the test boards. Net classes and custom rules are planned. |
| Ratsnest and net highlight | done | Alt+click highlights a net; ratsnest updates after every edit. |
| 3D board view | partial | Board, pads and part bodies as boxes; real 3D part models come with KiCad's STEP export. |
| Differential pairs and length matching | planned |  |
| Teardrops, fanout, glossing | planned |  |
| Dimensions and free silkscreen text | planned | Kept from KiCad files but not editable yet. |

## Links

| Capability | Status | Notes |
|---|---|---|
| KiCad files (open in KiCad any time) | done | Writes KiCad 7 format (opens in KiCad 7, 8 and 9). Tested by loading the files in real KiCad 7: nets and pad positions match. |
| Simulate the schematic | partial | Resistors, capacitors, inductors, diodes, sources and parts with Sim fields go to Circuit simulation; other parts are listed as not simulated. |
| BOM and project parts | done | Every save updates the project's parts, so Documents and other workspaces see them. |
| Push the board to Mechanical CAD | partial | Writes a STEP of the board and part boxes and the outline CAD already reads; KiCad's full STEP with real 3D models when kicad-cli is installed. Changes made in CAD flowing back to the board outline are planned. |
| Live pins while debugging | partial | Pin map tab shows live levels; drawing them on the schematic is planned. |

## Outputs

| Capability | Status | Notes |
|---|---|---|
| Gerber, drill, pick-and-place, STEP | partial | Through kicad-cli when KiCad is installed; Axiom's own STEP without KiCad. |

## Interface

| Capability | Status | Notes |
|---|---|---|
| Projects, Components, Navigator, Properties, Messages panels | done | Familiar layout; Tab edits the object being placed. |
| Familiar keys (P W, P N, Ctrl+W, Space, X, Y, L, *, Shift+R ...) | partial | Modal keys work while placing and routing; menu keys come through the shared shortcut list. |
| Example design to learn from | done | File > Open example: RB-1 two-channel LED driver, schematic finished and parts placed on the board, ready to route. |
| Hosting KiCad's own editors in the window | planned | Not needed for most work now that Axiom has its own editors; kept as an option for rare tools. |
