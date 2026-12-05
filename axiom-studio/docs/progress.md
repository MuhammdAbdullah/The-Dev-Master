# Progress

Last updated: 5 December 2026. Plain status of what works. "Tested headless" means it ran in automated tests on Linux without a screen; it has **not** yet been run on Windows with a real display unless stated.

## Works (tested headless)

- Shared project model: parts, signals (rename once, every view updates), MCU pin map, links, robot links/joints, runs. Saved as `project.axiom.json` in a project folder with standard subfolders.
- Undo/redo across workspaces, including grouped steps (one Ctrl Z undoes a whole assistant change).
- Main window: menus, grouped rail (Start, Electronics, Automation, Mechanical, Verify and build), colour strip, breadcrumb, back/forward (Alt Left/Right), Ctrl 1-9, Ctrl Tab switcher with filter, Ctrl M workspace map, Ctrl K search, bottom dock (Console, Problems, Signals, Terminal).
- Settings screen: theme, Pro/Field/Learn mode, layout preset, AI provider/model/key/offline/monthly limit, memory limits, engine discovery. The key is stored through the OS keychain (Windows Credential Manager) and never written to settings or logs.
- AI assistant panel (Ctrl J): shows what it can see, previews every change (+ / ~ / ▲ and limits), nothing changes until Apply, one undo step, refuses hardware actions. Uses Claude through the official Anthropic SDK with the user's own key.
- Project hub with brief, workspace readiness table, engine status and the Robot buggy RB-1 starter template.

- Touchscreen designer: reads and writes LVGL 9.4 XML (screens, globals.xml subjects and images), imports a picture and guesses button areas (each marked amber until you confirm it), edit with undo, Check finds unbound buttons and bad bindings. Simulate runs the XML events (set, increment, screen load, C callbacks logged) and feeds a simple DC motor model. Real motors: a serial line protocol ("M left 40") with a generated board-side C snippet and a STOP ALL button; only the user can connect it. Export writes the XML plus C glue that loads it and sends subject changes to motors.
- Documents and manufacturing: combined BOM (model parts + board footprints, filter by source, change marks against a saved revision), pick-and-place CSV, generated build instructions, A3 drawings with title block (exploded view with balloons, parts list and explode slider; three-view part drawings with overall dimensions) as PDF, SVG and DXF, assembly bodies as STEP. Every output records what it was built from and turns amber ("out of date") when the project changes.
- Part builder: part number decoding (STM32 naming rules, a small table of common parts including every RB-1 sensor) and datasheet PDF reading (package, size, pitch, supply range, bus, I2C address, pin table), every value with its source page and a Checked box. Builds a KiCad 8 symbol, an IPC-7351-style footprint (SOIC/TSSOP/HTSSOP/SSOP/MSOP, SOT-23, QFN/DFN/LGA, LQFP/TQFP, DIP, chip passives), a STEP body, an ngspice behaviour stub and an STM32 HAL driver stub (I2C, SPI, ADC or GPIO). Add to project is blocked until every flagged value is checked.
- Own STEP writer (planar B-rep, AP214). Checked by loading the files in OpenCASCADE through gmsh in the tests: volumes match.

## Not working yet

- Real call to the Claude API has not been made from here (no key in the cloud); it is covered by a scripted test provider only.
- Co-simulation Run button: says plainly that it is not built yet.
- Workspaces other than the hub show an honest "not built yet" page with their planned engines. Circuit and PCB, Firmware, CAD and Robotics are being built next (robot buggy vertical).
- No Windows installer yet; run from source.
- Touchscreen preview is drawn by Axiom from the XML, not by LVGL: fonts, themes, flex layout and animations are approximate. LVGL's own renderer (PC simulator) inside the window is not built yet. Real-motor link not tested against a board.
- Documents: drawings use bounding boxes from the model, not real CAD geometry (needs FreeCAD TechDraw); no XLSX yet (CSV only); Gerber and board STEP need kicad-cli, which is not installed in the cloud tests (reported as skipped). Wiring and terminal lists, firmware release pack and the test report are not built yet.
- Part builder: datasheet reading works on PDFs with a text layer only (no OCR); pin tables are found only when printed as "number name description" rows; generated footprints are simplified, so KiCad's reviewed library footprint is used whenever the part's table names one. SPICE output is a behaviour stub, not a real model. Not yet reachable from the assistant or Ctrl K.
- Not yet run on Windows with a real screen.
