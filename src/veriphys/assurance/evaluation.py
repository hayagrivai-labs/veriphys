"""Evaluate validators at points, using whatever an execution session returns."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from veriphys.problems import CasePoint
from veriphys.runners.base import ExecutionSession
from veriphys.validators.base import CheckContext, Validator
from veriphys.validators.decision import Measurement, PointStatus


@dataclass(frozen=True)
class PointResult:
    """Verdict at one point, with the runs it rests on."""

    point: CasePoint
    status: PointStatus
    measurement: Measurement | None
    reason: str
    request_digests: tuple[str, ...]

    @property
    def ratio(self) -> float:
        """Error as a fraction of the limit; 0 when nothing was measured."""
        value = self.measurement.ratio if self.measurement else None
        return 0.0 if value is None else value


def evaluate_points(
    validator: Validator,
    context: CheckContext,
    points: Sequence[CasePoint],
    session: ExecutionSession,
) -> list[PointResult]:
    """Run every needed request as one batch, then judge each point.

    If any run of a point gives no valid output, the point is inconclusive for this validator. The
    missing output itself is judged by the interface obligation, so it is never lost.
    """
    plans = [validator.requests(context, point) for point in points]
    outcomes = session.run([request for plan in plans for request in plan])
    results = []
    position = 0
    for point, plan in zip(points, plans, strict=True):
        mine = outcomes[position : position + len(plan)]
        position += len(plan)
        digests = tuple(request.digest for request in plan)
        bad = next((item for item in mine if not item.ok), None)
        if bad is not None:
            reason = f"{bad.status}: {bad.message}"
            results.append(PointResult(point, "INCONCLUSIVE", None, reason, digests))
            continue
        scale = context.problem.output_scale
        arrays = [item.values * scale for item in mine if item.values is not None]
        measurement = validator.evaluate(context, plan, arrays)
        results.append(
            PointResult(point, measurement.status, measurement, measurement.summary, digests)
        )
    return results
