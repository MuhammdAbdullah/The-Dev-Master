# Packaging: one Windows installer with every engine inside

Owned by the packaging thread. The build runs in `.github/workflows/axiom-release.yml`.

## How a build works

1. **Linux engines (job `wsl-rootfs`, Ubuntu runner).** `wsl/Dockerfile` builds Ubuntu 24.04 with ROS 2 Jazzy, Gazebo Harmonic, MoveIt 2, ros2_control, OpenFOAM (Ubuntu's v1912, the same version the cloud tests use), CalculiX, Gmsh and sigrok-cli, plus solvers Ubuntu does not package, built from pinned tags by `wsl/build_solvers.sh` in a separate Docker stage: openEMS 0.37 (with CSXCAD and their Python modules), Elmer 26.2.1, FastHenry2 and SU2 8.3.0 (checksum-verified binary). `wsl/selftest.sh` must pass inside the image. The image is exported with `docker export` (the tar format `wsl --import` reads), gzipped, split into parts under GitHub's 2 GB file limit, and kept as a pre-release named `axiom-wsl-rootfs-<recipe hash>`. It is rebuilt only when a file in `wsl/` changes.
2. **Windows engines (job `package`, Windows runner).** `bundle_engines.ps1` reads `engines.json`, downloads each engine, checks its sha256, unpacks or silently installs it into a staging folder and copies it to `engines\<id>`. It also checks and joins the Linux parts into `engines\wsl\rootfs\axiom-wsl.tar.gz` and writes one `.cmd` wrapper per Linux tool into `engines\wsl\bin`.
3. **Checks on the real Windows runner.** Packaging tests, then the engine self-check starts every bundled Windows engine, then PyInstaller, then the app's own smoke test.
4. **Notices and installer.** `make_notices.py` writes `THIRD_PARTY_NOTICES.txt` (every engine with its licence files, the WSL package list, every Python package). Inno Setup builds `AxiomStudio-Setup-<ver>.exe` plus `-1.bin`, `-2.bin`... (disk spanning, because GitHub release files must be under 2 GB).
5. **Install test.** The workflow installs silently, runs the installed self-check, uninstalls silently and fails if any file or the uninstall registry entry is left.
6. **Publish.** `axiom-studio` pushes replace the `axiom-studio-latest` pre-release; `axiom-packaging` pushes replace `axiom-studio-packaging-preview`.

## engines.json fields

| Field | Meaning |
|---|---|
| `id` | Folder name under `engines\`. The app finds programs at `engines\<id>\bin\<name>.exe` (or `.cmd`). |
| `version` | Pinned version, or `latest` (the GitHub release tag is then recorded in `BUNDLED.json`). |
| `licence`, `homepage`, `source`, `used_by` | Copied into the notices. `source` points at the exact source of that version. |
| `required` | `true`: the build fails if this engine cannot be bundled or does not start. `false`: the build notes it and goes on. |
| `download.kind` | `github` (release asset; `asset` may use `*`), `url` (plain download), `choco` (Chocolatey package, which checks its own checksum). |
| `sha256` | Pinned checksum. GitHub assets are also checked against GitHub's own `digest`. A download with no known checksum stops the build unless `-AllowUnpinned` is given; it is then marked UNPINNED in the notices. |
| `unpack` | `7z`, `zip` (both via 7-Zip), `nsis` (silent install with `/S /D=<staging folder>`), `none`. |
| `copies` | What to copy from the unpacked files: `from` `.` = everything, `*` = the single top folder, or a sub-folder; `to` = sub-folder of `engines\<id>`. |
| `checks` | Self-check: run `exe` (relative to `engines\<id>`) with `args` and look for the regular expression `expect` in its output. `args: null` means "file must exist" (DLLs). |
| `python_engines` | Engines that come as Python wheels (installed by pip, frozen into the app by PyInstaller, listed in the notices). `import_check` is the module the app imports at start of the workspace that uses it. |
| `wsl.tools` | Linux programs that get a Windows wrapper `engines\wsl\bin\<tool>.cmd`. |
| `wsl.checks` | Self-check run inside the distro through `/opt/axiom/run`. |

## Why WSL 2 for ROS 2 and Gazebo

ROS 2 Jazzy, Gazebo Harmonic and MoveIt 2 are built and tested by their projects on Ubuntu 24.04. On native Windows, ROS 2 works (pixi/RoboStack) but Gazebo is marked experimental and MoveIt 2 is not supported, and OpenFOAM has no maintained native Windows build. A managed WSL 2 distro runs the same packages the projects test, shows Gazebo and RViz windows through WSLg on Windows 11, and is a single file that the installer ships, so nothing is downloaded at install time. The cost: WSL 2 must be on (one admin prompt and a restart the first time) and the PC needs virtualization on in its firmware. The setup window (`axiom_setup.py`, installed as `Axiom Engine Setup.exe`) walks through both steps with a progress bar.

## Files

| File | Purpose |
|---|---|
| `engines.json` | What to bundle, where from, checksums, self-checks. |
| `bundle_engines.ps1` | Downloads, verifies and unpacks the engines (Windows runner). |
| `wsl/Dockerfile`, `wsl/wsl.conf`, `wsl/axiom-run`, `wsl/selftest.sh` | The Linux engines distro and its launcher (converts `C:\...` arguments to `/mnt/c/...`). |
| `engine_check.py`, `axiom_setup.py` | Self-check, WSL set-up, uninstall helpers, and the setup window. |
| `make_notices.py` | `THIRD_PARTY_NOTICES.txt`. |
| `axiom-studio.spec` | PyInstaller: `Axiom Studio.exe` and `Axiom Engine Setup.exe` in one folder. |
| `installer.iss` | Inno Setup: silent install, tasks, uninstall (removes the WSL distro; `/PURGE` or "Yes" also removes settings and the saved API key). |
| `tests/` | Packaging tests (`pytest packaging/tests`). |
