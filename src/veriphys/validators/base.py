"""The validator plugin protocol."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar, Literal

from veriphys.contracts.models import Claim, Predicate, Tolerance
from veriphys.oracles.registry import OracleEvaluator
from veriphys.problems import CasePoint, ProblemView
from veriphys.problems.points import satisfies
from veriphys.runners.protocol import ExecutionRequest, FloatArray
from veriphys.validators.decision import Measurement

PointSet = Literal["all", "few", "nominal"]


@dataclass(frozen=True)
class CheckContext:
    """Everything a validator may use. Candidate source code is not part of it."""

    problem: ProblemView
    claim: Claim
    tolerance: Tolerance | None
    oracle: OracleEvaluator | None

    @property
    def predicate(self) -> Predicate:
        return self.claim.predicate

    def limit(self) -> Tolerance:
        if self.tolerance is None:
            raise ValueError(f"claim {self.claim.id!r} needs a tolerance")
        return self.tolerance

    def reference(self, request: ExecutionRequest) -> FloatArray:
        if self.oracle is None:
            raise ValueError(f"claim {self.claim.id!r} needs an oracle")
        return self.oracle(request)


class Validator(ABC):
    """One deterministic predicate evaluated at input points.

    A validator maps a point to execution requests, and the returned arrays to a measurement. It
    cannot run anything itself, so the same code serves fixed checks, search and replay.
    """

    id: ClassVar[str]
    version: ClassVar[str]
    kind: ClassVar[str]
    domains: ClassVar[frozenset[str]]
    summary: ClassVar[str]
    assumptions: ClassVar[tuple[str, ...]] = ()
    deterministic: ClassVar[bool] = True
    point_set: ClassVar[PointSet] = "all"
    searchable: ClassVar[bool] = True

    def applicable(self, context: CheckContext, point: CasePoint) -> bool:
        """Honour the claim's applicability conditions."""
        return all(
            satisfies(point.parameters[item.parameter], item.bound)
            for item in context.claim.applicability.conditions
        )

    @abstractmethod
    def requests(self, context: CheckContext, point: CasePoint) -> list[ExecutionRequest]:
        """Return the candidate runs this predicate needs at ``point``."""

    @abstractmethod
    def evaluate(
        self,
        context: CheckContext,
        requests: Sequence[ExecutionRequest],
        outputs: Sequence[FloatArray],
    ) -> Measurement:
        """Judge validated outputs, given in contract units and request order."""
