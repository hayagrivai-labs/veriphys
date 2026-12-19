"""A small arithmetic language for contract text.

Contract text never reaches ``eval``, ``exec``, ``compile`` or ``sympy.sympify``. The grammar is:

    expression := term (("+" | "-") term)*
    term       := factor (("*" | "/") factor)*
    factor     := ("+" | "-") factor | power
    power      := atom ("**" ["-"] NUMBER)?
    atom       := NUMBER | NAME | FUNCTION "(" expression ")" | "(" expression ")"

Names must be declared by the contract. Exponents are numeric literals with magnitude at most 16.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from veriphys.errors import ExpressionError

MAX_LENGTH = 2000
MAX_NODES = 400
MAX_DEPTH = 40
MAX_EXPONENT = 16.0

FUNCTIONS: dict[str, Callable[[Any], Any]] = {
    "abs": np.abs,
    "cos": np.cos,
    "cosh": np.cosh,
    "exp": np.exp,
    "log": np.log,
    "sin": np.sin,
    "sinh": np.sinh,
    "sqrt": np.sqrt,
    "tan": np.tan,
    "tanh": np.tanh,
}
CONSTANTS: dict[str, float] = {"pi": math.pi}
RESERVED_NAMES = frozenset(FUNCTIONS) | frozenset(CONSTANTS)


@dataclass(frozen=True)
class Num:
    value: float


@dataclass(frozen=True)
class Sym:
    name: str


@dataclass(frozen=True)
class Neg:
    operand: Node


@dataclass(frozen=True)
class Bin:
    op: str  # one of + - * /
    left: Node
    right: Node


@dataclass(frozen=True)
class Pow:
    base: Node
    exponent: float


@dataclass(frozen=True)
class Call:
    function: str
    argument: Node


Node = Num | Sym | Neg | Bin | Pow | Call

_TOKEN = re.compile(
    r"\s*(?:(?P<num>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"|(?P<name>[A-Za-z][A-Za-z0-9_]*)"
    r"|(?P<op>\*\*|[-+*/()]))"
)


def _tokenise(text: str) -> list[tuple[str, str]]:
    if len(text) > MAX_LENGTH:
        raise ExpressionError(f"expression is longer than {MAX_LENGTH} characters")
    tokens: list[tuple[str, str]] = []
    position = 0
    stripped = text.rstrip()
    while position < len(stripped):
        match = _TOKEN.match(stripped, position)
        if match is None:
            raise ExpressionError(
                f"unexpected character {stripped[position:].lstrip()[:1]!r} in expression {text!r}"
            )
        kind = match.lastgroup
        assert kind is not None
        tokens.append((kind, match.group(kind)))
        position = match.end()
    if len(tokens) > 2 * MAX_NODES:
        raise ExpressionError("expression has too many tokens")
    return tokens


class _Parser:
    def __init__(self, text: str, allowed: frozenset[str] | None) -> None:
        self.text = text
        self.tokens = _tokenise(text)
        self.position = 0
        self.allowed = allowed
        self.nodes = 0
        self.depth = 0

    def fail(self, message: str) -> ExpressionError:
        return ExpressionError(f"{message} in expression {self.text!r}")

    def peek(self) -> tuple[str, str]:
        return self.tokens[self.position] if self.position < len(self.tokens) else ("end", "")

    def take(self) -> tuple[str, str]:
        token = self.peek()
        self.position += 1
        return token

    def count(self, node: Node) -> Node:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise self.fail("too many nodes")
        return node

    def parse(self) -> Node:
        if not self.tokens:
            raise self.fail("nothing to parse")
        node = self.expression()
        if self.peek()[0] != "end":
            raise self.fail(f"unexpected {self.peek()[1]!r}")
        return node

    def expression(self) -> Node:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise self.fail("nesting is too deep")
        node = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            node = self.count(Bin(op, node, self.term()))
        self.depth -= 1
        return node

    def term(self) -> Node:
        node = self.factor()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            node = self.count(Bin(op, node, self.factor()))
        return node

    def factor(self) -> Node:
        negative = False
        while self.peek() in (("op", "+"), ("op", "-")):
            negative ^= self.take()[1] == "-"
        node = self.power()
        return self.count(Neg(node)) if negative else node

    def power(self) -> Node:
        node = self.atom()
        if self.peek() != ("op", "**"):
            return node
        self.take()
        sign = 1.0
        if self.peek() == ("op", "-"):
            self.take()
            sign = -1.0
        kind, value = self.take()
        if kind != "num":
            raise self.fail("exponents must be numeric literals")
        exponent = sign * float(value)
        if abs(exponent) > MAX_EXPONENT:
            raise self.fail(f"exponent magnitude exceeds {MAX_EXPONENT:g}")
        if self.peek() == ("op", "**"):
            raise self.fail("chained powers are not allowed")
        return self.count(Pow(node, exponent))

    def atom(self) -> Node:
        kind, value = self.take()
        if kind == "num":
            number = float(value)
            if not math.isfinite(number):
                raise self.fail("numeric literal is not finite")
            return self.count(Num(number))
        if kind == "name":
            if value in FUNCTIONS:
                if self.take() != ("op", "("):
                    raise self.fail(f"function {value!r} needs parentheses")
                argument = self.expression()
                self.close()
                return self.count(Call(value, argument))
            if value not in CONSTANTS and self.allowed is not None and value not in self.allowed:
                raise self.fail(f"unknown symbol {value!r}")
            return self.count(Sym(value))
        if (kind, value) == ("op", "("):
            node = self.expression()
            self.close()
            return node
        raise self.fail(f"unexpected {value!r}" if value else "unexpected end")

    def close(self) -> None:
        if self.take() != ("op", ")"):
            raise self.fail("missing closing parenthesis")


def parse_expression(text: str, allowed_symbols: Collection[str] | None = None) -> Node:
    """Parse ``text``; every name must be in ``allowed_symbols`` when that is given."""
    allowed = None if allowed_symbols is None else frozenset(allowed_symbols)
    return _Parser(text, allowed).parse()


def walk(node: Node) -> Iterator[Node]:
    """Yield ``node`` and all its descendants."""
    yield node
    if isinstance(node, Neg):
        yield from walk(node.operand)
    elif isinstance(node, Bin):
        yield from walk(node.left)
        yield from walk(node.right)
    elif isinstance(node, Pow):
        yield from walk(node.base)
    elif isinstance(node, Call):
        yield from walk(node.argument)


def symbols(node: Node) -> frozenset[str]:
    """Return declared names used by ``node`` (constants excluded)."""
    return frozenset(
        item.name for item in walk(node) if isinstance(item, Sym) and item.name not in CONSTANTS
    )


Compiled = Callable[[Mapping[str, Any]], Any]


def compile_expression(node: Node) -> Compiled:
    """Turn a node into nested closures. No Python source code is generated."""
    if isinstance(node, Num):
        value = node.value
        return lambda env: value
    if isinstance(node, Sym):
        name = node.name
        if name in CONSTANTS:
            constant = CONSTANTS[name]
            return lambda env: constant
        return lambda env: env[name]
    if isinstance(node, Neg):
        operand = compile_expression(node.operand)
        return lambda env: -operand(env)
    if isinstance(node, Pow):
        base, exponent = compile_expression(node.base), node.exponent
        return lambda env: np.power(np.asarray(base(env), dtype=np.float64), exponent)
    if isinstance(node, Call):
        function, argument = FUNCTIONS[node.function], compile_expression(node.argument)
        return lambda env: function(argument(env))
    left, right = compile_expression(node.left), compile_expression(node.right)
    if node.op == "+":
        return lambda env: left(env) + right(env)
    if node.op == "-":
        return lambda env: left(env) - right(env)
    if node.op == "*":
        return lambda env: left(env) * right(env)
    return lambda env: np.divide(left(env), right(env))


def evaluate(node: Node, env: Mapping[str, Any]) -> Any:
    """Evaluate once. Non-finite results are returned as such; callers must check them."""
    with np.errstate(all="ignore"):
        return compile_expression(node)(env)


def to_text(node: Node) -> str:
    """Render a node unambiguously; the result parses back to an equivalent node."""
    if isinstance(node, Num):
        return repr(node.value)
    if isinstance(node, Sym):
        return node.name
    if isinstance(node, Neg):
        return f"(-{to_text(node.operand)})"
    if isinstance(node, Bin):
        return f"({to_text(node.left)} {node.op} {to_text(node.right)})"
    if isinstance(node, Pow):
        return f"({to_text(node.base)})**{node.exponent!r}"
    return f"{node.function}({to_text(node.argument)})"


def to_sympy(node: Node, table: Mapping[str, Any]) -> Any:
    """Build a SymPy expression structurally, without any string parsing."""
    import sympy

    if isinstance(node, Num):
        return (
            sympy.Integer(int(node.value))
            if node.value.is_integer()
            else sympy.Rational(repr(node.value))
        )
    if isinstance(node, Sym):
        return sympy.pi if node.name == "pi" else table[node.name]
    if isinstance(node, Neg):
        return -to_sympy(node.operand, table)
    if isinstance(node, Pow):
        return to_sympy(node.base, table) ** to_sympy(Num(node.exponent), table)
    if isinstance(node, Call):
        function = sympy.Abs if node.function == "abs" else getattr(sympy, node.function)
        return function(to_sympy(node.argument, table))
    left, right = to_sympy(node.left, table), to_sympy(node.right, table)
    if node.op == "+":
        return left + right
    if node.op == "-":
        return left - right
    if node.op == "*":
        return left * right
    return left / right


def additive_terms(node: Node) -> list[Node]:
    """Split a sum into signed terms, e.g. ``a - b`` into ``[a, -b]``."""
    if isinstance(node, Bin) and node.op in "+-":
        right = additive_terms(node.right)
        if node.op == "-":
            right = [item.operand if isinstance(item, Neg) else Neg(item) for item in right]
        return additive_terms(node.left) + right
    if isinstance(node, Neg):
        return [
            item.operand if isinstance(item, Neg) else Neg(item)
            for item in additive_terms(node.operand)
        ]
    return [node]


def join_terms(terms: list[Node]) -> Node:
    """Inverse of :func:`additive_terms`; an empty list is zero."""
    if not terms:
        return Num(0.0)
    result = terms[0]
    for term in terms[1:]:
        result = Bin("+", result, term)
    return result


def substitute(node: Node, replacements: Mapping[str, Node]) -> Node:
    """Replace symbols by nodes."""
    if isinstance(node, Sym):
        return replacements.get(node.name, node)
    if isinstance(node, Neg):
        return Neg(substitute(node.operand, replacements))
    if isinstance(node, Bin):
        return Bin(
            node.op, substitute(node.left, replacements), substitute(node.right, replacements)
        )
    if isinstance(node, Pow):
        return Pow(substitute(node.base, replacements), node.exponent)
    if isinstance(node, Call):
        return Call(node.function, substitute(node.argument, replacements))
    return node
