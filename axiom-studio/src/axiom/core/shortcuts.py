"""Central keyboard shortcut registry: one place for every key in every workspace (no Qt needed).

Each workspace keeps the keys of the paid tool its users already know (layout, workflow and keys
only; never logos, icons or other assets). The default sets live in shortcut_sets.py. The user can
change any key in Settings; changes are saved as overrides, so a reset always returns to the
documented defaults. The registry also finds clashes and builds a printable cheat sheet.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import html  # escape text for the cheat sheet
import re  # split chords
from dataclasses import dataclass, field  # simple records
from typing import Callable, Iterable  # type hints

GLOBAL = "global"  # scope id of keys that work in every workspace
EDITOR = "editor"  # default context: the key works whenever the workspace is open
MODAL_CONTEXTS = ("placing", "routing", "sketching", "mouse", "dialog")  # keys that only work inside a running tool (documented, not bound as shortcuts)
MODIFIER_ORDER = ("Ctrl", "Alt", "Shift", "Meta")  # the order Qt prints modifiers in
KEY_ALIASES = {  # spellings people type -> the spelling Qt uses
    "control": "Ctrl", "ctl": "Ctrl", "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "meta": "Meta", "win": "Meta",  # modifiers
    "pgdn": "PgDown", "pagedown": "PgDown", "pgdown": "PgDown", "pgup": "PgUp", "pageup": "PgUp",  # page keys
    "delete": "Del", "del": "Del", "insert": "Ins", "ins": "Ins", "escape": "Esc", "esc": "Esc",  # editing keys
    "return": "Return", "enter": "Return", "spacebar": "Space", "space": "Space", "backspace": "Backspace",  # more keys
    "tab": "Tab", "home": "Home", "end": "End", "left": "Left", "right": "Right", "up": "Up", "down": "Down",  # movement
}  # end of aliases


def _norm_key(part: str) -> str:  # one key name in Qt spelling
    low = part.strip().lower()  # compare without case
    if low in KEY_ALIASES:  # a known alias
        return KEY_ALIASES[low]  # Qt spelling
    if len(low) >= 2 and low[0] == "f" and low[1:].isdigit():  # function key such as f5
        return f"F{int(low[1:])}"  # F5
    if len(part.strip()) == 1:  # single character such as p, *, /
        return part.strip().upper()  # letters in upper case, symbols unchanged
    return part.strip()[:1].upper() + part.strip()[1:]  # anything else: first letter upper case


def _norm_combo(combo: str) -> str:  # one key press with modifiers, for example "shift+ctrl+x"
    text = combo.strip()  # remove spaces around it
    if not text:  # empty
        return ""  # nothing
    if text.endswith("++"):  # the plus key itself, as in "Ctrl++"
        mods = text[:-2].split("+") if text[:-2] else []  # modifiers before it
        key = "+"  # the plus key
    else:  # usual case
        parts = text.split("+")  # modifiers and key
        mods, key = parts[:-1], parts[-1]  # split off the key
    names = [_norm_key(m) for m in mods if m.strip()]  # spell modifiers the Qt way
    ordered = [m for m in MODIFIER_ORDER if m in names]  # Qt order, duplicates removed
    return "+".join([*ordered, key if key == "+" else _norm_key(key)])  # for example Ctrl+Shift+X


CHORD_SPLIT = re.compile(r"(?<=[^+\s]),\s*")  # a comma after a key ends one key press ("P, W"); "Ctrl+," keeps its comma


def normalize(keys: str) -> str:  # whole key sequence, for example "p, w" -> "P, W"
    text = keys.strip()  # remove spaces around it
    if text in ("", ","):  # empty, or the comma key on its own
        return text  # unchanged
    return ", ".join(_norm_combo(c) for c in CHORD_SPLIT.split(text) if c.strip())  # normalised chords


def chord_parts(keys: str) -> list[str]:  # "P, W" -> ["P", "W"]
    norm = normalize(keys)  # normalised text
    if norm in ("", ","):  # empty or the comma key
        return [norm] if norm else []  # one press or none
    return CHORD_SPLIT.split(norm)  # each key press


@dataclass(frozen=True)  # immutable record
class ShortcutDef:  # one action that can have keys
    id: str  # unique id, for example "pcb.place_wire"
    scope: str  # workspace id, or "global"
    label: str  # what the action does, in plain words
    keys: tuple[str, ...]  # default keys; empty means "no key yet, you can set one"
    category: str = "General"  # group on the cheat sheet
    context: str = EDITOR  # editor, a workspace sub-context (schematic, board...) or a modal context
    method: str = ""  # handler on the workspace: "name", "child.name", "adapter:fn" or "@window_action"
    args: tuple = ()  # arguments for the handler
    origin: str = "familiar"  # familiar = same key as the familiar tool; axiom = Axiom's own extra key
    note: str = ""  # short remark (for example "menu accelerator: Place > Wire")
    builtin: bool = False  # true when the behaviour is built into a view (mouse, modal keys) and already works

    @property  # read-only helper
    def bindable(self) -> bool:  # can this key be turned into a real shortcut
        return self.context not in MODAL_CONTEXTS  # modal and mouse entries are documentation only


@dataclass(frozen=True)  # immutable record
class Conflict:  # two actions that want the same key
    level: str  # "clash" (cannot both work), "prefix" (one key starts the other's chord) or "shadow" (workspace key hides a global key here)
    keys: str  # the key text
    first: str  # id of the first action
    second: str  # id of the second action
    message: str  # plain sentence for the user


@dataclass  # plain record
class ScopeInfo:  # what each scope's set is based on
    title: str  # workspace title as shown on the rail
    follows: str  # the familiar tool whose keys it follows (named for the user's orientation only)
    sources: tuple[str, ...] = field(default_factory=tuple)  # published documents the keys were checked against
    contexts: tuple[str, ...] = (EDITOR,)  # bindable contexts in this workspace


class ShortcutRegistry:  # every shortcut of the app, with the user's changes on top
    """Defaults come from shortcut_sets; overrides map action id -> list of key texts."""  # class purpose

    def __init__(self, defs: Iterable[ShortcutDef], scopes: dict[str, ScopeInfo] | None = None, overrides: dict[str, list[str]] | None = None) -> None:  # build it
        self.defs: dict[str, ShortcutDef] = {}  # actions by id, in definition order
        for d in defs:  # each action
            if d.id in self.defs:  # ids must be unique
                raise ValueError(f"duplicate shortcut id {d.id}")  # programming error
            self.defs[d.id] = d  # keep it
        self.scopes = scopes or {}  # scope descriptions
        self._overrides: dict[str, tuple[str, ...]] = {}  # user changes
        for aid, keys in (overrides or {}).items():  # each saved change
            if aid in self.defs:  # ignore actions that no longer exist
                self._overrides[aid] = tuple(normalize(k) for k in keys if normalize(k))  # store normalised

    # ---- reading ---------------------------------------------------------------
    def keys(self, action_id: str) -> tuple[str, ...]:  # current keys of an action
        if action_id in self._overrides:  # user changed it
            return self._overrides[action_id]  # user's keys
        return tuple(normalize(k) for k in self.defs[action_id].keys if normalize(k))  # defaults

    def is_overridden(self, action_id: str) -> bool:  # did the user change this one
        return action_id in self._overrides  # true when changed

    def for_scope(self, scope: str) -> list[ShortcutDef]:  # actions of one workspace (or "global")
        return [d for d in self.defs.values() if d.scope == scope]  # in definition order

    def scope_ids(self) -> list[str]:  # every scope that has actions, global first
        seen: list[str] = []  # in first-seen order
        for d in self.defs.values():  # each action
            if d.scope not in seen:  # new scope
                seen.append(d.scope)  # remember it
        return sorted(seen, key=lambda s: (s != GLOBAL, seen.index(s)))  # global first, then definition order

    def bound_contexts(self, scope: str, active: str = EDITOR) -> tuple[str, ...]:  # contexts whose keys are live right now
        return (EDITOR,) if active == EDITOR else (EDITOR, active)  # editor keys always, plus the active sub-context

    def effective(self, scope: str, active_context: str = EDITOR, available: Callable[[ShortcutDef], bool] | None = None) -> dict[str, ShortcutDef]:  # key -> action that fires in a workspace
        result: dict[str, ShortcutDef] = {}  # the live map
        live = self.bound_contexts(scope, active_context)  # live contexts
        for d in self.for_scope(scope):  # workspace keys first: they win over global keys
            if d.bindable and d.context in live and (available is None or available(d)):  # live now (and built, when asked)
                for k in self.keys(d.id):  # each key
                    result.setdefault(k, d)  # first definition wins (clashes are reported separately)
        for d in self.for_scope(GLOBAL):  # then global keys that are not hidden
            for k in self.keys(d.id):  # each key
                result.setdefault(k, d)  # only if the workspace does not use it
        return result  # finished map

    def shadowed_globals(self, scope: str, active_context: str = EDITOR, available: Callable[[ShortcutDef], bool] | None = None) -> set[str]:  # global keys hidden in this workspace
        live = self.bound_contexts(scope, active_context)  # live contexts
        used = {k for d in self.for_scope(scope) if d.bindable and d.context in live and (available is None or available(d)) for k in self.keys(d.id)}  # workspace keys
        return {k for d in self.for_scope(GLOBAL) for k in self.keys(d.id) if k in used}  # global keys that lose here

    # ---- changing --------------------------------------------------------------
    def set_keys(self, action_id: str, keys: Iterable[str]) -> None:  # user picks new keys
        if action_id not in self.defs:  # unknown action
            raise KeyError(action_id)  # programming error
        new = tuple(normalize(k) for k in keys if normalize(k))  # normalised list
        default = tuple(normalize(k) for k in self.defs[action_id].keys if normalize(k))  # documented default
        if new == default:  # back to the default
            self._overrides.pop(action_id, None)  # no override needed
        else:  # a real change
            self._overrides[action_id] = new  # remember it

    def reset(self, action_id: str) -> None:  # one action back to its default
        self._overrides.pop(action_id, None)  # drop the change

    def reset_scope(self, scope: str) -> None:  # whole workspace back to defaults
        for d in self.for_scope(scope):  # each action
            self._overrides.pop(d.id, None)  # drop the change

    def overrides(self) -> dict[str, list[str]]:  # what to save in settings.json
        return {aid: list(keys) for aid, keys in self._overrides.items()}  # plain lists for JSON

    # ---- checking --------------------------------------------------------------
    def _overlap(self, a: ShortcutDef, b: ShortcutDef) -> bool:  # can these two be live at the same time
        if a.scope != b.scope:  # different workspaces never meet (global is handled as shadowing)
            return False  # no overlap
        if not a.bindable or not b.bindable:  # modal tools have their own key space
            return a.context == b.context  # only the same tool clashes
        return a.context == b.context or EDITOR in (a.context, b.context)  # same context, or one is always live

    def conflicts(self, scope: str | None = None) -> list[Conflict]:  # every problem, optionally for one workspace
        found: list[Conflict] = []  # result
        scopes = [scope] if scope else self.scope_ids()  # which workspaces to check
        for sc in scopes:  # each workspace
            items = [(d, k) for d in self.for_scope(sc) for k in self.keys(d.id)]  # (action, key) pairs
            for i, (a, ka) in enumerate(items):  # each pair
                for b, kb in items[i + 1:]:  # every later pair
                    if a.id == b.id or not self._overlap(a, b):  # same action or never live together
                        continue  # fine
                    if ka == kb:  # identical keys
                        found.append(Conflict("clash", ka, a.id, b.id, f"{ka} is used by both '{a.label}' and '{b.label}'"))  # report
                    elif _is_prefix(ka, kb) or _is_prefix(kb, ka):  # one starts the other
                        short, long_ = (ka, kb) if _is_prefix(ka, kb) else (kb, ka)  # which is shorter
                        found.append(Conflict("prefix", short, a.id, b.id, f"{short} starts the chord {long_}, so '{a.label}' and '{b.label}' cannot both work"))  # report
            if sc != GLOBAL:  # workspace keys can hide global keys
                for g in self.for_scope(GLOBAL):  # each global action
                    for kg in self.keys(g.id):  # each of its keys
                        for d in self.for_scope(sc):  # each workspace action
                            if d.bindable and kg in self.keys(d.id):  # same key
                                found.append(Conflict("shadow", kg, d.id, g.id, f"In this workspace {kg} means '{d.label}'; the global '{g.label}' is still in the menus"))  # report
        return found  # every problem

    def clashes(self, scope: str | None = None) -> list[Conflict]:  # only the real errors (not shadowing)
        return [c for c in self.conflicts(scope) if c.level != "shadow"]  # clash and prefix

    # ---- cheat sheet -----------------------------------------------------------
    def cheat_sheet_html(self, scope: str, available: Callable[[ShortcutDef], bool] | None = None, include_global: bool = True) -> str:  # printable page
        info = self.scopes.get(scope, ScopeInfo(scope, ""))  # scope description
        rows: dict[str, list[ShortcutDef]] = {}  # actions grouped by category
        for d in self.for_scope(scope):  # each action
            rows.setdefault(d.category, []).append(d)  # group it
        if include_global and scope != GLOBAL:  # add the keys that work everywhere
            hidden = self.shadowed_globals(scope, available=available)  # global keys this workspace takes over (only built actions take them)
            for d in self.for_scope(GLOBAL):  # each global action
                if not any(k in hidden for k in self.keys(d.id)) or not self.keys(d.id):  # not hidden here
                    rows.setdefault("Everywhere in Axiom Studio", []).append(d)  # group it
        out = ["<!DOCTYPE html><html><head><meta charset='utf-8'>",  # page start
               f"<title>{html.escape(info.title)} keyboard shortcuts</title>",  # page title
               "<style>body{font-family:'Segoe UI',Arial,sans-serif;font-size:10pt;color:#111;margin:16px}"  # base font
               "h1{font-size:16pt;margin:0 0 4px}h2{font-size:11pt;margin:14px 0 4px;border-bottom:1px solid #999}"  # headings
               "table{border-collapse:collapse;width:100%}td{padding:2px 6px;vertical-align:top;border-bottom:1px solid #ddd}"  # table
               "kbd{font-family:Consolas,monospace;border:1px solid #888;border-radius:3px;padding:0 4px;background:#f3f3f3}"  # keys
               ".k{width:30%;white-space:nowrap}.s{width:14%;color:#555}.n{color:#555;font-size:9pt}"  # columns
               "p.small{font-size:8.5pt;color:#444}@media print{body{margin:8mm}}</style></head><body>"]  # print margins
        out.append(f"<h1>{html.escape(info.title)}: keyboard shortcuts</h1>")  # heading
        if info.follows:  # based on a familiar tool
            out.append(f"<p class='small'>Keys follow the conventions of {html.escape(info.follows)}, so users of that tool feel at home. Layout and keys only; Axiom Studio is not affiliated with its maker, and product names are trademarks of their owners.</p>")  # plain note
        for category, items in rows.items():  # each group
            out.append(f"<h2>{html.escape(category)}</h2><table width='100%' cellspacing='0'>")  # group heading (attributes for Qt's printer, CSS for browsers)
            for d in items:  # each action
                keys = self.keys(d.id)  # its keys
                key_html = " or ".join(" then ".join(f"<kbd>{html.escape(p)}</kbd>" for p in chord_parts(k)) for k in keys) if keys else "<span class='n'>no key (set one in Settings)</span>"  # key text
                where = "" if d.context in (EDITOR,) else f" <span class='n'>(while {html.escape(d.context)})</span>"  # context note
                state = "works now" if (d.builtin or (available(d) if available else False)) else "planned"  # honest status
                extra = f" <span class='n'>{html.escape(d.note)}</span>" if d.note else ""  # remark
                mark = " <span class='n'>[Axiom key]</span>" if d.origin == "axiom" else ""  # our own addition
                out.append(f"<tr><td class='k' width='30%'>{key_html}</td><td>{html.escape(d.label)}{where}{mark}{extra}</td><td class='s' width='12%'>{state}</td></tr>")  # one row
            out.append("</table>")  # end group
        out.append("<p class='small'>'planned' means the key is reserved with the familiar meaning but the action is not built in Axiom Studio yet. Change keys in Settings &gt; Keyboard shortcuts.</p>")  # legend
        out.append("</body></html>")  # page end
        return "".join(out)  # finished page


def _is_prefix(short: str, long_: str) -> bool:  # does one chord start the other
    a, b = chord_parts(short), chord_parts(long_)  # key presses
    return len(a) < len(b) and b[:len(a)] == a  # strict prefix


def default_registry(overrides: dict[str, list[str]] | None = None) -> ShortcutRegistry:  # the app's registry
    from .shortcut_sets import ALL_SHORTCUTS, SCOPES  # default sets (imported late to keep this module small)
    return ShortcutRegistry(ALL_SHORTCUTS, SCOPES, overrides)  # registry with the user's changes
