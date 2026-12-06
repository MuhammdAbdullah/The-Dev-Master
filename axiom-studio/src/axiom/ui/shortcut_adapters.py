"""Small shortcut handlers for workspaces that have no public method for an action yet.

Each function takes the workspace page first. They only drive widgets the page already has, so
workspace files (for example the CAD screen, which another branch is restyling) stay untouched.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtCore import QPoint  # positions
from PySide6.QtGui import QCursor, QTextCursor  # pointer position and text cursor
from PySide6.QtWidgets import QInputDialog, QMenu, QTabWidget  # widgets


# ---------------------------------------------------------------- Circuit and PCB
def pcb_show_tab(page, title: str) -> None:  # switch the centre tabs (Schematic, PCB, Pin map)
    tabs: QTabWidget = page.tabs  # the tab widget
    for i in range(tabs.count()):  # each tab
        if tabs.tabText(i) == title:  # match
            tabs.setCurrentIndex(i)  # show it
            return  # done


def pcb_fit(page) -> None:  # fit the board drawing in the view (V, F / Ctrl+PgDn)
    board = page.board  # board view
    rect = board.scene().itemsBoundingRect()  # everything drawn
    if not rect.isEmpty():  # something to fit
        board.fitInView(rect, 1)  # 1 = Qt.KeepAspectRatio


def pcb_zoom(page, factor: float) -> None:  # zoom the board at the mouse pointer (PgUp / PgDn)
    board = page.board  # board view
    anchor = board.transformationAnchor()  # remember the anchor
    board.setTransformationAnchor(board.ViewportAnchor.AnchorUnderMouse)  # zoom at the cursor like the familiar tool
    board.scale(factor, factor)  # zoom
    board.setTransformationAnchor(anchor)  # restore


# ---------------------------------------------------------------- Circuit simulation
def sim_zoom_fit(page) -> None:  # Space: show the whole waveform
    page.plot.view = None  # no zoom window
    page.plot.update()  # repaint


def sim_zoom(page, factor: float) -> None:  # Shift+Z: zoom out around the middle of the plot
    lo, hi = page.plot.x_range()  # visible range
    mid, half = (lo + hi) / 2, (hi - lo) / 2 / factor  # new half width
    page.plot.view = (mid - half, mid + half)  # new window
    page.plot.update()  # repaint


def sim_focus_analyses(page) -> None:  # A: open the analysis settings (LTspice "configure analysis")
    tabs = page.inspector.findChild(QTabWidget)  # the inspector tabs
    if tabs is not None:  # found
        tabs.setCurrentIndex(0)  # Analysis tab
        tabs.setFocus()  # keyboard there


def sim_show_log(page) -> None:  # Ctrl+L: show the engine log (Console tab of the bottom dock)
    win = page.window()  # main window
    if hasattr(win, "dock") and hasattr(win, "console"):  # the dock exists
        win.dock.setCurrentWidget(win.console)  # Console tab


# ---------------------------------------------------------------- Firmware
def fw_toggle_comment(page) -> None:  # Ctrl+/: comment or uncomment the selected lines with //
    editor = page.editor  # source editor
    cur = editor.textCursor()  # selection
    start, end = sorted((cur.selectionStart(), cur.selectionEnd()))  # selection range
    doc = editor.document()  # text document
    last_pos = end - 1 if end > start else start  # a selection ending at a line start does not include that line
    first, last = doc.findBlock(start).blockNumber(), doc.findBlock(last_pos).blockNumber()  # line numbers
    lines = [doc.findBlockByNumber(n).text() for n in range(first, last + 1)]  # selected lines
    commented = all(l.lstrip().startswith("//") for l in lines if l.strip())  # every non-empty line commented
    edit = QTextCursor(doc)  # cursor for the edit
    edit.beginEditBlock()  # one undo step
    for n in range(first, last + 1):  # each line
        block = doc.findBlockByNumber(n)  # the line
        text = block.text()  # its text
        if not text.strip():  # blank line
            continue  # leave it
        indent = len(text) - len(text.lstrip())  # leading spaces
        edit.setPosition(block.position() + indent)  # start of the code
        if commented:  # remove the comment mark
            remove = 3 if text.lstrip().startswith("// ") else 2  # "// " or "//"
            edit.movePosition(QTextCursor.Right, QTextCursor.KeepAnchor, remove)  # select it
            edit.removeSelectedText()  # delete it
        else:  # add a comment mark
            edit.insertText("// ")  # Eclipse style
    edit.endEditBlock()  # finish the undo step


def fw_go_to_line(page, line: int | None = None) -> None:  # Ctrl+L: jump to a line number
    editor = page.editor  # source editor
    if line is None:  # ask the user
        line, ok = QInputDialog.getInt(page, "Go to line", "Line number:", editor.textCursor().blockNumber() + 1, 1, max(1, editor.blockCount()))  # ask
        if not ok:  # cancelled
            return  # nothing
    block = editor.document().findBlockByNumber(max(0, line - 1))  # the line
    cur = editor.textCursor()  # cursor
    cur.setPosition(block.position())  # move there
    editor.setTextCursor(cur)  # apply
    editor.centerCursor()  # keep it visible


# ---------------------------------------------------------------- Electrical drawing
def wiring_page(page, step: int) -> None:  # PgUp / PgDn: previous or next page
    box = page.page_box  # page picker
    index = max(0, min(box.count() - 1, box.currentIndex() + step))  # new index within range
    box.setCurrentIndex(index)  # switch (the picker redraws the sheet)


def wiring_fit(page) -> None:  # Alt+3: show the whole page
    view = page.sheet_view  # sheet view
    view.fitInView(view.scene().itemsBoundingRect(), 1)  # 1 = Qt.KeepAspectRatio


def wiring_add_device(page) -> None:  # Alt+Ins: add the device kind chosen in the inspector
    page.add_device(page.add_kind.currentText())  # same as the "Add to this page" button


# ---------------------------------------------------------------- Factory scene
def factory_delete(page) -> None:  # Del: remove the selected part (edit mode only, one undo step)
    name = page.view.selected or getattr(page.view3d, "selected", None)  # selected in 2D or 3D
    if name and name in page.session.scene.parts and not page.running:  # something selected and not running
        page.editor.begin()  # undo step
        page.editor.delete([name])  # remove
        page.view.selected = None  # nothing selected in 2D
        if hasattr(page.view3d, "selected"):  # game view
            page.view3d.selected = None  # nothing selected in 3D
        page.show_props(None)  # empty inspector
        page.refresh()  # redraw


# ---------------------------------------------------------------- Mechanical CAD (drives the existing 3D view only)
def cad_view(page, name: str) -> None:  # Ctrl+1..7: standard views
    from ..workspaces.cad import STANDARD_VIEWS  # view angles defined by the CAD screen
    page.view.set_view(name, *STANDARD_VIEWS[name])  # jump to it


def cad_fit(page) -> None:  # F: zoom to fit
    page.view.zoom = 1.0  # fit
    page.view.update()  # repaint


def cad_zoom(page, factor: float) -> None:  # Z / Shift+Z
    page.view.zoom *= factor  # zoom
    page.view.update()  # repaint


def cad_rotate(page, dyaw: float, dpitch: float) -> None:  # arrow keys rotate the model
    view = page.view  # 3D view
    view.yaw += dyaw  # turn
    view.pitch = max(-89.0, min(89.0, view.pitch + dpitch))  # tilt within limits
    view.view_name = ""  # no longer a standard view
    view.update()  # repaint


def cad_orientation_menu(page) -> None:  # Space: orientation pop-up with the standard views
    from ..workspaces.cad import STANDARD_VIEWS  # view angles defined by the CAD screen
    menu = QMenu(page)  # pop-up
    menu.setObjectName("OrientationMenu")  # name for tests
    for name, (yaw, pitch) in STANDARD_VIEWS.items():  # each view
        menu.addAction(name, lambda n=name, y=yaw, p=pitch: page.view.set_view(n, y, p))  # jump to it
    pos = QCursor.pos() if page.isVisible() else QPoint(0, 0)  # at the pointer
    menu.popup(pos)  # show without blocking
    page._orientation_menu = menu  # keep it alive and reachable from tests
