"""Evaluate contract expressions to 50 digits, with their first two derivatives.

A value is a Taylor jet ``(f, f', f'')`` in one chosen variable. The cost grows linearly with the
length of an expression. Symbolic differentiation has no such bound, so a hostile contract could
keep it busy for hours.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import mpmath

from veriphys.contracts.expressions import Bin, Call, Neg, Node, Num, Pow, Sym
from veriphys.errors import ExpressionError

Jet = tuple[Any, Any, Any]

_mp = mpmath.mp.clone()
_mp.dps = 50
# Just beyond the range of a 64-bit float. It also bounds the cost of exp and sin.
_LARGEST = _mp.mpf("1e320")


def number(value: float | str) -> Any:
    """The decimal that the shortest text of a float shows, at full precision."""
    return _mp.mpf(value if isinstance(value, str) else repr(value))


def constant(value: Any) -> Jet:
    return value, _mp.zero, _mp.zero


def variable(value: Any) -> Jet:
    """The variable with respect to which derivatives are taken."""
    return value, _mp.one, _mp.zero


def _checked(value: Any) -> Any:
    if not _mp.isfinite(value) or abs(value) > _LARGEST:
        raise ExpressionError("the value leaves the range of floating-point numbers")
    return value


def _chain(value: Any, first: Any, second: Any, inner: Jet) -> Jet:
    _, d1, d2 = inner
    return _checked(value), first * d1, second * d1 * d1 + first * d2


def _positive(value: Any, name: str) -> Any:
    if value <= 0:
        raise ExpressionError(f"{name} is not differentiable at {_mp.nstr(value, 6)}")
    return value


def _tangent(x: Any, tangent: Callable[[Any], Any], sign: int) -> tuple[Any, Any, Any]:
    value = tangent(x)
    slope = 1 + sign * value * value
    return value, slope, 2 * sign * value * slope


# Each function returns its value and first two derivatives.
_FUNCTIONS: dict[str, Callable[[Any], tuple[Any, Any, Any]]] = {
    "abs": lambda x: (abs(x), _mp.sign(x), _mp.zero),
    "cos": lambda x: (_mp.cos(x), -_mp.sin(x), -_mp.cos(x)),
    "cosh": lambda x: (_mp.cosh(x), _mp.sinh(x), _mp.cosh(x)),
    "exp": lambda x: (_mp.exp(x),) * 3,
    "log": lambda x: (_mp.log(_positive(x, "log")), 1 / x, -1 / x**2),
    "sin": lambda x: (_mp.sin(x), _mp.cos(x), -_mp.sin(x)),
    "sinh": lambda x: (_mp.sinh(x), _mp.cosh(x), _mp.sinh(x)),
    "sqrt": lambda x: _power(x, 0.5),
    "tan": lambda x: _tangent(x, _mp.tan, 1),
    "tanh": lambda x: _tangent(x, _mp.tanh, -1),
}
_GROWING = frozenset({"exp", "sinh", "cosh"})


def _power(x: Any, exponent: float) -> tuple[Any, Any, Any]:
    if exponent == 0:
        return _mp.one, _mp.zero, _mp.zero
    if exponent.is_integer():
        n = int(exponent)
        if x == 0 and n < 0:
            raise ExpressionError("division by zero")
        return (
            x**n,
            n * x ** (n - 1) if x != 0 or n > 1 else _mp.mpf(n == 1),
            n * (n - 1) * x ** (n - 2) if x != 0 or n > 2 else _mp.mpf(2 * (n == 2)),
        )
    p = number(exponent)
    _positive(x, "a power with a fractional exponent")
    return x**p, p * x ** (p - 1), p * (p - 1) * x ** (p - 2)


def _is_constant(item: Jet) -> bool:
    return bool(item[1] == 0 and item[2] == 0)


def jet(node: Node, env: Mapping[str, Jet]) -> Jet:
    """Evaluate ``node``. Raises ``ExpressionError`` where it is not defined or not smooth."""
    if isinstance(node, Num):
        return constant(number(node.value))
    if isinstance(node, Sym):
        return constant(+_mp.pi) if node.name == "pi" else env[node.name]
    if isinstance(node, Neg):
        a = jet(node.operand, env)
        return -a[0], -a[1], -a[2]
    if isinstance(node, Pow | Call):
        a = jet(node.base if isinstance(node, Pow) else node.argument, env)
        root = isinstance(node, Call) and node.function == "sqrt"
        exponent = node.exponent if isinstance(node, Pow) else 0.5
        if a[0] == 0 and _is_constant(a) and (root or isinstance(node, Pow)) and exponent > 0:
            return constant(_mp.zero)  # defined, although the power is not differentiable there
        if isinstance(node, Pow):
            return _chain(*_power(a[0], exponent), a)
        if node.function in _GROWING and a[0] > 1000:
            raise ExpressionError("the value leaves the range of floating-point numbers")
        return _chain(*_FUNCTIONS[node.function](a[0]), a)
    assert isinstance(node, Bin)
    a, b = jet(node.left, env), jet(node.right, env)
    if node.op == "+":
        return _checked(a[0] + b[0]), a[1] + b[1], a[2] + b[2]
    if node.op == "-":
        return _checked(a[0] - b[0]), a[1] - b[1], a[2] - b[2]
    if node.op == "*":
        return (
            _checked(a[0] * b[0]),
            a[1] * b[0] + a[0] * b[1],
            (a[2] * b[0] + 2 * a[1] * b[1] + a[0] * b[2]),
        )
    if b[0] == 0:
        raise ExpressionError("division by zero")
    value = _checked(a[0] / b[0])
    first = (a[1] - value * b[1]) / b[0]
    return value, first, (a[2] - 2 * first * b[1] - value * b[2]) / b[0]
