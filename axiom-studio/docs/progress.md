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

### Factory cell vertical: PLC, factory scene, system links (branch axiom-plc-factory)
- **PLC programming:** all five IEC 61131-3 languages. Structured Text runs on Axiom's own runtime (types with integer wrap, IF/CASE/FOR/WHILE/REPEAT, arrays, user FUNCTIONs and FUNCTION_BLOCKs, TON/TOF/TP, CTU/CTD/CTUD, R_TRIG/F_TRIG, SR/RS, standard functions, watchdog). Ladder, FBD, SFC and IL are translated to ST. Tag table with direct addresses (%IX, %QX, %IW, %QW, %MW), tasks with their own intervals, scan cycle on a simulated clock, forcing, online monitor values and green power flow in the ladder view, Ctrl+F7 compile, Ins new network, F2 rename tag (also renames the shared signal). PLCopen XML (TC6 v2.01) export and import with round trip. **MatIEC compiles the generated program to C (tested for real with MatIEC built from the repo).**
- **Limits (PLC):** simulated clock, not real-time; IL supports forward jumps only; SFC has no macro steps; LD/FBD drawings are logical (no free placement), edited through the palette or as text; no retentive memory across restarts. Downloading to OpenPLC runtime or to an STM32/PIC/NXP board is **not built yet**.
- **PLC brands (live tags only, no program download, which needs the vendor software):** Siemens S7 through python-snap7 (**tested against a real Snap7 server on localhost**), Allen-Bradley through pycomm3, Mitsubishi MC protocol 3E and Omron FINS/TCP (own clients, **tested against fake PLCs only**). **No real PLC tested yet.**
- **Factory scene:** top-down 2D cell with belt conveyors (end stop, run and speed tags), emitter, photo-eyes, inductive proximity sensor, pneumatic pusher with reed switches, bins, stack light, panel buttons (NC stop and latching E-stop) and a two-link pick-and-place arm; Edit / Run toggle, drag to move parts, property editor, tag panel; PLC and scene on one clock; layout export as a FreeCAD macro (simple solids; **not run in FreeCAD yet**). Fidelity Low: no tipping, friction or bounce; ideal sensors. 3D view not built.
- **System links and comms:** link map (solid = shared, dashed = live) and table, Modbus TCP server/client and Modbus RTU frames with CRC on a simulated RS-485 bus (OpenPLC address map), OPC UA server through asyncua (**tested with a real OPC UA client on localhost**; security: none), IO-Link process-data codec and a virtual 8-port master. open62541 and libmodbus are not used yet (pure-Python equivalents instead). Optional packages: `pip install .[plc]`.
- **FC-1 acceptance (simulation):** template uses Ladder, ST, SFC, IL and FBD; the PLC drives the scene, metal boxes are rejected by the pusher, plastic boxes are delivered by the arm, and the PLC counts match the bin counts (12-box batch, tested). Conveyor motor driver modelled as a Modbus RTU slave (RPM read every 100 ms); touchscreen set point over Modbus TCP (tested). E-stop here is a simulation of the logic only, **not a safety function**.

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
Being built in parallel on their own branches (circuit simulation and instruments; electrical drawing and fluid power; analysis and SI/EMC; touchscreen, documents and part builder). They show an honest "not built yet" page until merged.
