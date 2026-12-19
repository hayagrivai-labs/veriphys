"""Deterministic point generation.

A rotated Halton sequence is used instead of a library generator, so that a frozen plan does not
depend on the installed SciPy version. All values are rounded to 12 significant digits.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from veriphys.canonical import round_sig
from veriphys.problems.points import CasePoint, DomainAxis

_PRIMES: tuple[int, ...] = (
    2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59, 61, 67, 71,
    73, 79, 83, 89, 97, 101, 103, 107, 109, 113, 127, 131,
)  # fmt: skip


def derive_seed(seed: int, label: str) -> int:
    """Derive an independent 63-bit seed for a named purpose."""
    return int.from_bytes(hashlib.sha256(f"{seed}:{label}".encode()).digest()[:8], "big") >> 1


def unit_values(seed: int, label: str, count: int) -> list[float]:
    """Deterministic values in [0, 1) for a named purpose."""
    values = []
    for index in range(count):
        raw = hashlib.sha256(f"{seed}:{label}:{index}".encode()).digest()[:6]
        values.append(int.from_bytes(raw, "big") / 2**48)
    return values


def _radical_inverse(index: int, base: int) -> float:
    result, fraction = 0.0, 1.0 / base
    while index > 0:
        index, digit = divmod(index, base)
        result += digit * fraction
        fraction /= base
    return result


def clamp(axis: DomainAxis, value: float) -> float:
    return min(max(round_sig(value), axis.minimum), axis.maximum)


def varying(axes: Sequence[DomainAxis]) -> list[DomainAxis]:
    return [axis for axis in axes if axis.width > 0]


def quasi_random_points(
    base: CasePoint, axes: Sequence[DomainAxis], count: int, seed: int
) -> list[CasePoint]:
    """Rotated Halton points over every axis with a non-empty range."""
    active = varying(axes)
    shifts = unit_values(seed, "halton-rotation", len(active))
    points = []
    for index in range(1, count + 1):
        point = base
        for axis, prime, shift in zip(active, _PRIMES, shifts, strict=False):
            unit = (_radical_inverse(index, prime) + shift) % 1.0
            point = point.replace(axis, clamp(axis, axis.minimum + unit * axis.width))
        if all(axis.contains(point.value(axis)) for axis in active):
            points.append(point)
    return points


def boundary_points(base: CasePoint, axes: Sequence[DomainAxis]) -> list[CasePoint]:
    """Each axis at each limit with the others nominal, plus the two extreme corners."""
    active = varying(axes)
    points = []
    for axis in active:
        for limit in (axis.minimum, axis.maximum):
            points.append(base.replace(axis, limit))
    for pick in ("minimum", "maximum"):
        corner = base
        for axis in active:
            corner = corner.replace(axis, getattr(axis, pick))
        points.append(corner)
    inside = [p for p in points if all(axis.contains(p.value(axis)) for axis in active)]
    return unique_points(inside)


def unique_points(points: Sequence[CasePoint]) -> list[CasePoint]:
    """Drop repeated points and keep the order."""
    seen: set[tuple[tuple[str, float], ...]] = set()
    result = []
    for point in points:
        key = (*sorted(point.parameters.items()), *sorted(point.initial.items()))
        if key not in seen:
            seen.add(key)
            result.append(point)
    return result
