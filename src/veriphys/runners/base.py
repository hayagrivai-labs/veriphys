"""Runner backends and the session that budgets, caches and records candidate runs."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from veriphys.runners.protocol import ExecutionOutcome, ExecutionRequest

Isolation = Literal[
    "container",
    "trusted_package_code",
    "recorded_outputs",
    "supplied_predictions",
    "trusted_model",
]

ISOLATION_NOTES: dict[str, str] = {
    "container": (
        "Candidate code ran in a container without network, capabilities or writable host mounts. "
        "The container runtime and kernel are part of the trusted computing base."
    ),
    "trusted_package_code": (
        "NOT SANDBOXED. Only benchmark programs shipped with VeriPhys, identified by digest, "
        "ran in a child process."
    ),
    "recorded_outputs": "No candidate code ran. Outputs were read from an evidence capsule.",
    "supplied_predictions": (
        "No candidate code ran. Outputs were supplied as a file, so VeriPhys cannot say how "
        "they were produced."
    ),
    "trusted_model": "No candidate code ran. VeriPhys solved the contract's own equations.",
}


@dataclass(frozen=True)
class RunnerDescription:
    """What executed the candidate, for the report."""

    backend: str
    isolation: Isolation
    image_digest: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "isolation": self.isolation,
            "isolation_note": ISOLATION_NOTES[self.isolation],
            "image_digest": self.image_digest,
            "details": self.details,
        }


@dataclass(frozen=True)
class BatchLog:
    """Bounded diagnostics of one candidate process."""

    text: bytes
    environment: dict[str, Any]


@dataclass(frozen=True)
class RunRecord:
    """One executed request, its outcome and the batch it ran in."""

    request: ExecutionRequest
    outcome: ExecutionOutcome
    execution_id: str


class RunnerBackend(ABC):
    """Executes requests. Infrastructure problems raise ``RunnerError``; a candidate's own
    failures are returned as outcomes."""

    #: Largest number of requests per call of :meth:`execute`, or ``None`` for no limit.
    batch_size: int | None = None

    def __init__(self) -> None:
        self.logs: list[BatchLog] = []

    @abstractmethod
    def describe(self) -> RunnerDescription: ...

    @abstractmethod
    def execute(self, requests: Sequence[ExecutionRequest]) -> list[ExecutionOutcome]:
        """Return one outcome per request, in request order."""


class ExecutionSession:
    """Runs each distinct request once, within the budgets of a plan."""

    def __init__(
        self,
        runner: RunnerBackend,
        *,
        max_cases: int,
        max_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.runner = runner
        self.max_cases = max_cases
        self._clock = clock
        self._deadline = clock() + max_seconds
        self.records: dict[str, tuple[ExecutionRequest, ExecutionOutcome]] = {}
        self.batch_of: dict[str, str] = {}
        self.executed = 0
        self._batches = 0

    def remaining_cases(self) -> int:
        return 0 if self._clock() >= self._deadline else self.max_cases - self.executed

    def run(self, requests: Sequence[ExecutionRequest]) -> list[ExecutionOutcome]:
        """Return outcomes in order. Requests beyond a budget come back as ``NOT_EXECUTED``."""
        wanted: dict[str, ExecutionRequest] = {}
        for request in requests:
            if request.digest not in self.records:
                wanted.setdefault(request.digest, request)
        fresh = list(wanted.values())
        skipped: dict[str, ExecutionOutcome] = {}
        size = self.runner.batch_size or max(1, len(fresh))
        while fresh and (room := self.remaining_cases()) > 0:
            part, fresh = fresh[: min(size, room)], fresh[min(size, room) :]
            outcomes = self.runner.execute(part)
            name = f"batch-{self._batches:04d}"
            self._batches += 1
            self.executed += len(part)
            for request, outcome in zip(part, outcomes, strict=True):
                if outcome.status == "NOT_EXECUTED":
                    skipped[request.digest] = outcome
                else:
                    self.records[request.digest] = (request, outcome)
                    self.batch_of[request.digest] = name
        for request in fresh:
            skipped[request.digest] = ExecutionOutcome(
                request.digest, "NOT_EXECUTED", None, "the case or time budget is exhausted"
            )
        return [
            self.records[item.digest][1] if item.digest in self.records else skipped[item.digest]
            for item in requests
        ]

    def runs(self) -> list[RunRecord]:
        """Everything that was executed, in order."""
        return [
            RunRecord(request, outcome, self.batch_of[key])
            for key, (request, outcome) in self.records.items()
        ]
