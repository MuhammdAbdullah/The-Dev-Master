"""Part, assembly and drawing templates for the Mechanical CAD workspace (no Qt needed).

A template carries the unit system, material, default sheet format and custom properties that a new
document starts with. Built-in templates ship with the program; your own are saved in the project under
cad/templates/ ("Save as template" in the Tools tab).
"""  # module purpose

from __future__ import annotations  # modern hints

import json  # files
import re  # file names
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # paths

FOLDER = "cad/templates"  # user templates inside the project
KINDS = ("part", "assembly", "drawing")  # what a template is for
LIMITS = "A template sets units, material, sheet format and properties. It does not carry features, sketches or title block artwork."  # honest limits


@dataclass  # plain record
class Template:  # one template
    name: str  # shown in the New dialog
    kind: str  # part, assembly or drawing
    units: str = "MMGS"  # MMGS, IPS or CGS
    material: str = "Steel"  # a name from cad.DENSITIES
    sheet_format: str = "A3"  # drawing sheet: A3 (ISO) or ANSI A to D
    projection: str = ""  # first or third; empty = the sheet format's default
    properties: dict[str, str] = field(default_factory=dict)  # custom properties of the part (Part number, Vendor, ...)
    description: str = ""  # one sentence
    builtin: bool = False  # shipped with the program

    def to_dict(self) -> dict:  # for saving
        d = asdict(self)  # plain data
        d.pop("builtin", None)  # not stored
        return d  # data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "Template":  # from saved data
        kind = d.get("kind", "part")  # kind
        return cls(str(d["name"]), kind if kind in KINDS else "part", d.get("units", "MMGS"), d.get("material", "Steel"), d.get("sheet_format", "A3"), d.get("projection", ""), {str(k): str(v) for k, v in d.get("properties", {}).items()}, d.get("description", ""))  # rebuild


BUILTIN: list[Template] = [  # shipped templates
    Template("Part - metric, steel", "part", "MMGS", "Steel", "A3", "first", {"Description": "", "Part number": ""}, "Millimetre, gram, second; steel; ISO A3 sheet.", True),  # metric part
    Template("Part - metric, aluminium", "part", "MMGS", "Aluminium 6061", "A3", "first", {"Description": "", "Part number": ""}, "Millimetre, gram, second; aluminium 6061; ISO A3 sheet.", True),  # aluminium part
    Template("Part - inch, aluminium", "part", "IPS", "Aluminium 6061", "ANSI A", "third", {"Description": "", "Part number": ""}, "Inch, pound, second; aluminium 6061; ANSI A sheet.", True),  # inch part
    Template("Part - 3D print (PLA)", "part", "MMGS", "PLA", "A3", "first", {"Description": ""}, "Millimetre; PLA; ISO A3 sheet.", True),  # printed part
    Template("Assembly - metric", "assembly", "MMGS", "Steel", "A3", "first", {}, "Empty assembly in millimetres.", True),  # assembly
    Template("Assembly - inch", "assembly", "IPS", "Steel", "ANSI B", "third", {}, "Empty assembly in inches.", True),  # inch assembly
    Template("Drawing - ISO A3", "drawing", "MMGS", "Steel", "A3", "first", {"Part number": "", "Description": ""}, "ISO A3 sheet, first-angle projection.", True),  # ISO drawing
    Template("Drawing - ANSI A", "drawing", "IPS", "Steel", "ANSI A", "third", {"Part number": "", "Description": ""}, "ANSI A sheet, third-angle projection.", True),  # ANSI drawing
]  # end of built-in templates


def _file(project_dir: Path, name: str) -> Path:  # user template file
    stem = re.sub(r"[^A-Za-z0-9_\- ]+", "", name).strip().replace(" ", "_")  # safe name
    if not stem:  # nothing left
        raise ValueError("Give the template a name (letters, digits, space, dash, underscore).")  # explain
    return project_dir / FOLDER / f"{stem}.json"  # path


def list_templates(project_dir: Path, kind: str | None = None) -> list[Template]:  # built-in first, then the project's own
    out = list(BUILTIN)  # shipped
    folder = project_dir / FOLDER  # user folder
    for f in sorted(folder.glob("*.json")) if folder.exists() else []:  # each file
        try:  # tolerate a bad file
            out.append(Template.from_dict(json.loads(f.read_text(encoding="utf-8"))))  # one
        except (OSError, ValueError, KeyError):  # unreadable
            continue  # skip
    return [t for t in out if kind in (None, t.kind)]  # filter


def find(project_dir: Path, name: str) -> Template | None:  # by name
    return next((t for t in list_templates(project_dir) if t.name == name), None)  # lookup


def save_template(project_dir: Path, t: Template) -> Path:  # write one user template
    if any(b.name == t.name for b in BUILTIN):  # built-in names are taken
        raise ValueError(f"'{t.name}' is a built-in template name; choose another.")  # explain
    path = _file(project_dir, t.name)  # file
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps(t.to_dict(), indent=2), encoding="utf-8")  # save
    return path  # where
