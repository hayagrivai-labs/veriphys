"""Measure which reviewed defects the frozen checks detect."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from veriphys.assurance.executor import PlanExecutor
from veriphys.contracts.models import Contract
from veriphys.errors import VeriPhysError
from veriphys.mutation.operators import generate_mutants
from veriphys.oracles.registry import OracleEvaluator, build_oracles
from veriphys.planning.models import FrozenPlan
from veriphys.problems import build_problem
from veriphys.reporting.models import (
    CheckRecord,
    MutantRecord,
    MutantStatus,
    MutationSummary,
    overall_status,
)
from veriphys.runners.base import RunnerBackend
from veriphys.runners.local import ModelRunner

NOTE = (
    "The score is killed / (killed + survived) over the listed, reviewed defects only. Equivalent, "
    "invalid, inconclusive, timed-out and failed cases are excluded and counted separately. It "
    "measures the checks, not the candidate, and is not a probability of correctness."
)
# A trusted high-accuracy solution has no step size of its own to refine.
METHOD_SPECIFIC = frozenset({"convergence_order"})


@dataclass(frozen=True)
class Judgement:
    """What a frozen plan says about one defective program or model."""

    status: MutantStatus
    killed_by: tuple[str, ...]
    evidence: str
    stage: str
    records: tuple[CheckRecord, ...] = ()


def judge(
    contract: Contract,
    plan: FrozenPlan,
    runner: RunnerBackend,
    *,
    search: bool,
    skip_kinds: frozenset[str] = frozenset(),
    oracles: Mapping[str, OracleEvaluator] | None = None,
) -> Judgement:
    """Apply a frozen plan. Search runs only when the fixed checks do not detect the defect."""
    executor = PlanExecutor(contract, plan, runner, oracles=oracles)
    stage = "fixed"
    for with_search in (False, True) if search else (False,):
        stage = "search" if with_search else "fixed"
        records = executor.run(search=with_search, minimise=False, skip_kinds=skip_kinds)
        obligations = [item for item in executor.obligations(records) if item.check_ids]
        killers = tuple(item.id for item in obligations if item.required and item.status == "FAIL")
        if killers:
            first = next(r for r in records if r.status == "FAIL" and r.obligation_id in killers)
            return Judgement("KILLED", killers, first.summary, stage, tuple(records))
        if executor.runner_error or any(not o.ok for _, o in executor.session.records.values()):
            break

    def result(status: MutantStatus, evidence: str) -> Judgement:
        return Judgement(status, (), evidence, stage, tuple(records))

    outcomes = {outcome.status: outcome for _, outcome in executor.session.records.values()}
    if executor.runner_error:
        return result("ERROR", executor.runner_error)
    if "LOAD_ERROR" in outcomes:
        return result("INVALID", f"the program cannot be loaded: {outcomes['LOAD_ERROR'].message}")
    if "TIMEOUT" in outcomes:
        return result("TIMEOUT", "the program did not finish within its time limit")
    # Without search, a search check is NOT_RUN by request and says nothing about the mutant.
    required = {item.id for item in obligations if item.required}
    undecided = [
        record
        for record in records
        if record.required
        and record.obligation_id in required
        and record.status != "PASS"
        and (with_search or record.mode != "search")
    ]
    if undecided:
        return result("INCONCLUSIVE", undecided[0].reason or undecided[0].summary)
    if with_search and overall_status(obligations) != "PASS":
        return result("INCONCLUSIVE", "required evidence is missing")
    return result("SURVIVED", "every required check passed")


def summarise(
    records: Sequence[MutantRecord], not_run: int = 0, reason: str | None = None
) -> MutationSummary:
    """Count outcomes. The score is absent when nothing was killed or survived."""
    counts = Counter(record.status for record in records)
    by_operator: dict[str, dict[str, int]] = {}
    kills: Counter[str] = Counter()
    for record in records:
        row = by_operator.setdefault(record.operator, {})
        row[record.status] = row.get(record.status, 0) + 1
        kills.update(record.killed_by)
    denominator = counts["KILLED"] + counts["SURVIVED"]
    return MutationSummary(
        status="COMPLETED" if records else "NOT_RUN",
        reason=reason,
        generated=len(records) + not_run,
        not_run=not_run,
        counts=dict(sorted(counts.items())),
        killed=counts["KILLED"],
        denominator=denominator,
        score=counts["KILLED"] / denominator if denominator else None,
        by_operator=by_operator,
        kills_by_obligation=dict(sorted(kills.items())),
        mutants=tuple(records),
        note=NOTE,
    )


def run_model_mutants(contract: Contract, plan: FrozenPlan) -> MutationSummary:
    """Apply the frozen plan to every generated model mutant, within the contract's budgets."""
    limit = plan.budgets.max_mutants
    if limit == 0:
        return summarise([], reason="the contract sets max_mutants to 0")
    problem = build_problem(contract)
    mutants = generate_mutants(problem)
    oracles = build_oracles(contract, problem)
    deadline = time.monotonic() + plan.budgets.max_seconds
    records: list[MutantRecord] = []
    for mutant in mutants[:limit]:
        if time.monotonic() > deadline:
            break
        if mutant.equivalent is not None:
            result = Judgement("EQUIVALENT_CANDIDATE", (), mutant.equivalent, "symbolic")
        else:
            try:
                result = judge(
                    contract,
                    plan,
                    ModelRunner(mutant.function, mutant.id),
                    search=plan.search.enabled,
                    skip_kinds=METHOD_SPECIFIC,
                    oracles=oracles,
                )
            except VeriPhysError as exc:
                result = Judgement("INVALID", (), f"{type(exc).__name__}: {exc}", "fixed")
        records.append(
            MutantRecord(
                id=mutant.id,
                operator=mutant.operator,
                description=mutant.description,
                level="model",
                status=result.status,
                killed_by=result.killed_by,
                evidence=result.evidence,
            )
        )
    missed = len(mutants) - len(records)
    return summarise(records, missed, "the mutant or time budget was reached" if missed else None)
