"""Find the engine programs Axiom Studio drives (bundled folder first, then PATH, then usual install folders)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import glob  # wildcard paths for versioned install folders
import os  # environment variables
import shutil  # which()
import sys  # platform check
from dataclasses import dataclass  # simple record
from pathlib import Path  # file paths

ENGINES = {  # engine id -> (title, executable names, Windows install globs)
    "kicad-cli": ("KiCad command line", ["kicad-cli"], [r"C:\Program Files\KiCad\*\bin\kicad-cli.exe"]),  # KiCad
    "openocd": ("OpenOCD", ["openocd"], [r"C:\Program Files\OpenOCD*\bin\openocd.exe", r"C:\openocd*\bin\openocd.exe"]),  # OpenOCD
    "gdb": ("Arm GDB", ["arm-none-eabi-gdb", "gdb-multiarch"], [r"C:\Program Files*\Arm GNU Toolchain*\*\bin\arm-none-eabi-gdb.exe"]),  # GDB
    "gcc": ("Arm GCC", ["arm-none-eabi-gcc"], [r"C:\Program Files*\Arm GNU Toolchain*\*\bin\arm-none-eabi-gcc.exe"]),  # compiler
    "freecad": ("FreeCAD (no GUI)", ["FreeCADCmd", "freecadcmd"], [r"C:\Program Files\FreeCAD*\bin\FreeCADCmd.exe"]),  # FreeCAD
    "ngspice": ("ngspice", ["ngspice_con", "ngspice"], [r"C:\Program Files\Spice64\bin\ngspice_con.exe", r"C:\Spice64\bin\ngspice_con.exe"]),  # SPICE (console build on Windows, the GUI build prints nothing to stdout)
    "qemu": ("QEMU Arm (virtual STM32)", ["qemu-system-arm"], [r"C:\Program Files\qemu\qemu-system-arm.exe"]),  # virtual board
    "sigrok-cli": ("sigrok-cli (logic decoders)", ["sigrok-cli"], [r"C:\Program Files*\sigrok\sigrok-cli\sigrok-cli.exe"]),  # protocol decoders
    "renode": ("Renode", ["renode"], [r"C:\Program Files\Renode\bin\Renode.exe"]),  # MCU simulator
    "ros2": ("ROS 2", ["ros2"], [r"C:\pixi_ws\ros2-windows\Scripts\ros2.exe"]),  # ROS 2
    "check_urdf": ("URDF checker", ["check_urdf"], []),  # urdfdom tool
    "hopsancli": ("Hopsan command line", ["hopsancli", "HopsanCLI"], [r"C:\Program Files\Hopsan*\bin\hopsancli.exe"]),  # fluid power simulator
    "qelectrotech": ("QElectroTech", ["qelectrotech"], [r"C:\Program Files\QElectroTech*\bin\qelectrotech.exe", r"C:\Program Files\QElectroTech*\qelectrotech.exe"]),  # wiring diagrams (file format shared)
    "gmsh": ("Gmsh mesher", ["gmsh"], [r"C:\Program Files\gmsh*\gmsh.exe", r"C:\gmsh*\gmsh.exe", r"C:\Program Files\FreeCAD*\bin\gmsh.exe"]),  # meshing (Analysis)
    "ccx": ("CalculiX solver", ["ccx", "ccx_static", "ccx_2.21", "ccx_2.22"], [r"C:\Program Files*\bConverged\CalculiX\ccx\ccx*.exe", r"C:\CalculiX\ccx*.exe", r"C:\Program Files\FreeCAD*\bin\ccx.exe"]),  # FEM (Analysis)
    "elmer": ("Elmer solver", ["ElmerSolver"], [r"C:\Program Files\Elmer*\bin\ElmerSolver.exe"]),  # heat (Analysis)
    "simpleFoam": ("OpenFOAM simpleFoam", ["simpleFoam"], []),  # CFD (Analysis); Windows build sets its own PATH
    "blockMesh": ("OpenFOAM blockMesh", ["blockMesh"], []),  # CFD mesher (Analysis)
    "topoSet": ("OpenFOAM topoSet", ["topoSet"], []),  # CFD vent selection (Analysis)
    "createPatch": ("OpenFOAM createPatch", ["createPatch"], []),  # CFD vent patches (Analysis)
    "su2": ("SU2 CFD", ["SU2_CFD"], [r"C:\Program Files\SU2*\bin\SU2_CFD.exe", r"C:\SU2*\bin\SU2_CFD.exe"]),  # second CFD engine (Analysis)
    "openems": ("openEMS FDTD", ["openEMS"], [r"C:\openEMS\openEMS.exe", r"C:\Program Files\openEMS*\openEMS.exe"]),  # field solver (SI/EMC)
    "fasthenry": ("FastHenry2", ["fasthenry", "FastHenry2"], [r"C:\Program Files*\FastFieldSolvers\FastHenry2\FastHenry2.exe"]),  # inductance (SI/EMC)
}  # end engine table


PROGRAM_EXTS = ("", ".exe", ".cmd", ".bat")  # bundled program file names: bare (Linux), .exe, and .cmd/.bat wrappers (engines\wsl\bin runs ROS 2 and OpenFOAM in WSL 2)


@dataclass  # plain record
class EngineInfo:  # what we know about one engine
    id: str  # engine id
    title: str  # display name
    path: str | None  # full path to the program, or None if not found


def bundled_root() -> Path:  # folder where the installer puts engines
    override = os.environ.get("AXIOM_ENGINES_DIR")  # tests and dev builds can override
    if override:  # override given
        return Path(override)  # use it
    return Path(sys.executable).resolve().parent / "engines"  # next to the app's Python


def find_engine(engine_id: str, overrides: dict[str, str] | None = None) -> str | None:  # full path or None
    title, names, win_globs = ENGINES[engine_id]  # table entry
    if overrides and overrides.get(engine_id) and Path(overrides[engine_id]).exists():  # user set a path in Settings
        return overrides[engine_id]  # use it
    for name in names:  # bundled copy first
        for candidate in sorted(bundled_root().glob(f"*/bin/{name}*")):  # engines/<engine>/bin/<name>[.exe]
            if candidate.is_file() and candidate.name.lower() in {name.lower() + ext for ext in PROGRAM_EXTS}:  # exact program (not arm-none-eabi-gcc-ar and the like); .cmd wrappers run WSL tools
                return str(candidate)  # use it
    for name in names:  # then PATH
        found = shutil.which(name)  # search PATH
        if found:  # found on PATH
            return found  # use it
    if sys.platform == "win32":  # then the usual Windows folders
        for pattern in win_globs:  # each pattern
            hits = sorted(glob.glob(pattern), reverse=True)  # newest version first
            if hits:  # found one
                return hits[0]  # use it
    return None  # not installed


def discover_engines(overrides: dict[str, str] | None = None) -> list[EngineInfo]:  # status of every engine
    return [EngineInfo(eid, ENGINES[eid][0], find_engine(eid, overrides)) for eid in ENGINES]  # one row per engine
