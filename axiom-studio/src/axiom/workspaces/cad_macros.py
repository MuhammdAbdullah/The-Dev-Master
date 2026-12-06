"""Macro recording, storage and running for the Mechanical CAD workspace (no Qt needed).

A macro is a Python script that uses the `cad` object (see axiom.cad_api.CadApi). The recorder turns the
workspace's own editing calls into lines of that script. Macros live in the project under cad/macros/.

SAFETY: a macro is ordinary Python code that runs inside Axiom Studio with the rights of the user. There
is no sandbox. Only run macros you wrote or trust.
"""  # module purpose

from __future__ import annotations  # modern hints

import contextlib  # capture output
import io  # text buffer
import math  # offered to macros
import re  # file names
import traceback  # error text
from pathlib import Path  # paths

FOLDER = "cad/macros"  # where macros are saved inside the project
WARNING = "Macros are Python code. They run inside Axiom Studio with your user rights and are NOT sandboxed: a macro can read, change or delete any file you can. Run only macros you wrote or trust."  # shown in the console


class MacroError(Exception):  # a macro failed; the message has the line number
    pass


def safe_name(name: str) -> str:  # file-name-safe macro name
    text = re.sub(r"[^A-Za-z0-9_\- ]+", "", name).strip().replace(" ", "_")  # letters, digits, dash, underscore
    if not text:  # nothing left
        raise MacroError("Give the macro a name (letters, digits, space, dash, underscore).")  # explain
    return text  # safe


def list_macros(project_dir: Path) -> list[str]:  # saved macro names
    folder = project_dir / FOLDER  # folder
    return sorted(p.stem for p in folder.glob("*.py")) if folder.exists() else []  # names


def save_macro(project_dir: Path, name: str, code: str) -> Path:  # write cad/macros/<name>.py
    path = project_dir / FOLDER / f"{safe_name(name)}.py"  # file
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(code, encoding="utf-8")  # save
    return path  # where


def load_macro(project_dir: Path, name: str) -> str:  # read one
    path = project_dir / FOLDER / f"{safe_name(name)}.py"  # file
    if not path.exists():  # missing
        raise MacroError(f"No macro called '{name}' in this project.")  # explain
    return path.read_text(encoding="utf-8")  # text


def delete_macro(project_dir: Path, name: str) -> bool:  # remove one
    path = project_dir / FOLDER / f"{safe_name(name)}.py"  # file
    if path.exists():  # there
        path.unlink()  # remove
        return True  # done
    return False  # nothing


def run_macro(code: str, api) -> str:  # run the script with `cad` ready; returns what it printed. Raises MacroError with a line number
    out = io.StringIO()  # captured print output
    scope = {"cad": api, "math": math, "__name__": "__macro__"}  # what the script can use without importing
    try:  # compile first so syntax errors have a line
        compiled = compile(code, "<macro>", "exec")  # compile
    except SyntaxError as exc:  # bad syntax
        raise MacroError(f"Syntax error on line {exc.lineno}: {exc.msg}") from exc  # explain
    try:  # run it
        with contextlib.redirect_stdout(out):  # print goes to the console
            exec(compiled, scope)  # noqa: S102  user code, documented as unsandboxed
    except Exception as exc:  # any failure in the macro
        line = next((fr.lineno for fr in reversed(traceback.extract_tb(exc.__traceback__)) if fr.filename == "<macro>"), None)  # line in the macro
        where = f" (line {line})" if line else ""  # where
        raise MacroError(f"{type(exc).__name__}: {exc}{where}") from exc  # explain
    return out.getvalue()  # printed text


# ---- recording -------------------------------------------------------------------------
class Recorder:  # collects script lines
    def __init__(self) -> None:  # start empty
        self.lines: list[str] = []  # script lines
        self._keys: list[str | None] = []  # coalescing key per line

    def add(self, line: str, key: str | None = None) -> None:  # one more line; a line with the same key as the last one replaces it (sketch edits)
        if key is not None and self._keys and self._keys[-1] == key:  # same sketch again
            self.lines[-1] = line  # replace
            return  # done
        self.lines.append(line)  # append
        self._keys.append(key)  # remember key
        if len(self._keys) > len(self.lines):  # keep lists aligned (comment lines)
            self._keys.pop()  # fix

    def text(self) -> str:  # the script
        return "# Recorded macro. `cad` is the Axiom Studio CAD API (axiom.cad_api.CadApi).\n" + "\n".join(self.lines) + ("\n" if self.lines else "")  # script


def _name_of(pre: dict, index) -> str:  # feature name from its index before the call
    names = pre.get("features", [])  # names before
    return names[index] if isinstance(index, int) and 0 <= index < len(names) else str(index)  # name


def format_call(method: str, args: tuple, kwargs: dict, pre: dict, page) -> tuple[str, str | None] | None:  # (script line, coalescing key) for one workspace call, or None when it is not recorded
    r = repr  # shorthand
    a = list(args)  # positional
    if method in ("_start_sketch", "_sketch_changed"):  # sketch drawn or edited: record the whole sketch, replacing the last record of it
        sketch = page.sketch_view.sketch if method == "_sketch_changed" else (page.sketches[-1] if page.sketches else None)  # which sketch
        if sketch is None:  # nothing to record
            return None  # skip
        return f"cad.sketch({r(sketch.to_dict())})", sketch.name  # one line
    if method == "add_feature":  # tool, values
        note = "  # NOTE: 'picked' means faces or edges clicked in the 3D view; replace with a rule" if "picked" in map(str, a[1].values()) else ""  # warn
        return f"cad.add_feature({r(a[0])}, {r(a[1])}){note}", None  # line
    if method == "update_feature":  # index, values
        return f"cad.update_feature({r(_name_of(pre, a[0]))}, {r(a[1])})", None  # line
    if method == "set_suppressed":  # index, flag
        return f"cad.set_suppressed({r(_name_of(pre, a[0]))}, {r(bool(a[1]))})", None  # line
    if method == "delete_feature":  # index
        return f"cad.delete_feature({r(_name_of(pre, a[0]))})", None  # line
    if method == "set_rollback":  # index or None
        return f"cad.set_rollback({r(None if a[0] is None else _name_of(pre, a[0]))})", None  # line
    if method in ("add_component", "add_fastener", "add_mate", "move_component", "remove_component", "add_reference", "add_configuration", "delete_configuration", "set_active_configuration", "set_units", "new_from_template"):  # same name and arguments in the API
        parts = [r(x) for x in a] + [f"{k}={r(v)}" for k, v in kwargs.items()]  # arguments
        return f"cad.{method}({', '.join(parts)})", None  # line
    if method == "update_configuration":  # name, Configuration
        return f"cad.update_configuration({r(a[0])}, params={r(a[1].params)}, suppressed={r(a[1].suppressed)})", None  # line
    return None  # not recorded
