# Axiom Studio

One open-source desktop app for Windows that takes a machine from design to simulation to build: circuit and PCB, circuit simulation, firmware and debugging, touchscreen screens, wiring and panels, PLC programs, fluid power, factory scenes, mechanical CAD, FEM and CFD analysis, robotics, virtual instruments, manufacturing documents and a part builder. Everything sits on one shared project model, and open-source engines (ngspice, KiCad, OpenCASCADE, Arm GCC, GDB, OpenOCD, QEMU, CalculiX, OpenFOAM, MatIEC, ROS 2 and others) run behind Axiom Studio's own screens, so you never open another program.

**Status: early build (0.1.0).** All 17 workspaces open and pass their automated tests on Linux and on a Windows test machine without a screen. It has not yet been used on a real Windows PC with a screen, or with real hardware. See [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) for exactly what is built and tested.

Nothing in Axiom Studio is a safety, design-code or compliance certification. Every simulated result is an engineering estimate and shows the engine and limits behind it.

## At a glance

| | |
|---|---|
| Who it is for | Engineers (Pro mode), electricians (Field mode) and students (Learn mode) |
| Platform | Windows first (one installer); runs from source on Linux for tests |
| Built with | Python 3.12, Qt 6 (PySide6); engines run as separate processes |
| Workspaces | Project hub, Circuit and PCB, Circuit simulation, Firmware and MCU, Touchscreen designer, Signal integrity and EMC, Electrical drawing and panel, PLC programming, Fluid power, Factory scene, System links and comms, Mechanical CAD, Analysis, Robotics, Virtual instruments, Documents and manufacturing, Part builder |
| Familiar layouts | Each workspace follows the layout and shortcuts of the tool people know (for example SolidWorks, Altium, LTspice, STM32CubeIDE, TIA Portal). Layout and keys only, never logos, icons or names |
| AI assistant | Bottom right of every workspace (Ctrl+J), uses your own API key (Claude by default), previews every change, one undo |
| Sample projects | Robot buggy RB-1 and Factory test cell FC-1 |
| Resource limits | Up to 16 GB RAM for the app and its engines; full install, no disk limit |
| Licence | GPL-3.0-or-later; each engine keeps its own licence |

## Documents

| Document | What it covers |
|---|---|
| [INSTALL.md](INSTALL.md) | Installer, bundled engines, what to install yourself, run from source |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | First steps, the two sample projects, each workspace in plain words |
| [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) | What is built, what is tested and where, known issues |
| [docs/ROADMAP.md](docs/ROADMAP.md) | What is left, in order, and what we need from you |
| [docs/architecture.md](docs/architecture.md) | How the app is built: shell, process model, shared model, engines |
| [docs/progress.md](docs/progress.md) | Detailed progress log per workspace |
| [docs/cad_todo.md](docs/cad_todo.md) | Mechanical CAD tools: done, partly done, planned |

Requirements and design (private links): [requirements](https://claude.ai/artifact/7RSnhGD7EFZyUbgAeARWcg) [design canvas](https://claude.ai/artifact/RFFWG6cVKkcGtVH9C9u9h8) and [status page](https://claude.ai/artifact/5Xmq8LHB4N35WQ9PgXjDcS).

## Run it from source (Windows)

1. Install Python 3.12 (64-bit) from python.org.
2. Open PowerShell in this `axiom-studio` folder and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[test]
python -m axiom
```

## Tests

```powershell
pytest
```

UI tests run headless (`QT_QPA_PLATFORM=offscreen`), so they also run in the cloud. Tests for engines that are not installed are skipped and reported as skipped.

## Proprietary tools we do not use

LTspice, Proteus, STM32CubeMX/CubeIDE, TouchGFX, TIA Portal and Microchip XC are proprietary, so Axiom Studio uses open alternatives (ngspice, QEMU/Renode, Arm GCC with GDB and OpenOCD, LVGL XML, its own IEC 61131-3 runtime with MatIEC and OpenPLC, SDCC). Downloading programs into Siemens, Allen-Bradley, Mitsubishi or Omron PLCs needs the maker's software; Axiom reads and writes their live tags only.
