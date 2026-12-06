"""Headless screenshots of the Tier 1 additions: schematic simulation, find, measure and notes, PDF export."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_tier1_screenshots.py docs/screenshots/tier1
import os, sys, tempfile  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.core.project import Project  # project
from axiom.app import build_window  # window factory
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "Tier 1 demo"  # demo project folder
Project.create(folder, "Tier 1 demo")  # make it
app, win = build_window(["axiom", str(folder)])  # build the window
win.confirm_close = False  # no close prompt
win.resize(1600, 1100); win.show()  # big window
def pump(n=30):  # let Qt paint
    for _ in range(n): app.processEvents()  # process events
win.open_workspace("pcb"); pump()  # Circuit and PCB
page = win.pages["pcb"]  # its page
page.open_example(); pump()  # RB-1 LED driver
page.sch_fit_all(); pump()  # zoom to the parts
page.sim_run(background=False); pump(60)  # operating point on ngspice
nets = list(page.sim_result.op_voltages())  # nets that have a voltage
print("nets", nets)  # for the log
for label in [f"V({n})" for n in nets[:2]]:  # two probe curves
    print(label, page._probe_label(label) is not None)  # add to the plot
pump(60)  # paint
win.grab().save(str(out / "01-schematic-sim-values.png")); print("ok sim")  # values on the sheet
from axiom.engines.eda.library import default_library  # parts
from axiom.engines.eda.schematic import NetLabel, Schematic, SchText  # sheet items
rc = Schematic(default_library())  # RC step-response sheet drawn in code
v = rc.place("Axiom:V_DC", 25.4, 50.8, value="PULSE(0 5 0.5m 1u 1u 2m 5m)")  # 5 V pulse
r = rc.place("Axiom:R", 50.8, 50.8, value="1k"); c = rc.place("Axiom:C", 76.2, 50.8, value="1u")  # 1 ms time constant
rc.annotate()  # V1, R1, C1
pin = lambda sym: {p.number: xy for p, xy in rc.pins_of(sym)}  # pin points
pv, pr, pc = pin(v), pin(r), pin(c)  # pin points
rc.labels += [NetLabel("IN", pv["1"]), NetLabel("IN", pr["1"]), NetLabel("OUT", pr["2"]), NetLabel("OUT", pc["1"])]  # nets by label
rc.place("power:GND", *pv["2"]); rc.place("power:GND", *pc["2"])  # grounds
rc.annotate(); rc.texts.append(SchText(".tran 5m", (25.4, 76.2)))  # LTspice-style directive on the sheet
page._set_sch(rc); page.sch_fit_all(); pump()  # show it
page.sim_run(background=False); pump(40)  # transient on ngspice
print("probe", page._probe_label("V(IN)") is not None, page._probe_label("V(OUT)") is not None)  # two voltage curves (one unit on the axis)
page.sim_split.setSizes([480, 300]) if hasattr(page, "sim_split") else None; pump(); page.sch_fit_all()  # room for the sheet, then fit
pump(60); win.grab().save(str(out / "02-schematic-sim-probe.png")); print("ok probe")  # sheet over the plot pane
page.open_example(); page.sch_fit_all(); pump()  # LED driver again for the rest
win.show_find(); dlg = win.find_dialog  # Ctrl+F
dlg.query.setText("CTRL"); dlg.run_find(); pump(40)  # find net labels
dlg.grab().save(str(out / "03-find.png")); dlg.hide(); print("ok find")  # dialog only
page.sim_clear(); page.sim_pane.hide(); pump()  # plain sheet again, plot pane closed
ov = win.canvas_tool("measure")  # Edit > Measure
ov.add_point(50.8, 50.8); ov.add_point(101.6, 50.8); ov.add_point(101.6, 76.2)  # two legs
pump(60); win.grab().save(str(out / "04-measure.png")); print("ok measure")  # chain and readout while the tool is on
win.canvas_tool("measure")  # tool off
ov.add_note(60, 95, "Check R2 power rating"); ov.add_cloud(110, 60, 150, 90, "Rev B")  # note and cloud
pump(60); win.grab().save(str(out / "05-notes-clouds.png")); print("ok notes")  # canvas
pdf = out / "06-export.pdf"  # PDF output
win.export_pdf(str(pdf)); print("ok pdf", pdf.exists())  # File > Export PDF
print("done")  # finished
