"""Headless screenshots of the CAD side: part, assembly, top view, parametric change, drawing sheet, exploded view."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_cad_screenshots.py docs/screenshots/cad
import os, sys, tempfile  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.core.project import Project  # project
from axiom.app import build_window  # window
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "RB-1"  # project folder
Project.create(folder, "RB-1 robot buggy")  # make it
app, win = build_window(["axiom", str(folder)])  # window
win.confirm_close = False; win.resize(1600, 960); win.show()  # big window
def pump(n=40):  # paint
    for _ in range(n): app.processEvents()  # events
def shot(name): pump(); win.grab().save(str(out / name)); print("saved", name)  # save one
win.open_workspace("hub"); pump(); win.pages["hub"]._load_buggy()  # RB-1 template
win.open_workspace("pcb"); win.pages["pcb"].import_pcb(str(Path("tests/fixtures/buggy.kicad_pcb").resolve())); pump()  # RB-1 board outline
win.open_workspace("cad"); cad = win.pages["cad"]; cad.rebuild(); pump()  # chassis
shot("cad-1-part.png")  # part with feature tree
cad.show_parameters(); shot("cad-1b-properties.png"); cad.left_tabs.button(0).click()  # parameters tab
for k, t in enumerate(["Sketch", "Assembly", "Evaluate", "Drawing"]):  # other ribbon tabs
    cad.ribbon_tabs.setCurrentIndex(k + 1); shot(f"cad-tab-{t.lower()}.png")  # each tab
cad.ribbon_tabs.setCurrentIndex(0)  # back to Features
cad.place_board(quiet=True); shot("cad-2-assembly.png")  # chassis with PCB on standoffs
cad.view.set_view("Top", 0.0, 89.0); shot("cad-3-top.png")  # top view
cad.view.set_view("Right", -90.0, 0.0); shot("cad-4-side.png"); cad.view.set_view("Trimetric", -30.0, 22.0)  # side view
win.open_workspace("docs"); docs = win.pages["docs"]; pump()  # documents workspace
for k in range(docs.tabs.count()):  # find the drawings tab
    if docs.tabs.tabText(k) == "Drawings": docs.tabs.setCurrentIndex(k)  # show it
names = [docs.sheet_pick.itemText(i) for i in range(docs.sheet_pick.count())]; print(names)  # sheets
from PySide6.QtSvg import QSvgRenderer  # SVG to picture
from PySide6.QtGui import QImage, QPainter, QColor  # picture
from PySide6.QtCore import QByteArray  # bytes
from axiom.engines import manufacturing as mf  # sheets
for i, n in enumerate(names[:2]):  # exploded assembly and base_link part
    docs.sheet_pick.setCurrentIndex(i); pump(); shot(f"drawing-{i+1}.png")  # screen
    sheet = docs.sheets()[i]  # the sheet
    r = QSvgRenderer(QByteArray(mf.sheet_svg(sheet).encode()))  # render it
    size = r.defaultSize(); scale = 2400 / max(1, size.width())  # 2400 px wide
    img = QImage(int(size.width() * scale), int(size.height() * scale), QImage.Format_RGB32); img.fill(QColor("white"))  # canvas
    p = QPainter(img); r.render(p); p.end(); img.save(str(out / f"sheet-{i+1}.png")); print("sheet", n)  # save
