"""Virtual instrument tests on real ngspice (skipped without it) and on the panel model (always)."""  # module purpose

import sys  # platform check
import pytest  # test framework

from axiom.engines import instruments as inst  # instruments
from axiom.engines import sigrok  # logic decoders
from axiom.engines.spice import SpiceEngine, find_ngspice_library  # engine

needs_lib = pytest.mark.skipif(find_ngspice_library() is None, reason="ngspice shared library not installed")  # skip marker
DIVIDER = "div\nV1 in 0 DC 10\nR1 in out 10k\nR2 out 0 10k\n.end"  # 5 V divider


@pytest.fixture(scope="module")  # one engine for the module
def engine(tmp_path_factory):  # engine fixture
    return SpiceEngine("ngspice-shared", tmp_path_factory.mktemp("spice"))  # in-process for speed


@needs_lib  # needs the library
def test_multimeter_modes(engine):  # V, loading, A, Ω, continuity
    dmm = inst.Multimeter(inst.Bench(engine, DIVIDER))  # meter
    dmm.loading = False  # ideal
    assert dmm.measure("DC V", "out").value == pytest.approx(5.0, rel=1e-4)  # half
    dmm.loading = True  # 10 MΩ input
    assert dmm.measure("DC V", "out").value < 5.0  # loads the divider slightly
    assert dmm.measure("DC A", "R1").value == pytest.approx(0.5e-3, rel=1e-3)  # 10 V / 20 kΩ
    r = dmm.measure("Ω", "out")  # sources switched off: 10k || 10k
    assert r.value == pytest.approx(5000, rel=1e-3) and r.fidelity == "High"  # 5 kΩ, honest fidelity
    assert dmm.measure("Continuity", "in").details["beep"]  # V1 shorted when dead


@needs_lib  # needs the library
def test_generator_scope_and_clamp(engine):  # AC through the bench
    bench = inst.Bench(engine, "rc\nR1 a out 10\nC1 out 0 10u\n.end")  # heavy RC load
    bench.generator.node, bench.generator.frequency, bench.generator.amplitude = "a", 1000, 2.0  # 1 kHz 2 Vpp
    assert inst.Multimeter(bench).measure("AC V", "a").value == pytest.approx(0.707 * (10 + 15.9j).__abs__() / (60 + 15.9j).__abs__(), rel=0.05)  # divider with 50 Ω output
    scope = inst.Oscilloscope(bench)  # scope
    scope.channels[0].source, scope.time_per_div, scope.settle_time = "V(a)", 5e-4, 2e-3  # CH1, 5 ms screen
    cap = scope.acquire()  # run
    assert cap.triggered and cap.measurements["CH1"]["freq"] == pytest.approx(1000, rel=0.02)  # triggered on 1 kHz
    assert inst.CurrentClamp(bench).measure("AC A", "R1").value >= 0.01  # about 11 mA round R1, shown at 10 mA resolution


@needs_lib  # needs the library
def test_power_supply_current_limit(engine):  # CV to CC switch
    bench = inst.Bench(engine, "load\nRload p 0 2\n.end")  # 2 Ω load
    bench.supplies[0].node, bench.supplies[0].voltage, bench.supplies[0].current_limit = "p", 5.0, 1.0  # 5 V, 1 A limit
    row = bench.supply_status()[0]  # read
    assert row["mode"] == "CC" and row["voltage"] == pytest.approx(2.0)  # limited: 1 A into 2 Ω
    bench.supplies[0].current_limit = 5.0  # raise the limit
    row = bench.supply_status()[0]  # read again
    assert row["mode"] == "CV" and row["voltage"] == pytest.approx(5.0)  # constant voltage


def _uart(byte: int, sr: float, baud: float) -> list[int]:  # one UART frame as samples
    spb = int(sr / baud)  # samples per bit
    bits = [1] * 20 + [0] + [(byte >> i) & 1 for i in range(8)] + [1] * 20  # idle, start, data, idle
    return [b for b in bits for _ in range(spb)]  # expand


def test_builtin_decoders():  # UART, I2C, SPI without sigrok
    sr = 1e6  # sample rate
    assert [a.value for a in sigrok.decode_uart(_uart(0x41, sr, 9600) + _uart(0x5A, sr, 9600), sr, 9600)] == [0x41, 0x5A]  # two bytes
    scl, sda = [1, 1], [1, 0]  # START: SDA falls while SCL high
    for bit in [1, 0, 1, 0, 0, 0, 0, 0, 0]:  # address 0x50 write + ACK(0)
        scl += [0, 0, 1, 1]  # clock pulse
        sda += [bit, bit, bit, bit]  # data stable while high
    scl += [0, 1, 1]  # back high
    sda += [0, 0, 1]  # STOP: SDA rises while SCL high
    texts = [a.text for a in sigrok.decode_i2c(scl, sda, sr)]  # decode
    assert texts[0] == "Start" and texts[1].startswith("Address 50 write ACK") and texts[-1] == "Stop"  # full transaction
    clk, mosi = [], []  # SPI mode 0
    for bit in [1, 0, 1, 0, 0, 1, 0, 1]:  # 0xA5
        clk += [0, 0, 1, 1]  # clock
        mosi += [bit] * 4  # data
    assert sigrok.decode_spi(clk, mosi, None, None, sr)[0].value == 0xA5  # word


@pytest.mark.xfail(sys.platform == "win32", reason="Known Windows issue: the sigrok-cli 0.7.2 Windows build exits with STATUS_DLL_NOT_FOUND on the CI runner; built-in UART, I2C and SPI decoders still work.", strict=False)  # tracked, not hidden
@pytest.mark.skipif(sigrok.find_sigrok() is None, reason="sigrok-cli not installed")  # needs sigrok
def test_sigrok_cli_uart():  # real libsigrokdecode
    cap = sigrok.DigitalCapture(1e6)  # capture
    cap.add("TX", _uart(0x41, 1e6, 9600))  # one byte
    ann, engine = sigrok.decode(cap, "uart", {"rx": "TX"}, {"baudrate": 9600})  # decode
    assert "sigrok" in engine and ann[0].value == 0x41  # decoded by sigrok


@pytest.mark.xfail(sys.platform == "win32", reason="Known Windows issue: the sigrok-cli 0.7.2 Windows build exits with STATUS_DLL_NOT_FOUND on the CI runner; built-in UART, I2C and SPI decoders still work.", strict=False)  # tracked, not hidden
@needs_lib  # needs the library
def test_logic_analyser_on_simulated_net(engine):  # transient -> digitise -> decode
    bench = inst.Bench(engine, "u\nVtx tx 0 PWL(0 3.3 100u 3.3 101u 0 205u 0 206u 3.3 309u 3.3 310u 0 413u 0 414u 3.3 2m 3.3)\nR1 tx 0 10k\n.end")  # 0xFD frame
    la = inst.LogicAnalyser(bench)  # analyser
    la.probes, la.duration = {"D0": "tx"}, 2e-3  # one channel
    cap, _ = la.capture()  # capture
    ann, reading = inst.LogicAnalyser.decode(cap, "uart", {"rx": "D0"}, {"baudrate": 9600})  # decode
    assert ann[0].value == 0xFD and reading.fidelity == "High"  # decoded


def test_panel_testers():  # insulation and multifunction on the demo panel
    panel = inst.PanelModel.demo()  # FC-1 panel
    ir = inst.InsulationTester(panel).measure(500)  # all conductors to PE
    assert 50e6 < ir.value < 100e6 and ir.fidelity == "Low"  # parallel of the five, honest fidelity
    with pytest.raises(ValueError):  # not a tester range
        inst.InsulationTester(panel).measure(400)  # refused
    report = inst.MultifunctionTester(panel).run_all()  # full sequence
    assert report.details["failed"] == 0  # demo is healthy
    panel.bonding[2].resistance = 0.8  # broken conveyor bond
    panel.conductors[0].insulation_to_pe = 0.2e6  # wet L1 cable
    report = inst.MultifunctionTester(panel).run_all()  # again
    assert report.details["failed"] == 2  # both faults found
    assert "not a substitute" in report.details["note"] and "certif" in report.details["note"]  # never a certificate
