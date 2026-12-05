"""IEC 61131-3 Structured Text: lexer, parser and interpreter behind the Axiom PLC simulator.

Every other IEC language (Ladder, FBD, SFC, IL) is turned into Structured Text by
axiom.engines.iec_langs and then runs here. Limits: a practical subset of the standard
(no pointers, structs, enums, methods or OOP extensions); integers wrap only when stored;
timing follows the simulated clock, not wall time.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import math  # maths functions for ST
import re  # tokeniser
from dataclasses import dataclass, field  # AST records
from typing import Any  # generic values

# ======================================================================
# Errors
# ======================================================================


class StError(Exception):  # any compile or run-time error in ST
    """Error with the source line it came from (0 when unknown)."""  # class purpose

    def __init__(self, message: str, line: int = 0) -> None:  # build the error
        super().__init__(f"line {line}: {message}" if line else message)  # readable text
        self.message = message  # text without the line prefix
        self.line = line  # source line number


# ======================================================================
# Lexer
# ======================================================================

KEYWORDS = {  # reserved words (compared upper case)
    "PROGRAM", "END_PROGRAM", "FUNCTION_BLOCK", "END_FUNCTION_BLOCK", "FUNCTION", "END_FUNCTION",  # POUs
    "VAR", "VAR_INPUT", "VAR_OUTPUT", "VAR_IN_OUT", "VAR_GLOBAL", "VAR_EXTERNAL", "VAR_TEMP", "END_VAR",  # variable sections
    "CONSTANT", "RETAIN", "NON_RETAIN", "AT", "ARRAY", "OF", "STRING",  # declaration words
    "IF", "THEN", "ELSIF", "ELSE", "END_IF", "CASE", "END_CASE", "FOR", "TO", "BY", "DO", "END_FOR",  # control words
    "WHILE", "END_WHILE", "REPEAT", "UNTIL", "END_REPEAT", "EXIT", "RETURN",  # loops and jumps
    "AND", "OR", "XOR", "NOT", "MOD", "TRUE", "FALSE",  # operators and booleans
}  # end keywords

_TOKEN_RE = re.compile(r"""
    (?P<ws>[ \t\r\f]+)
  | (?P<nl>\n)
  | (?P<c1>\(\*.*?\*\))
  | (?P<c2>//[^\n]*)
  | (?P<time>(?:T|TIME|LT|LTIME)\#[-+0-9A-Za-z_.]+)
  | (?P<based>(?:2|8|16)\#[0-9A-Fa-f_]+)
  | (?P<typed>[A-Za-z_]+\#[-+0-9A-Za-z_.]+(?:\#[0-9A-Fa-f_]+)?)
  | (?P<real>\d[\d_]*\.\d[\d_]*(?:[eE][-+]?\d+)?|\d[\d_]*[eE][-+]?\d+)
  | (?P<int>\d[\d_]*)
  | (?P<addr>%[IQM][XBWDL]?\d+(?:\.\d+)*)
  | (?P<str>'(?:[^'$]|\$.)*')
  | (?P<id>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>:=|=>|<=|>=|<>|\*\*|\.\.|[-+*/=<>(),;:.\[\]&])
""", re.X | re.S)  # one pattern for every token kind


@dataclass  # one token
class Token:  # lexer output
    kind: str  # id, kw, int, real, time, bool, str, addr, op, eof
    value: Any  # parsed value (number, text, upper-case keyword)
    text: str  # source text
    line: int  # source line


_TIME_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|us|ns|d|h|m|s)", re.I)  # one part of a duration


def parse_time_literal(text: str) -> int:  # T#1m30s -> 90000 (milliseconds)
    body = text.split("#", 1)[1].replace("_", "").lower()  # drop the prefix and underscores
    sign = -1 if body.startswith("-") else 1  # negative durations
    body = body.lstrip("+-")  # remove the sign
    scale = {"d": 86400000.0, "h": 3600000.0, "m": 60000.0, "s": 1000.0, "ms": 1.0, "us": 0.001, "ns": 0.000001}  # ms per unit
    total = 0.0  # running sum
    pos = 0  # parse position
    for match in _TIME_PART.finditer(body):  # each number+unit
        if match.start() != pos:  # gap means junk text
            raise StError(f"Bad time literal {text}")  # refuse it
        total += float(match.group(1)) * scale[match.group(2)]  # add this part
        pos = match.end()  # move on
    if pos != len(body) or not body:  # leftover or empty text
        raise StError(f"Bad time literal {text}")  # refuse it
    return sign * int(round(total))  # whole milliseconds


def tokenize(src: str) -> list[Token]:  # turn source text into tokens
    tokens: list[Token] = []  # result list
    line = 1  # current line
    pos = 0  # current offset
    while pos < len(src):  # until the end
        m = _TOKEN_RE.match(src, pos)  # next token
        if not m:  # nothing matched
            raise StError(f"Unexpected character {src[pos]!r}", line)  # report it
        kind = m.lastgroup  # which group matched
        text = m.group()  # its text
        pos = m.end()  # advance
        if kind == "nl":  # new line
            line += 1  # count it
            continue  # not a token
        if kind in ("ws", "c2"):  # blanks and line comments
            continue  # skip
        if kind == "c1":  # block comment
            line += text.count("\n")  # keep line numbers right
            continue  # skip
        if kind == "id":  # identifier or keyword
            up = text.upper()  # IEC names ignore case
            if up in ("TRUE", "FALSE"):  # boolean literal
                tokens.append(Token("bool", up == "TRUE", text, line))  # store as bool
            elif up in KEYWORDS:  # reserved word
                tokens.append(Token("kw", up, text, line))  # keyword token
            else:  # plain name
                tokens.append(Token("id", up, text, line))  # name token (upper case value)
        elif kind == "int":  # decimal integer
            tokens.append(Token("int", int(text.replace("_", "")), text, line))  # parse it
        elif kind == "real":  # real number
            tokens.append(Token("real", float(text.replace("_", "")), text, line))  # parse it
        elif kind == "based":  # 16#FF style
            base, digits = text.split("#")  # split base and digits
            tokens.append(Token("int", int(digits.replace("_", ""), int(base)), text, line))  # parse it
        elif kind == "time":  # T#2s
            tokens.append(Token("time", parse_time_literal(text), text, line))  # milliseconds
        elif kind == "typed":  # INT#5, BOOL#1, REAL#2.5
            tname, rest = text.split("#", 1)  # type prefix and value
            inner = tokenize(rest)  # lex the value part
            if len(inner) != 1:  # must be one literal
                raise StError(f"Bad typed literal {text}", line)  # refuse it
            tok = inner[0]  # the literal
            value = tok.value  # its value
            if tname.upper() == "BOOL":  # BOOL#1 or BOOL#TRUE
                value = bool(value)  # make it a bool
                tokens.append(Token("bool", value, text, line))  # store
            else:  # numeric typed literal
                tokens.append(Token(tok.kind, coerce(tname.upper(), value), text, line))  # coerce to its type
        elif kind == "addr":  # %IX0.0
            tokens.append(Token("addr", text.upper(), text, line))  # direct address
        elif kind == "str":  # 'text'
            tokens.append(Token("str", _unescape(text[1:-1]), text, line))  # string value
        else:  # operator
            tokens.append(Token("op", text, text, line))  # punctuation
    tokens.append(Token("eof", None, "", line))  # end marker
    return tokens  # finished


def _unescape(s: str) -> str:  # IEC string escapes ($N, $', $$ ...)
    out = []  # characters
    i = 0  # position
    while i < len(s):  # each character
        if s[i] == "$" and i + 1 < len(s):  # escape
            c = s[i + 1].upper()  # escape letter
            out.append({"N": "\n", "L": "\n", "R": "\r", "T": "\t", "'": "'", "$": "$", "P": "\f"}.get(c, c))  # translate
            i += 2  # skip both
        else:  # plain character
            out.append(s[i])  # keep
            i += 1  # next
    return "".join(out)  # finished string


# ======================================================================
# Types and values
# ======================================================================

INT_TYPES = {  # integer types: (bits, signed)
    "SINT": (8, True), "INT": (16, True), "DINT": (32, True), "LINT": (64, True),  # signed
    "USINT": (8, False), "UINT": (16, False), "UDINT": (32, False), "ULINT": (64, False),  # unsigned
    "BYTE": (8, False), "WORD": (16, False), "DWORD": (32, False), "LWORD": (64, False),  # bit strings
}  # end integer types
REAL_TYPES = {"REAL", "LREAL"}  # floating point types
TIME_TYPES = {"TIME", "LTIME"}  # durations (milliseconds here)
ELEMENTARY = set(INT_TYPES) | REAL_TYPES | TIME_TYPES | {"BOOL", "STRING", "__ANY"}  # every built-in type


def coerce(type_name: str, value: Any) -> Any:  # convert a value to a type, wrapping integers
    t = type_name.upper()  # type names ignore case
    if t == "BOOL":  # boolean
        return bool(value)  # any non-zero is TRUE
    if t in INT_TYPES:  # integer
        bits, signed = INT_TYPES[t]  # width and sign
        v = int(value) if not isinstance(value, float) else int(math.trunc(value))  # whole number
        v &= (1 << bits) - 1  # wrap to the width
        if signed and v >= 1 << (bits - 1):  # negative in two's complement
            v -= 1 << bits  # make it negative
        return v  # wrapped value
    if t in REAL_TYPES:  # floating point
        return float(value)  # as float
    if t in TIME_TYPES:  # duration
        return int(value)  # milliseconds
    if t == "STRING":  # text
        return str(value)  # as string
    return value  # __ANY and unknown types pass through


def default_value(type_name: str) -> Any:  # initial value of an elementary type
    t = type_name.upper()  # ignore case
    if t == "BOOL":  # boolean
        return False  # FALSE
    if t in REAL_TYPES:  # float
        return 0.0  # zero
    if t == "STRING":  # text
        return ""  # empty
    return 0  # integers, time and __ANY


# ======================================================================
# AST
# ======================================================================


@dataclass  # type reference
class TypeRef:  # BOOL, INT, TON, ARRAY[0..9] OF INT
    name: str  # upper-case type name ("ARRAY" for arrays)
    lo: int = 0  # array lower bound
    hi: int = 0  # array upper bound
    elem: "TypeRef | None" = None  # array element type


@dataclass  # variable declaration
class VarDecl:  # one declared variable
    name: str  # upper-case name
    display: str  # name as written
    type: TypeRef  # its type
    section: str  # VAR, VAR_INPUT, VAR_OUTPUT, VAR_GLOBAL ...
    init: Any = None  # initial value expression or None
    address: str = ""  # direct address such as %IX0.0
    constant: bool = False  # declared CONSTANT
    retain: bool = False  # declared RETAIN
    line: int = 0  # source line


@dataclass  # program organisation unit
class Pou:  # PROGRAM, FUNCTION_BLOCK or FUNCTION
    kind: str  # PROGRAM, FUNCTION_BLOCK, FUNCTION
    name: str  # upper-case name
    display: str  # name as written
    vars: list[VarDecl]  # declarations
    body: list  # statements
    return_type: TypeRef | None = None  # FUNCTION result type


@dataclass  # whole source file
class SourceUnit:  # every POU and global variable from one or more files
    pous: dict[str, Pou] = field(default_factory=dict)  # POUs by upper-case name
    globals: list[VarDecl] = field(default_factory=list)  # VAR_GLOBAL declarations


# Expressions: tuples are compact and fast to walk.
# ("lit", value) ("var", NAME) ("field", expr, NAME) ("index", expr, expr)
# ("un", op, expr) ("bin", op, l, r) ("call", NAME, [args], {named}, {outs}, line)
# Statements:
# ("assign", target, expr, line) ("callst", callexpr, line) ("if", [(cond, body)], else, line)
# ("case", expr, [(labels, body)], else, line) ("for", NAME, start, end, step, body, line)
# ("while", cond, body, line) ("repeat", body, cond, line) ("exit",) ("return",)


# ======================================================================
# Parser
# ======================================================================


class Parser:  # recursive-descent parser for ST source
    """Builds a SourceUnit from tokens."""  # class purpose

    def __init__(self, src: str) -> None:  # lex the source
        self.toks = tokenize(src)  # token list
        self.i = 0  # current token index

    # ---- token helpers ----------------------------------------------------
    @property  # current token
    def tok(self) -> Token:  # look at the next token
        return self.toks[self.i]  # without consuming it

    def _peek(self, n: int = 1) -> Token:  # look further ahead
        return self.toks[min(self.i + n, len(self.toks) - 1)]  # clamp at eof

    def _is(self, kind: str, value: Any = None) -> bool:  # does the current token match
        t = self.tok  # current token
        return t.kind == kind and (value is None or t.value == value)  # kind and optional value

    def _accept(self, kind: str, value: Any = None) -> Token | None:  # consume if it matches
        if self._is(kind, value):  # matches
            t = self.tok  # keep it
            self.i += 1  # consume
            return t  # give it back
        return None  # no match

    def _expect(self, kind: str, value: Any = None) -> Token:  # consume or fail
        t = self._accept(kind, value)  # try to consume
        if t is None:  # wrong token
            want = value if value is not None else kind  # what we wanted
            raise StError(f"Expected {want} but found {self.tok.text or 'end of text'}", self.tok.line)  # report it
        return t  # the token

    def _kw(self, word: str) -> bool:  # consume a keyword if present
        return self._accept("kw", word) is not None  # True when consumed

    def _op(self, sym: str) -> bool:  # consume an operator if present
        return self._accept("op", sym) is not None  # True when consumed

    # ---- top level --------------------------------------------------------
    def parse_unit(self, unit: SourceUnit | None = None) -> SourceUnit:  # parse the whole file
        unit = unit or SourceUnit()  # add to an existing unit if given
        while not self._is("eof"):  # until the end
            if self._is("kw", "VAR_GLOBAL"):  # global variables outside a POU
                unit.globals.extend(self._var_block())  # collect them
            elif self._is("kw", "PROGRAM") or self._is("kw", "FUNCTION_BLOCK") or self._is("kw", "FUNCTION"):  # a POU
                pou = self._pou()  # parse it
                if pou.name in unit.pous:  # same name twice
                    raise StError(f"{pou.display} is defined twice")  # refuse
                unit.pous[pou.name] = pou  # store it
            else:  # anything else
                raise StError(f"Expected PROGRAM, FUNCTION_BLOCK, FUNCTION or VAR_GLOBAL, found {self.tok.text}", self.tok.line)  # report
        return unit  # finished

    def _pou(self) -> Pou:  # PROGRAM ... END_PROGRAM
        kind = self._expect("kw").value  # PROGRAM, FUNCTION_BLOCK or FUNCTION
        name_tok = self._expect("id")  # its name
        rtype = None  # FUNCTION result type
        if kind == "FUNCTION":  # functions declare a result type
            self._expect("op", ":")  # colon
            rtype = self._type()  # the type
        decls: list[VarDecl] = []  # declarations
        while self.tok.kind == "kw" and self.tok.value.startswith("VAR"):  # each VAR block
            decls.extend(self._var_block())  # collect it
        body = self._statements({"END_" + kind})  # statements up to END_xxx
        self._expect("kw", "END_" + kind)  # closing keyword
        return Pou(kind, name_tok.value, name_tok.text, decls, body, rtype)  # finished POU

    def _var_block(self) -> list[VarDecl]:  # VAR ... END_VAR
        section = self._expect("kw").value  # VAR, VAR_INPUT ...
        constant = retain = False  # qualifiers
        while self._is("kw", "CONSTANT") or self._is("kw", "RETAIN") or self._is("kw", "NON_RETAIN"):  # qualifiers
            q = self._expect("kw").value  # which one
            constant |= q == "CONSTANT"  # remember CONSTANT
            retain |= q == "RETAIN"  # remember RETAIN
        out: list[VarDecl] = []  # declarations in this block
        while not self._kw("END_VAR"):  # until END_VAR
            names = [self._expect("id")]  # first name
            while self._op(","):  # more names
                names.append(self._expect("id"))  # next name
            address = ""  # direct address
            if self._kw("AT"):  # x AT %IX0.0
                address = self._expect("addr").value  # the address
            self._expect("op", ":")  # colon
            tref = self._type()  # type
            init = None  # initial value
            if self._op(":="):  # has an initial value
                init = self._initializer()  # parse it
            self._expect("op", ";")  # end of declaration
            for n in names:  # one record per name
                out.append(VarDecl(n.value, n.text, tref, section, init, address, constant, retain, n.line))  # store
        return out  # every declaration

    def _initializer(self) -> Any:  # value after := in a declaration
        if self._op("["):  # array initialiser [1, 2, 3]
            items = []  # values
            while not self._op("]"):  # until ]
                items.append(self.expr())  # one value
                self._op(",")  # optional comma
            return ("arrinit", items)  # tagged list
        if self._is("op", "(") and self._peek().kind == "id" and self._peek(2).kind == "op" and self._peek(2).value == ":=":  # FB init (PT := T#1s)
            self._expect("op", "(")  # open
            named = {}  # field values
            while not self._op(")"):  # until )
                n = self._expect("id").value  # field name
                self._expect("op", ":=")  # assignment
                named[n] = self.expr()  # value
                self._op(",")  # optional comma
            return ("fbinit", named)  # tagged dict
        return self.expr()  # plain expression

    def _type(self) -> TypeRef:  # BOOL, INT, TON, ARRAY[..] OF T, STRING[20]
        if self._kw("ARRAY"):  # array type
            self._expect("op", "[")  # open bounds
            lo = self._signed_int()  # lower bound
            self._expect("op", "..")  # range
            hi = self._signed_int()  # upper bound
            self._expect("op", "]")  # close bounds
            self._expect("kw", "OF")  # OF
            return TypeRef("ARRAY", lo, hi, self._type())  # element type
        if self._kw("STRING"):  # STRING or STRING[n]
            if self._op("[") or self._op("("):  # length given
                self._expect("int")  # length (not enforced)
                if not self._op("]"):  # closing bracket
                    self._expect("op", ")")  # or parenthesis
            return TypeRef("STRING")  # string type
        return TypeRef(self._expect("id").value)  # named type

    def _signed_int(self) -> int:  # integer with optional minus sign
        neg = self._op("-")  # minus
        return -self._expect("int").value if neg else self._expect("int").value  # the value

    # ---- statements -------------------------------------------------------
    def _statements(self, stop: set[str]) -> list:  # statements until a stop keyword
        out = []  # statement list
        while not (self.tok.kind == "kw" and self.tok.value in stop) and not self._is("eof"):  # until stop
            if self._op(";"):  # empty statement
                continue  # skip it
            out.append(self._statement())  # one statement
        return out  # the list

    def _statement(self) -> tuple:  # one statement
        t = self.tok  # current token
        line = t.line  # for error messages
        if t.kind == "kw":  # keyword statement
            if self._kw("IF"):  # IF
                return self._if(line)  # parse it
            if self._kw("CASE"):  # CASE
                return self._case(line)  # parse it
            if self._kw("FOR"):  # FOR
                return self._for(line)  # parse it
            if self._kw("WHILE"):  # WHILE
                cond = self.expr()  # condition
                self._expect("kw", "DO")  # DO
                body = self._statements({"END_WHILE"})  # body
                self._expect("kw", "END_WHILE")  # END_WHILE
                self._op(";")  # optional semicolon
                return ("while", cond, body, line)  # node
            if self._kw("REPEAT"):  # REPEAT
                body = self._statements({"UNTIL"})  # body
                self._expect("kw", "UNTIL")  # UNTIL
                cond = self.expr()  # condition
                self._expect("kw", "END_REPEAT")  # END_REPEAT
                self._op(";")  # optional semicolon
                return ("repeat", body, cond, line)  # node
            if self._kw("EXIT"):  # EXIT
                self._expect("op", ";")  # semicolon
                return ("exit",)  # node
            if self._kw("RETURN"):  # RETURN
                self._expect("op", ";")  # semicolon
                return ("return",)  # node
            raise StError(f"Unexpected {t.text}", line)  # anything else
        target = self._postfix()  # assignment target or call
        if self._op(":="):  # assignment
            value = self.expr()  # right-hand side
            self._expect("op", ";")  # semicolon
            return ("assign", target, value, line)  # node
        if target[0] == "call":  # FB or function call statement
            self._expect("op", ";")  # semicolon
            return ("callst", target, line)  # node
        raise StError(f"Expected := after {t.text}", line)  # bare expression

    def _if(self, line: int) -> tuple:  # IF ... END_IF
        branches = []  # (condition, body) pairs
        cond = self.expr()  # first condition
        self._expect("kw", "THEN")  # THEN
        branches.append((cond, self._statements({"ELSIF", "ELSE", "END_IF"})))  # first branch
        other: list = []  # ELSE body
        while True:  # more branches
            if self._kw("ELSIF"):  # ELSIF
                cond = self.expr()  # its condition
                self._expect("kw", "THEN")  # THEN
                branches.append((cond, self._statements({"ELSIF", "ELSE", "END_IF"})))  # its body
            elif self._kw("ELSE"):  # ELSE
                other = self._statements({"END_IF"})  # its body
            else:  # done
                break  # leave the loop
        self._expect("kw", "END_IF")  # END_IF
        self._op(";")  # optional semicolon
        return ("if", branches, other, line)  # node

    def _case(self, line: int) -> tuple:  # CASE x OF 1: ... END_CASE
        selector = self.expr()  # value to test
        self._expect("kw", "OF")  # OF
        branches = []  # (labels, body) pairs
        other: list = []  # ELSE body
        while not self._is("kw", "END_CASE"):  # until END_CASE
            if self._kw("ELSE"):  # ELSE branch
                other = self._statements({"END_CASE"})  # its body
                continue  # back to the loop test
            labels = []  # (low, high) pairs
            while True:  # each label
                lo = self.expr()  # value or range start
                hi = self.expr() if self._op("..") else lo  # range end
                labels.append((lo, hi))  # store
                if not self._op(","):  # no more labels
                    break  # stop
            self._expect("op", ":")  # colon
            body = self._case_body()  # statements for this label
            branches.append((labels, body))  # store
        self._expect("kw", "END_CASE")  # END_CASE
        self._op(";")  # optional semicolon
        return ("case", selector, branches, other, line)  # node

    def _case_body(self) -> list:  # statements up to the next CASE label
        out = []  # statements
        while not (self._is("kw", "ELSE") or self._is("kw", "END_CASE") or self._at_case_label()):  # until next label
            if self._op(";"):  # empty statement
                continue  # skip
            out.append(self._statement())  # one statement
        return out  # body

    def _at_case_label(self) -> bool:  # does a new CASE label start here
        j = self.i  # scan ahead without consuming
        depth = 0  # parenthesis depth
        while True:  # walk tokens
            t = self.toks[j]  # token
            if t.kind == "eof" or (t.kind == "op" and t.value in (";", ":=")):  # statement, not a label
                return False  # not a label
            if t.kind == "kw" and t.value not in ("NOT", "AND", "OR", "XOR", "MOD", "TRUE", "FALSE"):  # statement keyword
                return False  # not a label
            if t.kind == "op" and t.value == "(":  # nested parenthesis
                depth += 1  # deeper
            if t.kind == "op" and t.value == ")":  # closing
                depth -= 1  # shallower
            if t.kind == "op" and t.value == ":" and depth == 0:  # label colon
                return True  # it is a label
            j += 1  # next token

    def _for(self, line: int) -> tuple:  # FOR i := a TO b BY c DO ... END_FOR
        var = self._expect("id").value  # loop variable
        self._expect("op", ":=")  # :=
        start = self.expr()  # start value
        self._expect("kw", "TO")  # TO
        end = self.expr()  # end value
        step = self.expr() if self._kw("BY") else ("lit", 1)  # step (default 1)
        self._expect("kw", "DO")  # DO
        body = self._statements({"END_FOR"})  # body
        self._expect("kw", "END_FOR")  # END_FOR
        self._op(";")  # optional semicolon
        return ("for", var, start, end, step, body, line)  # node

    # ---- expressions (lowest to highest precedence) ------------------------
    def expr(self) -> tuple:  # full expression
        return self._or()  # start at OR

    def _or(self) -> tuple:  # a OR b
        left = self._xor()  # left side
        while self._kw("OR"):  # each OR
            left = ("bin", "OR", left, self._xor())  # combine
        return left  # result

    def _xor(self) -> tuple:  # a XOR b
        left = self._and()  # left side
        while self._kw("XOR"):  # each XOR
            left = ("bin", "XOR", left, self._and())  # combine
        return left  # result

    def _and(self) -> tuple:  # a AND b, a & b
        left = self._eq()  # left side
        while self._kw("AND") or self._op("&"):  # each AND
            left = ("bin", "AND", left, self._eq())  # combine
        return left  # result

    def _eq(self) -> tuple:  # a = b, a <> b
        left = self._rel()  # left side
        while self._is("op", "=") or self._is("op", "<>"):  # each equality
            op = self._expect("op").value  # which operator
            left = ("bin", op, left, self._rel())  # combine
        return left  # result

    def _rel(self) -> tuple:  # a < b ...
        left = self._add()  # left side
        while self.tok.kind == "op" and self.tok.value in ("<", ">", "<=", ">="):  # each comparison
            op = self._expect("op").value  # which operator
            left = ("bin", op, left, self._add())  # combine
        return left  # result

    def _add(self) -> tuple:  # a + b, a - b
        left = self._mul()  # left side
        while self.tok.kind == "op" and self.tok.value in ("+", "-"):  # each + or -
            op = self._expect("op").value  # which operator
            left = ("bin", op, left, self._mul())  # combine
        return left  # result

    def _mul(self) -> tuple:  # a * b, a / b, a MOD b
        left = self._pow()  # left side
        while (self.tok.kind == "op" and self.tok.value in ("*", "/")) or self._is("kw", "MOD"):  # each operator
            op = self.tok.value  # which operator
            self.i += 1  # consume it
            left = ("bin", op, left, self._pow())  # combine
        return left  # result

    def _pow(self) -> tuple:  # a ** b
        left = self._unary()  # left side
        while self._op("**"):  # each power
            left = ("bin", "**", left, self._unary())  # combine
        return left  # result

    def _unary(self) -> tuple:  # -a, NOT a
        if self._op("-"):  # negation
            return ("un", "-", self._unary())  # node
        if self._op("+"):  # unary plus
            return self._unary()  # no-op
        if self._kw("NOT"):  # logical/bitwise not
            return ("un", "NOT", self._unary())  # node
        return self._postfix()  # primary with suffixes

    def _postfix(self) -> tuple:  # name, name.field, name[i], name(args)
        node = self._primary()  # base
        while True:  # suffixes
            if self._is("op", ".") and self._peek().kind in ("id", "int"):  # field access or bit access x.3
                self.i += 1  # consume the dot
                t = self.tok  # field token
                self.i += 1  # consume it
                node = ("bit", node, t.value) if t.kind == "int" else ("field", node, t.value)  # node
            elif self._op("["):  # array index
                idx = self.expr()  # index
                self._expect("op", "]")  # close
                node = ("index", node, idx)  # node
            elif self._is("op", "(") and node[0] in ("var", "field"):  # call
                line = self.tok.line  # call line
                self.i += 1  # consume (
                node = self._call_args(node, line)  # arguments
            else:  # no more suffixes
                return node  # finished

    def _call_args(self, callee: tuple, line: int) -> tuple:  # (a, b) or (IN := x, Q => y)
        args, named, outs = [], {}, {}  # positional, named inputs, outputs
        while not self._op(")"):  # until )
            if self.tok.kind == "id" and self._peek().kind == "op" and self._peek().value in (":=", "=>"):  # named
                name = self._expect("id").value  # parameter name
                if self._op(":="):  # input
                    named[name] = self.expr()  # value
                else:  # output
                    self._expect("op", "=>")  # =>
                    outs[name] = self._postfix()  # target
            elif self._kw("NOT") and self.tok.kind == "id" and self._peek().value == "=>":  # NOT Q => x (negated output)
                name = self._expect("id").value  # parameter name
                self._expect("op", "=>")  # =>
                outs[name] = ("not", self._postfix())  # negated target
            else:  # positional
                args.append(self.expr())  # value
            if not self._op(","):  # no comma
                self._expect("op", ")")  # must close
                break  # done
        return ("call", callee, args, named, outs, line)  # node

    def _primary(self) -> tuple:  # literal, name or (expr)
        t = self.tok  # current token
        if t.kind in ("int", "real", "time", "bool", "str"):  # literal
            self.i += 1  # consume
            return ("lit", t.value)  # node
        if t.kind == "id":  # variable or function name
            self.i += 1  # consume
            return ("var", t.value)  # node
        if t.kind == "addr":  # direct address used in code
            self.i += 1  # consume
            return ("addr", t.value)  # node
        if t.kind == "kw" and t.value in ("AND", "OR", "XOR", "MOD", "NOT") and self._peek().kind == "op" and self._peek().value == "(":  # AND(a,b) as function
            self.i += 1  # consume
            return ("var", t.value)  # treat as function name
        if self._op("("):  # parenthesised
            node = self.expr()  # inner expression
            self._expect("op", ")")  # close
            return node  # node
        raise StError(f"Unexpected {t.text or 'end of text'}", t.line)  # anything else


def parse(src: str, unit: SourceUnit | None = None) -> SourceUnit:  # parse ST text into a SourceUnit
    return Parser(src).parse_unit(unit)  # run the parser


# ======================================================================
# Run-time objects
# ======================================================================


class _Exit(Exception):  # EXIT inside a loop
    pass  # control flow only


class _Return(Exception):  # RETURN inside a POU
    pass  # control flow only


class ArrayValue:  # an ARRAY with its lower bound
    """List of values indexed from lo to hi."""  # class purpose

    def __init__(self, tref: TypeRef, make) -> None:  # build with default elements
        self.lo = tref.lo  # lower bound
        self.hi = tref.hi  # upper bound
        self.elem = tref.elem  # element type
        self.items = [make(tref.elem) for _ in range(tref.hi - tref.lo + 1)]  # default elements

    def _pos(self, i: int) -> int:  # list position for an index
        if not self.lo <= i <= self.hi:  # outside the bounds
            raise StError(f"Array index {i} outside {self.lo}..{self.hi}")  # PLC fault
        return i - self.lo  # zero-based position

    def get(self, i: int) -> Any:  # read element
        return self.items[self._pos(int(i))]  # value

    def set(self, i: int, v: Any) -> None:  # write element
        self.items[self._pos(int(i))] = coerce(self.elem.name, v) if self.elem.name in ELEMENTARY else v  # store

    def snapshot(self) -> list:  # plain list for display
        return [x.snapshot() if hasattr(x, "snapshot") else x for x in self.items]  # values


class FbBase:  # common interface of every function block instance
    """get/set by upper-case member name, call() runs one execution."""  # class purpose

    type_name = "FB"  # overridden

    def get(self, name: str) -> Any:  # read a member
        raise NotImplementedError  # subclasses

    def set(self, name: str, value: Any) -> None:  # write a member
        raise NotImplementedError  # subclasses

    def call(self, interp: "Interpreter") -> None:  # execute once
        raise NotImplementedError  # subclasses

    def snapshot(self) -> dict:  # member values for watch tables
        return {}  # subclasses


class BuiltinFb(FbBase):  # standard FBs written in Python
    """Members live in a dict; INPUTS/OUTPUTS give their types."""  # class purpose

    INPUTS: dict[str, str] = {}  # input name -> type
    OUTPUTS: dict[str, str] = {}  # output name -> type

    def __init__(self) -> None:  # set defaults
        self.m: dict[str, Any] = {}  # member values
        for n, t in {**self.INPUTS, **self.OUTPUTS}.items():  # each member
            self.m[n] = default_value(t)  # default value
        self.init()  # extra state

    def init(self) -> None:  # private state
        pass  # override

    def get(self, name: str) -> Any:  # read a member
        if name not in self.m:  # unknown member
            raise StError(f"{self.type_name} has no member {name}")  # report
        return self.m[name]  # value

    def set(self, name: str, value: Any) -> None:  # write a member
        types = {**self.INPUTS, **self.OUTPUTS}  # member types
        if name not in types:  # unknown member
            raise StError(f"{self.type_name} has no member {name}")  # report
        self.m[name] = coerce(types[name], value)  # store coerced

    def snapshot(self) -> dict:  # member values
        return dict(self.m)  # copy


class TON(BuiltinFb):  # on-delay timer
    type_name = "TON"  # name
    INPUTS = {"IN": "BOOL", "PT": "TIME"}  # inputs
    OUTPUTS = {"Q": "BOOL", "ET": "TIME"}  # outputs

    def init(self) -> None:  # private state
        self.start: int | None = None  # time IN went TRUE

    def call(self, interp: "Interpreter") -> None:  # one execution
        if self.m["IN"]:  # input on
            if self.start is None:  # rising edge
                self.start = interp.now_ms  # remember when
            et = interp.now_ms - self.start  # elapsed
            self.m["ET"] = min(et, self.m["PT"])  # clamp to PT
            self.m["Q"] = et >= self.m["PT"]  # done when elapsed
        else:  # input off
            self.start = None  # reset
            self.m["ET"] = 0  # no elapsed time
            self.m["Q"] = False  # output off


class TOF(BuiltinFb):  # off-delay timer
    type_name = "TOF"  # name
    INPUTS = {"IN": "BOOL", "PT": "TIME"}  # inputs
    OUTPUTS = {"Q": "BOOL", "ET": "TIME"}  # outputs

    def init(self) -> None:  # private state
        self.fall: int | None = None  # time IN went FALSE

    def call(self, interp: "Interpreter") -> None:  # one execution
        if self.m["IN"]:  # input on
            self.fall = None  # cancel delay
            self.m["Q"] = True  # output on at once
            self.m["ET"] = 0  # no elapsed time
        elif self.m["Q"]:  # input off, output still on
            if self.fall is None:  # falling edge
                self.fall = interp.now_ms  # remember when
            et = interp.now_ms - self.fall  # elapsed
            self.m["ET"] = min(et, self.m["PT"])  # clamp
            if et >= self.m["PT"]:  # delay over
                self.m["Q"] = False  # output off


class TP(BuiltinFb):  # pulse timer
    type_name = "TP"  # name
    INPUTS = {"IN": "BOOL", "PT": "TIME"}  # inputs
    OUTPUTS = {"Q": "BOOL", "ET": "TIME"}  # outputs

    def init(self) -> None:  # private state
        self.start: int | None = None  # pulse start
        self.prev = False  # last IN

    def call(self, interp: "Interpreter") -> None:  # one execution
        rising = self.m["IN"] and not self.prev  # edge
        self.prev = self.m["IN"]  # remember
        if rising and self.start is None:  # start a pulse
            self.start = interp.now_ms  # when
        if self.start is not None:  # pulse running or finished
            et = interp.now_ms - self.start  # elapsed
            self.m["ET"] = min(et, self.m["PT"])  # clamp
            self.m["Q"] = et < self.m["PT"]  # on during the pulse
            if et >= self.m["PT"] and not self.m["IN"]:  # finished and input released
                self.start = None  # ready for the next pulse
                self.m["ET"] = 0  # reset elapsed


class R_TRIG(BuiltinFb):  # rising edge detector
    type_name = "R_TRIG"  # name
    INPUTS = {"CLK": "BOOL"}  # input
    OUTPUTS = {"Q": "BOOL"}  # output

    def init(self) -> None:  # private state
        self.mem = False  # last CLK

    def call(self, interp: "Interpreter") -> None:  # one execution
        self.m["Q"] = self.m["CLK"] and not self.mem  # TRUE for one scan
        self.mem = self.m["CLK"]  # remember


class F_TRIG(BuiltinFb):  # falling edge detector
    type_name = "F_TRIG"  # name
    INPUTS = {"CLK": "BOOL"}  # input
    OUTPUTS = {"Q": "BOOL"}  # output

    def init(self) -> None:  # private state
        self.mem = False  # last CLK

    def call(self, interp: "Interpreter") -> None:  # one execution
        self.m["Q"] = not self.m["CLK"] and self.mem  # TRUE for one scan
        self.mem = self.m["CLK"]  # remember


class CTU(BuiltinFb):  # up counter
    type_name = "CTU"  # name
    INPUTS = {"CU": "BOOL", "R": "BOOL", "PV": "INT"}  # inputs
    OUTPUTS = {"Q": "BOOL", "CV": "INT"}  # outputs

    def init(self) -> None:  # private state
        self.prev = False  # last CU

    def call(self, interp: "Interpreter") -> None:  # one execution
        if self.m["R"]:  # reset
            self.m["CV"] = 0  # clear count
        elif self.m["CU"] and not self.prev and self.m["CV"] < 32767:  # rising edge, no overflow
            self.m["CV"] += 1  # count up
        self.prev = self.m["CU"]  # remember
        self.m["Q"] = self.m["CV"] >= self.m["PV"]  # reached preset


class CTD(BuiltinFb):  # down counter
    type_name = "CTD"  # name
    INPUTS = {"CD": "BOOL", "LD": "BOOL", "PV": "INT"}  # inputs
    OUTPUTS = {"Q": "BOOL", "CV": "INT"}  # outputs

    def init(self) -> None:  # private state
        self.prev = False  # last CD

    def call(self, interp: "Interpreter") -> None:  # one execution
        if self.m["LD"]:  # load preset
            self.m["CV"] = self.m["PV"]  # set count
        elif self.m["CD"] and not self.prev and self.m["CV"] > -32768:  # rising edge, no underflow
            self.m["CV"] -= 1  # count down
        self.prev = self.m["CD"]  # remember
        self.m["Q"] = self.m["CV"] <= 0  # reached zero


class CTUD(BuiltinFb):  # up/down counter
    type_name = "CTUD"  # name
    INPUTS = {"CU": "BOOL", "CD": "BOOL", "R": "BOOL", "LD": "BOOL", "PV": "INT"}  # inputs
    OUTPUTS = {"QU": "BOOL", "QD": "BOOL", "CV": "INT"}  # outputs

    def init(self) -> None:  # private state
        self.pu = self.pd = False  # last CU and CD

    def call(self, interp: "Interpreter") -> None:  # one execution
        if self.m["R"]:  # reset wins
            self.m["CV"] = 0  # clear
        elif self.m["LD"]:  # load
            self.m["CV"] = self.m["PV"]  # preset
        else:  # count
            up = self.m["CU"] and not self.pu  # up edge
            down = self.m["CD"] and not self.pd  # down edge
            if up and not down and self.m["CV"] < 32767:  # only up
                self.m["CV"] += 1  # count up
            elif down and not up and self.m["CV"] > -32768:  # only down
                self.m["CV"] -= 1  # count down
        self.pu, self.pd = self.m["CU"], self.m["CD"]  # remember
        self.m["QU"] = self.m["CV"] >= self.m["PV"]  # at preset
        self.m["QD"] = self.m["CV"] <= 0  # at zero


class SR(BuiltinFb):  # set-dominant bistable
    type_name = "SR"  # name
    INPUTS = {"S1": "BOOL", "R": "BOOL"}  # inputs
    OUTPUTS = {"Q1": "BOOL"}  # output

    def call(self, interp: "Interpreter") -> None:  # one execution
        self.m["Q1"] = self.m["S1"] or (not self.m["R"] and self.m["Q1"])  # set wins


class RS(BuiltinFb):  # reset-dominant bistable
    type_name = "RS"  # name
    INPUTS = {"S": "BOOL", "R1": "BOOL"}  # inputs
    OUTPUTS = {"Q1": "BOOL"}  # output

    def call(self, interp: "Interpreter") -> None:  # one execution
        self.m["Q1"] = not self.m["R1"] and (self.m["S"] or self.m["Q1"])  # reset wins


STANDARD_FBS: dict[str, type[BuiltinFb]] = {c.type_name: c for c in (TON, TOF, TP, R_TRIG, F_TRIG, CTU, CTD, CTUD, SR, RS)}  # by name


class UserFb(FbBase):  # instance of a FUNCTION_BLOCK or PROGRAM written in ST
    """Holds its own variables; call() runs its body."""  # class purpose

    def __init__(self, pou: Pou, interp: "Interpreter") -> None:  # create with initial values
        self.pou = pou  # its definition
        self.type_name = pou.display  # name for messages
        self.vars: dict[str, Any] = {}  # values by upper-case name
        self.types: dict[str, TypeRef] = {}  # types by upper-case name
        self.decls: dict[str, VarDecl] = {}  # declarations by name
        for d in pou.vars:  # each declaration
            if d.section == "VAR_EXTERNAL":  # refers to a global
                continue  # resolved through the globals
            self.decls[d.name] = d  # remember it
            self.types[d.name] = d.type  # remember the type
            self.vars[d.name] = interp.initial(d.type, d.init, self)  # initial value
        if pou.kind == "FUNCTION" and pou.return_type:  # function result variable
            self.types[pou.name] = pou.return_type  # result type
            self.vars[pou.name] = interp.initial(pou.return_type, None, self)  # default result

    def get(self, name: str) -> Any:  # read a member
        if name not in self.vars:  # unknown member
            raise StError(f"{self.type_name} has no member {name}")  # report
        return self.vars[name]  # value

    def set(self, name: str, value: Any) -> None:  # write a member
        if name not in self.vars:  # unknown member
            raise StError(f"{self.type_name} has no member {name}")  # report
        t = self.types[name]  # its type
        self.vars[name] = coerce(t.name, value) if t.name in ELEMENTARY else value  # store

    def call(self, interp: "Interpreter") -> None:  # run the body once
        interp.run_body(self)  # execute statements in this scope

    def snapshot(self) -> dict:  # member values for watch tables
        return {self.decls[k].display if k in self.decls else k: (v.snapshot() if hasattr(v, "snapshot") else v) for k, v in self.vars.items()}  # values


# ======================================================================
# Interpreter
# ======================================================================


class Interpreter:  # runs a SourceUnit
    """Creates instances, runs bodies and exposes the process image hooks."""  # class purpose

    MAX_LOOP = 1_000_000  # watchdog: loop iterations per scan

    def __init__(self, unit: SourceUnit) -> None:  # prepare globals
        self.unit = unit  # parsed source
        self.now_ms = 0  # simulated clock in milliseconds
        self.image: dict[str, Any] = {}  # process image by direct address
        self.gtypes: dict[str, TypeRef] = {}  # global types
        self.globals: dict[str, Any] = {}  # global values
        self.gdecls: dict[str, VarDecl] = {}  # global declarations
        self.loops = 0  # loop counter for the watchdog
        for d in unit.globals:  # each global
            self.gdecls[d.name] = d  # declaration
            self.gtypes[d.name] = d.type  # type
            self.globals[d.name] = self.initial(d.type, d.init, None)  # value
        self.check()  # catch unknown types early

    # ---- checks -----------------------------------------------------------
    def check(self) -> None:  # static checks: types exist
        for pou in self.unit.pous.values():  # each POU
            for d in pou.vars:  # each variable
                self._check_type(d.type, d.line)  # known type
        for d in self.unit.globals:  # each global
            self._check_type(d.type, d.line)  # known type

    def _check_type(self, t: TypeRef, line: int) -> None:  # raise for unknown types
        if t.name == "ARRAY":  # array
            self._check_type(t.elem, line)  # check the element type
        elif t.name not in ELEMENTARY and t.name not in STANDARD_FBS and t.name not in self.unit.pous:  # unknown
            raise StError(f"Unknown type {t.name}", line)  # report

    # ---- values -----------------------------------------------------------
    def make(self, t: TypeRef) -> Any:  # default value of any type
        if t.name == "ARRAY":  # array
            return ArrayValue(t, self.make)  # default elements
        if t.name in STANDARD_FBS:  # standard FB
            return STANDARD_FBS[t.name]()  # new instance
        if t.name in self.unit.pous:  # user FB
            return UserFb(self.unit.pous[t.name], self)  # new instance
        return default_value(t.name)  # elementary default

    def initial(self, t: TypeRef, init: Any, scope: Any) -> Any:  # value with its initialiser
        value = self.make(t)  # default
        if init is None:  # no initialiser
            return value  # default
        if isinstance(init, tuple) and init[0] == "arrinit":  # [1, 2, 3]
            for k, e in enumerate(init[1]):  # each value
                value.set(value.lo + k, self.eval(e, scope))  # store
            return value  # filled array
        if isinstance(init, tuple) and init[0] == "fbinit":  # (PT := T#1s)
            for n, e in init[1].items():  # each member
                value.set(n, self.eval(e, scope))  # store
            return value  # configured FB
        return coerce(t.name, self.eval(init, scope))  # elementary initial value

    def instantiate(self, pou_name: str) -> UserFb:  # make a PROGRAM instance
        pou = self.unit.pous.get(pou_name.upper())  # find it
        if pou is None:  # missing
            raise StError(f"No POU called {pou_name}")  # report
        return UserFb(pou, self)  # instance

    # ---- variable access --------------------------------------------------
    def _lookup(self, name: str, scope: UserFb | None) -> tuple[dict, str, TypeRef]:  # find where a name lives
        if scope is not None and name in scope.vars:  # local variable
            return scope.vars, name, scope.types[name]  # local store
        if name in self.globals:  # global variable
            return self.globals, name, self.gtypes[name]  # global store
        raise StError(f"Unknown variable {name}")  # not found

    def read_var(self, name: str, scope: UserFb | None) -> Any:  # value of a name
        store, key, _ = self._lookup(name, scope)  # where it lives
        return store[key]  # value

    def write_var(self, name: str, value: Any, scope: UserFb | None) -> None:  # store a value
        store, key, t = self._lookup(name, scope)  # where it lives
        decl = (scope.decls.get(key) if scope is not None and key in scope.vars else self.gdecls.get(key))  # its declaration
        if decl is not None and decl.constant:  # constants are read-only
            raise StError(f"{decl.display} is CONSTANT")  # report
        store[key] = coerce(t.name, value) if t.name in ELEMENTARY else value  # store coerced

    # ---- expressions ------------------------------------------------------
    def eval(self, e: tuple, scope: UserFb | None) -> Any:  # evaluate an expression
        kind = e[0]  # node kind
        if kind == "lit":  # literal
            return e[1]  # value
        if kind == "var":  # variable
            return self.read_var(e[1], scope)  # value
        if kind == "field":  # a.b
            return self._member(self.eval(e[1], scope)).get(e[2])  # member value
        if kind == "index":  # a[i]
            return self.eval(e[1], scope).get(self.eval(e[2], scope))  # element
        if kind == "bit":  # w.3
            return bool((int(self.eval(e[1], scope)) >> e[2]) & 1)  # one bit
        if kind == "addr":  # %IX0.0 used directly
            return self.image.get(e[1], False if "X" in e[1][2:3] or e[1][2:3].isdigit() else 0)  # image value
        if kind == "un":  # unary
            v = self.eval(e[2], scope)  # operand
            if e[1] == "-":  # negation
                return -v  # negative
            return (not v) if isinstance(v, bool) else ~int(v)  # NOT: logical or bitwise
        if kind == "bin":  # binary
            return self._binary(e[1], e[2], e[3], scope)  # compute
        if kind == "call":  # function or FB call in an expression
            return self.call(e, scope)  # result
        raise StError(f"Cannot evaluate {kind}")  # unknown node

    def _member(self, obj: Any) -> FbBase:  # make sure a value has members
        if not isinstance(obj, FbBase):  # not an FB
            raise StError("Only function block instances have members")  # report
        return obj  # the FB

    def _binary(self, op: str, le: tuple, re_: tuple, scope: UserFb | None) -> Any:  # binary operators
        if op == "AND":  # short-circuit is allowed in IEC for BOOL
            a = self.eval(le, scope)  # left
            if isinstance(a, bool):  # logical
                return a and bool(self.eval(re_, scope))  # result
            return int(a) & int(self.eval(re_, scope))  # bitwise
        if op == "OR":  # or
            a = self.eval(le, scope)  # left
            if isinstance(a, bool):  # logical
                return a or bool(self.eval(re_, scope))  # result
            return int(a) | int(self.eval(re_, scope))  # bitwise
        a = self.eval(le, scope)  # left value
        b = self.eval(re_, scope)  # right value
        if op == "XOR":  # exclusive or
            return (a != b) if isinstance(a, bool) else int(a) ^ int(b)  # logical or bitwise
        if op == "+":  # add
            return a + b  # sum
        if op == "-":  # subtract
            return a - b  # difference
        if op == "*":  # multiply
            return a * b  # product
        if op == "/":  # divide
            if b == 0:  # PLC fault
                raise StError("Division by zero")  # report
            if isinstance(a, int) and isinstance(b, int) and not isinstance(a, bool):  # integer division
                return int(a / b)  # truncate toward zero like IEC
            return a / b  # real division
        if op == "MOD":  # remainder
            if b == 0:  # IEC gives 0
                return 0  # result
            return int(math.fmod(a, b))  # sign of the dividend, like IEC
        if op == "**":  # power
            return float(a) ** float(b)  # real result
        if op == "=":  # equal
            return a == b  # comparison
        if op == "<>":  # not equal
            return a != b  # comparison
        if op == "<":  # less
            return a < b  # comparison
        if op == ">":  # greater
            return a > b  # comparison
        if op == "<=":  # less or equal
            return a <= b  # comparison
        if op == ">=":  # greater or equal
            return a >= b  # comparison
        raise StError(f"Unknown operator {op}")  # should not happen

    # ---- calls ------------------------------------------------------------
    def call(self, e: tuple, scope: UserFb | None) -> Any:  # FB call or function call
        _, callee, args, named, outs, line = e  # parts of the call node
        try:  # add the line to errors
            target = None  # FB instance being called
            if callee[0] == "field":  # a.b(...) -> FB inside an FB
                target = self.eval(callee, scope)  # the instance
            elif callee[0] == "var":  # plain name
                name = callee[1]  # upper-case name
                try:  # is it a variable?
                    target = self.read_var(name, scope)  # instance
                except StError:  # not a variable
                    target = None  # treat as function
                if not isinstance(target, FbBase):  # not an FB
                    return self._function(name, args, named, scope)  # call a function
            if not isinstance(target, FbBase):  # call on a non-FB
                raise StError("Only function blocks and functions can be called")  # report
            if args:  # positional arguments to an FB
                raise StError(f"{target.type_name} needs named inputs, for example IN := x")  # report
            for n, ex in named.items():  # each input
                target.set(n, self.eval(ex, scope))  # store it
            target.call(self)  # execute
            for n, dest in outs.items():  # each output
                value = target.get(n)  # read it
                if dest[0] == "not":  # negated output
                    value, dest = not value, dest[1]  # invert
                self.assign(dest, value, scope)  # store it
            return None  # FB calls have no value
        except StError as err:  # add line information
            if not err.line:  # no line yet
                raise StError(err.message, line) from None  # re-raise with line
            raise  # already has a line

    def _function(self, name: str, args: list, named: dict, scope: UserFb | None) -> Any:  # call a function
        if name in self.unit.pous and self.unit.pous[name].kind == "FUNCTION":  # user function
            pou = self.unit.pous[name]  # definition
            inst = UserFb(pou, self)  # fresh variables each call
            inputs = [d for d in pou.vars if d.section == "VAR_INPUT"]  # inputs in order
            for d, ex in zip(inputs, args):  # positional inputs
                inst.set(d.name, self.eval(ex, scope))  # store
            for n, ex in named.items():  # named inputs
                inst.set(n, self.eval(ex, scope))  # store
            self.run_body(inst)  # run it
            return inst.vars[name]  # result variable
        vals = [self.eval(a, scope) for a in args] + [self.eval(v, scope) for v in named.values()]  # argument values
        return call_standard_function(name, vals)  # built-in function

    # ---- statements -------------------------------------------------------
    def assign(self, target: tuple, value: Any, scope: UserFb | None) -> None:  # store into an lvalue
        kind = target[0]  # node kind
        if kind == "var":  # plain variable
            self.write_var(target[1], value, scope)  # store
        elif kind == "field":  # a.b := v
            self._member(self.eval(target[1], scope)).set(target[2], value)  # store member
        elif kind == "index":  # a[i] := v
            self.eval(target[1], scope).set(self.eval(target[2], scope), value)  # store element
        elif kind == "bit":  # w.3 := TRUE
            word = int(self.eval(target[1], scope))  # current word
            word = word | (1 << target[2]) if value else word & ~(1 << target[2])  # set or clear the bit
            self.assign(target[1], word, scope)  # store the word
        elif kind == "addr":  # %QX0.0 := v
            self.image[target[1]] = value  # write the image directly
        else:  # not assignable
            raise StError("This cannot be assigned")  # report

    def run_body(self, inst: UserFb) -> None:  # run a POU body
        try:  # RETURN ends the body
            self.exec_block(inst.pou.body, inst)  # run statements
        except _Return:  # RETURN
            pass  # done

    def exec_block(self, stmts: list, scope: UserFb | None) -> None:  # run a list of statements
        for s in stmts:  # each statement
            self.exec(s, scope)  # run it

    def exec(self, s: tuple, scope: UserFb | None) -> None:  # run one statement
        kind = s[0]  # node kind
        try:  # add line numbers to errors
            if kind == "assign":  # x := e
                self.assign(s[1], self.eval(s[2], scope), scope)  # store
            elif kind == "callst":  # fb(...);
                self.call(s[1], scope)  # run the call
            elif kind == "if":  # IF
                for cond, body in s[1]:  # each branch
                    if self.eval(cond, scope):  # condition true
                        self.exec_block(body, scope)  # run it
                        break  # only one branch
                else:  # no branch matched
                    self.exec_block(s[2], scope)  # ELSE
            elif kind == "case":  # CASE
                v = self.eval(s[1], scope)  # selector
                for labels, body in s[2]:  # each branch
                    if any(self.eval(lo, scope) <= v <= self.eval(hi, scope) for lo, hi in labels):  # match
                        self.exec_block(body, scope)  # run it
                        break  # only one branch
                else:  # no match
                    self.exec_block(s[3], scope)  # ELSE
            elif kind == "for":  # FOR
                _, var, start, end, step, body, _ = s  # parts
                i = self.eval(start, scope)  # start
                stop = self.eval(end, scope)  # end
                inc = self.eval(step, scope)  # step
                if inc == 0:  # endless loop
                    raise StError("FOR step is 0")  # refuse
                self.write_var(var, i, scope)  # set the loop variable
                try:  # EXIT leaves the loop
                    while (i <= stop) if inc > 0 else (i >= stop):  # loop test
                        self._tick()  # watchdog
                        self.exec_block(body, scope)  # body
                        i = self.read_var(var, scope) + inc  # next value
                        self.write_var(var, i, scope)  # store it
                except _Exit:  # EXIT
                    pass  # leave the loop
            elif kind == "while":  # WHILE
                try:  # EXIT leaves the loop
                    while self.eval(s[1], scope):  # loop test
                        self._tick()  # watchdog
                        self.exec_block(s[2], scope)  # body
                except _Exit:  # EXIT
                    pass  # leave the loop
            elif kind == "repeat":  # REPEAT
                try:  # EXIT leaves the loop
                    while True:  # at least once
                        self._tick()  # watchdog
                        self.exec_block(s[1], scope)  # body
                        if self.eval(s[2], scope):  # UNTIL
                            break  # done
                except _Exit:  # EXIT
                    pass  # leave the loop
            elif kind == "exit":  # EXIT
                raise _Exit()  # leave the loop
            elif kind == "return":  # RETURN
                raise _Return()  # leave the POU
        except StError as err:  # add the line number
            if not err.line and len(s) > 1 and isinstance(s[-1], int):  # statement has a line
                raise StError(err.message, s[-1]) from None  # re-raise with line
            raise  # already has one

    def _tick(self) -> None:  # count loop iterations for the watchdog
        self.loops += 1  # one more
        if self.loops > self.MAX_LOOP:  # endless loop
            raise StError("Watchdog: loop ran too long in one scan")  # PLC fault


# ======================================================================
# Standard functions
# ======================================================================

_CONV = re.compile(r"^(?:([A-Z]+)_)?TO_([A-Z]+)$")  # INT_TO_REAL, TO_REAL


def call_standard_function(name: str, v: list) -> Any:  # IEC standard functions
    n = name.upper()  # ignore case
    m = _CONV.match(n)  # type conversion?
    if m and (m.group(2) in ELEMENTARY):  # X_TO_Y
        target = m.group(2)  # result type
        x = v[0]  # value
        if target in INT_TYPES and isinstance(x, float):  # REAL to integer rounds in IEC
            x = int(round(x))  # round half away... Python rounds half to even (noted limit)
        return coerce(target, x)  # converted value
    simple = {  # one-argument maths
        "ABS": abs, "SQRT": math.sqrt, "LN": math.log, "LOG": math.log10, "EXP": math.exp,  # basic
        "SIN": math.sin, "COS": math.cos, "TAN": math.tan, "ASIN": math.asin, "ACOS": math.acos, "ATAN": math.atan,  # trig
    }  # end table
    try:  # maths errors become PLC faults
        if n in simple:  # one-argument function
            return simple[n](v[0])  # result
        if n == "TRUNC":  # drop fraction
            return int(math.trunc(v[0]))  # result
        if n == "EXPT":  # power
            return float(v[0]) ** float(v[1])  # result
        if n == "MIN":  # smallest
            return min(v)  # result
        if n == "MAX":  # largest
            return max(v)  # result
        if n == "LIMIT":  # LIMIT(MN, IN, MX)
            return max(v[0], min(v[1], v[2]))  # clamped
        if n == "SEL":  # SEL(G, IN0, IN1)
            return v[2] if v[0] else v[1]  # chosen input
        if n == "MUX":  # MUX(K, IN0, IN1, ...)
            return v[1 + int(v[0])]  # chosen input
        if n == "MOVE":  # MOVE(IN)
            return v[0]  # same value
        if n == "SHL":  # shift left
            return int(v[0]) << int(v[1])  # result (wrapped when stored)
        if n == "SHR":  # shift right
            return int(v[0]) >> int(v[1])  # result
        if n in ("AND", "OR", "XOR"):  # gates written as functions
            out = v[0]  # first input
            for x in v[1:]:  # the rest
                if isinstance(out, bool):  # logical
                    out = (out and x) if n == "AND" else (out or x) if n == "OR" else (out != x)  # combine
                else:  # bitwise
                    out = (out & x) if n == "AND" else (out | x) if n == "OR" else (out ^ x)  # combine
            return out  # result
        if n == "NOT":  # NOT(x)
            return (not v[0]) if isinstance(v[0], bool) else ~int(v[0])  # result
        if n == "LEN":  # string length
            return len(v[0])  # result
        if n == "CONCAT":  # join strings
            return "".join(str(x) for x in v)  # result
    except (ValueError, ZeroDivisionError, IndexError) as err:  # bad argument
        raise StError(f"{n}: {err}") from None  # PLC fault
    raise StError(f"Unknown function {name}")  # not a standard function
