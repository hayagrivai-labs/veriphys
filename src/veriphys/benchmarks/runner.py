"""Run benchmark suites and count outcomes against the expectations recorded beforehand."""

from __future__ import annotations

import platform
import statistics
import time
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from multiprocessing import get_context
from typing import Any, Literal

from pydantic import Field

from veriphys._version import __version__
from veriphys.benchmarks.corpus import (
    BenchmarkCase,
    BenchmarkSuite,
    get_case,
    load_corpus,
    trusted_digests,
)
from veriphys.canonical import canonical_json
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import StrictModel
from veriphys.errors import VeriPhysError
from veriphys.mutation.engine import judge
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import create_plan, verifier_digest
from veriphys.planning.qualification import require_qualified
from veriphys.reporting.models import MutantStatus
from veriphys.runners.base import ISOLATION_NOTES, RunnerBackend
from veriphys.runners.candidate import CandidateSource
from veriphys.runners.docker import DockerRunner
from veriphys.runners.local import TrustedPackageRunner

Backend = Literal["trusted", "docker"]


class ProgramResult(StrictModel):
    """Outcome of one correct program or one seeded defect."""

    id: str
    role: Literal["correct", "mutant"]
    defect_class: str | None
    description: str
    candidate_digest: str
    expected: str
    outcome: str
    as_expected: bool
    detected_by: tuple[str, ...]
    detected_by_kinds: tuple[str, ...]
    stage: str
    evidence: str
    largest_error_to_limit: float | None
    seconds: float


class CaseResult(StrictModel):
    id: str
    version: str
    review: dict[str, str]
    contract_digest: str
    plan_digest: str
    qualification: str
    programs: tuple[ProgramResult, ...]


class SuiteResult(StrictModel):
    """Machine-readable benchmark result. Counts always come with their denominators."""

    schema_: Literal["veriphys.benchmark_result"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    product_version: str
    verifier_digest: str
    suite: str
    suite_version: str
    created_at: str
    runner: str
    runner_note: str
    environment: dict[str, str]
    jobs: int
    cases: tuple[CaseResult, ...]
    metrics: dict[str, Any]
    all_as_expected: bool
    limitations: tuple[str, ...]

    def to_json(self) -> bytes:
        return canonical_json(self.model_dump(mode="json", by_alias=True))


LIMITATIONS = (
    "The corpus was written by the authors of VeriPhys and has no independent domain review.",
    "Counts describe these seeded defects in these cases. They do not predict the detection rate "
    "for other programs, defects or equations.",
    "The public corpus was used during development, so there is no held-out evaluation.",
)


def _backend(source: CandidateSource, plan: FrozenPlan, kind: Backend) -> RunnerBackend:
    if kind == "docker":
        return DockerRunner(source, plan.to_json(), plan.runner)
    return TrustedPackageRunner(source, trusted_digests(), plan.runner)


def evaluate_program(case_id: str, role: str, name: str, backend: Backend) -> ProgramResult:
    """Judge one program of the corpus with the case's frozen plan."""
    case = get_case(case_id)
    contract, plan = case.contract, create_plan(case.contract)
    mutant = next((item for item in case.mutants if item.id == name), None)
    if role == "mutant" and mutant is not None:
        source, description = case.mutant(mutant), mutant.description
    else:
        mutant = None
        source, description = case.correct(name), case.document.correct[name]
    started = time.perf_counter()
    result = judge(contract, plan, _backend(source, plan, backend), search=plan.search.enabled)
    seconds = time.perf_counter() - started
    kinds = {item.id: item.kind for item in plan.obligations}
    ratios = [
        item.observed / item.allowed
        for item in result.records
        if item.observed is not None and item.allowed and item.required
    ]
    outcome: str
    if mutant is None:
        expected = "PASS"
        outcome = {"SURVIVED": "PASS", "KILLED": "FAIL"}.get(result.status, result.status)
        as_expected = outcome == "PASS"
    else:
        expected = mutant.expected
        status: MutantStatus = result.status
        if expected == "EQUIVALENT_CANDIDATE" and status == "SURVIVED":
            status = "EQUIVALENT_CANDIDATE"
        outcome = status
        as_expected = status == expected and set(mutant.detected_by) <= set(result.killed_by)
    return ProgramResult(
        id=name,
        role="correct" if mutant is None else "mutant",
        defect_class=mutant.defect_class if mutant else None,
        description=description,
        candidate_digest=source.digest,
        expected=expected,
        outcome=outcome,
        as_expected=as_expected,
        detected_by=result.killed_by,
        detected_by_kinds=tuple(sorted({kinds[item] for item in result.killed_by})),
        stage=result.stage,
        evidence=result.evidence,
        largest_error_to_limit=max(ratios) if ratios and mutant is None else None,
        seconds=round(seconds, 3),
    )


def _tasks(suite: BenchmarkSuite) -> list[tuple[str, str, str]]:
    tasks = []
    for case in suite.cases:
        tasks += [(case.document.id, "correct", name) for name in case.document.correct]
        tasks += [(case.document.id, "mutant", item.id) for item in case.mutants]
    return tasks


def _run(
    tasks: Sequence[tuple[str, str, str]],
    backend: Backend,
    jobs: int,
    progress: Callable[[ProgramResult], None] | None,
) -> list[ProgramResult]:
    results = []
    if jobs == 1:
        for task in tasks:
            results.append(evaluate_program(*task, backend))
            if progress:
                progress(results[-1])
        return results
    # A forked process could inherit a lock that some thread holds, so start new ones.
    with ProcessPoolExecutor(max_workers=jobs, mp_context=get_context("spawn")) as pool:
        futures = [pool.submit(evaluate_program, *task, backend) for task in tasks]
        for future in futures:
            results.append(future.result())
            if progress:
                progress(results[-1])
    return results


def metrics(programs: Sequence[ProgramResult]) -> dict[str, Any]:
    """Count outcomes. Ratios are given only as a pair of integers."""
    correct = [item for item in programs if item.role == "correct"]
    mutants = [item for item in programs if item.role == "mutant"]
    counts = Counter(item.outcome for item in mutants)
    killed = [item for item in mutants if item.outcome == "KILLED"]
    by_class: dict[str, dict[str, int]] = {}
    for item in mutants:
        row = by_class.setdefault(str(item.defect_class), {})
        row[item.outcome] = row.get(item.outcome, 0) + 1
    kinds = Counter(kind for item in killed for kind in item.detected_by_kinds)
    only = Counter(item.detected_by_kinds[0] for item in killed if len(item.detected_by_kinds) == 1)
    seconds = sorted(item.seconds for item in programs)
    judged = counts["KILLED"] + counts["SURVIVED"]
    return {
        "correct_programs": len(correct),
        "correct_programs_rejected": sum(item.outcome == "FAIL" for item in correct),
        "correct_programs_undecided": sum(item.outcome not in ("PASS", "FAIL") for item in correct),
        "mutants": len(mutants),
        "mutant_outcomes": dict(sorted(counts.items())),
        "mutants_killed": counts["KILLED"],
        "mutants_judged": judged,
        "mutants_excluded": len(mutants) - judged,
        "killed_by_search_only": sum(item.stage == "search" for item in killed),
        "outcomes_by_defect_class": dict(sorted(by_class.items())),
        "ablation": {
            "note": (
                "Number of killed mutants that each predicate kind detects, and that no other "
                "kind detects. Derived from the same runs."
            ),
            "detected_by_kind": dict(sorted(kinds.items())),
            "detected_only_by_kind": dict(sorted(only.items())),
        },
        "unexpected": sorted(item.id for item in programs if not item.as_expected),
        "seconds_median": statistics.median(seconds) if seconds else None,
        "seconds_p95": seconds[max(0, -(-95 * len(seconds) // 100) - 1)] if seconds else None,
    }


def run_suite(
    name: str,
    *,
    backend: Backend = "trusted",
    jobs: int = 1,
    case: str | None = None,
    progress: Callable[[ProgramResult], None] | None = None,
) -> SuiteResult:
    """Run every correct program and seeded defect of a suite, or of one of its cases."""
    corpus = load_corpus()
    if name not in corpus:
        raise VeriPhysError(f"unknown suite {name!r}; available: {', '.join(corpus)}")
    suite = corpus[name]
    cases: tuple[BenchmarkCase, ...] = suite.cases
    if case is not None:
        cases = tuple(item for item in cases if case in (item.name, item.document.id))
        if not cases:
            raise VeriPhysError(f"suite {name!r} has no case {case!r}")
    chosen = BenchmarkSuite(suite.name, suite.version, cases)
    qualified = {}
    for item in cases:
        rows = require_qualified(item.contract, create_plan(item.contract))
        qualified[item.document.id] = f"{len(rows)} of {len(rows)} checks accept a trusted solution"
    tasks = _tasks(chosen)
    programs = _run(tasks, backend, jobs, progress)
    results = []
    for item in cases:
        mine = tuple(
            result
            for task, result in zip(tasks, programs, strict=True)
            if task[0] == item.document.id
        )
        review = item.review.model_dump(mode="json")
        results.append(
            CaseResult(
                id=item.document.id,
                version=item.document.version,
                review={key: value for key, value in review.items() if value == "NOT_REVIEWED"
                        or value == "REVIEWED"},
                contract_digest=contract_digest(item.contract),
                plan_digest=create_plan(item.contract).plan_digest,
                qualification=qualified[item.document.id],
                programs=mine,
            )
        )  # fmt: skip
    isolation = "container" if backend == "docker" else "trusted_package_code"
    return SuiteResult(
        schema="veriphys.benchmark_result",
        schema_version="1.0",
        product_version=__version__,
        verifier_digest=verifier_digest(),
        suite=suite.name,
        suite_version=suite.version,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        runner=backend,
        runner_note=ISOLATION_NOTES[isolation],
        environment={"python": platform.python_version(), "system": platform.system()},
        jobs=jobs,
        cases=tuple(results),
        metrics=metrics(programs),
        all_as_expected=all(item.as_expected for item in programs),
        limitations=LIMITATIONS,
    )
