"""Pass B: run a candidate against a frozen plan and produce a report and a capsule."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from veriphys.assurance.executor import PlanExecutor, read_supplemental
from veriphys.contracts.models import Contract
from veriphys.contracts.semantics import require_valid
from veriphys.errors import RunnerError
from veriphys.evidence.capsule import store_outputs, write_capsule
from veriphys.meta.suite import run_meta_suite
from veriphys.mutation.engine import run_model_mutants
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import verify_plan
from veriphys.planning.qualification import require_qualified
from veriphys.reporting.build import build_report, meta_summary, mutation_summary
from veriphys.reporting.models import CandidateIdentity, Report, Status, check_consistency
from veriphys.runners.base import RunnerBackend
from veriphys.runners.candidate import CandidateSource, load_candidate
from veriphys.runners.docker import DockerRunner

EXIT_CODES: dict[Status, int] = {
    "PASS": 0,
    "FAIL": 1,
    "INCONCLUSIVE": 2,
    "NOT_RUN": 2,
    "ERROR": 3,
}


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
        else mutation_summary([], reason="mutation analysis was not requested")
    )
    suite = (
        run_meta_suite() if meta else meta_summary([], "the meta-assurance suite was not requested")
    )
    runs = executor.session.runs()
    report = build_report(
        contract,
        plan,
        created_at=datetime.now(UTC).isoformat(timespec="seconds"),
        candidate=candidate,
        runner=backend.describe(),
        records=records,
        runs=runs,
        artifacts=store_outputs(runs)[1],
        mutation=mutants,
        meta=suite,
        qualification=qualification,
        search=search,
        runner_error=executor.runner_error,
    )
    check_consistency(report)
    path = None
    if evidence_path is not None:
        path = Path(evidence_path)
        write_capsule(path, contract, plan, report, runs, backend.logs, supplemental)
    return AssuranceResult(report, path)
