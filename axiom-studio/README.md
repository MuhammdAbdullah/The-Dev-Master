# Axiom Studio

One open-source desktop app (Windows first) for designing, simulating and building a whole machine: circuit and PCB, firmware, CAD, PLC, fluid power and robotics, all on one shared project model. Open-source engines (KiCad, ngspice, FreeCAD, OpenOCD, GDB, ROS 2 and others) run behind Axiom Studio's own screens.

**Status: early build.** See [docs/progress.md](docs/progress.md) for exactly what works and what does not yet, and [docs/architecture.md](docs/architecture.md) for the design.

Nothing in Axiom Studio is a safety, design-code or compliance certification. Every simulated result is an engineering estimate and shows the engine and limits behind it.

## Install

See [INSTALL.md](INSTALL.md) for the installer and for what is untested on Windows.

## Run it (Windows, from source)

1. Install Python 3.12 (64-bit) from python.org.
2. Open PowerShell in this `axiom-studio` folder and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[test]
python -m axiom
```

Optional engines it will use when found (on PATH or in their normal install folder): KiCad 9 (`kicad-cli`), OpenOCD, Arm GNU Toolchain (`arm-none-eabi-gcc`, `arm-none-eabi-gdb`), FreeCAD 1.x (`FreeCADCmd`), ROS 2 Jazzy. Settings shows which ones it found. A Windows installer with ngspice, Arm GCC/GDB, OpenOCD, QEMU and sigrok-cli bundled is built on every push: see [INSTALL.md](INSTALL.md).

## Tests

```powershell
pytest
```

UI tests run headless (`QT_QPA_PLATFORM=offscreen`), so they also run in the cloud without a screen.

## Licence

GPL-3.0-or-later, to match the GPL engines it hosts (KiCad, ngspice parts, OpenPLC). Each engine keeps its own licence.
