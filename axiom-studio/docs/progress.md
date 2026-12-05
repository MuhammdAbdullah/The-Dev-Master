# Progress

Last updated: 5 December 2026. Plain status of what works. "Tested headless" means it ran in automated tests on Linux without a screen; it has **not** yet been run on Windows with a real display unless stated.

## Works (tested headless)

- Shared project model: parts, signals (rename once, every view updates), MCU pin map, links, robot links/joints, runs. Saved as `project.axiom.json` in a project folder with standard subfolders.
- Undo/redo across workspaces, including grouped steps (one Ctrl Z undoes a whole assistant change).
- Main window: menus, grouped rail (Start, Electronics, Automation, Mechanical, Verify and build), colour strip, breadcrumb, back/forward (Alt Left/Right), Ctrl 1-9, Ctrl Tab switcher with filter, Ctrl M workspace map, Ctrl K search, bottom dock (Console, Problems, Signals, Terminal).
- Settings screen: theme, Pro/Field/Learn mode, layout preset, AI provider/model/key/offline/monthly limit, memory limits, engine discovery. The key is stored through the OS keychain (Windows Credential Manager) and never written to settings or logs.
- AI assistant panel (Ctrl J): shows what it can see, previews every change (+ / ~ / ▲ and limits), nothing changes until Apply, one undo step, refuses hardware actions. Uses Claude through the official Anthropic SDK with the user's own key.
- Project hub with brief, workspace readiness table, engine status and the Robot buggy RB-1 starter template.

## Not working yet

- Real call to the Claude API has not been made from here (no key in the cloud); it is covered by a scripted test provider only.
- Co-simulation Run button: says plainly that it is not built yet.
- Workspaces other than the hub show an honest "not built yet" page with their planned engines. Circuit and PCB, Firmware, CAD and Robotics are being built next (robot buggy vertical).
- No Windows installer yet; run from source.
- Not yet run on Windows with a real screen.
