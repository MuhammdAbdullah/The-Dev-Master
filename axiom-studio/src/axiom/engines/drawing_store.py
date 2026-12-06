"""Reading and writing the drawing definition inside cad/drawing.json (key "def"), and turning the older option lists (sections, details, frames, dims, fmt) into a definition."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # file format
from pathlib import Path  # files

from . import drawing_def as dd  # definition


def read_options(path: Path) -> dict:  # options file as a dict (empty when missing or unreadable)
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")) if Path(path).exists() else {}
    except (OSError, ValueError):
        return {}


def write_options(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def migrate(opts: dict) -> dd.DrawingDef:  # a definition equal to what the older option lists drew
    fmt = opts.get("fmt", "A3")
    d = dd.new_definition(fmt, projection=opts.get("projection"), auto_dims=bool(opts.get("dims", True)))
    for s in opts.get("sections", []):
        dd.add_view(d, {"kind": "section", "style": "plain", "axis": s["axis"], "at": float(s["at"])})
    for s in opts.get("details", []):
        dd.add_view(d, {"kind": "detail", "source": s.get("view", "Front"), "u": s["u"], "v": s["v"], "radius": s["radius"], "zoom": s.get("zoom", 4.0)})
    for i, f in enumerate(opts.get("frames", [])):
        frame = {k: v for k, v in f.items() if k not in ("at", "view")}
        note = {"type": "gdt", "frame": frame, "pos": [20.0 + 60 * (i // 4), 40.0 + 12 * (i % 4)], "view": "front"}
        dd.add_note(d, note)
    return d


def get_def(opts: dict) -> dd.DrawingDef | None:  # the stored definition, if any
    return dd.DrawingDef.from_dict(opts["def"]) if opts.get("def") else None


def put_def(opts: dict, d: dd.DrawingDef) -> dict:
    opts["def"] = d.to_dict()
    return opts


# ---- text commands (used by the ribbon prompts) --------------------------------------------------------------
COMMANDS = ("section AXIS AT", "offset AXIS AT1,AT2,.. BREAK1,.. (screen u)", "half AXIS AT MID left|right", "aligned AXIS AT PX,PY[,PZ] ANGLE MID [ROTAXIS x|y|z]", "aux NX,NY,NZ [from Front]",
            "iso hidden|visible|shaded", "detail VIEW U V RADIUS ZOOM", "break VIEW u|v FROM TO [GAP]", "brokenout VIEW U0,V0,U1,V1 DEPTH", "scale VIEWID VALUE", "move VIEWID X Y")  # help text


def _floats(text: str) -> list[float]:
    return [float(t) for t in text.split(",") if t.strip() != ""]


def apply_view_command(d: dd.DrawingDef, text: str) -> str:  # change the definition as the command says; returns a short description
    t = text.replace(";", " ").split()
    if not t:
        raise ValueError("Type a command, for example: " + "; ".join(COMMANDS[:3]))
    cmd, a = t[0].lower(), t[1:]
    try:
        if cmd == "section":
            dd.add_view(d, {"kind": "section", "style": "plain", "axis": a[0].lower(), "at": float(a[1])})
            return f"section view {a[0]} = {a[1]}"
        if cmd == "offset":
            ats, brk = _floats(a[1]), _floats(a[2])
            if len(ats) != len(brk) + 1:
                raise ValueError("an offset section needs one more plane position than break positions")
            dd.add_view(d, {"kind": "section", "style": "offset", "axis": a[0].lower(), "ats": ats, "breaks": brk})
            return f"offset section on {a[0]}"
        if cmd == "half":
            dd.add_view(d, {"kind": "section", "style": "half", "axis": a[0].lower(), "at": float(a[1]), "mid": float(a[2]), "side": a[3] if len(a) > 3 else "left"})
            return "half section"
        if cmd == "aligned":
            pv = _floats(a[2])
            if len(pv) not in (2, 3):
                raise ValueError("the pivot is PX,PY or PX,PY,PZ")
            spec = {"kind": "section", "style": "aligned", "axis": a[0].lower(), "at": float(a[1]), "pivot": pv, "angle": float(a[3]), "mid": float(a[4])}
            if len(a) > 5:
                spec["rot_axis"] = a[5].lower()
            dd.add_view(d, spec)
            return "aligned section"
        if cmd == "aux":
            n = _floats(a[0])
            if len(n) != 3:
                raise ValueError("an auxiliary view needs a normal x,y,z")
            dd.add_view(d, {"kind": "aux", "normal": n, "from": a[2] if len(a) > 2 and a[1].lower() == "from" else "Front"})
            return "auxiliary view"
        if cmd == "iso":
            style = a[0] if a else "hidden"
            dd.add_view(d, {"kind": "iso", "style": style})
            return f"isometric view ({style})"
        if cmd == "detail":
            dd.add_view(d, {"kind": "detail", "source": a[0], "u": float(a[1]), "v": float(a[2]), "radius": float(a[3]), "zoom": float(a[4]) if len(a) > 4 else 4.0})
            return "detail view"
        if cmd == "break":
            spec = _find_view(d, a[0])
            spec["break"] = {"axis": a[1], "from": float(a[2]), "to": float(a[3]), "gap": float(a[4]) if len(a) > 4 else 4.0}
            return f"break in {a[0]}"
        if cmd == "brokenout":
            spec = _find_view(d, a[0])
            spec["broken_out"] = {"region": _floats(a[1]), "depth": float(a[2])}
            return f"broken-out section in {a[0]}"
        if cmd == "scale":
            spec = _find_view(d, a[0])
            spec["scale"] = float(a[1])
            return f"scale {a[1]} on {a[0]}"
        if cmd == "move":
            _find_view(d, a[0])["pos"] = [float(a[1]), float(a[2])]
            return f"moved {a[0]}"
    except IndexError:
        raise ValueError(f"'{cmd}' is missing a value. Format: " + next((c for c in COMMANDS if c.startswith(cmd)), cmd)) from None
    raise ValueError(f"Unknown command '{cmd}'. Commands: " + "; ".join(COMMANDS))


def _find_view(d: dd.DrawingDef, key: str) -> dict:  # a view by id or by standard name
    for v in d.views:
        if v["id"] == key or v.get("view", "").lower() == key.lower():
            return v
    raise ValueError(f"No view '{key}' on the drawing (ids: {', '.join(v['id'] for v in d.views)})")
