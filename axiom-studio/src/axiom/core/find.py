"""Find and replace across the whole project (no Qt here).

Sources of matches: the shared model (part designators and values, signal names), every open workspace that offers
find_items()/replace_item(), and the project's text files (PLC code, firmware source, HMI XML, notes). Replacing is one
undo step. Binary files, the cache, run results and autosave copies are never searched.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # matching
from dataclasses import dataclass, field  # plain records
from pathlib import Path  # project files

from .undo import Command, CompoundCommand  # one undo step for a replace-all

TEXT_SUFFIXES = (".st", ".il", ".ld", ".scl", ".c", ".h", ".cpp", ".hpp", ".s", ".py", ".xml", ".json", ".txt", ".md", ".csv", ".ini", ".cfg", ".yaml", ".yml", ".urdf", ".launch", ".kicad_sch")  # files searched as text
SKIP_DIRS = ("cache", "runs", "history", ".axiom", "outputs", "build", "__pycache__", ".git")  # never searched
MAX_FILE_BYTES = 2_000_000  # larger files are skipped (generated data)
MODEL_FILE = "project.axiom.json"  # the model is searched through its objects, not as text


@dataclass  # plain record
class FindOptions:  # how to match
    case: bool = False  # match case
    whole_word: bool = False  # only whole words
    regex: bool = False  # the query is a regular expression

    def pattern(self, query: str) -> re.Pattern:  # compiled pattern for a query
        body = query if self.regex else re.escape(query)  # literal unless asked
        if self.whole_word:  # whole words only
            body = rf"(?<![\w]){body}(?![\w])"  # word edges
        return re.compile(body, 0 if self.case else re.IGNORECASE)  # case rule


@dataclass  # plain record
class FindHit:  # one match
    source: str  # "model", a workspace id, or "file"
    kind: str  # part, value, signal, label, text, line ...
    label: str  # what the user sees in the results list
    text: str  # the whole text that matched (field value or file line)
    workspace: str = ""  # workspace to open when the hit is chosen
    location: dict = field(default_factory=dict)  # where it is (ids, path and line, coordinates)
    replaceable: bool = True  # replace is allowed for this hit


class FindEngine:  # collects matches from every source and applies replacements
    """providers: objects with find_items(pattern) -> list[FindHit] and replace_item(hit, pattern, new) -> Command | None."""  # class purpose

    def __init__(self, project, providers: list | None = None) -> None:  # set up
        self.project = project  # open project
        self.providers = list(providers or [])  # open workspaces that can be searched

    # ---- searching ---------------------------------------------------------------------
    def find(self, query: str, options: FindOptions | None = None, scope: str = "project", workspace: str = "") -> list[FindHit]:  # every match
        if not query:  # nothing to look for
            return []  # empty
        opts = options or FindOptions()  # defaults
        try:  # a bad regular expression is a user error
            pat = opts.pattern(query)  # compiled
        except re.error as exc:  # bad pattern
            raise ValueError(f"Not a valid pattern: {exc}") from exc  # plain error
        hits: list[FindHit] = []  # results
        for prov in self.providers:  # open workspaces
            if scope == "workspace" and getattr(prov, "spec", None) is not None and prov.spec.id != workspace:  # only the current one
                continue  # skip others
            try:  # a broken workspace must not stop the search
                hits += prov.find_items(pat)  # its matches
            except Exception:  # anything
                continue  # skip it
        if scope == "project":  # whole project
            hits += self._model_hits(pat)  # shared model
            hits += self._file_hits(pat, {h.location.get("path") for h in hits if h.location.get("path")})  # text files not already covered by an open editor
        return hits  # all matches

    def _model_hits(self, pat: re.Pattern) -> list[FindHit]:  # parts and signals of the shared model
        m = self.project.model  # model
        out = []  # results
        for part in m.parts.values():  # parts
            for attr in ("designator", "value"):  # searchable fields
                val = getattr(part, attr)  # text
                if val and pat.search(val):  # match
                    out.append(FindHit("model", attr, f"Part {part.designator}: {attr} '{val}'", val, "hub", {"part_id": part.id, "attr": attr}, attr == "value"))  # designators change in the schematic, not here
        for sig in m.signals.values():  # signals
            if pat.search(sig.name):  # match
                out.append(FindHit("model", "signal", f"Signal {sig.name}", sig.name, "links", {"signal_id": sig.id}))  # renaming a signal renames it everywhere
        return out  # model matches

    def _files(self) -> list[Path]:  # text files of the project
        root = Path(self.project.folder)  # project folder
        out = []  # files
        for p in sorted(root.rglob("*")):  # every file
            rel = p.relative_to(root).parts  # path pieces
            if not p.is_file() or any(part in SKIP_DIRS for part in rel[:-1]) or p.name == MODEL_FILE:  # skipped
                continue  # next
            if p.suffix.lower() in TEXT_SUFFIXES and p.stat().st_size <= MAX_FILE_BYTES:  # a text file of sensible size
                out.append(p)  # keep it
        return out  # files

    def _file_hits(self, pat: re.Pattern, covered: set) -> list[FindHit]:  # matching lines in project text files
        root = Path(self.project.folder)  # project folder
        out = []  # results
        for p in self._files():  # each file
            rel = p.relative_to(root).as_posix()  # project-relative path
            if rel in covered:  # an open editor already searched it
                continue  # skip
            try:  # odd encodings
                lines = p.read_text(encoding="utf-8").splitlines()  # lines
            except (UnicodeDecodeError, OSError):  # binary or locked
                continue  # skip
            for n, line in enumerate(lines, 1):  # each line
                if pat.search(line):  # match
                    out.append(FindHit("file", "line", f"{rel}:{n}: {line.strip()[:120]}", line, _workspace_for(rel), {"path": rel, "line": n}, not rel.endswith(".kicad_sch")))  # schematic files are changed through the editor
        return out  # file matches

    # ---- replacing ------------------------------------------------------------------
    def replace(self, hits: list[FindHit], query: str, new: str, options: FindOptions | None = None) -> int:  # replace in the given hits as ONE undo step; returns how many were changed
        opts = options or FindOptions()  # defaults
        pat = opts.pattern(query)  # compiled
        cmds: list[Command] = []  # changes
        by_file: dict[str, list[int]] = {}  # file -> lines to change
        for hit in hits:  # each match
            if not hit.replaceable:  # not allowed
                continue  # skip
            if hit.source == "file":  # text file line: done per file below
                by_file.setdefault(hit.location["path"], []).append(hit.location["line"])  # collect
            elif hit.source == "model":  # shared model
                cmd = self._model_cmd(hit, pat, new)  # change
                if cmd:  # something to do
                    cmds.append(cmd)  # keep
            else:  # an open workspace
                prov = next((p for p in self.providers if getattr(getattr(p, "spec", None), "id", None) == hit.source), None)  # its page
                cmd = prov.replace_item(hit, pat, new) if prov is not None else None  # change
                if cmd:  # something to do
                    cmds.append(cmd)  # keep
        for rel, lines in by_file.items():  # each file
            cmds.append(self._file_cmd(rel, set(lines), pat, new))  # one change per file
        if not cmds:  # nothing changed
            return 0  # none
        self.project.undo.push(CompoundCommand(f"Replace '{query}' with '{new}' ({len(cmds)} place(s))", cmds, "find"))  # one undo step
        return len(cmds)  # how many

    def _model_cmd(self, hit: FindHit, pat: re.Pattern, new: str) -> Command | None:  # change one model text
        m = self.project.model  # model
        if "signal_id" in hit.location:  # signal rename
            sid = hit.location["signal_id"]  # id
            old = m.signals[sid].name  # before
            name = pat.sub(new, old)  # after
            return Command(f"Rename {old}", lambda: m.rename_signal(sid, name), lambda: m.rename_signal(sid, old), "find") if name != old else None  # undoable
        part = m.parts.get(hit.location.get("part_id"))  # part
        attr = hit.location.get("attr", "value")  # field
        if part is None:  # gone
            return None  # nothing
        old = getattr(part, attr)  # before
        val = pat.sub(new, old)  # after

        def setv(v: str) -> None:  # set and notify
            setattr(part, attr, v)  # change
            m.changed.emit("part", part.id)  # tell listeners
        return Command(f"Change {part.designator} {attr}", lambda: setv(val), lambda: setv(old), "find") if val != old else None  # undoable

    def _file_cmd(self, rel: str, lines: set[int], pat: re.Pattern, new: str) -> Command:  # change lines of one text file
        path = Path(self.project.folder) / rel  # full path
        before = path.read_text(encoding="utf-8")  # whole file
        out = []  # new lines
        for n, line in enumerate(before.split("\n"), 1):  # keep the original line endings within each line
            out.append(pat.sub(new, line) if n in lines else line)  # change only the matched lines
        after = "\n".join(out)  # new text
        return Command(f"Replace in {rel}", lambda: path.write_text(after, encoding="utf-8"), lambda: path.write_text(before, encoding="utf-8"), "find")  # undoable


def _workspace_for(rel: str) -> str:  # which workspace opens a project file
    top = rel.split("/")[0]  # first folder
    return {"plc": "plc", "firmware": "firmware", "hmi": "hmi", "pcb": "pcb", "wiring": "wiring", "fluid": "fluid", "factory": "factory", "cad": "cad", "robot": "robotics", "analysis": "analysis", "si": "si", "parts": "parts"}.get(top, "hub")  # by folder
