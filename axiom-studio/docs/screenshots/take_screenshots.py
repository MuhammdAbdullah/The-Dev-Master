"""Headless screenshots of every Axiom Studio workspace with RB-1 and FC-1 loaded."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_screenshots.py docs/screenshots
import os, sys, tempfile, traceback  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from PySide6.QtWidgets import QApplication  # Qt app
from axiom.core.project import Project  # project
from axiom.app import build_window  # window factory
from axiom.workspaces.registry import WORKSPACES  # all workspaces
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "RB-1 and FC-1"  # demo project folder
Project.create(folder, "RB-1 and FC-1")  # make it
app, win = build_window(["axiom", str(folder)])  # build the window
win.confirm_close = False  # no close prompt
win.resize(1600, 960); win.show()  # big window
def pump(n=20):  # let Qt paint
    for _ in range(n): app.processEvents()  # process events
win.open_workspace("hub"); pump()  # hub first
win.pages["hub"]._load_buggy(); pump()  # robot buggy template
try:  # factory cell template
    from axiom.workspaces.factory_cell import load_factory_cell  # FC-1 loader
    load_factory_cell(win.ctx.project)  # add FC-1
except Exception: traceback.print_exc()  # keep going
import time  # waits
def wait(cond, secs=120):  # pump until a condition holds
    end = time.time() + secs  # deadline
    while time.time() < end and not cond(): pump(5); time.sleep(0.05)  # wait
def populate(wid, page):  # example content per workspace
    if wid == "sim": page.run_simulation(background=False)  # RC filter run on ngspice
    elif wid == "firmware":  # starter firmware from the schematic
        page.new_project(); page.open_file(page.folder / "Core" / "Src" / "main.c") if (page.folder / "Core" / "Src" / "main.c").exists() else None  # open main.c
    elif wid == "hmi": page.load_starter()  # two-motor example screen
    elif wid == "cad": page.rebuild(); page.place_board(quiet=True)  # chassis with PCB
    elif wid == "analysis":  # static study on CalculiX
        page.set_value("mesher", lambda: setattr(page.study, "mesher", "builtin")); page.run(False); wait(lambda: page.worker is None)  # solve
    elif wid == "parts": page.lookup("VL53L1X")  # decode a part number
    elif wid == "si": page.run_quick()  # quick checks
    elif wid == "instruments":  # oscilloscope tab
        for k in range(page.tabs.count()):  # find it
            if "scope" in page.tabs.tabText(k).lower(): page.tabs.setCurrentIndex(k)  # show it
        page.acquire_scope()  # one capture
for i, spec in enumerate(WORKSPACES, 1):  # each workspace
    try:  # one failure must not stop the rest
        win.open_workspace(spec.id); pump(40)  # open and paint
        page = win.pages.get(spec.id)  # its page
        try:  # load example content where a workspace starts empty
            populate(spec.id, page)  # fill it
        except Exception: traceback.print_exc()  # keep the empty view
        pump(60)  # paint again
        win.grab().save(str(out / f"{i:02d}-{spec.id}.png"))  # save
        print("ok", spec.id)  # progress
    except Exception: traceback.print_exc()  # report
win.open_workspace("settings"); pump(40); win.grab().save(str(out / "18-settings.png"))  # settings screen
win.open_workspace("pcb"); pump(); win.toggle_assistant(); pump(40); win.grab().save(str(out / "19-assistant.png"))  # assistant panel
print("done")  # finished
