"""Input points inside a declared operating domain."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from veriphys.contracts.models import Bounds
from veriphys.errors import DomainViolationError


@dataclass(frozen=True)
class DomainAxis:
    """One independently varied input and its declared limits."""

    group: Literal["parameters", "initial"]
    name: str
    minimum: float
    maximum: float
    nominal: float
    bounds: Bounds

    @property
    def width(self) -> float:
        return self.maximum - self.minimum

    def contains(self, value: float) -> bool:
        return self.minimum <= value <= self.maximum and satisfies(value, self.bounds)


@dataclass(frozen=True)
class CasePoint:
    """Parameter values by name and, for ODEs, initial values by state symbol."""

    parameters: Mapping[str, float]
    initial: Mapping[str, float]

    def to_dict(self) -> dict[str, dict[str, float]]:
        return {"parameters": dict(self.parameters), "initial": dict(self.initial)}

    def value(self, axis: DomainAxis) -> float:
        source = self.parameters if axis.group == "parameters" else self.initial
        return source[axis.name]

    def replace(self, axis: DomainAxis, value: float) -> CasePoint:
        parameters, initial = dict(self.parameters), dict(self.initial)
        (parameters if axis.group == "parameters" else initial)[axis.name] = value
        return CasePoint(parameters, initial)


def satisfies(value: float, bounds: Bounds) -> bool:
    """Check strict and non-strict bounds. NaN satisfies nothing that is bounded."""
    return (
        (bounds.gt is None or value > bounds.gt)
        and (bounds.gte is None or value >= bounds.gte)
        and (bounds.lt is None or value < bounds.lt)
        and (bounds.lte is None or value <= bounds.lte)
    )


def require_inside(point: CasePoint, axes: tuple[DomainAxis, ...]) -> None:
    """Raise unless the point names exactly the declared inputs, all inside their limits."""
    for group, values in (("parameters", point.parameters), ("initial", point.initial)):
        expected = {axis.name for axis in axes if axis.group == group}
        if set(values) != expected:
            raise DomainViolationError(
                f"point must define {group} {sorted(expected)}, got {sorted(values)}"
            )
    for axis in axes:
        value = point.value(axis)
        if not axis.contains(value):
            raise DomainViolationError(
                f"{axis.group}.{axis.name}={value!r} is outside the declared domain "
                f"[{axis.minimum:g}, {axis.maximum:g}]"
            )


def is_inside(point: CasePoint, axes: tuple[DomainAxis, ...]) -> bool:
    return all(axis.contains(point.value(axis)) for axis in axes)
