# Axiom Studio user guide

For version 0.1.0 (early build), 5 December 2026.

Axiom Studio is one Windows program for designing, simulating and building a machine: circuit and PCB, firmware, touchscreen, wiring, PLC, fluid power, CAD, analysis and robotics, all in one project. You open one window and never need another program.

**Please read first.** This is an early build. Every workspace opens and passes its automated tests, but nobody has used it on a real Windows screen or with real hardware yet. Expect rough edges. Every simulated number is an engineering estimate, shown with the engine and its limits. Nothing in the app is a safety or compliance certificate. The E-stop and two-hand logic in the samples are simulations only, not safety functions.

## 1. Install

1. On GitHub, open the repository's **Releases** page and the **Axiom Studio (latest build)** pre-release (tag `axiom-studio-latest`). You must be signed in, because the repository is private.
2. Download `AxiomStudio-Setup-0.1.0.exe` (about 520 MB) and run it. Windows SmartScreen will warn that the publisher is unknown, because the installer is not signed: choose **More info**, then **Run anyway**.
3. Start **Axiom Studio** from the Start menu.

The installer includes ngspice, the Arm GCC compiler and GDB debugger, OpenOCD, QEMU, sigrok-cli, OpenCASCADE, Gmsh, Snap7 and OPC UA support. Some engines are not bundled yet (KiCad, FreeCAD, ROS 2, CalculiX, OpenFOAM and others). [INSTALL.md](../INSTALL.md) lists them, where to get them and how to run from source instead.

## 2. First steps

1. **Settings** (gear at the bottom of the left strip, or Ctrl+,). Check the **Engines** list to see what was found. Pick your mode: **Pro** (dense, keyboard first), **Field** (larger controls) or **Learn** (for students). Pick light or dark theme. By default each workspace uses a theme close to the tool it follows (for example light grey for CAD, dark for PCB); Settings can switch that off for one theme everywhere.
2. **AI key (optional).** Paste your own Anthropic API key in Settings to use the assistant. It is kept in Windows Credential Manager, never in project files. Set a monthly cost limit there too.
3. **New project** (Ctrl+N) makes a project folder. **Open** (Ctrl+O) and **Save** (Ctrl+S) work as usual.
4. **Move around.** The slim strip on the left shows the hub, the workspace you are in, related workspaces and recent ones. **All** shows every workspace. You can also press Ctrl+Tab (switcher, type to filter), Ctrl+1 to Ctrl+9 (first nine workspaces), Ctrl+M (map of how workspaces connect), Ctrl+K (search), Alt+Left and Alt+Right (back and forward).
5. **Undo** is Ctrl+Z and works across workspaces. A whole template load or assistant change is one undo step.
6. **Bottom dock:** Console (what happened), Problems (errors and warnings, click to jump), Signals, Terminal.
7. **Assistant:** Ctrl+J opens it at the bottom right. It shows every change as a preview first; nothing changes until you press **Apply**, and Ctrl+Z undoes it all. It never flashes a board, downloads to a PLC or starts a motor.

## 3. The two sample projects

### Robot buggy RB-1

1. Open the **Project hub** and press **Load template: Robot buggy RB-1**.
2. Go to **Circuit and PCB** to see the parts, signals and pin map. The template has no drawn KiCad schematic yet; open your own KiCad files there when you have them. **Firmware and MCU** shows a starter STM32 project whose `pins.h` comes from that pin map: press Build, then Debug to step through it on the virtual STM32 board.
3. **Mechanical CAD** shows the parametric chassis. Change a dimension and Rebuild. Mass and inertia update.
4. **Robotics** writes the URDF and a ROS 2 package from the CAD model.
5. **Circuit simulation** has the RB-1 motor driver example.

The part numbers and wheel size in this template are placeholders until you confirm your real parts.

### Factory test cell FC-1

1. Open **PLC programming** (or **Factory scene**) and press **Load FC-1 template**.
2. The PLC program uses all five IEC 61131-3 languages. Press Run: the PLC drives the conveyor, the pusher rejects metal boxes and the arm delivers plastic ones. Counts in the PLC match the bins.
3. **System links and comms** shows how the PLC, motor driver (Modbus RTU), touchscreen (Modbus TCP) and OPC UA server connect.

## 4. Each workspace in plain words

| Workspace | What you do there | Good to know |
|---|---|---|
| **Project hub** | Write the project brief, load a template, see which steps are ready and which engines were found. | — |
| **Circuit and PCB** | Open KiCad schematic and board files, see parts, nets and the pin map, run ERC and DRC, export Gerbers and STEP. | Drawing schematics and laying out boards is still done in KiCad files; an editor inside Axiom is being built. ERC/DRC/exports need KiCad installed. |
| **Circuit simulation** | Type or load a netlist, pick an analysis (operating point, DC sweep, AC, transient, noise and more), Run, then click nets to plot them. Use cursors and measurements, sweep a value, run Monte Carlo, compare with the last run. | Works like LTspice, but with a netlist instead of a drawn schematic for now. |
| **Firmware and MCU** | Write C code for STM32, Build, Debug on the virtual board or a real board: breakpoints, stepping, variables, registers, serial monitor. | Real-board flashing needs an ST-LINK or similar probe and has not been tried yet. |
| **Touchscreen designer** | Import a picture of a screen or LVGL XML, confirm the guessed buttons, bind them to signals, Simulate by clicking, export XML and C code. | The preview is close to, but not exactly, what LVGL draws. |
| **Signal integrity and EMC** | Set the board stack-up, pick nets, check impedance, crosstalk and an eye diagram. | Quick formulas; the openEMS field solver needs openEMS installed. Not a compliance test. |
| **Electrical drawing and panel** | Build wiring pages, devices, terminals and cables; get wire, terminal and I/O lists; run rule checks; lay out the panel in 2D and 3D; export to QElectroTech. | Devices are drawn as boxes for now, not IEC symbols. |
| **PLC programming** | Write programs in Ladder, ST, FBD, SFC or IL, edit tags, Run the simulator, watch values live, force I/O, export PLCopen XML for other tools. | Ctrl+F7 compiles, Ins adds a network, F2 renames a tag. Real PLCs: live tags only; downloading a program needs the maker's software. |
| **Fluid power** | Type a brief such as "50 t press, 300 mm stroke, 8 s cycle", get the sizes with formulas, simulate a cycle, size pneumatic cylinders, send the I/O to Electrical. | Hopsan runs only if installed; the built-in solver always works. |
| **Factory scene** | Place conveyors, sensors, pushers, bins and an arm in 2D or straight in 3D; switch Edit/Run; the PLC drives it. 3D view on the Panda3D game engine with real rigid-body physics (boxes fall, tip and stack). Camera: right-drag turn, middle-drag pan, wheel zoom, C changes mode (orbit, fly, walk, follow box), W A S D move, X x-ray, 1-4 bookmarks (Ctrl+1-4 to save, Page Up/Down to step through them). Edit: drag parts from the palette into 3D, R rotate, Shift+Page Up/Down level, Ctrl+C/V/D, Delete, Ctrl+Z/Y. | Fidelity Medium with physics (placeholder friction values, stand-in shapes); untick Physics for the faster 2D model (Low). |
| **System links and comms** | See every link between workspaces; run Modbus TCP/RTU, OPC UA and IO-Link. | OPC UA has no security setting yet. |
| **Mechanical CAD** | Edit the chassis parameters, sketch lines, rectangles and circles, extrude, see mass properties, export STEP/STL. | Many SolidWorks-style tools are shown greyed out and marked Planned; the Roadmap pane lists them. |
| **Analysis** | Make a study (static, thermal or CFD), set material, supports and loads, mesh, Run, read the colour map, check mesh convergence. | Needs CalculiX (and OpenFOAM for CFD) installed. Results are estimates with limits shown. |
| **Robotics** | Generate URDF and a ROS 2 package from the CAD model. | ROS 2 and Gazebo are not launched from inside Axiom yet. |
| **Virtual instruments** | Drag a net onto the multimeter, scope, clamp or logic analyser; use the generator and power supply; test a panel with the insulation and multifunction tester. | Readings come from the circuit simulation; each shows its limits. |
| **Documents and manufacturing** | Get the combined BOM, pick-and-place file, build steps, drawings (PDF, SVG, DXF) and an exploded view; export STEP. | Outputs turn amber when the project changes, until you rebuild them. |
| **Part builder** | Type a part number or load a datasheet PDF, tick each value you have checked, then build symbol, footprint, 3D body, SPICE stub and driver stub. | Always compare the footprint with the datasheet before ordering boards. |

## 5. When something goes wrong

- Look at the **Problems** tab first: it says what failed and where.
- If an engine is missing, Settings shows it as not found; install it (see INSTALL.md) or point Settings at it.
- Report issues with the Console text and what you clicked.
