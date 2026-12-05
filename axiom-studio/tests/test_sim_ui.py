"""Headless UI tests for Circuit simulation and Virtual instruments (tested without a Windows GUI)."""  # module purpose

import pytest  # test framework

from axiom.core.project import Project  # projects
from axiom.core.settings import ApiKeyStore, Settings  # settings
from axiom.engines.spice import find_ngspice_library  # engine check
from axiom.ui.context import AppContext  # shared state
from axiom.ui.main_window import MainWindow  # window

needs_lib = pytest.mark.skipif(find_ngspice_library() is None, reason="ngspice shared library not installed")  # skip marker


@pytest.fixture  # fresh window per test
def window(qtbot, tmp_path, monkeypatch):  # window fixture
    monkeypatch.setenv("AXIOM_SETTINGS_DIR", str(tmp_path / "settings"))  # private settings
    ctx = AppContext(Project.create(tmp_path / "proj", "Sim test"), Settings(), ApiKeyStore(use_keyring=False))  # state
    win = MainWindow(ctx)  # window
    win.confirm_close = False  # no dialog
    qtbot.addWidget(win)  # cleanup
    yield win  # test runs
    session = getattr(ctx, "_axiom_circuit_session", None)  # shared session
    if session:  # created
        session.engine.close()  # stop the engine host


def test_pages_build(window):  # both pages are real workspaces now
    window.open_workspace("sim")  # simulation
    sim = window.pages["sim"]  # page
    assert sim.findChild(object, "NetlistEditor") is not None  # editor present
    window.open_workspace("instruments")  # instruments
    bench = window.pages["instruments"]  # page
    assert bench.tabs.count() == 8  # eight instruments
    assert "out" in bench.bench.nets()  # shares the circuit with simulation


@needs_lib  # needs ngspice
def test_run_probe_and_filter(window):  # LTspice flow: run, click a net, read the filter
    window.open_workspace("sim")  # go there
    sim = window.pages["sim"]  # page
    sim.session.engine.backend = "ngspice-shared"  # fast in-process engine in tests
    sim.run_simulation(background=False)  # run now
    res = sim.session.result  # result
    assert res is not None and "ac" in res.kinds()  # example has AC
    assert "Fidelity" in sim.honesty.text() and "Limits" in sim.honesty.text()  # honest label shown
    assert window.ctx.project.model.runs  # run recorded in the project
    sim.plot_choice.setCurrentIndex(res.kinds().index("ac"))  # show AC
    assert "low-pass" in sim.filter_box.toPlainText()  # filter report
    sim.add_probe("I(R1)")  # current probe
    sim.plot_choice.setCurrentIndex(res.kinds().index("tran"))  # show transient
    assert len(sim.plot.traces) >= 2  # two traces


@needs_lib  # needs ngspice
def test_step_from_ui(window):  # .step family overlays
    window.open_workspace("sim")  # go there
    sim = window.pages["sim"]  # page
    sim.session.engine.backend = "ngspice-shared"  # fast engine
    sim.run_step(background=False)  # three R1 values
    assert len(sim.step_results) == 3  # family kept
    assert "3 runs" in sim.sweep_summary.text()  # summary


@needs_lib  # needs ngspice
def test_bench_instruments_from_ui(window):  # DMM, scope and MFT through the page
    window.open_workspace("instruments")  # go there
    page = window.pages["instruments"]  # page
    page.session.engine.backend = "ngspice-shared"  # fast engine
    page.dmm_mode.setCurrentText("Ω")  # resistance
    page.dmm_red.setText("out")  # red on out
    r = page.measure_multimeter()  # read
    assert r is not None and r.unit == "Ω"  # measured
    page.run_mft()  # panel tests
    assert page.mft_table.rowCount() >= 10  # every check listed
    assert "certif" in page.mft_summary.text()  # fixed honesty line
    page.save_reading()  # keep it
    assert page.saved_list.count() == 1  # listed


@needs_lib  # needs ngspice
def test_background_run_through_engine_host(window, qtbot):  # the real app path: worker thread + engine host process
    window.open_workspace("sim")  # go there
    sim = window.pages["sim"]  # page
    sim.session.engine.backend = "ngspice-host"  # child process, as in the app
    with qtbot.waitSignal(sim.simulationFinished, timeout=60000):  # wait for the worker
        sim.run_simulation()  # background run
    assert sim.session.result is not None and sim.session.result.backend == "ngspice-host"  # ran in the host
    qtbot.waitUntil(lambda: sim._thread is None, timeout=10000)  # thread tidied up
