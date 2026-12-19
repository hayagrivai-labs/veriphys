"""Measure which reviewed defects the frozen checks detect."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Sequence

from veriphys.assurance.executor import PlanExecutor
from veriphys.contracts.models import Contract
from veriphys.errors import VeriPhysError
from veriphys.mutation.operators import generate_mutants
from veriphys.planning.models import FrozenPlan
from veriphys.problems import build_problem
from veriphys.reporting.models import MutantRecord, MutantStatus, MutationSummary, overall_status
from veriphys.runners.base import RunnerBackend
from veriphys.runners.local import ModelRunner

NOTE = (
    "The score is killed / (killed + survived) over the listed, reviewed defects only. Equivalent, "
    "invalid, inconclusive, timed-out and failed cases are excluded and counted separately. It "
    "measures the checks, not the candidate, and is not a probability of correctness."
)
# A trusted high-accuracy solution has no step size of its own to refine.
METHOD_SPECIFIC = frozenset({"convergence_order"})


def judge(
    contract: Contract,
    plan: FrozenPlan,
    runner: RunnerBackend,
    *,
    search: bool,
    skip_kinds: frozenset[str] = frozenset(),
) -> tuple[MutantStatus, tuple[str, ...], str]:
    """Apply a frozen plan to one defective program or model.

    Search runs only when the fixed checks do not already detect the defect.
    """
    for with_search in (False, True) if search else (False,):
        executor = PlanExecutor(contract, plan, runner)
        records = executor.run(search=with_search, minimise=False, skip_kinds=skip_kinds)
        obligations = [item for item in executor.obligations(records) if item.check_ids]
        killers = tuple(item.id for item in obligations if item.required and item.status == "FAIL")
        if killers:
            first = next(r for r in records if r.status == "FAIL" and r.obligation_id in killers)
            return "KILLED", killers, first.summary
    outcomes = {outcome.status for _, outcome in executor.session.records.values()}
    if executor.runner_error:
        return "ERROR", (), executor.runner_error
    if "TIMEOUT" in outcomes:
        return "TIMEOUT", (), "the program did not finish within its time limit"
    # Without search, a search check is NOT_RUN by request and says nothing about the mutant.
    relevant = [r for r in records if with_search or r.mode != "search"]
    required = {item.id for item in obligations if item.required}
    undecided = [
        r for r in relevant if r.required and r.obligation_id in required and r.status != "PASS"
    ]
    if undecided:
        return "INCONCLUSIVE", (), undecided[0].reason or undecided[0].summary
    if with_search and overall_status(obligations) != "PASS":
        return "INCONCLUSIVE", (), "required evidence is missing"
    return "SURVIVED", (), "every required check passed"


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
    mutants = generate_mutants(build_problem(contract))
    deadline = time.monotonic() + plan.budgets.max_seconds
    records: list[MutantRecord] = []
    for mutant in mutants[:limit]:
        if time.monotonic() > deadline:
            break
        status: MutantStatus
        killers: tuple[str, ...]
        if mutant.equivalent is not None:
            status, killers, evidence = "EQUIVALENT_CANDIDATE", (), mutant.equivalent
        else:
            runner = ModelRunner(mutant.function, mutant.id)
            try:
                status, killers, evidence = judge(
                    contract, plan, runner, search=plan.search.enabled, skip_kinds=METHOD_SPECIFIC
                )
            except VeriPhysError as exc:
                status, killers, evidence = "INVALID", (), f"{type(exc).__name__}: {exc}"
        records.append(
            MutantRecord(
                id=mutant.id,
                operator=mutant.operator,
                description=mutant.description,
                level="model",
                status=status,
                killed_by=killers,
                evidence=evidence,
            )
        )
    missed = len(mutants) - len(records)
    return summarise(records, missed, "the mutant or time budget was reached" if missed else None)
