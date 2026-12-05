"""Circuit simulation engine tests (real ngspice when installed; parser and maths tests always run)."""  # module purpose

import math  # maths checks

import pytest  # test framework

from axiom.engines import spice  # engine under test
from axiom.engines.spice import (Analysis, Netlist, SpiceEngine, analyse_filter, evaluate, format_value, measure,  # pieces
                                 parse_raw, parse_value, spectrum)  # helpers

HAVE_LIB = spice.find_ngspice_library() is not None  # shared library present
HAVE_CLI = spice.find_engine("ngspice") is not None  # batch program present
needs_lib = pytest.mark.skipif(not HAVE_LIB, reason="ngspice shared library not installed")  # skip marker
needs_cli = pytest.mark.skipif(not HAVE_CLI, reason="ngspice program not installed")  # skip marker

RC = "RC\nV1 in 0 DC 0 AC 1 PULSE(0 1 0 1u 1u 0.5m 1m)\nR1 in out 1k\nC1 out 0 100n\n.end\n"  # 1.59 kHz low-pass


def test_values_round_trip():  # SPICE suffixes
    assert parse_value("4.7k") == pytest.approx(4700)  # kilo
    assert parse_value("1meg") == pytest.approx(1e6)  # mega, not milli
    assert parse_value("100n") == pytest.approx(1e-7)  # nano
    assert parse_value("10uF") == pytest.approx(1e-5)  # unit after suffix ignored
    assert format_value(4700, "Ω") == "4.7 kΩ"  # engineering text
    with pytest.raises(ValueError):  # not a number
        parse_value("abc")  # refused


def test_netlist_editing():  # elements, nodes, value and param edits
    net = Netlist("t\nR1 a b 1k\n+ \nC1 b 0 1u\nX1 a b sub\n.param g=2\n.tran 1u 1m\n.end")  # small netlist
    assert [e.name for e in net.elements()] == ["R1", "C1", "X1"]  # elements found
    assert net.nodes() == ["a", "b"]  # ground excluded
    net.replace_value("R1", "2k")  # change a value
    assert "R1 a b 2k" in net.text()  # changed
    net.set_param("g", "5")  # change a param
    assert ".param g=5" in net.text()  # changed
    net.strip_analyses()  # remove .tran
    assert not net.analyses()  # gone


def test_ascii_raw_parser_xyce_style():  # raw files written by Xyce or ngspice batch mode
    raw = ("Title: t\nDate: x\nPlotname: Transient Analysis\nFlags: real\nNo. Variables: 3\nNo. Points: 2\n"  # header
           "Variables: 0 TIME time\n\t1 V(OUT) voltage\n\t2 I(V1) current\nValues:\n0 0.0\n\t1.0\n\t-0.001\n1 1e-3\n\t2.0\n\t-0.002\n")  # data
    plots = parse_raw(raw.encode())  # parse
    assert plots[0].kind == "tran" and plots[0].scale == "time"  # transient with time axis
    assert plots[0].voltage("out") == [1.0, 2.0]  # node voltage
    assert plots[0].current("V1") == [-0.001, -0.002]  # branch current


def test_measurements_on_a_square_wave():  # scope-style measurements
    t = [i * 1e-6 for i in range(4001)]  # 4 ms
    y = [1.0 if (i % 1000) < 250 else 0.0 for i in range(4001)]  # 1 kHz, 25 % duty
    assert measure(t, y, "freq") == pytest.approx(1000, rel=1e-3)  # frequency
    assert measure(t, y, "duty") == pytest.approx(25, abs=0.5)  # duty
    assert measure(t, y, "pp") == 1.0  # peak to peak
    f, mag = spectrum(t, y, 4096)  # FFT
    assert f[max(range(1, len(mag)), key=lambda k: mag[k])] == pytest.approx(1000, rel=0.05)  # fundamental at 1 kHz


def test_filter_analysis_maths():  # first-order low-pass from its formula
    fc = 1000.0  # cutoff
    freq = [10 ** (1 + k / 50) for k in range(201)]  # 10 Hz .. 100 kHz
    h = [1 / complex(1, f / fc) for f in freq]  # H(f)
    rep = analyse_filter(freq, h)  # analyse
    assert rep.kind == "low-pass"  # type
    assert rep.cutoffs[0] == pytest.approx(fc, rel=0.02)  # -3 dB point
    assert rep.order_estimate == 1  # 20 dB/decade
    assert rep.phase_at_cutoff_deg == pytest.approx(-45, abs=2)  # phase at fc


@needs_lib  # needs the library
@pytest.mark.parametrize("backend", ["ngspice-shared", "ngspice-host"])  # in-process and engine host
def test_rc_filter_ac_tran_op(backend, tmp_path):  # the main analyses on a real engine
    eng = SpiceEngine(backend, tmp_path)  # engine
    try:  # always stop the host
        res = eng.simulate(RC, [Analysis.ac(10, 1e6, 30), Analysis.tran(3e-3, 5e-6), Analysis.op()])  # run
        assert sorted(res.kinds()) == ["ac", "op", "tran"]  # all three ran
        assert "ngspice" in res.engine and res.limits  # honest label
        assert "Ideal components" in res.limits  # passives only
        ac = res.plot("ac")  # AC result
        rep = analyse_filter(ac.x, ac.voltage("out"), ac.voltage("in"))  # filter report
        assert rep.cutoffs[0] == pytest.approx(1 / (2 * math.pi * 1e3 * 100e-9), rel=0.03)  # 1.59 kHz
        tr = res.plot("tran")  # transient
        assert measure(tr.x, tr.voltage("in"), "freq") == pytest.approx(1000, rel=0.01)  # source frequency
        assert max(evaluate(tr, "I(R1)")) > 0.0  # device current probe works
        assert evaluate(ac, "db(V(out)/V(in))")[-1] < -50  # far stopband
    finally:  # tidy
        eng.close()  # stop


@needs_cli  # needs the program
def test_batch_mode_matches_library(tmp_path):  # raw-file path through ngspice -b
    res = SpiceEngine("ngspice-cli", tmp_path).simulate(RC, [Analysis.ac(10, 1e6, 30)])  # run
    ac = res.plot("ac")  # AC
    assert analyse_filter(ac.x, ac.voltage("out"))  .cutoffs[0] == pytest.approx(1591, rel=0.03)  # same answer


@needs_lib  # needs the library
def test_noise_dc_tf_and_errors(tmp_path):  # other analyses and an honest error
    eng = SpiceEngine("ngspice-shared", tmp_path)  # engine
    net = "div\nV1 in 0 DC 10 AC 1\nR1 in out 10k\nR2 out 0 10k\n.end"  # divider
    res = eng.simulate(net, [Analysis.dc("V1", 0, 10, 1), Analysis.tf("out", "V1"), Analysis.noise("out", "V1", 10, 1e4)])  # run
    assert res.plot("dc").voltage("out")[-1] == pytest.approx(5.0)  # half of 10 V
    assert res.plot("tf").get("transfer_function")[0] == pytest.approx(0.5)  # gain 0.5
    assert res.plot("noise").names()  # spectra present
    with pytest.raises(spice.SimulationError):  # broken netlist
        eng.simulate("bad\nR1 a\n.end", [Analysis.op()])  # missing node and value
    with pytest.raises(spice.SimulationError):  # no analysis
        eng.simulate("x\nR1 a 0 1k\n.end")  # nothing to run


@needs_lib  # needs the library
def test_step_and_monte_carlo(tmp_path):  # .step and tolerance runs
    eng = SpiceEngine("ngspice-shared", tmp_path)  # engine
    steps = eng.step(RC, "R1", ["1k", "2k"], [Analysis.ac(10, 1e5, 20)])  # two values
    cuts = [analyse_filter(r.plot("ac").x, r.plot("ac").voltage("out")).cutoffs[0] for r in steps]  # cutoffs
    assert cuts[0] == pytest.approx(2 * cuts[1], rel=0.05)  # double R halves fc
    mc = eng.monte_carlo(RC, 5, {"R": 0.05, "C": 0.1}, [Analysis.op()], seed=1)  # five runs
    assert len(mc) == 5 and all(0.95e3 <= r.params["R1"] <= 1.05e3 for r in mc)  # within tolerance
    assert "Monte Carlo" in mc[0].limits  # says what varied
