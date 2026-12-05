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

## Notes

- ngspice comes from its official 47 release source tarball, because its git server could not be reached when this snapshot was made. LTspice itself is closed source, so it is not included.
- Some projects (FreeCAD, GIMP, Hopsan, LibreOffice, QElectroTech) use git submodules. Their `.gitmodules` files are kept, but the submodule contents are not included. Fetch them from the URLs listed in each `.gitmodules` before building.
- To build a program, follow the build instructions in its own folder.
- For the latest code, issues and contributions, use the upstream repositories above.
