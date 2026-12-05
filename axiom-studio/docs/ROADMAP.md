# Axiom Studio roadmap

Last updated: 5 December 2026. What is left, in the order it should be done. Status of what exists today is in [PROJECT_STATUS.md](PROJECT_STATUS.md).

The goal: one Windows app where both acceptance projects (Robot buggy RB-1 and Factory test cell FC-1) are built end to end, in simulation and on real hardware, with no other program opened.

## What we need from you

These block real-world testing. Nothing on this list can be done from the cloud.

| # | What | Why | Unblocks |
|---|---|---|---|
| 1 | **Your hardware list with exact part numbers**: STM32 board(s), Microchip PIC and NXP boards, debug probe (ST-LINK V2/V3, J-Link or CMSIS-DAP), motors and drivers, sensors | Firmware, probe, motor test and Part builder are only tested against fakes | Steps 3, 4, 9 |
| 2 | **Try the installer on your PC** (Releases, `axiom-studio-latest`) and send screenshots or problems | Nobody has used the app on a real Windows screen | Step 2 |
| 3 | **Debug probe plugged in** with a board, for a first flash and debug session | OpenOCD flashing is untested | Step 3 |
| 4 | **PLC model(s)** you will test with (Siemens S7-1200/1500, Allen-Bradley, Mitsubishi, Omron, or an OpenPLC board) and its IP address | Live tags tested only against fakes and a local Snap7 server | Step 5 |
| 5 | **Your Anthropic API key**, entered in Settings (never sent to us or saved in files) | The assistant has never talked to the real Claude | Step 6 |
| 6 | **RB-1 details**: wheel size, battery, and which distance, line and IMU sensors (template uses placeholders: STM32F411CEU6, DRV8833 x2, VL53L1X, ICM-42688-P, TCRT5000 x2, 43 mm wheels) | Template accuracy | Step 9 |
| 7 | **FC-1 details**: conveyor length, robot arm type, PLC for the real test | Template accuracy | Step 9 |
| 8 | **Your graphics card and CPU** (32 GB RAM noted; "3090 8 GB" needs checking, a real RTX 3090 has 24 GB) | Performance targets | Step 10 |
| 9 | **Which fieldbuses** after Modbus, OPC UA and IO-Link (EtherCAT, PROFINET, CANopen?) | Scope of System links | Later |
| 10 | **Merge the open pull requests** #6, #7, #8, #9 when you are happy (or tell us to) | They are tested on their branches but not in the main build | Step 1 |

## Order of work

1. **Merge the finished branches.** PRs #6 (hardware bench), #7 (factory 3D, OpenPLC download, board PLC, Hardware Link), #8 (assistant tools), #9 (shortcuts) into `axiom-studio`; re-run Linux and Windows CI; rebuild the installer.
2. **Windows on a real screen.** Fix what you report from step "Try the installer". Fix the QEMU debug port and sigrok-cli DLL on Windows. Test the 16 GB memory cap (Job Object) on Windows.
3. **Real board.** First flash and debug over USB with your probe; live watch, pins and serial monitor on the real board; then motor test with your motors and drivers.
4. **One installer, nothing else to install.** Bundle KiCad, FreeCAD, CalculiX, Elmer, OpenFOAM, SU2, openEMS, FastHenry2, Hopsan, MatIEC, OpenPLC runtime, Renode, SDCC, Xyce and ROS 2 / Gazebo / MoveIt 2 (thread `axiom-packaging`), and get each one running inside Axiom (thread `axiom-solvers`).
5. **Real PLC.** Live tags on your PLC; Hardware Link with simulation, HIL and monitor modes; OpenPLC download to a real board.
6. **Assistant with your key.** Check real answers in every workspace; tune its tools.
7. **Editors inside Axiom (the biggest gap).**
   - Circuit and PCB: Altium-style schematic and PCB editor (thread `axiom-pcb-editor`), then live two-way PCB to CAD sync.
   - Circuit simulation: drawn schematic with click-to-probe.
   - Mechanical CAD, in the order of `cad_todo.md`: constraints solver, fillet and chamfer, hole tool, patterns, revolve/sweep/loft, reference geometry, then assemblies with mates and interference, real drawings with sections (thread `axiom-cad-asm`), then sheet metal, weldments and surfaces.
   - Electrical: IEC symbols, drawing wires with the mouse, PDF printing.
   - Fluid power: ISO 1219 circuit drawing.
   - PLC: device tree and hardware configuration view.
8. **Co-simulation Run button.** One clock for SPICE, virtual MCU, PLC, fluid, factory and HMI; Device Bridge for every part, one at a time.
9. **Acceptance projects end to end.** RB-1: real board, ROS 2 and Gazebo running from Axiom, Nav2 to a goal, line following. FC-1: real PLC, real motor driver, MoveIt 2 arm, operator touchscreen.
10. **Polish.** Per-workspace themes (asked for, not built), Learn mode lessons, Field mode large controls, performance on your PC, remaining Documents outputs (XLSX, wiring pack, firmware release, test report), Part builder OCR, Renode and Gazebo models.

## Items carried from each workspace

| Workspace | Remaining |
|---|---|
| Project hub | Brief assistant (plain words to project) |
| Circuit and PCB | Editor inside Axiom; KiCad files written for RB-1; PCB-CAD live sync |
| Circuit simulation | Drawn schematic, click to probe, Xyce test, KiCad schematic import |
| Firmware and MCU | Real board; Renode peripherals; PIC (SDCC) and NXP; syntax colouring; micro-ROS library |
| Touchscreen | LVGL's own renderer in the window; STOP ALL link to the real-motor path |
| Signal integrity and EMC | Run openEMS and FastHenry2; board-level runs from Gerbers; near-field maps |
| Electrical | IEC symbols, mouse drawing, PDF, real device 3D models |
| PLC | Real PLC; device tree; retentive memory; IL backward jumps; SFC macro steps |
| Fluid power | Hopsan run; ISO 1219 drawing; PLC co-simulation |
| Factory scene | Merge 3D view (PR #7); FreeCAD macro run |
| System links | open62541 and libmodbus; OPC UA security; more fieldbuses |
| Mechanical CAD | 35 planned tools (see `cad_todo.md`); FreeCAD hosting |
| Analysis | Elmer and SU2 runs; face picking in 3D; assemblies and contact; modal, buckling, fatigue |
| Robotics | Launch ROS 2 / Gazebo / MoveIt 2 inside Axiom; Nav2 |
| Virtual instruments | Readings from Renode, Hopsan and OpenPLC; panel testers on the real wiring model |
| Documents | Real CAD geometry in drawings (TechDraw); XLSX; wiring pack; firmware release; test report |
| Part builder | OCR; Renode model; Gazebo sensor plugin; reach from the assistant and Ctrl K |
