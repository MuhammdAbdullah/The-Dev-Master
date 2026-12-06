# Axiom Studio: paid-tool feature gap list

Last updated: 6 December 2026. Online copy with comments: https://claude.ai/artifact/2ZEMehKX61JNuwXeKFKUks. Status of what exists today is in [PROJECT_STATUS.md](PROJECT_STATUS.md); order of work in [ROADMAP.md](ROADMAP.md).

## Summary

Every feature area of the seven paid tools has a usable open-source engine, but Axiom Studio's biggest gaps are the interactive editors: drawn schematics with click-to-probe, interactive routing (push and shove, diff pairs, length tuning), full part modelling (revolve, sweep, loft, patterns, sheet metal), IEC symbol drawing for panels, and a PLC hardware/device tree. The cross-tool links that the paid tools sell as add-ons (ECAD to MCAD sync, electrical to PLC I/O, PLC to 3D plant) are where Axiom's single shared project model can beat them, because no file round trip is needed.

Compared: LTspice 26, Altium Designer 25, SOLIDWORKS 2026 (Premium plus Simulation, Electrical, PDM), Factory I/O 2.5, EPLAN Electric P8 2026 (Professional, with Pro Panel and Fluid), TIA Portal V20 (STEP 7, WinCC Unified, Startdrive, PLCSIM), and Automation Studio P10 (hydraulics, pneumatics, electrical, PLC). A separate section lists the minor everyday features all of them share. Axiom status was checked against branch `axiom-studio` at commit `5fa3439d` (PRs 1 to 17), plus open PRs 16 (PCB editor) and 21 to 26 (CAD features).

| Status | Meaning |
| --- | --- |
| Built | Works in Axiom today and is covered by tests |
| Partial | Some of it works, or it works only through an external engine run or a simplified model |
| Planned | Named in ROADMAP.md, cad\_todo.md, pcb\_todo.md or an open PR, not working yet |
| Missing | Not in any Axiom document yet; new to-do item from this review |

All seven products are proprietary. Axiom copies their layouts, workflows and shortcuts only, never names, logos or icons, and no Axiom result is a safety or compliance certificate. Licences below are the engine's own; GPL-3.0 engines are fine because Axiom is GPL-3.0-or-later.

## LTspice (circuit simulation)

Axiom already matches LTspice's analysis engine through ngspice; the gap is the drawn schematic, click-to-probe and the power-electronics conveniences (efficiency report, power by Alt-click, start-up bias files). LTspice is freeware but closed source, so it cannot be bundled; ngspice is the open alternative.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Schematic | Draw schematic, wires, net labels, ground, ports | KiCad Eeschema (GPL-3.0); Axiom's own editor (PR 16) | Planned (editor in PR 16, not yet linked to simulation) |
| Schematic | Hierarchical blocks and subcircuit symbols | KiCad hierarchy (GPL-3.0) | Missing |
| Schematic | Symbol editor, auto symbol from subcircuit | KiCad symbol editor (GPL-3.0) | Partial (Part builder makes symbols) |
| Schematic | Read `.asc` / `.asy` files | spicelib asc reader (GPL-3.0) | Missing |
| Analyses | Transient, AC, DC sweep, operating point, transfer function, noise | ngspice (BSD-3), Xyce (GPL-3.0) | Built (8 analysis types, real ngspice) |
| Analyses | Fourier (.four) and FFT of any trace | ngspice `.four`, numpy FFT (BSD) | Partial (FFT in scope; no .four report) |
| Analyses | Parameter, model and temperature stepping (.step) | ngspice `.control` loops, spicelib (GPL-3.0) | Built |
| Analyses | Measurements (.meas: rise time, RMS, find-when) | ngspice `meas` | Built |
| Analyses | Monte Carlo and worst case (mc(), gauss()) | ngspice agauss/control loops | Built (Monte Carlo); Missing (worst case) |
| Analyses | Steady-state detection and efficiency report for switchers | ngspice + own post-processing | Missing |
| Analyses | Save and load bias point (.savebias / .loadbias), .ic, .nodeset | ngspice `.ic`, `.nodeset` | Partial (.ic only) |
| Analyses | Frequency response of switching loops (Bode by injection) | ngspice transient + own FRA script | Missing |
| Waveforms | Multi-pane plots, cursors, zoom, add trace by expression | Axiom waveform view (Qt) | Built |
| Waveforms | Bode (gain, phase, group delay), Nyquist | numpy/scipy (BSD) | Built (Bode); Missing (Nyquist, group delay) |
| Waveforms | Alt-click power, energy integral, RMS and average of a trace | numpy | Partial (RMS/average in measurements) |
| Waveforms | Saved plot settings, export data to text | own | Built (CSV); Missing (saved plot layouts) |
| Probing | Click a net for voltage, a pin for current, highlight net | Axiom schematic + ngspice vectors | Planned |
| Models | Large vendor macromodel library, demo circuits | ngspice model sets, KiCad-Spice-Library (various), vendor models user-supplied | Partial (examples incl. RB-1, FC-1) |
| Models | Behavioural sources, Laplace, tables, switches, coupled inductors | ngspice B-sources, XSPICE s\_xfer | Built (through ngspice) |
| Models | Digital gates and state machines, SMPS controller models | ngspice XSPICE digital (BSD-3) | Partial (XSPICE available, no library) |
| Models | Encrypted vendor models | Not possible openly; ask vendor for plain SPICE | Missing (by design) |
| Workflow | Batch / command-line runs and scripting | ngspice shared library, PySpice (GPL-3.0) | Built (engine host) |
| Workflow | Companion design wizards (filters, power supply loop) | Own Python wizards; Okawa-style filter maths | Partial (filter report) |

## Altium Designer (schematic and PCB)

KiCad 10 (March 2026) now covers almost every Altium editing feature, including push-and-shove routing, time-domain length tuning, variants, design blocks, a graphical rule editor and ODB++ output, so Axiom should lean on KiCad's engines and file format. Axiom's own Altium-style editor (PR 16, open) draws schematics and boards but has no interactive router features yet.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Project | Project tree, compile, ECO between schematic and PCB | KiCad (GPL-3.0) | Partial (PR 16 updates board from schematic) |
| Schematic | Symbol placement, wires, buses, net labels, power ports | KiCad Eeschema | Partial (PR 16; buses Missing) |
| Schematic | Multi-sheet and hierarchical design, repeated channels | KiCad hierarchy and multi-channel | Planned (pcb\_todo) |
| Schematic | Electrical rules check (ERC) | kicad-cli ERC | Built (kicad-cli) |
| Schematic | Variants (fitted / not fitted, alternate parts) | KiCad 10 variants | Missing |
| Schematic | Design blocks / snippets, copy and paste | KiCad 9-10 design blocks | Planned (copy/paste in pcb\_todo) |
| Libraries | Symbol, footprint and 3D model editors, footprint wizard (IPC-7351) | KiCad editors; KicadModTree (GPL-3.0) | Partial (Part builder) |
| Libraries | Supplier search, lifecycle, prices | Octopart-style APIs are proprietary; open: user CSV, KiCad HTTP libraries | Missing |
| PCB | Board shape, layer stack manager (up to 128 signal layers) | KiCad board setup | Partial (fixed outline; stack-up in SI workspace) |
| PCB | Component placement, align, rooms, unions | KiCad placement tools | Partial (place and move) |
| Routing | Interactive routing, walk-around, push and shove | KiCad PNS router (GPL-3.0) | Planned (pcb\_todo) |
| Routing | Differential pairs, xSignals, topology | KiCad diff pair router | Planned |
| Routing | Length and delay tuning (accordion) | KiCad 10 tuning profiles | Planned |
| Routing | Autorouter | Freerouting (GPL-3.0) | Partial (simple own router) |
| Routing | Polygons/copper pours, thermal reliefs, via stitching | KiCad zones | Partial (fills); Missing (stitching) |
| Rules | Constraint manager, rule queries, clearance matrix | KiCad custom rules (DRC language) | Partial (fixed rules) |
| Rules | Online and batch DRC | kicad-cli DRC | Built (kicad-cli) |
| 3D | Live 3D board view, STEP models, clearance checks | KiCad 3D viewer, OpenCASCADE (LGPL-2.1) | Partial (box bodies) |
| 3D | Rigid-flex and bending | KiCad: no fold; FreeCAD sheet-metal for flex | Missing |
| SI/PI | Impedance calculator, SI analysis, PDN analysis | Axiom SI workspace; openEMS (GPL-3.0); KiCad calculator | Partial (closed-form SI) |
| Simulation | Mixed-signal SPICE from schematic | ngspice (BSD-3) | Partial (separate netlist workspace) |
| Outputs | Gerber X2, NC drill, pick-and-place, BOM | kicad-cli | Built (kicad-cli + Documents) |
| Outputs | ODB++, IPC-2581, 3D PDF | KiCad 9-10 | Missing (one kicad-cli call each) |
| Outputs | Draftsman fabrication and assembly drawings | KiCad PDF plots + Axiom drawing engine | Partial (bounding-box drawings) |
| Outputs | Output job files (one-click release) | KiCad jobsets | Missing |
| Harness | Wire harness design and drawings | WireViz (GPL-3.0) | Missing |
| Multi-board | Multi-board system with connectors and 3D assembly | KiCad + Axiom shared model | Missing |
| MCAD | MCAD CoDesigner push/pull with SOLIDWORKS etc. | KiCad StepUp (LGPL-2.0), KiCad IDX work (FOSDEM 2026) | Planned (live sync in ROADMAP) |
| Collaboration | Cloud workspace, comments, version compare, Jira | Git + KiCad diff (kiri, MIT) | Missing |
| Import | Import other tools' designs | KiCad importers (Altium, Eagle, Allegro, PADS) | Partial (KiCad files only) |

## SOLIDWORKS (mechanical CAD, simulation, PDM)

Axiom's CAD now has a real OpenCASCADE feature history (open PRs 21 to 26: extrude, revolve, holes, fillet, chamfer, patterns, mirror, shell, rollback) and merged assemblies with mates and real drawings (PR 15). The largest remaining gaps are a sketch constraint solver, 3D picking of faces and edges, sweep and loft, sheet metal, weldments, surfaces and configurations; FreeCAD 1.1 has open engines for all of them.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Sketch | Lines, arcs, splines, slots, polygons, text | FreeCAD Sketcher (LGPL-2.1+) | Partial (line, rectangle, circle) |
| Sketch | Relations (coincident, tangent, equal...) and fully-defined status | FreeCAD planegcs solver (LGPL-2.1+) | Planned |
| Sketch | Smart dimension driving geometry | planegcs | Partial (PR 23: sketch edits rebuild the part) |
| Sketch | Trim, extend, offset, mirror, sketch patterns | FreeCAD Sketcher | Planned |
| Features | Extrude / cut, revolve / revolved cut | OpenCASCADE (LGPL-2.1 + exception) | Partial (PRs 21-22, open) |
| Features | Sweep, loft, boundary, helix and threads | OpenCASCADE, FreeCAD Part | Planned |
| Features | Fillet, chamfer, variable fillet | OpenCASCADE | Partial (PR 13/22; edges by rule) |
| Features | Hole Wizard (tapped, counterbore, countersink, standards) | FreeCAD Hole, own tables | Partial (PR 14/22; no thread tables) |
| Features | Linear, circular, curve and table patterns, mirror | OpenCASCADE | Partial (linear, circular, mirror) |
| Features | Shell, rib, draft, dome, wrap, deform, flex | OpenCASCADE, FreeCAD PartDesign | Partial (shell); Planned (rest) |
| Features | Reference planes, axes, points, coordinate systems | FreeCAD datum features | Planned |
| Features | Equations, global variables, design tables, configurations | FreeCAD Spreadsheet + expressions (LGPL-2.1+) | Partial (parameters only) |
| Features | Edit feature, rollback bar, suppress, reorder | own feature history | Partial (PR 23; no drag) |
| Specialist | Sheet metal (base flange, edge flange, bends, flat pattern, K-factor) | FreeCAD SheetMetal workbench (LGPL-2.1+) | Planned |
| Specialist | Weldments (structural profiles, cut lists, trim) | FreeCAD Frame / Ribbon workbenches (LGPL) | Planned |
| Specialist | Surfacing (lofted, filled, knit, thicken) | FreeCAD Surface, Curves workbench (LGPL) | Planned |
| Specialist | Mold tools (parting line, core/cavity) | FreeCAD Part booleans | Missing |
| Specialist | Routing: pipes, tubes, electrical cables in 3D | FreeCAD Dodo / Flamingo (LGPL), own | Missing |
| Specialist | Direct editing and imported-geometry repair (FeatureWorks) | OpenCASCADE ShapeFix, FreeCAD defeaturing | Missing |
| Assembly | Insert parts, standard and advanced mates, DOF status | Axiom mate solver; FreeCAD Assembly (OndselSolver, LGPL) | Built (PR 15; list picking) |
| Assembly | Mechanical mates (gear, rack, cam, slot, screw) | own solver | Partial (gear, rotation) |
| Assembly | Interference, clearance and hole alignment checks | OpenCASCADE booleans and distances | Partial (interference built; clearance planned) |
| Assembly | Exploded views, collapse animation | own | Built |
| Assembly | Toolbox standard fasteners, Smart Fasteners | FreeCAD Fasteners workbench (LGPL-2.1) | Built (ISO screws, nuts, washers, standoffs; no threads) |
| Assembly | Large-assembly modes, SpeedPak, selective loading | own level-of-detail meshes | Missing |
| Assembly | Motion study (animation, basic and Motion analysis with forces) | own kinematics; Project Chrono (BSD-3), Gazebo | Partial (kinematic only) |
| Drawing | Standard views, sections, details, broken views | OpenCASCADE HLR, FreeCAD TechDraw (LGPL) | Built (straight sections); Planned (offset, broken) |
| Drawing | Dimensions, GD&T, surface finish, weld symbols, hole tables | TechDraw | Partial (dimensions not associative) |
| Drawing | BOM, balloons, revision table, sheet formats | own | Built |
| Drawing | Model-based definition (3D PMI) | STEP AP242 via OpenCASCADE | Missing |
| Evaluate | Mass properties, measure, section view, curvature, draft and thickness analysis | OpenCASCADE | Partial (mass built; section view PR 24) |
| Evaluate | Tolerance stack-up (TolAnalyst) | own 1D stack calculator | Missing |
| Evaluate | DFMXpress, Costing | own rule checks | Missing |
| Simulation | Linear static, frequency, buckling, thermal, fatigue, drop, nonlinear | CalculiX (GPL-2.0), Elmer (GPL-2.1/LGPL), Code\_Aster (GPL-3.0) | Partial (static, thermal; modal/fatigue Planned) |
| Simulation | Flow Simulation (CFD, heat in electronics) | OpenFOAM (GPL-3.0), SU2 (LGPL-2.1) | Partial (simple shapes) |
| Simulation | Plastics filling | OpenFOAM VOF solvers | Missing |
| Electrical | SOLIDWORKS Electrical schematic + 3D wire routing | Axiom electrical + FreeCAD routing | Missing (3D wire routing) |
| PCB | CircuitWorks / ECAD-MCAD (IDF, IDX) | KiCad StepUp, IDF/IDX readers | Partial (PCB on standoffs, hole fit) |
| Render | PhotoView/Visualize ray-traced images | Blender Cycles (GPL-3.0), LuxCore (Apache-2.0) | Missing |
| Data | PDM: check-in/out, revisions, where-used, workflows | Git + Git LFS, own revision ledger | Partial (output ledger) |
| Files | STEP, IGES, Parasolid, STL, 3MF, DXF/DWG import/export | OpenCASCADE (STEP, IGES, STL), LibreDWG (GPL-3.0); Parasolid is proprietary | Partial (STEP, STL, DXF) |
| CAM | SOLIDWORKS CAM toolpaths | FreeCAD CAM (LGPL) | Missing |
| Sharing | eDrawings viewer, markup | glTF + own viewer | Missing |

## Factory I/O (3D plant simulation for PLC training)

Axiom's factory scene already runs a PLC on the same clock and talks Modbus, OPC UA and S7, which is Factory I/O's core; the gap is the parts catalogue (Factory I/O ships about 60 parts and 21 ready scenes), physics, failure injection and the polished 3D. The MIT-licensed Open Industry Project is the closest open alternative and can supply part ideas and physics patterns.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Scenes | 21 ready training scenes (A to B, sorting, palletizer, warehouse, level control...) | Open Industry Project demos (MIT) | Partial (FC-1 cell only) |
| Editing | Drag and drop parts, snapping, Edit and Run modes | Open Industry Project (MIT) | Built (2D); Partial (3D stand-ins) |
| Parts: items | Boxes, pallets, raw material, lids and bases, product assembly | own | Partial (boxes only) |
| Parts: heavy load | Roller conveyors, curves, chain transfer, turntable, roller stop | own | Missing |
| Parts: light load | Belt conveyors, curves, gates, incline, scale, sorters, pusher, stop blade, aligners | own | Partial (belt conveyor, pusher) |
| Parts: sensors | Diffuse, retroreflective, capacitive, inductive, light array, RFID, vision, encoder | own | Partial (photo-eye, inductive, capacitive, distance, vision, encoder, scale; no RFID or light array) |
| Parts: operators | E-stop, push buttons, selector, potentiometer, display, switchboard | own; Touchscreen workspace | Partial (buttons) |
| Parts: stations | Machining centre, elevator, pick and place, 2-axis gantry, stacker crane, palletizer, tank | own; MoveIt 2 for arms | Partial (2-link arm, linear axis, stopper) |
| Parts: warning | Stack light, siren, warning light | own | Partial (stack light) |
| Physics | Rigid-body physics, friction, tipping, item collisions | Bullet (zlib) in Panda3D (BSD-3) | Built (Fidelity Medium; Physics tick box switches back to the 2D model) |
| Process | Tank level and flow (analogue) | own ODE model; Hopsan (Apache-2.0) | Missing |
| I/O | Tag list per scene, analogue and digital, forcing | own | Built |
| Failures | Failure injection (stuck sensor, broken wire, motor fault) | own | Missing |
| Views | Free camera, first-person walk, part close-ups | Qt 3D / VTK (BSD) | Partial (orbit only) |
| Drivers | Siemens S7-1200/1500, S7-300/400, LOGO! | Snap7 (LGPL-3.0) | Built (Snap7; real PLC untested) |
| Drivers | Siemens PLCSIM / PLCSIM Advanced | Proprietary API; open: Snap7 to PLCSIM Advanced's virtual Ethernet, or OPC UA | Missing |
| Drivers | Allen-Bradley Logix5000, Micro800, MicroLogix, SLC | pycomm3 (MIT), libplctag (LGPL-2.0/MPL-2.0) | Partial (fake PLC tested) |
| Drivers | Modbus TCP client and server | own Modbus, libmodbus (LGPL-2.1) | Built |
| Drivers | OPC DA / UA client | asyncua (LGPL-3.0), open62541 (MPL-2.0); DA is Windows COM only | Built (UA); Missing (DA) |
| Drivers | USB I/O cards (Advantech) for real wiring | Comedi-style drivers; vendor DLLs are proprietary | Missing |
| Drivers | Soft PLCs (CODESYS, Automgen, MHJ) | OpenPLC v3/v4 (GPL-3.0), Beremiz (GPL-2.0/LGPL) | Built (Axiom runtime, OpenPLC) |
| SDK | SDK (Engine I/O) and Web API for custom controllers | own Python API + REST | Missing |
| Export | Scene to 3D CAD | own STEP writer | Built (STEP) |

### Factory 3D in depth

The plan for a full Factory I/O-class 3D scene was thin, so it is set out here. Today the 3D view is a preview built from the 2D layout: `engines/factory_3d.py` (169 lines) turns 16 part types into grey boxes and faceted cylinders, and `factory_view3d.py` shows them in Axiom's simple mesh view with orbit, zoom and fit. All motion comes from a 2D kinematic model (`factory_sim.py`): boxes slide and queue but never tip, fall or stack, and sensors are ideal. Editing, physics and the parts library all need to move into real 3D.

**Built today:** 16 part types (conveyor with motor ramp, emitter, bin, pusher, stopper, photo-eye, inductive, capacitive, distance, vision, scale, encoder, linear axis, 2-link arm, light tower, button); PLC on the same clock; live sensor and lamp colours in 3D; STEP export of the cell; Modbus, OPC UA, S7 and Hardware Link drivers.

The ordered plan below starts with the items everything else depends on.

**First item, in progress (build thread started 6 December 2026):** real physics and a game engine for full 3D, which covers items 1 and 5 below.

| # | Item | What Factory I/O does | Open route (licence) | Axiom today |
| --- | --- | --- | --- | --- |
| 1 | Real 3D renderer | GPU scene with lighting, shadows, materials, smooth 60 fps with hundreds of parts | Panda3D 1.10 game engine (BSD-3) rendered off-screen into the Qt view, own GLSL shader | Built (lighting, 2k shadow map, scrolling belt cleats, tiled floor, x-ray; stand-in shapes; Cloud with Mesa, Win PC untested) |
| 2 | 3D-native scene model | Parts placed in x, y, z with rotation, heights and stacking levels | Extend `factory_sim.Scene` to 3D poses; keep the 2D view as a top-down projection | Partial (part levels `z`, boxes with full 3D pose and height; rotation in quarter turns only) |
| 3 | Edit in 3D | Drag parts from a catalogue, snap conveyor ends together, move and rotate gizmo, copy and paste, multi-select, undo | Own editor (`factory_edit.py`) on Panda3D picking | Built except gizmo and multi-select (drag from palette, 5 cm grid, conveyor end snap, R rotate, Page Up/Down level, copy, paste, duplicate, delete, undo/redo) |
| 4 | Camera modes | Orbit, fly, first-person walk, camera bookmarks, follow an item, hide or x-ray parts | Own camera rig (`camera_rig.py`) | Built (orbit, fly, walk, follow box, Top/Front/Iso, 4 bookmarks, x-ray; no per-part hide) |
| 5 | Rigid-body physics | Boxes tip, fall, collide, stack on pallets; friction on belts and rollers; fixed step synced to the PLC scan | Bullet (zlib) inside Panda3D | Built (Fidelity Medium: belt traction by friction, tipping, stacking, kinematic pushers and blades, raycast photo-eyes and distance sensors, 1/200 s substeps inside each PLC tick; friction values are placeholders) |
| 6 | Real part models | Detailed conveyors, rollers, stations with moving parts and textures | Models drawn in Axiom CAD, exported as glTF 2.0 (open), level of detail | Missing (stand-ins) |
| 7 | Heavy-load parts | Roller conveyors, curves, chain transfer, turntable, roller stop, loading conveyor | Own parts on physics | Missing |
| 8 | Light-load parts | Curved and inclined belts, belt gates, spur conveyors, pivot arm and pop-up wheel sorters, aligners, stop blades | Own parts on physics | Partial (straight belt, pusher, stopper) |
| 9 | Items | Boxes of 3 sizes, pallets, stackable boxes, raw material, lids and bases that assemble into a product | Own items with mass and material | Partial (plastic and metal boxes) |
| 10 | Sensors by raycast | Diffuse, retroreflective, light array (analogue width), capacitive, inductive, RFID read/write, vision (colour and ID), encoder; optional noise and delay | Physics raycasts and overlap tests | Partial (7 ideal sensors, no RFID or light array) |
| 11 | Drives and actuators | Digital and analogue motors with speed ramps, servo positioning, cylinders with travel time, current readout | Own motor models; Fluid workspace cylinders; link to Motor test | Partial (constant speeds, ramp on conveyor) |
| 12 | Stations | Machining centre, elevator, 2-axis and 3-axis pick and place, palletizer, stacker crane with rack, assembler | Own stations; URDF robots with MoveIt 2 (BSD-3) for arms | Partial (2-link arm, linear axis) |
| 13 | Process parts | Tank with fill and drain valves, level sensor, flow meter | Own tank model; Hopsan (Apache-2.0) for fluid detail | Missing |
| 14 | Operator and warning devices in 3D | E-stop, push buttons with lamps, selector, potentiometer, digital display, switchboard, stack light, siren, beacon | Own parts; Touchscreen HMI placed in the scene | Partial (button, light tower) |
| 15 | Walkways and safety | Platforms, stairs, handrails, guard fences, safety door with switch | Own static parts | Missing |
| 16 | Failure injection | Force or break a sensor, jam a conveyor, stick a cylinder, cut a wire, during a run | Own fault layer on every part | Missing |
| 17 | Ready scenes | 21 scenes from A-to-B up to production line, each with its I/O list | Own scenes with task text and automatic checks for Learn mode | Partial (FC-1 only) |
| 18 | Run controls | Pause, step, time scale (slow and fast), reset, item counters, record and replay | Own; deterministic step for tests | Partial (run, pause) |
| 19 | I/O and tags | Tag list per scene, drag a tag to a driver point, forcing, analogue scaling | Shared signal model | Built |
| 20 | Drivers | S7 (incl. PLCSIM), Logix, Micro800, MicroLogix, LOGO!, Modbus client/server, OPC DA/UA, Advantech USB I/O, CODESYS, MHJ | Snap7 (LGPL-3.0), pycomm3 (MIT), own Modbus, asyncua (LGPL-3.0), pyads (MIT), OpENer EtherNet/IP adapter (BSD-style), p-net PROFINET device (GPL-3.0) | Partial (S7, Modbus, OPC UA, AB client; no PLCSIM link, no USB I/O) |
| 21 | SDK and web API | Control the scene from your own program | Own Python API and local REST server | Missing |
| 22 | VR | Not offered by Factory I/O; offered by some paid digital-twin tools | OpenXR (Khronos loader, Apache-2.0); Panda3D has community OpenXR bindings, Godot has it built in | Missing (later) |
| 23 | Export | Screenshots | STEP (done), glTF 2.0 scene export, video capture | Partial (STEP) |

Engine choice (6 December 2026): the user asked for full 3D and physics on a game engine. The research write-up favoured Godot 4.6 (MIT, Jolt physics, glTF, OpenXR, LibGodot embedding). The build thread chose **Panda3D 1.10 (BSD-3) with its built-in Bullet physics (zlib)** instead (PR 42): it is a pip wheel that runs inside Axiom's own Python process and Qt window, so physics, scene and PLC share one clock with no bridge, it freezes into the installer with PyInstaller, and it was testable in the cloud straight away. Godot would need a custom C++ host for LibGodot plus a GDExtension bridge and a second scene format. The physics and camera code sit behind small interfaces (`factory_physics.PhysicsWorld`, `camera_rig.CameraRig`), so swapping to Godot later stays possible if its VR or editor tools are wanted. The 2D kinematic model stays as the fast fallback. Accuracy limits stay on screen: physics results are for logic testing and training, not for machine safety or cycle-time guarantees.

## EPLAN Electric P8 (electrical drawings and panel design)

Axiom's wiring model already produces EPLAN's core reports (wire, terminal, cable, BOM and PLC I/O lists) from one database, which is EPLAN's main idea. The gap is the drawing itself: IEC 60617 symbols, page-based schematics with cross-references, mouse wiring and PDF output, then macros, revisions and AutomationML exchange. QElectroTech 0.100 supplies symbols, a terminal-strip editor and PDF export.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Project | Page-based project, structure identifiers (IEC 81346 =plant +location -device) | QElectroTech folios (GPL-2.0) | Partial (device tags; no page structure) |
| Schematic | Multi-line schematics with IEC 60617 / NFPA symbols | QElectroTech symbol library (GPL-2.0, CC-BY elements) | Planned (IEC symbols in ROADMAP) |
| Schematic | Single-line overview kept in sync with multi-line | own | Missing |
| Schematic | Draw wires and connections with the mouse, auto connect | QElectroTech editor | Planned |
| Schematic | Automatic cross-references (coil to contacts, interruption points) | QElectroTech cross-refs | Missing |
| Schematic | Potentials and signals, potential tracing | own net model | Partial (signals in shared model) |
| Schematic | Black boxes and PLC boxes for any device | own | Missing |
| Schematic | Net-based (logical) wiring, auto wire numbering | own | Built (wire numbering) |
| Macros | Window and symbol macros, macro projects, placeholder value sets | own macro library (JSON) | Missing |
| Macros | Automatic project generation from configuration (eBuild) | Axiom assistant + templates | Partial (RB-1 / FC-1 templates) |
| Parts | Parts database with ECLASS attributes, online manufacturer data portal | own SQLite parts DB; ECLASS is licensed data | Partial (Part builder) |
| Reports | Terminal diagrams, terminal line-up, plug and cable diagrams | QElectroTech terminal-strip editor | Partial (lists; no graphical diagrams) |
| Reports | Parts list, summarised BOM, device tag list, cable overview | own | Built |
| Reports | Live-updating report pages and table of contents | own | Missing |
| PLC | PLC cards, I/O overview, address assignment, bus configuration | own | Built (PLC I/O list); Partial (no bus config) |
| PLC | Exchange with TIA Portal, Studio 5000, PLCnext, ABB (AutomationML AR APC) | own AutomationML writer (CAEX is an open IEC 62714 format) | Missing |
| Checks | Project verification (short circuits, duplicate tags, missing parts) | own rules | Built (rule checks) |
| Revisions | Revision control, change marking, compare projects | Git + own compare | Missing |
| Translation | Multi-language texts and dictionaries | Qt Linguist-style dictionary | Missing |
| Standards | Change of standard (IEC to NFPA symbols and tags) | own mapping | Missing |
| Panel 2D | 2D mounting layout, legends, unplaced-device check | own | Built (auto layout) |
| Panel 3D | 3D Pro Panel: rails, ducts, copper busbars, wire routing with lengths | FreeCAD + own router | Partial (3D panel boxes; no wire routing) |
| Panel 3D | Thermal design (enclosure heat) | own heat estimate | Built (estimate only) |
| Manufacturing | Wire lists with lengths and end treatment for wire processing machines, labels | own CSV exports | Partial (wire list) |
| Manufacturing | NC data for drilling and cutting enclosure panels | own DXF / G-code | Missing |
| Fluid | Pneumatic and hydraulic schematics (ISO 1219) cross-referenced with electrics | own; QElectroTech fluid symbols | Planned (ISO 1219 in ROADMAP) |
| Harness | Cable harness drawings and nailboards | WireViz (GPL-3.0) | Missing |
| Output | PDF with links, DXF/DWG, print | QElectroTech PDF; LibreDWG | Planned (PDF) |
| Collaboration | Multi-user editing, cloud viewer with redlining | Git + Axiom comments | Missing |
| API | Scripting API | Axiom Python API | Partial (assistant tools) |

## TIA Portal (Siemens PLC, HMI and drives engineering)

Axiom covers TIA Portal's programming core (all five IEC 61131-3 languages, tags, online values, forcing) on its own runtime and OpenPLC. Two things cannot be done openly: compiling and downloading a program into a real Siemens CPU needs STEP 7, and certified safety programs need STEP 7 Safety. Axiom can read and write tags on a real S7 over PUT/GET or OPC UA, and should export PLCopen XML / SCL source the user imports into TIA Portal.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Devices | Device and network view, hardware catalogue, rack configuration | own catalogue (GSDML files are open XML) | Planned (device tree in ROADMAP) |
| Devices | PROFINET / PROFIBUS topology, IP and device names | p-net (GPL-3.0) for PROFINET devices | Missing |
| Programming | LAD, FBD, SCL (ST), STL (IL), GRAPH (SFC) editors | Axiom editors; OpenPLC Editor v4 (GPL-3.0); Beremiz (GPL-2.0) | Built (all 5 languages; LD/FBD/SFC/IL translated to ST) |
| Programming | OBs, FBs, FCs, instance and global DBs, UDTs, PLC data types | MatIEC / Beremiz | Partial (POUs and tasks; no DB/OB model) |
| Programming | Tag tables, constants, cross-reference and assignment list | own | Built (tags); Missing (cross-reference) |
| Programming | Libraries (global, project, types with versions) | own | Missing |
| Programming | Text source export of LAD for version control (V20) | PLCopen XML (open) | Built (PLCopen XML) |
| Compile | Compile and download to CPU | MatIEC (GPL-3.0) to OpenPLC / STM32; Siemens download is proprietary | Built (OpenPLC, STM32); Missing by design (Siemens) |
| Online | Online values, watch tables, force tables, modify | own; Snap7 live tags | Built |
| Online | Compare offline / online, upload from device | Snap7 block upload (S7-300/400) | Missing |
| Diagnostics | Diagnostic buffer, ProDiag / system diagnostics | Snap7 SZL reads | Missing |
| Trace | PLC trace and logic analyser of tags | Axiom instruments (logic analyser) | Partial (instruments read ngspice only) |
| Simulation | PLCSIM (virtual CPU) | Axiom ST runtime, OpenPLC runtime | Built |
| Simulation | PLCSIM Advanced with virtual Ethernet, OPC UA, co-simulation API | Axiom runtime + Modbus/OPC UA servers | Partial (co-sim Run button not built) |
| Simulation | Test Suite (unit tests for PLC code) | own pytest-style PLC tests | Missing |
| HMI | WinCC Unified screens, faceplates, alarms, trends, recipes, users | Axiom Touchscreen (LVGL 9.4, MIT); FUXA (MIT) for web HMI | Partial (screens; no alarms/trends/recipes) |
| HMI | HMI tags linked to PLC tags | shared signal model | Partial (bindings.json) |
| Drives | Startdrive: drive commissioning, parameters, traces | own motor test; open drive protocols (CiA 402 via CANopen) | Partial (motor test, untested on hardware) |
| Motion | Technology objects: axes, cams, gearing, kinematics | PLCopen Motion FBs in OpenPLC/Beremiz; MoveIt 2 for robots | Missing |
| Safety | Fail-safe programs, F-I/O, safety validation | No open certified equivalent | Missing (never certifiable here; show simulated only) |
| Comms | OPC UA server/client in the PLC | open62541 (MPL-2.0), asyncua | Built (asyncua) |
| Comms | S7 communication, PUT/GET, Modbus, PROFINET I/O | Snap7, own Modbus, p-net | Built (Snap7, Modbus); Missing (PROFINET) |
| Energy | Energy Suite, energy meters | own logging | Missing |
| Teamwork | Multiuser engineering, Version Control Interface, project server | Git with PLCopen XML / ST files | Partial (files are text) |
| Automation | Openness API, SiVArc auto-generation | Axiom Python API + assistant | Partial |
| Exchange | AutomationML hardware exchange with ECAD | own CAEX writer | Missing |
| Other brands | Studio 5000, GX Works, Sysmac, TwinCAT, CODESYS projects | PLCopen XML import; pycomm3, MC 3E, FINS, ADS (pyads, MIT) | Partial (live tags only) |

## Automation Studio (fluid power, electrical and PLC simulation)

Automation Studio P10 (Famic Technologies, proprietary) is the one tool that draws and simulates hydraulics, pneumatics, electrical controls, PLC ladder and GRAFCET in a single animated diagram, which is exactly Axiom's Fluid power plus Electrical plus PLC. Axiom has the sizing maths and a quick solver, but no ISO 1219 drawing, animation, component catalogues or failure scenarios yet. Hopsan (Apache-2.0) and OpenModelica's Fluid library (OSMC-PL / BSD) are the open simulation engines.

| Area | Feature | Open alternative (licence) | Axiom |
| --- | --- | --- | --- |
| Hydraulics | ISO 1219 circuit drawing with pumps, valves, cylinders, motors, accumulators | QElectroTech fluid symbols (GPL-2.0); own editor | Planned (ISO 1219 in ROADMAP) |
| Hydraulics | Dynamic simulation with animated flow, pressure colours and moving actuators | Hopsan (Apache-2.0), OpenModelica Fluid (OSMC-PL) | Partial (quick solver, no animation) |
| Hydraulics | Cushioning, cavitation, friction, oil temperature and volume effects | Hopsan component models | Missing |
| Hydraulics | Variable displacement pumps, load-sensing, proportional and servo valves | Hopsan | Partial (Hopsan files written, never run) |
| Hydraulics | Mobile hydraulics (excavator, crane) with CAN bus joysticks | Hopsan + python-can (LGPL-3.0) | Missing |
| Hydraulics | Manifold block design with auto-generated 3D block, cavities, cost | FreeCAD + own cavity library | Missing |
| Hydraulics | Fittings, hose and line configurator | own tables | Missing |
| Pneumatics | Pneumatic circuits, grippers, vacuum, cylinder sizing | own pneumatic solver (Hopsan has no pneumatic cylinder) | Partial (sizing and solver) |
| Sizing | Component sizing from requirements (force, speed, pressure, flow) | own handcalc | Built (press brief to numbers) |
| Catalogues | Manufacturer pre-configured products and online catalogue search | own parts DB, user-supplied data | Missing |
| Electrical | Control circuits (relays, timers, contactors) simulated with the fluid circuit | ngspice for analogue; own discrete-event relay logic | Partial (wiring model, no relay simulation) |
| Electrical | One-line diagrams, motors, drives, current transformers, thyristors, TRIACs | ngspice device models | Partial (through Circuit simulation) |
| PLC | Ladder (with Siemens S7-1200 and Allen-Bradley styles), IEC 61131-10 XML export | Axiom PLC; PLCopen XML | Built (ladder, PLCopen XML) |
| PLC | GRAFCET / SFC diagrams driving the circuit | Axiom SFC to ST | Built (SFC); Missing (live link to fluid diagram) |
| PLC | Test a real PLC against the virtual machine over OPC | asyncua, Snap7, Modbus | Built (Hardware Link) |
| HMI | 2D/3D HMI and control panels with buttons, lamps, gauges | Axiom Touchscreen (LVGL) | Partial |
| Control | Block diagrams, PID with anti-windup, math blocks, transfer functions | python-control (BSD-3), OpenModelica | Missing |
| Process | P&ID drawing with process components and virtual teaching benches | QElectroTech P&ID elements; own | Missing |
| Robotics | Robot and cobot workshop | ROS 2, MoveIt 2 (BSD/Apache-2.0) | Partial (URDF only) |
| Mechanics | Multibody system dynamics linked to the circuit | Project Chrono (BSD-3), OpenModelica MultiBody | Missing |
| Wiring | 3D wire harness | WireViz, FreeCAD | Missing |
| Instruments | Dynamic measuring instruments and plotters on any line | Axiom instruments | Partial (read ngspice only) |
| Troubleshooting | Inject component failures (stuck valve, leak, broken wire) and what-if scenarios | own failure injection | Missing |
| Safety | FMEA / FMECA worksheets linked to components | own FMEA table | Missing |
| Training | Lessons, teachware and step-by-step workflows | Axiom Learn mode | Planned (Learn mode lessons) |
| Publications | Interactive manuals with hyperlinks, tooltips and animated views | own HTML export | Missing |
| Documents | Title block editor, BOM, purchase and cable lists, PDF/DXF/TIFF export, translation manager | Axiom Documents | Partial (BOM, PDF/DXF; no translation) |
| Scripting | Python scripting | Axiom Python API | Partial |
| Sharing | Free read-only viewer | own viewer mode | Missing |

## Minor features

These are the small tools people use hundreds of times a day without thinking about them. Axiom has the shell-level ones (shortcuts, command search, undo across workspaces, back and forward, themes) but lacks many editor basics: copy and paste, find and replace, autosave, recent files, printing, rulers and measuring. Most are small jobs, and together they decide whether the app feels finished.

### Shared by all seven tools

| Area | Small feature | Seen in | Axiom |
| --- | --- | --- | --- |
| Files | Autosave and crash recovery | all | Missing |
| Files | Recent files list and pinned projects on the start page | all | Missing (recent workspaces only) |
| Files | Project templates and example projects | all | Partial (RB-1, FC-1, examples) |
| Files | Pack and go / archive project to one zip | SOLIDWORKS, EPLAN, Altium | Missing |
| Files | File properties and custom properties (author, revision, part number) | all | Missing |
| Edit | Copy, cut, paste, paste special, duplicate | all | Missing (Ctrl+C reserved) |
| Edit | Find and replace across the project (text, tags, nets, devices) | all | Missing |
| Edit | Undo and redo history list | all | Built (grouped steps); Missing (visible history list) |
| Edit | Multi-select, select similar, selection filter | all | Partial |
| Edit | Align, distribute, rotate, mirror, array copy | all | Partial (PCB editor) |
| Edit | Lock objects against moving | Altium, SOLIDWORKS, EPLAN | Missing |
| Edit | Properties panel editing many selected objects at once | all | Missing |
| View | Zoom to fit, zoom to selection, named views, previous view | all | Partial (fit) |
| View | Grid, snap, rulers, guides, unit switch (mm / inch / mil) | all | Partial (grid, snap) |
| View | Split windows and multi-monitor tabs | all | Missing |
| View | Mini-map / overview window | EPLAN, Altium | Missing |
| View | Highlight net or signal across sheets and views | Altium, EPLAN, TIA | Missing |
| Navigation | Command search | SOLIDWORKS, TIA, Altium | Built (Ctrl K) |
| Navigation | Familiar keyboard shortcuts with editor and cheat sheet | all | Built (251 actions; many marked planned) |
| Navigation | Mouse gestures and radial menu (S key toolbox) | SOLIDWORKS, Altium | Missing |
| Navigation | Go to definition / jump between cross-references | TIA, EPLAN, Altium | Missing |
| Navigation | Bookmarks and favourites | TIA, EPLAN | Missing |
| Measure | Measure distance, angle, area on screen | all | Missing |
| Annotate | Text notes, comments, redline mark-ups, sticky notes | all | Missing |
| Annotate | Revision clouds and change marks | EPLAN, SOLIDWORKS | Missing |
| Libraries | Favourite parts, recently used parts, library search with filters | all | Missing |
| Libraries | User library with own parts and blocks | all | Partial (Part builder) |
| Reports | Report templates the user can edit (columns, sort, group) | EPLAN, Altium, Automation Studio | Missing |
| Reports | Export lists to Excel (XLSX) and CSV | all | Partial (CSV); Missing (XLSX) |
| Output | Print and print preview, page setup, batch print | all | Missing (cheat sheet only) |
| Output | PDF with bookmarks and clickable cross-references | EPLAN, Altium, Automation Studio | Missing |
| Output | Export images (PNG, SVG) of any view | all | Partial |
| Output | Title block editor and sheet templates | all | Partial (CAD drawings only) |
| Settings | Per-user preferences, import and export of settings | all | Partial (settings page; no import/export) |
| Settings | Toolbar and ribbon customisation, saved layouts | all | Missing |
| Settings | Interface language and translated project texts | all | Missing |
| Settings | Units, number formats, default standards (ISO / ANSI, IEC / NFPA) | all | Partial |
| Help | Context help (F1) and tooltips with short descriptions | all | Built (F1 for shortcuts) |
| Help | Tutorials and sample walkthroughs | all | Planned (Learn mode) |
| Checks | Problems list with click-to-jump to the faulty object | all | Partial (Problems tab, no jump) |
| Teamwork | Compare two versions, show differences | all | Missing |
| Scripting | Macro recorder and scripting console | SOLIDWORKS, EPLAN, Automation Studio, Altium | Partial (Terminal tab; no recorder) |

### Tool-specific small features

| Tool | Small feature | Axiom |
| --- | --- | --- |
| LTspice | Labelled net names shown on wires, ctrl-right-click to edit any value, component value presets (E12 / E24 series picker) | Missing |
| LTspice | Plot window: add trace by drag, delete trace, autorange, log/linear axes, colour per trace, mark points, copy plot to clipboard | Partial (autorange, log axes) |
| LTspice | SPICE error log with line links, netlist view of a schematic | Partial (error text only) |
| Altium | Board insight (hover info), cross-probe between schematic and PCB, net colours | Missing |
| Altium | Room copy for repeated channels, smart paste, auto-numbering of designators (annotate) | Missing |
| Altium | Measure distance and clearance between objects, 3D section view, layer sets and layer visibility | Partial (layer visibility) |
| Altium | BOM with live supplier data, parameter manager for bulk edits | Partial (BOM) |
| SOLIDWORKS | Instant 3D drag handles, breadcrumbs, shortcut bar (S key), magnifying glass, hide / isolate / transparency | Missing |
| SOLIDWORKS | Appearances, decals, scenes; reference dimensions; smart dimension unit override | Missing |
| SOLIDWORKS | Design checker, sketch repair, check sketch for feature, what's wrong dialog | Partial (rebuild errors to Problems) |
| Factory I/O | Camera bookmarks, first-person fly mode, time scale (slow / fast / pause), item counters | Partial (pause) |
| Factory I/O | Force a sensor or actuator by clicking it, show tag names on parts | Partial (forcing in PLC) |
| EPLAN | Interruption points, potential colours, device navigator, cross-reference pop-up, terminal numbering automation | Missing |
| EPLAN | Placeholder objects and value sets; automatic connection numbering by format | Partial (wire numbering) |
| TIA Portal | Network comments in ladder, instance data views, monitor with modify value, tag watch on the editor, compare blocks | Partial (online values) |
| TIA Portal | Auto-complete of tags, drag a tag into a network, rename with references updated | Missing |
| Automation Studio | Animated colour of lines by pressure, show flow arrows, drag a slider to change load during simulation | Missing |
| Automation Studio | Component properties sheet with datasheet link, simulation speed control, measuring probes on any line | Missing |

## Cross-tool integrations

The paid tools link to each other through exported files or paid connectors (MCAD CoDesigner, CircuitWorks, AutomationML, PLCSIM drivers). In Axiom every workspace reads and writes the same project model, so each link becomes a shared object with a change notice instead of a file round trip. Each link should still export the open file format, so a user can hand work to someone on the paid tool.

| Paid link | What moves | Open format to also export | How Axiom delivers it | Axiom |
| --- | --- | --- | --- | --- |
| Altium MCAD CoDesigner and SOLIDWORKS CircuitWorks (ECAD to MCAD) | Board outline, cut-outs, holes, component placement and 3D bodies, keep-outs, rigid-flex fold, push/pull of changes with preview | IDX (ProSTEP EDMD), IDF 3.0, STEP AP242 | One Board object: CAD reads its outline and parts live; moving a part or hole in either view writes a Change Set that the other side previews and accepts | Partial (PCB on standoffs, hole-fit check); live two-way sync Planned |
| Enclosure fit (Altium + SOLIDWORKS) | Board in enclosure, interference, connector cut-outs | STEP | Assembly mate of the Board to the chassis, interference check, cut-out feature made from connector bodies | Partial (hole fit, interference) |
| Altium Multi-board / Harness and SOLIDWORKS Routing | Connector pin-outs, cable lengths from 3D | WireViz YAML, KBL | Cables in the shared model get length from CAD routes; harness drawing from WireViz | Missing |
| SOLIDWORKS Electrical / EPLAN Pro Panel (2D schematic to 3D panel) | Devices, wires, routing lengths, rail and duct fill | STEP, own wire list CSV | Electrical devices are parts with 3D bodies; wire router in the panel writes lengths back to the wire list | Partial (2D/3D panel boxes) |
| EPLAN and TIA Portal / TIA Selection Tool | PLC racks, modules, addresses, I/O tags, data types, bus topology, both ways | AutomationML (IEC 62714, AR APC), PLCopen XML | One I/O list: a PLC card drawn in Electrical is the same object as the device in PLC; tags rename everywhere | Built (shared I/O map); Missing (AutomationML export) |
| EPLAN and Studio 5000, PLCnext, ABB | Controller configuration and variable lists | AutomationML | Same I/O list; export per brand | Missing |
| TIA Portal PLCSIM and Factory I/O | PLC I/O to 3D plant sensors and actuators each scan | Snap7, OPC UA, Modbus TCP | Factory scene and PLC run on one clock in-process (no driver); Hardware Link swaps in a real PLC over S7, Modbus or OPC UA | Built (shared clock, Hardware Link); real PLC untested |
| PLCSIM Advanced and plant simulation (virtual commissioning) | Synchronous co-simulation of PLC, drives, plant | FMI 2.0/3.0 FMUs (open standard) | Co-simulation Run button: one clock for SPICE, MCU, PLC, fluid, factory, HMI; FMU import for third-party models | Planned (Run button); Missing (FMI) |
| TIA Portal WinCC HMI tags | HMI objects bound to PLC tags | OPC UA, own bindings | HMI widgets bind to shared signals; same tag works in sim and on real PLC | Partial |
| LTspice and Altium (schematic to simulation) | Same schematic simulated and laid out | SPICE netlist, KiCad files | Circuit simulation reads the PCB schematic directly; probe by clicking | Planned |
| Altium and LTspice to instruments | Simulated signals into virtual scope and meter | CSV, sigrok | Instruments read any run in the shared model | Built (ngspice runs) |
| SOLIDWORKS to Simulation and Flow | Exact geometry, materials, loads on faces | STEP, Gmsh | Analysis reads CAD bodies and materials directly; face picking in 3D | Partial (simple shapes) |
| SOLIDWORKS to robot (URDF exporter) | Links, joints, mass, inertia, meshes | URDF, SDF | Robotics builds URDF from the assembly and mates | Built (URDF passes check\_urdf) |
| EPLAN Fluid and electrical cross-references | Valve coils to electrical outputs | ISO 1219 + own | Fluid valves share signals with Electrical and PLC | Partial (press-to-electrical) |
| BOM to ERP / PDM (all tools) | Combined BOM, revisions, release packages | CSV, XLSX, IPC-2581 BOM | Documents workspace merges PCB, CAD, panel and fluid BOMs | Built (combined BOM); Missing (XLSX) |

Automation Studio adds one more link the others lack: hydraulic, pneumatic, electrical and PLC symbols live in one animated diagram and simulate together. In Axiom this is the same co-simulation Run button: a valve coil in Fluid power is the same signal as the PLC output and the wire in Electrical, so one clock drives all three, and a failure injected on the valve shows up in the PLC and the factory scene. Open format for exchange: FMI FMUs from Hopsan or OpenModelica.

## Prioritised to-do list

Ordered by how often engineers, electricians and students use each feature in the paid tools, most used first. Items already in progress in an open PR are marked so they are finished, not restarted. The same list is in `axiom-studio/docs/PAID_TOOL_GAPS.md` in the repo.

### Tier 1: used every day by all three groups

- [ ] Simulate from the drawn schematic with click-to-probe (voltage on nets, current on pins) — LTspice; uses PR 16 editor + ngspice
- [ ] Sketch constraint solver (planegcs) and 3D picking of faces, edges and planes — SOLIDWORKS; unblocks most CAD tools
- [ ] Merge open CAD PRs 13, 14, 21 to 26 (features, holes, fillets, rollback, section view, assemblies, drawings)
- [ ] IEC 60617 symbol library, mouse wiring and page-based schematics with automatic cross-references — EPLAN; reuse QElectroTech elements
- [ ] PDF output with links for electrical drawings, plus terminal and cable diagrams — EPLAN
- [ ] Interactive routing: push and shove, differential pairs, length tuning, copper pours with stitching — Altium; port the approach of KiCad's router or host KiCad's
- [ ] PLC device tree: hardware catalogue, racks, modules, addresses from open GSDML files — TIA Portal
- [ ] PLC cross-reference list, DB/OB/UDT model, project libraries — TIA Portal
- [ ] More factory parts: roller conveyors, curves, turntable, sorters, all 8 sensor types, operator panel, stations — Factory I/O
- [ ] Ready training scenes (10 to start: A to B, set/reset, timers, counters, sorting by height and weight, pick and place, palletizer, warehouse, level control) — Factory I/O; important for students

* [ ] ISO 1219 hydraulic and pneumatic circuit drawing with animated simulation (pressure colours, moving cylinders) — Automation Studio; Hopsan engine
* [ ] Editor basics everywhere: copy, cut, paste, duplicate; find and replace across the project; autosave with crash recovery; recent files on the start page
* [ ] Print and print preview, PDF with bookmarks and clickable cross-references, for every drawing workspace
* [ ] Measure distance, angle and area on screen in PCB, CAD, Electrical and Factory
* [ ] Problems list that jumps to the faulty object; visible undo history list
* [ ] Properties panel that edits many selected objects at once; zoom to selection, named views, unit switch (mm / inch / mil)

- [x] Factory 3D foundation, items 1 to 5 of the Factory 3D plan (PR 42: Panda3D + Bullet; gizmo, multi-select and free rotation still open): GPU renderer, 3D scene model, editing in 3D, camera modes, rigid-body physics — Factory I/O; everything else in the factory plan builds on these

### Tier 2: weekly use

- [ ] Live two-way PCB to CAD sync with change preview, plus IDX and IDF export — Altium CoDesigner / CircuitWorks
- [ ] AutomationML (AR APC) export and import of PLC hardware and I/O; PLCopen XML / SCL export for TIA Portal import — EPLAN to TIA
- [ ] Co-simulation Run button with one clock; FMI 2.0/3.0 FMU import — PLCSIM Advanced style virtual commissioning
- [ ] Sweep, loft, reference geometry, configurations and equations — SOLIDWORKS
- [ ] Sheet metal with flat patterns — SOLIDWORKS; FreeCAD SheetMetal engine
- [ ] Schematic hierarchy, buses, variants and design blocks — Altium
- [ ] ODB++, IPC-2581, 3D PDF outputs and one-click output jobs — Altium; one kicad-cli call each
- [ ] Macros and window macros for repeated circuits (motor starter, E-stop chain) — EPLAN
- [ ] Factory failure injection and analogue tank process (physics built in PR 42 with Bullet) — Factory I/O
- [ ] HMI alarms, trends, recipes and user levels — WinCC Unified
- [ ] Switching power tools: efficiency report, steady-state detection, Alt-click power, saved plot layouts — LTspice
- [ ] Modal, buckling and fatigue studies; analysis on real CAD bodies with face-picked loads — SOLIDWORKS Simulation

* [ ] Relay and contactor logic simulated together with the fluid circuit and PLC (one clock) — Automation Studio
* [ ] Failure injection and what-if troubleshooting (stuck valve, leak, broken wire, failed sensor) shared by Fluid, Electrical, PLC and Factory — Automation Studio, Factory I/O
* [ ] Component catalogues with sizing: pumps, valves, cylinders with datasheet links — Automation Studio
* [ ] Cross-probe and highlight a net or signal across schematic, PCB, wiring and PLC views; go to definition and cross-reference jumps
* [ ] Library favourites, recently used parts, filtered search; user report templates; XLSX export of every list
* [ ] Annotations: notes, comments, redline mark-ups and revision clouds on any sheet
* [ ] Tool-specific quick wins: LTspice E-series value picker and plot trace tools; Altium designator annotate and smart paste; SOLIDWORKS drag handles, hide / isolate / transparency; TIA tag auto-complete and rename with references; Factory I/O time scale and camera bookmarks; EPLAN interruption points and device navigator

### Tier 3: monthly or specialist

- [ ] Revision control and project compare for electrical, PCB and CAD (Git based) — EPLAN, Altium, PDM
- [ ] Weldments, surfacing, threads, mould tools — SOLIDWORKS
- [ ] 3D panel wire routing with lengths back to the wire list; NC data for enclosure cut-outs — EPLAN Pro Panel
- [ ] Wire harness and multi-board design (WireViz) — Altium Harness, SOLIDWORKS Routing
- [ ] PLC unit tests, PLC trace, diagnostic buffer reads, online/offline compare — TIA Portal
- [ ] Motion technology objects (axes, cams, gearing) via PLCopen Motion — TIA Portal
- [ ] Import LTspice `.asc` files and other tools' designs (Altium, Eagle, PADS through KiCad importers)
- [ ] Multi-language texts and change of standard (IEC to NFPA) — EPLAN
- [ ] Rendering (Blender Cycles), CAM (FreeCAD CAM), tolerance stack-up — SOLIDWORKS
- [ ] Factory SDK / web API for external controllers; PLCSIM Advanced connection through OPC UA — Factory I/O

* [ ] Hydraulic manifold block design with 3D block and cost, fittings and hose configurator, mobile hydraulics with CAN joysticks — Automation Studio
* [ ] P&ID drawing, block diagrams and PID control blocks (python-control), multibody dynamics linked to circuits — Automation Studio
* [ ] FMEA / FMECA worksheet linked to components; interactive HTML service manuals — Automation Studio
* [ ] Pack and go to one zip, file custom properties, settings import / export, ribbon customisation and saved layouts, interface language
* [ ] Mouse gestures and radial command menu, bookmarks and favourites, split windows and multi-monitor tabs, mini-map, macro recorder
* [ ] Read-only viewer mode for sharing projects with people who do not edit

Not planned: compiling and downloading programs into Siemens, Rockwell, Mitsubishi or Omron CPUs (needs the vendors' proprietary tools), certified safety programs, and encrypted vendor SPICE models. Axiom shows these as limits rather than pretending to support them.

## Sources

Pages opened for this review on 6 December 2026. Feature details not on these pages come from the vendors' public manuals as generally known, and should be checked before quoting.

- [LTspice product page](https://analog.com/ltspice) and [LTspice on Wikipedia](https://en.wikipedia.org/wiki/LTspice)
- [What's New in Altium Designer](https://www.altium.com/altium-designer/whats-new) and [Altium MCAD CoDesigner documentation](https://altium.com/documentation/altium-codesigner)
- [SOLIDWORKS 2026 top enhancements](https://www.solidworks.com/product/whats-new/solidworks-2026-top-enhancements.md) and [SOLIDWORKS 3D CAD product matrix](https://www.solidworks.com/sites/default/files/2024-01/SOLIDWORKS_3D_CAD_Product_Matrix.pdf)
- [Factory I/O documentation](https://docs.factoryio.com/), [Factory I/O parts](https://docs.factoryio.com/manual/parts/), [Factory I/O scenes](https://docs.factoryio.com/manual/scenes/)
- [Factory I/O with a virtual S7-1200](https://control.com/technical-articles/using-factory-i-o-with-a-virtual-siemens-s7-1200-plc/) and [Factory I/O overview](https://control.com/technical-articles/factory-i-o-a-modern-plc-simulation-tool-to-learn-the-fundamentals/)
- [EPLAN Electric P8 performance description 2026](https://www.eplan.com/content/dam/eplan/corporate/performance-descriptions/2026/en/performance-description-eplan-electric-p8-basic.pdf) and [2024](https://www.eplan.com/content/dam/eplan/corporate/performance-descriptions/2024/en/performance-description-eplan-electric-p8.pdf)
- [EPLAN PLC data exchange with TIA Selection Tool](https://www.eplan.help/techtipps/en-us/SPS/TechTip-PLC-data-exchange-with-SIEMENS-TIA-Selection-Tool.pdf) and [EPLAN integrations with controls engineering](https://www.eplan.com/us-en/blog/software/us-eplan-machine-builder-05-blog-post-integrations-extend-260608)
- [TIA Portal V20 technical slides](https://www.impol-1.pl/upload/files/documentation/067003003/tia-portal-v20-technical-slides.pdf)
- [KiCad 9.0.0 release notes](https://kicad.org/blog/2025/02/Version-9.0.0-Released) and [KiCad 10 release summary](https://www.cnx-software.com/2026/03/22/kicad-10-release-dark-mode-graphical-drc-rule-editor-new-file-importers-and-more/)
- [FreeCAD 1.1 release](https://osarch.org/2026/03/25/freecad-1-1-released/)
- [Open Industry Project](https://github.com/Open-Industry-Project/Open-Industry-Project)
- [OpenPLC Editor v4 beta](https://control.com/news/openplc-editor-just-got-a-redesign-check-out-the-v4-beta-release/)
- [QElectroTech 0.100 release](https://qelectrotech.org/forum/viewtopic.php?id=3099)
- [ECAD / MCAD collaboration with IDX, FOSDEM 2026](https://fosdem.org/schedule/event/UHBKS8-ecad-mcad-collaboration-idx)
- Axiom Studio: `axiom-studio/docs/PROJECT_STATUS.md`, `ROADMAP.md`, `cad_todo.md` and PRs 13 to 26 in MuhammdAbdullah/The-Dev-Master

* [Automation Studio Professional Edition](https://www.famictech.com/en/automation-studio), [What's new in P9](https://www.famictech.com/en/Products/Automation-Studio/Professional-Edition/Whats-New-P9) and [Automation Studio on Wikipedia](https://en.wikipedia.org/wiki/Automation_Studio)
