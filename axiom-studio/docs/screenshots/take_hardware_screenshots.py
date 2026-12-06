"""Headless screenshots of the hardware bench tabs (Firmware workspace) running against the fake probe and fake board."""  # purpose
# Run from the axiom-studio folder: python docs/screenshots/take_hardware_screenshots.py docs/screenshots/hardware
import os  # environment
import sys  # arguments
import tempfile  # scratch folders
import time  # waits
from pathlib import Path  # paths

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # no display in the cloud
os.environ["AXIOM_SETTINGS_DIR"] = tempfile.mkdtemp()  # fresh settings
sys.path.insert(0, "src")  # app source
from axiom.app import build_window  # window factory  # noqa: E402
from axiom.core.project import Project  # project  # noqa: E402
from axiom.engines.elf_symbols import Symbol  # watch items  # noqa: E402

out = Path(sys.argv[1])  # output folder
out.mkdir(parents=True, exist_ok=True)  # make it
folder = Path(tempfile.mkdtemp()) / "RB-1"  # demo project
Project.create(folder, "RB-1")  # create it
app, win = build_window(["axiom", str(folder)])  # window
win.confirm_close = False  # no close prompt
win.resize(1600, 980)  # big window
win.show()  # show offscreen


def pump(n: int = 30) -> None:  # let Qt paint
    for _ in range(n):  # several rounds
        app.processEvents()  # process events


def run(b, seconds: float, ros: bool = False) -> None:  # advance the bench as the timer would
    for _ in range(int(seconds / 0.02)):  # 20 ms steps
        b.bench.tick(0.02)  # motors
        if ros and b.bridge:  # ROS link
            b.bridge.bus.publish("/cmd_vel", {"linear_x": 0.12, "angular_z": 0.6})  # teleop keeps sending an arc
        if b.bridge:  # ROS link
            b.bridge.tick(0.02)  # topics
    b._show_motors()  # readouts


win.open_workspace("hub")  # hub
pump()  # paint
win.pages["hub"]._load_buggy()  # RB-1 template
win.open_workspace("firmware")  # Firmware and MCU
page = win.pages["firmware"]  # its page
page.new_project()  # starter firmware
b = page.bench  # hardware bench
b.fake_probe.setChecked(True)  # fake probe
os.environ["AXIOM_FAKE_PROBE"] = "no_target"  # show the advice for a wiring fault
b.test_connection()  # fails with advice
b.setCurrentIndex(0)  # Probe tab
pump(60)  # paint
win.grab().save(str(out / "hw-01-probe-advice.png"))  # save
os.environ["AXIOM_FAKE_PROBE"] = "ok"  # working probe
b.connect_live()  # live link to the fake target
for name, addr, typ in (("loop_count", 0x20000000, "int32"), ("speed_left", 0x20000004, "int32")):  # starter variables
    b.watch.add_symbol(Symbol(name, addr, 4), typ)  # watch
b.watch.add_address("TIM3.CNT", 0x40000424)  # timer counter
for _ in range(40):  # four seconds of samples, compressed
    b.sample_live()  # read
    time.sleep(0.02)  # let the fake firmware run
b.setCurrentIndex(1)  # Live watch
pump(60)  # paint
win.grab().save(str(out / "hw-02-live-watch.png"))  # save
b.load_peripherals()  # register map
b.periph_combo.setCurrentText("GPIOA")  # port A
b.read_registers()  # read
b.regs_tree.topLevelItem(4).setExpanded(True)  # open IDR
b.setCurrentIndex(2)  # Registers
pump(60)  # paint
win.grab().save(str(out / "hw-03-registers.png"))  # save
b.setCurrentWidget(b.pins_page)  # Pins
b.sample_live()  # read pins
pump(60)  # paint
win.grab().save(str(out / "hw-04-pins.png"))  # save
b.motor_port.setCurrentText("Fake board (no hardware)")  # fake motors
b.toggle_motor_link()  # connect
for n in ("left", "right"):  # limits above start-up current
    b.limits[n].setValue(1500)  # 1.5 A
b.arm_motors()  # arm
b.sliders["left"].setValue(50)  # left forward
b.sliders["right"].setValue(-30)  # right reverse
run(b, 2.0)  # run
b.setCurrentIndex(5)  # Motor test
pump(60)  # paint
win.grab().save(str(out / "hw-05-motor-test.png"))  # save
b.stop_all("screenshot")  # stop
b.arm_motors()  # arm again
b.toggle_ros()  # serial bridge on the in-app bus
run(b, 3.0, ros=True)  # drive an arc
b.setCurrentIndex(6)  # ROS 2
pump(60)  # paint
win.grab().save(str(out / "hw-06-ros2.png"))  # save
b.toggle_ros()  # stop link
b.stop_all("screenshot")  # stop
b.bench.channels["left"].history.clear()  # fresh recording
b.arm_motors()  # arm
b.ramp_spin.setValue(500)  # near step
b.sliders["left"].setValue(50)  # step
run(b, 1.5)  # record
b.hil_tau.setValue(0.20)  # model a bit slow on purpose
b.run_hil()  # compare
b.setCurrentIndex(7)  # HIL compare
pump(60)  # paint
win.grab().save(str(out / "hw-07-hil.png"))  # save
b.shutdown()  # stop everything
print("done")  # finished
