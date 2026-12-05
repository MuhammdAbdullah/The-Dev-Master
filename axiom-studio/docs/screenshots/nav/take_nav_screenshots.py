"""Screenshots of the slim navigation strip in a few workspaces."""  # purpose
import os, sys, tempfile  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.core.project import Project  # project
from axiom.app import build_window  # window
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "RB-1"  # project
Project.create(folder, "RB-1 robot buggy")  # make it
app, win = build_window(["axiom", str(folder)]); win.confirm_close = False; win.resize(1600, 960); win.show()  # window
def pump(n=40):  # paint
    for _ in range(n): app.processEvents()  # events
win.open_workspace("hub"); pump(); win.pages["hub"]._load_buggy()  # template
win.open_workspace("pcb"); win.pages["pcb"].import_pcb(str(Path("tests/fixtures/buggy.kicad_pcb").resolve())); win.pages["pcb"].import_sch(str(Path("tests/fixtures/led.kicad_sch").resolve())); pump(); win.grab().save(str(out / "nav-pcb.png"))  # PCB
win.open_workspace("cad"); win.pages["cad"].rebuild(); pump(); win.grab().save(str(out / "nav-cad.png"))  # CAD
cad = win.pages["cad"]; cad.sketch_new(); v = cad.sketch_view  # sketch
v.set_tool("rect"); v.click_mm(-40, -25); v.click_mm(40, 25)  # rectangle
v.set_tool("circle"); v.click_mm(0, 0); v.click_mm(10, 0)  # circle
v.set_tool("line"); v.click_mm(50, -25); v.click_mm(80, -25); v.click_mm(80, 10); v.click_mm(50, -25); v.finish_chain()  # triangle
v.set_tool("select"); v.click_mm(40, 0); pump(); win.grab().save(str(out / "cad-sketch.png"))  # selected rectangle
cad.depth.setValue(12); cad.extrude_sketch(); cad.view.set_view("Trimetric", -30.0, 22.0); pump(); win.grab().save(str(out / "cad-extrude.png"))  # extruded
win.open_workspace("plc"); pump(); win.grab().save(str(out / "nav-plc.png"))  # PLC
win.open_workspace("firmware"); win.pages["firmware"].new_project(); pump(); win.grab().save(str(out / "theme-firmware.png"))  # IDE dark
win.open_workspace("factory"); pump(); win.grab().save(str(out / "theme-factory.png"))  # factory
win.open_workspace("sim"); win.pages["sim"].run_simulation(background=False); pump(); win.grab().save(str(out / "theme-sim.png"))  # simulator light
print("done")  # finished
