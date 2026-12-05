"""Parser for GDB's machine interface (GDB/MI) output lines."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # token and class matching
from dataclasses import dataclass, field  # simple record
from typing import Any  # MI values

_RECORD = re.compile(r"^(\d*)([\^*+=~@&])(.*)$")  # optional token, record type, rest


@dataclass  # plain record
class MiRecord:  # one line of GDB/MI output
    kind: str  # result, exec, status, notify, console, target, log
    token: int | None  # command token for result records
    cls: str = ""  # result class or async class: done, running, stopped, error, ...
    payload: dict[str, Any] = field(default_factory=dict)  # parsed key=value pairs
    text: str = ""  # stream text for console/target/log records


KINDS = {"^": "result", "*": "exec", "+": "status", "=": "notify", "~": "console", "@": "target", "&": "log"}  # MI prefixes


def parse_line(line: str) -> MiRecord | None:  # parse one MI line; None for the "(gdb)" prompt and blanks
    line = line.rstrip("\r\n")  # drop the newline
    if not line or line.strip() == "(gdb)":  # prompt or blank
        return None  # nothing to report
    m = _RECORD.match(line)  # split token / type / rest
    if not m:  # not an MI line (for example program output)
        return MiRecord("target", None, text=line)  # treat as target output
    token = int(m.group(1)) if m.group(1) else None  # command token
    kind = KINDS[m.group(2)]  # record kind
    rest = m.group(3)  # remaining text
    if kind in ("console", "target", "log"):  # stream records carry one C string
        text, _ = _parse_cstring(rest, 0)  # decode it
        return MiRecord(kind, token, text=text)  # stream record
    cls, _, results = rest.partition(",")  # class, then key=value list
    payload = clean(_parse_results(results)) if results else {}  # parse pairs and drop markers
    return MiRecord(kind, token, cls, payload)  # result or async record


def _parse_results(text: str) -> dict[str, Any]:  # parse "a=1,b={c=2}" into a dict
    pos = 0  # index
    out: dict[str, Any] = {}  # result
    while pos < len(text):  # each pair
        key, pos = _parse_key(text, pos)  # name before "="
        value, pos = _parse_value(text, pos + 1)  # value after "="
        _store(out, key, value)  # keep it
        if pos < len(text) and text[pos] == ",":  # more pairs
            pos += 1  # skip comma
    return out  # finished dict


def _store(out: dict[str, Any], key: str, value: Any) -> None:  # repeated keys (bkpt=..,bkpt=..) become a list
    if key in out:  # seen before
        if not isinstance(out[key], list) or not out.get(f"__multi_{key}"):  # first repeat
            out[key] = [out[key]]  # wrap existing value
            out[f"__multi_{key}"] = True  # remember we wrapped it
        out[key].append(value)  # add the new one
    else:  # first time
        out[key] = value  # store directly


def _parse_key(text: str, pos: int) -> tuple[str, int]:  # read a name up to "="
    end = text.index("=", pos)  # find "="
    return text[pos:end], end  # name and index of "="


def _parse_value(text: str, pos: int) -> tuple[Any, int]:  # read a const, tuple or list
    ch = text[pos]  # first character
    if ch == '"':  # C string
        return _parse_cstring(text, pos)  # decode it
    if ch == "{":  # tuple
        pos += 1  # skip "{"
        out: dict[str, Any] = {}  # tuple contents
        while text[pos] != "}":  # until "}"
            key, pos = _parse_key(text, pos)  # name
            value, pos = _parse_value(text, pos + 1)  # value
            _store(out, key, value)  # keep it
            if text[pos] == ",":  # more
                pos += 1  # skip comma
        return {k: v for k, v in out.items() if not k.startswith("__multi_")}, pos + 1  # drop markers, skip "}"
    if ch == "[":  # list of values or of key=value results
        pos += 1  # skip "["
        items: list[Any] = []  # list contents
        while text[pos] != "]":  # until "]"
            if text[pos] in '"{[':  # plain value
                value, pos = _parse_value(text, pos)  # read it
            else:  # key=value inside a list (key is dropped, value kept, as most MI clients do)
                _key, pos = _parse_key(text, pos)  # skip the name
                value, pos = _parse_value(text, pos + 1)  # read the value
            items.append(value)  # keep it
            if text[pos] == ",":  # more
                pos += 1  # skip comma
        return items, pos + 1  # list and index after "]"
    raise ValueError(f"Unexpected MI value at {pos}: {text[pos:pos + 20]!r}")  # malformed


def _parse_cstring(text: str, pos: int) -> tuple[str, int]:  # decode a "C string" starting at pos
    assert text[pos] == '"'  # must start with a quote
    pos += 1  # skip it
    out = []  # characters
    escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}  # simple escapes
    while text[pos] != '"':  # until closing quote
        ch = text[pos]  # current char
        if ch == "\\":  # escape
            nxt = text[pos + 1]  # escaped char
            if nxt in escapes:  # simple escape
                out.append(escapes[nxt])  # decode
                pos += 2  # skip both
            elif nxt.isdigit():  # octal escape like \302
                out.append(chr(int(text[pos + 1:pos + 4], 8)))  # decode byte
                pos += 4  # skip 4 chars
            else:  # unknown escape
                out.append(nxt)  # keep the char
                pos += 2  # skip both
        else:  # normal char
            out.append(ch)  # keep it
            pos += 1  # next
    return "".join(out), pos + 1  # text and index after the quote


def clean(payload: Any) -> Any:  # remove internal "__multi_" markers recursively
    if isinstance(payload, dict):  # dict
        return {k: clean(v) for k, v in payload.items() if not k.startswith("__multi_")}  # cleaned dict
    if isinstance(payload, list):  # list
        return [clean(v) for v in payload]  # cleaned list
    return payload  # plain value
