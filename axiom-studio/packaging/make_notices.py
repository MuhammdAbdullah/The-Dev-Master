"""Write THIRD_PARTY_NOTICES.txt for the installer: every bundled engine, every bundled Python package, and the WSL package list.

Usage: python make_notices.py <engines folder> <output file> [<PyInstaller dist folder>]
"""  # module purpose and usage

from __future__ import annotations  # allow modern type hints

import hashlib  # de-duplicate identical licence texts
import json  # BUNDLED.json
import re  # licence file names
import sys  # arguments
from importlib import metadata  # installed Python packages and their licence files
from pathlib import Path  # file paths

LICENCE_NAME = re.compile(r"^(licen[cs]e|copying|notice|copyright|authors)([._-].*)?$", re.IGNORECASE)  # file names that hold licence text
MAX_DEPTH = 4  # how deep to look for licence files inside an engine folder
SOURCE_OFFER = ("Source code: every GPL and LGPL program listed here is unmodified upstream software. Its complete source code is "  # written offer text
                "available from the 'Source' link given for it, at the exact version listed. On request the Axiom Studio maintainer will "  # continued
                "provide a copy of that source for at least three years from the date of this build.")  # continued


def licence_files(folder: Path) -> list[Path]:  # licence-looking files in an engine folder, shallow first
    found = []  # results
    for path in sorted(folder.rglob("*")):  # every file, in a stable order
        rel = path.relative_to(folder)  # path inside the engine
        if path.is_file() and len(rel.parts) <= MAX_DEPTH and LICENCE_NAME.match(path.name) and path.stat().st_size < 2_000_000:  # licence file, not too deep, not huge
            found.append(path)  # keep it
    return found  # list


def read_text(path: Path) -> str:  # file text whatever its encoding
    raw = path.read_bytes()  # bytes
    for enc in ("utf-8", "utf-16", "latin-1"):  # common encodings
        try:  # try this one
            return raw.decode(enc)  # decoded
        except UnicodeDecodeError:  # wrong guess
            continue  # next
    return raw.decode("latin-1", errors="replace")  # never fails


def engine_section(rec: dict, folder: Path, seen: dict[str, str]) -> list[str]:  # notice text for one engine
    out = ["=" * 78, f"{rec['title']}", "=" * 78]  # heading
    out += [f"Version:  {rec['version']}", f"Licence:  {rec['licence']}", f"Homepage: {rec['homepage']}", f"Source:   {rec['source']}"]  # facts
    out += [f"Download: {rec.get('url', '')}", f"SHA-256:  {rec.get('sha256', '')}{'' if rec.get('pinned') else '  (UNPINNED: recorded at build time)'}"]  # provenance
    out += [f"Used by:  {rec['used_by']}", f"Status:   {rec['status']}", ""]  # where it is used
    if folder.exists():  # engine files present
        for lic in licence_files(folder):  # each licence file
            text = read_text(lic)  # its text
            key = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()  # identity of the text
            rel = lic.relative_to(folder.parent)  # path shown to the reader
            if key in seen:  # same text already printed
                out.append(f"--- {rel}: same text as {seen[key]}")  # point to it
                continue  # skip the copy
            seen[key] = str(rel)  # remember
            out += [f"--- {rel}", text.rstrip(), ""]  # the full text
    return out  # lines


def python_section(seen: dict[str, str]) -> list[str]:  # every Python package in the build environment
    out = ["=" * 78, "Python packages frozen into Axiom Studio (PyInstaller)", "=" * 78, ""]  # heading
    for dist in sorted(metadata.distributions(), key=lambda d: (d.metadata["Name"] or "").lower()):  # each installed package
        name = dist.metadata["Name"] or "?"  # package name
        lic = dist.metadata.get("License-Expression") or dist.metadata.get("License") or ""  # licence field
        if not lic or len(lic) > 120:  # empty or a whole licence text in the field
            lic = "; ".join(c.split("::")[-1].strip() for c in dist.metadata.get_all("Classifier") or [] if c.startswith("License ::")) or "see licence file"  # classifiers instead
        out.append(f"{name} {dist.version}: {lic}")  # summary line
        for f in dist.files or []:  # files of the package
            if LICENCE_NAME.match(Path(str(f)).name):  # licence file
                path = Path(dist.locate_file(f))  # where it is
                if path.is_file():  # exists
                    text = read_text(path)  # its text
                    key = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()  # identity
                    if key in seen:  # already printed
                        out.append(f"    {f}: same text as {seen[key]}")  # point to it
                    else:  # new text
                        seen[key] = f"{name} {f}"  # remember
                        out += [f"    --- {f}", text.rstrip(), ""]  # full text
    return out  # lines


def wsl_section(folder: Path) -> list[str]:  # the Ubuntu/ROS packages inside the WSL distro
    pkgs = folder / "wsl" / "WSL_PACKAGES.txt"  # list made in the Docker build
    if not pkgs.exists():  # no WSL engines in this build
        return []  # nothing
    out = ["=" * 78, "Linux engines (WSL 2 distro AxiomStudio): Ubuntu 24.04 and ROS 2 Jazzy packages", "=" * 78]  # heading
    out += ["Each package's licence and copyright text is installed inside the distro at /usr/share/doc/<package>/copyright.",  # where the texts are
            "Sources: http://archive.ubuntu.com/ubuntu (deb-src) and http://packages.ros.org/ros2/ubuntu (deb-src), same versions.",  # where the sources are
            "Package, version, homepage:", ""]  # table heading
    out += read_text(pkgs).splitlines()  # the list
    return out + [""]  # lines


def main(argv: list[str]) -> int:  # entry point
    engines = Path(argv[1])  # engines folder
    target = Path(argv[2])  # output file
    records = json.loads(read_text(engines / "BUNDLED.json").lstrip("﻿"))  # what the bundle script recorded
    records = records if isinstance(records, list) else [records]  # one engine becomes a dict in PowerShell JSON
    seen: dict[str, str] = {}  # printed licence texts
    lines = ["Axiom Studio: third-party notices", "", "Axiom Studio bundles the open-source programs below and runs them as separate processes.",  # intro
             "Each keeps its own licence. Axiom Studio's own code is under the licence in LICENSE-NOTICE.txt.", "", SOURCE_OFFER, ""]  # intro, continued
    lines += ["Summary:"] + [f"  {r['id']:<12} {r['version']:<16} {r['licence']}" for r in records] + [""]  # short table first
    for rec in records:  # each engine
        lines += engine_section(rec, engines / rec["id"], seen)  # its section
    lines += wsl_section(engines)  # the Linux distro
    lines += python_section(seen)  # the frozen Python packages
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")  # write it
    print(f"wrote {target} ({target.stat().st_size / 1e6:.1f} MB, {len(records)} engines)")  # build log
    return 0  # success


if __name__ == "__main__":  # run directly
    sys.exit(main(sys.argv))  # go
