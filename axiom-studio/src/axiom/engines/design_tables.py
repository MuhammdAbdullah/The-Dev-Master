"""Design tables: a CSV-like grid with one row per configuration and one column per global variable. Importing a table creates or updates the configurations (their `variables` overrides); exporting writes the same grid back. The first column is the configuration name; an empty cell means "use the variable's own value"."""  # module purpose

from __future__ import annotations  # modern hints

import csv  # reading and writing
import io  # text buffers

from . import equations as eq  # variables
from .configurations import BASE, ConfigSet, Configuration  # variants

LIMITS = ("A design table sets global variables per configuration (numbers or expressions that may use other variables). It does not add or remove features: use the configuration dialog for suppress states. "
          "The whole table is checked before anything is changed, so one bad cell leaves the configurations as they were.")  # honest limits


class TableError(eq.EquationError):  # the table is wrong; the message names the row and column
    pass


def parse_table(text: str) -> tuple[list[str], list[tuple[str, dict[str, str]]]]:  # (variable columns, [(configuration name, {variable: cell})]); empty cells are left out
    text = text.strip("﻿")  # byte order mark
    if not text.strip():  # nothing
        raise TableError("The design table is empty")  # clear error
    try:  # guess the separator
        dialect = csv.Sniffer().sniff(text.splitlines()[0], delimiters=",;\t")  # header decides
    except csv.Error:  # one column
        dialect = csv.excel  # default
    rows = [r for r in csv.reader(io.StringIO(text), dialect) if any(c.strip() for c in r)]  # no blank lines
    head = [c.strip() for c in rows[0]]  # header
    if len(head) < 2:  # needs a variable column
        raise TableError("The design table needs a first column with configuration names and at least one variable column")  # clear error
    cols = head[1:]  # variable names
    if len(set(cols)) != len(cols):  # repeated column
        raise TableError("A variable appears in two columns")  # clear error
    out: list[tuple[str, dict[str, str]]] = []  # result
    seen: set[str] = set()  # names so far
    for ln, r in enumerate(rows[1:], start=2):  # each data row
        name = r[0].strip()  # configuration
        if not name:  # unnamed
            raise TableError(f"Row {ln}: the configuration name is empty")  # clear error
        if name == BASE:  # reserved
            raise TableError(f"Row {ln}: '{BASE}' is the base part and cannot be a table row")  # clear error
        if name in seen:  # twice
            raise TableError(f"Row {ln}: configuration '{name}' appears twice")  # clear error
        seen.add(name)  # keep
        if len(r) > len(head):  # too many cells
            raise TableError(f"Row {ln} ('{name}'): {len(r)} cells but the header has {len(head)} columns")  # clear error
        cells = {c: v.strip() for c, v in zip(cols, r[1:]) if v.strip()}  # filled cells
        out.append((name, cells))  # keep
    if not out:  # header only
        raise TableError("The design table has a header but no rows")  # clear error
    return cols, out  # parsed


def parse_lookup_table(name: str, text: str) -> eq.LookupTable:  # a two-column x,y grid (header row optional) as a lookup table for table(name, x)
    text = text.strip("﻿")  # byte order mark
    rows = [r for r in csv.reader(io.StringIO(text), csv.excel if "	" not in text and ";" not in text else csv.excel_tab if "	" in text else csv.excel) if any(c.strip() for c in r)]  # no blank lines
    if rows and not _is_number(rows[0][0]):  # header
        rows = rows[1:]  # skip it
    xs: list[float] = []  # x column
    ys: list[float] = []  # y column
    for ln, r in enumerate(rows, start=1):  # each data row
        if len(r) < 2 or not _is_number(r[0]) or not _is_number(r[1]):  # not a pair
            raise TableError(f"Lookup table '{name}', row {ln}: expected two numbers (x, y)")  # clear error
        xs.append(float(r[0])); ys.append(float(r[1]))  # keep
    t = eq.LookupTable(name, xs, ys)  # record
    try:  # same checks as a saved table
        t.check()  # name, count, order
    except eq.EquationError as exc:  # re-raise as a table error
        raise TableError(str(exc)) from None  # clear error
    return t  # table


def tables_to_text(tables: list) -> str:  # all lookup tables as editable text: a [name] line, then x,y rows
    out: list[str] = []  # lines
    for t in tables:  # each
        out.append(f"[{t.name}]")  # header
        out += [f"{x:g},{y:g}" for x, y in zip(t.xs, t.ys)]  # rows
        out.append("")  # blank line between tables
    return "\n".join(out).strip() + ("\n" if out else "")  # text


def parse_tables_text(text: str) -> list[eq.LookupTable]:  # the text written by tables_to_text (raises TableError naming the table)
    blocks: list[tuple[str, list[str]]] = []  # (name, lines)
    for raw in text.splitlines():  # each line
        line = raw.strip()  # tidy
        if not line:  # blank
            continue  # skip
        if line.startswith("[") and line.endswith("]"):  # a new table
            blocks.append((line[1:-1].strip(), []))  # start
        elif blocks:  # a row
            blocks[-1][1].append(line)  # keep
        else:  # before any header
            raise TableError("Lookup tables start with a line like [speed_curve]")  # clear error
    return [parse_lookup_table(n, "\n".join(rows)) for n, rows in blocks]  # tables


def _is_number(text: str) -> bool:  # a cell that is a number
    try:  # parse
        float(text)  # try
        return True  # yes
    except ValueError:  # no
        return False  # no


def validate(eqs: eq.EquationSet, cols: list[str], rows: list[tuple[str, dict[str, str]]]) -> dict[str, dict[str, float]]:  # every row evaluated against the variables (raises TableError naming the row); returns {configuration: {variable: value}}
    for c in cols:  # known variables
        if eqs.find(c) is None:  # unknown
            raise TableError(f"Column '{c}' is not a global variable (variables: {', '.join(v.name for v in eqs.variables) or 'none'})")  # clear error
    out: dict[str, dict[str, float]] = {}  # values per row
    for name, cells in rows:  # each row
        try:  # explain the row
            out[name] = eqs.values(cells)  # evaluate with the row's overrides
        except eq.EquationError as exc:  # bad cell, cycle, domain error
            raise TableError(f"Configuration '{name}': {exc}") from None  # name the row
    return out  # values


def apply_table(cs: ConfigSet, eqs: eq.EquationSet, text: str) -> list[str]:  # create or update configurations from a table; returns their names. Nothing changes when any row is invalid. Existing rows keep their parameter and suppress overrides.
    cols, rows = parse_table(text)  # read
    validate(eqs, cols, rows)  # check everything first
    names: list[str] = []  # touched
    for name, cells in rows:  # each row
        c = cs.find(name)  # existing?
        if c is None:  # new
            c = Configuration(name)  # make it
            cs.configs.append(c)  # keep
        c.variables = dict(cells)  # the table owns the variables of its rows
        names.append(name)  # touched
    return names  # list


def to_csv(cs: ConfigSet, eqs: eq.EquationSet) -> str:  # the grid for every configuration that sets a variable
    used = [v.name for v in eqs.variables if any(v.name in c.variables for c in cs.configs)]  # columns in variable order
    buf = io.StringIO()  # text
    w = csv.writer(buf, lineterminator="\n")  # writer
    w.writerow(["configuration"] + used)  # header
    for c in cs.configs:  # each variant
        if c.variables:  # only table rows
            w.writerow([c.name] + [c.variables.get(v, "") for v in used])  # row
    return buf.getvalue()  # text


def table_values(cs: ConfigSet, eqs: eq.EquationSet) -> dict[str, dict[str, float]]:  # computed value of every variable in every configuration (Default first), for display
    out = {BASE: eqs.values()}  # base part
    for c in cs.configs:  # each variant
        out[c.name] = eqs.values(c.variables)  # with its overrides
    return out  # values
