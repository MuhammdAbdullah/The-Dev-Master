# Axiom Studio roadmap

Last updated: 6 December 2026. What is left, in the order it should be done. Status of what exists today is in [PROJECT_STATUS.md](PROJECT_STATUS.md).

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
| 10 | **Review the docs pull request** #10 | Keeps these pages in the main build | — |

## Order of work

1. **Check the merged build.** PRs #6 to #9 and per-workspace themes are now in `axiom-studio`; confirm Linux and Windows CI pass and the installer rebuilds.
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
10. **Polish.** Learn mode lessons, Field mode large controls, performance on your PC, remaining Documents outputs (XLSX, wiring pack, firmware release, test report), Part builder OCR, Renode and Gazebo models.

## Gaps against the paid reference tools (added 6 December 2026)

A feature-by-feature review of LTspice, Altium Designer, SOLIDWORKS, Factory I/O, EPLAN Electric P8, TIA Portal and Automation Studio, plus the minor everyday features they all share, is in [PAID_TOOL_GAPS.md](PAID_TOOL_GAPS.md), with the open-source engine for each feature, Axiom's status and the cross-tool links (PCB to CAD, electrical to PLC, PLC to factory). Its to-do list, most used first:

- **Tier 1 (daily):** simulate from the drawn schematic with click-to-probe; sketch constraint solver and 3D picking; merge open CAD PRs 13, 14, 21-26; IEC symbols, mouse wiring and cross-references in Electrical; electrical PDF with terminal and cable diagrams; push-and-shove routing, diff pairs, length tuning; PLC device tree from GSDML; PLC cross-reference, DB/OB/UDT model and libraries; more factory parts; 10 ready training scenes; ISO 1219 fluid drawing with animated simulation; editor basics (copy/paste, find and replace, autosave, recent files); print and linked PDF; on-screen measuring; Problems list that jumps to the object; multi-select properties panel and unit switch.
- **Tier 2 (weekly):** live two-way PCB-CAD sync with IDX/IDF export; AutomationML and PLCopen XML exchange; co-simulation Run button with FMI import; sweep, loft, reference geometry, configurations; sheet metal; schematic hierarchy, buses, variants; ODB++, IPC-2581, output jobs; electrical macros; factory physics and failure injection; HMI alarms, trends, recipes; switching-supply efficiency tools; modal, buckling, fatigue on real CAD bodies; relay logic simulated with fluid and PLC; shared failure injection; fluid component catalogues; cross-probe and highlight across views; library favourites, report templates, XLSX; annotations and redlines; per-tool quick wins.
- **Tier 3 (specialist):** Git-based revisions and compare; weldments, surfaces, threads; 3D panel wire routing and NC data; harness and multi-board; PLC unit tests, trace, diagnostics; motion technology objects; design importers; translation and change of standard; rendering, CAM, tolerance stack-up; factory SDK and PLCSIM Advanced link; manifold blocks, fittings and mobile hydraulics; P&ID, block diagrams and multibody dynamics; FMEA and interactive manuals; pack and go, custom properties, settings import/export, ribbon layouts, interface language; gestures, bookmarks, split windows, macro recorder; read-only viewer.
- **Not planned:** downloading into Siemens, Rockwell, Mitsubishi or Omron CPUs (vendor tools only), certified safety programs, encrypted vendor SPICE models.

### Factory 3D plan (Factory I/O depth)

Engine chosen: **Panda3D 1.10 (BSD-3) with its built-in Bullet physics (zlib)**. It is a pip package, runs inside Axiom's own Factory screen (rendered off-screen and shown in the Qt view), needs no second app, and keeps physics and PLC in one process on one clock. Godot 4.6 (MIT, Jolt physics, new LibGodot embedding) was the other strong option; it was not chosen because embedding needs a custom C++ host and a second scene format, and Qt Quick 3D has no physics of its own. Items 1, 3, 4 and 5 are built (Cloud; Win CI pending; Win PC untested), item 2 is partly built. Full plan: "Factory 3D in depth" in [PAID_TOOL_GAPS.md](PAID_TOOL_GAPS.md). Order:

1. ~~GPU renderer~~ Built on Panda3D: lighting, shadow map, moving belt texture, x-ray.
2. 3D scene model: part levels and full 3D box poses built; free rotation (not just quarter turns) still to do.
3. ~~Edit in 3D~~ Built: drag from the palette, grid and conveyor-end snapping, rotate, levels, copy/paste, undo. Gizmo and multi-select still to do.
4. ~~Camera modes~~ Built: orbit, fly, walk, follow box, bookmarks, x-ray. Per-part hide still to do.
5. ~~Rigid-body physics~~ Built: Bullet stepped inside each PLC tick; tipping, stacking, belt friction; FC-1 sorts all 12 boxes.
6. Real part models drawn in Axiom CAD, exported as glTF.
7. Heavy-load parts (rollers, curves, chain transfer, turntable).
8. Light-load parts (curved and inclined belts, gates, sorters, aligners).
9. Items (3 box sizes, pallets, raw material, lids and bases).
10. Raycast sensors incl. light array, retroreflective and RFID, with noise and delay options.
11. Drives with speed ramps, servo positioning, current readout.
12. Stations: machining centre, elevator, XYZ pick and place, palletizer, stacker crane, assembler; URDF arms with MoveIt 2.
13. Process parts: tank, valves, level and flow.
14. Operator and warning devices in 3D, HMI panel in the scene.
15. Walkways and safety fences, safety door.
16. Failure injection.
17. 20 ready training scenes with checks (Learn mode).
18. Run controls: step, time scale, counters, record and replay.
19. Drivers: PLCSIM Advanced via OPC UA, EtherNet/IP adapter (OpENer), PROFINET device (p-net), ADS, USB I/O.
20. SDK and local REST API; glTF scene export and video capture; VR through OpenXR later.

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
| Factory scene | Factory 3D plan items 6 to 20 (real part models, more parts, scenes, failures); gizmo, multi-select, free rotation; Win PC check of the game view; FreeCAD macro run |
| System links | open62541 and libmodbus; OPC UA security; more fieldbuses |
| Mechanical CAD | 35 planned tools (see `cad_todo.md`); FreeCAD hosting |
| Analysis | Elmer and SU2 runs; face picking in 3D; assemblies and contact; modal, buckling, fatigue |
| Robotics | Launch ROS 2 / Gazebo / MoveIt 2 inside Axiom; Nav2 |
| Virtual instruments | Readings from Renode, Hopsan and OpenPLC; panel testers on the real wiring model |
| Documents | Real CAD geometry in drawings (TechDraw); XLSX; wiring pack; firmware release; test report |
| Part builder | OCR; Renode model; Gazebo sensor plugin; reach from the assistant and Ctrl K |
