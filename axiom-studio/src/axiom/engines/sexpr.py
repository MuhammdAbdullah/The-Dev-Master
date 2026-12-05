"""Reader and writer for KiCad's S-expression files (.kicad_sch, .kicad_pcb, .kicad_sym, .kicad_mod)."""  # module purpose

from __future__ import annotations  # allow modern type hints

from typing import Union  # node type


class Sym(str):  # a bare word such as kicad_sch, at, yes (written without quotes)
    """String subclass so code can tell bare words from quoted strings."""  # class purpose

    def __repr__(self) -> str:  # debug view
        return f"Sym({str(self)!r})"  # show it is a symbol


Node = Union[list, Sym, str, int, float]  # one element of the tree


def parse(text: str) -> list:  # parse one top-level expression into nested lists
    pos = 0  # current index in the text
    n = len(text)  # text length
    stack: list[list] = []  # open lists
    root: list | None = None  # finished top-level list
    while pos < n:  # walk the text
        ch = text[pos]  # current character
        if ch in " \t\r\n":  # whitespace
            pos += 1  # skip it
        elif ch == "(":  # list starts
            stack.append([])  # open a new list
            pos += 1  # move on
        elif ch == ")":  # list ends
            done = stack.pop()  # close the list
            if stack:  # nested
                stack[-1].append(done)  # add to parent
            else:  # top level finished
                root = done  # keep it
            pos += 1  # move on
        elif ch == '"':  # quoted string
            pos += 1  # skip opening quote
            out = []  # characters of the string
            while pos < n and text[pos] != '"':  # until closing quote
                if text[pos] == "\\" and pos + 1 < n:  # escape sequence
                    nxt = text[pos + 1]  # escaped character
                    out.append({"n": "\n", "t": "\t", "\\": "\\", '"': '"'}.get(nxt, nxt))  # decode it
                    pos += 2  # skip both
                else:  # normal character
                    out.append(text[pos])  # keep it
                    pos += 1  # move on
            pos += 1  # skip closing quote
            stack[-1].append("".join(out))  # add the string
        else:  # bare word or number
            start = pos  # word start
            while pos < n and text[pos] not in ' \t\r\n()"':  # until a delimiter
                pos += 1  # extend word
            stack[-1].append(_atom(text[start:pos]))  # add number or symbol
    if root is None:  # nothing parsed
        raise ValueError("No S-expression found")  # clear error
    return root  # the tree


def _atom(word: str) -> Node:  # turn a bare word into int, float or Sym
    try:  # integers first
        return int(word)  # e.g. 20231120
    except ValueError:  # not an int
        pass  # try float
    try:  # then floats
        return float(word)  # e.g. 1.27
    except ValueError:  # not a number
        return Sym(word)  # bare word


def _fmt_atom(value: Node) -> str:  # write one atom
    if isinstance(value, Sym):  # bare word
        return str(value)  # no quotes
    if isinstance(value, bool):  # Python bool (not used by KiCad, written as yes/no)
        return "yes" if value else "no"  # KiCad style
    if isinstance(value, int):  # integer
        return str(value)  # plain
    if isinstance(value, float):  # float
        text = f"{value:.6f}".rstrip("0").rstrip(".")  # shortest exact-enough form, like KiCad
        return text if text not in ("-0", "") else "0"  # avoid "-0"
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")  # escape string
    return f'"{escaped}"'  # quoted string


def dump(node: Node, indent: int = 0) -> str:  # write a tree back as text (KiCad reads any spacing)
    if not isinstance(node, list):  # atom
        return _fmt_atom(node)  # format it
    pad = "\t" * indent  # tabs, as KiCad 8/9 write
    simple = all(not isinstance(c, list) for c in node)  # only atoms inside
    if simple:  # short list on one line
        return pad + "(" + " ".join(_fmt_atom(c) for c in node) + ")"  # e.g. (at 10 20 0)
    head = []  # leading atoms on the first line
    rest = []  # child lists on their own lines
    for child in node:  # split children
        if isinstance(child, list) or rest:  # once a list appears, the rest go below
            rest.append(child)  # below
        else:  # still leading atoms
            head.append(child)  # first line
    lines = [pad + "(" + " ".join(_fmt_atom(c) for c in head)]  # first line
    for child in rest:  # each child
        if isinstance(child, list):  # nested list
            lines.append(dump(child, indent + 1))  # indented
        else:  # stray atom after lists
            lines.append("\t" * (indent + 1) + _fmt_atom(child))  # indented atom
    lines.append(pad + ")")  # closing bracket
    return "\n".join(lines)  # finished text


def head(node: Node) -> str | None:  # first word of a list, e.g. "symbol"
    return str(node[0]) if isinstance(node, list) and node and isinstance(node[0], Sym) else None  # or None


def find(node: list, name: str) -> list | None:  # first direct child list called name
    for child in node:  # each child
        if head(child) == name:  # match
            return child  # found
    return None  # none


def find_all(node: list, name: str) -> list[list]:  # every direct child list called name
    return [c for c in node if head(c) == name]  # filtered children


def value(node: list, name: str, default=None):  # second item of child list name, e.g. (uuid "...") -> "..."
    child = find(node, name)  # the child
    return child[1] if child and len(child) > 1 else default  # its value


def prop(node: list, key: str, default: str = "") -> str:  # KiCad (property "Reference" "R1" ...) value
    for child in find_all(node, "property"):  # each property
        if len(child) > 2 and child[1] == key:  # matching key
            return child[2]  # its value
    return default  # not set


def set_prop(node: list, key: str, new_value: str) -> bool:  # change a property value in place
    for child in find_all(node, "property"):  # each property
        if len(child) > 2 and child[1] == key:  # matching key
            child[2] = new_value  # change it
            return True  # done
    return False  # no such property
