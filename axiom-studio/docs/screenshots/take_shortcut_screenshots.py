"""Headless screenshots of the F1 shortcut overlay, the Settings key editor and a printed cheat sheet."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_shortcut_screenshots.py docs/screenshots/shortcuts
import os, sys, tempfile  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from PySide6.QtCore import QSizeF  # page size
from PySide6.QtGui import QColor, QImage, QPainter, QTextDocument  # rendering
from axiom.core.project import Project  # project
from axiom.app import build_window  # window factory
from axiom.ui.shortcuts_ui import class_available  # built-or-planned rule
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "RB-1"  # demo project folder
Project.create(folder, "RB-1")  # make it
app, win = build_window(["axiom", str(folder)])  # build the window
win.confirm_close = False  # no close prompt
win.resize(1600, 960); win.show()  # big window
def pump(n=30):  # let Qt paint
    for _ in range(n): app.processEvents()  # process events
for i, (wid, tab) in enumerate((("pcb", 1), ("cad", None), ("plc", None), ("firmware", None)), 1):  # workspaces to show
    win.open_workspace(wid); pump()  # open it
    if tab is not None: win.pages[wid].tabs.setCurrentIndex(tab); pump()  # PCB tab for board keys
    win.show_shortcut_help(); pump()  # F1
    win.grab().save(str(out / f"{i:02d}-help-{wid}.png"))  # save
    win.show_shortcut_help(); pump()  # close
win.open_workspace("settings"); pump()  # settings
page = win.pages["settings"]  # page
page.shortcut_editor.select_scope("pcb"); pump()  # PCB keys
scroll = page.findChild(__import__("PySide6.QtWidgets", fromlist=["QScrollArea"]).QScrollArea)  # the scrolling area
scroll.ensureWidgetVisible(page.shortcut_editor); pump()  # scroll to the editor
win.grab().save(str(out / "05-settings-editor.png"))  # save
for scope in ("pcb", "cad"):  # cheat sheets as images
    doc = QTextDocument(); doc.setHtml(win.ctx.shortcuts.cheat_sheet_html(scope, class_available))  # page
    doc.setPageSize(QSizeF(900, 1270))  # A4-like page in pixels
    img = QImage(900, 1270, QImage.Format_RGB32); img.fill(QColor("white"))  # white page
    p = QPainter(img); doc.drawContents(p); p.end()  # draw the first page
    img.save(str(out / f"06-cheatsheet-{scope}.png"))  # save
print("done")  # finished
