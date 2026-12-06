# Keyboard shortcuts

Every key in Axiom Studio lives in one registry, `src/axiom/core/shortcut_sets.py`, read by `src/axiom/core/shortcuts.py`. Each workspace uses the keys of the paid tool its users already know, so an Altium user can press P then W, a SOLIDWORKS user Ctrl+7, a TIA Portal user Shift+F2 and a STM32CubeIDE user F6 without learning anything new.

**What is copied:** layout conventions, workflow and key assignments only. No logos, icons, names, fonts, sounds or other assets of those products are used in the app. The tool names appear only in the help text and this document to say which conventions a workspace follows; Axiom Studio is not affiliated with their makers, and the names are trademarks of their owners. (Agreed with the project owner on 5 December 2026.)

## How it works

- **Per workspace:** keys are bound when the workspace opens and released when it closes. A workspace key wins over a global key while that workspace is open (for example Ctrl+1 is *Front view* in Mechanical CAD and *go to workspace 1* elsewhere). The global action stays in its menu.
- **Sub-contexts:** Circuit and PCB has separate schematic and board keys, like the familiar tool's two editors. They follow the Schematic / PCB tab.
- **Modal keys** (Space to rotate while placing, Shift+Space for corner modes while routing) and mouse gestures are listed for reference. They belong to the running tool, so they never clash with editor keys.
- **Planned keys:** a key whose action is not built yet is reserved with its familiar meaning, shown as "planned", and not bound. The global key it would hide keeps working until the action exists.
- **Help overlay:** F1 (or Ctrl+/, or Ctrl+Shift+L in Firmware) shows the open workspace's keys with a filter box. Esc or F1 closes it.
- **Settings > Keyboard shortcuts:** pick a workspace, double-click a key to change it (several keys: separate with |; chords like `P, W`). Clashes and prefix problems (a single key that starts another key's chord) are listed at once. Changes are saved straight away; only changed keys are stored, so Reset returns to the documented defaults.
- **Cheat sheet:** from the overlay or Settings, save as PDF or HTML, or print. Each row says "works now" or "planned".
- **Tests:** `tests/test_shortcuts.py` checks normalisation, that the shipped sets have no clashes, the documented keys (P, W; Ctrl+W; Shift+Space; Ctrl+1..8; Ctrl+Q; F5-F8; Shift+F2; Alt+R...), that every named handler exists, shadowing, the Settings editor, the overlay and the PDF.

## Sets and sources

Counts are for this version. "Works now" counts actions whose handler exists in Axiom today.

| Workspace | Keys follow | Actions | Work now | Checked against |
|---|---|---|---|---|
| Circuit and PCB | Altium Designer | 58 | 11 | [link](https://www.altium.com/documentation/altium-designer/shortcut-keys-schematic-editors), [link](https://www.altium.com/documentation/altium-designer/shortcut-keys/pcb-editors) |
| Circuit simulation | LTspice (version 24 and later keys) | 31 | 10 | [link](https://www.analog.com/en/resources/technical-articles/ltspice-keyboard-shortcuts.html) |
| Firmware and MCU | STM32CubeIDE (Eclipse key bindings) | 20 | 13 | [link](https://wiki.st.com/stm32mcu/wiki/STM32CubeIDE:Tips%26Tricks), Eclipse CDT default key bindings |
| Touchscreen designer | TouchGFX Designer | 14 | 5 | [link](https://support.touchgfx.com/docs/development/ui-development/working-with-touchgfx/keyboard-shortcuts) |
| Signal integrity and EMC | Axiom keys (no single familiar tool) | 2 | 2 | — |
| Electrical drawing and panel | EPLAN | 19 | 10 | [link](https://www.eplan.help/en-us/infoportal/content/Plattform/2025/Content/htm/gededitgui_k_tastaturbefehle.htm) |
| PLC programming | TIA Portal | 18 | 10 | [link](https://support.industry.siemens.com/cs/attachments/48697265/48697265_STEP7_KeyControl_e.pdf), TIA Portal V13 keyboard shortcut list (copy at pdfcoffee.com) |
| Fluid power | FluidSIM | 3 | 2 | [link](https://documentation.help/fl_sim_h/fl_sim_h_14.htm) |
| Factory scene | Factory I/O | 8 | 4 | [link](https://docs.factoryio.com/manual/shortcuts-controls/) |
| System links and comms | Axiom keys (no single familiar tool) | 2 | 2 | — |
| Mechanical CAD | SOLIDWORKS | 39 | 23 | [link](https://cdn-dev.goengineer.com/solidworks-keyboard-mouse-quick-reference-guides.pdf), SOLIDWORKS help: Keyboard Shortcuts |
| Analysis | Axiom keys (no single familiar tool) | 2 | 2 | — |
| Robotics | Axiom keys (no single familiar tool) | 3 | 3 | — |
| Virtual instruments | Axiom keys (no single familiar tool) | 3 | 3 | — |
| Documents and manufacturing | Axiom keys (no single familiar tool) | 3 | 3 | — |
| Part builder | Axiom keys (no single familiar tool) | 3 | 3 | — |

Notes on choices:

- **Circuit and PCB:** schematic and board keys come from the published Altium Designer shortcut pages (P, W wire; P, P part; V, D fit document; Ctrl+W interactive routing; Shift+Space corner modes; Space rotate; X / Y mirror; L flip side; 1 / 2 / 3 board planning / 2D / 3D; T, D design rule check). Mouse follows it too: wheel scrolls, Shift+wheel scrolls sideways, Ctrl+wheel zooms at the pointer, right-drag pans (left-drag also pans in Axiom's simple board view). Most PCB editing keys are "planned" because the schematic and board editors are not yet inside Axiom (KiCad hosting is phase 2).
- **Circuit simulation:** LTspice 24 and later keys (W wire, R resistor, Ctrl+R rotate, Ctrl+E mirror, Space zoom to fit, Alt+R run). Older LTspice used F2-F9 for modes; the newer set is used. Ctrl+R no longer runs the simulation (it is Rotate in LTspice); F5 still runs as an Axiom extra.
- **Firmware and MCU:** STM32CubeIDE's published debug keys (F11 debug, Ctrl+F11 run, F5 step into, F6 step over, F7 step return, F8 resume, Ctrl+B build) plus the Eclipse defaults it inherits (Ctrl+Shift+B breakpoint, Ctrl+F2 terminate, Ctrl+/ toggle comment, Ctrl+L go to line). Ctrl+F11 opens the same "Flash real board?" confirmation as the Flash button; nothing is written without that Yes.
- **Mechanical CAD:** SOLIDWORKS keys (Ctrl+1..8 standard views, Space orientation, F zoom to fit, Z / Shift+Z zoom, arrows rotate 15°, Shift+arrows 90°, Ctrl+B rebuild, Ctrl+Q force rebuild). Ctrl+Shift+arrow was requested but no SOLIDWORKS source for it was found, so it is not assigned. The CAD screen file is owned by the main build branch; its keys are driven through `ui/shortcut_adapters.py` only.
- **PLC programming:** TIA Portal keys (Ctrl+B compile, Ctrl+L download, Ctrl+K online, Ctrl+M offline, Ctrl+R insert network, Shift+F2 NO contact, Shift+F3 NC contact, Shift+F5 empty box, Shift+F7 coil, Shift+F8 / Shift+F9 open / close branch). The ladder element keys come from a TIA Portal V13 key list; newer TIA versions let users remap them, so check yours.
- **Electrical drawing:** EPLAN keys (Ins symbol, Alt+Ins device, Ctrl+D properties, PgUp/PgDn pages, F12 page navigator, Alt+3 whole page, Ctrl+Shift+P check project).
- **Touchscreen:** TouchGFX Designer keys (F4 generate code, F5 run simulator, F6 program target, A widget menu, Del delete).
- **Fluid power:** FluidSIM (F9 start, F8 pause). **Factory scene:** Factory I/O has no run/edit keys, so F5 / F6 are Axiom keys; its other keys (F4 drivers, PgUp/PgDn cameras, F12 screenshot) are reserved.
- **Signal integrity, analysis, robotics, instruments, documents, part builder, links:** no single familiar tool; Axiom keys are marked "[Axiom key]".

## Edit keys everywhere

These global keys work in every workspace (added on branch axiom-tier1-basics, 6 December 2026). A workspace key with the same keys still wins while that workspace is open.

| Key | Action |
|---|---|
| Ctrl+X / Ctrl+C / Ctrl+V | Cut, copy, paste (schematic and PCB parts, or text in the focused text box) |
| Ctrl+D | Duplicate the selection |
| Ctrl+A | Select all |
| Ctrl+F / Ctrl+H | Find / find and replace across the project |
| Ctrl+P | Print the open workspace |
| Ctrl+Shift+E | Export the open workspace to PDF |
| F9 (schematic) | Run the simulation from the drawn schematic (LTspice and Altium use F9-style run keys too) |

Measure, Add note and Add revision cloud are in the Edit menu with no default key.

## Adding a key

Add one line to `shortcut_sets.py` with the workspace's helper, the documented key and a `method` (a method of the workspace, `child.method`, `adapter:function` in `ui/shortcut_adapters.py`, or `@window_method`). Leave `method` empty to reserve a planned key. Run `pytest tests/test_shortcuts.py`; it fails on clashes and on handlers that do not exist.

Screenshots: `docs/screenshots/shortcuts/` (made by `docs/screenshots/take_shortcut_screenshots.py`).
