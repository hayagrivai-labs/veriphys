"""Pass B: run a candidate against a frozen plan and produce a report and a capsule."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from pydantic import JsonValue

from veriphys._version import __version__
from veriphys.assurance.executor import PlanExecutor, read_supplemental
from veriphys.contracts.digest import contract_digest
from veriphys.contracts.models import Contract
from veriphys.contracts.semantics import require_valid
from veriphys.errors import RunnerError
from veriphys.evidence.capsule import RunRecord, store_outputs, write_capsule
from veriphys.meta.suite import not_run, run_meta_suite
from veriphys.mutation.engine import run_model_mutants, summarise
from veriphys.oracles.graph import OracleGraph
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import verifier_digest, verify_plan
from veriphys.planning.qualification import require_qualified
from veriphys.reporting.models import (
    INTERPRETATION,
    AssuranceProfile,
    CandidateIdentity,
    CheckRecord,
    MetaSummary,
    MutationSummary,
    QualificationRecord,
    Report,
    Status,
    check_consistency,
    overall_status,
)
from veriphys.runners.base import RunnerBackend, RunnerDescription
from veriphys.runners.candidate import CandidateSource, load_candidate
from veriphys.runners.docker import DockerRunner

EXIT_CODES: dict[Status, int] = {
    "PASS": 0,
    "FAIL": 1,
    "INCONCLUSIVE": 2,
    "NOT_RUN": 2,
    "ERROR": 3,
}

GENERAL_LIMITATIONS = (
    "Only the sampled inputs listed in this report were examined.",
    "Physical model validation was not performed. No experimental data was used.",
    "Reference solutions, tolerances and equations come from the contract. If the contract is "
    "wrong, agreement with it means little.",
    "The capsule is not signed. Checksums detect changes but do not identify an author.",
)


@dataclass(frozen=True)
class AssuranceResult:
    """A finished run."""

    report: Report
    evidence_path: Path | None

    @property
    def status(self) -> Status:
        return self.report.overall_status

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.status]


def run_assurance(
    contract: Contract,
    plan: FrozenPlan,
    candidate: str | CandidateSource,
    *,
    runner: Literal["docker"] = "docker",
    image: str | None = None,
    evidence_path: str | Path | None = None,
    supplemental: bytes | None = None,
    mutation: bool = True,
    meta: bool = True,
    jobs: int = 1,
) -> AssuranceResult:
    """Verify the plan, then run the candidate in the Docker sandbox and judge it.

    There is no option to run a candidate without a sandbox. Raises ``RunnerUnavailableError`` when
    Docker cannot be used, ``PlanIntegrityError`` when the plan was changed, and ``ContractError``
    when the contract contradicts itself.

    ``jobs`` is the number of processes for mutation analysis. Scripts that pass more than one
    need the usual ``if __name__ == "__main__":`` guard on Windows and macOS.
    """
    if runner != "docker":
        raise RunnerError("the only runner for user-supplied candidates is 'docker'")
    require_valid(contract)
    verify_plan(plan, contract)
    source = load_candidate(candidate) if isinstance(candidate, str) else candidate
    backend = DockerRunner(source, plan.to_json(), plan.runner, image)
    return assure(
        contract,
        plan,
        backend,
        CandidateIdentity(label=source.label, digest=source.digest),
        evidence_path=evidence_path,
        supplemental=supplemental,
        mutation=mutation,
        meta=meta,
        jobs=jobs,
    )


def assure(
    contract: Contract,
    plan: FrozenPlan,
    backend: RunnerBackend,
    candidate: CandidateIdentity,
    *,
    evidence_path: str | Path | None = None,
    supplemental: bytes | None = None,
    search: bool = True,
    mutation: bool = True,
    meta: bool = True,
    jobs: int = 1,
) -> AssuranceResult:
    """Judge whatever ``backend`` executes. The backend's isolation is stated in the report."""
    require_valid(contract)
    verify_plan(plan, contract)
    qualification = require_qualified(contract, plan)
    extra = read_supplemental(supplemental) if supplemental is not None else ()
    executor = PlanExecutor(contract, plan, backend, candidate.digest)
    records = executor.run(search=search, supplemental=extra)
    mutants = (
        run_model_mutants(contract, plan, jobs)
        if mutation
        else summarise([], reason="mutation analysis was not requested")
    )
    suite = run_meta_suite() if meta else not_run("the meta-assurance suite was not requested")
    runs = [
        RunRecord(request, outcome, executor.session.batch_of[key])
        for key, (request, outcome) in executor.session.records.items()
    ]
    report = _build_report(
        contract, plan, backend.describe(), candidate, executor, records, runs,
        mutants, suite, qualification, search,
    )  # fmt: skip
    check_consistency(report)
    path = None
    if evidence_path is not None:
        path = Path(evidence_path)
        write_capsule(path, contract, plan, report, runs, backend.logs, supplemental)
    return AssuranceResult(report, path)


def _build_report(
    contract: Contract,
    plan: FrozenPlan,
    runner: RunnerDescription,
    candidate: CandidateIdentity,
    executor: PlanExecutor,
    records: Sequence[CheckRecord],
    runs: Sequence[RunRecord],
    mutation: MutationSummary,
    meta: MetaSummary,
    qualification: Sequence[QualificationRecord],
    search: bool,
) -> Report:
    obligations = executor.obligations(records)
    outcomes = Counter(run.outcome.status for run in runs)
    return Report(
        schema="veriphys.report",
        schema_version="1.0",
        product="veriphys",
        product_version=__version__,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        overall_status=overall_status(obligations),
        interpretation=INTERPRETATION,
        contract={
            "id": contract.metadata.id,
            "title": contract.metadata.title,
            "version": contract.metadata.version,
            "digest": contract_digest(contract),
        },
        plan_digest=plan.plan_digest,
        candidate=candidate,
        verifier_digest=verifier_digest(),
        runner=cast("dict[str, JsonValue]", runner.to_dict()),
        claims=tuple(executor.claim_records(obligations)),
        obligations=tuple(obligations),
        checks=tuple(records),
        oracle_graph=cast("dict[str, JsonValue]", OracleGraph(contract.oracles).to_dict()),
        mutation=mutation,
        meta_assurance=meta,
        qualification=tuple(qualification),
        profile=_profile(contract, runner, records, mutation, meta, qualification),
        execution={
            "requests": len(runs),
            "batches": len(set(executor.session.batch_of.values())),
            "outcomes": dict(sorted(outcomes.items())),
            "case_budget": plan.budgets.max_cases,
            "seconds_budget": plan.budgets.max_seconds,
            "search_requested": search,
            "runner_error": executor.runner_error,
            "random_seed": plan.random_seed,
        },
        artifacts=store_outputs(runs)[1],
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
    good = sum(item.status == "PASS" for item in qualification)
    return AssuranceProfile(
        execution_isolation=runner.isolation,
        contract_review=contract.metadata.review.status,
        oracle_review=reviews,
        contract_qualification=f"{good} of {len(qualification)} checks accept a trusted solution",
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
