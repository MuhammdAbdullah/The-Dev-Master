# Axiom Studio: paid-tool feature gap list

Last updated: 6 December 2026. Online copy with comments: https://claude.ai/artifact/2ZEMehKX61JNuwXeKFKUks. Status of what exists today is in [PROJECT_STATUS.md](PROJECT_STATUS.md); order of work in [ROADMAP.md](ROADMAP.md).

## Summary

Every feature area of the six paid tools has a usable open-source engine, but Axiom Studio's biggest gaps are the interactive editors: drawn schematics with click-to-probe, interactive routing (push and shove, diff pairs, length tuning), full part modelling (revolve, sweep, loft, patterns, sheet metal), IEC symbol drawing for panels, and a PLC hardware/device tree. The cross-tool links that the paid tools sell as add-ons (ECAD to MCAD sync, electrical to PLC I/O, PLC to 3D plant) are where Axiom's single shared project model can beat them, because no file round trip is needed.

Compared: LTspice 26, Altium Designer 25, SOLIDWORKS 2026 (Premium plus Simulation, Electrical, PDM), Factory I/O 2.5, EPLAN Electric P8 2026 (Professional, with Pro Panel and Fluid), and TIA Portal V20 (STEP 7, WinCC Unified, Startdrive, PLCSIM). Axiom status was checked against branch `axiom-studio` at commit `5fa3439d` (PRs 1 to 17), plus open PRs 16 (PCB editor) and 21 to 26 (CAD features).

| Status | Meaning |
| --- | --- |
| Built | Works in Axiom today and is covered by tests |
| Partial | Some of it works, or it works only through an external engine run or a simplified model |
| Planned | Named in ROADMAP.md, cad\_todo.md, pcb\_todo.md or an open PR, not working yet |
| Missing | Not in any Axiom document yet; new to-do item from this review |

All six products are proprietary. Axiom copies their layouts, workflows and shortcuts only, never names, logos or icons, and no Axiom result is a safety or compliance certificate. Licences below are the engine's own; GPL-3.0 engines are fine because Axiom is GPL-3.0-or-later.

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
| Parts: sensors | Diffuse, retroreflective, capacitive, inductive, light array, RFID, vision, encoder | own | Partial (photo-eye style sensors) |
| Parts: operators | E-stop, push buttons, selector, potentiometer, display, switchboard | own; Touchscreen workspace | Partial (buttons) |
| Parts: stations | Machining centre, elevator, pick and place, 2-axis gantry, stacker crane, palletizer, tank | own; MoveIt 2 for arms | Partial (2-link arm) |
| Parts: warning | Stack light, siren, warning light | own | Partial (stack light) |
| Physics | Rigid-body physics, friction, tipping, item collisions | Jolt (MIT), Bullet (zlib), Project Chrono (BSD-3) | Missing (Fidelity Low today) |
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

### Tier 2: weekly use

- [ ] Live two-way PCB to CAD sync with change preview, plus IDX and IDF export — Altium CoDesigner / CircuitWorks
- [ ] AutomationML (AR APC) export and import of PLC hardware and I/O; PLCopen XML / SCL export for TIA Portal import — EPLAN to TIA
- [ ] Co-simulation Run button with one clock; FMI 2.0/3.0 FMU import — PLCSIM Advanced style virtual commissioning
- [ ] Sweep, loft, reference geometry, configurations and equations — SOLIDWORKS
- [ ] Sheet metal with flat patterns — SOLIDWORKS; FreeCAD SheetMetal engine
- [ ] Schematic hierarchy, buses, variants and design blocks — Altium
- [ ] ODB++, IPC-2581, 3D PDF outputs and one-click output jobs — Altium; one kicad-cli call each
- [ ] Macros and window macros for repeated circuits (motor starter, E-stop chain) — EPLAN
- [ ] Factory physics (Jolt or Bullet), failure injection, analogue tank process — Factory I/O
- [ ] HMI alarms, trends, recipes and user levels — WinCC Unified
- [ ] Switching power tools: efficiency report, steady-state detection, Alt-click power, saved plot layouts — LTspice
- [ ] Modal, buckling and fatigue studies; analysis on real CAD bodies with face-picked loads — SOLIDWORKS Simulation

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
