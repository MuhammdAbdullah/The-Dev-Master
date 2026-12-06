"""Configurations: named variants of one part. A configuration overrides top-level numeric parameters of features (depth, diameter, ...) and/or suppresses features; the base feature list is never changed. Saved in cad/configurations.json."""  # module purpose

from __future__ import annotations  # modern hints

import copy  # independent feature copies
import json  # saved file
from dataclasses import dataclass, field  # records
from pathlib import Path  # paths

from .features import Feature  # feature record

BASE = "Default"  # the unmodified part
LIMITS = "A configuration changes top-level number parameters of features (depth, diameter, count, ...) and suppress states. Values inside a feature's frozen sketch (sketch dimensions) are not overridable. A variant that no longer builds is reported and the previous shape is kept."  # honest limits


def step_file(name: str) -> str:  # project file holding the exported STEP of one configuration (used by drawings): cad/part_<name>.step
    import hashlib  # short digest keeps names that differ only in punctuation apart
    import re  # file-safe name
    return f"cad/part_{re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_') or 'cfg'}_{hashlib.md5(name.encode()).hexdigest()[:6]}.step"  # path inside the project


@dataclass  # plain record
class Configuration:  # one variant
    name: str  # shown in the list
    params: dict[str, dict[str, float]] = field(default_factory=dict)  # feature name -> parameter -> value
    suppressed: dict[str, bool] = field(default_factory=dict)  # feature name -> suppressed in this variant
    variables: dict[str, str] = field(default_factory=dict)  # global variable name -> number or expression in this variant (see equations.py and design_tables.py)

    def to_dict(self) -> dict:  # for saving
        d = {"name": self.name, "params": self.params, "suppressed": self.suppressed}  # plain data
        if self.variables:  # only when used
            d["variables"] = self.variables  # keep
        return d  # record


@dataclass  # plain record
class ConfigSet:  # all variants of the part and which one is active
    configs: list[Configuration] = field(default_factory=list)  # variants besides the base part
    active: str = BASE  # active configuration name

    def names(self) -> list[str]:  # all names, base first
        return [BASE] + [c.name for c in self.configs]  # list

    def find(self, name: str) -> Configuration | None:  # a variant by name (None for the base part)
        return next((c for c in self.configs if c.name == name), None)  # match


def overridable(ft: Feature) -> dict[str, float]:  # top-level plain numbers of one feature
    return {k: float(v) for k, v in ft.p.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}  # numbers only


def apply(features: list[Feature], config: Configuration | None) -> list[Feature]:  # the feature list as this variant sees it (copies; the base is untouched)
    if config is None:  # base part
        return features  # as is
    out = []  # result
    for ft in features:  # each feature
        new = Feature(ft.kind, ft.name, copy.deepcopy(ft.p), ft.suppressed)  # copy
        for key, value in config.params.get(ft.name, {}).items():  # overrides for it
            if key in new.p and isinstance(new.p[key], (int, float)):  # only existing numbers
                new.p[key] = type(new.p[key])(value) if isinstance(new.p[key], int) and float(value).is_integer() else float(value)  # keep ints as ints
        if ft.name in config.suppressed:  # suppress state overridden
            new.suppressed = bool(config.suppressed[ft.name])  # set
        out.append(new)  # keep
    return out  # variant


def save(path: Path, cs: ConfigSet) -> None:  # write cad/configurations.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps({"active": cs.active, "configs": [c.to_dict() for c in cs.configs]}, indent=2), encoding="utf-8")  # save


def load(path: Path) -> ConfigSet:  # read it; a missing or damaged file means no variants
    try:  # read
        data = json.loads(path.read_text(encoding="utf-8"))  # parse
        configs = [Configuration(str(d["name"]), {str(f): {str(k): float(v) for k, v in p.items()} for f, p in d.get("params", {}).items()},
                                 {str(f): bool(v) for f, v in d.get("suppressed", {}).items()}, {str(k): str(v) for k, v in d.get("variables", {}).items()}) for d in data.get("configs", [])]  # records
        cs = ConfigSet(configs, str(data.get("active", BASE)))  # set
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # missing or broken
        return ConfigSet()  # none
    if cs.active not in cs.names():  # stale name
        cs.active = BASE  # fall back
    return cs  # loaded
