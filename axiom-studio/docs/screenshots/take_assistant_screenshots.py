"""Headless screenshots of the assistant at work in two workspaces, driven by a scripted (offline) model so no key is needed."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_assistant_screenshots.py docs/screenshots
import os, sys, tempfile  # standard library
from pathlib import Path  # paths
os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.app import build_window  # window factory
from axiom.assistant.llm import FakeClient  # scripted model
from axiom.core.project import Project  # project
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)  # output folder
folder = Path(tempfile.mkdtemp()) / "RB-1"  # demo project folder
Project.create(folder, "RB-1")  # make it
app, win = build_window(["axiom", str(folder)])  # build the window
win.confirm_close = False  # no close prompt
win.resize(1600, 960); win.show()  # big window
def pump(n=20):  # let Qt paint
    for _ in range(n): app.processEvents()  # process events
def call(tool_name, **inp): return {"name": tool_name, "input": inp}  # scripted tool call
win.open_workspace("hub"); pump(); win.pages["hub"]._load_buggy(); pump()  # robot buggy template
panel = win.assistant; panel.run_sync = True  # run requests inline
def demo(wid, prompt, turns, row, name):  # one scripted conversation and a screenshot
    win.open_workspace(wid); pump(30)  # open the workspace
    if not panel.isVisible(): win.toggle_assistant()  # open the panel
    panel.new_chat(); panel.client_override = FakeClient(turns, model="claude-opus-5-5")  # scripted model priced like the default
    panel.refresh_header(); panel.input.setText(prompt); panel.ask(); pump(30)  # ask
    panel.preview.setCurrentRow(row); pump(30)  # show one change in detail
    win.grab().save(str(out / name)); print("ok", name)  # save
body = "(* Start/stop latch for the drive motor *)\nMotor_Run := (Start_PB OR Motor_Run) AND NOT Stop_PB AND NOT E_Stop;\nRun_Lamp := Motor_Run;"  # ST code
demo("plc", "Write a start/stop latch for the motor with an e-stop", [  # PLC demo
    {"text": "I'll add the tags first, then the latch.", "tool_calls": [call("plc_get_program")]},  # read
    {"tool_calls": [call("plc_set_tags", tags=[{"name": "Start_PB", "type": "BOOL", "address": "%IX0.0", "comment": "Start push button (NO)"},  # tags
                                               {"name": "Stop_PB", "type": "BOOL", "address": "%IX0.1", "comment": "Stop push button (NC wired, TRUE = pressed)"},  # more
                                               {"name": "E_Stop", "type": "BOOL", "address": "%IX0.2", "comment": "E-stop relay feedback"},  # more
                                               {"name": "Motor_Run", "type": "BOOL", "address": "%QX0.0", "comment": "Motor contactor"},  # more
                                               {"name": "Run_Lamp", "type": "BOOL", "address": "%QX0.1", "comment": "Running lamp"}]),  # more
                    call("plc_write_block", name="Main", kind="PROGRAM", language="ST", body=body, comment="Motor latch")]},  # code
    {"tool_calls": [call("describe_change", title="Motor start/stop latch", limits="Checked by the Axiom IEC compiler only; the e-stop circuit itself must be hard-wired, this code is not a safety function.")]},  # title
    {"text": "Queued 5 tags and a Main program with the latch. Run it in the simulator, then download it yourself when you are happy."},  # reply
], 0, "20-assistant-plc.png")  # screenshot
demo("pcb", "Add a status LED on a free GPIO", [  # PCB demo
    {"tool_calls": [call("project_overview"), call("pcb_check_pin_map")]},  # read
    {"tool_calls": [call("add_parts", parts=[{"designator": "D9", "value": "LED green", "footprint": "LED_SMD:LED_0603_1608Metric", "mpn": "150060GS75000", "manufacturer": "Wurth"},  # LED
                                             {"designator": "R30", "value": "1k", "footprint": "Resistor_SMD:R_0603_1608Metric"}]),  # resistor
                    call("add_signals", signals=[{"name": "LED_STATUS", "kind": "digital", "description": "Status LED, active high"}]),  # signal
                    call("assign_pins", pins=[{"signal": "LED_STATUS", "designator": "U1", "pin": "PC13", "function": "GPIO_Output"}]),  # pin
                    call("describe_change", title="Add status LED", limits="1k gives about 1.3 mA with a 2 V LED at 3.3 V; check the LED datasheet.")]},  # title
    {"text": "Queued a green LED on PC13 (free on U1) with a 1k resistor. Sync to KiCad after Apply."},  # reply
], 3, "21-assistant-pcb.png")  # screenshot
print("done")  # finished
