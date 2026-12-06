# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repository is

Two things live here, and they have different rules:

1. **Vendored upstream sources.** Every top-level folder except `axiom-studio/` (KiCad, FreeCAD, ngspice, ROS2-Jazzy, LVGL, OpenFOAM, etc., listed in `README.md`) is a shallow snapshot of an upstream repo taken 5 Dec 2026. No git history, no submodule contents (`.gitmodules` files are kept). Treat them as read-only reference: do not edit, reformat, or "fix" them, and keep each program's LICENSE/COPYING files. Changes belong upstream. To build one, follow the build instructions inside its own folder. When adding a program, add a row to the `README.md` table (folder, use, upstream URL, snapshot commit, license).
2. **Axiom Studio** (`axiom-studio/`), the original application in this repo. It lives on the `axiom-*` feature branches and PRs and is merged into `main` in stages. Check which branch has the latest code before starting work (`axiom-packaging` was the newest at time of writing).

The repo is large (~3.4 GB). Avoid repo-wide greps and globs; scope them to `axiom-studio/`.

## Axiom Studio commands

Python 3.12, Qt 6 (PySide6). Run from the `axiom-studio` folder (Windows PowerShell):

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .[test]        # add ,plc for Snap7 / pycomm3 / asyncua live PLC links
python -m axiom               # or: axiom-studio
pytest                        # UI tests run headless (QT_QPA_PLATFORM=offscreen)
pytest tests/path/test_x.py::test_name   # single test
```

- Tests for engines that are not installed are **skipped**, not failed; always report the skipped count.
- `pyproject.toml` sets `pythonpath = ["src"]`, so tests import from `src/` without installing.
- No lint config exists in `pyproject.toml`.
- CI: `.github/workflows/axiom-studio.yml` (tests) and `axiom-release.yml` (installer build, install/uninstall test, publish).
- Installer: `axiom-studio/packaging/` (see its README). `engines.json` lists every bundled Windows engine with a pinned sha256; a download without a checksum fails the build unless `-AllowUnpinned`. Linux-only engines (ROS 2 Jazzy, Gazebo Harmonic, MoveIt 2, OpenFOAM) ship as a managed WSL 2 distro built from `packaging/wsl/Dockerfile`, with `.cmd` wrappers in `engines\wsl\bin`. Tools are found through `discovery.find_engine`, which accepts `.cmd`/`.bat` wrappers.

## Axiom Studio architecture (read `axiom-studio/docs/architecture.md` for full detail)

- **Process model.** The UI process (Qt shell, project model, undo, assistant) never does heavy work. Each engine (kicad, freecad, spice, debug, ros2) runs as a child "engine host" talking **JSON-RPC 2.0 over stdio**, one JSON object per line. Large data (meshes, waveforms) goes through files in the project's `cache/`; the RPC message carries only the path. Children share a Windows Job Object with a 16 GB cap; heavy solvers (CalculiX, Elmer, OpenFOAM, openEMS) run one at a time in a queue under a nested 10 GB cap (`RLIMIT_AS` on Linux).
- **Shared project model.** A project is a folder with `project.axiom.json` (the System Model, plain JSON with schema version) next to native engine files (`.kicad_*`, `.FCStd`, URDF). Parts, Signals, Pin assignments, Links, Robot links/joints and Runs are shared across workspaces; a Signal is simultaneously a PCB net, MCU pin, PLC tag and HMI event, so renaming it renames it everywhere. Engine files stay in native formats; Axiom keeps mappings (e.g. KiCad symbol UUID to Part id) and re-syncs.
- **All model changes go through a Command** (`axiom.core.undo`). The model emits change events and each workspace refreshes itself; do not push data between workspaces by export/import. Cross-workspace selection goes through `axiom.core.selection`.
- **Workspaces are plugins.** Each is a package under `axiom/workspaces/<name>/` registering a `WorkspaceSpec(id, title, group, hue, shortcut, factory)`. The shell owns the skeleton (rail, top bar, tree, canvas, inspector, bottom dock, assistant); a workspace supplies only canvas, tree, inspector and toolbar actions. Workspaces load lazily. Keyboard shortcuts live in the central registry `core/shortcut_sets.py`, not in the workspaces.
- **AI assistant** (`axiom/assistant/`). It never edits the model directly: tools return a `ChangeSet` of `ChangeOp`s that the UI previews, and Apply turns it into one compound Command (one Ctrl+Z). Add per-workspace tools with `@tool(...)` from `axiom.assistant.tools` (`proposes=True` for tools that queue operations) and new operation kinds with `register_op`. Read tools return JSON text; propose tools must not change the project. The assistant must never get tools that flash a board, download to a PLC or start a motor. Tests use `FakeClient`, not the live API. The user's own API key lives in Windows Credential Manager (`keyring`), never in project files, logs or exports.

## Constraints specific to this project

- **Proprietary tools are replaced, never integrated or imitated:** LTspice, Proteus, STM32CubeMX/CubeIDE, TouchGFX, TIA Portal, Microchip XC. Workspaces copy a familiar tool's *layout and shortcuts only*, never its logos, icons or names.
- Licence is GPL-3.0-or-later; each bundled engine keeps its own licence, and `THIRD_PARTY_NOTICES.txt` is generated by `packaging/make_notices.py`.
- Results are engineering estimates, not safety or compliance certifications. Every simulated number should carry the engine that produced it and its limits.
- Status is early (0.1.0): not yet run on a real Windows PC with a screen or real hardware, and WSL 2 engines are untested end to end on Windows. See `docs/PROJECT_STATUS.md` before claiming a feature works, and `docs/ROADMAP.md` for what is left.
