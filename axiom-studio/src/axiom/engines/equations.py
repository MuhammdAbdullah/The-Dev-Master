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
LIMITS = ("Numbers are plain (lengths in mm, angles in degrees, mass in g) unless they carry a unit. Units (mm, cm, m, in, ft, deg, rad, g, kg) convert to those base units, and the evaluator tracks dimensions (length, angle, mass) through + - * / ** and the functions, so 10 mm + 5 deg is an error. "
          "A bare number takes the dimension of whatever it is added to (width = 40 means 40 mm in a length field). Only length, angle and mass are tracked: other physical dimensions (time, force) have no units here, and a bare number is never checked against a unit. "
          "sin, cos and tan take radians for a bare number and convert an angle that carries deg or rad; inverse functions return radians. "
          "if(condition, a, b), comparisons (> < >= <= == !=) and and / or / not give 1 or 0; interp(x, x0, y0, x1, y1, ...) and table(name, x) interpolate linearly and refuse to extrapolate. "
          "Expressions are limited to 400 characters and 40 nested levels. A linked sketch dimension drives the sketch (entity numbers or driving dimensions), then the sketch relations are solved again; a value the solver cannot satisfy is reported.")  # honest limits
MAX_LENGTH = 400  # characters per expression
MAX_DEPTH = 40  # nesting levels
LENGTH, ANGLE, MASS = (1, 0, 0), (0, 1, 0), (0, 0, 1)  # dimension vectors: exponents of (length, angle, mass)
NONE_DIM = (0, 0, 0)  # dimensionless
UNIT_DEFS = {"mm": (1.0, LENGTH), "cm": (10.0, LENGTH), "m": (1000.0, LENGTH), "in": (25.4, LENGTH), "ft": (304.8, LENGTH),
             "deg": (1.0, ANGLE), "rad": (180.0 / math.pi, ANGLE), "g": (1.0, MASS), "kg": (1000.0, MASS)}  # unit -> (factor to the base unit, dimension)
UNITS = {k: v[0] for k, v in UNIT_DEFS.items() if k not in ("g", "kg")}  # reserved unit words (g and kg stay usable as variable names; they are units only right after a number)
CONSTANTS = {"pi": math.pi, "e": math.e}  # named constants
FUNCTIONS = {  # name -> (function, number of arguments or None for 1 or more)
    "sqrt": (math.sqrt, 1), "sin": (math.sin, 1), "cos": (math.cos, 1), "tan": (math.tan, 1),
    "asin": (math.asin, 1), "acos": (math.acos, 1), "atan": (math.atan, 1), "atan2": (math.atan2, 2),
    "abs": (abs, 1), "min": (min, None), "max": (max, None), "round": (round, 1), "floor": (math.floor, 1), "ceil": (math.ceil, 1),
    "radians": (math.radians, 1), "degrees": (math.degrees, 1), "exp": (math.exp, 1), "log": (math.log, 1), "log10": (math.log10, 1), "hypot": (math.hypot, 2),
}
SPECIAL = {"if", "interp", "table"}  # functions with their own evaluation
KEYWORDS = {"and", "or", "not"}  # logic words
RESERVED = set(CONSTANTS) | set(FUNCTIONS) | set(UNITS) | SPECIAL | KEYWORDS  # cannot be variable names
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")  # a legal variable name
TOKEN_RE = re.compile(r"\s*(?:(\d+\.?\d*(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)|([A-Za-z_][A-Za-z0-9_]*)|(\*\*|>=|<=|==|!=|[-+*/%^(),<>]))")  # number | name | operator
COMPARE = (">", "<", ">=", "<=", "==", "!=")  # comparison operators


class EquationError(FeatureError):  # a variable or expression is wrong; the message names it
    pass


# ---- quantities: a number with a dimension --------------------------------------------------
# A quantity is (value, dim). dim is None for a bare number (it takes the dimension of what it meets) or a tuple of exponents (length, angle, mass).
def dim_name(d) -> str:  # words for a dimension: "length", "angle", "length^2", "dimensionless"
    if d is None or d == NONE_DIM:  # nothing
        return "dimensionless"  # plain
    parts = []  # terms
    for n, k in zip(("length", "angle", "mass"), d):  # each base dimension
        if k:  # present
            parts.append(n if k == 1 else f"{n}^{k}")  # term
    return "*".join(parts)  # joined


def dim_unit(d) -> str:  # the unit the stored number is in ("mm", "deg", "g", "mm^2", "")
    if d is None or d == NONE_DIM:  # nothing
        return ""  # no unit
    parts = []  # terms
    for u, k in zip(("mm", "deg", "g"), d):  # each base unit
        if k:  # present
            parts.append(u if k == 1 else f"{u}^{k}")  # term
    return "*".join(parts)  # joined


def _same_dim(a, b, what: str):  # the dimension of a sum or comparison; a bare number takes the other's
    if a is None:  # bare
        return b  # other
    if b is None or a == b:  # bare or equal
        return a  # same
    raise EquationError(f"Cannot {what} {dim_name(a)} ({dim_unit(a) or 'plain number'}) and {dim_name(b)} ({dim_unit(b) or 'plain number'})")  # clear error


def _mul_dim(a, b, sign: int = 1):  # dimension of a product (sign 1) or quotient (sign -1)
    if a is None and b is None:  # both bare
        return None  # bare
    a, b = a or NONE_DIM, b or NONE_DIM  # missing means no dimension
    return tuple(x + sign * y for x, y in zip(a, b))  # exponents add


def _need_plain(q, what: str) -> float:  # a dimensionless number for a function (bare or a ratio)
    if q[1] not in (None, NONE_DIM):  # has a dimension
        raise EquationError(f"{what} needs a plain number but got {dim_name(q[1])} ({dim_unit(q[1])})")  # clear error
    return q[0]  # value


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


class _Parser:  # recursive descent: logic > comparison > sum > term > unary > power > atom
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

    def word(self, w: str) -> bool:  # consume a logic word
        if self.peek() == ("name", w):  # matches
            self.i += 1  # consume
            return True  # yes
        return False  # no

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

    def expr(self):  # or
        node = self.and_()  # first
        while self.word("or"):  # more
            node = ("bin", "or", node, self.and_())  # combine
        return node  # tree

    def and_(self):  # and
        node = self.not_()  # first
        while self.word("and"):  # more
            node = ("bin", "and", node, self.not_())  # combine
        return node  # tree

    def not_(self):  # not
        if self.word("not"):  # negation
            self.enter()  # guard
            try:  # leave on exit
                return ("not", self.not_())  # node
            finally:  # leave
                self.depth -= 1  # up
        return self.compare()  # comparison

    def compare(self):  # > < >= <= == !=
        node = self.sum_()  # left
        o = self.op(*COMPARE)  # operator
        if o:  # present
            node = ("bin", o, node, self.sum_())  # compare
        return node  # tree

    def sum_(self):  # + and -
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

    def args(self, val: str) -> list:  # the arguments of a call after its "("
        out = []  # arguments
        self.enter()  # guard
        if self.peek() != ("op", ")"):  # some
            out.append(self.expr())  # first
            while self.op(","):  # more
                out.append(self.expr())  # next
        self.depth -= 1  # up
        if not self.op(")"):  # unclosed
            raise EquationError(f"Missing ')' after {val}( in '{self.src}'")  # clear error
        return out  # list

    def with_unit(self, val: float):  # a number node; a unit word right after it converts it (and, or, not are logic words, not units)
        nxt = self.peek()  # unit?
        if nxt is not None and nxt[0] == "name" and nxt[1] not in KEYWORDS:  # a word right after a number
            if nxt[1] not in UNIT_DEFS:  # unknown unit
                raise EquationError(f"Unknown unit '{nxt[1]}' after {val:g} in '{self.src}' (units: {', '.join(UNIT_DEFS)}; write * to multiply by a variable)")  # clear error
            self.i += 1  # consume
            factor, dim = UNIT_DEFS[nxt[1]]  # conversion
            return ("num", val * factor, dim)  # in mm, degrees or g
        return ("num", val, None)  # plain

    def atom(self):  # number, name, call, parentheses
        tok = self.take()  # next
        if tok is None:  # ran out
            raise EquationError(f"'{self.src}' ends too early")  # clear error
        kind, val = tok  # parts
        if kind == "num":  # number with optional unit
            return self.with_unit(val)  # number node
        if kind == "name":  # variable, constant or function
            if self.peek() == ("op", "("):  # call
                self.i += 1  # (
                if val == "table":  # table(name, x): the name is a bare word
                    nm = self.take()  # table name
                    if nm is None or nm[0] != "name" or not self.op(","):  # shape
                        raise EquationError(f"table() takes a table name and a value, like table(speed_curve, rpm) in '{self.src}'")  # clear error
                    x = self.expr()  # value
                    if not self.op(")"):  # close
                        raise EquationError(f"Missing ')' after table( in '{self.src}'")  # clear error
                    return ("table", nm[1], x)  # node
                if val == "if":  # conditional
                    args = self.args(val)  # arguments
                    if len(args) != 3:  # wrong count
                        raise EquationError(f"if() takes 3 arguments (condition, value if true, value if false), got {len(args)} in '{self.src}'")  # clear error
                    return ("if", args[0], args[1], args[2])  # node
                if val == "interp":  # inline table
                    args = self.args(val)  # arguments
                    if len(args) < 5 or len(args) % 2 == 0:  # interp(x, x0, y0, x1, y1, ...)
                        raise EquationError(f"interp() takes x and at least two (x, y) pairs, got {len(args)} arguments in '{self.src}'")  # clear error
                    return ("interp", args)  # node
                if val not in FUNCTIONS:  # unknown
                    raise EquationError(f"Unknown function '{val}' in '{self.src}' (available: {', '.join(sorted(set(FUNCTIONS) | SPECIAL))})")  # clear error
                args = self.args(val)  # arguments
                _fn, n = FUNCTIONS[val]  # arity
                if (n is None and not args) or (n is not None and len(args) != n):  # wrong count
                    raise EquationError(f"{val}() takes {'at least 1' if n is None else n} argument(s), got {len(args)} in '{self.src}'")  # clear error
                return ("call", val, args)  # node
            if val in CONSTANTS:  # pi, e (pi rad is half a turn)
                return self.with_unit(CONSTANTS[val]) if self.peek() in (("name", "rad"), ("name", "deg")) else ("num", CONSTANTS[val], None)  # value
            if val in UNITS:  # a bare unit
                raise EquationError(f"'{val}' is a unit; write a number before it (for example 2 {val})")  # clear error
            if val in KEYWORDS or val in SPECIAL:  # a word with a meaning
                raise EquationError(f"'{val}' cannot be used here in '{self.src}'")  # clear error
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
        k = n[0]  # kind
        if k == "var":  # variable
            out.add(n[1])  # keep
        elif k in ("neg", "not"):  # sign
            walk(n[1])  # inside
        elif k == "bin":  # operator
            walk(n[2]); walk(n[3])  # both sides
        elif k == "call":  # function
            for a in n[2]:  # arguments
                walk(a)  # each
        elif k == "if":  # conditional
            for a in n[1:]:  # all three
                walk(a)  # each
        elif k == "interp":  # interpolation
            for a in n[1]:  # arguments
                walk(a)  # each
        elif k == "table":  # lookup table
            walk(n[2])  # its argument
    walk(parse(expr))  # go
    return out  # names


def tables_in(expr: str) -> set[str]:  # lookup tables an expression refers to
    out: set[str] = set()  # result

    def walk(n) -> None:  # each node
        if not isinstance(n, tuple):  # a list of arguments or a leaf
            for a in (n if isinstance(n, list) else []):  # arguments
                walk(a)  # each
            return  # done
        if n[0] == "table":  # lookup
            out.add(n[1])  # keep
            walk(n[2])  # inside
        elif n[0] in ("neg", "not"):  # sign
            walk(n[1])  # inside
        elif n[0] == "bin":  # operator
            walk(n[2]); walk(n[3])  # both sides
        elif n[0] == "call":  # function
            walk(n[2])  # arguments
        elif n[0] == "if":  # conditional
            for a in n[1:]:  # all
                walk(a)  # each
        elif n[0] == "interp":  # interpolation
            walk(n[1])  # arguments
    walk(parse(expr))  # go
    return out  # names


def _lerp(x: float, pts: list[tuple[float, float]], what: str) -> float:  # linear interpolation in a list of (x, y) sorted by x; no extrapolation
    pts = sorted(pts)  # by x
    for (xa, _ya), (xb, _yb) in zip(pts, pts[1:]):  # each pair
        if xa == xb:  # not a function
            raise EquationError(f"{what}: x = {xa:g} appears twice")  # clear error
    if x < pts[0][0] - 1e-12 or x > pts[-1][0] + 1e-12:  # outside
        raise EquationError(f"{what}: {x:g} is outside the table range {pts[0][0]:g} to {pts[-1][0]:g} (no extrapolation)")  # clear error
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):  # find the span
        if xa - 1e-12 <= x <= xb + 1e-12:  # inside it
            return ya + (yb - ya) * (min(max(x, xa), xb) - xa) / (xb - xa)  # linear
    return pts[-1][1]  # single point table


def _q(v) -> tuple[float, tuple | None]:  # a variable lookup result as a quantity (plain floats are bare)
    return v if isinstance(v, tuple) else (float(v), None)  # as is


def _eval(n, env):  # evaluate a tree to a quantity (value, dim); env(name) gives a variable's value or quantity
    k = n[0]  # node kind
    if k == "num":  # number
        return (n[1], n[2])  # value and unit dimension
    if k == "var":  # variable
        return _q(env(n[1]))  # look up
    if k == "neg":  # sign
        v, d = _eval(n[1], env)  # operand
        return (-v, d)  # negate
    if k == "not":  # logic
        return (0.0 if _eval(n[1], env)[0] else 1.0, None)  # 1 or 0
    if k == "if":  # only the chosen branch is evaluated
        return _eval(n[2] if _eval(n[1], env)[0] else n[3], env)  # branch
    if k == "interp":  # inline table
        vals = [_eval(a, env) for a in n[1]]  # arguments
        for q in vals[1::2]:  # x column must match x
            _same_dim(vals[0][1], q[1], "interpolate between")  # check
        return (_lerp(vals[0][0], [(vals[i][0], vals[i + 1][0]) for i in range(1, len(vals) - 1, 2)], "interp"), vals[2][1])  # y keeps its dimension
    if k == "table":  # named table
        tables = getattr(env, "tables", {})  # known tables
        if n[1] not in tables:  # unknown
            raise EquationError(f"Table '{n[1]}' is not defined (tables: {', '.join(sorted(tables)) or 'none'})")  # clear error
        v, _d = _eval(n[2], env)  # argument
        t = tables[n[1]]  # points
        return (_lerp(v, list(zip(t.xs, t.ys)), f"table {n[1]}"), None)  # bare result
    if k == "bin":  # operator
        o = n[1]  # operator
        if o in ("and", "or"):  # logic
            a, b = _eval(n[2], env)[0], _eval(n[3], env)[0]  # operands
            return (1.0 if ((a and b) if o == "and" else (a or b)) else 0.0, None)  # 1 or 0
        (a, da), (b, db) = _eval(n[2], env), _eval(n[3], env)  # operands
        if o == "+":
            return (a + b, _same_dim(da, db, "add"))  # sum
        if o == "-":
            return (a - b, _same_dim(da, db, "subtract"))  # difference
        if o in COMPARE:  # comparison
            _same_dim(da, db, "compare")  # same kind of quantity
            tol = 1e-9 * max(1.0, abs(a), abs(b))  # rounding allowance
            res = {">": a > b + tol, "<": a < b - tol, ">=": a >= b - tol, "<=": a <= b + tol, "==": abs(a - b) <= tol, "!=": abs(a - b) > tol}[o]  # result
            return (1.0 if res else 0.0, None)  # 1 or 0
        if o == "*":
            return (a * b, _mul_dim(da, db))  # product
        if o in ("/", "%"):  # division
            if b == 0:  # not allowed
                raise EquationError("Division by zero")  # clear error
            if o == "%":  # remainder
                return (math.fmod(a, b), _same_dim(da, db, "take the remainder of"))  # same kind
            return (a / b, _mul_dim(da, db, -1))  # quotient
        _need_plain((b, db), "An exponent")  # the exponent has no unit
        if abs(b) > 400 and abs(a) > 1:  # runaway power
            raise EquationError("The power is too large")  # clear error
        try:  # complex results are not numbers
            r = a ** b  # power
        except (OverflowError, ZeroDivisionError) as exc:  # too large or 0 ** negative
            raise EquationError(f"The power {a:g} ** {b:g} is not defined ({exc})") from None  # clear error
        if isinstance(r, complex):  # negative base, fractional exponent
            raise EquationError(f"The power {a:g} ** {b:g} is not a real number")  # clear error
        if da is None or da == NONE_DIM:  # no dimension to scale
            return (r, da)  # as is
        if abs(b - round(b)) > 1e-12:  # a unit to a fractional power
            raise EquationError(f"A {dim_name(da)} cannot be raised to the power {b:g}")  # clear error
        return (r, tuple(x * int(round(b)) for x in da))  # exponents scale
    name, args = n[1], [_eval(a, env) for a in n[2]]  # function call
    d0 = args[0][1]  # dimension of the first argument
    if name in ("abs", "round", "floor", "ceil"):  # keep the unit
        dim = d0  # same
    elif name in ("min", "max", "hypot", "atan2"):  # arguments must agree
        dim = d0  # start
        for q in args[1:]:  # others
            dim = _same_dim(dim, q[1], f"use {name}() on")  # check
        if name == "atan2":  # an angle in radians as a bare number
            dim = None  # bare
    elif name == "sqrt":  # half the exponents
        if d0 is not None and any(x % 2 for x in d0):  # cannot halve
            raise EquationError(f"sqrt() of a {dim_name(d0)} has no whole-number unit (use ** for powers)")  # clear error
        dim = None if d0 is None else tuple(x // 2 for x in d0)  # halved
    elif name in ("sin", "cos", "tan"):  # angles in
        if d0 == ANGLE:  # deg or rad given: convert to radians
            args[0] = (math.radians(args[0][0]), None)  # radians
        elif d0 not in (None, NONE_DIM):  # a length or such
            raise EquationError(f"{name}() needs an angle (write 30 deg or 0.5 rad) or a plain number in radians, not a {dim_name(d0)}")  # clear error
        dim = NONE_DIM  # ratio
    elif name == "radians":  # to a plain radian number
        if d0 == ANGLE:  # already an angle in degrees
            args[0] = (args[0][0], None)  # plain degrees
        dim = None  # bare
    elif name == "degrees":  # radians to degrees
        if d0 == ANGLE:  # already degrees
            return (args[0][0], ANGLE)  # as is
        _need_plain(args[0], "degrees()")  # plain radians
        dim = ANGLE  # an angle now
    else:  # exp, log, inverse trig: plain in, plain out
        _need_plain(args[0], f"{name}()")  # check
        dim = None  # bare
    vals = [q[0] for q in args]  # numbers
    try:  # domain errors
        out = float(FUNCTIONS[name][0](*vals))  # result
    except (ValueError, OverflowError, ZeroDivisionError) as exc:  # sqrt(-1) and the like
        raise EquationError(f"{name}({', '.join(f'{a:g}' for a in vals)}) is not defined ({exc})") from None  # clear error
    return (out, dim)  # quantity


def evaluate_q(expr, values: dict | None = None, dims: dict | None = None, tables: dict | None = None) -> tuple[float, tuple | None]:  # one expression -> (number, dimension); values are variable numbers, dims their dimensions
    if isinstance(expr, (int, float)) and not isinstance(expr, bool):  # already a number
        return (float(expr), None)  # as is
    vals = values or {}  # variables

    def env(name: str):  # lookup
        if name not in vals:  # unknown
            raise EquationError(f"'{name}' is not defined (known variables: {', '.join(sorted(vals)) or 'none'})")  # clear error
        return (vals[name], (dims or {}).get(name))  # quantity
    env.tables = tables or {}  # lookup tables
    out = _eval(parse(str(expr)), env)  # run
    if not math.isfinite(out[0]):  # inf or nan
        raise EquationError(f"'{expr}' is not a finite number")  # clear error
    return (float(out[0]), out[1])  # quantity


def evaluate_expr(expr, values: dict[str, float] | None = None, dims: dict | None = None, tables: dict | None = None) -> float:  # one expression with known variable values
    return evaluate_q(expr, values, dims, tables)[0]  # number only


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
class SuppressRule:  # a feature is suppressed while a condition on the variables is true
    feature: str  # feature name
    expr: str  # condition, for example "width > 50" or "use_hole == 0" (any non-zero value means suppress)


@dataclass  # plain record
class LookupTable:  # x -> y pairs for table(name, x): linear interpolation, no extrapolation
    name: str  # identifier used in expressions
    xs: list[float] = field(default_factory=list)  # x column, ascending
    ys: list[float] = field(default_factory=list)  # y column

    def check(self) -> None:  # legal name, at least two ascending points
        check_name(self.name)  # name
        if len(self.xs) != len(self.ys) or len(self.xs) < 2:  # shape
            raise EquationError(f"Table '{self.name}' needs at least two (x, y) pairs")  # clear error
        if any(b <= a for a, b in zip(self.xs, self.xs[1:])):  # order
            raise EquationError(f"Table '{self.name}': the x values must increase")  # clear error


@dataclass  # plain record
class EquationSet:  # all variables and links of the part
    variables: list[Variable] = field(default_factory=list)  # in the order typed
    links: list[Link] = field(default_factory=list)  # feature numbers driven by expressions
    tables: list[LookupTable] = field(default_factory=list)  # lookup tables for table(name, x)
    suppress_when: list[SuppressRule] = field(default_factory=list)  # conditions that suppress features

    def copy(self) -> "EquationSet":  # an independent copy of everything
        return EquationSet([Variable(v.name, v.expr, v.comment) for v in self.variables], [Link(ln.feature, ln.param, ln.expr) for ln in self.links],
                           [LookupTable(t.name, list(t.xs), list(t.ys)) for t in self.tables], [SuppressRule(r.feature, r.expr) for r in self.suppress_when])  # records

    def find(self, name: str) -> Variable | None:  # variable by name
        return next((v for v in self.variables if v.name == name), None)  # match

    def check(self) -> None:  # names legal and unique, every expression parses and refers to known variables, no cycles (raises EquationError)
        seen: set[str] = set()  # names so far
        for v in self.variables:  # each
            check_name(v.name)  # legal
            if v.name in seen:  # twice
                raise EquationError(f"Variable '{v.name}' is defined twice")  # clear error
            seen.add(v.name)  # keep
        tnames: set[str] = set()  # table names so far
        for t in self.tables:  # each lookup table
            t.check()  # shape
            if t.name in tnames or t.name in seen:  # clash
                raise EquationError(f"'{t.name}' is used twice (variables and tables share names)")  # clear error
            tnames.add(t.name)  # keep
        vals = self.values()  # evaluating finds undefined names, cycles and unit mistakes
        for ln in self.links:  # each link
            parse(ln.expr)  # syntax
        for r in self.suppress_when:  # each suppress rule
            parse(r.expr)  # syntax
            evaluate_expr(r.expr, vals, self.dims(), self.table_map())  # must evaluate

    def table_map(self) -> dict[str, LookupTable]:  # tables by name
        return {t.name: t for t in self.tables}  # lookup

    def values(self, overrides: dict | None = None) -> dict[str, float]:  # value of every variable (lengths in mm, angles in degrees, mass in g); overrides (name -> number or expression) replace the typed expression, as configurations do
        return {k: q[0] for k, q in self.quantities(overrides).items()}  # numbers only

    def dims(self, overrides: dict | None = None) -> dict[str, tuple | None]:  # dimension of every variable (None = a plain number)
        return {k: q[1] for k, q in self.quantities(overrides).items()}  # dimensions only

    def quantities(self, overrides: dict | None = None) -> dict[str, tuple]:  # (value, dimension) of every variable
        exprs = {v.name: str(v.expr) for v in self.variables}  # typed
        for name, ex in (overrides or {}).items():  # configuration overrides
            if name not in exprs:  # unknown
                raise EquationError(f"Configuration sets '{name}', which is not a variable")  # clear error
            exprs[name] = str(ex)  # replace
        done: dict[str, tuple] = {}  # quantities so far
        tables = self.table_map()  # lookup tables
        stack: list[str] = []  # names being evaluated (for cycles)

        def value(name: str):  # one variable (a quantity)
            if name in done:  # known
                return done[name]  # value
            if name not in exprs:  # undefined
                raise EquationError(f"'{name}' is not defined (known variables: {', '.join(exprs) or 'none'})")  # clear error
            if name in stack:  # loop
                loop = stack[stack.index(name):] + [name]  # the cycle
                raise EquationError("Circular reference: " + " -> ".join(loop))  # clear error
            stack.append(name)  # in progress
            try:  # explain the failing variable
                done[name] = evaluate_expr_with(exprs[name], value, tables, quantity=True)  # compute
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

    def dependents(self, name: str) -> list[str]:  # variables, links and suppress rules that use a variable (directly)
        out = [v.name for v in self.variables if name in names_in(str(v.expr))]  # variables
        out += [f"{ln.feature}.{ln.param}" for ln in self.links if name in names_in(ln.expr)]  # links
        out += [f"{r.feature} (suppress when)" for r in self.suppress_when if name in names_in(r.expr)]  # rules
        return out  # list

    def to_dict(self) -> dict:  # for saving
        return {"variables": [{"name": v.name, "expr": v.expr, **({"comment": v.comment} if v.comment else {})} for v in self.variables],
                "links": [{"feature": ln.feature, "param": ln.param, "expr": ln.expr} for ln in self.links],
                "tables": [{"name": t.name, "xs": t.xs, "ys": t.ys} for t in self.tables],
                "suppress_when": [{"feature": r.feature, "expr": r.expr} for r in self.suppress_when]}  # plain data


def evaluate_expr_with(expr: str, lookup, tables: dict | None = None, quantity: bool = False):  # evaluate with a function that gives variable values (lets the caller detect cycles); a number, or (number, dimension) when quantity is set
    lookup.tables = tables or {}  # lookup tables
    out = _eval(parse(expr), lookup)  # run
    if not math.isfinite(out[0]):  # inf or nan
        raise EquationError(f"'{expr}' is not a finite number")  # clear error
    return (float(out[0]), out[1]) if quantity else float(out[0])  # result


def check_name(name: str) -> None:  # a legal variable name
    if not NAME_RE.match(name or ""):  # shape
        raise EquationError(f"'{name}' is not a valid variable name (letters, digits and _, not starting with a digit)")  # clear error
    if name in RESERVED:  # taken
        raise EquationError(f"'{name}' is reserved (constants, functions and units cannot be variable names)")  # clear error


# ---- applying to features ---------------------------------------------------------------
ANGLE_PARAMS = {"angle"}  # top-level parameters measured in degrees
COUNT_PARAMS = {"count"}  # whole numbers, no unit
LENGTH_PARAMS = {"depth", "height", "size", "thickness", "top_z", "z0", "x", "y", "dx", "dy", "dz", "at", "cx", "cy", "d", "cbore_d", "cbore_depth", "csink_d"}  # millimetres


def expected_dim(ft: Feature, param: str):  # the dimension a parameter path takes (LENGTH, ANGLE, NONE_DIM), or None when it is not known
    parts = param.split(".")  # path
    if len(parts) == 1:  # top-level number
        return ANGLE if param in ANGLE_PARAMS else NONE_DIM if param in COUNT_PARAMS else LENGTH if param in LENGTH_PARAMS else None  # by name
    if len(parts) == 3 and parts[1].startswith("e") and isinstance(ft.p.get(parts[0]), dict):  # sketch entity number
        ent = next((e for e in ft.p[parts[0]].get("entities", []) if f"e{e['id']}" == parts[1]), None)  # entity
        if ent is not None:  # known
            return ANGLE if ent["kind"] == "arc" and parts[2] in ("d", "e") else LENGTH  # arc angles, otherwise lengths
    return None  # driving dimensions can be anything


def _check_dim(ft: Feature, param: str, dim) -> None:  # an expression with a unit must fit the parameter it drives
    want = expected_dim(ft, param)  # what the parameter is
    if want is None or dim is None or dim == want:  # unknown, bare number or right kind
        return  # fine
    if dim == NONE_DIM and want in (LENGTH, ANGLE):  # a ratio into a length: treated as the plain number
        return  # allowed
    raise EquationError(f"{ft.name}: '{param}' takes {'an' if dim_name(want)[0] in 'aeiou' else 'a'} {dim_name(want)} ({dim_unit(want) or 'plain number'}) but the expression is {'an' if dim_name(dim)[0] in 'aeiou' else 'a'} {dim_name(dim)} ({dim_unit(dim)})")  # clear error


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
    if eqs is None or (not eqs.links and not eqs.suppress_when and not overrides):  # nothing to drive
        return features  # as is
    quant = eqs.quantities(overrides)  # all variables
    values, dims, tables = {k: q[0] for k, q in quant.items()}, {k: q[1] for k, q in quant.items()}, eqs.table_map()  # numbers, dimensions, tables
    if not eqs.links and not eqs.suppress_when:  # variables only matter through links and rules
        return features  # as is
    out = [Feature(f.kind, f.name, copy.deepcopy(f.p), f.suppressed) for f in features]  # copies
    by_name = {f.name: f for f in out}  # lookup
    for r in eqs.suppress_when:  # conditions that suppress features
        ft = by_name.get(r.feature)  # its feature
        if ft is None:  # deleted feature
            raise EquationError(f"Suppress rule '{r.feature}: {r.expr}' refers to a feature that does not exist")  # clear error
        try:  # explain which rule
            if evaluate_expr(r.expr, values, dims, tables):  # condition holds
                ft.suppressed = True  # suppress it
        except EquationError as exc:  # name the rule
            raise EquationError(f"{ft.name} suppress when {r.expr}: {exc}") from None  # clear error
    touched: set[tuple[str, str]] = set()  # (feature, sketch key) that need solving again
    for ln in eqs.links:  # each link
        ft = by_name.get(ln.feature)  # its feature
        if ft is None:  # deleted feature
            raise EquationError(f"Link '{ln.feature}.{ln.param}' refers to a feature that does not exist")  # clear error
        try:  # explain which link
            num, dim = evaluate_q(ln.expr, values, dims, tables)  # value and dimension
            _check_dim(ft, ln.param, dim)  # a unit must fit the parameter
            _set_path(ft, ln.param, num)  # write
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
                           [Link(str(x["feature"]), str(x["param"]), str(x["expr"])) for x in d.get("links", [])],
                           [LookupTable(str(t["name"]), [float(v) for v in t["xs"]], [float(v) for v in t["ys"]]) for t in d.get("tables", [])],
                           [SuppressRule(str(r["feature"]), str(r["expr"])) for r in d.get("suppress_when", [])])  # records
    except (OSError, ValueError, KeyError, TypeError, AttributeError):  # missing or broken
        return EquationSet()  # none
