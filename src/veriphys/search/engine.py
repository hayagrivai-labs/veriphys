"""Bounded, deterministic search for counterexamples to one obligation.

The priority of a region is the error-to-limit ratio already observed there. It decides where to
spend budget and is not a probability. Only a violated predicate counts as a counterexample.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, ClassVar

from veriphys.assurance.evaluation import PointResult, evaluate_points
from veriphys.canonical import round_sig
from veriphys.contracts.models import Search
from veriphys.problems.points import CasePoint, DomainAxis
from veriphys.runners.base import ExecutionSession
from veriphys.search.sampling import (
    clamp,
    derive_seed,
    quasi_random_points,
    unique_points,
    unit_values,
    varying,
)
from veriphys.validators.base import CheckContext, Validator

EXPLORATION_SHARE = 0.3
BOX_WIDTHS = (0.25, 0.12, 0.06, 0.03)
LEADERS = 3


@dataclass
class SearchOutcome:
    """What the search did and found."""

    cases: int = 0
    rounds: int = 0
    inconclusive: int = 0
    best: PointResult | None = None
    original: PointResult | None = None
    minimised: PointResult | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    request_digests: set[str] = field(default_factory=set)


class SearchStrategy(ABC):
    """Chooses further points for one obligation and simplifies a violating one.

    A strategy proposes points. Only the validator decides whether a point is a violation.
    """

    id: ClassVar[str]
    version: ClassVar[str]
    summary: ClassVar[str]

    @abstractmethod
    def explore(
        self,
        validator: Validator,
        context: CheckContext,
        session: ExecutionSession,
        known: list[PointResult],
        policy: Search,
        seed: int,
    ) -> SearchOutcome:
        """Look for a violation beyond the fixed points in ``known``."""

    @abstractmethod
    def shrink(
        self,
        validator: Validator,
        context: CheckContext,
        session: ExecutionSession,
        failing: PointResult,
        iterations: int,
    ) -> tuple[PointResult, list[dict[str, Any]]]:
        """Return a simpler violating point and the steps that led to it."""


def _keep_applicable(
    validator: Validator, context: CheckContext, points: list[CasePoint]
) -> list[CasePoint]:
    return [point for point in unique_points(points) if validator.applicable(context, point)]


def _around(
    leaders: list[CasePoint], axes: list[DomainAxis], width: float, count: int, seed: int
) -> list[CasePoint]:
    """Sample a box around each leading point, cut off at the domain limits."""
    points = []
    values = unit_values(seed, "local", count * len(axes))
    for index in range(count):
        point = leaders[index % len(leaders)]
        for offset, axis in enumerate(axes):
            shift = (values[index * len(axes) + offset] - 0.5) * 2 * width * axis.width
            point = point.replace(axis, clamp(axis, point.value(axis) + shift))
        points.append(point)
    return points


def explore(
    validator: Validator,
    context: CheckContext,
    session: ExecutionSession,
    known: list[PointResult],
    policy: Search,
    seed: int,
) -> SearchOutcome:
    """Look for a violation beyond the fixed points in ``known``."""
    axes = varying(context.problem.axes)
    nominal = context.problem.nominal()
    outcome = SearchOutcome()
    evaluated = list(known)
    tried = [item.point for item in known]
    for number in range(policy.rounds):
        explore_count = max(1, round(policy.cases_per_round * EXPLORATION_SHARE))
        if number == 0 or not any(item.ratio > 0 for item in evaluated):
            explore_count = policy.cases_per_round
        round_seed = derive_seed(seed, f"round-{number}")
        points = quasi_random_points(nominal, axes, explore_count, round_seed)
        leaders = sorted(evaluated, key=lambda item: -item.ratio)[:LEADERS]
        local = policy.cases_per_round - explore_count
        if local and leaders:
            width = BOX_WIDTHS[min(number - 1, len(BOX_WIDTHS) - 1)]
            points += _around([item.point for item in leaders], axes, width, local, round_seed)
        fresh = _keep_applicable(validator, context, points)
        fresh = unique_points([*tried, *fresh])[len(unique_points(tried)) :]
        if not fresh or session.remaining_cases() <= 0:
            break
        results = evaluate_points(validator, context, fresh, session)
        tried += fresh
        evaluated += results
        outcome.rounds += 1
        outcome.cases += len(results)
        outcome.request_digests.update(d for item in results for d in item.request_digests)
        outcome.inconclusive += sum(item.status == "INCONCLUSIVE" for item in results)
        worst = max(results, key=lambda item: item.ratio)
        outcome.history.append(
            {"round": number, "cases": len(results), "largest_ratio": worst.ratio}
        )
        failures = [item for item in results if item.status == "FAIL"]
        if failures:
            outcome.original = max(failures, key=lambda item: item.ratio)
            break
    measured = [item for item in evaluated if item.measurement is not None]
    outcome.best = max(measured, key=lambda item: item.ratio, default=None)
    return outcome


def _complexity(point: CasePoint, nominal: CasePoint, axes: list[DomainAxis]) -> tuple[Any, ...]:
    """Order points by changed inputs, then distance from nominal, then digits written."""
    changed = [axis for axis in axes if point.value(axis) != nominal.value(axis)]
    distance = sum(abs(point.value(a) - nominal.value(a)) / a.width for a in changed)
    digits = sum(len(repr(point.value(axis))) for axis in changed)
    return (len(changed), round_sig(distance, 6), digits)


def _simpler(point: CasePoint, nominal: CasePoint, axes: list[DomainAxis]) -> list[CasePoint]:
    proposals = []
    for axis in axes:
        value, target = point.value(axis), nominal.value(axis)
        if value == target:
            continue
        options = [target, clamp(axis, (value + target) / 2)]
        options += [clamp(axis, round_sig(value, digits)) for digits in (1, 2, 3)]
        proposals += [point.replace(axis, option) for option in options if option != value]
    return proposals


def shrink(
    validator: Validator,
    context: CheckContext,
    session: ExecutionSession,
    failing: PointResult,
    iterations: int,
) -> tuple[PointResult, list[dict[str, Any]]]:
    """Greedily simplify a failing point. The result is the simplest found, not a proven minimum."""
    axes = varying(context.problem.axes)
    nominal = context.problem.nominal()
    best = failing
    history: list[dict[str, Any]] = []
    for number in range(iterations):
        current = _complexity(best.point, nominal, axes)
        proposals = [
            item
            for item in _keep_applicable(validator, context, _simpler(best.point, nominal, axes))
            if _complexity(item, nominal, axes) < current
        ]
        if not proposals or session.remaining_cases() <= 0:
            break
        results = evaluate_points(validator, context, proposals, session)
        failures = [item for item in results if item.status == "FAIL"]
        history.append(
            {"iteration": number, "proposed": len(results), "still_failing": len(failures)}
        )
        if not failures:
            break
        best = min(failures, key=lambda item: _complexity(item.point, nominal, axes))
    return best, history


class AdaptiveSearch(SearchStrategy):
    id = "search.adaptive_boxes"
    version = "1.0.0"
    summary = "Quasi-random exploration, then boxes around the largest error-to-limit ratios."

    def explore(
        self,
        validator: Validator,
        context: CheckContext,
        session: ExecutionSession,
        known: list[PointResult],
        policy: Search,
        seed: int,
    ) -> SearchOutcome:
        return explore(validator, context, session, known, policy, seed)

    def shrink(
        self,
        validator: Validator,
        context: CheckContext,
        session: ExecutionSession,
        failing: PointResult,
        iterations: int,
    ) -> tuple[PointResult, list[dict[str, Any]]]:
        return shrink(validator, context, session, failing, iterations)
