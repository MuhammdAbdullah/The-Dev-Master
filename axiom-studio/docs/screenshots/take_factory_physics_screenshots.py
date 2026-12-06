"""Headless screenshots of the Factory workspace on the Panda3D game engine with Bullet physics."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_factory_physics_screenshots.py docs/screenshots
import os, sys, tempfile, time  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.core.project import Project  # project
from axiom.app import build_window  # window factory
from axiom.engines import factory_sim as fs  # scene parts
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
assert ws.game, "game engine view did not start"  # this script is for the game view
ws.views.setSizes([560, 1040])  # give 3D more room
ws.speed.setCurrentIndex(3)  # fast clock (screenshots only)
ws.run_btn.setChecked(True); pump()  # Run
ws.session.scene.parts["Start_PB"].pressed = True; ws.advance(0.2)  # start
ws.session.scene.parts["Start_PB"].pressed = False; ws.advance(42.0)  # run 42 s: boxes in both bins
v = ws.view3d  # game view
v.set_view("Iso"); v.rig.dist *= 0.8; ws.refresh(); pump(40)  # iso view of the cell
win.grab().save(str(out / "30-factory-game-3d.png"))  # 2D + 3D while running
ws.view_pick.setCurrentText("3D"); pump()  # 3D only
v.rig.target, v.rig.yaw, v.rig.pitch, v.rig.dist = (3.6, -0.2, 0.7), -60.0, 28.0, 4.2  # close-up of pusher, reject bin and arm
ws.advance(1.5); pump(40)  # a few more frames
win.grab().save(str(out / "31-factory-3d-closeup.png"))  # close-up
v.set_camera_mode("walk"); v.rig.pos, v.rig.yaw, v.rig.pitch = (1.0, -3.2, 1.7), 20.0, 12.0  # first-person on the floor beside the line
ws.advance(1.0); pump(40)  # frames
win.grab().save(str(out / "32-factory-walk.png"))  # walk mode
ws.edit_btn.setChecked(True); pump()  # back to Edit
v.set_camera_mode("orbit"); v.set_view("Iso")  # orbit
sc = ws.session.scene  # scene
sc.add(fs.Conveyor("CV_Upper", 0.0, 2.2, length=3.0, width=0.5, speed=0.5))  # demo: raised belt
sc.parts["CV_Upper"].z = 0.6  # 0.6 m above the standard height
sc.add(fs.Emitter("Feeder_Tall", 0.3, 2.2, period=1.4, box_size=0.14, box_height=0.42, pattern="plastic"))  # tall boxes that tip
sc.parts["Feeder_Tall"].z = 0.6  # on the raised belt
ws.refresh(); v.selected = "CV_Upper"; ws._select_from_3d("CV_Upper"); v.set_xray(False)  # select the new belt
ws.session.physics = True  # physics on
sc.reset(); sc.enable_physics(True)  # bodies for the new layout
for _ in range(1300): sc.step(0.01)  # 13 s: tall boxes run off the raised belt end and tumble onto the floor
v.rig.target, v.rig.yaw, v.rig.pitch, v.rig.dist = (2.6, 2.0, 0.6), -110.0, 22.0, 5.5  # look at the belt end
ws.refresh(); pump(40)  # draw
win.grab().save(str(out / "33-factory-physics-tipping.png"))  # boxes tipped on the floor
v.set_xray(True); v.set_view("Iso"); ws.refresh(); pump(40)  # x-ray of the whole cell in Edit
win.grab().save(str(out / "34-factory-edit-xray.png"))  # edit mode, selection, x-ray
