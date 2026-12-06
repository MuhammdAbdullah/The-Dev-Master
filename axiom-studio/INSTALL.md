# Installing Axiom Studio on Windows

Axiom Studio is an **early build**. Every workspace opens and its tests pass headless, but almost nothing has been tried on a real Windows screen with real hardware yet. See "What is untested on Windows" below before you rely on it.

## Option 1: the installer (easiest)

One installer contains Axiom Studio and every engine it uses. Nothing else needs to be downloaded or installed.

1. Open the repository on GitHub (you must be signed in, the repository is private).
2. Go to **Releases** and open **Axiom Studio (latest build)** (tag `axiom-studio-latest`). It is rebuilt on every push to the `axiom-studio` branch. (The packaging branch publishes **Axiom Studio (packaging preview)**.) Ignore releases called "Build input": they are parts the build uses.
3. Download **all** files of the release into one folder: `AxiomStudio-Setup-<version>.exe` and every `AxiomStudio-Setup-<version>-<n>.bin` next to it. The installer is split because GitHub limits each file to 2 GB.
4. Run the `.exe`. Windows SmartScreen will warn that the publisher is unknown (the installer is not code-signed): choose **More info**, then **Run anyway**. It needs admin rights (it installs into Program Files).
5. At the end, **Axiom Engine Setup** opens. It starts every engine once and shows which ones work. If you kept "Set up ROS 2, Gazebo and OpenFOAM now" ticked, it also unpacks the Linux engines into WSL 2 with a progress bar (about 10 minutes, no internet needed). If WSL is off, it offers a **Turn on WSL** button (admin prompt, then restart Windows, then open **Axiom Engine Setup and Check** from the Start menu again).
6. Start **Axiom Studio** from the Start menu or the desktop. To use the AI assistant, paste your own Anthropic API key in **Settings**; it is stored in Windows Credential Manager.

### Silent install and uninstall

```bat
AxiomStudio-Setup-<version>.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR="D:\Axiom Studio"
"C:\Program Files\Axiom Studio\unins000.exe" /VERYSILENT /SUPPRESSMSGBOXES /PURGE
```

A silent install unpacks the Linux engines only if WSL 2 is already on (it never turns WSL on or restarts by itself), then writes the engine check to `%LOCALAPPDATA%\Axiom Studio\engine-check.txt`. Add `/TASKS="desktopicon"` to skip the Linux engines.

Uninstall removes the program, every engine, the `AxiomStudio` WSL distro and its disk, Start menu entries and `%LOCALAPPDATA%\Axiom Studio`. Your settings, saved API key and scratch project are removed only if you answer **Yes** to the question (or pass `/PURGE`). Project folders you saved elsewhere are never touched.

### Engines inside the installer

| Engine | Where it runs | Used by |
|---|---|---|
| KiCad 9 (kicad-cli, symbol, footprint and 3D model libraries) | Windows | Circuit and PCB (ERC, DRC, Gerbers, STEP), Documents, Part builder |
| FreeCAD 1.1 (headless, OpenCASCADE, FEM) with CalculiX `ccx` and Gmsh | Windows | Mechanical CAD, panel STEP, factory layout, Analysis (structural and thermal) |
| Hopsan 2.24 | Windows | Fluid power (optional: the built-in solver works without it) |
| ngspice 47 (program and DLL) | Windows | Circuit simulation, Virtual instruments |
| Arm GNU Toolchain (xPack: GCC and GDB) | Windows | Firmware build and debugger |
| OpenOCD (xPack) | Windows | Flashing and debugging real STM32 boards over USB |
| QEMU | Windows | Virtual STM32 board |
| sigrok-cli 0.7.2 with protocol decoders | Windows | Logic analyser decoders (optional: built-in UART, I2C and SPI decoders work without it) |
| ROS 2 Jazzy, Gazebo Harmonic, MoveIt 2, ros2_control | WSL 2 distro `AxiomStudio` (Ubuntu 24.04) | Robotics |
| OpenFOAM (v1912), plus Linux CalculiX, Gmsh, sigrok-cli | WSL 2 distro `AxiomStudio` | Analysis CFD |
| Elmer 26.2.1, SU2 8.3.0 | WSL 2 distro `AxiomStudio` (built from source) | Analysis (heat, second CFD engine) |
| openEMS 0.37 with Python modules, FastHenry2 | WSL 2 distro `AxiomStudio` (built from source) | Signal integrity and EMC |
| OpenCASCADE (OCP), Gmsh Python, python-snap7, asyncua | Inside the app | CAD kernel, meshing, Siemens S7 and OPC UA links |

The exact versions, download addresses and checksums of your build are in `C:\Program Files\Axiom Studio\engines\BUNDLED.txt`, and every licence is in `THIRD_PARTY_NOTICES.txt` (also in the Start menu).

WSL 2 needs Windows 10 22H2 or Windows 11 and virtualization turned on in the PC's firmware (BIOS/UEFI). Gazebo and RViz windows need Windows 11 (WSLg).

### Not bundled yet

| Program | Needed for | Status |
|---|---|---|
| QElectroTech | Opening exported `.qet` drawings outside Axiom (not needed inside Axiom) | Not bundled |
| MatIEC | Compiling PLC code to C (the built-in ST runtime works without it) | Not bundled |
| Renode | Fuller STM32 peripheral simulation | Not bundled |
| ST-Link / USB drivers | Real boards over USB | Your probe vendor's driver |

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
- The installer itself (silent mode): installs in about 11 minutes (11.2 GB), unpacks the Linux engines into WSL 2, and the installed engine check passes for KiCad, FreeCAD, CalculiX, Gmsh, Hopsan, ngspice, Arm GCC and GDB, OpenOCD, and (through WSL) ROS 2, Gazebo, MoveIt 2, OpenFOAM and check_urdf. The silent uninstall removes everything, including the WSL distro.

Not yet tried on Windows:

- Using the app on a real screen with mouse and keyboard (layout, fonts, high-DPI scaling).
- The virtual STM32 board (QEMU) debug session: it works on Linux, but on the Windows test machine QEMU's debug port has not opened so far. Still being fixed.
- Flashing and debugging a real board over USB (OpenOCD with an ST-Link), the serial monitor on a real COM port, and driving real motors.
- Gazebo and RViz windows (the build machine has no screen), and the Linux engines on a PC where WSL is still off (the setup window's "Turn on WSL" path).
- QEMU and sigrok-cli from the installer: on the build machine QEMU does not answer `--version` and sigrok-cli misses a DLL.
- Renode (not bundled). Elmer, SU2, openEMS and FastHenry2 start inside the Linux image; the first installer that contains them is still to be built.
- The AI assistant with a real API key.
- Clicking through the installer by hand on a real PC with a screen. (The build does a silent install, an engine check of the installed copy and a silent uninstall on the Windows runner; see the release's ENGINE_CHECK_CI.txt.)

Nothing in Axiom Studio is a safety, design-code or compliance certification. Every simulated result is an engineering estimate and shows the engine and limits behind it.
