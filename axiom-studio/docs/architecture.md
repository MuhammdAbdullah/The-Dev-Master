# Axiom Studio architecture

Status: first version, 5 December 2026. This is the plan the code follows. Where the code does not do something yet, [progress.md](progress.md) says so.

Axiom Studio is one Windows desktop app. The user opens one window and never opens another program. Open-source engines (KiCad, ngspice, FreeCAD, OpenOCD, GDB, ROS 2 and the rest) run behind Axiom Studio's own screens and all read and write one shared project model.

Nothing in Axiom Studio is a safety, design-code or compliance certification. Every simulated number carries the engine that computed it and its accuracy limits.

## 1. App shell technology

**Choice: Qt 6 through PySide6 (Python 3.12), with C++ only where speed needs it.**

| Option | Verdict | Why |
|---|---|---|
| Qt 6 / PySide6 | **Chosen** | FreeCAD 1.x is itself a Qt 6 + PySide6 app, so its 3D view, task panels and Python API can run in the same process and look native. Qt gives a real Windows title bar, snap layouts, high-DPI, docking panels, OpenGL/Vulkan viewports and an offscreen mode for headless tests in the cloud. PySide6 is LGPL, which fits a GPL-compatible project. Python is also the scripting language of FreeCAD, KiCad (IPC API, `kicad-python`), ROS 2 (`rclpy`), ngspice (`PySpice`/ctypes), OpenOCD/GDB (`pygdbmi`), Gmsh, CalculiX tooling and openEMS, so one language glues every engine. |
| Electron / Tauri (web shell) | Rejected | Every engine canvas (FreeCAD 3D, KiCad, Gazebo) is native, so a web shell would need to overlay native windows or stream pixels. It also adds a second runtime (Node or Rust) next to the Python that the engines need anyway. |
| Pure C++ Qt | Deferred | Fastest at run time, slowest to write. Hot paths (schematic/PCB canvas renderer, large result plots) move to C++ Qt widgets exposed to Python through Shiboken when profiling shows the need. |
| .NET / WPF | Rejected | Windows only, and no route to embed FreeCAD's Qt widgets or reuse the Python engine APIs. |

Packaging: one Windows installer (Inno Setup or NSIS, both open source) that unpacks a private Python runtime, PySide6, and every engine into `C:\Program Files\Axiom Studio\engines\<engine>\`. Nothing is downloaded after install (full install, no disk limit, as decided).

## 2. Process model and resource limits

```
Axiom Studio.exe  (UI process: Qt shell, project model, undo, assistant)
 ├── engine host: kicad      (kicad-cli, KiCad IPC API)
 ├── engine host: freecad    (FreeCAD Python, OpenCASCADE)       ← may move in-process, see 4.3
 ├── engine host: spice      (ngspice shared library)
 ├── engine host: debug      (OpenOCD + arm-none-eabi-gdb over GDB/MI)
 ├── engine host: ros2       (ROS 2 Jazzy / Gazebo; native pixi env or WSL 2)
 └── solver queue            (CalculiX, Elmer, OpenFOAM, openEMS: one heavy solver at a time)
```

* The UI process never runs heavy work itself. Each engine runs in a child process (an "engine host") so a crash in an engine cannot take the window down, and so memory can be capped.
* All children are placed in one Windows **Job Object** with a 16 GB committed-memory limit (the decided RAM cap). Heavy solvers get their own nested job capped at 10 GB, and the solver queue runs one at a time. On Linux (cloud tests) the same limits use `RLIMIT_AS`.
* Engine hosts talk to the UI with **JSON-RPC 2.0 over stdio** (one JSON object per line). It is simple, debuggable and works the same on Windows and Linux. Large data (meshes, waveforms) goes through files in the project's `cache/` folder; the RPC message carries the path.

## 3. Shared project model

One project is one folder:

```
MyRobot/
  project.axiom.json        System Model (the single source of truth)
  history/                  saved undo journal and named revisions
  pcb/                      KiCad files (.kicad_pro, .kicad_sch, .kicad_pcb)
  firmware/                 C sources, Makefile/CMake, build output
  cad/                      FreeCAD files (.FCStd) and STEP exports
  robot/                    URDF, meshes, ROS 2 launch files
  runs/                     every simulation and debug run, kept for comparison
  cache/                    rebuildable data (meshes, previews)
```

The **System Model** (`axiom.core.model`) holds the objects that several workspaces share:

| Object | Meaning | Seen in |
|---|---|---|
| Part | One physical part (R1, U1, chassis, motor). Has designator, value, footprint, 3D model, and properties per workspace. | PCB, CAD, BOM, robotics |
| Signal | One named signal (for example `MOTOR_L_PWM`). It is at once a PCB net, an MCU pin, an HMI event, a PLC tag and a wire. Renaming it renames it everywhere. | PCB, firmware, PLC, HMI, wiring |
| Pin assignment | Signal ↔ MCU pin (from the schematic). | Firmware, PCB |
| Link | A shared-model or live-data connection between two workspaces. | System links |
| Robot link/joint | Mechanical link with mass, inertia, mesh and a joint to its parent. | CAD, robotics |
| Run | One simulation or debug run with its engine, fidelity and limits. | Every workspace |

Rules:

1. Every change goes through a **Command** (`axiom.core.undo`). Commands are grouped into one undo step when the assistant applies a change set, so Ctrl Z undoes all of it.
2. The model emits **change events**; each workspace listens and refreshes its own view. That is how "change it once, see it everywhere" works without export/import.
3. Engine files (KiCad, FreeCAD) stay in their native formats so nothing is locked in. Axiom Studio keeps a mapping (KiCad symbol UUID ↔ Part id, net name ↔ Signal id) and re-syncs when either side changes.
4. The model file is plain JSON with a schema version, so it diffs well in git.

**Selection bus:** one app-wide selection (`axiom.core.selection`). When the user switches workspace, the carried item opens selected there, shown as a chip.

## 4. How each engine runs inside the app

| Engine | How it runs | What the user sees |
|---|---|---|
| KiCad (schematic, PCB) | (a) Axiom reads and writes `.kicad_sch` / `.kicad_pcb` itself with an S-expression parser in `axiom.engines.kicad`. (b) `kicad-cli` subprocess for ERC, DRC, netlist, Gerber, drill, STEP and SVG. (c) KiCad 9+ IPC API for live editing when KiCad's editor frame is hosted. | Phase 1: Axiom's own schematic/PCB views (rendered from the parsed files) and check results. Phase 2: KiCad's editor frame hosted inside the Circuit and PCB workspace (Win32 `SetParent` into a Qt `QWindow.fromWinId` container), so the user edits with KiCad tools without a second window. |
| ngspice | Shared library (`ngspice.dll`) loaded in the spice engine host through ctypes. | LTspice-style plots inside the Circuit simulation workspace. |
| FreeCAD / OpenCASCADE | 4.1 Engine host runs `FreeCADCmd` (FreeCAD's Python without GUI) for modelling, STEP import/export, mass properties and meshing. 4.2 The CAD viewport shows meshes the host exports. 4.3 Goal: run FreeCAD's GUI modules in the UI process (same Qt 6 / PySide6 major version) so its full 3D view and task panels sit in the Mechanical CAD workspace. This needs Axiom's Python to match FreeCAD's; the installer ships them together. | Parametric CAD inside Axiom's window. |
| KiCad StepUp | FreeCAD workbench in the freecad host; drives the two-way PCB ↔ CAD sync. | Sync proposals and a shared sync log. |
| OpenOCD | Subprocess. Axiom writes the config (interface + target) and talks to its Tcl port (6666) for flash/verify/reset, and to its GDB port (3333). | Flash, verify, reset buttons. |
| GDB (`arm-none-eabi-gdb`) | Subprocess in machine-interface mode (`--interpreter=mi3`), driven by Axiom's GDB/MI parser. | Breakpoints, stepping, call stack, variables, registers, like STM32CubeIDE's debug perspective. |
| GCC Arm, SDCC | Subprocess through `make`/CMake. Errors parsed into the Problems panel. | Ctrl B builds. |
| Renode | Subprocess with its monitor socket; GDB connects to it the same way as to OpenOCD. | Virtual board, same debugger screens. |
| ROS 2, Gazebo, MoveIt 2 | ros2 engine host. Native Windows (pixi/conda environment) first; WSL 2 if Gazebo on Windows is not reliable (its Windows support is best-effort upstream). Gazebo's 3D view is hosted like KiCad's frame, or streamed through `gz-gui` camera topics. | Robotics workspace with scene, URDF text and node graph. |
| CalculiX, Elmer, OpenFOAM, openEMS, Gmsh | Subprocesses in the solver queue. | Analysis and SI/EMC workspaces. |
| OpenPLC, Hopsan, QElectroTech, LVGL, Open Industry Project | Covered in later verticals with the same pattern (library or subprocess + Axiom's own screens). | Their workspaces. |

All proprietary tools stay out: LTspice, Proteus, STM32CubeMX/CubeIDE, TouchGFX, TIA Portal and Microchip XC are replaced by the open engines above.

## 5. Workspaces as plugins

Each workspace is a Python package under `axiom/workspaces/<name>/` that registers a `WorkspaceSpec`:

```python
WorkspaceSpec(id="pcb", title="Circuit and PCB", group="Electronics",
              hue="#4CC9F0", shortcut="Ctrl+2", factory=PcbWorkspace)
```

* The shell owns the common skeleton: title bar and menus, grouped rail (Start, Electronics, Automation, Mechanical, Verify and build), top bar with back/forward, breadcrumb and switcher, left tree, centre canvas, right inspector, bottom dock, assistant corner.
* A workspace only supplies its canvas, its left tree content, its inspector and its toolbar actions. Its "Familiar" keys live in the central shortcut registry (`core/shortcut_sets.py`, see [shortcuts.md](shortcuts.md)); the shell binds them while the workspace is open.
* Workspaces are loaded lazily the first time they are opened, so start-up stays fast.
* Third-party workspaces can be added later through the same registry (Python entry points group `axiom.workspaces`).

## 6. AI assistant layer

* Panel at the bottom right of every workspace (Ctrl J).
* Uses the user's **own API key**. Claude is the default provider (Anthropic Messages API, model chosen in Settings, default `claude-opus-5-5`); others can be added behind the same `AssistantProvider` interface. No account linking.
* The key is stored in **Windows Credential Manager** through the `keyring` library, never in project files, logs or exports. Settings shows usage and estimated cost with a monthly limit (warning at 80 %, pause at 100 %). Offline mode turns the assistant off.
* The assistant only sees the open project, the active workspace and the selection, and its header says so.
* It never edits the model directly. It returns a **ChangeSet**: a list of proposed operations, each marked added (+), changed (~) or found (▲), plus stated limits. The UI shows the preview; nothing changes until the user presses Apply. Apply turns the ChangeSet into one compound Command, so one Ctrl Z undoes it.
* It can never flash a board, download to a PLC or start a motor. Those operations are not in its tool list.
* Code: `axiom/assistant/`. `agent.py` runs the tool loop (manual loop, at most 12 model calls, append-only conversation); `llm.py` holds `AnthropicClient` (official SDK, beta Messages endpoint for `fallbacks="default"`, top-level prompt caching) and `FakeClient` for offline tests; `tools.py` is the registry; `builtin/` registers the per-workspace tools; `ops.py` defines every operation kind (describe, detail, validate, undoable command); `usage.py` estimates cost and keeps `assistant_usage.json` next to settings; `refresh.py` redraws open pages after Apply or undo; `panel.py` is the UI.
* A workspace adds its own tools with the `@tool(...)` decorator from `axiom.assistant.tools` (name, description, JSON input schema, workspace ids, `proposes=True` for tools that queue operations) and new operation kinds with `register_op`. Read tools return JSON text; propose tools return `ChangeOp`s and never change the project.

## 7. Build and test plan

| Level | What | Where it runs |
|---|---|---|
| Unit tests (pytest) | Project model, undo, selection, navigation history, KiCad S-expression parser/writer, GDB/MI parser, OpenOCD command builder, URDF generator, assistant ChangeSet logic | Cloud (Linux) and Windows |
| Headless UI tests (pytest-qt, `QT_QPA_PLATFORM=offscreen`) | Main window builds, rail switches workspaces, back/forward, switcher filter, settings save, assistant preview/apply/undo | Cloud (Linux, no screen) and Windows |
| Engine integration tests | Real `kicad-cli` ERC/DRC, real OpenOCD + GDB against Renode, real FreeCAD STEP export, URDF loaded by ROS 2 `check_urdf` | Windows PC, or cloud when the engine is installed; skipped (and reported as skipped) when the engine is missing |
| Hardware tests | Flash and debug a real STM32 board over ST-LINK | User's Windows PC with the board attached |
| Packaging | Windows installer build | Windows (GitHub Actions `windows-latest` runner later) |

Plain rule for reports: anything tested only headless in the cloud is labelled "tested without a Windows GUI". Nothing is labelled as working on Windows until it has been run there.

## 8. Order of work

1. Architecture (this document).
2. App skeleton: shell, rail, navigation, switcher, settings, assistant panel, project model.
3. Robot buggy vertical: KiCad import/export, STM32 build/flash/debug through OpenOCD and GDB, CAD through FreeCAD, URDF export for ROS 2 / Gazebo.
4. Factory cell vertical: wiring, PLC (OpenPLC), factory scene, Modbus/OPC UA links, HMI.
5. Remaining workspaces: simulation, SI/EMC, analysis, fluid power, instruments, documents, part builder.
