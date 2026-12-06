"""Tests for the installer packaging: engine manifest, self-check, notices and the WSL launcher (run: pytest packaging/tests)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # manifest and reports
import os  # file modes and environment
import shutil  # bash lookup
import subprocess  # run the WSL launcher script
import sys  # interpreter path and platform
from pathlib import Path  # file paths

import pytest  # test framework

PKG = Path(__file__).resolve().parents[1]  # packaging folder
sys.path.insert(0, str(PKG))  # import engine_check, axiom_setup and make_notices from it
import engine_check as ec  # noqa: E402  module under test
import make_notices  # noqa: E402  module under test
import axiom_setup  # noqa: E402  module under test

MANIFEST = json.loads((PKG / "engines.json").read_text(encoding="utf-8"))  # the real manifest


def test_manifest_fields_complete():  # every engine says what it is, where it comes from and how it is checked
    ids = [e["id"] for e in MANIFEST["engines"]]  # engine ids
    assert len(ids) == len(set(ids))  # no duplicates
    for e in MANIFEST["engines"]:  # each engine
        for key in ("title", "version", "licence", "homepage", "source", "used_by", "download", "unpack", "copies", "checks"):  # required fields
            assert e.get(key) not in (None, ""), f"{e['id']} lacks {key}"  # present and not empty
        assert e["download"]["kind"] in ("github", "url", "choco")  # known download kinds
        assert e["unpack"] in ("7z", "zip", "nsis", "none")  # known unpack methods
        if e["sha256"]:  # pinned checksum
            assert len(e["sha256"]) == 64 and int(e["sha256"], 16) >= 0  # a sha256 in hex
        if e["download"]["kind"] == "url":  # plain URLs have no GitHub digest
            assert e["sha256"] or not e["required"], f"required engine {e['id']} has no pinned checksum"  # required ones must be pinned


def test_required_engines_cover_the_coordinator_list():  # KiCad and FreeCAD are bundled and required; CalculiX and Gmsh come with FreeCAD
    by_id = {e["id"]: e for e in MANIFEST["engines"]}  # lookup
    assert by_id["kicad"]["required"] and by_id["freecad"]["required"]  # the two big ones
    names = {c["exe"] for c in by_id["freecad"]["checks"]}  # FreeCAD programs checked
    assert {"bin/ccx.exe", "bin/gmsh.exe", "bin/FreeCADCmd.exe"} <= names  # solvers inside FreeCAD's folder
    assert "hopsan" in by_id and "sigrok" in by_id  # optional engines listed


def test_bundled_programs_match_app_discovery():  # the app finds engines\<id>\bin\<name>.exe; the bundle must use those names
    from axiom.engines.discovery import ENGINES  # app's engine table
    names = {n.lower() for _, exes, _ in ENGINES.values() for n in exes}  # every program name the app looks for
    bundled = {Path(c["exe"]).stem.lower() for e in MANIFEST["engines"] for c in e["checks"] if c["exe"].endswith(".exe")}  # programs we ship
    bundled |= {t.lower() for t in MANIFEST["wsl"]["tools"]}  # WSL wrappers
    for needed in ("kicad-cli", "freecadcmd", "ccx", "gmsh", "ngspice_con", "arm-none-eabi-gcc", "arm-none-eabi-gdb", "openocd", "qemu-system-arm", "hopsancli", "ros2", "simplefoam", "blockmesh", "toposet", "createpatch", "check_urdf", "elmersolver", "su2_cfd", "fasthenry", "openems"):  # what the workspaces call
        assert needed in names, f"app does not look for {needed}"  # the app knows the name
        assert needed in bundled, f"installer does not ship {needed}"  # and we ship it


def make_tool(folder: Path, rel: str, output: str, code: int = 0) -> Path:  # fake engine program (a shell script named like the .exe)
    path = folder / rel  # where it goes
    path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
    path.write_text(f"#!/bin/sh\necho '{output}'\nexit {code}\n")  # print and exit
    path.chmod(0o755)  # executable
    return path  # file


@pytest.mark.skipif(sys.platform == "win32", reason="fake engines are shell scripts")  # Linux and macOS only
def test_self_check_reports_ok_failed_and_missing(tmp_path):  # the three states the window shows
    manifest = {"engines": [  # tiny manifest
        {"id": "good", "required": True, "checks": [{"name": "good", "exe": "bin/good.exe", "args": ["-v"], "expect": "Good 1\\.2"}]},  # works
        {"id": "bad", "required": False, "checks": [{"name": "bad", "exe": "bin/bad.exe", "args": [], "expect": "never"}]},  # prints the wrong thing
        {"id": "gone", "required": False, "checks": [{"name": "gone", "exe": "bin/gone.exe", "args": [], "expect": "x"}]},  # not bundled
        {"id": "dll", "required": True, "checks": [{"name": "dll", "exe": "bin/lib.dll", "args": None, "expect": ""}]},  # file only
    ], "wsl": {"checks": []}}  # no WSL checks
    (tmp_path / "engines.json").write_text(json.dumps(manifest))  # bundled manifest copy
    make_tool(tmp_path / "good", "bin/good.exe", "Good 1.2.3")  # working engine
    make_tool(tmp_path / "bad", "bin/bad.exe", "crash: missing DLL", 3)  # broken engine
    (tmp_path / "dll" / "bin").mkdir(parents=True)  # library folder
    (tmp_path / "dll" / "bin" / "lib.dll").write_bytes(b"MZ")  # library file
    report = ec.self_check(tmp_path, include_wsl=True)  # run it
    status = {r.name: r.status for r in report.results}  # name -> status
    assert status == {"good": "ok", "bad": "failed", "gone": "missing", "dll": "ok"}  # every state
    assert report.required_ok()  # required ones work
    assert "exit 3" in next(r.detail for r in report.results if r.name == "bad")  # failure says why
    out = tmp_path / "report" / "check.json"  # report path
    ec.write_report(report, out)  # save it
    assert json.loads(out.read_text())["results"][0]["status"] == "ok"  # JSON for the app
    assert "OK      good" in out.with_suffix(".txt").read_text()  # text for people


@pytest.mark.skipif(sys.platform == "win32", reason="fake engines are shell scripts")  # Linux and macOS only
def test_cli_self_check_exit_code(tmp_path, monkeypatch):  # the installer and CI read the exit code
    manifest = {"engines": [{"id": "need", "required": True, "checks": [{"name": "need", "exe": "bin/need.exe", "args": [], "expect": "ok"}]}], "wsl": {"checks": []}}  # one required engine
    (tmp_path / "engines.json").write_text(json.dumps(manifest))  # manifest
    monkeypatch.setenv("AXIOM_ENGINES_DIR", str(tmp_path))  # point the check at it
    report = tmp_path / "r.json"  # report file
    assert axiom_setup.cli(["--self-check", str(report), "--no-wsl"]) == 1  # missing required engine fails
    make_tool(tmp_path / "need", "bin/need.exe", "ok")  # now bundle it
    assert axiom_setup.cli(["--self-check", str(report), "--no-wsl"]) == 0  # passes
    assert axiom_setup.cli([]) is None  # no flags opens the window


def test_wsl_helpers_off_windows():  # on Linux the WSL steps say so instead of failing
    assert ec.wsl_state()[0] == ("not-windows" if sys.platform != "win32" else ec.wsl_state()[0])  # state name
    if sys.platform != "win32":  # Linux CI
        assert axiom_setup.cli(["--install-wsl", "--quiet"]) == 0  # silent install never fails because of WSL
        assert axiom_setup.cli(["--install-wsl"]) == 2  # interactive call reports "skipped"


def test_decode_handles_wsl_utf16():  # wsl.exe --list writes UTF-16
    assert ec.decode("AxiomStudio\r\n".encode("utf-16-le")).strip() == "AxiomStudio"  # UTF-16 without BOM
    assert ec.decode(b"plain text") == "plain text"  # normal programs


def test_notices_include_engines_licences_and_wsl(tmp_path):  # THIRD_PARTY_NOTICES lists every engine with licence text
    (tmp_path / "kicad" / "share").mkdir(parents=True)  # fake KiCad folder
    (tmp_path / "kicad" / "share" / "LICENSE.GPL").write_text("GNU GENERAL PUBLIC LICENSE v3 text")  # its licence
    (tmp_path / "freecad").mkdir()  # fake FreeCAD folder
    (tmp_path / "freecad" / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE v3 text")  # same text (printed once)
    (tmp_path / "wsl").mkdir()  # WSL folder
    (tmp_path / "wsl" / "WSL_PACKAGES.txt").write_text("ros-jazzy-rclpy\t1.0\thttps://ros.org\n")  # package list
    recs = [{"id": i, "title": i.upper(), "version": "1", "licence": "GPL-3.0", "homepage": "h", "source": "s", "used_by": "u", "url": "u", "sha256": "0" * 64, "pinned": i == "kicad", "status": "bundled"} for i in ("kicad", "freecad")]  # two engines
    (tmp_path / "BUNDLED.json").write_text("\ufeff" + json.dumps(recs), encoding="utf-8")  # PowerShell writes a BOM
    out = tmp_path / "THIRD_PARTY_NOTICES.txt"  # output
    assert make_notices.main(["x", str(tmp_path), str(out)]) == 0  # build it
    text = out.read_text(encoding="utf-8")  # read it
    assert "KICAD" in text and "FREECAD" in text  # both engines
    assert text.count("GNU GENERAL PUBLIC LICENSE v3 text") == 1  # identical texts de-duplicated
    assert "same text as kicad" in text.replace("\\", "/")  # second one points to the first
    assert "UNPINNED" in text  # unpinned download is flagged
    assert "ros-jazzy-rclpy" in text and "/usr/share/doc/<package>/copyright" in text  # WSL packages
    assert "Python packages frozen" in text and "pytest" in text.lower()  # Python packages


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs Linux bash (on Windows, bash.exe is the WSL launcher, which has no distro on the build runner)")  # the launcher is a bash script that runs inside Linux
def test_wsl_launcher_converts_windows_paths(tmp_path):  # /opt/axiom/run turns C:\x and key:=C:\x into /mnt/c/x
    fake = tmp_path / "bin"  # fake wslpath folder
    fake.mkdir()  # make it
    (fake / "wslpath").write_text('#!/bin/bash\np="$2"; d=$(echo "${p:0:1}" | tr A-Z a-z); r="${p:2}"; echo "/mnt/$d${r//\\\\//}"\n')  # minimal wslpath -u
    (fake / "wslpath").chmod(0o755)  # executable
    env = dict(os.environ, PATH=f"{fake}:{os.environ['PATH']}")  # fake first on PATH
    out = subprocess.run(["bash", str(PKG / "wsl" / "axiom-run"), "printf", "[%s]", r"C:\Users\me\case", "model:=D:/r/a.urdf", "-case", "a b"], capture_output=True, text=True, env=env)  # run it
    assert out.stdout == "[/mnt/c/Users/me/case][model:=/mnt/d/r/a.urdf][-case][a b]"  # converted, others unchanged


def test_installer_script_has_silent_uninstall_and_spanning():  # the Inno script keeps the promised behaviour
    iss = (PKG / "installer.iss").read_text(encoding="utf-8")  # script text
    assert "DiskSpanning=yes" in iss  # GitHub's 2 GB file limit
    assert "--remove-wsl" in iss and "--purge-user-data" in iss and "/PURGE" in iss  # full uninstall
    assert "[UninstallDelete]" in iss  # leftovers removed
    assert "nocompression" in iss  # rootfs stored as is
    assert "--self-check" in iss  # first-run check


def test_setup_window_opens_offscreen(qtbot, monkeypatch, tmp_path):  # the window builds and fills its table without a screen
    pytest.importorskip("PySide6")  # Qt needed
    monkeypatch.setenv("AXIOM_ENGINES_DIR", str(tmp_path))  # empty engines folder
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))  # report goes here
    (tmp_path / "engines.json").write_text(json.dumps({"engines": [{"id": "x", "required": True, "checks": [{"name": "x", "exe": "bin/x.exe", "args": [], "expect": "x"}]}], "wsl": {"checks": []}}))  # one engine
    from PySide6.QtWidgets import QApplication  # Qt application
    monkeypatch.setattr(QApplication, "exec", lambda self: 0)  # do not block in the event loop
    assert axiom_setup.window() == 0  # builds and returns
    qtbot.waitUntil(lambda: (tmp_path / "local" / "Axiom Studio" / "engine-check.json").exists(), timeout=10000)  # background check wrote its report
    qtbot.waitUntil(lambda: all(th.isFinished() for th, _ in axiom_setup.window.threads), timeout=10000)  # let the worker thread end (a running QThread at exit aborts the process on Windows)
    for th, _ in axiom_setup.window.threads:  # each thread
        th.wait(5000)  # fully stopped
