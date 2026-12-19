"""Measure which reviewed defects the frozen checks detect."""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from functools import lru_cache

from veriphys.assurance.executor import PlanExecutor
from veriphys.contracts.digest import canonical_contract
from veriphys.contracts.models import Contract
from veriphys.contracts.parser import load_json, parse_contract_data
from veriphys.errors import VeriPhysError
from veriphys.mutation.operators import ModelMutant, generate_mutants, has_added_operators
from veriphys.oracles.registry import OracleEvaluator, build_oracles, has_added_oracles
from veriphys.planning.models import FrozenPlan, plan_from_json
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
from veriphys.validators.registry import has_added_validators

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


class _Bench:
    """A contract's mutants, with reference values that all of them share."""

    def __init__(self, contract: Contract, plan: FrozenPlan) -> None:
        problem = build_problem(contract)
        self.contract, self.plan = contract, plan
        self.mutants = generate_mutants(problem)
        self.oracles = build_oracles(contract, problem)

    def judge(self, mutant: ModelMutant) -> MutantRecord:
        if mutant.equivalent is not None:
            result = Judgement("EQUIVALENT_CANDIDATE", (), mutant.equivalent, "symbolic")
        else:
            try:
                result = judge(
                    self.contract,
                    self.plan,
                    ModelRunner(mutant.function, mutant.id),
                    search=self.plan.search.enabled,
                    skip_kinds=METHOD_SPECIFIC,
                    oracles=self.oracles,
                )
            except VeriPhysError as exc:
                result = Judgement("INVALID", (), f"{type(exc).__name__}: {exc}", "fixed")
        return MutantRecord(
            id=mutant.id,
            operator=mutant.operator,
            description=mutant.description,
            level="model",
            status=result.status,
            killed_by=result.killed_by,
            evidence=result.evidence,
        )


@lru_cache(maxsize=1)
def _worker_bench(contract: bytes, plan: bytes) -> _Bench:
    return _Bench(parse_contract_data(load_json(contract.decode())), plan_from_json(plan))


def _judge_in_worker(contract: bytes, plan: bytes, index: int) -> MutantRecord:
    bench = _worker_bench(contract, plan)
    return bench.judge(bench.mutants[index])


def _judged(bench: _Bench, count: int, jobs: int, deadline: float) -> Iterator[MutantRecord]:
    """Yield records in order until the time budget is used up."""
    # A new process knows only the packaged plugins, so added ones need this process.
    added = has_added_operators() or has_added_oracles() or has_added_validators()
    if jobs == 1 or count < 2 or added:
        for mutant in bench.mutants[:count]:
            if time.monotonic() > deadline:
                return
            yield bench.judge(mutant)
        return
    contract, plan = canonical_contract(bench.contract), bench.plan.to_json()
    with ProcessPoolExecutor(max_workers=min(jobs, count)) as pool:
        futures = [pool.submit(_judge_in_worker, contract, plan, i) for i in range(count)]
        for future in futures:
            if time.monotonic() > deadline:
                pool.shutdown(wait=False, cancel_futures=True)
                return
            yield future.result()


def run_model_mutants(contract: Contract, plan: FrozenPlan, jobs: int = 1) -> MutationSummary:
    """Apply the frozen plan to every generated model mutant, within the contract's budgets.

    ``jobs`` is the number of processes. It changes the duration, not the result.
    """
    limit = plan.budgets.max_mutants
    if limit == 0:
        return summarise([], reason="the contract sets max_mutants to 0")
    bench = _Bench(contract, plan)
    deadline = time.monotonic() + plan.budgets.max_seconds
    records = list(_judged(bench, min(limit, len(bench.mutants)), jobs, deadline))
    missed = len(bench.mutants) - len(records)
    return summarise(records, missed, "the mutant or time budget was reached" if missed else None)
