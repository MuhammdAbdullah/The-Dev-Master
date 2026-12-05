# Progress

Last updated: 5 December 2026. Plain status of what works. "Tested headless" means it ran in automated tests on Linux without a screen. Nothing has been run on Windows with a real display yet.

## Works (tested headless, 40 tests pass)

### Shell and shared model
- Project folder with `project.axiom.json`: parts, signals (rename once, every view updates), MCU pin map, links, robot links/joints, runs.
- Undo/redo across workspaces, grouped steps (one Ctrl Z undoes a whole import or assistant change).
- Main window: menus, grouped rail, colour strip, breadcrumb, back/forward (Alt Left/Right), Ctrl 1-9, Ctrl Tab switcher, Ctrl M map, Ctrl K search, bottom dock (Console, Problems, Signals, Terminal), carried selection chip.
- Settings: theme, Pro/Field/Learn mode, layout preset, AI provider/model/key/offline/monthly limit, memory limits, engine discovery. Key kept in the OS keychain, never in files or logs.
- AI assistant panel (Ctrl J): preview (+ / ~ / ▲ and limits), Apply, one undo step, refuses hardware actions. Official Anthropic SDK, user's own key.
- Project hub: brief, readiness table, engine status, Robot buggy RB-1 template.

### Robot buggy vertical
- **Circuit and PCB (KiCad):** reads and writes `.kicad_sch` / `.kicad_pcb` (KiCad 6-9 formats), imports symbols and net labels into the model, writes value/footprint changes and signal renames back into the schematic, creates new KiCad projects, 2D board view, pin map. ERC, DRC, Gerber/drill and STEP export through `kicad-cli` (code and error handling tested; **kicad-cli itself not installed in the cloud, so real ERC/DRC runs are untested**).
- **Firmware and MCU:** starter STM32 project with `pins.h` generated from the schematic pin map, build with Arm GCC (tested for real), **real GDB debugging on a virtual STM32 (QEMU): breakpoints, step into/over/return, call stack, live expressions, registers (tested for real)**. OpenOCD flash/verify and GDB server for ST-LINK, CMSIS-DAP, J-Link: command lines and Tcl protocol tested; **flashing a real board is untested (no hardware here)**.
- **Mechanical CAD:** parametric RB-1 chassis (every dimension editable), STEP and STL export, mass, centre of mass and inertia from the material (tested with OpenCASCADE; volume matches the hand calculation). PCB placed on standoffs from its outline; hole-fit sync check. FreeCAD path (`freecad_host.py`, saves a parametric .FCStd) is written but **untested: FreeCAD is not installed in the cloud**.
- **Robotics:** URDF generated from the model (CAD mass, inertia and mesh, wheel joints, Gazebo Harmonic diff-drive plugin), passes `check_urdf` (urdfdom, tested for real). ROS 2 package with launch file for Gazebo. **Launching ROS 2 / Gazebo is untested (not installed here).**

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
- Live pin states: read from the STM32 GPIO registers whenever the debugger stops and shown in the Circuit and PCB pin map (register maths tested; QEMU does not model STM32 GPIO, so on the virtual board they read 0; on a real board they should work but are untested). Not yet drawn on the schematic picture or the 3D board.
- Serial / USB CDC monitor with logging and number extraction works (tested through a loopback port); plotting comes with the Virtual instruments workspace.
- micro-ROS node template (cmd_vel in, wheel ticks out) is written; it builds only once the micro-ROS static library is added, which is not done yet.
- Device Bridge: top-bar switch list; the main board MCU can be switched virtual/real and the Firmware target follows (tested). Other parts join as their workspaces arrive.
- Co-simulation Run button: not built.
- No Windows installer yet; run from source.

### Touchscreen, documents and part builder (limits)
- Touchscreen preview is drawn by Axiom from the XML, not by LVGL: fonts, themes, flex layout and animations are approximate. LVGL's own renderer (PC simulator) inside the window is not built yet. Real-motor link not tested against a board.
- Documents: drawings use bounding boxes from the model, not real CAD geometry (needs FreeCAD TechDraw); no XLSX yet (CSV only); Gerber and board STEP need kicad-cli, which is not installed in the cloud tests (reported as skipped). Wiring and terminal lists, firmware release pack and the test report are not built yet.
- Part builder: datasheet reading works on PDFs with a text layer only (no OCR); pin tables are found only when printed as "number name description" rows; generated footprints are simplified, so KiCad's reviewed library footprint is used whenever the part's table names one. SPICE output is a behaviour stub, not a real model. Not yet reachable from the assistant or Ctrl K.

## Other workspaces
Being built in parallel on their own branches (circuit simulation and instruments; PLC, factory and comms; electrical drawing and fluid power; analysis and SI/EMC). They show an honest "not built yet" page until merged.
