"""Plugin hook for the Mechanical CAD workspace: adds the assembly, motion study and drawing tools to the existing ribbon, task pane, centre view and bottom tabs without changing the workspace's own code (it only calls attach_all at the end of build)."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtWidgets import QToolButton  # ribbon buttons

from . import cad as cad_ws  # the workspace module (ribbon layout)


def _wire(btn: QToolButton, label: str, slot, tip: str) -> None:  # turn a planned ribbon button into a working one
    if btn.isEnabled():  # a working button already has the workspace's own slot (planned ones have none)
        btn.clicked.disconnect()  # drop it, this tool replaces it
    shown = label.replace(" ", "\n", 1) if len(label) > 9 else label  # same wrapping as the workspace
    btn.setText(shown)  # label without "Planned"
    btn.setEnabled(True)  # usable
    btn.setToolTip(tip or label)  # tooltip
    btn.clicked.connect(lambda _c=False: slot())  # run


def ribbon_buttons(ws) -> list[tuple[str, str, QToolButton]]:  # (tab, label, button) for every ribbon button, in ribbon order
    order = [(tab, label) for tab, tools in cad_ws.RIBBON.items() for label, *_ in tools]  # same order the workspace built them
    return [(tab, label, btn) for (tab, label), (_l, btn) in zip(order, ws.all_tool_buttons)]  # paired


def attach_all(ws) -> None:  # called once at the end of the CAD workspace's build()
    from .cad_assembly_ui import AssemblyController  # assembly screens
    from .cad_drawing_ui import DrawingController  # drawing screens
    asm = AssemblyController(ws)  # assembly, mates, explode, fasteners, motion
    drw = DrawingController(ws, asm)  # drawings
    ws.assembly = asm  # reachable from tests and the assistant
    ws.drawing = drw  # reachable from tests and the assistant
    asm_index = ws.task_stack.addWidget(asm.pane)  # assembly task pane page
    drw_index = ws.task_stack.addWidget(drw.pane)  # drawing task pane page
    drawing_page = ws.view_stack.addWidget(drw.page)  # sheet canvas in the centre

    def show_assembly(tab: int | None = None) -> None:  # open the assembly task pane (optionally on a tab) and show the assembly
        ws.task_stack.setCurrentIndex(asm_index)  # pane
        if tab is not None:  # a tab asked for
            asm.tabs.setCurrentIndex(tab)  # tab
        if asm.asm is None:  # nothing yet: start from the buggy
            asm.load_rb1()  # RB-1 assembly
        else:  # existing assembly
            asm.show()  # draw it

    def show_drawing_page() -> None:  # sheet in the centre, drawing pane on the right
        ws.view_stack.setCurrentIndex(drawing_page)  # canvas
        ws.task_stack.setCurrentIndex(drw_index)  # pane

    ws.show_assembly = show_assembly  # used by ribbon buttons and tests
    ws.show_drawing_page = show_drawing_page  # used by the drawing controller

    def insert_component() -> None:  # Insert component: pane, then insert the chosen part
        show_assembly(0)  # Components tab
        asm.insert_component()  # insert

    def motion_study() -> None:  # Motion study: assembly plus the timeline
        show_assembly(None)  # assembly shown
        set_motion(True)  # timeline

    def drawing_with(action) -> callable:  # open the drawing page, then run a drawing action
        def run() -> None:  # wrapped action
            drw.open()  # page
            action()  # action
        return run  # callable

    actions = {  # (tab, label) -> (slot, tooltip)
        ("Assembly", "Insert component"): (insert_component, "Insert a part or the chassis into the assembly"),  # insert
        ("Assembly", "Mate"): (lambda: show_assembly(1), "Coincident, concentric, distance, angle, parallel, perpendicular, gear, rotation"),  # mates
        ("Assembly", "Exploded view"): (lambda: show_assembly(2), "Exploded view steps and the collapse slider"),  # explode
        ("Assembly", "Explode editor"): (lambda: show_assembly(2), "Step-by-step explode editor"),  # explode editor
        ("Assembly", "Fasteners"): (lambda: show_assembly(3), "ISO screws, nuts, washers and standoffs"),  # fasteners
        ("Assembly", "Motion study"): (motion_study, "Timeline that drives mates; kinematic only"),  # motion
        ("Evaluate", "Interference"): (lambda: (show_assembly(0), asm.check_interference()), "Exact overlap volumes between assembly parts"),  # clash check
        ("Drawing", "Make drawing"): (drw.open, "Drawing sheet from the real model"),  # drawing
        ("Drawing", "Standard 3 views"): (drawing_with(drw.standard_views), "Front, top, side and isometric from the model"),  # views
        ("Drawing", "Section view"): (drawing_with(lambda: drw.start("section")), "Click where the cutting line goes"),  # section
        ("Drawing", "Detail view"): (drawing_with(lambda: drw.start("detail")), "Click the area to enlarge"),  # detail
        ("Drawing", "Smart dimension"): (drawing_with(lambda: drw.start("dim")), "Click two points on a view"),  # dimension
        ("Drawing", "GD&T"): (drawing_with(lambda: drw.start("gdt")), "Feature control frame on a feature"),  # GD&T
        ("Drawing", "Balloons"): (drawing_with(lambda: (drw.f_balloons.setChecked(True), drw.rebuild())), "Numbered balloons on the assembly view"),  # balloons
        ("Drawing", "BOM table"): (drawing_with(lambda: (drw.f_bom.setChecked(True), drw.rebuild())), "Parts list above the title block"),  # BOM
        ("Drawing", "Title block"): (drw.open, "Title block fields are in the Drawing pane"),  # title block
        ("Drawing", "ANSI sheet"): (drawing_with(lambda: (drw.f_sheet.setCurrentText("ANSI B"), drw.f_std.setCurrentIndex(1), drw.rebuild())), "ANSI B sheet, third-angle projection"),  # ANSI
    }  # end of actions
    for tab, label, btn in ribbon_buttons(ws):  # every ribbon button
        if (tab, label) in actions:  # one of ours
            slot, tip = actions[(tab, label)]  # what it does
            _wire(btn, label, slot, tip)  # make it work
            old = ws.tool_buttons.get(label)  # command search entry
            if old is None or not old.isEnabled() or tab in ("Assembly", "Drawing") and label in ("Exploded view", "Make drawing", "Standard 3 views", "Balloons", "BOM table", "Title block"):  # point search at the real tool
                ws.tool_buttons[label] = btn  # search runs this one

    tabs = getattr(ws, "model_tabs", None)  # Model / Motion study tabs (added by the hook in cad.py)
    ws.canvas_layout.insertWidget(ws.canvas_layout.count() - 1, asm.motion_panel)  # timeline above the bottom strip
    asm.motion_panel.hide()  # hidden on the Model tab

    def set_motion(on: bool) -> None:  # show or hide the timeline
        asm.motion_panel.setVisible(on)  # panel
        if tabs is not None and tabs.currentIndex() != (1 if on else 0):  # keep the tab in step
            tabs.setCurrentIndex(1 if on else 0)  # tab

    ws.set_motion = set_motion  # tests
    if tabs is not None:  # hook present
        tabs.setTabText(1, "Motion study 1")  # working tab
        tabs.setTabEnabled(1, True)  # usable
        tabs.setTabToolTip(1, "Kinematic motion study: drive mates over time")  # what it is
        tabs.currentChanged.connect(lambda i: set_motion(i == 1))  # switch
