"""Dimensional analysis of contract expressions, using Pint for unit definitions."""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

import pint

from veriphys.contracts.expressions import Bin, Call, Neg, Node, Num, Pow, Sym, to_text
from veriphys.errors import UnitError

UNKNOWN = "unknown"
DIMENSIONLESS = "1"

_UNIT_TEXT = re.compile(r"^[A-Za-z0-9_*/^.() \-]{1,80}$")
_EXCESSIVE = re.compile(r"\d{4,}|\^\s*-?\s*\d{2,}|\*\*\s*-?\s*\d{2,}|(?:\^|\*\*)[^*/^]*(?:\^|\*\*)")


@lru_cache(maxsize=1)
def _registry() -> Any:
    return pint.UnitRegistry()


@lru_cache(maxsize=512)
def parse_unit(text: str) -> Any:
    """Parse a unit string after restricting its alphabet and exponents."""
    if not _UNIT_TEXT.fullmatch(text) or _EXCESSIVE.search(text):
        raise UnitError(f"unit {text!r} is not in the supported form, e.g. 'kg*m/s^2'")
    if text.strip() == DIMENSIONLESS:
        return _registry().dimensionless
    try:
        unit = _registry().parse_units(text)
        # Offset units such as degC cannot be multiplied meaningfully.
        _registry().Quantity(1.0, unit).to_base_units()
        offset = _registry().Quantity(0.0, unit).to_base_units().magnitude != 0.0
    except Exception as exc:
        raise UnitError(f"unit {text!r} is not recognised: {type(exc).__name__}") from exc
    if offset:
        raise UnitError(f"unit {text!r} has an offset; use an absolute or difference unit")
    return unit


def dimensions_of(text: str) -> dict[str, float] | None:
    """Return the dimension vector of a unit, or ``None`` for ``unknown``."""
    if text == UNKNOWN:
        return None
    return {
        str(name): float(power) for name, power in dict(parse_unit(text).dimensionality).items()
    }


def conversion_factor(source: str, target: str) -> float:
    """Return the factor that converts a value in ``source`` to ``target``."""
    if source == target:
        return 1.0
    if UNKNOWN in (source, target):
        raise UnitError("cannot convert values whose unit is unknown")
    try:
        return float(_registry().Quantity(1.0, parse_unit(source)).to(parse_unit(target)).magnitude)
    except pint.DimensionalityError as exc:
        raise UnitError(f"cannot convert {source!r} to {target!r}") from exc


def _clean(vector: Mapping[str, float]) -> dict[str, float]:
    return {name: power for name, power in vector.items() if abs(power) > 1e-12}


def _combine(
    left: Mapping[str, float], right: Mapping[str, float], sign: float
) -> dict[str, float]:
    names = set(left) | set(right)
    return _clean({name: left.get(name, 0.0) + sign * right.get(name, 0.0) for name in names})


def same_dimensions(left: Mapping[str, float], right: Mapping[str, float]) -> bool:
    return not _combine(left, right, -1.0)


def describe(vector: Mapping[str, float]) -> str:
    """Render a dimension vector for a message."""
    if not vector:
        return "dimensionless"
    return " ".join(
        name if power == 1 else f"{name}^{power:g}" for name, power in sorted(vector.items())
    )


def _is_zero(node: Node) -> bool:
    return isinstance(node, Num) and node.value == 0.0


def infer_dimensions(node: Node, symbol_units: Mapping[str, str]) -> dict[str, float] | None:
    """Infer the dimension of an expression.

    Returns ``None`` when an ``unknown`` unit prevents a conclusion. Raises :class:`UnitError` when
    unlike quantities are added, or a function argument is not dimensionless. A literal zero
    matches any dimension.
    """
    if isinstance(node, Num):
        return {}
    if isinstance(node, Sym):
        return {} if node.name == "pi" else dimensions_of(symbol_units[node.name])
    if isinstance(node, Neg):
        return infer_dimensions(node.operand, symbol_units)
    if isinstance(node, Pow):
        base = infer_dimensions(node.base, symbol_units)
        if base is None:
            return None
        return _clean({name: power * node.exponent for name, power in base.items()})
    if isinstance(node, Call):
        argument = infer_dimensions(node.argument, symbol_units)
        if argument is None:
            return None
        if node.function == "abs":
            return argument
        if node.function == "sqrt":
            return _clean({name: power / 2 for name, power in argument.items()})
        if argument:
            raise UnitError(
                f"argument of {node.function} must be dimensionless, "
                f"but {to_text(node.argument)} has dimension {describe(argument)}"
            )
        return {}
    assert isinstance(node, Bin)
    left = infer_dimensions(node.left, symbol_units)
    right = infer_dimensions(node.right, symbol_units)
    if node.op in "+-":
        if _is_zero(node.left):
            return right
        if _is_zero(node.right):
            return left
        if left is None or right is None:
            return None
        if not same_dimensions(left, right):
            raise UnitError(
                f"cannot combine {to_text(node.left)} [{describe(left)}] "
                f"with {to_text(node.right)} [{describe(right)}]"
            )
        return left
    if left is None or right is None:
        return None
    return _combine(left, right, 1.0 if node.op == "*" else -1.0)
