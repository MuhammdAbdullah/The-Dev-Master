# The Dev Master App

Source code of open-source engineering, automation and general-purpose programs, collected into one repository with one folder per program.

Each folder is a snapshot (shallow clone, latest commit of the default branch, taken 5 December 2026) of the program's official source repository. Git history and git submodules were not included. Every folder keeps the program's original LICENSE / COPYING files, and each program remains under its own license.

## Programs

| Folder | Program | Use | Upstream source | Snapshot commit | License |
|---|---|---|---|---|---|
| [QElectroTech](QElectroTech) | QElectroTech | Electrical control schematics | https://github.com/qelectrotech/qelectrotech-source-mirror | `f9501660` | GPL-2.0-or-later |
| [OpenPLC-Editor](OpenPLC-Editor) | OpenPLC Editor | PLC programming | https://github.com/Autonomy-Logic/openplc-editor | `cc4b3bf8` | GPL-3.0 |
| [Hopsan](Hopsan) | Hopsan | Hydraulic and pneumatic simulation | https://github.com/Hopsan/hopsan | `8c1626af` | Apache-2.0 and GPL-3.0 (see LICENSE files) |
| [Open-Industry-Project](Open-Industry-Project) | Open Industry Project | Factory simulation | https://github.com/Open-Industry-Project/Open-Industry-Project | `6d81e0bb` | MIT |
| [KiCad](KiCad) | KiCad | Circuit and PCB design | https://gitlab.com/kicad/code/kicad | `27bc6152` | GPL-3.0-or-later (some parts under other licenses, see LICENSE.README) |
| [FreeCAD](FreeCAD) | FreeCAD | 3D CAD and technical drawings | https://github.com/FreeCAD/FreeCAD | `8c0b399d` | LGPL-2.1-or-later |
| [LibreOffice](LibreOffice) | LibreOffice | Office documents and spreadsheets | https://git.libreoffice.org/core (GitHub mirror: https://github.com/LibreOffice/core) | `73fe75ee` | MPL-2.0 (parts LGPL-3.0-or-later) |
| [GIMP](GIMP) | GIMP | Image editing | https://gitlab.gnome.org/GNOME/gimp (GitHub mirror: https://github.com/GNOME/gimp) | `d0676bb2` | GPL-3.0-or-later (libraries LGPL-3.0-or-later) |
| [Mindustry](Mindustry) | Mindustry | Factory-building game | https://github.com/Anuken/Mindustry | `19a0f40d` | GPL-3.0 |
| [ngspice](ngspice) | ngspice | SPICE circuit simulation (LTspice alternative) | https://ngspice.sourceforge.io (git: https://sourceforge.net/p/ngspice/ngspice/) | release 47 source tarball | Modified BSD, with parts under other licenses (see COPYING) |
| [Xyce](Xyce) | Xyce | Parallel SPICE-compatible circuit simulation (LTspice alternative) | https://github.com/Xyce/Xyce | `369a7be8` | GPL-3.0-or-later |
| [Qucs-S](Qucs-S) | Qucs-S | Circuit simulator GUI for ngspice/Xyce (LTspice alternative) | https://github.com/ra3xdh/qucs_s | `8547af3d` | GPL-2.0-or-later |

## Microcontroller simulation (Proteus-style: run your firmware on a simulated board)

Proteus itself is closed source. These open-source tools cover the same ground: draw a circuit with a microcontroller and run real compiled firmware on it, or simulate a custom board.

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Microcontroller-Simulation/SimulIDE](Microcontroller-Simulation/SimulIDE) | SimulIDE | Draw circuits and run AVR, PIC and Arduino firmware inside them (closest to Proteus) | https://github.com/eeTools/SimulIDE-dev | `77bd6ce5` | GPL-3.0 |
| [Microcontroller-Simulation/Renode](Microcontroller-Simulation/Renode) | Renode | Simulate STM32, NXP and custom microcontroller boards running unmodified firmware | https://github.com/renode/renode | `9832d72f` | MIT |
| [Microcontroller-Simulation/QEMU](Microcontroller-Simulation/QEMU) | QEMU | Machine emulator with STM32 and NXP Cortex-M machines | https://github.com/qemu/qemu | `1774f220` | GPL-2.0 (parts other licenses, see COPYING/LICENSE) |

## Microcontroller compilers and vendor SDKs (STM32, Microchip, NXP)

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Microcontroller-Toolchains/Arm-GNU-Toolchain/gcc](Microcontroller-Toolchains/Arm-GNU-Toolchain/gcc) | GCC 15.2.0 | C/C++ compiler; build as `arm-none-eabi` for STM32 and NXP Cortex-M | https://gcc.gnu.org (mirror: https://github.com/gcc-mirror/gcc, branch releases/gcc-15.2.0) | `5115c7e4` | GPL-3.0-or-later with GCC Runtime Library Exception |
| [Microcontroller-Toolchains/Arm-GNU-Toolchain/newlib-cygwin](Microcontroller-Toolchains/Arm-GNU-Toolchain/newlib-cygwin) | newlib 4.6.0 | C library for embedded targets | https://sourceware.org/newlib (mirror: https://github.com/cygwin/cygwin, tag newlib-4.6.0) | `8ba4275b` | Various free licenses (see COPYING.NEWLIB) |
| [Microcontroller-Toolchains/SDCC](Microcontroller-Toolchains/SDCC) | SDCC 4.6.0 | Small Device C Compiler; supports Microchip PIC14/PIC16, 8051, STM8 and more | https://sdcc.sourceforge.net | 4.6.0 release source | GPL-2.0-or-later (libraries with exceptions, see COPYING) |
| [Microcontroller-Toolchains/STM32-Drivers](Microcontroller-Toolchains/STM32-Drivers) | STM32 CMSIS device + HAL drivers | Official ST register headers, startup files and HAL drivers for C0, F0-F7, G0, G4, H5, H7, L0-L5, U0, U5, WB and WL series | https://github.com/STMicroelectronics (cmsis_device_xx and stm32xxxx_hal_driver repos) | latest of each repo | CMSIS device: Apache-2.0; HAL: BSD-3-Clause |
| [Microcontroller-Toolchains/ARM-CMSIS](Microcontroller-Toolchains/ARM-CMSIS) | Arm CMSIS 6 | Cortex-M core headers used by STM32 and NXP code | https://github.com/ARM-software/CMSIS_6 | `a35b6f64` | Apache-2.0 |
| [Microcontroller-Toolchains/NXP-MCUXpresso-SDK](Microcontroller-Toolchains/NXP-MCUXpresso-SDK) | NXP MCUXpresso SDK | Official NXP drivers, device files and board support | https://github.com/nxp-mcuxpresso/mcux-sdk | `8a289764` | Repository: NXP LA_OPT software license; most drivers and devices BSD-3-Clause (see SW-Content-Register.txt) |

## Touchscreen GUI design (TouchGFX-style)

TouchGFX Designer is free but closed source from ST, so it is not included. These open-source tools do the same job: design screens from images, then run them on a microcontroller or a PC simulator.

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Touchscreen-GUI/LVGL](Touchscreen-GUI/LVGL) | LVGL 9.4.0 | Embedded graphics library for touchscreens on STM32, NXP and others. This version has the built-in XML UI loader (`src/others/xml`), so screens can be written in XML and loaded at run time; images convert to C | https://github.com/lvgl/lvgl (tag v9.4.0) | `c016f72d` | MIT |
| [Touchscreen-GUI/Qt-Designer-qttools](Touchscreen-GUI/Qt-Designer-qttools) | Qt Designer (qttools) | Visual drag-and-drop UI designer; saves screens as XML `.ui` files (in `src/designer`) | https://github.com/qt/qttools | `544d87f3` | GPL-3.0 / LGPL-3.0 / commercial (see LICENSES) |
| [Touchscreen-GUI/LVGL-PC-Simulator](Touchscreen-GUI/LVGL-PC-Simulator) | LVGL PC simulator | Run and test LVGL screens on a PC | https://github.com/lvgl/lv_port_pc_vscode | `7e4fb606` | MIT |
| [Touchscreen-GUI/EEZ-Studio](Touchscreen-GUI/EEZ-Studio) | EEZ Studio | Drag-and-drop screen designer that imports images and generates LVGL code | https://github.com/eez-open/studio | `67fbd57a` | GPL-3.0 |
| [Touchscreen-GUI/RmlUi](Touchscreen-GUI/RmlUi) | RmlUi | UI library that builds screens from RML (HTML-like) and RCSS markup | https://github.com/mikke89/RmlUi | `92f01434` | MIT |
| [Touchscreen-GUI/Slint](Touchscreen-GUI/Slint) | Slint | Declarative UI language (`.slint` markup) with live preview, runs on MCUs | https://github.com/slint-ui/slint | `55ede287` | GPLv3, royalty-free or commercial (see LICENSE.md) |

## Engineering simulation (FEM, multibody motion, Modelica/FMI)

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Engineering-Simulation/Elmer](Engineering-Simulation/Elmer) | Elmer FEM | Multiphysics finite element analysis (structural, thermal, electromagnetic, fluid) | https://github.com/ElmerCSC/elmerfem | `ebbf9d3f` | GPL-2.0 (ElmerSolver library LGPL-2.1, see LICENSE.md) |
| [Engineering-Simulation/Project-Chrono](Engineering-Simulation/Project-Chrono) | Project Chrono | Multibody dynamics, vehicles, robots and granular motion | https://github.com/projectchrono/chrono | `23cbd7e1` | BSD-3-Clause |
| [Engineering-Simulation/MuJoCo](Engineering-Simulation/MuJoCo) | MuJoCo | Fast physics engine for robots and mechanisms | https://github.com/google-deepmind/mujoco | `e9660758` | Apache-2.0 |
| [Engineering-Simulation/OpenModelica](Engineering-Simulation/OpenModelica) | OpenModelica | Modelica modelling and simulation; exports and imports FMUs | https://github.com/OpenModelica/OpenModelica | `60b22707` | OSMC Public License (GPL-3.0 mode, see OSMC-License.txt) |
| [Engineering-Simulation/OMSimulator](Engineering-Simulation/OMSimulator) | OMSimulator | FMI co-simulation and system simulation of FMUs | https://github.com/OpenModelica/OMSimulator | `6bdf9d08` | OSMC Public License (see OSMC-License.txt) |

## Industrial automation (PLC runtime, OPC UA, Modbus, CAM)

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Industrial-Automation/OpenPLC-Runtime](Industrial-Automation/OpenPLC-Runtime) | OpenPLC Runtime (v3) | Runs PLC programs made in OpenPLC Editor on a PC, Raspberry Pi or board | https://github.com/thiagoralves/OpenPLC_v3 | `b5d41356` | GPL-3.0 |
| [Industrial-Automation/open62541](Industrial-Automation/open62541) | open62541 | OPC UA client and server library | https://github.com/open62541/open62541 | `e57cf689` | MPL-2.0 |
| [Industrial-Automation/libmodbus](Industrial-Automation/libmodbus) | libmodbus | Modbus RTU and TCP library | https://github.com/stephane/libmodbus | `a9b025d1` | LGPL-2.1-or-later |
| [Industrial-Automation/pycam](Industrial-Automation/pycam) | PyCAM | Generates G-code toolpaths from 3D models (CAM) | https://github.com/SebKuzminsky/pycam | `55e3129f` | GPL-3.0 |

## Buildings and BIM

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Buildings-BIM/IfcOpenShell-Bonsai](Buildings-BIM/IfcOpenShell-Bonsai) | IfcOpenShell and Bonsai | IFC/BIM toolkit; Bonsai (in `src/bonsai`) is the full BIM authoring add-on for Blender | https://github.com/IfcOpenShell/IfcOpenShell | `31241cbc` | IfcOpenShell: LGPL-3.0-or-later; Bonsai: GPL-3.0-or-later |
| [Buildings-BIM/OpenStudio](Buildings-BIM/OpenStudio) | OpenStudio | Building energy modelling SDK built on EnergyPlus | https://github.com/NREL/OpenStudio | `0b4649a9` | BSD-3-Clause style (see LICENSE.md) |

## Virtual instruments (logic analyzer, oscilloscope)

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Virtual-Instruments/libsigrok](Virtual-Instruments/libsigrok) | libsigrok | Hardware drivers for logic analyzers, oscilloscopes, multimeters | https://sigrok.org (mirror: https://github.com/sigrokproject/libsigrok) | `0bc24877` | GPL-3.0-or-later |
| [Virtual-Instruments/libsigrokdecode](Virtual-Instruments/libsigrokdecode) | libsigrokdecode | Protocol decoders (I2C, SPI, UART, CAN and 100+ more) | https://github.com/sigrokproject/libsigrokdecode | `71f45144` | GPL-3.0-or-later |
| [Virtual-Instruments/sigrok-cli](Virtual-Instruments/sigrok-cli) | sigrok-cli | Command-line front end for sigrok | https://github.com/sigrokproject/sigrok-cli | `f44dd913` | GPL-3.0-or-later |
| [Virtual-Instruments/PulseView](Virtual-Instruments/PulseView) | PulseView | Logic analyzer and oscilloscope GUI | https://github.com/sigrokproject/pulseview | `af021987` | GPL-3.0-or-later |
| [Virtual-Instruments/Scopy](Virtual-Instruments/Scopy) | Scopy | Multi-instrument app (scope, signal generator, logic analyzer, network analyzer) | https://github.com/analogdevicesinc/scopy | `0727ff34` | GPL-3.0 |
| [Virtual-Instruments/OpenHantek6022](Virtual-Instruments/OpenHantek6022) | OpenHantek6022 | Oscilloscope software for Hantek 6022 USB scopes | https://github.com/OpenHantek/OpenHantek6022 | `00a622ab` | GPL-3.0 |

## Signal integrity and EMC

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Signal-Integrity-EMC/openEMS](Signal-Integrity-EMC/openEMS) | openEMS | FDTD electromagnetic field solver for antennas, PCB traces and EMC | https://github.com/thliebig/openEMS | `0344f56a` | GPL-3.0 |
| [Signal-Integrity-EMC/CSXCAD](Signal-Integrity-EMC/CSXCAD) | CSXCAD | Geometry library that openEMS needs | https://github.com/thliebig/CSXCAD | `62da7361` | LGPL-3.0 |
| [Signal-Integrity-EMC/Palace](Signal-Integrity-EMC/Palace) | Palace | Finite element electromagnetics solver (S-parameters, eigenmodes) | https://github.com/awslabs/palace | `c9f2dfec` | Apache-2.0 |
| [Signal-Integrity-EMC/scikit-rf](Signal-Integrity-EMC/scikit-rf) | scikit-rf | RF and transmission-line analysis, Touchstone/S-parameter files | https://github.com/scikit-rf/scikit-rf | `6905f719` | BSD-3-Clause |
| [Signal-Integrity-EMC/FastHenry2](Signal-Integrity-EMC/FastHenry2) | FastHenry2 | Inductance and resistance extraction of conductors and traces | https://github.com/ediloren/FastHenry2 | `363e43ed` | MIT-style (see README.mit) |
| [Signal-Integrity-EMC/FasterCap](Signal-Integrity-EMC/FasterCap) | FasterCap | Capacitance extraction of conductors and traces | https://github.com/ediloren/FasterCap | `b42179a8` | LGPL-2.1 |

## Robotics (ROS 2 Jazzy + Gazebo Harmonic)

A full open-source path from electronics to a simulated robot: design the PCB in **KiCad** and export it as STEP, build the robot in **FreeCAD**, export it to URDF with **freecad.cross**, then simulate it in **Gazebo** with **ROS 2**, control it with **ros2_control** and plan motion with **MoveIt 2**.

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Robotics/ROS2-Jazzy](Robotics/ROS2-Jazzy) | ROS 2 Jazzy Jalisco (LTS) | All 108 core repositories from the official `ros2.repos` manifest (rclcpp, rclpy, rcl, ros2cli, rviz, tf2, urdf, robot_state_publisher, launch, DDS middleware and more), each in `<org>/<repo>` | https://github.com/ros2/ros2 (branch jazzy, `ros2.repos`) | `jazzy` branch of each repo, 5 Dec 2026 | Mostly Apache-2.0 or BSD-3-Clause; each package states its license in `package.xml` |
| [Robotics/Gazebo-Harmonic](Robotics/Gazebo-Harmonic) | Gazebo Harmonic | Robot simulator: gz-sim, gz-physics, gz-rendering, gz-sensors, gz-transport, gz-gui and the other gz libraries, SDFormat, and `ros_gz` (the ROS 2 bridge) | https://github.com/gazebosim | Harmonic branches (gz-sim8, sdf14 etc.), ros_gz jazzy | Apache-2.0 |
| [Robotics/MoveIt2](Robotics/MoveIt2) | MoveIt 2 | Motion planning, kinematics and collision checking for robot arms | https://github.com/moveit/moveit2 (branch jazzy) | `daf89d30` | BSD-3-Clause |
| [Robotics/ros2_control](Robotics/ros2_control) | ros2_control, ros2_controllers, gz_ros2_control | Hardware interfaces and controllers; gz_ros2_control runs them inside Gazebo | https://github.com/ros-controls (branch jazzy) | jazzy | Apache-2.0 |
| [Robotics/Robot-Description](Robotics/Robot-Description) | xacro, urdf_tutorial, joint_state_publisher, freecad.cross | Write and check URDF robot models; freecad.cross exports FreeCAD assemblies to URDF | https://github.com/ros/xacro, https://github.com/ros/urdf_tutorial, https://github.com/ros/joint_state_publisher, https://github.com/galou/freecad.cross | ros2 / main branches | BSD-3-Clause; freecad.cross LGPL-2.1 |

## PLC drivers and IEC 61131-3 tools

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [PLC-Drivers/Snap7](PLC-Drivers/Snap7) | Snap7 1.4.2 | Siemens S7 (S7-300/400/1200/1500) communication library; official release archive (extract with 7-Zip) | https://snap7.sourceforge.net | 1.4.2 release | LGPL-3.0 |
| [PLC-Drivers/python-snap7](PLC-Drivers/python-snap7) | python-snap7 | Python wrapper for Snap7 | https://github.com/gijzelaerr/python-snap7 | `9019e16a` | MIT |
| [PLC-Drivers/libplctag](PLC-Drivers/libplctag) | libplctag | Read/write tags on Allen-Bradley/Rockwell (ControlLogix, CompactLogix, Micro800, PLC-5, SLC) and Omron NX/NJ over EtherNet/IP; Modbus | https://github.com/libplctag/libplctag | `7712ed7f` | MPL-2.0 or LGPL-2.0+ |
| [PLC-Drivers/pycomm3](PLC-Drivers/pycomm3) | pycomm3 | Python driver for Allen-Bradley/Rockwell PLCs over EtherNet/IP | https://github.com/ottowayi/pycomm3 | `36aeb19b` | MIT |
| [PLC-Drivers/OpENer](PLC-Drivers/OpENer) | OpENer | EtherNet/IP adapter (device) stack | https://github.com/EIPStackGroup/OpENer | `fb90c991` | Adapted BSD-style (see license.txt) |
| [PLC-Drivers/pymcprotocol](PLC-Drivers/pymcprotocol) | pymcprotocol | Mitsubishi MELSEC MC protocol (SLMP, 3E/4E frames) for Q, L and iQ-R series | https://github.com/senrust/pymcprotocol | `aa06b03c` | MIT |
| [PLC-Drivers/aphytcomm](PLC-Drivers/aphytcomm) | aphytcomm | Omron FINS and EtherNet/IP communication for Omron PLCs | https://github.com/aphyt/aphytcomm | `f3076f9c` | GPL-2.0 |
| [PLC-Drivers/Beremiz](PLC-Drivers/Beremiz) | Beremiz | Open-source IEC 61131-3 PLC IDE and runtime | https://github.com/beremiz/beremiz | `b857b7f7` | IDE GPL-2.0+; runtimes LGPL (see COPYING files) |
| [PLC-Drivers/MatIEC](PLC-Drivers/MatIEC) | MatIEC | IEC 61131-3 compiler (ST, IL, SFC to C), used by Beremiz and OpenPLC | https://github.com/beremiz/matiec | `dd35fae5` | GPL-3.0 |

Modbus (libmodbus) and OPC UA (open62541) are in [Industrial-Automation](Industrial-Automation).

## Debugging and programming (STM32 and other microcontrollers)

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [Debugging/OpenOCD](Debugging/OpenOCD) | OpenOCD | On-chip debugger and flasher (ST-LINK, J-Link, CMSIS-DAP); GDB server | https://openocd.org (mirror: https://github.com/openocd-org/openocd) | `eda6152e` | GPL-2.0-or-later |
| [Debugging/stlink](Debugging/stlink) | stlink tools | st-flash, st-info and st-util (GDB server) for ST-LINK probes | https://github.com/stlink-org/stlink | `34de09cf` (testing branch) | BSD-3-Clause |
| [Debugging/probe-rs](Debugging/probe-rs) | probe-rs | Modern debugger and flasher for ARM and RISC-V (STM32, NXP and more) | https://github.com/probe-rs/probe-rs | `40732821` | MIT or Apache-2.0 |
| [Debugging/Cortex-Debug](Debugging/Cortex-Debug) | Cortex-Debug | VS Code extension for debugging Cortex-M with OpenOCD, ST-LINK, J-Link or probe-rs | https://github.com/Marus/cortex-debug | `c76f94f7` | MIT |

## CAD analysis (FEM, CFD, thermal, meshing)

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [CAD-Analysis/OpenFOAM-13](CAD-Analysis/OpenFOAM-13) | OpenFOAM 13 | CFD and heat transfer (conjugate thermal, turbulence, multiphase) | https://github.com/OpenFOAM/OpenFOAM-13 (OpenFOAM Foundation) | `18870c24` | GPL-3.0 |
| [CAD-Analysis/SU2](CAD-Analysis/SU2) | SU2 | CFD, aerodynamics and shape optimisation | https://github.com/su2code/SU2 | `6c0e5c5c` | LGPL-2.1 |
| [CAD-Analysis/Netgen](CAD-Analysis/Netgen) | Netgen | Automatic tetrahedral mesh generator (used by FreeCAD FEM) | https://github.com/NGSolve/netgen | `cf0b2238` | LGPL-2.1 |

Elmer (multiphysics FEM, including thermal) is in [Engineering-Simulation](Engineering-Simulation). FreeCAD's FEM workbench can drive Netgen, Gmsh, CalculiX and Elmer.

## CAD kernels

| Folder | Program | Use | Upstream source | Snapshot | License |
|---|---|---|---|---|---|
| [CAD-Kernel/OCCT](CAD-Kernel/OCCT) | Open CASCADE Technology | B-rep geometry kernel used by FreeCAD, KiCad 3D export and others | https://github.com/Open-Cascade-SAS/OCCT | `4dbfdcc4` | LGPL-2.1 with Open CASCADE exception |
| [CAD-Kernel/SolveSpace](CAD-Kernel/SolveSpace) | SolveSpace | Parametric 2D/3D CAD with its own constraint solver (also usable as a library) | https://github.com/solvespace/solvespace | `5553e843` | GPL-3.0 |

## Notes

- Some ROS 2 repositories have no top-level LICENSE file upstream; their license is declared per package in each `package.xml`.
- CalculiX (FEM) and Gmsh (meshing) are not included: their official sites (calculix.de, dhondt.de, gmsh.info, gitlab.onelab.info) could not be reached when this snapshot was made, and neither has an official GitHub repository. Download them from http://www.calculix.de and https://gmsh.info.
- STM32CubeMX (pin and clock configuration) is closed source, so it is not included.
- FreeCAD already includes CAM (G-code) in its CAM/Path workbench, inside the FreeCAD folder.
- LVGL is pinned to 9.4.0 because later releases moved the XML loader out of the open-source library into LVGL Pro. LVGL's visual Editor (LVGL Pro) is not fully open source, so it is not included; EEZ Studio and Qt Designer are the open-source visual designers here.
- GNU binutils (assembler and linker, needed with GCC) could not be downloaded when this snapshot was made. Get it from https://www.gnu.org/software/binutils/ or use the prebuilt Arm GNU Toolchain from https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads.
- Microchip's own XC8, XC16 and XC32 compilers and MPLAB X are closed source, so SDCC (PIC) and GCC stand in for them.
- QEMU, Renode and other projects use git submodules that are not included; see each `.gitmodules`.
- ngspice comes from its official 47 release source tarball, because its git server could not be reached when this snapshot was made. LTspice itself is closed source, so it is not included.
- Some projects (FreeCAD, GIMP, Hopsan, LibreOffice, QElectroTech) use git submodules. Their `.gitmodules` files are kept, but the submodule contents are not included. Fetch them from the URLs listed in each `.gitmodules` before building.
- To build a program, follow the build instructions in its own folder.
- For the latest code, issues and contributions, use the upstream repositories above.
