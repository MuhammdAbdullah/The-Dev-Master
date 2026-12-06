"""Global variables and equations for the feature part: named variables (width = 40, hole_d = width / 10) that drive feature numbers and sketch dimensions through expressions.

The evaluator is a small hand-written parser (no `eval`, no `ast`, no attribute access): numbers, names of other variables, + - * / % ** ^, parentheses, a fixed list of maths functions and the constants pi and e. A number may carry a length unit (40 mm, 2 cm, 1 m, 1.5 in) which converts it to millimetres. Variables may refer to each other in any order; a circular chain or an undefined name is reported with the names involved. Saved in cad/equations.json."""  # module purpose

from __future__ import annotations  # modern hints

import copy  # independent feature copies
import json  # saved file
import math  # functions
import re  # tokens
from dataclasses import dataclass, field  # records
from pathlib import Path  # paths

from .features import Feature, FeatureError  # feature record and the shared error type

FILE = "cad/equations.json"  # where it is saved inside the project
LIMITS = ("Every value is a plain number: lengths in mm, angles in degrees (sin, cos and tan take radians; use radians(x) to convert). Unit suffixes (mm, cm, m, in) only convert a number to mm; there is no unit checking. "
          "Expressions are limited to 400 characters and 40 nested levels. A linked sketch dimension drives the sketch (entity numbers or driving dimensions), then the sketch relations are solved again; a value the solver cannot satisfy is reported.")  # honest limits
MAX_LENGTH = 400  # characters per expression
MAX_DEPTH = 40  # nesting levels
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4}  # length units -> mm
CONSTANTS = {"pi": math.pi, "e": math.e}  # named constants
FUNCTIONS = {  # name -> (function, number of arguments or None for 1 or more)
    "sqrt": (math.sqrt, 1), "sin": (math.sin, 1), "cos": (math.cos, 1), "tan": (math.tan, 1),
    "asin": (math.asin, 1), "acos": (math.acos, 1), "atan": (math.atan, 1), "atan2": (math.atan2, 2),
    "abs": (abs, 1), "min": (min, None), "max": (max, None), "round": (round, 1), "floor": (math.floor, 1), "ceil": (math.ceil, 1),
    "radians": (math.radians, 1), "degrees": (math.degrees, 1), "exp": (math.exp, 1), "log": (math.log, 1), "log10": (math.log10, 1), "hypot": (math.hypot, 2),
}
RESERVED = set(CONSTANTS) | set(FUNCTIONS) | set(UNITS)  # cannot be variable names
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")  # a legal variable name
TOKEN_RE = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(\*\*|[-+*/%^(),]))")  # number | name | operator


class EquationError(FeatureError):  # a variable or expression is wrong; the message names it
    pass


# ---- parser ----------------------------------------------------------------------------
def _tokens(expr: str) -> list[tuple[str, object]]:  # ("num", value) ("name", text) ("op", text)
    if len(expr) > MAX_LENGTH:  # too long
        raise EquationError(f"The expression is longer than {MAX_LENGTH} characters")  # clear error
    out: list[tuple[str, object]] = []  # result
    pos = 0  # position
    text = expr.strip()  # tidy
    while pos < len(text):  # until the end
        m = TOKEN_RE.match(text, pos)  # next token
        if m is None or m.end() == pos:  # nothing fits
            raise EquationError(f"Unexpected character '{text[pos:].strip()[:1]}' in '{expr}'")  # clear error
        if m.group(1) is not None:  # number
            out.append(("num", float(m.group(1))))  # value
        elif m.group(2) is not None:  # name
            out.append(("name", m.group(2)))  # text
        else:  # operator
            out.append(("op", m.group(3)))  # text
        pos = m.end()  # advance
        while pos < len(text) and text[pos].isspace():  # trailing space
            pos += 1  # skip
    return out  # tokens


class _Parser:  # recursive descent: expr > term > unary > power > atom
    def __init__(self, expr: str) -> None:  # tokenise
        self.src = expr  # for messages
        self.t = _tokens(expr)  # tokens
        self.i = 0  # position
        self.depth = 0  # nesting

    def peek(self):  # next token or None
        return self.t[self.i] if self.i < len(self.t) else None  # token

    def take(self):  # consume one
        tok = self.peek()  # next
        self.i += 1  # advance
        return tok  # token

    def op(self, *ops) -> str | None:  # consume an operator from a set
        tok = self.peek()  # next
        if tok is not None and tok[0] == "op" and tok[1] in ops:  # matches
            self.i += 1  # consume
            return tok[1]  # which
        return None  # no

    def parse(self):  # whole expression
        if not self.t:  # empty
            raise EquationError("The expression is empty")  # clear error
        node = self.expr()  # tree
        if self.peek() is not None:  # left-overs
            raise EquationError(f"Unexpected '{self.peek()[1]}' in '{self.src}' (write * between two values)")  # clear error
        return node  # tree

    def enter(self) -> None:  # nesting guard
        self.depth += 1  # deeper
        if self.depth > MAX_DEPTH:  # too deep
            raise EquationError(f"The expression is nested deeper than {MAX_DEPTH} levels")  # clear error

    def expr(self):  # + and -
        node = self.term()  # first
        while (o := self.op("+", "-")):  # more
            node = ("bin", o, node, self.term())  # combine
        return node  # tree

    def term(self):  # * / %
        node = self.unary()  # first
        while (o := self.op("*", "/", "%")):  # more
            node = ("bin", o, node, self.unary())  # combine
        return node  # tree

    def unary(self):  # sign
        self.enter()  # guard
        try:  # leave on exit
            if (o := self.op("-", "+")):  # sign
                inner = self.unary()  # operand
                return ("neg", inner) if o == "-" else inner  # negate
            return self.power()  # no sign
        finally:  # leave
            self.depth -= 1  # up

    def power(self):  # ** (right associative, binds tighter than a sign on its left: -2**2 = -4)
        base = self.atom()  # base
        if self.op("**", "^"):  # exponent
            return ("bin", "**", base, self.unary())  # right side may carry a sign
        return base  # no power

    def atom(self):  # number, name, call, parentheses
        tok = self.take()  # next
        if tok is None:  # ran out
            raise EquationError(f"'{self.src}' ends too early")  # clear error
        kind, val = tok  # parts
        if kind == "num":  # number with optional unit
            nxt = self.peek()  # unit?
            if nxt is not None and nxt[0] == "name":  # a word right after a number
                if nxt[1] not in UNITS:  # unknown unit
                    raise EquationError(f"Unknown unit '{nxt[1]}' after {val:g} in '{self.src}' (units: {', '.join(UNITS)}; write * to multiply by a variable)")  # clear error
                self.i += 1  # consume
                return ("num", val * UNITS[nxt[1]])  # in mm
            return ("num", val)  # plain
        if kind == "name":  # variable, constant or function
            if self.peek() == ("op", "("):  # call
                self.i += 1  # (
                if val not in FUNCTIONS:  # unknown
                    raise EquationError(f"Unknown function '{val}' in '{self.src}' (available: {', '.join(sorted(FUNCTIONS))})")  # clear error
                args = []  # arguments
                self.enter()  # guard
                if self.peek() != ("op", ")"):  # some
                    args.append(self.expr())  # first
                    while self.op(","):  # more
                        args.append(self.expr())  # next
                self.depth -= 1  # up
                if not self.op(")"):  # unclosed
                    raise EquationError(f"Missing ')' after {val}( in '{self.src}'")  # clear error
                _fn, n = FUNCTIONS[val]  # arity
                if (n is None and not args) or (n is not None and len(args) != n):  # wrong count
                    raise EquationError(f"{val}() takes {'at least 1' if n is None else n} argument(s), got {len(args)} in '{self.src}'")  # clear error
                return ("call", val, args)  # node
            if val in CONSTANTS:  # pi, e
                return ("num", CONSTANTS[val])  # value
            if val in UNITS:  # a bare unit
                raise EquationError(f"'{val}' is a unit; write a number before it (for example 2 {val})")  # clear error
            return ("var", val)  # variable
        if val == "(":  # group
            self.enter()  # guard
            node = self.expr()  # inside
            self.depth -= 1  # up
            if not self.op(")"):  # unclosed
                raise EquationError(f"Missing ')' in '{self.src}'")  # clear error
            return node  # tree
        raise EquationError(f"Unexpected '{val}' in '{self.src}'")  # clear error


def parse(expr: str):  # expression tree (raises EquationError)
    return _Parser(str(expr)).parse()  # parse


def names_in(expr: str) -> set[str]:  # variables an expression refers to
    out: set[str] = set()  # result

    def walk(n) -> None:  # each node
        if n[0] == "var":  # variable
            out.add(n[1])  # keep
        elif n[0] == "neg":  # sign
            walk(n[1])  # inside
        elif n[0] == "bin":  # operator
            walk(n[2]); walk(n[3])  # both sides
        elif n[0] == "call":  # function
            for a in n[2]:  # arguments
                walk(a)  # each
    walk(parse(expr))  # go
    return out  # names


def _eval(n, env) -> float:  # evaluate a tree; env(name) gives a variable's value
    k = n[0]  # node kind
    if k == "num":  # number
        return n[1]  # value
    if k == "var":  # variable
        return env(n[1])  # look up
    if k == "neg":  # sign
        return -_eval(n[1], env)  # negate
    if k == "bin":  # operator
        a, b = _eval(n[2], env), _eval(n[3], env)  # operands
        o = n[1]  # operator
        if o == "+":
            return a + b  # sum
        if o == "-":
            return a - b  # difference
        if o == "*":
            return a * b  # product
        if o in ("/", "%"):  # division
            if b == 0:  # not allowed
                raise EquationError("Division by zero")  # clear error
            return a / b if o == "/" else math.fmod(a, b)  # quotient or remainder
        if abs(b) > 400 and abs(a) > 1:  # runaway power
            raise EquationError("The power is too large")  # clear error
        try:  # complex results are not numbers
            r = a ** b  # power
        except (OverflowError, ZeroDivisionError) as exc:  # too large or 0 ** negative
            raise EquationError(f"The power {a:g} ** {b:g} is not defined ({exc})") from None  # clear error
        if isinstance(r, complex):  # negative base, fractional exponent
            raise EquationError(f"The power {a:g} ** {b:g} is not a real number")  # clear error
        return r  # result
    fn, args = FUNCTIONS[n[1]][0], [_eval(a, env) for a in n[2]]  # function call
    try:  # domain errors
        return float(fn(*args))  # result
    except (ValueError, OverflowError, ZeroDivisionError) as exc:  # sqrt(-1) and the like
        raise EquationError(f"{n[1]}({', '.join(f'{a:g}' for a in args)}) is not defined ({exc})") from None  # clear error


def evaluate_expr(expr, values: dict[str, float] | None = None) -> float:  # one expression with known variable values
    if isinstance(expr, (int, float)) and not isinstance(expr, bool):  # already a number
        return float(expr)  # as is
    vals = values or {}  # variables

    def env(name: str) -> float:  # lookup
        if name not in vals:  # unknown
            raise EquationError(f"'{name}' is not defined (known variables: {', '.join(sorted(vals)) or 'none'})")  # clear error
        return vals[name]  # value
    out = _eval(parse(str(expr)), env)  # run
    if not math.isfinite(out):  # inf or nan
        raise EquationError(f"'{expr}' is not a finite number")  # clear error
    return float(out)  # number


# ---- variable sets ---------------------------------------------------------------------
@dataclass  # plain record
class Variable:  # one global variable
    name: str  # identifier
    expr: str  # number or expression, as typed
    comment: str = ""  # free note


@dataclass  # plain record
class Link:  # a feature number or sketch number driven by an expression
    feature: str  # feature name
    param: str  # "depth", or "sketch.e3.c" (entity 3, number c), "sketch.r0" (driving dimension 0), "sketch_b..." for the second sketch
    expr: str  # expression


@dataclass  # plain record
class EquationSet:  # all variables and links of the part
    variables: list[Variable] = field(default_factory=list)  # in the order typed
    links: list[Link] = field(default_factory=list)  # feature numbers driven by expressions

    def find(self, name: str) -> Variable | None:  # variable by name
        return next((v for v in self.variables if v.name == name), None)  # match

    def check(self) -> None:  # names legal and unique, every expression parses and refers to known variables, no cycles (raises EquationError)
        seen: set[str] = set()  # names so far
        for v in self.variables:  # each
            check_name(v.name)  # legal
            if v.name in seen:  # twice
                raise EquationError(f"Variable '{v.name}' is defined twice")  # clear error
            seen.add(v.name)  # keep
        self.values()  # evaluating finds undefined names and cycles
        for ln in self.links:  # each link
            parse(ln.expr)  # syntax

    def values(self, overrides: dict | None = None) -> dict[str, float]:  # value of every variable; overrides (name -> number or expression) replace the typed expression, as configurations do
        exprs = {v.name: str(v.expr) for v in self.variables}  # typed
        for name, ex in (overrides or {}).items():  # configuration overrides
            if name not in exprs:  # unknown
                raise EquationError(f"Configuration sets '{name}', which is not a variable")  # clear error
            exprs[name] = str(ex)  # replace
        done: dict[str, float] = {}  # values so far
        stack: list[str] = []  # names being evaluated (for cycles)

        def value(name: str) -> float:  # one variable
            if name in done:  # known
                return done[name]  # value
            if name not in exprs:  # undefined
                raise EquationError(f"'{name}' is not defined (known variables: {', '.join(exprs) or 'none'})")  # clear error
            if name in stack:  # loop
                loop = stack[stack.index(name):] + [name]  # the cycle
                raise EquationError("Circular reference: " + " -> ".join(loop))  # clear error
            stack.append(name)  # in progress
            try:  # explain the failing variable
                done[name] = evaluate_expr_with(exprs[name], value)  # compute
            except EquationError as exc:  # add the variable
                msg = str(exc)  # text
                if msg.startswith(("Circular reference", "Variable '")):  # already says where
                    raise  # unchanged
                raise EquationError(f"Variable '{name}' = {exprs[name]}: {msg}") from None  # name it
            finally:  # leave
                stack.pop()  # done
            return done[name]  # value
        for v in self.variables:  # all, in typed order
            value(v.name)  # evaluate
        return done  # values

    def order(self) -> list[str]:  # names in dependency order (what depends on what is evaluated after it)
        exprs = {v.name: v.expr for v in self.variables}  # typed
        out: list[str] = []  # result
        seen: set[str] = set()  # visited

        def visit(n: str) -> None:  # depth first
            if n in seen or n not in exprs:  # done or unknown
                return  # skip
            seen.add(n)  # mark
            for d in sorted(names_in(str(exprs[n]))):  # dependencies first
                visit(d)  # them
            out.append(n)  # then it
        for v in self.variables:  # each
            visit(v.name)  # go
        return out  # order

    def dependents(self, name: str) -> list[str]:  # variables and links that use a variable (directly)
        out = [v.name for v in self.variables if name in names_in(str(v.expr))]  # variables
        out += [f"{ln.feature}.{ln.param}" for ln in self.links if name in names_in(ln.expr)]  # links
        return out  # list

    def to_dict(self) -> dict:  # for saving
        return {"variables": [{"name": v.name, "expr": v.expr, **({"comment": v.comment} if v.comment else {})} for v in self.variables],
                "links": [{"feature": ln.feature, "param": ln.param, "expr": ln.expr} for ln in self.links]}  # plain data


def evaluate_expr_with(expr: str, lookup) -> float:  # evaluate with a function that gives variable values (lets the caller detect cycles)
    out = _eval(parse(expr), lookup)  # run
    if not math.isfinite(out):  # inf or nan
        raise EquationError(f"'{expr}' is not a finite number")  # clear error
    return float(out)  # number


def check_name(name: str) -> None:  # a legal variable name
    if not NAME_RE.match(name or ""):  # shape
        raise EquationError(f"'{name}' is not a valid variable name (letters, digits and _, not starting with a digit)")  # clear error
    if name in RESERVED:  # taken
        raise EquationError(f"'{name}' is reserved (constants, functions and units cannot be variable names)")  # clear error


# ---- applying to features ---------------------------------------------------------------
def _set_path(ft: Feature, param: str, value: float) -> None:  # write one driven number into a copied feature
    parts = param.split(".")  # path
    if len(parts) == 1:  # top-level number
        if param not in ft.p or isinstance(ft.p[param], bool) or not isinstance(ft.p[param], (int, float)):  # must exist
            raise EquationError(f"{ft.name}: '{param}' is not a number parameter of this feature")  # clear error
        ft.p[param] = int(round(value)) if isinstance(ft.p[param], int) and abs(value - round(value)) < 1e-9 else float(value)  # keep ints as ints
        return  # done
    key = parts[0]  # "sketch" or "sketch_b"
    if key not in ft.p or not isinstance(ft.p[key], dict):  # no such sketch
        raise EquationError(f"{ft.name}: this feature has no '{key}'")  # clear error
    sk = ft.p[key]  # sketch data
    if len(parts) == 3 and parts[1].startswith("e") and parts[2] in ("a", "b", "c", "d", "e"):  # entity number
        ent = next((e for e in sk["entities"] if e["id"] == int(parts[1][1:])), None)  # find it
        if ent is None:  # gone
            raise EquationError(f"{ft.name}: sketch '{sk.get('name', key)}' has no entity {parts[1][1:]}")  # clear error
        ent[parts[2]] = float(value)  # set
        return  # done
    if len(parts) == 2 and parts[1].startswith("r") and parts[1][1:].isdigit():  # driving dimension by position in the relation list
        idx = int(parts[1][1:])  # which
        rels = sk.get("relations", [])  # relations
        if idx >= len(rels) or "value" not in rels[idx]:  # not a dimension
            raise EquationError(f"{ft.name}: sketch '{sk.get('name', key)}' relation {idx} is not a driving dimension")  # clear error
        if value <= 0:  # dimensions must be positive
            raise EquationError(f"{ft.name}: a driving dimension must be greater than zero (got {value:g})")  # clear error
        rels[idx]["value"] = float(value)  # set
        return  # done
    raise EquationError(f"{ft.name}: '{param}' is not a parameter path (use depth, sketch.e3.c or sketch.r0)")  # clear error


def apply(features: list[Feature], eqs: EquationSet | None, overrides: dict | None = None) -> list[Feature]:  # the feature list as the variables see it: copies with the driven numbers written in (the stored features are untouched)
    if eqs is None or (not eqs.links and not overrides):  # nothing to drive
        return features  # as is
    values = eqs.values(overrides)  # all variables
    if not eqs.links:  # variables only matter through links
        return features  # as is
    out = [Feature(f.kind, f.name, copy.deepcopy(f.p), f.suppressed) for f in features]  # copies
    by_name = {f.name: f for f in out}  # lookup
    touched: set[tuple[str, str]] = set()  # (feature, sketch key) that need solving again
    for ln in eqs.links:  # each link
        ft = by_name.get(ln.feature)  # its feature
        if ft is None:  # deleted feature
            raise EquationError(f"Link '{ln.feature}.{ln.param}' refers to a feature that does not exist")  # clear error
        try:  # explain which link
            _set_path(ft, ln.param, evaluate_expr(ln.expr, values))  # write
        except EquationError as exc:  # name the link
            msg = str(exc)  # text
            raise EquationError(msg if msg.startswith(ft.name) else f"{ft.name}.{ln.param} = {ln.expr}: {msg}") from None  # clear error
        if "." in ln.param:  # a sketch number
            touched.add((ft.name, ln.param.split(".")[0]))  # needs solving
    for fname, key in sorted(touched):  # re-solve driven sketches
        ft = by_name[fname]  # feature
        from .sketch import Sketch  # sketch model
        sk = Sketch.from_dict(ft.p[key])  # rebuild
        if sk.relations:  # relations hold the shape together
            res = sk.solve()  # solve
            if not res.ok:  # conflict
                raise EquationError(f"{fname}: the variables make sketch '{sk.name}' impossible to solve ({res.message})")  # clear error
        ft.p[key] = sk.to_dict()  # back
    return out  # driven copies


def link_targets(ft: Feature) -> list[str]:  # parameters of a feature that can be driven (for the dialog)
    out = [k for k, v in ft.p.items() if isinstance(v, (int, float)) and not isinstance(v, bool)]  # plain numbers
    for key in ("sketch", "sketch_b"):  # sketches stored in the feature
        sk = ft.p.get(key)  # data
        if not isinstance(sk, dict):  # none
            continue  # next
        for e in sk.get("entities", []):  # each entity
            letters = {"line": "abcd", "rect": "abcd", "circle": "abc", "arc": "abcde"}.get(e["kind"], "")  # numbers that mean something
            out += [f"{key}.e{e['id']}.{c}" for c in letters]  # paths
        out += [f"{key}.r{i}" for i, r in enumerate(sk.get("relations", [])) if "value" in r]  # driving dimensions
    return out  # paths


# ---- files ---------------------------------------------------------------------------------
def save(path: Path, eqs: EquationSet) -> None:  # write cad/equations.json
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps(eqs.to_dict(), indent=2), encoding="utf-8")  # save


def load(path: Path) -> EquationSet:  # read it; a missing or damaged file means no equations
    try:  # read
        d = json.loads(path.read_text(encoding="utf-8"))  # parse
        return EquationSet([Variable(str(v["name"]), str(v["expr"]), str(v.get("comment", ""))) for v in d.get("variables", [])],
                           [Link(str(x["feature"]), str(x["param"]), str(x["expr"])) for x in d.get("links", [])])  # records
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # missing or broken
        return EquationSet()  # none
