# Axiom Studio: project status

Last checked: 5 December 2026, against branch `axiom-studio` at commit `83073a98`. Pull requests #3, #6, #7, #8 and #9 are merged into it (GitHub may still show #6 and #7 as open because they were merged by commit).

**In one line:** all 17 workspaces open and run their own tests, but Axiom Studio is an early build. It has been tested by automated tests in the cloud (Linux) and on GitHub's Windows test machine with no screen. Nobody has used it on a real Windows PC with a screen yet, and nothing has been run on real hardware (board, probe, PLC, motors) yet.

Nothing in Axiom Studio is a safety, design-code or compliance certification. Every simulated result is an engineering estimate and shows the engine and limits behind it.

## How to read the labels

| Label | Meaning |
|---|---|
| **Cloud** | Ran in automated tests on Linux without a screen (Qt "offscreen" mode). |
| **Win CI** | Ran in automated tests on GitHub's Windows Server runner, also without a screen. |
| **Win PC** | Used by a person on a real Windows PC with a screen. **Nothing has this label yet.** |
| **Hardware** | Run against a real board, probe, PLC, motor or instrument. **Nothing has this label yet.** |
| **Real engine** | The test called the real open-source program (for example ngspice or CalculiX), not a fake. |
| **Fake** | The test used a stand-in that behaves like the real thing (fake OpenOCD, fake PLC, scripted AI answers). |
| **Untested** | Code is written but has never run against the real program. |

## Test results

| Where | Commit | Result |
|---|---|---|
| Cloud CI (Ubuntu 24.04) | `dab3f36b` (before the PR merges) | 162 passed, 6 skipped |
| Windows CI (windows-latest) | `fb6c061c` (last finished run) | 148 passed, 9 skipped, 5 expected failures (known Windows issues, below) |
| Cloud and Windows CI | `83073a98` (all PRs merged) | Queued when this page was written |
| This docs thread (cloud, fewer engines installed) | `83073a98` | 274 passed, 28 skipped |
| Windows installer | built in CI | About 520 MB, `AxiomStudio-Setup-0.1.0.exe`, pre-release tag `axiom-studio-latest`. The packaged app passed its smoke test (opens every workspace, finds bundled engines). Nobody has clicked through the installer on a real PC. |

Skipped tests are engines that are not installed on that machine (for example Elmer, openEMS, SU2, Xyce, FreeCAD, ROS 2). They are reported as skipped, never as passed.

### Known Windows CI issues (kept as expected failures with the reason)

1. Virtual STM32 board (QEMU): QEMU starts but its debug (GDB) port never opens on the Windows runner. Works on Linux.
2. sigrok-cli 0.7.2 for Windows exits with "DLL not found". The built-in UART, I2C and SPI decoders still work.
3. A test makes its PDF with Qt off-screen, which on Windows writes text as outlines. The datasheet reader itself is not affected.

## Code layout (what everything is)

| Folder | What it holds |
|---|---|
| `src/axiom/core/` | Shared project model (`model.py`, `project.py`), undo/redo (`undo.py`), selection and back/forward (`navigation.py`), settings, Device Bridge, events |
| `src/axiom/ui/` | Main window, slim navigation strip, switcher, settings page, assistant panel, 3D mesh view, sketch view, theme |
| `src/axiom/workspaces/` | One module per workspace (17), the workspace registry, templates (RB-1), FC-1 template, CAD roadmap |
| `src/axiom/engines/` | One adapter per engine or protocol (ngspice, KiCad, GDB/MI, OpenOCD, QEMU board, CalculiX, Gmsh, OpenFOAM, Modbus, OPC UA, PLC runtime, LVGL XML and more) |
| `src/axiom/assistant/` | AI assistant: provider, change sets (preview, apply, one undo step) |
| `src/axiom/robotics/` | URDF writer, inertia from CAD |
| `tests/` | pytest + pytest-qt tests, one file per area |
| `packaging/` | PyInstaller spec, engine bundling script, Inno Setup installer script |
| `docs/` | This page, user guide, roadmap, architecture, progress log, CAD to-do list, screenshots |

Stack: Python 3.12, Qt 6 through PySide6, engines as child processes ("engine hosts", JSON-RPC over stdio) so an engine crash cannot close the app. Licence GPL-3.0-or-later.

## Shell and shared features

| Feature | Built | Tested | Planned / known issues |
|---|---|---|---|
| Project folder and shared System Model (parts, signals, pin map, links, robot links, runs) | Yes | Cloud, Win CI | — |
| Rename a signal once, every view updates | Yes | Cloud, Win CI | — |
| Undo/redo across workspaces, grouped steps | Yes | Cloud, Win CI | — |
| Main window: menus, slim navigation strip (hub, current, related, recent, All, Settings), colour strip, breadcrumb | Yes (slim strip added in `dab3f36b`) | Cloud | Not seen on a real screen |
| Back/forward (Alt Left/Right), Ctrl 1-9, Ctrl Tab switcher, Ctrl M map, Ctrl K search, carried selection chip | Yes | Cloud, Win CI | — |
| Bottom dock: Console, Problems, Signals, Terminal | Yes | Cloud | — |
| Settings: theme, Pro/Field/Learn mode, layout preset, AI key and limits, memory limits, engine list | Yes | Cloud, Win CI | Learn and Field modes are a setting only; guided lessons not built |
| Themes: dark and light, plus a familiar theme per workspace (EDA dark for PCB and SI, IDE dark for firmware, CAD light grey, PLC light, drawing light and others) with a short fade between workspaces | Yes (`83073a98`) | Cloud | Settings switch turns it off for one theme everywhere. Not seen on a real screen |
| Device Bridge (switch a part virtual/real) | Main board MCU only | Cloud | Other parts join later |
| One Run button (co-simulation of all workspaces on one clock) | **No.** The button says "not built yet" | — | Planned. PLC + factory scene already share one clock |
| STOP ALL button in the top bar | Yes (PR #6 merged) | Cloud | Touchscreen real-motor link does not listen to it yet |
| Familiar keyboard shortcuts per workspace (251 actions, F1 help, Settings editor, cheat sheet) | Yes (PR #9 merged) | Cloud | Many keys reserved as "planned" because the action is not built |
| AI assistant panel (Ctrl J): preview, Apply, one undo step, refuses hardware actions | Yes | Cloud, Win CI with scripted answers | **Never called the real Claude API** (needs your key) |
| Assistant tools per workspace, cost tracking, monthly limit | Yes (PR #8 merged) | Cloud, fake model | Real answer quality untested; cannot draw ladder, schematic wires or sketches |

## Tier 1 additions (6 December 2026, branch `axiom-tier1-basics`)

| Feature | Built | Tested | Limits / not built yet |
|---|---|---|---|
| Simulate from the drawn schematic (Circuit and PCB > Simulate, F9): netlist from the sheet, **real ngspice**, operating-point voltages written on the nets and currents beside the parts | Yes | Cloud (**real ngspice**), 9 tests; Win CI on the next run | Analogue parts only: R, C, L, V and I sources, diodes, LEDs, NPN/PNP, N/P MOSFET with **generic models** unless a part has a `Sim.Model` field; op-amps are ideal (gain 100k, no rails). Connectors and ICs without a model are left out and listed. Power rails that nothing drives (+5V, +3V3 ...) get an ideal supply, and the Messages panel says so. Fidelity drops to Medium with generic models |
| LTspice-style directives as text notes on the sheet (`.tran 10m`, `.ac dec 50 10 1meg`, `.model`, `.param`), Edit simulation command dialog | Yes | Cloud | `.step` and Monte Carlo stay in the Circuit simulation workspace (Simulate > Open in Circuit simulation) |
| Probe tool: click a wire for its voltage, a part for its current, Alt+click a pin end for that pin's current; plot pane under the sheet (Bode for `.ac`) | Yes | Cloud (real ngspice) | Differential probes and Alt-click power not built |
| Copy, cut, paste, duplicate, select all (Ctrl+C/X/V/D/A); pasted parts get new numbers | Circuit and PCB (schematic and board); text boxes everywhere | Cloud | Other workspaces say "not available yet" in the Console; no paste special |
| Find and replace (Ctrl+F, Ctrl+H) across the model (parts, signals), the open schematic and project text files (PLC code, firmware, XML, notes); Replace all is one undo step | Yes | Cloud | Other workspaces' in-memory objects are searched only through their files |
| Autosave every 2 minutes with crash detection and a restore offer on open | Yes | Cloud | The project file is never overwritten by autosave; workspaces that keep unsaved data only in memory (not in files or the model) are not covered |
| Recent projects: File > Open recent and a list on the hub | Yes | Cloud | No pinning |
| Print, print preview and Export PDF (Ctrl+P, Ctrl+Shift+E) for every workspace: one page per drawing with a title strip and bookmarks | Yes | Cloud (PDF read back with pypdf) | Workspaces without a 2D drawing print as a picture of the screen. No page setup or batch print; no clickable cross-references. Qt's offscreen PDF on Windows CI has no text layer (known issue 3) |
| Measure distance, angle, area; sticky notes and revision clouds on any 2D drawing (Edit menu), saved in `annotations.json` and printed | Schematic, PCB, Electrical, Fluid | Cloud | Not in 3D views (CAD, factory 3D). Units are mm (scene units) |

## The 17 workspaces

| # | Workspace | Follows the layout of | What is built | Tested | Not built yet / known issues |
|---|---|---|---|---|---|
| 1 | Project hub | Axiom's own | Brief, readiness table, engine status, RB-1 template button | Cloud, Win CI | Brief assistant (plain words to project) not built |
| 2 | Circuit and PCB | Altium / OrCAD | Reads and writes KiCad 6-9 `.kicad_sch` / `.kicad_pcb`, imports symbols and nets, writes changes back, new KiCad project, 2D board view, pin map. ERC, DRC, Gerber, drill, STEP through `kicad-cli` | Cloud (file parsing). Win CI (**real `kicad-cli` ERC**) | **No schematic canvas or PCB editor inside Axiom yet**; parts and nets are tables. KiCad editor hosting is planned (separate thread `axiom-pcb-editor`). Live PCB-CAD two-way sync not built |
| 3 | Circuit simulation | LTspice | Netlist editor (the drawn schematic now simulates from Circuit and PCB, see Tier 1 additions), waveform pane, probes, cursors, Bode, measurements, filter report, parameter steps, Monte Carlo, run comparison, 8 analysis types, examples incl. RB-1 and FC-1 circuits | Cloud and Win CI, **real ngspice** | Drawn-schematic runs live in Circuit and PCB (Simulate menu) and appear here too. Xyce backend untested |
| 4 | Firmware and MCU | STM32CubeIDE | STM32 starter project, `pins.h` from the schematic, Arm GCC build, GDB debugger (breakpoints, stepping, call stack, live expressions, registers) on a virtual STM32 (QEMU), OpenOCD flash/verify commands, serial/USB monitor, micro-ROS template | Cloud: **real Arm GCC + real GDB on QEMU**. Win CI: real GCC build; QEMU debug fails (issue 1) | **Flashing a real board untested** (no hardware). QEMU does not model GPIO, timers, ADC, I2C. Renode not wired. PIC (SDCC) and NXP not built. Editor has no syntax colouring |
| 4a | Hardware bench (inside Firmware) | STM32CubeIDE debug views | Probe scan and plain-word advice, Live watch, SVD registers, Pins, Comms, Motor test with arming and limits, ROS 2 bridge, HIL compare | Cloud with **fake OpenOCD and fake motor board** | Merged (PR #6). **Never run on a real probe, board, motor or ROS 2** |
| 5 | Touchscreen designer | TouchGFX Designer | LVGL 9.4 XML read/write, picture import with guessed buttons, Check, Simulate with DC motor model, serial real-motor link with STOP ALL, C export | Cloud, Win CI | Preview drawn by Axiom, not LVGL (fonts and layout approximate). Real-motor link not tested on a board |
| 6 | Signal integrity and EMC | HyperLynx | Stack-up, net table, impedance, differential, crosstalk, eye diagram (simplified masks), Touchstone files, FastHenry2 and openEMS scripts | Cloud, Win CI (closed-form checks) | **openEMS and FastHenry2 never run** (not installed). No board-level runs from the real PCB, no near-field maps |
| 7 | Electrical drawing and panel | EPLAN | Wiring model, lists (wires, terminals, cables, BOM, PLC I/O), wire numbering, rule checks, QElectroTech `.qet` read/write, panel auto layout, 2D/3D panel, heat estimate | Cloud, Win CI | Devices drawn as boxes (no IEC symbols), no mouse drawing of wires, no PDF print. `.qet` files not yet opened in QElectroTech |
| 8 | PLC programming | TIA Portal | All 5 IEC 61131-3 languages (ST runs on Axiom's runtime; LD, FBD, SFC, IL translated to ST), tag table, tasks, forcing, online values, PLCopen XML, MatIEC compile | Cloud: **real MatIEC**. Snap7 against a **real Snap7 server on localhost**. Allen-Bradley, Mitsubishi, Omron against **fake PLCs** | **No real PLC tested.** Program download to Siemens/AB/Mitsubishi/Omron is not possible without vendor software (live tags only). No device tree / hardware config view |
| 8a | Real-time PLC, OpenPLC download, STM32 board PLC, factory 3D | TIA Portal / Factory I/O | Scans paced to the wall clock; upload and start on OpenPLC v3; FC-1 compiled for an STM32F4 | Cloud: **real OpenPLC runtime** (Linux, Docker) checked over Modbus; FC-1 ran on **QEMU STM32F405** | Merged (PR #7). Real-time is best effort (Windows is not a real-time OS). QEMU timing about 10x fast, not checked |
| 9 | Fluid power | FluidSIM / Automation Studio | Brief to numbers, hydraulic press sizing with formulas, Hopsan `.hmf` read/write, Axiom quick solver, pneumatic sizing, press-to-electrical | Cloud, Win CI (quick solver) | **Hopsan never run** (not installed). No ISO 1219 drawing. PLC co-simulation not linked |
| 10 | Factory scene | Factory I/O | 2D cell: conveyors, sensors, pusher, bins, stack light, buttons, 2-link arm; Edit/Run; PLC on the same clock; FreeCAD macro export | Cloud, Win CI; FC-1 12-box batch passes | 3D view synced with 2D and STEP export merged (PR #7); 3D shapes are stand-ins. Fidelity Low (no friction, tipping). FreeCAD macro never run in FreeCAD |
| 11 | System links and comms | Axiom's own | Link map and table, Modbus TCP/RTU (own code, OpenPLC map), OPC UA server (asyncua), IO-Link codec and virtual master | Cloud: **real OPC UA client on localhost** | open62541 and libmodbus not used yet (Python equivalents). OPC UA security "none". Hardware Link panel (S7/Modbus/OPC UA, HIL, safe state) merged with PR #7; never used with a real PLC |
| 12 | Mechanical CAD | SolidWorks | Ribbon, feature tree, task pane, status bar, command search, right-click menu; parametric RB-1 chassis; Axiom sketcher (line, rectangle, circle, snapping, smart dimension), extrude to a new body; STEP/STL; mass and inertia; PCB on standoffs, hole-fit check | Cloud, Win CI, **real OpenCASCADE** | 13 tools work, 17 partly, 35 planned (see `cad_todo.md`). No constraints solver, fillet, holes, patterns, assemblies with mates, real drawings. FreeCAD path untested |
| 13 | Analysis (FEM, thermal, CFD) | SOLIDWORKS Simulation | Study tree, Gmsh and built-in mesher, CalculiX static and thermal, OpenFOAM CFD, mesh convergence, memory caps | Cloud: **real Gmsh, CalculiX 2.21, OpenFOAM v1912**. Cantilever within 0.3 %/1 % of beam theory | **Elmer and SU2 never run.** Windows memory cap (Job Object) untested. No face picking in 3D, no assemblies, modal or fatigue |
| 14 | Robotics | RViz / Gazebo | URDF from the CAD model (mass, inertia, mesh, diff-drive plugin), ROS 2 package with launch file | Cloud: URDF passes **real `check_urdf`** | **ROS 2, Gazebo and MoveIt 2 never launched.** No Gazebo view inside Axiom. Nav2 and MoveIt not wired |
| 15 | Virtual instruments | Bench instruments | Multimeter, clamp, 4-channel scope, generator, 2-channel supply, 16-channel logic analyser, insulation and multifunction tester (panel) | Cloud and Win CI with **real ngspice**; sigrok-cli fails on Win CI (issue 2) | Readings come from ngspice only. Panel testers use a demo panel, not the wiring workspace |
| 16 | Documents and manufacturing | Drawing / BOM managers | Combined BOM with revisions, pick-and-place, build steps, A3 drawings (PDF, SVG, DXF), exploded view with balloons, assembly STEP, out-of-date marks | Cloud, Win CI; STEP checked in OpenCASCADE | Drawings from bounding boxes (no real CAD geometry). No XLSX, wiring list pack, firmware release or test report yet |
| 17 | Part builder | Library managers | Part number decoding, datasheet PDF reading with source page and Checked box, KiCad symbol, footprint, STEP body, SPICE stub, STM32 HAL driver stub | Cloud, Win CI | No OCR. Footprints simplified. SPICE is a stub. Renode model and Gazebo plugin not built |

## Engines

| Engine | Used for | In the installer | Tested | Notes |
|---|---|---|---|---|
| ngspice 47 | Circuit simulation, instruments | Yes | Cloud, Win CI (real) | — |
| Xyce | Second SPICE engine | No | Untested | — |
| KiCad 9 (`kicad-cli`) | ERC, DRC, Gerber, STEP | No (install yourself) | Win CI (real ERC) | Bundling planned (`axiom-packaging`) |
| Arm GNU Toolchain (GCC, GDB) | Firmware build and debug | Yes | Cloud, Win CI (real) | — |
| OpenOCD 0.12 (xPack) | Flash and debug real boards | Yes | Fake only | Needs a real probe |
| QEMU | Virtual STM32 | Yes | Cloud (real); fails on Win CI | Issue 1 |
| Renode | Fuller STM32 simulation | No | Untested | Planned |
| SDCC | Microchip PIC | No | Untested | Planned |
| sigrok-cli | Protocol decoders | Yes | Cloud (real); fails on Win CI | Issue 2 |
| OpenCASCADE (OCP) | CAD kernel, STEP | Yes | Cloud, Win CI (real) | — |
| FreeCAD 1.x | Full CAD, TechDraw, StepUp | No | Untested | Hosting planned |
| Gmsh | Meshing | Yes | Cloud (real) | — |
| CalculiX 2.21 | Structural and thermal FEM | No | Cloud (real) | Runs single-threaded on purpose (multi-thread gave wrong stresses) |
| Elmer | Thermal | No | Untested | — |
| OpenFOAM v1912 | CFD | No | Cloud (real) | Results read from field files |
| SU2 | CFD (ducts) | No | Untested | — |
| openEMS, FastHenry2 | Field solver, inductance | No | Untested | — |
| Hopsan | Hydraulics | No | Untested | Built-in quick solver works |
| MatIEC | PLC to C | No | Cloud (real) | — |
| OpenPLC v3 runtime | PLC download target | No | Cloud (real) | — |
| python-snap7 / pycomm3 / own MC 3E and FINS | PLC live tags | Snap7 yes | Snap7 local server; others fake | No real PLC |
| asyncua | OPC UA | Yes | Cloud (real client) | — |
| ROS 2 Jazzy, Gazebo Harmonic, MoveIt 2 | Robotics | No | Untested (only `check_urdf`) | — |
| Anthropic SDK | AI assistant | Yes | Fake model only | Needs your key |

## Acceptance projects

| Project | What works now (simulation) | What is missing |
|---|---|---|
| Robot buggy RB-1 | Template on the hub (parts, signals, pin map, robot links; no KiCad drawing yet). KiCad files can be read, pin map to `pins.h`, firmware builds, debugs on QEMU, parametric chassis with mass and inertia, URDF passes `check_urdf`, motor driver circuit simulates | Real board, probe and motors; ROS 2 and Gazebo run; Nav2; PCB editor; real part numbers (placeholders: STM32F411CEU6, DRV8833 x2, VL53L1X, ICM-42688-P, TCRT5000 x2, 43 mm wheels) |
| Factory test cell FC-1 | Template in PLC and Factory scene. All 5 IEC languages, PLC drives the scene, 12-box batch counts match, Modbus RTU motor driver model, Modbus TCP set point. Also runs on real OpenPLC runtime and QEMU STM32 | Real PLC, real motor driver, real panel; co-simulation Run button |

## Pull requests

| PR | Branch | What | State |
|---|---|---|---|
| #1, #2, #4, #5 | electrical-fluid, circuit-sim, plc-factory-v2, analysis | First workspace sets | Merged |
| #3 | `axiom-touch-docs` | Touchscreen, Documents, Part builder | Merged |
| #6 | `axiom-hardware` | Hardware bench, STOP ALL | Merged by commit (PR page may show open) |
| #7 | `axiom-factory-3d` | Factory 3D, real-time PLC, OpenPLC download, STM32 board PLC, Hardware Link | Merged by commit (PR page may show open) |
| #8 | `axiom-assistant` | Assistant tools per workspace, cost tracking | Merged |
| #9 | `axiom-shortcuts` | Familiar shortcut registry, F1 help, cheat sheets | Merged |
| #10 | `axiom-docs` | This page, user guide, roadmap, README overview | Open |

## Other threads at work

Branches being worked on (may not exist on GitHub yet): `axiom-pcb-editor` (Altium-style schematic and PCB editor), `axiom-cad-asm` (mates, drawings), `axiom-solvers` (getting openEMS, Elmer, SU2, Hopsan, Xyce, KiCad, FreeCAD, ROS 2 to run), `axiom-packaging` (bundling KiCad, FreeCAD and the rest into one installer).

See [ROADMAP.md](ROADMAP.md) for the order of the remaining work and [progress.md](progress.md) for the detailed log.
