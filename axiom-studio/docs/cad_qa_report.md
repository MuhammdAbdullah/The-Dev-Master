# CAD workspace QA on a real window

Date: 6 Dec 2026. Machine: Windows 11, three 1920x1080 monitors, Qt platform plugin `windows` (not offscreen), PySide6 with real Segoe UI fonts. The MainWindow was built in a script, opened on the CAD workspace and captured with `QWidget.grab()`. Native window grabs are client area only (no title bar). Screenshots are in the QA scratch folder `C:\Users\MuhammadA\qa_shots\` with the `qa_` prefix; two small ones are committed under `docs/img/`.

Not done: a human clicking with a mouse (clicks were `QToolButton.click()` and method calls), real 125%/150% Windows display scaling (emulated with `QT_SCALE_FACTOR=1.5`, one capture), Narrator/keyboard walk-through (only focus policy was checked), Documents drawing sheets with real geometry (see open items).

## Defects found

| # | Defect | Fixed | Evidence |
|---|---|---|---|
| 1 | Features ribbon at 1100 px wide: buttons squeezed, labels elided ("Ex...de", "Cir...ar pa...rn") | Yes: each ribbon row scrolls sideways (`RibbonScroll`), buttons keep full labels | qa_ribbons_1100.png (before), qa_d1100_cad_dark.png (after) |
| 2 | Rail: old workspace labels painted over the new ones after a workspace change (deleteLater is late) | Yes: widget hidden at once | qa_probe.png (before) |
| 3 | Spin boxes (every workspace, both themes) drew blank up/down buttons; combo arrows unreliable | Yes: arrow pictures generated and referenced in the style sheet | qa_sketch_canvas.png (before), qa_dlg_*.png (after) |
| 4 | Properties tab: 16 parameter rows squashed to slivers, unreadable, no scrolling | Yes: page scrolls; spin/combo/line edit min height 20 px; sketch page scrolls too | qa_left_properties.png (before) |
| 5 | 3D shaded view wrong: the top face of a plate showed folds and wedges (software painter sorted big and thin triangles by their centre) | Mitigated: long triangles are split (`ui/mesh_refine.py`) so the sort is right. Not a true depth buffer, so very concave parts can still sort wrongly | qa_part_shaded.png (after); docs/img/cad_qa_part_after.png |
| 6 | Wireframe mode drew every mesh triangle (looked like a mesh, with slivers) | Yes: only feature edges (sharp or open) | qa_view_wireframe.png (before) |
| 7 | View cube label "RIGHT" clipped on a foreshortened face | Yes: label shrinks to fit, hidden when the face is edge-on | qa_view_wireframe.png |
| 8 | View toolbar Section view and Hide buttons greyed out as "planned" although both work | Yes: Section opens the section dialog; Hide opens a menu (hide/show per body, show all) | qa_part_shaded.png |
| 9 | Right task pane "Appearances is planned and not built yet" although colours work | Yes: real pane with a Choose colour button; tab icon no longer grey | qa_task_3.png (before) |
| 10 | Tree footer "Rollback bar (planned)" although right-click roll back/forward works | Yes: reads "Rollback: right-click a feature", tooltip says only dragging is planned | qa_part_shaded.png |
| 11 | Tree said "Solid bodies (0)" with a feature part, and "1 entities" | Yes | qa_part_shaded.png |
| 12 | Roadmap names cut with "..." in the 350 px pane | Yes: names wrap | qa_d1100_cad_dark.png |
| 13 | Scrollbars (roadmap, ribbon) used Qt's hatched default inside the dark theme | Yes: thin themed scrollbars | qa_c1100_cad_dark.png (before) |
| 14 | Status bar "Editing part" clipped at 1100 px; search box hid the last ribbon tab | Yes (smaller gaps, search box 170 px) | qa_d1100_cad_dark.png |
| 15 | Ribbon grew 80 px too tall after item 1 (scroll area grabs spare height) | Yes (size policy Maximum) | found and fixed during this QA |

## Checked and fine

- All ribbon tabs at 1100, 1400, 1920 px (only Features needed more than 1024 px; it now scrolls). Planned buttons are greyed and tagged "Planned".
- Every enabled ribbon button was clicked in the real window: no exception. 24 dialogs and pickers were opened (feature dialogs, reference plane/axis/point, appearance, insert component, fastener, section view, version history, sheet metal base flange, sketch on plane): all opened fully on screen and were captured (qa_dlg_*.png). Reference dialogs are 631 px high (fits 1080p, tight on 768p).
- Light global theme: CAD page keeps its own light workspace theme, chrome switches; text readable (qa_c1100_cad_lighttheme.png).
- Perspective, front view, wireframe, view cube, sketch canvas with line/circle dimensions (qa_view_*.png, qa_sketch_canvas.png). 150% scale: layout holds (qa_d150_cad_dark.png).

## Open items (not fixed)

- The Relations button opens a modal popup menu; it could not be driven by the script (not a defect, untested visually).
- Documents (`qa_d150_docs_open_bom.png`): the output list on the left elides names ("Combined BOM (CSV): n...") and the footnote still says hidden lines, sections and GD&T need FreeCAD TechDraw, which the drawing wave has since built. Documents is outside this QA's area.
- The Drawing ribbon tools (Section, Detail, GD&T, Sheet format) only set options and give no visible feedback on the CAD page; the sheets themselves were not captured.
- Painter's-algorithm 3D rendering remains approximate; a z-buffer would be the real fix.
- Tab order was not walked with a keyboard; only that every ribbon button is focusable.

## Regression tests (headless, `tests/test_cad_qa.py`)

Ribbon methods exist and are callable; every button has a tooltip; enabled buttons never say planned, disabled ones carry the tag; view toolbar section/hide live; hide menu contents; Appearances pane real; panels scroll; ribbon buttons keep full width at 1100 px; rail leaves no stale buttons; theme arrows exist as 9x5 PNGs; triangle refinement conserves area and edge limit.


# Second pass (qa3): the open items of the first pass

Same machine and method (native `windows` Qt platform, `QWidget.grab()`, scratch folder `qa3_shots` in the user profile, prefix `qa3_`). Added this time: synthetic mouse events through `QTest` on the native platform, `QT_SCALE_FACTOR` 1.25 and 1.5 with high-DPI scaling on, and the drawing sheets rendered to 2400 px with real text. Still not done: a human with a physical mouse, real Windows display scaling (emulated by the Qt scale factor), a screen reader.

| # | Gap from the first pass | Result | Evidence |
|---|---|---|---|
| 1 | Relations popup hung the script | Cause: `QMenu.exec()` ran a nested event loop. Now the menu is built once (`relation_menu()`), shown with `popup()`, and a click calls `pick_relation(kind)`. Screenshot taken | qa3_relations_menu_before.png (menu open on screen); test `test_relations_menu_does_not_block_and_can_be_driven` |
| 2 | Documents list elided names, stale footnote | Left list 320 px wide (still a splitter), a tooltip with the full name and state on every row, footnote rewritten (no TechDraw). Preview now fits the whole sheet in the tab (title block was cut off) | qa3_docs_before.png, qa3_docs_after_gdt.png; test `test_documents_list_has_tooltips_room_and_a_current_footnote` |
| 3 | Drawing ribbon tools gave no feedback | Section, Detail, GD&T, Sheet format and Auto dimensions now save, put the result on the CAD status line and switch to Documents with the CAD part sheet drawn. With no part yet they say so and keep the option. Sheets captured at 2400 px: GD&T frames were drawn over the detail view on ANSI A (fixed, `free_spot`); ISO A3 sheet had no defect | qa3_sheet_ansi_before.png / qa3_sheet_ansi_after.png, qa3_sheet_iso_before.png / _after.png; tests `test_drawing_tools_show_the_sheet_and_set_a_status_line`, `test_gdt_frames_stay_clear_of_the_detail_view` |
| 4 | Real mouse input untested | Orbit (40 px gives 20 degrees), wheel zoom (x1.15 per notch), click pick (edge picked), sketch line drawing with grid snap and closing snap all behave. Two defects fixed: any button orbited and picked (a right click on empty space cleared the selection) and there was no pan. Now left orbits and picks, middle pans, the right button is left to the gesture wheel and context menu | tests `test_mouse_orbit_pan_zoom_and_right_button`, `test_right_click_on_empty_space_keeps_the_selection`, `test_sketch_canvas_real_mouse_draws_a_snapped_closed_loop` |
| 5 | HiDPI | Every ribbon tab and 23 dialogs captured at 1.25 and 1.5; a script compared each button, check box and label text with its widget size: no clipped text. One real problem: the reference plane, axis and point dialogs were 600 px tall for every method (nine point rows for an offset plane). They now show only the inputs of the chosen method (about 250 px for an offset plane) | qa3_hidpi1.5_tab_*.png, qa3_hidpi1.5_dlg_*.png, qa3_hidpi1.25_*; test `test_reference_dialog_shows_only_the_inputs_of_the_method` |
| 6 | Keyboard | Walked every feature, section, reference, appearance and sheet metal dialog: the first input has the focus, Tab runs top to bottom without skipping a widget, Enter accepts, Esc cancels. No defect found; locked in by tests. Mouse and key summary added to `docs/shortcuts.md` | 28 parametrised cases in `test_dialog_keyboard_...` |
| 7 | Depth ordering of concave parts | New pure numpy z-buffer (`ui/zbuffer.py`): per-pixel depth test, hidden feature edges removed per pixel, 2x supersampling when idle and none while orbiting. Used for up to 3000 triangles (pure Python loop per triangle); above that, or without numpy, the painter's path is kept. Honest result: the existing split-triangle painter was already right on the test parts, including a cyclic overlap of three bars; the visible gain is cleaner edge lines (the painter drew broken dashes on vertical edges of the pocket) and a guaranteed order for interpenetrating faces | docs/img/cad_qa3_concave_painter.png (before) and docs/img/cad_qa3_concave_zbuffer.png (after); test `test_zbuffer_resolves_a_cyclic_overlap` |

## Still open after the second pass

- Cost of the z-buffer: about 0.1 s per frame at 730 x 440 when idle for small meshes; bigger windows and meshes near the 3000 triangle limit will be slower. Orbiting skips supersampling. Not measured on a 4K screen.
- Parts above 3000 triangles still use the painter's algorithm and can mis-sort very concave shapes.
- The detail circle drawn on the front view can cross a dimension line when the detail sits on the dimensioned edge, and the section arrow label can touch the height dimension on small views (seen in the ANSI A sheet). Not fixed.
- Middle-drag pan is new and untested with a physical mouse; touchpads without a middle button cannot pan yet.
- Dialogs asking for text (`QInputDialog`) are native Qt static dialogs that block; they were not screenshotted.
