"""Engine self-check and WSL setup helpers for the Axiom Studio installer (no Qt here, so tests and the CLI can use it)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import hashlib  # sha256 of the Linux root file system
import json  # manifest and report files
import os  # environment variables
import re  # expected-output patterns
import shutil  # folder removal
import subprocess  # run engines and wsl.exe
import sys  # platform and frozen-app checks
import time  # progress polling and timestamps
from dataclasses import asdict, dataclass, field  # plain records
from pathlib import Path  # file paths
from typing import Callable  # progress callback type

DISTRO = "AxiomStudio"  # name of the managed WSL 2 distro
ROOTFS_NAME = "axiom-wsl.tar.gz"  # Linux root file system file inside engines\wsl\rootfs
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # hide console windows on Windows (0 elsewhere)


@dataclass  # one check result
class CheckResult:  # what one engine check found
    engine: str  # engine id from the manifest (kicad, freecad, wsl, ...)
    name: str  # check name shown to the user
    status: str  # "ok", "failed" or "missing"
    detail: str = ""  # version line or error text
    path: str = ""  # program that was run
    required: bool = False  # True if Axiom needs it for a core workspace


@dataclass  # whole report
class Report:  # everything the self-check found
    created: str  # time of the check
    engines_dir: str  # folder that was checked
    wsl: str  # WSL state ("ready", "no-distro", "no-wsl", "not-windows")
    results: list[CheckResult] = field(default_factory=list)  # one row per check

    def summary(self) -> str:  # one line for logs and the window title
        ok = sum(r.status == "ok" for r in self.results)  # working checks
        return f"{ok} of {len(self.results)} engine checks work"  # plain words

    def required_ok(self) -> bool:  # True when every required engine works
        return all(r.status == "ok" for r in self.results if r.required)  # only required rows count


def app_dir() -> Path:  # folder of the installed app (or the packaging folder when run from source)
    if getattr(sys, "frozen", False):  # PyInstaller build
        return Path(sys.executable).resolve().parent  # next to "Axiom Engine Setup.exe"
    return Path(__file__).resolve().parent.parent  # axiom-studio folder when run from source


def engines_dir() -> Path:  # where the bundled engines are
    override = os.environ.get("AXIOM_ENGINES_DIR")  # same override the app uses
    return Path(override) if override else app_dir() / "engines"  # override or the installed folder


def data_dir() -> Path:  # per-user folder for the WSL disk and the check report
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")  # Windows or Linux
    return Path(base) / "Axiom Studio"  # %LOCALAPPDATA%\Axiom Studio


def load_manifest(folder: Path | None = None) -> dict:  # read engines.json (bundled copy first, then the source copy)
    for candidate in ((folder or engines_dir()) / "engines.json", Path(__file__).resolve().parent / "engines.json"):  # bundled, then source
        if candidate.is_file():  # found
            return json.loads(candidate.read_text(encoding="utf-8"))  # parse it
    raise FileNotFoundError("engines.json not found")  # nothing to check against


def run_and_match(cmd: list[str], expect: str, timeout: float = 60) -> tuple[str, str]:  # run a program and look for the expected text
    try:  # the program may be missing or hang
        proc = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, creationflags=NO_WINDOW)  # run it with no input, capture both streams
    except FileNotFoundError:  # program not there
        return "missing", "program not found"  # report
    except subprocess.TimeoutExpired:  # hung
        return "failed", f"no answer within {timeout:.0f} s"  # report
    except OSError as exc:  # cannot start (bad DLL, wrong architecture)
        return "failed", f"cannot start: {exc}"  # report
    out = decode(proc.stdout) + "\n" + decode(proc.stderr)  # both streams as text
    if expect and re.search(expect, out):  # expected text seen (exit code ignored: some tools exit 1 after printing help)
        line = next((ln.strip() for ln in out.splitlines() if re.search(expect, ln)), "")  # the matching line
        return "ok", line[:200]  # short detail
    tail = " | ".join(ln.strip() for ln in out.strip().splitlines()[-3:])  # last lines of output
    return "failed", f"exit {proc.returncode}: {tail[:300] or 'no output'}"  # report why


def decode(raw: bytes) -> str:  # text from a program's output (wsl.exe writes UTF-16)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(raw) > 3 and raw[1:2] == b"\x00"):  # UTF-16 (BOM or zero high bytes)
        return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")  # decode as UTF-16
    return raw.decode("utf-8", errors="replace")  # normal programs


def check_native(manifest: dict, folder: Path) -> list[CheckResult]:  # check every Windows engine in the bundle
    results = []  # rows
    for eng in manifest["engines"]:  # each engine
        for chk in eng.get("checks", []):  # each check of it
            exe = folder / eng["id"] / Path(chk["exe"])  # full program path
            row = CheckResult(eng["id"], chk["name"], "missing", "", str(exe), bool(eng.get("required")))  # start as missing
            if exe.exists() and chk.get("args") is None:  # a file that only has to be present (a DLL)
                row.status, row.detail = "ok", "present"  # good
            elif exe.exists():  # a program to run
                row.status, row.detail = run_and_match([str(exe), *chk["args"]], chk.get("expect", ""))  # run it
            else:  # not bundled
                row.detail = "not in this build"  # say so
            results.append(row)  # keep it
    return results  # all rows


def wsl_exe() -> str | None:  # path of wsl.exe, if Windows has it
    if sys.platform != "win32":  # not Windows
        return None  # no WSL
    path = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe"  # usual place
    return str(path) if path.exists() else shutil.which("wsl")  # there, or on PATH


def wsl_state() -> tuple[str, str]:  # ("ready" | "no-distro" | "no-wsl" | "not-windows", detail)
    exe = wsl_exe()  # wsl.exe
    if sys.platform != "win32":  # Linux CI or source runs
        return "not-windows", "WSL is only used on Windows"  # nothing to do
    if not exe:  # no wsl.exe at all
        return "no-wsl", "WSL is not installed"  # needs enabling
    try:  # list distros
        proc = subprocess.run([exe, "--list", "--quiet"], capture_output=True, timeout=60, creationflags=NO_WINDOW)  # names only
    except (OSError, subprocess.TimeoutExpired) as exc:  # wsl.exe broken
        return "no-wsl", f"wsl.exe did not answer: {exc}"  # report
    text = decode(proc.stdout) + decode(proc.stderr)  # its answer
    if proc.returncode != 0 and "no installed distributions" not in text.lower():  # WSL feature off (wsl.exe stub prints install help)
        return "no-wsl", text.strip()[:300] or "WSL is not enabled"  # report
    names = [ln.strip().strip("\x00") for ln in decode(proc.stdout).splitlines() if ln.strip()]  # installed distros
    if DISTRO in names:  # ours is there
        return "ready", f"{DISTRO} is installed"  # good
    return "no-distro", "WSL works; the Axiom Linux engines are not set up yet"  # needs import


def check_wsl(manifest: dict) -> list[CheckResult]:  # check the Linux engines inside the distro
    wsl = manifest.get("wsl", {})  # WSL section
    state, detail = wsl_state()  # is it there?
    results = []  # rows
    for chk in wsl.get("checks", []):  # each check
        row = CheckResult("wsl", chk["name"], "missing", detail, f"wsl:{chk['tool']}", False)  # start as missing
        if state == "ready":  # distro present: run the tool through the launcher
            row.status, row.detail = run_and_match([wsl_exe(), "-d", DISTRO, "--exec", "/opt/axiom/run", chk["tool"], *chk["args"]], chk.get("expect", ""), timeout=180)  # first start of WSL can be slow
        results.append(row)  # keep it
    return results  # all rows


def self_check(folder: Path | None = None, include_wsl: bool = True) -> Report:  # run every check
    folder = folder or engines_dir()  # engines folder
    manifest = load_manifest(folder)  # what should be there
    report = Report(time.strftime("%Y-%m-%d %H:%M:%S"), str(folder), wsl_state()[0])  # header
    report.results = check_native(manifest, folder)  # Windows engines
    if include_wsl:  # Linux engines too
        report.results += check_wsl(manifest)  # add them
    return report  # done


def write_report(report: Report, path: Path) -> None:  # save as JSON plus a readable text file next to it
    path.parent.mkdir(parents=True, exist_ok=True)  # make the folder
    path.write_text(json.dumps(asdict(report), indent=2), encoding="utf-8")  # JSON for the app
    lines = [f"Axiom Studio engine check, {report.created}", f"Engines folder: {report.engines_dir}", f"WSL: {report.wsl}", report.summary(), ""]  # header
    lines += [f"{r.status.upper():8}{r.name:32}{r.detail}" for r in report.results]  # one line per check
    path.with_suffix(".txt").write_text("\n".join(lines) + "\n", encoding="utf-8")  # text for people


def default_report_path() -> Path:  # where the app and the setup window keep the last check
    return data_dir() / "engine-check.json"  # %LOCALAPPDATA%\Axiom Studio\engine-check.json


def rootfs_paths(folder: Path | None = None) -> tuple[Path, dict]:  # the bundled Linux root file system and its info
    root = (folder or engines_dir()) / "wsl" / "rootfs"  # engines\wsl\rootfs
    info_file = root / "rootfs-info.json"  # size and checksum written by the build
    info = json.loads(info_file.read_text(encoding="utf-8")) if info_file.exists() else {}  # read it if there
    return root / ROOTFS_NAME, info  # file and info


def sha256_file(path: Path, progress: Callable[[float, str], None] | None = None) -> str:  # checksum with progress
    total = path.stat().st_size or 1  # bytes to read
    digest = hashlib.sha256()  # hasher
    done = 0  # bytes read so far
    with path.open("rb") as fh:  # read in chunks
        while chunk := fh.read(8 << 20):  # 8 MB at a time
            digest.update(chunk)  # add it
            done += len(chunk)  # count it
            if progress:  # caller wants progress
                progress(done / total, "Checking the Linux engines file")  # fraction
    return digest.hexdigest()  # hex string


def import_distro(progress: Callable[[float, str], None], log: Callable[[str], None], folder: Path | None = None) -> bool:  # import the bundled distro
    exe = wsl_exe()  # wsl.exe
    tar, info = rootfs_paths(folder)  # file to import
    if not exe:  # no WSL
        log("WSL is not installed. Turn it on first.")  # say so
        return False  # cannot continue
    if not tar.exists():  # file missing from this build
        log(f"Linux engines file not found: {tar}")  # say so
        return False  # cannot continue
    if info.get("sha256"):  # checksum known: verify before import
        got = sha256_file(tar, lambda f, m: progress(0.15 * f, m))  # first 15 % of the bar
        if got != info["sha256"]:  # damaged file
            log(f"Checksum mismatch: expected {info['sha256']}, got {got}. Reinstall Axiom Studio.")  # say so
            return False  # stop
        log("Checksum OK")  # good
    dest = data_dir() / "wsl"  # where the WSL disk goes
    dest.mkdir(parents=True, exist_ok=True)  # make it
    expected = max(int(info.get("uncompressed_bytes", 0)), 1)  # final disk size estimate for the progress bar
    log(f"Importing {DISTRO} into {dest} (about {expected / 1e9:.1f} GB, this takes several minutes)")  # tell the user
    proc = subprocess.Popen([exe, "--import", DISTRO, str(dest), str(tar), "--version", "2"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)  # start the import
    vhdx = dest / "ext4.vhdx"  # disk file WSL writes
    while proc.poll() is None:  # still importing
        size = vhdx.stat().st_size if vhdx.exists() else 0  # bytes written so far
        progress(0.15 + 0.8 * min(size / (expected * 1.1), 1.0), f"Importing Linux engines: {size / 1e9:.1f} GB written")  # 15 % to 95 %
        time.sleep(1)  # poll once a second
    out = decode(proc.stdout.read() if proc.stdout else b"")  # what wsl.exe said
    if out.strip():  # anything
        log(out.strip())  # show it
    if proc.returncode != 0:  # import failed
        log("Import failed. WSL 2 needs virtualization turned on in the PC's firmware (BIOS/UEFI) and Windows 10 22H2 or Windows 11.")  # most common cause
        return False  # stop
    progress(1.0, "Linux engines ready")  # done
    return True  # success


def remove_distro() -> str:  # unregister the distro and delete its disk (used by the uninstaller)
    exe = wsl_exe()  # wsl.exe
    if exe:  # WSL present
        subprocess.run([exe, "--unregister", DISTRO], capture_output=True, timeout=300, creationflags=NO_WINDOW)  # removes the distro and its ext4.vhdx
    shutil.rmtree(data_dir() / "wsl", ignore_errors=True)  # remove the folder too
    return f"{DISTRO} removed"  # message


def enable_wsl() -> int:  # ask Windows to turn WSL on (shows the admin prompt; a restart is usually needed afterwards)
    cmd = ["powershell", "-NoProfile", "-Command", "Start-Process -Verb RunAs -Wait wsl.exe -ArgumentList '--install','--no-distribution'"]  # elevated wsl --install
    return subprocess.run(cmd, creationflags=NO_WINDOW).returncode  # 0 when the admin prompt was accepted


def purge_user_data() -> list[str]:  # remove settings, the saved API key, the scratch project and engine data (project folders elsewhere are kept)
    removed = []  # what was removed
    for base in (os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")):  # roaming settings, local engine data
        if base and (Path(base) / "Axiom Studio").exists():  # our folder exists
            shutil.rmtree(Path(base) / "Axiom Studio", ignore_errors=True)  # remove it
            removed.append(str(Path(base) / "Axiom Studio"))  # note it
    if sys.platform == "win32":  # saved API keys live in Credential Manager
        listing = subprocess.run(["cmdkey", "/list"], capture_output=True, text=True, creationflags=NO_WINDOW).stdout  # all saved credentials
        for target in re.findall(r"target=(.*Axiom Studio.*)", listing):  # ours (keyring service "Axiom Studio")
            subprocess.run(["cmdkey", f"/delete:{target.strip()}"], capture_output=True, creationflags=NO_WINDOW)  # delete it
            removed.append(f"credential {target.strip()}")  # note it
    return removed  # list for the log
