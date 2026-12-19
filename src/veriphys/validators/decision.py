"""The only place where a number becomes a verdict."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

from veriphys.contracts.models import Tolerance
from veriphys.runners.protocol import FloatArray

PointStatus = Literal["PASS", "FAIL", "INCONCLUSIVE"]


@dataclass(frozen=True)
class Measurement:
    """Result of one predicate at one input point.

    ``informative`` is false when the point could not have exposed a defect, for example because
    the reference solution is identically zero there.
    """

    status: PointStatus
    observed: float | None
    allowed: float | None
    summary: str
    informative: bool = True
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def ratio(self) -> float | None:
        """Observed error as a fraction of the allowed error; above 1 is a violation."""
        if self.observed is None or not self.allowed:
            return None
        return self.observed / self.allowed


def decide(error: float, allowed: float) -> PointStatus:
    """PASS iff ``error <= allowed``. Anything that is not a valid comparison is inconclusive."""
    if not (math.isfinite(error) and math.isfinite(allowed)) or error < 0 or allowed < 0:
        return "INCONCLUSIVE"
    return "PASS" if error <= allowed else "FAIL"


def norm(values: FloatArray, kind: str) -> float:
    """Maximum or root-mean-square magnitude."""
    if values.size == 0:
        return math.nan
    largest = float(np.max(np.abs(values)))
    if kind == "max" or largest == 0 or not math.isfinite(largest):
        return largest
    # Scaled first, so that squaring a huge but finite error cannot overflow.
    return largest * float(np.sqrt(np.mean(np.square(values / largest))))


def compare(
    errors: Sequence[FloatArray],
    references: Sequence[FloatArray],
    names: Sequence[str],
    units: Sequence[str],
    tolerance: Tolerance,
    what: str,
) -> Measurement:
    """Compare each component against ``absolute + relative * norm(reference)``.

    Components are never mixed, because they may have different units. The component that is
    closest to, or furthest beyond, its own limit is reported.
    """
    rows: list[dict[str, Any]] = []
    for error, reference, name, unit in zip(errors, references, names, units, strict=True):
        size = norm(error, tolerance.norm)
        scale = norm(reference, tolerance.norm)
        allowed = tolerance.absolute + tolerance.relative * scale
        rows.append(
            {
                "component": name,
                "unit": unit,
                "error": size,
                "allowed": allowed,
                "reference_norm": scale,
                "status": decide(size, allowed),
            }
        )
    order = {"FAIL": 2, "INCONCLUSIVE": 1, "PASS": 0}
    worst = max(
        rows,
        key=lambda row: (
            order[row["status"]],
            row["error"] / row["allowed"] if row["allowed"] else math.inf,
        ),
    )
    return Measurement(
        status=worst["status"],
        observed=worst["error"],
        allowed=worst["allowed"],
        summary=(
            f"{what}: {worst['component']} {tolerance.norm}-norm {worst['error']:.3g} "
            f"{worst['unit']}, allowed {worst['allowed']:.3g} {worst['unit']}"
        ),
        informative=any(row["reference_norm"] > 0 for row in rows),
        details={"components": rows, "norm": tolerance.norm},
    )
