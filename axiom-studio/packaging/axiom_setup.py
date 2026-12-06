"""Axiom Engine Setup: first-run engine check and set-up of the Linux engines (ROS 2, Gazebo, OpenFOAM) in WSL 2.

Command line (used by the installer and CI):
  "Axiom Engine Setup.exe" [--auto-wsl]                     open the window (--auto-wsl: start the Linux engine set-up if WSL 2 is on)
  "Axiom Engine Setup.exe" --self-check [report.json] [--no-wsl]   check engines, write the report, exit 0 if required engines work
  "Axiom Engine Setup.exe" --install-wsl [--quiet]          import the Linux engines if WSL 2 is on (never turns WSL on by itself)
  "Axiom Engine Setup.exe" --remove-wsl                     remove the Linux engines (uninstaller)
  "Axiom Engine Setup.exe" --purge-user-data                remove settings, saved API key and engine data (uninstaller, when asked)
"""  # module purpose and usage

from __future__ import annotations  # allow modern type hints

import sys  # arguments and exit codes
from pathlib import Path  # file paths

sys.path.insert(0, str(Path(__file__).resolve().parent))  # find engine_check next to this file when run from source
import engine_check as ec  # noqa: E402  checks and WSL helpers


def cli(argv: list[str]) -> int | None:  # handle command-line modes; None means "open the window"
    if "--self-check" in argv:  # engine check without a window
        i = argv.index("--self-check")  # position of the flag
        nxt = argv[i + 1] if len(argv) > i + 1 and not argv[i + 1].startswith("--") else None  # optional report path
        report = ec.self_check(include_wsl="--no-wsl" not in argv)  # run every check
        ec.write_report(report, Path(nxt) if nxt else ec.default_report_path())  # save it
        print(report.summary())  # one line for logs
        for r in report.results:  # each row
            print(f"{r.status.upper():8}{r.name:32}{r.detail}")  # readable line
        return 0 if report.required_ok() else 1  # CI fails when a required engine is broken
    if "--install-wsl" in argv:  # import the Linux engines without a window
        state, detail = ec.wsl_state()  # is WSL on?
        if state == "ready":  # already there
            print(detail)  # say so
            return 0  # nothing to do
        if state != "no-distro":  # WSL off or not Windows: never turn it on silently (needs admin and a restart)
            print(f"Skipped: {detail}. Open Axiom Engine Setup to turn WSL on.")  # say so
            return 0 if "--quiet" in argv else 2  # a silent install must not fail because of this
        ok = ec.import_distro(lambda f, m: print(f"{f * 100:5.1f}% {m}", flush=True), print)  # import with text progress
        ec.write_report(ec.self_check(), ec.default_report_path())  # refresh the report
        return 0 if ok else 3  # result
    if "--remove-wsl" in argv:  # uninstaller
        print(ec.remove_distro())  # remove and say so
        return 0  # always succeed so the uninstall goes on
    if "--purge-user-data" in argv:  # uninstaller, when the user asked
        for item in ec.purge_user_data():  # each removed item
            print("removed", item)  # log it
        return 0  # done
    return None  # no command-line mode: open the window


def window(auto_wsl: bool = False) -> int:  # the set-up window (auto_wsl: start the Linux engine set-up straight after the first check)
    from PySide6.QtCore import QObject, QThread, Signal  # threads and signals
    from PySide6.QtGui import QColor  # status colours
    from PySide6.QtWidgets import (QApplication, QGroupBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,  # widgets
                                   QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)  # more widgets

    class Worker(QObject):  # runs a slow job off the UI thread
        progress = Signal(float, str)  # fraction and message
        log = Signal(str)  # log line
        done = Signal(object)  # result

        def __init__(self, job):  # job(worker) -> result
            super().__init__()  # QObject set-up
            self.job = job  # remember it

        def run(self):  # thread entry
            self.done.emit(self.job(self))  # run and hand back the result

    app = QApplication.instance() or QApplication(sys.argv)  # Qt application
    w = QWidget()  # main window
    w.setWindowTitle("Axiom Studio: engine setup and check")  # title
    w.resize(860, 640)  # size
    lay = QVBoxLayout(w)  # vertical layout
    lay.addWidget(QLabel("Axiom Studio runs open-source engines behind its own screens. This window checks that each one starts on this PC "  # intro text
                         "and sets up the Linux engines (ROS 2, Gazebo, MoveIt 2, OpenFOAM, openEMS) in WSL 2."))  # intro text, continued
    lay.itemAt(0).widget().setWordWrap(True)  # wrap the intro
    table = QTableWidget(0, 3)  # engine table
    table.setHorizontalHeaderLabels(["Engine", "Status", "Details"])  # columns
    table.horizontalHeader().setStretchLastSection(True)  # details take the spare width
    table.setColumnWidth(0, 260)  # engine column width
    lay.addWidget(table, 1)  # add with stretch
    summary = QLabel("Not checked yet")  # summary line
    lay.addWidget(summary)  # add it
    check_btn = QPushButton("Check engines again")  # re-run button
    lay.addWidget(check_btn)  # add it
    box = QGroupBox("Linux engines in WSL 2 (robotics, CFD, field solver)")  # WSL section
    blay = QVBoxLayout(box)  # its layout
    wsl_label = QLabel("")  # WSL state text
    wsl_label.setWordWrap(True)  # wrap
    blay.addWidget(wsl_label)  # add it
    bar = QProgressBar()  # progress of the import
    bar.setRange(0, 1000)  # fine steps
    blay.addWidget(bar)  # add it
    row = QHBoxLayout()  # buttons row
    enable_btn = QPushButton("Turn on WSL (admin prompt, then restart Windows)")  # step 1 when WSL is off
    import_btn = QPushButton("Set up Linux engines")  # step 2
    row.addWidget(enable_btn)  # add
    row.addWidget(import_btn)  # add
    blay.addLayout(row)  # add the row
    logbox = QPlainTextEdit()  # log
    logbox.setReadOnly(True)  # view only
    logbox.setMaximumHeight(140)  # keep it small
    blay.addWidget(logbox)  # add it
    lay.addWidget(box)  # add the section
    lay.addWidget(QLabel("Engines are tools for engineering estimates. Nothing here is a safety or compliance certification."))  # standing disclaimer
    threads = []  # keep threads alive while they run
    window.threads = threads  # visible to tests, so they can wait for background work before Qt shuts down

    def start(job, on_done):  # run a job in a thread
        th = QThread()  # thread
        wk = Worker(job)  # worker
        wk.moveToThread(th)  # run it there
        th.started.connect(wk.run)  # start the job with the thread
        wk.progress.connect(lambda f, m: (bar.setValue(int(f * 1000)), bar.setFormat(m)))  # progress bar
        wk.log.connect(logbox.appendPlainText)  # log lines
        wk.done.connect(on_done)  # result handler
        wk.done.connect(th.quit)  # stop the thread when done
        threads.append((th, wk))  # keep references
        th.start()  # go

    def show_report(report):  # fill the table
        table.setRowCount(0)  # clear
        colours = {"ok": QColor("#1e8e3e"), "failed": QColor("#c5221f"), "missing": QColor("#b06000")}  # green, red, amber
        for r in report.results:  # each row
            i = table.rowCount()  # new row index
            table.insertRow(i)  # add it
            table.setItem(i, 0, QTableWidgetItem(r.name + ("" if r.required else "  (optional)")))  # engine name
            st = QTableWidgetItem({"ok": "Works", "failed": "Fails to start", "missing": "Not set up"}[r.status])  # status words
            st.setForeground(colours[r.status])  # colour
            table.setItem(i, 1, st)  # status cell
            table.setItem(i, 2, QTableWidgetItem(r.detail))  # details
        summary.setText(report.summary() + ("" if report.required_ok() else ". Some required engines do not work: see Details."))  # summary
        ec.write_report(report, ec.default_report_path())  # save for the app
        refresh_wsl()  # update the WSL section
        check_btn.setEnabled(True)  # allow another run
        maybe_auto_import()  # installer's "set up now" choice

    auto = [auto_wsl]  # one-shot flag for the first check (a list so the inner function can clear it)

    def maybe_auto_import():  # after the first check, start the WSL set-up if the installer asked for it
        if auto[0] and ec.wsl_state()[0] == "no-distro":  # asked for, and WSL is on without our distro
            auto[0] = False  # only once
            do_import()  # start it

    def run_check():  # start a check
        check_btn.setEnabled(False)  # one at a time
        summary.setText("Checking engines (the first start of WSL can take a minute)...")  # tell the user
        start(lambda wk: ec.self_check(), show_report)  # run in the background

    def refresh_wsl():  # show the WSL state and the right button
        state, detail = ec.wsl_state()  # current state
        wsl_label.setText({"ready": "Ready. ROS 2, Gazebo and OpenFOAM run inside the AxiomStudio WSL distro.",  # text per state
                           "no-distro": "WSL 2 is on. Click 'Set up Linux engines' to unpack them (about 10 minutes, no internet needed).",  # needs import
                           "no-wsl": "WSL is off. Click 'Turn on WSL', accept the admin prompt, restart Windows, then open this window again.",  # needs enabling
                           "not-windows": "Not Windows: the Linux engines are used directly."}[state] + f"\n({detail})")  # other OS
        enable_btn.setEnabled(state == "no-wsl")  # only when needed
        import_btn.setEnabled(state == "no-distro")  # only when needed

    def do_enable():  # turn WSL on
        code = ec.enable_wsl()  # admin prompt
        QMessageBox.information(w, "Restart needed", "If you accepted the prompt, restart Windows, then open Axiom Engine Setup again from the Start menu." if code == 0 else "WSL was not turned on.")  # next step
        refresh_wsl()  # update

    def do_import():  # import the distro
        import_btn.setEnabled(False)  # one at a time
        start(lambda wk: ec.import_distro(wk.progress.emit, wk.log.emit), lambda ok: run_check())  # import, then re-check

    check_btn.clicked.connect(run_check)  # wire buttons
    enable_btn.clicked.connect(do_enable)  # wire
    import_btn.clicked.connect(do_import)  # wire
    w.show()  # show the window
    run_check()  # check straight away
    return app.exec()  # run until closed


def main() -> int:  # entry point
    code = cli(sys.argv[1:])  # command-line modes first
    return window("--auto-wsl" in sys.argv) if code is None else code  # otherwise the window


if __name__ == "__main__":  # run directly
    sys.exit(main())  # exit with the result
