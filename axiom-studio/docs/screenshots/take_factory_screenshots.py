"""Headless screenshots of the factory 3D view (running FC-1) and the PLC download panel."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_factory_screenshots.py docs/screenshots [openplc-url]
import os, sys, tempfile, time  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.core.project import Project  # project
from axiom.app import build_window  # window factory
from axiom.workspaces.factory_cell import load_factory_cell  # FC-1 loader
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "FC-1"  # demo project folder
Project.create(folder, "FC-1")  # make it
app, win = build_window(["axiom", str(folder)])  # build the window
win.confirm_close = False  # no close prompt
win.resize(1600, 960); win.show()  # big window
def pump(n=20):  # let Qt paint
    for _ in range(n): app.processEvents()  # process events
load_factory_cell(win.ctx.project)  # FC-1
win.open_workspace("factory"); pump()  # factory workspace
ws = win.pages["factory"]  # page
ws.views.setSizes([700, 900])  # give 3D more room
ws.view3d.set_view("Isometric", -30.0, 28.0)  # view angle
ws.view3d.zoom = 1.25  # closer
ws.run_btn.setChecked(True); pump()  # Run
ws.session.scene.parts["Start_PB"].pressed = True; ws.advance(0.2)  # start
ws.session.scene.parts["Start_PB"].pressed = False; ws.advance(15.0)  # run 15 s
end = time.time() + 3.0  # three seconds of real-time running with the timers live
while time.time() < end: app.processEvents(); time.sleep(0.001)  # let the pacing and redraw timers run
pump(40)  # paint
win.grab().save(str(out / "20-factory-3d.png"))  # 2D + 3D while running
ws.view_pick.setCurrentText("3D"); ws.refresh(); pump(40)  # 3D only
win.grab().save(str(out / "21-factory-3d-only.png"))  # 3D only
ws.edit_btn.setChecked(True); pump()  # stop
win.open_workspace("plc"); pump()  # PLC workspace
plc = win.pages["plc"]  # page
plc.target.setCurrentIndex([plc.target.itemData(i) for i in range(plc.target.count())].index("openplc")); pump()  # OpenPLC target
if len(sys.argv) > 2:  # a real runtime address was given
    plc.dl_url.setText(sys.argv[2])  # address
    plc.download(blocking=True)  # real download
pump(40)  # paint
win.grab().save(str(out / "22-plc-download.png"))  # download panel
