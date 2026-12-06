"""Default shortcut sets: each workspace uses the keys of the paid tool its users already know.

Every key below was checked against the tool maker's published shortcut list (sources are listed
per workspace in SCOPES and in docs/shortcuts.md). Only layout, workflow and keys are copied;
no logos, icons, names or other assets are used in the app. Keys marked origin="axiom" are Axiom
Studio's own additions where the familiar tool has no key for that action.

Methods: "name" calls page.name(*args); "child.name" calls page.child.name(*args);
"adapter:fn" calls ui.shortcut_adapters.fn(page, *args); "@action" is a main-window action.
An action whose method is missing on the workspace is shown as "planned" and is not bound.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

from .shortcuts import EDITOR, GLOBAL, ScopeInfo, ShortcutDef  # records

ALL_SHORTCUTS: list[ShortcutDef] = []  # filled below, in display order


def _set(scope: str):  # returns a helper that adds actions to one scope
    def add(name: str, label: str, keys: str, category: str, context: str = EDITOR, method: str = "", args: tuple = (), origin: str = "familiar", note: str = "", builtin: bool = False) -> None:  # one action
        key_list = tuple(k.strip() for k in keys.split("|") if k.strip())  # "A|B" means two alternative keys
        ALL_SHORTCUTS.append(ShortcutDef(f"{scope}.{name}", scope, label, key_list, category, context, method, args, origin, note, builtin))  # store it
    return add  # the helper


# ---------------------------------------------------------------- everywhere (Windows conventions)
g = _set(GLOBAL)  # global helper
g("new_project", "New project", "Ctrl+N", "File", method="@new_project", origin="axiom")  # File > New
g("open_project", "Open project", "Ctrl+O", "File", method="@open_project", origin="axiom")  # File > Open
g("save", "Save project", "Ctrl+S", "File", method="@save_project", origin="axiom")  # File > Save
g("exit", "Exit", "Alt+F4", "File", method="@close", origin="axiom")  # File > Exit
g("undo", "Undo", "Ctrl+Z", "Edit", method="@undo", origin="axiom")  # Edit > Undo
g("redo", "Redo", "Ctrl+Y", "Edit", method="@redo", origin="axiom")  # Edit > Redo
g("cut", "Cut", "Ctrl+X", "Edit", method="@cut", origin="axiom", note="Windows standard; text boxes keep their own")  # Ctrl+X
g("copy", "Copy", "Ctrl+C", "Edit", method="@copy", origin="axiom", note="Windows standard; text boxes keep their own")  # Ctrl+C
g("paste", "Paste", "Ctrl+V", "Edit", method="@paste", origin="axiom", note="Windows standard; text boxes keep their own")  # Ctrl+V
g("duplicate", "Duplicate", "Ctrl+D", "Edit", method="@duplicate", origin="axiom")  # Ctrl+D
g("select_all", "Select all", "Ctrl+A", "Edit", method="@select_all", origin="axiom")  # Ctrl+A
g("find", "Find", "Ctrl+F", "Edit", method="@show_find", origin="axiom")  # Ctrl+F
g("replace", "Find and replace", "Ctrl+H", "Edit", method="@show_find", args=(True,), origin="axiom")  # Ctrl+H
g("print", "Print", "Ctrl+P", "File", method="@print_workspace", origin="axiom")  # Ctrl+P
g("print_preview", "Print preview", "", "File", method="@print_preview", origin="axiom")  # no key
g("export_pdf", "Export PDF", "Ctrl+Shift+E", "File", method="@export_pdf", origin="axiom")  # Ctrl+Shift+E
g("measure", "Measure on the drawing", "", "Tools", method="@canvas_tool", args=("measure",), origin="axiom", note="the PCB board keeps its own Ctrl+M measure")  # no key
g("add_note", "Add note", "", "Tools", method="@canvas_tool", args=("note",), origin="axiom")  # no key
g("add_cloud", "Add revision cloud", "", "Tools", method="@canvas_tool", args=("cloud",), origin="axiom")  # no key
g("switcher", "Switch workspace", "Ctrl+Tab", "Navigation", method="@show_switcher", origin="axiom")  # switcher
g("map", "Workspace map", "Ctrl+M", "Navigation", method="@show_map", origin="axiom")  # map
g("back", "Back", "Alt+Left", "Navigation", method="@go_back", origin="axiom")  # history back
g("forward", "Forward", "Alt+Right", "Navigation", method="@go_forward", origin="axiom")  # history forward
g("search", "Search everything", "Ctrl+K", "Navigation", method="@focus_search", origin="axiom")  # search box
g("assistant", "Assistant", "Ctrl+J", "Tools", method="@toggle_assistant", origin="axiom")  # AI panel
g("settings", "Settings", "Ctrl+,", "Tools", method="@open_settings", origin="axiom")  # settings
g("help_keys", "Keyboard shortcuts (help overlay)", "F1|Ctrl+/", "Help", method="@show_shortcut_help", origin="axiom", note="F1 also opens the key list in the PCB tool")  # overlay
for _i, _ws in enumerate(("hub", "pcb", "sim", "firmware", "hmi", "si", "wiring", "plc", "fluid")):  # first nine rail entries
    g(f"open_{_ws}", f"Go to workspace {_i + 1} on the rail", f"Ctrl+{_i + 1}", "Navigation", method="@open_workspace", args=(_ws,), origin="axiom")  # Ctrl+1..9

# ---------------------------------------------------------------- Circuit and PCB: Altium Designer keys
p = _set("pcb")  # PCB helper
p("place_part", "Place part", "P, P", "Place", "schematic", note="menu accelerator Place > Part")  # P then P
p("place_wire", "Place wire", "P, W", "Place", "schematic", note="Place > Wire")  # P then W
p("place_net_label", "Place net label", "P, N", "Place", "schematic", note="Place > Net Label")  # P then N
p("place_power_port", "Place power port", "P, O", "Place", "schematic", note="Place > Power Port")  # P then O
p("place_bus", "Place bus", "P, B", "Place", "schematic", note="Place > Bus")  # P then B
p("place_text", "Place text string", "P, T", "Place", "schematic", note="Place > Text String")  # P then T
p("annotate", "Annotate schematics", "T, A, A", "Tools", "schematic", note="Tools > Annotation > Annotate")  # T A A
p("sch_fit_document", "Fit document", "V, D", "View", "schematic", note="View > Fit Document")  # V then D
p("sch_fit_all", "Fit all objects", "V, F|Ctrl+PgDown", "View", "schematic")  # V then F
p("sch_zoom_in", "Zoom in", "PgUp", "View", "schematic")  # PgUp
p("sch_zoom_out", "Zoom out", "PgDown", "View", "schematic")  # PgDn
p("sch_find_similar", "Find similar objects", "Shift+F", "Select", "schematic")  # Shift+F
p("sch_cross_select", "Cross select mode", "Ctrl+Shift+X", "Select", "schematic")  # Shift+Ctrl+X
p("sch_edit_text", "Edit text in place", "F2", "Edit", "schematic")  # F2
p("sch_rubber_stamp", "Rubber stamp (copy and paste many)", "Ctrl+R", "Edit", "schematic")  # Ctrl+R
p("write_back", "Write model changes back to the schematic", "", "Project", method="write_back", origin="axiom")  # no Altium key
p("run_erc", "Electrical rules check", "", "Project", method="run_erc", origin="axiom", note="no single default key in the familiar tool; set one if you like")  # ERC
p("sim_run", "Run simulation from the schematic", "F9", "Simulate", "schematic", method="sim_run", origin="axiom", note="the familiar PCB tool has no single default key; F9 matches common simulator use")  # F9
p("sim_probe", "Probe a wire or part (after a run)", "", "Simulate", "schematic", method="sim_probe", origin="axiom")  # probe tool
p("sim_edit_command", "Edit simulation command", "", "Simulate", "schematic", method="sim_edit_command", origin="axiom")  # .tran / .ac dialog
p("view_board_planning", "Board planning mode", "1", "View", "board")  # 1
p("view_2d", "2D layout mode", "2", "View", "board", method="adapter:pcb_show_tab", args=("PCB",))  # 2
p("view_3d", "3D layout mode", "3", "View", "board")  # 3
p("interactive_route", "Interactive routing", "Ctrl+W|P, T", "Route", "board", note="Place > Interactive Routing")  # Ctrl+W
p("active_route", "ActiveRoute selected connections", "Shift+A", "Route", "board")  # Shift+A
p("place_component", "Place component", "P, C", "Place", "board", note="Place > Component")  # P then C
p("place_via", "Place via", "P, V", "Place", "board", note="Place > Via")  # P then V
p("single_layer", "Cycle single-layer modes", "Shift+S", "View", "board")  # Shift+S
p("next_signal_layer", "Next signal layer", "*", "View", "board", note="numeric keypad *")  # *
p("toggle_units", "Toggle mm / mil", "Q", "View", "board")  # Q
p("measure", "Measure distance", "Ctrl+M", "Tools", "board")  # Ctrl+M
p("layers_panel", "Layers and colours", "L", "View", "board")  # L
p("board_fit", "Fit board", "V, F|Ctrl+PgDown", "View", "board", method="adapter:pcb_fit", note="View > Fit Board")  # V then F
p("board_zoom_in", "Zoom in at cursor", "PgUp", "View", "board", method="adapter:pcb_zoom", args=(1.25,))  # PgUp
p("board_zoom_out", "Zoom out at cursor", "PgDown", "View", "board", method="adapter:pcb_zoom", args=(0.8,))  # PgDn
p("run_drc", "Design rule check", "T, D", "Tools", "board", method="run_drc", note="Tools > Design Rule Check")  # T then D
p("find_similar", "Find similar objects", "Shift+F", "Select", "board")  # Shift+F
p("select_connected", "Select connected copper", "Ctrl+H", "Select", "board")  # Ctrl+H
p("flip_board", "Flip board view", "Ctrl+F", "View", "board")  # Ctrl+F
p("properties", "Properties panel", "F11", "View", "board", method="toggle_inspector")  # F11
p("rotate", "Rotate 90° anticlockwise", "Space", "While placing or moving", "placing")  # Space
p("rotate_cw", "Rotate 90° clockwise", "Shift+Space", "While placing or moving", "placing")  # Shift+Space
p("mirror_x", "Mirror along X", "X", "While placing or moving", "placing")  # X
p("mirror_y", "Mirror along Y", "Y", "While placing or moving", "placing")  # Y
p("flip_side", "Flip to the other board side", "L", "While placing or moving", "placing")  # L
p("place_props", "Properties of the object being placed", "Tab", "While placing or moving", "placing")  # Tab
p("cancel", "Cancel the current step", "Esc", "While placing or moving", "placing")  # Esc
p("corner_mode", "Cycle corner modes (90°, 45°, arc...)", "Shift+Space", "While routing", "routing")  # Shift+Space
p("corner_sub", "Toggle corner direction", "Space", "While routing", "routing")  # Space
p("route_props", "Routing properties", "Tab", "While routing", "routing")  # Tab
p("route_unwind", "Unwind the last segment", "Backspace", "While routing", "routing")  # Backspace
p("route_layer_via", "Next signal layer with a via", "*", "While routing", "routing")  # *
p("route_via_here", "Add a via without changing layer", "2", "While routing", "routing")  # 2
p("route_conflict", "Cycle conflict resolution (walk, push, ignore)", "Shift+R", "While routing", "routing")  # Shift+R
p("route_width", "Choose a favourite track width", "Shift+W", "While routing", "routing")  # Shift+W
p("route_via_size", "Choose via size", "Shift+V", "While routing", "routing")  # Shift+V
p("route_lookahead", "Toggle look-ahead", "1", "While routing", "routing")  # 1
p("route_end", "End the route (keep committed segments)", "Esc", "While routing", "routing")  # Esc
p("mouse_scroll", "Scroll up/down; Shift+wheel left/right", "Wheel", "Mouse", "mouse", builtin=True)  # wheel
p("mouse_zoom", "Zoom at the cursor", "Ctrl+Wheel", "Mouse", "mouse", builtin=True)  # Ctrl+wheel
p("mouse_pan", "Pan the view", "Right-drag", "Mouse", "mouse", builtin=True)  # right drag

# ---------------------------------------------------------------- Circuit simulation: LTspice keys (LTspice 24 and later)
s = _set("sim")  # sim helper
s("run", "Run simulation", "Alt+R|F5", "Simulate", method="run_simulation", note="F5 is an Axiom extra")  # Alt+R
s("stop", "Stop simulation", "Alt+S", "Simulate")  # Alt+S
s("configure", "Configure analysis", "A", "Simulate", method="adapter:sim_focus_analyses")  # A
s("log", "View SPICE log", "Ctrl+L", "Simulate", method="adapter:sim_show_log")  # Ctrl+L
s("zoom_fit", "Zoom to fit", "Space", "View", method="adapter:sim_zoom_fit")  # Space
s("zoom_area", "Zoom area", "Z", "View")  # Z
s("zoom_out", "Zoom out", "Shift+Z", "View", method="adapter:sim_zoom", args=(0.8,))  # Shift+Z
s("grid", "Toggle grid", "Ctrl+G", "View")  # Ctrl+G
s("wire", "Draw wire", "W", "Place")  # W
s("ground", "Ground", "G", "Place")  # G
s("voltage", "Voltage source", "V", "Place")  # V
s("resistor", "Resistor", "R", "Place")  # R
s("capacitor", "Capacitor", "C", "Place")  # C
s("inductor", "Inductor", "L", "Place")  # L
s("diode", "Diode", "D", "Place")  # D
s("component", "Component", "P", "Place")  # P
s("net_label", "Label net", "N", "Place")  # N
s("text", "Text / comment", "T", "Place")  # T
s("directive", "SPICE directive", ".", "Place")  # .
s("move", "Move", "M", "Edit")  # M
s("stretch", "Stretch (drag with wires)", "S", "Edit")  # S
s("rotate", "Rotate", "Ctrl+R", "Edit")  # Ctrl+R
s("mirror", "Mirror", "Ctrl+E", "Edit")  # Ctrl+E
s("delete", "Delete", "Ctrl+X|Backspace", "Edit")  # Ctrl+X
s("duplicate", "Duplicate", "Ctrl+C", "Edit")  # Ctrl+C
s("redo", "Redo", "Ctrl+Shift+Z", "Edit", method="@redo")  # Ctrl+Shift+Z
s("exit_mode", "Exit the current mode", "Esc", "Edit")  # Esc
s("cursor_a", "Cursor A", "Left-click", "Waveform", "mouse", builtin=True)  # left click
s("cursor_b", "Cursor B", "Right-click", "Waveform", "mouse", builtin=True, origin="axiom")  # right click
s("wave_zoom", "Zoom the plot", "Wheel", "Waveform", "mouse", builtin=True, origin="axiom")  # wheel
s("wave_reset", "Reset zoom", "Double-click", "Waveform", "mouse", builtin=True, origin="axiom")  # double click

# ---------------------------------------------------------------- Firmware and MCU: STM32CubeIDE (Eclipse) keys
f = _set("firmware")  # firmware helper
f("build", "Build all", "Ctrl+B", "Build", method="build_fw")  # Ctrl+B
f("debug", "Debug (build, flash, stop at main)", "F11", "Run", method="start_debug")  # F11
f("run", "Run (program the board and run)", "Ctrl+F11", "Run", method="flash")  # Ctrl+F11
f("resume", "Resume", "F8", "Debug", method="resume")  # F8
f("step_into", "Step into", "F5", "Debug", method="step_into")  # F5
f("step_over", "Step over", "F6", "Debug", method="step_over")  # F6
f("step_return", "Step return", "F7", "Debug", method="step_return")  # F7
f("terminate", "Terminate", "Ctrl+F2", "Debug", method="stop_debug")  # Ctrl+F2
f("breakpoint", "Toggle breakpoint", "Ctrl+Shift+B", "Debug", method="toggle_breakpoint")  # Ctrl+Shift+B
f("run_to_line", "Run to line", "Ctrl+R", "Debug")  # Ctrl+R
f("save", "Save file", "Ctrl+S", "Editor", method="save_file")  # Ctrl+S
f("toggle_comment", "Toggle comment", "Ctrl+/", "Editor", method="adapter:fw_toggle_comment")  # Ctrl+/
f("go_to_line", "Go to line", "Ctrl+L", "Editor", method="adapter:fw_go_to_line")  # Ctrl+L
f("content_assist", "Content assist (auto-complete)", "Ctrl+Space", "Editor")  # Ctrl+Space
f("format", "Format code", "Ctrl+Shift+F", "Editor")  # Ctrl+Shift+F
f("declaration", "Open declaration", "F3", "Editor")  # F3
f("search", "Search", "Ctrl+H", "Editor")  # Ctrl+H
f("open_resource", "Open resource", "Ctrl+Shift+R", "Editor")  # Ctrl+Shift+R
f("outline", "Quick outline", "Ctrl+O", "Editor")  # Ctrl+O
f("key_assist", "Show key assist (all shortcuts)", "Ctrl+Shift+L", "Help", method="@show_shortcut_help")  # Ctrl+Shift+L

# ---------------------------------------------------------------- Touchscreen designer: TouchGFX Designer keys
h = _set("hmi")  # HMI helper
h("generate", "Generate code", "F4", "Run", method="export_c")  # F4
h("simulate", "Run simulator", "F5", "Run", method="sim_toggle.setChecked", args=(True,))  # F5
h("stop_sim", "Stop simulator", "Esc", "Run", method="sim_toggle.setChecked", args=(False,), origin="axiom")  # Esc
h("run_target", "Program and run target", "F6", "Run", note="real board link is a separate explicit button in Axiom")  # F6
h("widget_menu", "Widget menu", "A", "Canvas")  # A
h("rename", "Rename widget", "F2", "Canvas")  # F2
h("delete", "Delete selected widgets", "Del", "Canvas", method="delete_current")  # Del
h("save", "Save project", "Ctrl+S", "File", method="save")  # Ctrl+S
h("forward", "Bring forward", "Ctrl+F", "Canvas")  # Ctrl+F
h("backward", "Send backward", "Ctrl+B", "Canvas")  # Ctrl+B
h("zoom_reset", "Reset zoom", "Ctrl+0", "View")  # Ctrl+0
h("log", "Show/hide detailed log", "Ctrl+L", "View")  # Ctrl+L
h("nudge", "Move selection 1 px (Ctrl: 10 px)", "Arrows", "Canvas", "mouse")  # arrows
h("pan", "Pan canvas", "Ctrl+drag", "Canvas", "mouse")  # pan

# ---------------------------------------------------------------- Signal integrity and EMC: Axiom keys (no single familiar tool)
si = _set("si")  # SI helper
si("quick", "Run quick checks", "F5", "Run", method="run_quick", origin="axiom")  # F5
si("field", "Run field solver", "Ctrl+F5", "Run", method="run_field", origin="axiom")  # Ctrl+F5

# ---------------------------------------------------------------- Electrical drawing and panel: EPLAN keys
w = _set("wiring")  # wiring helper
w("insert_symbol", "Insert symbol", "Ins", "Insert", note="Insert center")  # Ins
w("insert_device", "Insert device", "Alt+Ins", "Insert", method="adapter:wiring_add_device")  # Alt+Ins
w("connection_points", "Insert device connection points", "Shift+F3", "Insert")  # Shift+F3
w("cable", "Insert cable definition", "Shift+F5", "Insert")  # Shift+F5
w("properties", "Edit properties", "Ctrl+D", "Edit", method="apply_properties")  # Ctrl+D
w("rotate", "Rotate", "Ctrl+R", "Edit")  # Ctrl+R
w("move", "Move", "V", "Edit")  # V
w("duplicate", "Duplicate", "D", "Edit")  # D
w("prev_page", "Previous page", "PgUp", "Pages", method="adapter:wiring_page", args=(-1,))  # PgUp
w("next_page", "Next page", "PgDown", "Pages", method="adapter:wiring_page", args=(1,))  # PgDn
w("page_navigator", "Page navigator", "F12", "Pages", method="toggle_tree")  # F12
w("new_page", "New page", "Ctrl+N", "Pages")  # Ctrl+N
w("whole_page", "Show whole page", "Alt+3", "View", method="adapter:wiring_fit")  # Alt+3
w("zoom", "Zoom", "Z", "View")  # Z
w("redraw", "Redraw", "F5", "View", method="refresh")  # F5
w("check", "Check project", "Ctrl+Shift+P", "Project", method="run_checks")  # Ctrl+Shift+P
w("reports", "Generate reports (lists)", "Ctrl+E", "Project", method="refresh_list")  # Ctrl+E
w("number_wires", "Number connections", "Ctrl+Shift+N", "Project", method="number_wires", origin="axiom")  # Axiom key
w("find", "Find", "Ctrl+F", "Edit")  # Ctrl+F

# ---------------------------------------------------------------- PLC programming: TIA Portal keys
c = _set("plc")  # PLC helper
c("compile", "Compile", "Ctrl+B|Ctrl+F7", "Online", method="compile", note="Ctrl+F7 kept from earlier Axiom versions")  # Ctrl+B
c("download", "Download to device", "Ctrl+L", "Online")  # Ctrl+L
c("online", "Go online", "Ctrl+K", "Online")  # Ctrl+K
c("offline", "Go offline", "Ctrl+M", "Online")  # Ctrl+M
c("network", "Insert network", "Ctrl+R|Ins", "LAD editor", method="add_network")  # Ctrl+R
c("no_contact", "Normally open contact", "Shift+F2", "LAD editor", method="insert_instruction", args=("NO",))  # Shift+F2
c("nc_contact", "Normally closed contact", "Shift+F3", "LAD editor", method="insert_instruction", args=("NC",))  # Shift+F3
c("empty_box", "Empty box", "Shift+F5", "LAD editor")  # Shift+F5
c("coil", "Assignment (coil)", "Shift+F7", "LAD editor", method="insert_instruction", args=("COIL",))  # Shift+F7
c("open_branch", "Open branch", "Shift+F8", "LAD editor")  # Shift+F8
c("close_branch", "Close branch", "Shift+F9", "LAD editor")  # Shift+F9
c("modify_1", "Modify to 1", "Ctrl+F2", "Online")  # Ctrl+F2
c("modify_0", "Modify to 0", "Ctrl+F3", "Online")  # Ctrl+F3
c("rename", "Rename", "F2", "Edit", method="rename_tag")  # F2
c("rename_tag", "Rename tag", "Ctrl+Shift+T", "Edit", method="rename_tag")  # Ctrl+Shift+T
c("project_tree", "Project navigation open/close", "Ctrl+1", "Window", method="toggle_tree")  # Ctrl+1
c("inspector", "Inspector window open/close", "Ctrl+5", "Window", method="toggle_inspector")  # Ctrl+5
c("save", "Save project", "Ctrl+S", "File", method="save")  # Ctrl+S

# ---------------------------------------------------------------- Fluid power: FluidSIM keys
fl = _set("fluid")  # fluid helper
fl("simulate", "Start simulation", "F9", "Simulate", method="run_quick")  # F9
fl("pause", "Pause (simulation mode without starting)", "F8", "Simulate")  # F8
fl("size", "Size from brief", "Ctrl+Shift+S", "Design", method="size_from_brief", origin="axiom")  # Axiom key

# ---------------------------------------------------------------- Factory scene: Factory I/O keys
fa = _set("factory")  # factory helper
fa("run", "Run mode", "F5", "Scene", method="run_btn.setChecked", args=(True,), origin="axiom")  # Axiom key
fa("edit", "Edit mode", "F6", "Scene", method="edit_btn.setChecked", args=(True,), origin="axiom")  # Axiom key
fa("delete", "Remove selected part", "Del", "Scene", method="adapter:factory_delete", origin="axiom")  # Del
fa("save", "Save scene", "Ctrl+S", "File", method="save")  # Ctrl+S
fa("drivers", "Driver configuration", "F4", "Scene")  # F4
fa("cameras", "Switch saved cameras", "PgUp|PgDown", "View")  # PgUp/PgDn
fa("screenshot", "Screenshot", "F12", "View")  # F12
fa("group", "Group / ungroup", "Ctrl+G", "Scene")  # Ctrl+G

# ---------------------------------------------------------------- System links: Axiom keys
li = _set("links")  # links helper
li("modbus", "Start/stop Modbus TCP server", "", "Servers", method="toggle_modbus", origin="axiom")  # no default
li("opcua", "Start/stop OPC UA server", "", "Servers", method="toggle_opcua", origin="axiom")  # no default

# ---------------------------------------------------------------- Hardware link: Axiom keys (real PLC and I/O)
hl = _set("hwlink")  # hardware link helper
hl("test", "Test connection (read only)", "F7", "Link", method="test_connection", origin="axiom")  # F7
hl("save", "Save mapping and settings", "Ctrl+S", "File", method="save", origin="axiom")  # Ctrl+S
hl("rebuild_map", "Rebuild I/O map", "F5", "Link", method="rebuild_map", origin="axiom")  # F5

# ---------------------------------------------------------------- Mechanical CAD: SOLIDWORKS keys (handlers only; the CAD screen itself is untouched)
m = _set("cad")  # CAD helper
m("view_front", "Front view", "Ctrl+1", "View orientation", method="adapter:cad_view", args=("Front",))  # Ctrl+1
m("view_back", "Back view", "Ctrl+2", "View orientation", method="adapter:cad_view", args=("Back",))  # Ctrl+2
m("view_left", "Left view", "Ctrl+3", "View orientation", method="adapter:cad_view", args=("Left",))  # Ctrl+3
m("view_right", "Right view", "Ctrl+4", "View orientation", method="adapter:cad_view", args=("Right",))  # Ctrl+4
m("view_top", "Top view", "Ctrl+5", "View orientation", method="adapter:cad_view", args=("Top",))  # Ctrl+5
m("view_bottom", "Bottom view", "Ctrl+6", "View orientation", method="adapter:cad_view", args=("Bottom",))  # Ctrl+6
m("view_iso", "Isometric view", "Ctrl+7", "View orientation", method="adapter:cad_view", args=("Isometric",))  # Ctrl+7
m("view_normal", "Normal to", "Ctrl+8", "View orientation")  # Ctrl+8
m("orientation", "Orientation dialog", "Space", "View orientation", method="adapter:cad_orientation_menu")  # Space
m("view_cube", "View selector", "Ctrl+Space", "View orientation")  # Ctrl+Space
m("zoom_fit", "Zoom to fit", "F", "View", method="adapter:cad_fit")  # F
m("zoom_in", "Zoom in", "Shift+Z", "View", method="adapter:cad_zoom", args=(1.15,))  # Shift+Z
m("zoom_out", "Zoom out", "Z", "View", method="adapter:cad_zoom", args=(1 / 1.15,))  # Z
m("magnify", "Magnifying glass", "G", "View")  # G
m("prev_view", "Previous view", "Ctrl+Shift+Z", "View")  # Ctrl+Shift+Z
m("rotate_left", "Rotate view left", "Left", "View", method="adapter:cad_rotate", args=(-15.0, 0.0))  # arrow
m("rotate_right", "Rotate view right", "Right", "View", method="adapter:cad_rotate", args=(15.0, 0.0))  # arrow
m("rotate_up", "Rotate view up", "Up", "View", method="adapter:cad_rotate", args=(0.0, -15.0))  # arrow
m("rotate_down", "Rotate view down", "Down", "View", method="adapter:cad_rotate", args=(0.0, 15.0))  # arrow
m("rotate_left_90", "Rotate view 90° left", "Shift+Left", "View", method="adapter:cad_rotate", args=(-90.0, 0.0))  # Shift+arrow
m("rotate_right_90", "Rotate view 90° right", "Shift+Right", "View", method="adapter:cad_rotate", args=(90.0, 0.0))  # Shift+arrow
m("rotate_up_90", "Rotate view 90° up", "Shift+Up", "View", method="adapter:cad_rotate", args=(0.0, -90.0))  # Shift+arrow
m("rotate_down_90", "Rotate view 90° down", "Shift+Down", "View", method="adapter:cad_rotate", args=(0.0, 90.0))  # Shift+arrow
m("roll_left", "Rotate about the screen normal", "Alt+Left|Alt+Right", "View")  # Alt+arrow
m("pan", "Pan", "Ctrl+Left|Ctrl+Right|Ctrl+Up|Ctrl+Down", "View")  # Ctrl+arrow
m("rebuild", "Rebuild", "Ctrl+B", "Model", method="rebuild")  # Ctrl+B
m("force_rebuild", "Force rebuild", "Ctrl+Q", "Model", method="rebuild")  # Ctrl+Q
m("repeat", "Repeat last command", "Return", "Model")  # Enter
m("shortcut_bar", "Shortcut bar", "S", "Interface")  # S
m("command_search", "Search commands", "W", "Interface")  # W
m("confirm_corner", "Confirmation corner / breadcrumbs", "D", "Interface")  # D
m("recent", "Recent documents", "R", "Interface")  # R
m("filter_toolbar", "Selection filter toolbar", "F5", "Selection")  # F5
m("filter_toggle", "Toggle selection filters", "F6", "Selection")  # F6
m("hide_component", "Hide component under the pointer", "Tab", "Assembly")  # Tab
m("show_component", "Show component under the pointer", "Shift+Tab", "Assembly")  # Shift+Tab
m("mouse_rotate", "Rotate", "Middle-drag", "Mouse", "mouse", builtin=True)  # MMB
m("mouse_pan", "Pan", "Ctrl+middle-drag", "Mouse", "mouse")  # Ctrl+MMB
m("mouse_zoom", "Zoom about the pointer", "Wheel", "Mouse", "mouse", builtin=True)  # wheel

# ---------------------------------------------------------------- Analysis: simulation study keys (Axiom)
a = _set("analysis")  # analysis helper
a("run", "Run study", "Ctrl+R", "Study", method="run", args=(False,), origin="axiom")  # Ctrl+R
a("stop", "Stop solver", "Esc", "Study", method="stop", origin="axiom")  # Esc

# ---------------------------------------------------------------- Robotics: Axiom keys
r = _set("robotics")  # robotics helper
r("check", "Check URDF", "F7", "Robot", method="check", origin="axiom")  # build-style key
r("export", "Export ROS 2 package", "Ctrl+E", "Robot", method="export", origin="axiom")  # export
r("launch", "Launch in Gazebo", "F5", "Robot", method="launch", origin="axiom")  # run-style key

# ---------------------------------------------------------------- Virtual instruments: bench keys (Axiom)
v = _set("instruments")  # instruments helper
v("scope_single", "Scope: single acquisition", "F5", "Scope", method="acquire_scope", origin="axiom")  # F5
v("dmm", "Multimeter: measure", "F6", "Multimeter", method="measure_multimeter", origin="axiom")  # F6
v("save_reading", "Save reading to the run list", "Ctrl+S", "Bench", method="save_reading", origin="axiom")  # Ctrl+S

# ---------------------------------------------------------------- Documents and manufacturing (Axiom)
d = _set("docs")  # documents helper
d("update", "Update from project", "F5", "Outputs", method="refresh", origin="axiom")  # F5
d("export_all", "Export all outputs", "Ctrl+E", "Outputs", method="export_all", origin="axiom")  # Ctrl+E
d("revision", "Save revision", "Ctrl+Shift+S", "Outputs", method="save_revision", origin="axiom")  # Ctrl+Shift+S

# ---------------------------------------------------------------- Part builder (Axiom)
b = _set("parts")  # part builder helper
b("build", "Build files", "Ctrl+B", "Part", method="build_files", origin="axiom")  # Ctrl+B
b("confirm_all", "Confirm all checked values", "Ctrl+Return", "Part", method="confirm_all", origin="axiom")  # Ctrl+Enter
b("add", "Add to project", "Ctrl+Shift+A", "Part", method="add_to_project", origin="axiom")  # Ctrl+Shift+A


SCOPES: dict[str, ScopeInfo] = {  # what each set follows and where it was checked
    GLOBAL: ScopeInfo("Everywhere", "", ("Windows desktop conventions",)),  # global keys
    "hub": ScopeInfo("Project hub", "", ()),  # start page: only the global keys
    "pcb": ScopeInfo("Circuit and PCB", "Altium Designer", ("https://www.altium.com/documentation/altium-designer/shortcut-keys-schematic-editors", "https://www.altium.com/documentation/altium-designer/shortcut-keys/pcb-editors"), ("editor", "schematic", "board")),  # PCB
    "sim": ScopeInfo("Circuit simulation", "LTspice (version 24 and later keys)", ("https://www.analog.com/en/resources/technical-articles/ltspice-keyboard-shortcuts.html",)),  # sim
    "firmware": ScopeInfo("Firmware and MCU", "STM32CubeIDE (Eclipse key bindings)", ("https://wiki.st.com/stm32mcu/wiki/STM32CubeIDE:Tips%26Tricks", "Eclipse CDT default key bindings")),  # firmware
    "hmi": ScopeInfo("Touchscreen designer", "TouchGFX Designer", ("https://support.touchgfx.com/docs/development/ui-development/working-with-touchgfx/keyboard-shortcuts",)),  # HMI
    "si": ScopeInfo("Signal integrity and EMC", "", ()),  # SI
    "wiring": ScopeInfo("Electrical drawing and panel", "EPLAN", ("https://www.eplan.help/en-us/infoportal/content/Plattform/2025/Content/htm/gededitgui_k_tastaturbefehle.htm",)),  # wiring
    "plc": ScopeInfo("PLC programming", "TIA Portal", ("https://support.industry.siemens.com/cs/attachments/48697265/48697265_STEP7_KeyControl_e.pdf", "TIA Portal V13 keyboard shortcut list (copy at pdfcoffee.com)")),  # PLC
    "fluid": ScopeInfo("Fluid power", "FluidSIM", ("https://documentation.help/fl_sim_h/fl_sim_h_14.htm",)),  # fluid
    "factory": ScopeInfo("Factory scene", "Factory I/O", ("https://docs.factoryio.com/manual/shortcuts-controls/",)),  # factory
    "links": ScopeInfo("System links and comms", "", ()),  # links
    "hwlink": ScopeInfo("Hardware link (real PLC and I/O)", "", ()),  # hardware link
    "cad": ScopeInfo("Mechanical CAD", "SOLIDWORKS", ("https://cdn-dev.goengineer.com/solidworks-keyboard-mouse-quick-reference-guides.pdf", "SOLIDWORKS help: Keyboard Shortcuts")),  # CAD
    "analysis": ScopeInfo("Analysis", "", ()),  # analysis
    "robotics": ScopeInfo("Robotics", "", ()),  # robotics
    "instruments": ScopeInfo("Virtual instruments", "", ()),  # instruments
    "docs": ScopeInfo("Documents and manufacturing", "", ()),  # documents
    "parts": ScopeInfo("Part builder", "", ()),  # part builder
}  # end of scope list
