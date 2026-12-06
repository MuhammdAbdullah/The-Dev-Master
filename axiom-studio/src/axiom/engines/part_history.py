"""Version history of the CAD part: every change of the feature list is saved as a snapshot in the project's history folder (history/part_<time>.json), and two versions can be compared as text."""  # module purpose

from __future__ import annotations  # modern hints

import datetime  # time stamps
import json  # snapshots
from dataclasses import dataclass  # records
from pathlib import Path  # paths

from .features import Feature  # feature record

FOLDER = "history"  # inside the project
PREFIX = "part_"  # file name start
KEEP = 200  # newest snapshots kept
LIMITS = "Versions are snapshots of the feature list taken each time the part is rebuilt after a change (identical lists are not repeated; the newest 200 are kept). Compare is a text diff of features and their numbers; sketch contents are reported as 'changed' only."  # honest limits


@dataclass  # plain record
class Version:  # one saved snapshot
    path: Path  # file
    label: str  # what changed
    saved: str  # ISO time
    features: list[Feature]  # the list at that time

    @property
    def title(self) -> str:  # shown in lists
        return f"{self.saved.replace('T', ' ')}  {self.label}"  # time and label


def _dump(features: list[Feature]) -> list[dict]:  # plain data
    return [f.to_dict() for f in features]  # dicts


def list_versions(folder: Path) -> list[Version]:  # newest first; unreadable files are skipped
    out = []  # result
    for f in sorted(folder.glob(f"{PREFIX}*.json"), reverse=True) if folder.exists() else []:  # names sort by time
        try:  # read
            d = json.loads(f.read_text(encoding="utf-8"))  # parse
            out.append(Version(f, str(d.get("label", "")), str(d.get("saved", "")), [Feature.from_dict(x) for x in d.get("features", [])]))  # record
        except (OSError, ValueError, KeyError, TypeError, AttributeError):  # damaged
            continue  # skip it
    return out  # versions


def snapshot(folder: Path, features: list[Feature], label: str = "", now: datetime.datetime | None = None) -> Path | None:  # save a version unless it equals the newest one; returns the new file
    versions = list_versions(folder)  # existing
    if versions and _dump(versions[0].features) == _dump(features):  # nothing new
        return None  # skip
    now = now or datetime.datetime.now()  # time
    folder.mkdir(parents=True, exist_ok=True)  # make it
    path = folder / f"{PREFIX}{now:%Y%m%d-%H%M%S-%f}.json"  # sortable name
    path.write_text(json.dumps({"label": label, "saved": now.isoformat(timespec="seconds"), "features": _dump(features)}, indent=2), encoding="utf-8")  # write
    for old in sorted(folder.glob(f"{PREFIX}*.json"))[:-KEEP]:  # trim
        old.unlink(missing_ok=True)  # delete
    return path  # new file


def _fmt(v) -> str:  # value for the diff text
    if isinstance(v, float):  # numbers
        return f"{v:g}"  # short
    return str(v)  # other


def diff(old: list[Feature], new: list[Feature]) -> list[str]:  # text lines: added, removed, changed, moved; features are matched by name
    lines: list[str] = []  # result
    o = {f.name: f for f in old}  # old by name
    n = {f.name: f for f in new}  # new by name
    for f in old:  # removed
        if f.name not in n:  # gone
            lines.append(f"- removed {f.name} ({f.kind})")  # line
    for f in new:  # added or changed
        if f.name not in o:  # new
            lines.append(f"+ added {f.name} ({f.kind})")  # line
            continue  # next
        before = o[f.name]  # old version
        if before.kind != f.kind:  # type changed
            lines.append(f"~ {f.name}: kind {before.kind} -> {f.kind}")  # line
        if before.suppressed != f.suppressed:  # suppress state
            lines.append(f"~ {f.name}: {'suppressed' if f.suppressed else 'unsuppressed'}")  # line
        for key in sorted(set(before.p) | set(f.p)):  # every parameter
            a, b = before.p.get(key), f.p.get(key)  # values
            if a == b:  # same
                continue  # skip
            if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):  # sketch and other structures
                lines.append(f"~ {f.name}: {key} changed")  # no deep diff
            elif key not in before.p:  # parameter added
                lines.append(f"~ {f.name}: {key} added = {_fmt(b)}")  # line
            elif key not in f.p:  # parameter removed
                lines.append(f"~ {f.name}: {key} removed (was {_fmt(a)})")  # line
            else:  # value changed
                lines.append(f"~ {f.name}: {key} {_fmt(a)} -> {_fmt(b)}")  # line
    common_old = [f.name for f in old if f.name in n]  # order of shared features
    common_new = [f.name for f in new if f.name in o]  # order of shared features
    if common_old != common_new:  # reordered
        lines.append("~ order of features changed: " + " > ".join(common_new))  # line
    return lines or ["No differences in the feature list."]  # result
