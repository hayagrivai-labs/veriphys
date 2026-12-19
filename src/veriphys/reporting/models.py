"""The assurance report and its verdict rules."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from pydantic import Field, JsonValue, ValidationError

from veriphys.canonical import canonical_json
from veriphys.contracts.models import StrictModel, Tolerance
from veriphys.contracts.parser import load_json
from veriphys.errors import ContractError, ReportError

Status = Literal["PASS", "FAIL", "INCONCLUSIVE", "ERROR", "NOT_RUN"]
MutantStatus = Literal[
    "KILLED", "SURVIVED", "INCONCLUSIVE", "INVALID", "EQUIVALENT_CANDIDATE", "TIMEOUT", "ERROR"
]

INTERPRETATION = (
    "PASS means only that the named required checks met their stated limits, for this contract, "
    "candidate, environment and set of sampled inputs. Finite sampling does not prove a statement "
    "for every input, and nothing here shows that the mathematical model describes a real system."
)


class SamplingRecord(StrictModel):
    strategy: str
    seed: int
    planned: int
    evaluated: int
    passed: int
    failed: int
    inconclusive: int
    uninformative: int
    excluded: int


class Counterexample(StrictModel):
    """Inputs at which a declared predicate is violated."""

    claim_id: str
    obligation_id: str
    point: dict[str, dict[str, float]]
    original_point: dict[str, dict[str, float]]
    summary: str
    observed: float
    allowed: float
    ratio: float | None
    original_ratio: float | None
    oracle_ids: tuple[str, ...]
    minimality: Literal["heuristic"]
    minimisation_history: tuple[dict[str, JsonValue], ...]
    second_run: Literal["REPRODUCED", "NOT_REPRODUCED", "NOT_EXECUTED"]
    seed: int
    request_digests: tuple[str, ...]
    contract_digest: str
    candidate_digest: str
    reproduction: dict[str, JsonValue]


class CheckRecord(StrictModel):
    check_id: str
    obligation_id: str
    claim_id: str
    status: Status
    required: bool
    mode: Literal["fixed", "search", "supplemental"]
    predicate: str
    summary: str
    reason: str | None
    validator_id: str
    validator_version: str
    oracle_ids: tuple[str, ...]
    tolerance: Tolerance | None
    sampling: SamplingRecord
    observed: float | None
    allowed: float | None
    unit: str | None
    worst_point: dict[str, dict[str, float]] | None
    details: dict[str, JsonValue]
    assumptions: tuple[str, ...]
    request_digests: tuple[str, ...]
    execution_ids: tuple[str, ...]
    counterexample: Counterexample | None


class ObligationRecord(StrictModel):
    id: str
    claim_id: str
    kind: str
    required: bool
    implicit: bool
    status: Status
    check_ids: tuple[str, ...]


class ClaimRecord(StrictModel):
    id: str
    statement: str
    target: str
    required: bool
    status: Status
    scope: str
    assumptions: tuple[str, ...]
    obligation_ids: tuple[str, ...]


class MutantRecord(StrictModel):
    id: str
    operator: str
    description: str
    level: Literal["model", "program"]
    status: MutantStatus
    killed_by: tuple[str, ...]
    evidence: str


class MutationSummary(StrictModel):
    """How well the frozen checks detect reviewed defects. It says nothing about the candidate."""

    status: Literal["COMPLETED", "NOT_RUN"]
    reason: str | None
    generated: int
    not_run: int
    counts: dict[str, int]
    killed: int
    denominator: int
    score: float | None
    by_operator: dict[str, dict[str, int]]
    kills_by_obligation: dict[str, int]
    mutants: tuple[MutantRecord, ...]
    note: str


class MetaRecord(StrictModel):
    id: str
    level: Literal["M1", "M2", "M3", "M4"]
    defect: str
    expected: Literal["DETECTED", "NOT_DETECTED"]
    detected: bool
    evidence: str


class MetaSummary(StrictModel):
    """Whether deliberately broken parts of VeriPhys are noticed by its own curated suite."""

    status: Literal["COMPLETED", "NOT_RUN"]
    reason: str | None
    detected: int
    total: int
    records: tuple[MetaRecord, ...]
    known_blind_spots: tuple[str, ...]
    note: str


class QualificationRecord(StrictModel):
    """Result of applying the frozen checks to VeriPhys's own solution of the contract."""

    check_id: str
    status: Status
    ratio: float | None
    summary: str


class AssuranceProfile(StrictModel):
    """Separate facts, deliberately not combined into a score."""

    execution_isolation: str
    contract_review: str
    oracle_review: dict[str, str]
    contract_qualification: str
    counterexample_search: str
    mutation: str
    meta_assurance: str
    formal_certificates: Literal["none"]
    physical_model_validation: Literal["NOT_PERFORMED"]
    high_assurance: bool
    high_assurance_blockers: tuple[str, ...]


class CandidateIdentity(StrictModel):
    label: str
    digest: str


class ContractIdentity(StrictModel):
    id: str
    title: str
    version: str
    digest: str


class Report(StrictModel):
    schema_: Literal["veriphys.report"] = Field(alias="schema")
    schema_version: Literal["1.0"]
    product: Literal["veriphys"]
    product_version: str
    created_at: str
    overall_status: Status
    interpretation: str
    contract: ContractIdentity
    plan_digest: str
    candidate: CandidateIdentity
    verifier_digest: str
    runner: dict[str, JsonValue]
    claims: tuple[ClaimRecord, ...]
    obligations: tuple[ObligationRecord, ...]
    checks: tuple[CheckRecord, ...]
    oracle_graph: dict[str, JsonValue]
    mutation: MutationSummary
    meta_assurance: MetaSummary
    qualification: tuple[QualificationRecord, ...]
    profile: AssuranceProfile
    execution: dict[str, JsonValue]
    artifacts: dict[str, str]
    limitations: tuple[str, ...]

    def document(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)

    def to_json(self) -> bytes:
        return canonical_json(self.document())


def combine(items: Iterable[tuple[Status, bool]]) -> Status:
    """Combine ``(status, required)`` pairs.

    A valid FAIL always counts, because it contradicts the predicate. Otherwise only required items
    matter: ERROR, then INCONCLUSIVE or NOT_RUN, then PASS. Nothing required means INCONCLUSIVE.
    """
    rows = list(items)
    if any(status == "FAIL" for status, _ in rows):
        return "FAIL"
    required = [status for status, needed in rows if needed]
    if "ERROR" in required:
        return "ERROR"
    if not required or any(status != "PASS" for status in required):
        return "INCONCLUSIVE"
    return "PASS"


def overall_status(obligations: Iterable[ObligationRecord]) -> Status:
    """Only required obligations decide the overall verdict.

    An obligation is required exactly when its claim is, so this is also the verdict over the
    required claims.
    """
    return combine((item.status, True) for item in obligations if item.required)


def check_consistency(report: Report) -> None:
    """Recompute every derived verdict of a report and raise on any disagreement."""
    checks = {item.check_id: item for item in report.checks}
    if len(checks) != len(report.checks):
        raise ReportError("report contains duplicate check ids")
    for check in report.checks:
        if check.status in ("INCONCLUSIVE", "ERROR", "NOT_RUN") and not check.reason:
            raise ReportError(f"check {check.check_id!r} has no reason for {check.status}")
        if check.status == "PASS" and check.sampling.failed:
            raise ReportError(f"check {check.check_id!r} passes although a point failed")
        if (
            check.status == "PASS"
            and check.observed is not None
            and check.allowed is not None
            and check.observed > check.allowed
        ):
            raise ReportError(f"check {check.check_id!r} passes although it exceeds its limit")
    linked: set[str] = set()
    for item in report.obligations:
        members = [checks[name] for name in item.check_ids if name in checks]
        if len(members) != len(item.check_ids) or any(c.obligation_id != item.id for c in members):
            raise ReportError(f"obligation {item.id!r} refers to the wrong checks")
        linked.update(item.check_ids)
        if combine((c.status, c.required) for c in members) != item.status:
            raise ReportError(f"obligation {item.id!r} does not follow from its checks")
    if linked != set(checks):
        raise ReportError("a check belongs to no obligation")
    by_claim = {item.id: item for item in report.claims}
    if {item.claim_id for item in report.obligations} != set(by_claim):
        raise ReportError("claims and obligations do not match")
    for claim in report.claims:
        owned = [item for item in report.obligations if item.claim_id == claim.id]
        if claim_status(claim.required, owned) != claim.status:
            raise ReportError(f"claim {claim.id!r} does not follow from its obligations")
    if overall_status(report.obligations) != report.overall_status:
        raise ReportError("the overall status does not follow from the obligations")
    needed = {claim.id: claim.status for claim in report.claims if claim.required}
    if any(item.required != (item.claim_id in needed) for item in report.obligations):
        raise ReportError("an obligation and its claim disagree about being required")
    if combine((status, True) for status in needed.values()) != report.overall_status:
        raise ReportError("the overall status does not follow from the required claims")


def claim_status(required: bool, obligations: Iterable[ObligationRecord]) -> Status:
    """A required claim rests on its required obligations, an optional one on all of them."""
    return combine((item.status, item.required or not required) for item in obligations)


def report_from_json(data: bytes) -> Report:
    """Read a report. One whose verdicts do not follow from its own checks is refused."""
    try:
        report = Report.model_validate_json(canonical_json(load_json(data.decode("utf-8"))))
    except (UnicodeDecodeError, ContractError) as exc:
        raise ReportError(f"report is not readable: {exc}") from exc
    except ValidationError as exc:
        first = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ReportError(f"report does not match its schema at {where}: {first['msg']}") from exc
    check_consistency(report)
    return report
