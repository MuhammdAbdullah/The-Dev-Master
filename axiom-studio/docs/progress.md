# Progress

Summary tables of what is built and tested: [PROJECT_STATUS.md](PROJECT_STATUS.md). What is left: [ROADMAP.md](ROADMAP.md).

Last updated: 5 December 2026 (factory 3D, PLC download, hardware bench, assistant tools and shortcuts merged). Plain status of what works. "Tested headless" means it ran in automated tests without a screen. Nothing has been run on Windows with a real display yet. All five workspace branches are merged. On the axiom-assistant branch the Linux cloud run gives 142 passed, 34 skipped (engines not installed in that container).

## On real Windows (GitHub Windows runner, no screen)

- 147 of 152 tests pass on Windows, including ngspice simulation and instruments (after the DLL path fix), real `kicad-cli` ERC, Arm GCC builds, PLC, factory, electrical, fluid, analysis, touchscreen and documents, and the headless UI test of every workspace.
- Known Windows issues, marked as expected failures with the reason (they still run and will show when fixed):
  - Virtual STM32 (QEMU): QEMU starts but its GDB port never opens on the runner. Works on Linux. Being investigated (now trying `-display none`).
  - sigrok-cli 0.7.2 for Windows exits with "DLL not found" on the runner. The built-in UART, I2C and SPI decoders work without it.
  - The datasheet test makes its PDF with Qt off-screen, which writes text as outlines on Windows. The datasheet reader itself is not affected.
- Installer: built in CI (about 520 MB) with ngspice 47, Arm GNU Toolchain 15.3 (GCC and GDB), OpenOCD 0.12 (xPack), QEMU and sigrok-cli. The packaged app passed its smoke test (opens every workspace and finds the bundled engines). Published as the `axiom-studio-latest` pre-release. Nobody has clicked through the installer on a real PC yet. See INSTALL.md.

## How close each workspace looks to the tool it follows

Layout, workflow and shortcuts only; no logos, icons or names are copied. "Close" means the main regions are where a user of that tool expects them.

| Workspace | Follows | Status |
|---|---|---|
| Mechanical CAD | SolidWorks | Close: command ribbon with tabs, feature tree with planes and filter, grey 3D view with triad and shadow, view toolbar, Model tab, status bar, task pane. Most tools greyed out and tagged Planned (see docs/cad_todo.md). |
| Circuit simulation | LTspice | Partly: plot over netlist, probes, analyses panel. No drawn schematic editor yet (netlist text). |
| Firmware and MCU | STM32CubeIDE | Partly: toolbar, editor, Variables, Live expressions, Registers, Breakpoints, Call stack and Serial tabs. Editor is plain text without syntax colouring. |
| PLC programming | TIA Portal | Partly: ladder networks and tag table. No project tree of devices or hardware config view. |
| Circuit and PCB | Altium / OrCAD | Needs work: parts and nets are tables; board is a simple outline view. No schematic canvas or PCB editor inside Axiom yet (KiCad editors still to be hosted). |
| Touchscreen designer | TouchGFX Designer | Partly: screen canvas, widget tree and properties. |
| Electrical drawing and panel | EPLAN / QElectroTech | Needs work: pages and lists; devices drawn as boxes, no IEC symbols. |
| Fluid power | Automation Studio / FluidSIM | Needs work: sizing table and plot; no ISO 1219 circuit drawing. |
| Factory scene | Factory I/O | Partly: 2D scene with parts palette and tag list; no 3D scene. |
| Analysis | SolidWorks Simulation / Ansys | Partly: study tree, properties, result map. |
| Signal integrity and EMC | HyperLynx | Partly: net table and quick checks. |
| Virtual instruments | Bench instruments | Close: scope, multimeter, clamp, generator, supply, logic analyser, insulation tester tabs. |
| Robotics | RViz / Gazebo | Partly: link tree and 3D scene; no Gazebo view inside Axiom. |
| Documents and manufacturing | PDM / drawing managers | Partly: BOM, build steps, drawing sheets. |
| Part builder | Library managers | Partly: values to confirm, pins, footprint preview. |
| System links and comms | — | Axiom's own design. |
| Project hub | — | Axiom's own design. |

### Keyboard shortcuts (tested headless)

- One registry for every key (`core/shortcut_sets.py`, 251 actions). Each workspace uses the published keys of the tool it follows: Altium (PCB, with separate schematic and board keys that follow the tab), LTspice 24+ (simulation), STM32CubeIDE/Eclipse (firmware), SOLIDWORKS (CAD), TIA Portal (PLC), EPLAN (wiring), TouchGFX Designer (touchscreen), FluidSIM (fluid power), Factory I/O (factory). Sources in docs/shortcuts.md.
- Workspace keys win over global keys while that workspace is open; the shipped sets have no clashes (tested).
- F1 / Ctrl+/ help overlay with filter; Settings > Keyboard shortcuts editor with clash and prefix check, reset, and a cheat sheet saved as PDF or HTML or printed.
- Honest status: of the familiar keys, many are reserved but **planned** because the action is not built yet (most PCB editing keys, because the KiCad editors are not hosted; LTspice place keys, because there is no drawn schematic; TIA branch keys). The cheat sheet and overlay mark each key "works now" or "planned".
- Not yet: ribbon/menu tooltips do not show the keys yet; keys were tested headless only, not on a real Windows keyboard layout (non-US layouts may map symbol keys such as `/` and `*` differently).

## Works (tested headless)

### Shell and shared model
- Project folder with `project.axiom.json`: parts, signals (rename once, every view updates), MCU pin map, links, robot links/joints, runs.
- Undo/redo across workspaces, grouped steps (one Ctrl Z undoes a whole import or assistant change).
- Main window: menus, grouped rail, colour strip, breadcrumb, back/forward (Alt Left/Right), Ctrl 1-9, Ctrl Tab switcher, Ctrl M map, Ctrl K search, bottom dock (Console, Problems, Signals, Terminal), carried selection chip.
- Settings: theme, Pro/Field/Learn mode, layout preset, AI provider/model/key/offline/monthly limit, memory limits, engine discovery. Key kept in the OS keychain, never in files or logs.
- AI assistant panel (Ctrl J), tested headless with a scripted offline model (no real Claude call has been made yet; that needs the user's key): Claude through the official Anthropic SDK with the user's own key (Credential Manager), default `claude-opus-5-5`, server-side refusal fallback, prompt caching. It works through tools picked per workspace: read tools (project overview, selection details, files, netlist, PLC program, firmware facts, chassis parameters, studies, BOM, part lookup) and propose tools that only queue operations. Proposals are checked before they reach the preview (PLC code must compile with the Axiom IEC checker, firmware is syntax-checked with Arm GCC when installed, chassis geometry must stay buildable, netlists must parse), and errors go back to the model so it can fix them. What it can propose: parts, signals, pin assignments, BOM fields (MPN, manufacturer, source, DNP), review findings, SPICE netlists for Circuit simulation, firmware sources in firmware/, PLC tags and ST/IL blocks, chassis parameters in Mechanical CAD, new analysis studies, Part builder runs (AI values stay flagged low confidence). Preview shows each change with its code, diff or values; Apply is one undo step and open pages refresh after Apply and Ctrl Z. Cost per request and per month (estimate from list prices) with the Settings monthly limit enforced between steps; usage file holds no key. Never flashes, downloads to a PLC or starts a motor.
- Assistant limits: it cannot draw ladder/FBD/SFC, schematic wires, CAD sketches or free features, wiring, fluid or HMI screens beyond writing XML files; schematic changes go into the shared model and reach KiCad files only through Write back to KiCad. Only Claude is built in (other providers can be added behind the same client interface). Tested only with scripted answers, so answer quality with the real model is untested.
- Project hub: brief, readiness table, engine status, Robot buggy RB-1 template.

### Circuit simulation and virtual instruments
- Circuit simulation (tested headless with ngspice 42): LTspice-style page with waveform pane over the netlist, examples (RC, RLC, Sallen-Key, rectifier, FC-1 0-10 V input filter, RB-1 motor driver PWM loop, noise). Analyses: operating point, DC sweep, AC, transient, noise, transfer function, sensitivity, poles/zeros. ngspice runs in a separate engine host process (JSON-RPC over stdio) so a crash cannot close the app; in-process library and batch mode also work. Probes: click a net for V(net), a part for I(part), typed expressions such as db(V(out)/V(in)). Two cursors with deltas, wheel zoom, Bode panes, measurements (Vpp, mean, RMS, frequency, duty, rise/fall, overshoot), filter report (type, -3 dB points, Q, roll-off, phase), .step-style parameter runs, Monte Carlo, comparison with the previous run. Every run is saved in runs/ and shows engine, fidelity and limits.
- Virtual instruments (tested headless): one bench sharing the circuit with Circuit simulation; drag a net or part onto a probe field. Multimeter (DC/AC V, DC/AC A, Ω with sources switched off, continuity, diode, optional 10 MΩ loading), current clamp (DC, AC, inrush), 4-channel oscilloscope (edge trigger, auto/normal/single, AC/DC coupling, math channel, measurements, FFT in code), function generator (sine, square, triangle, ramp, sweep, DC, 50 Ω), two-channel power supply with constant-voltage/constant-current switching, 16-channel logic analyser (sigrok decoders through sigrok-cli including CAN, built-in UART/I2C/SPI fallback), insulation tester (250/500/1000 V) and multifunction tester for machine panels (PE continuity, insulation, voltage, residual voltage, function checks) on a panel model. Every reading shows engine, fidelity and what is not modelled, plus the fixed "not a certificate" line.

### Robot buggy vertical
- **Circuit and PCB (KiCad):** reads and writes `.kicad_sch` / `.kicad_pcb` (KiCad 6-9 formats), imports symbols and net labels into the model, writes value/footprint changes and signal renames back into the schematic, creates new KiCad projects, 2D board view, pin map. ERC, DRC, Gerber/drill and STEP export through `kicad-cli` (code and error handling tested; **kicad-cli itself not installed in the cloud, so real ERC/DRC runs are untested**).
- **Firmware and MCU:** starter STM32 project with `pins.h` generated from the schematic pin map, build with Arm GCC (tested for real), **real GDB debugging on a virtual STM32 (QEMU): breakpoints, step into/over/return, call stack, live expressions, registers (tested for real)**. OpenOCD flash/verify and GDB server for ST-LINK, CMSIS-DAP, J-Link: command lines and Tcl protocol tested; **flashing a real board is untested (no hardware here)**.
- **Mechanical CAD:** parametric RB-1 chassis (every dimension editable), STEP and STL export, mass, centre of mass and inertia from the material (tested with OpenCASCADE; volume matches the hand calculation). PCB placed on standoffs from its outline; hole-fit sync check. FreeCAD path (`freecad_host.py`, saves a parametric .FCStd) is written but **untested: FreeCAD is not installed in the cloud**.
- **Robotics:** URDF generated from the model (CAD mass, inertia and mesh, wheel joints, Gazebo Harmonic diff-drive plugin), passes `check_urdf` (urdfdom, tested for real). ROS 2 package with launch file for Gazebo. **Launching ROS 2 / Gazebo is untested (not installed here).**

### Factory cell vertical: PLC, factory scene, system links (branch axiom-plc-factory)
- **PLC programming:** all five IEC 61131-3 languages. Structured Text runs on Axiom's own runtime (types with integer wrap, IF/CASE/FOR/WHILE/REPEAT, arrays, user FUNCTIONs and FUNCTION_BLOCKs, TON/TOF/TP, CTU/CTD/CTUD, R_TRIG/F_TRIG, SR/RS, standard functions, watchdog). Ladder, FBD, SFC and IL are translated to ST. Tag table with direct addresses (%IX, %QX, %IW, %QW, %MW), tasks with their own intervals, scan cycle on a simulated clock, forcing, online monitor values and green power flow in the ladder view, Ctrl+F7 compile, Ins new network, F2 rename tag (also renames the shared signal). PLCopen XML (TC6 v2.01) export and import with round trip. **MatIEC compiles the generated program to C (tested for real with MatIEC built from the repo).**
- **Limits (PLC):** IL supports forward jumps only; SFC has no macro steps; LD/FBD drawings are logical (no free placement), edited through the palette or as text; no retentive memory across restarts.
- **Real-time mode (tested headless):** the simulator can run paced to the wall clock (1x, 0.5x, 2x) or as fast as possible. Every run shows scans, start jitter (mean and max), overruns and skipped ticks. Windows and Python are not a real-time OS, so this is best effort, not deterministic timing; while the 3D view repaints, jitter goes up (about 15 ms mean measured headless in the cloud).
- **Download to OpenPLC runtime (tested for real):** the Download button logs in to OpenPLC v3's web interface, uploads the program, has the runtime compile it with its own MatIEC and starts it. **The FC-1 program (all five languages) compiled and ran on a real OpenPLC v3 runtime built from the repo on Linux; its scan was checked over Modbus TCP (%MW0 set point in, %QW0 speed reference out).** Not yet tried on a Raspberry Pi or a Windows OpenPLC. The web login is plain HTTP: trusted network only.
- **STM32F4 board as a PLC (tested on the virtual board):** MatIEC turns the program into C, Axiom adds a scan loop (SysTick tick, GPIO inputs and outputs, PLC clock for timers) and Arm GCC builds it (about 9 KB for FC-1). **The FC-1 program ran on the virtual STM32F405 (QEMU) and gave the right outputs when read through GDB.** Limits: STM32F4 only; digital I/O on GPIO (default pins PA0-PA7, PB0-PB7 in, PC0-PC7, PD0-PD7 out, placeholders until the board is chosen); analog words and %MW in RAM only (no ADC, PWM or on-board Modbus yet); 16 MHz internal clock; QEMU runs the tick about 10 times too fast, so timing was not checked there. Flashing a real board is done by the Firmware workspace (hardware thread) and is **untested on hardware**. PIC and NXP boards are not built.
- **PLC brands (live tags only, no program download, which needs the vendor software):** Siemens S7 through python-snap7 (**tested against a real Snap7 server on localhost**), Allen-Bradley through pycomm3, Mitsubishi MC protocol 3E and Omron FINS/TCP (own clients, **tested against fake PLCs only**). **No real PLC tested yet.**
- **Factory scene:** top-down 2D cell and a 3D view of the same scene side by side (2D, 3D or both). Parts: belt conveyors along x or y (end stop, run, speed, reverse, drive ramp, speed feedback), emitter, photo-eyes, inductive and capacitive sensors, analog distance sensor (0..1000), vision sensor (box kind as a number), scale (grams), belt encoder (16-bit counter), pop-up stopper, pneumatic pusher with reed switches, servo linear axis with trapezoid moves, in-position and gripper, bins, stack light, panel buttons (NC stop and latching E-stop) and a SCARA pick-and-place arm (inverse and forward kinematics, joint limits, joint or straight-line moves, quill lift, fault output when a point is out of reach). Edit / Run toggle, drag to move parts, property editor, tag panel; PLC and scene on one clock; layout export as STEP (each part a solid; **all 41 FC-1 solids load in OpenCASCADE with the right volumes; not yet opened in FreeCAD itself**) and as a FreeCAD macro (**not run in FreeCAD yet**). Fidelity Low: no tipping, friction or bounce; ideal sensors unless noise is set; box masses are placeholders (plastic 0.5 kg, metal 2 kg). The 3D shapes are simple stand-ins drawn by Axiom's own software renderer (no textures, no real device models); FC-1 now also has an encoder, a vision sensor and a scale wired to %IW1-%IW3.
- **System links and comms:** link map (solid = shared, dashed = live) and table, Modbus TCP server/client and Modbus RTU frames with CRC on a simulated RS-485 bus (OpenPLC address map), OPC UA server through asyncua (**tested with a real OPC UA client on localhost**; security: none), IO-Link process-data codec and a virtual 8-port master. open62541 and libmodbus are not used yet (pure-Python equivalents instead). Optional packages: `pip install .[plc]`.
- **FC-1 acceptance (simulation):** template uses Ladder, ST, SFC, IL and FBD; the PLC drives the scene, metal boxes are rejected by the pusher, plastic boxes are delivered by the arm, and the PLC counts match the bin counts (12-box batch, tested). Conveyor motor driver modelled as a Modbus RTU slave (RPM read every 100 ms); touchscreen set point over Modbus TCP (tested). E-stop here is a simulation of the logic only, **not a safety function**.

### Touchscreen, documents and part builder
- Touchscreen designer: reads and writes LVGL 9.4 XML (screens, globals.xml subjects and images), imports a picture and guesses button areas (each marked amber until you confirm it), edit with undo, Check finds unbound buttons and bad bindings. Simulate runs the XML events (set, increment, screen load, C callbacks logged) and feeds a simple DC motor model. Real motors: a serial line protocol ("M left 40") with a generated board-side C snippet and a STOP ALL button; only the user can connect it. Export writes the XML plus C glue that loads it and sends subject changes to motors.
- Documents and manufacturing: combined BOM (model parts + board footprints, filter by source, change marks against a saved revision), pick-and-place CSV, generated build instructions, A3 drawings with title block (exploded view with balloons, parts list and explode slider; three-view part drawings with overall dimensions) as PDF, SVG and DXF, assembly bodies as STEP. Every output records what it was built from and turns amber ("out of date") when the project changes.
- Part builder: part number decoding (STM32 naming rules, a small table of common parts including every RB-1 sensor) and datasheet PDF reading (package, size, pitch, supply range, bus, I2C address, pin table), every value with its source page and a Checked box. Builds a KiCad 8 symbol, an IPC-7351-style footprint (SOIC/TSSOP/HTSSOP/SSOP/MSOP, SOT-23, QFN/DFN/LGA, LQFP/TQFP, DIP, chip passives), a STEP body, an ngspice behaviour stub and an STM32 HAL driver stub (I2C, SPI, ADC or GPIO). Add to project is blocked until every flagged value is checked.
- Own STEP writer (planar B-rep, AP214). Checked by loading the files in OpenCASCADE through gmsh in the tests: volumes match.
- Part builder: datasheet reading works on PDFs with a text layer only (no OCR); pin tables are found only when printed as "number name description" rows; generated footprints are simplified, so KiCad's reviewed library footprint is used whenever the part's table names one. SPICE output is a behaviour stub, not a real model. Not yet reachable from the assistant or Ctrl K.

## Not working yet (this thread)
- KiCad's own editor is not yet hosted inside the window (phase 2); schematic/PCB editing is done in KiCad files, viewing and syncing in Axiom.
- FreeCAD's own 3D view and full feature set are not hosted yet; the CAD screen covers the parametric RB-1 chassis only. SolidWorks-class sketching, assemblies and drawings are not built.
- Virtual board uses QEMU: CPU and memory are faithful, motors, PWM timers, ADC and I2C sensors are not modelled yet (Renode board description planned).
- Live pin states: read from the STM32 GPIO registers at each debugger stop, and now also while the CPU runs through the hardware bench live link. Shown on a chip drawing (Hardware bench > Pins) and in the Circuit and PCB pin map. Tested against the fake target only; QEMU does not model STM32 GPIO. Not yet drawn on the KiCad schematic picture or the 3D board.
- Serial / USB CDC monitor: moved to Hardware bench > Comms (send box with line endings, hex view, RX/TX counters, plot of name=value numbers, log file). Tested through a loopback port.
- micro-ROS node template (cmd_vel in, wheel ticks out) is written; it builds only once the micro-ROS static library is added, which is not done yet.
- Device Bridge: top-bar switch list; the main board MCU can be switched virtual/real and the Firmware target follows (tested). Other parts join as their workspaces arrive.
- Co-simulation Run button: not built.

## Not working yet (circuit simulation and instruments)
- Circuit simulation: Xyce backend is written but not tested (Xyce is not installed in the cloud). Qucs-S is not used. Importing a KiCad schematic as a SPICE netlist needs kicad-cli and has not been tested. Probing is from the net/part list, not yet by clicking the schematic drawing. AC device currents are only saved by the batch backend.
- Virtual instruments: readings come from ngspice only; Renode, Hopsan and OpenPLC sources are not linked yet. Instrument measurements run on the UI thread (short pause on long transients). The panel testers use a built-in demo panel model, not yet the wiring workspace. Current limit of the supply is checked at the operating point only.
- Windows installer: now built in CI (see INSTALL.md); this line was out of date.

### Touchscreen, documents and part builder (limits)
- Touchscreen preview is drawn by Axiom from the XML, not by LVGL: fonts, themes, flex layout and animations are approximate. LVGL's own renderer (PC simulator) inside the window is not built yet. Real-motor link not tested against a board.
- Documents: drawings use bounding boxes from the model, not real CAD geometry (needs FreeCAD TechDraw); no XLSX yet (CSV only); Gerber and board STEP need kicad-cli, which is not installed in the cloud tests (reported as skipped). Wiring and terminal lists, firmware release pack and the test report are not built yet.
- Part builder: datasheet reading works on PDFs with a text layer only (no OCR); pin tables are found only when printed as "number name description" rows; generated footprints are simplified, so KiCad's reviewed library footprint is used whenever the part's table names one. SPICE output is a behaviour stub, not a real model. Not yet reachable from the assistant or Ctrl K.

## Other workspaces
All workspace threads are now merged into this branch (see the sections below for what each one really does).

## Electrical drawing and panel (tested headless)

- Wiring model: pages, devices with IEC 81346 style tags, terminals, wires with numbers, signals, sections and colours, cables, terminal strips. Saved as `wiring/wiring.json`.
- Lists: wire list, terminal list, cable list, bill of materials, PLC I/O list (also as CSV for the PLC workspace).
- Wire numbering (one number per potential) and rule checks: open terminals, more than 2 wires per screw, contacts without a coil, duplicate tags, duplicate PLC addresses, two signals shorted together, overfull cables, and a rough wire-size check after breakers. Checks are drawing rules only, not a cable sizing study or any certification.
- QElectroTech `.qet` files: read (0.200 format with terminal UUIDs and old format with numeric ids) and write (embedded simple symbols, conductors, terminal strips, cabinet layout page in QElectroTech's own 1 mm = 1 unit convention). Tested against QElectroTech's example files; not yet opened in QElectroTech itself. Wires between pages are kept in Axiom and carried by their signal name, because QElectroTech conductors cannot cross pages.
- Links: PCB connectors (J/P/X/CN parts) become wiring devices; sync adds parts, signals and PCB and PLC links to the System Model as one undo step; renaming a signal anywhere renames the wires.
- Panel layout: auto layout on DIN rails between wire ducts, door devices, fit and depth checks, rough cabinet heat estimate (stated limits, not IEC TR 60890), 2D view, simple 3D box view that turns, SVG and OBJ export, STEP through FreeCADCmd when installed (not run here).
- Workspace: page navigator, sheet, Lists, Checks, Panel 2D, Panel 3D tabs, inspector to edit devices, add devices and wires, live value overlay hook for co-simulation.

Not yet: drawing real IEC symbols (devices are boxes with terminals), dragging devices and wires with the mouse on the sheet, cross-page reference arrows in the .qet output, PDF printing, STEP models of real devices in the 3D view.

## Fluid power (tested headless)

- Brief reader: "50 t press, 300 mm stroke, 8 s cycle, two-hand start" style text to numbers.
- Hydraulic press sizing with every formula shown: bore and rod (ISO 3320 sizes), pressure, relief, pump flow and displacement, motor kW, valve size, tank, pipe diameters, expected cycle. Stated limits on every result.
- Hopsan `.hmf` model of the press (pump, relief, check valve, 4/3 valve, cylinder, ram) written and read; reads Hopsan's own example models. Runs through `hopsancli` when installed; **not run here** (Hopsan not installed in the cloud), so that path is untested.
- Axiom quick solver (Low fidelity, stated limits): one press cycle with pressure, position, force; meets the 50 t / 8 s brief in tests; valve can be driven by an outside controller (for PLC co-simulation later).
- Pneumatic cylinder sizing (ISO bores, air use) and quick simulation.
- Press to Electrical: solenoids, pressure sensor, limit switches, two-hand buttons, E-stop monitoring contact, PLC I/O, motor circuit, terminals; shared signals and PLC links in the System Model. Two-hand and E-stop are logic only; the real safety functions need certified devices and a qualified person.
- Workspace: Brief and sizing, Circuit, Simulate (plot), Pneumatics tabs; every run is kept with engine, fidelity and limits.

Not yet: ISO 1219 symbols and editing the circuit by drawing, OpenModelica, a real Hopsan run, PLC co-simulation (waits for the PLC workspace).

## Analysis: structural FEM, thermal and CFD (tested headless)

- Study-tree layout: studies with Part, Material, Fixtures, External loads (or Thermal loads), Mesh and Results; ribbon with New study, Add, Run (Ctrl R), Check mesh convergence, Stop. Colour result map with legend, view picker and click probe; residual/curve plot; results table with a hand-check column; solver log. Every edit is one undo step; studies are saved in `analysis/studies.json`, every run in `runs/analysis/` and in the model's run list with engine, fidelity and limits. The fixed "engineering estimate only, not a certification" line is always on screen.
- Meshing: Gmsh (box or STEP part, quadratic tets, Delaunay or Netgen algorithm; falls back to Delaunay when Gmsh has no Netgen) and a built-in structured hex mesher that needs no external program. Tested with Gmsh 4.12.
- Structural (CalculiX 2.21, tested for real): linear static with fixed and roller supports, force, pressure and gravity; displacement, von Mises, 99th-percentile stress, factor of safety on yield, mass. Cantilever check: deflection within 0.3 % and root stress within 1 % of beam theory. Warns when peak stress is an isolated spike (singularity or bad element).
- Thermal: steady conduction with heat power, convection and fixed temperature through CalculiX (tested for real; matches the series-resistance hand calculation within 0.1 %). Steady and transient heat through Elmer: mesh and case files are written and checked, but **ElmerSolver is not installed in the cloud, so a real Elmer run is untested**.
- CFD (OpenFOAM v1912 simpleFoam, tested for real): box domain (cabinet or duct) with inlet and outlet vents anywhere on its faces, laminar or k-omega SST picked from the Reynolds number, pressure drop, flow rate, peak speed, residuals and a mid-plane speed map. Mass balance checked in tests. Results are read from the written fields (OpenFOAM's function objects crash in the Ubuntu v1912 build).
- Limits enforced before a run: about 1.5 M FEM unknowns, 2 M thermal unknowns, 3 M CFD cells (memory estimates are rules of thumb, not measured). Solvers run in a child process with a memory cap (Linux: address-space limit, tested; Windows: Job Object, **untested on Windows**).
- Mesh convergence: three mesh levels, verdict in plain words, stored on the study. Studies on a STEP file turn "out of date" when the file changes.
- SU2 (second CFD engine for ducts): config and Gmsh mesh writer done; **SU2 itself not installed here, so untested**.

Not yet (Analysis): picking faces by clicking a 3D view (faces are chosen by name; STEP faces are named face_<n> by Gmsh), assemblies and contact, modal/buckling/fatigue, CFD with parts inside the cabinet (snappyHexMesh) and buoyancy/heat in CFD, live link to the CAD workspace's own model (it uses STEP files from `cad/`). CalculiX runs single-threaded on purpose: multi-threaded ccx 2.21 gave random wrong stresses in about 1 run in 10 during testing.

## Signal integrity and EMC (tested headless)

- Stack-up row (microstrip or stripline, height, Dk, copper, Df) and a net table filled from the project's signals (USB pairs at 90 Ω, CAN/RS-485 at 120 Ω, encoder/SPI/PWM at 50 Ω). Edits are undoable and saved in `si/checks.json`.
- Quick checks (closed-form, fidelity Low): impedance by Hammerstad-Jensen (microstrip) and Wheeler (stripline) with thickness correction, IPC-2141 differential, width needed for the target, delay, near-end crosstalk against a neighbour, and an eye diagram from a reflection (lattice) model with simplified masks for USB FS/HS, CAN, RS-485 and SPI. Masks are labelled as simplified, not the official compliance masks. Problems dock lists nets outside their band.
- Trace inductance: FastHenry2 input/output (files tested, **FastHenry2 not installed here, so a real run is untested**) with a closed-form fallback that is used when it is missing.
- Field solver: openEMS Python script for a microstrip line plus a victim trace (impedance over frequency, S11, S21, near- and far-end crosstalk), run in the background. **openEMS is not installed in the cloud, so the script has never been run**; it follows openEMS's MSL examples but may need fixes on first real use.
- S-parameters: Touchstone .sNp reader/writer (RI, MA, dB; uses scikit-rf when installed) and a plot of S11/S21.

Not yet (SI/EMC): board-level runs from the real PCB (gerber2ems), near-field emission maps, stripline in the field solver, FasterCap capacitance, eye diagrams with channel loss from S-parameters.

## Hardware link: real board, motors and ROS 2 (branch axiom-hardware, tested headless with fakes only)

**Nothing in this section has been run against a real probe, board, motor or ROS 2 install yet.** Every panel has a fake (fake OpenOCD, fake STM32 memory, fake motor board, in-app ROS bus) so it is testable in the cloud; the fake is always named on screen.

- Hardware bench: tabs under the Firmware editor. STOP ALL is in the app's top bar (every workspace), in the Firmware toolbar and in Motor test.
- Probe: USB scan recognises ST-LINK V1/V2/V2-1/V3, CMSIS-DAP (DAPLink, Raspberry Pi Debug Probe, NXP MCU-Link) and J-Link by USB id (pyusb if installed, else only probes with a COM port are seen). Pick a probe by serial number, Connect under reset, Test connection. OpenOCD failures are turned into plain advice: no probe (with the virtual-board fallback), USB driver, no target power, target not answering, flash protected (Axiom never unlocks by itself), ports busy, verify failed, missing scripts, wrong chip. Flash refuses to report success without OpenOCD's "Verified OK".
- Live watch: global variables read from the ELF symbol table (own reader, no toolchain needed; checked against a real Arm GCC build) or any address, read through OpenOCD's Tcl port while the CPU runs; types int/uint 8-64 and float/double; plot; CSV export. Limits shown: sampled values, multi-word values can tear, locals not readable while running, types are guessed from size (no DWARF yet).
- Registers: CMSIS-SVD reader (derivedFrom, bitOffset/lsb-msb/bitRange fields) plus a small built-in STM32F4 map (GPIO A-C, TIM2-4, RCC, USART2, ADC1). Drop the vendor .svd into firmware/ for every register. USART DR is not read (clear-on-read).
- Motor test: connect a serial port or the fake board, Arm (nothing moves before), per-motor sliders, ramp rate, duty cap, current limit (PC side and board side), latched faults, telemetry readouts and plot. Board side: generated C file with STOP first, a 500 ms watchdog, current limit and 20 Hz telemetry (compiles as C99; not run on a board). These are test aids, not a safety function.
- ROS 2: serial bridge turns /cmd_vel into wheel duties through the motor test (so limits and STOP ALL still apply; ROS cannot arm motors) and publishes /rb1/wheel_ticks and /odom from encoder ticks; wheel radius and track come from the robot model. Uses rclpy when ROS 2 is installed (**untested**), otherwise an in-app bus. micro-ROS: shows the agent command for the board's port; starting it from Axiom is not built.
- HIL compare: records the board's telemetry, runs the same duty through the motor model, and reports RMS difference, max, bias, R², lag and rise times against a tolerance; suggests a measured time constant but never changes the model by itself. Saved to runs/hil-*.json. Labelled as a comparison, not a validation.
- Not done yet: DWARF types and struct members in the live watch, SWO/ITM trace, RTT, pyOCD as a second backend, Microchip/NXP specifics beyond OpenOCD's target scripts, HIL for signals other than motor speed.
