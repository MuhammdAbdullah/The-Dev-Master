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

## Other workspaces
Being built in parallel on their own branches (circuit simulation and instruments; PLC, factory and comms; electrical drawing and fluid power; analysis and SI/EMC; touchscreen, documents and part builder). They show an honest "not built yet" page until merged.
