# Installing Axiom Studio on Windows

Axiom Studio is an **early build**. Every workspace opens and its tests pass headless, but almost nothing has been tried on a real Windows screen with real hardware yet. See "What is untested on Windows" below before you rely on it.

## Option 1: the installer (easiest)

1. Open the repository on GitHub (you must be signed in, the repository is private).
2. Go to **Releases** and open **Axiom Studio (latest build)** (tag `axiom-studio-latest`). It is rebuilt on every push to the `axiom-studio` branch.
   - If there is no release yet, open **Actions**, choose the latest green **Axiom Studio tests** run, and download **AxiomStudio-Setup-windows** from the bottom of the page (a zip with the installer inside).
3. Run `AxiomStudio-Setup-0.1.0.exe`. Windows SmartScreen will warn that the publisher is unknown (the installer is not code-signed): choose **More info**, then **Run anyway**.
4. Start **Axiom Studio** from the Start menu or the desktop.
5. Open **Settings** (gear at the bottom left). The engines list shows what it found. To use the AI assistant, paste your own Anthropic API key there; it is stored in Windows Credential Manager.

### Engines inside the installer

| Engine | Used by |
|---|---|
| ngspice 47 (program and DLL) | Circuit simulation, Virtual instruments |
| Arm GNU Toolchain (GCC and GDB) | Firmware build and debugger |
| OpenOCD (xPack build) | Flashing and debugging real STM32 boards over USB |
| QEMU | Virtual STM32 board for debugging without hardware |
| sigrok-cli 0.7.2 | Logic analyser protocol decoders (on the Windows test machine it fails to start with a missing DLL; the built-in UART, I2C and SPI decoders work without it) |
| OpenCASCADE (OCP), Gmsh, python-snap7, asyncua | CAD kernel, meshing, Siemens S7 and OPC UA links |

The exact list for your build is in `C:\Program Files\Axiom Studio\engines\BUNDLED.txt`.

### Install these yourself for now (not bundled yet)

Axiom Studio finds each one in its normal install folder or on PATH, and Settings lets you point at it by hand.

| Program | Needed for | Get it from |
|---|---|---|
| KiCad 9 | PCB import/export, ERC, DRC, Gerbers, STEP | kicad.org |
| FreeCAD 1.x | FreeCAD path in Mechanical CAD (the built-in OpenCASCADE path works without it) | freecad.org |
| ROS 2 Jazzy and Gazebo Harmonic | Launching the robot simulation | docs.ros.org (Windows install) |
| CalculiX (bConverged build) | Structural and thermal studies | bconverged.com |
| Elmer, OpenFOAM, SU2 | Thermal and CFD studies | their project sites |
| openEMS, FastHenry2 | Field solver and inductance in Signal integrity | their project sites |
| Hopsan | Hydraulic simulation (the quick built-in solver works without it) | github.com/Hopsan/hopsan |
| QElectroTech | Opening exported `.qet` drawings outside Axiom (not needed inside Axiom) | qelectrotech.org |
| MatIEC | Compiling PLC code to C (the built-in ST runtime works without it) | OpenPLC project |
| Renode | Fuller STM32 peripheral simulation | renode.io |
| ST-Link / USB drivers | Real boards over USB | your probe vendor |

## Option 2: run from source (fallback)

1. Install **Python 3.12 (64-bit)** from python.org (tick "Add python.exe to PATH").
2. Download the repository (or clone it) and open PowerShell in the `axiom-studio` folder.
3. Run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[test]
pip install cadquery-ocp gmsh python-snap7 asyncua
python -m axiom
```

In this mode no engines are bundled: install ngspice, the Arm GNU Toolchain, OpenOCD and QEMU yourself (or copy the `engines` folder from an installed copy and set `AXIOM_ENGINES_DIR` to it).

## What is untested on Windows

Tested on a real Windows machine (GitHub's Windows runner, no screen, so the window is drawn off-screen):

- The whole test suite: project model, undo, navigation, assistant change previews, KiCad import/export with real `kicad-cli` ERC, Arm GCC builds, and the headless UI tests of every workspace.
- The packaged app starts, opens every workspace and finds its bundled engines (smoke test in the installer build).

Not yet tried on Windows:

- Using the app on a real screen with mouse and keyboard (layout, fonts, high-DPI scaling).
- The virtual STM32 board (QEMU) debug session: it works on Linux, but on the Windows test machine QEMU's debug port has not opened so far. Still being fixed.
- Flashing and debugging a real board over USB (OpenOCD with an ST-Link), the serial monitor on a real COM port, and driving real motors.
- FreeCAD, ROS 2, Gazebo, CalculiX, Elmer, OpenFOAM, openEMS, Hopsan and Renode runs (not installed on the test machine).
- The AI assistant with a real API key.
- Installing and uninstalling with the installer itself (it is built and the app inside it is smoke-tested, but nobody has clicked through it yet).

Nothing in Axiom Studio is a safety, design-code or compliance certification. Every simulated result is an engineering estimate and shows the engine and limits behind it.
