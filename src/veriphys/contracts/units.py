"""Dimensional analysis of contract expressions, using Pint for unit definitions."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import pint

from veriphys.contracts.expressions import Bin, Call, Neg, Node, Num, Pow, Sym, to_text
from veriphys.errors import UnitError, UnitScaleError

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


@dataclass(frozen=True)
class Dimension:
    """Exponents of the base dimensions, and the size of the unit in base units."""

    vector: Mapping[str, float]
    scale: float = 1.0

    def same_dimensions(self, other: Dimension) -> bool:
        return not _combine(self.vector, other.vector, -1.0)

    def same_scale(self, other: Dimension) -> bool:
        return abs(self.scale - other.scale) <= 1e-9 * abs(other.scale)


def dimensions_of(text: str) -> Dimension | None:
    """Return the dimension and scale of a unit, or ``None`` for ``unknown``."""
    if text == UNKNOWN:
        return None
    unit = parse_unit(text)
    vector = {str(name): float(power) for name, power in dict(unit.dimensionality).items()}
    return Dimension(vector, float(_registry().Quantity(1.0, unit).to_base_units().magnitude))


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


def describe(item: Dimension) -> str:
    """Render a dimension for a message."""
    if not item.vector:
        return "dimensionless"
    return " ".join(
        name if power == 1 else f"{name}^{power:g}" for name, power in sorted(item.vector.items())
    )


def require_same(first: Dimension, second: Dimension, what: str) -> None:
    """Raise unless both have the same dimension and the same scale."""
    if not first.same_dimensions(second):
        raise UnitError(f"{what}: {describe(first)} against {describe(second)}")
    if not first.same_scale(second):
        raise UnitScaleError(
            f"{what}: the units have the same dimension, but one is "
            f"{first.scale / second.scale:g} times the other. Declare units that fit together, "
            "for example mm with mm/s; a number in an expression carries no unit"
        )


def _is_zero(node: Node) -> bool:
    return isinstance(node, Num) and node.value == 0.0


def infer_dimensions(node: Node, symbol_units: Mapping[str, str]) -> Dimension | None:
    """Infer the dimension and unit scale of an expression.

    Returns ``None`` when an ``unknown`` unit prevents a conclusion. Raises :class:`UnitError` when
    unlike quantities are added, or a function argument is not a pure number. Units of the same
    dimension but different size, such as m and mm, are unlike too. A literal zero matches any
    dimension.
    """
    if isinstance(node, Num):
        return Dimension({})
    if isinstance(node, Sym):
        return Dimension({}) if node.name == "pi" else dimensions_of(symbol_units[node.name])
    if isinstance(node, Neg):
        return infer_dimensions(node.operand, symbol_units)
    if isinstance(node, Pow):
        return _power(infer_dimensions(node.base, symbol_units), node.exponent)
    if isinstance(node, Call):
        argument = infer_dimensions(node.argument, symbol_units)
        if argument is None or node.function == "abs":
            return argument
        if node.function == "sqrt":
            return _power(argument, 0.5)
        what = f"argument {to_text(node.argument)} of {node.function} must be a pure number"
        require_same(argument, Dimension({}), what)
        return argument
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
        require_same(left, right, f"cannot combine {to_text(node.left)} with {to_text(node.right)}")
        return left
    if left is None or right is None:
        return None
    sign = 1.0 if node.op == "*" else -1.0
    return Dimension(
        _combine(left.vector, right.vector, sign), left.scale * float(right.scale**sign)
    )


def _power(base: Dimension | None, exponent: float) -> Dimension | None:
    if base is None:
        return None
    return Dimension(
        _clean({name: power * exponent for name, power in base.vector.items()}),
        float(base.scale**exponent),
    )
