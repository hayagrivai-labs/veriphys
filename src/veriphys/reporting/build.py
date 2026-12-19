"""Everything in a report that follows from its check records.

The engine builds reports here, and the capsule reader builds them again. A stored report that
states anything else about the contract, the plan or the verdicts is therefore refused.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import cast

from pydantic import JsonValue

from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Claim, Contract
from veriphys.obligations.compiler import INTERFACE_CLAIM, implicit_claim
from veriphys.oracles.graph import OracleGraph
from veriphys.planning.models import FrozenPlan
from veriphys.reporting.models import (
    INTERPRETATION,
    AssuranceProfile,
    CandidateIdentity,
    CheckRecord,
    ClaimRecord,
    ContractIdentity,
    MetaRecord,
    MetaSummary,
    MutantRecord,
    MutationSummary,
    ObligationRecord,
    QualificationRecord,
    Report,
    Status,
    claim_status,
    combine,
    overall_status,
)
from veriphys.runners.base import RunnerDescription, RunRecord

GENERAL_LIMITATIONS = (
    "Only the sampled inputs listed in this report were examined.",
    "Physical model validation was not performed. No experimental data was used.",
    "Reference solutions, tolerances and equations come from the contract. If the contract is "
    "wrong, agreement with it means little.",
    "The capsule is not signed. Checksums detect changes but do not identify an author.",
)
MUTATION_NOTE = (
    "The score is killed / (killed + survived) over the listed, reviewed defects only. Equivalent, "
    "invalid, inconclusive, timed-out and failed cases are excluded and counted separately. It "
    "measures the checks, not the candidate, and is not a probability of correctness."
)
META_NOTE = (
    "Detected seeded defects of the verification system itself, out of a curated list. This is not "
    "a measure of how reliable VeriPhys is in general."
)
# Qualification rows with this prefix show that a check rejects noise.
NOISE_PREFIX = "noise."


def obligation_records(
    plan: FrozenPlan, records: Sequence[CheckRecord]
) -> tuple[ObligationRecord, ...]:
    """Derive obligation verdicts. A planned check without a record makes one NOT_RUN."""
    result = []
    for item in plan.obligations:
        mine = [record for record in records if record.obligation_id == item.id]
        rows: list[tuple[Status, bool]] = [(record.status, record.required) for record in mine]
        result.append(
            ObligationRecord(
                id=item.id,
                claim_id=item.claim_id,
                kind=item.kind,
                required=item.required,
                implicit=item.implicit,
                status=combine(rows),
                check_ids=tuple(record.check_id for record in mine),
            )
        )
    return tuple(result)


def claim_records(
    contract: Contract, obligations: Sequence[ObligationRecord]
) -> tuple[ClaimRecord, ...]:
    """Derive claim verdicts and copy what the contract says about each claim."""
    claims: dict[str, Claim] = {claim.id: claim for claim in contract.claims}
    claims[INTERFACE_CLAIM] = implicit_claim()
    result = []
    for claim_id in dict.fromkeys(item.claim_id for item in obligations):
        claim = claims[claim_id]
        mine = [item for item in obligations if item.claim_id == claim_id]
        result.append(
            ClaimRecord(
                id=claim_id,
                statement=claim.statement,
                target=claim.target,
                required=claim.required,
                status=claim_status(claim.required, mine),
                scope=claim.applicability.scope,
                assumptions=claim.applicability.assumptions,
                obligation_ids=tuple(item.id for item in mine),
            )
        )
    return tuple(result)


def mutation_summary(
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
        note=MUTATION_NOTE,
    )


def meta_summary(records: Sequence[MetaRecord], reason: str | None = None) -> MetaSummary:
    """Count detected verifier defects. Documented blind spots are listed, not counted."""
    required = [item for item in records if item.expected == "DETECTED"]
    return MetaSummary(
        status="COMPLETED" if records else "NOT_RUN",
        reason=reason,
        detected=sum(item.detected for item in required),
        total=len(required),
        records=tuple(records),
        known_blind_spots=tuple(
            item.defect for item in records if item.expected == "NOT_DETECTED" and not item.detected
        ),
        note=META_NOTE,
    )


def build_report(
    contract: Contract,
    plan: FrozenPlan,
    *,
    created_at: str,
    candidate: CandidateIdentity,
    runner: RunnerDescription,
    records: Sequence[CheckRecord],
    runs: Sequence[RunRecord],
    artifacts: dict[str, str],
    mutation: MutationSummary,
    meta: MetaSummary,
    qualification: Sequence[QualificationRecord],
    search: bool,
    runner_error: str | None,
) -> Report:
    """Assemble a report. Every verdict above a single check is derived here."""
    obligations = obligation_records(plan, records)
    outcomes = Counter(run.outcome.status for run in runs)
    return Report(
        schema="veriphys.report",
        schema_version="1.0",
        product="veriphys",
        product_version=plan.planner.version,
        created_at=created_at,
        overall_status=overall_status(obligations),
        interpretation=INTERPRETATION,
        contract=ContractIdentity(
            id=contract.metadata.id,
            title=contract.metadata.title,
            version=contract.metadata.version,
            digest=contract_digest(contract),
        ),
        plan_digest=plan.plan_digest,
        candidate=candidate,
        verifier_digest=plan.planner.source_digest,
        runner=cast("dict[str, JsonValue]", runner.to_dict()),
        claims=claim_records(contract, obligations),
        obligations=obligations,
        checks=tuple(records),
        oracle_graph=cast("dict[str, JsonValue]", OracleGraph(contract.oracles).to_dict()),
        mutation=mutation,
        meta_assurance=meta,
        qualification=tuple(qualification),
        profile=_profile(contract, runner, records, mutation, meta, qualification),
        execution={
            "requests": len(runs),
            "batches": len({run.execution_id for run in runs}),
            "outcomes": dict(sorted(outcomes.items())),
            "case_budget": plan.budgets.max_cases,
            "seconds_budget": plan.budgets.max_seconds,
            "search_requested": search,
            "runner_error": runner_error,
            "random_seed": plan.random_seed,
        },
        artifacts=artifacts,
        limitations=(*contract.limitations, *GENERAL_LIMITATIONS),
    )


def _profile(
    contract: Contract,
    runner: RunnerDescription,
    records: Sequence[CheckRecord],
    mutation: MutationSummary,
    meta: MetaSummary,
    qualification: Sequence[QualificationRecord],
) -> AssuranceProfile:
    """State each kind of evidence on its own. There is no combined score."""
    reviews: dict[str, str] = {item.id: item.provenance.review.status for item in contract.oracles}
    searches = [item for item in records if item.mode == "search"]
    completed = [item for item in searches if item.status != "NOT_RUN"]
    blockers = []
    if contract.metadata.review.status != "REVIEWED":
        blockers.append("the contract has no recorded subject-matter review")
    blockers += [
        f"oracle {name!r} is not reviewed" for name, s in reviews.items() if s != "REVIEWED"
    ]
    if runner.isolation != "container":
        blockers.append("the outputs did not come from the container sandbox")
    if len(completed) < len(searches) or not searches:
        blockers.append("counterexample search is incomplete")
    if (
        mutation.status != "COMPLETED"
        or mutation.killed != mutation.generated - mutation.counts.get("EQUIVALENT_CANDIDATE", 0)
    ):
        blockers.append("mutation analysis is missing or did not detect every listed defect")
    if meta.status != "COMPLETED" or meta.detected != meta.total:
        blockers.append("the meta-assurance suite is missing or incomplete")
    noise = [item for item in qualification if item.check_id.startswith(NOISE_PREFIX)]
    accurate = [item for item in qualification if not item.check_id.startswith(NOISE_PREFIX)]
    return AssuranceProfile(
        execution_isolation=runner.isolation,
        contract_review=contract.metadata.review.status,
        oracle_review=reviews,
        contract_qualification=(
            f"{sum(item.status == 'PASS' for item in accurate)} of {len(accurate)} checks accept "
            f"an accurate solution, {sum(item.status == 'PASS' for item in noise)} of "
            f"{len(noise)} reject noise"
        ),
        counterexample_search=(
            f"{len(completed)} of {len(searches)} searches ran, "
            f"{sum(item.sampling.evaluated for item in searches)} additional cases"
        ),
        mutation=(
            f"{mutation.killed} of {mutation.denominator} judged model mutants detected, "
            f"{mutation.generated - mutation.denominator} excluded or not run"
            if mutation.status == "COMPLETED"
            else f"NOT_RUN: {mutation.reason}"
        ),
        meta_assurance=(
            f"{meta.detected} of {meta.total} seeded verifier defects detected"
            if meta.status == "COMPLETED"
            else f"NOT_RUN: {meta.reason}"
        ),
        formal_certificates="none",
        physical_model_validation="NOT_PERFORMED",
        high_assurance=not blockers,
        high_assurance_blockers=tuple(blockers),
    )
