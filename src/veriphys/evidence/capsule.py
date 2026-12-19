"""Deterministic writer and hostile-input reader for ``.vpe`` evidence capsules.

Checksums detect accidental or partial changes. They do not identify who made a capsule: someone
who rewrites every file and every checksum produces a self-consistent forgery. Replaying against
the candidate is the defence against that; see docs/security/threat-model.md.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from veriphys._version import __version__
from veriphys.canonical import canonical_json, digest, sha256_bytes
from veriphys.contracts.digest import canonical_contract, contract_digest
from veriphys.contracts.models import Contract
from veriphys.contracts.parser import load_json, parse_contract_data
from veriphys.errors import CapsuleError, PlanIntegrityError, VeriPhysError
from veriphys.evidence.graph import evidence_graph
from veriphys.oracles.graph import OracleGraph
from veriphys.planning.models import FrozenPlan, plan_from_json
from veriphys.planning.planner import verifier_digest, verify_plan
from veriphys.reporting.build import build_report, meta_summary, mutation_summary
from veriphys.reporting.models import Report, report_from_json
from veriphys.runners.base import BatchLog, RunnerDescription, RunRecord
from veriphys.runners.protocol import (
    ExecutionOutcome,
    ExecutionRequest,
    check_output,
    read_npz_array,
    write_npz_array,
)
from veriphys.validators.registry import CONFORMANCE_ID

MAX_MEMBERS = 20_000
MAX_MEMBER_BYTES = 64_000_000
MAX_TOTAL_BYTES = 1_000_000_000

CONTRACT = "contract/contract.canonical.json"
PLAN = "plan/frozen_plan.json"
REPORT = "report/assurance_report.json"
ORACLE_GRAPH = "graph/oracle_dependency_graph.json"
EVIDENCE_GRAPH = "graph/evidence_graph.json"
SUPPLEMENTAL = "plan/supplemental_checks.json"
RUN_INDEX = "runs/index.json"
MANIFEST = "manifest.json"
CHECKSUMS = "checksums/sha256sums.txt"

# What a capsule states and reading it cannot confirm.
NOT_CHECKED = (
    "measured values and verdicts of single checks: 'veriphys evidence replay' judges the stored "
    "outputs again",
    "that the outputs came from this candidate: 'veriphys evidence replay --candidate' runs it "
    "again",
    "mutation and meta-assurance outcomes, the candidate's label, dates, logs and what is said "
    "about the runner: nothing in the file can confirm these",
)

_FIXED = {CONTRACT, PLAN, REPORT, ORACLE_GRAPH, EVIDENCE_GRAPH, RUN_INDEX, MANIFEST, CHECKSUMS}
_PATTERN = re.compile(
    r"^(?:runs/batch-\d{4,6}/(?:log\.txt|environment\.json)|artifacts/[0-9a-f]{64}\.npz)$"
)
_SUM_LINE = re.compile(r"^([0-9a-f]{64})  (\S+)$")


def artifact_path(data: bytes) -> str:
    return f"artifacts/{sha256_bytes(data).removeprefix('sha256:')}.npz"


@dataclass(frozen=True)
class Capsule:
    """A capsule whose checksums, structure and cross-references have all been verified."""

    contract: Contract
    plan: FrozenPlan
    report: Report
    runs: tuple[RunRecord, ...]
    supplemental: bytes | None
    manifest: Mapping[str, Any]
    files: Mapping[str, bytes]
    plan_rebuilt: bool
    sha256: str


def store_outputs(runs: Sequence[RunRecord]) -> tuple[dict[str, bytes], dict[str, str]]:
    """Serialise outputs. Return files by path, and the path of each request's output."""
    files: dict[str, bytes] = {}
    paths: dict[str, str] = {}
    for run in runs:
        if run.outcome.values is not None:
            data = write_npz_array(run.outcome.values)
            paths[run.request.digest] = artifact_path(data)
            files[artifact_path(data)] = data
    return files, dict(sorted(paths.items()))


def write_capsule(
    path: Path,
    contract: Contract,
    plan: FrozenPlan,
    report: Report,
    runs: Sequence[RunRecord],
    logs: Sequence[BatchLog],
    supplemental: bytes | None = None,
) -> Capsule:
    """Write a capsule, then read it back and verify it before returning."""
    files, outputs = store_outputs(runs)
    index = [
        {
            "request_digest": run.request.digest,
            "request": run.request.to_dict(),
            "status": run.outcome.status,
            "message": run.outcome.message,
            "execution_id": run.execution_id,
            "artifact": outputs.get(run.request.digest),
        }
        for run in runs
    ]
    files[CONTRACT] = canonical_contract(contract)
    files[PLAN] = plan.to_json()
    files[REPORT] = report.to_json()
    files[ORACLE_GRAPH] = canonical_json(report.oracle_graph)
    files[EVIDENCE_GRAPH] = canonical_json(evidence_graph(report))
    files[RUN_INDEX] = canonical_json(index)
    if supplemental is not None:
        files[SUPPLEMENTAL] = supplemental
    for number, log in enumerate(logs):
        files[f"runs/batch-{number:04d}/log.txt"] = log.text
        files[f"runs/batch-{number:04d}/environment.json"] = canonical_json(log.environment)
    data = pack(files, report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return read_capsule(path)


def pack(files: Mapping[str, bytes], report: Report) -> bytes:
    """Add manifest and checksums and return the archive bytes. Equal input gives equal bytes."""
    content = {name: data for name, data in files.items() if name not in (MANIFEST, CHECKSUMS)}
    content[MANIFEST] = canonical_json(
        {
            "schema": "veriphys.capsule",
            "schema_version": "1.0",
            "product_version": __version__,
            "created_at": report.created_at,
            "contract_digest": report.contract.digest,
            "plan_digest": report.plan_digest,
            "candidate_digest": report.candidate.digest,
            "overall_status": report.overall_status,
            "files": {
                name: {"sha256": sha256_bytes(data), "bytes": len(data)}
                for name, data in content.items()
            },
            "signature": None,
        }
    )
    content[CHECKSUMS] = checksum_text(content)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as archive:
        for name in sorted(content):
            entry = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.external_attr = 0o100644 << 16
            entry.create_system = 3
            archive.writestr(entry, content[name])
    return buffer.getvalue()


def checksum_text(content: Mapping[str, bytes]) -> bytes:
    lines = [
        f"{sha256_bytes(data).removeprefix('sha256:')}  {name}\n"
        for name, data in sorted(content.items())
        if name != CHECKSUMS
    ]
    return "".join(lines).encode("ascii")


def _allowed(name: str) -> bool:
    return name in _FIXED or name == SUPPLEMENTAL or _PATTERN.fullmatch(name) is not None


def read_members(path: Path) -> dict[str, bytes]:
    """Read every member into memory after checking names, types and sizes. Nothing is extracted."""
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_MEMBERS:
                raise CapsuleError(f"capsule has more than {MAX_MEMBERS} members")
            if sum(entry.file_size for entry in entries) > MAX_TOTAL_BYTES:
                raise CapsuleError("capsule is too large when unpacked")
            files: dict[str, bytes] = {}
            for entry in entries:
                name = entry.filename
                if name in files:
                    raise CapsuleError(f"duplicate member {name!r}")
                # The name a tool shows must be the name that was stored.
                if entry.orig_filename != name or not _allowed(name):
                    raise CapsuleError(f"unexpected member name {entry.orig_filename!r}")
                kind = (entry.external_attr >> 16) & 0o170000
                if kind not in (0, 0o100000):
                    raise CapsuleError(f"member {name!r} is not a regular file")
                if entry.flag_bits & 0x1:
                    raise CapsuleError(f"member {name!r} is encrypted")
                if entry.compress_type != zipfile.ZIP_STORED:
                    raise CapsuleError(f"member {name!r} is compressed; capsules store members")
                if entry.file_size > MAX_MEMBER_BYTES:
                    raise CapsuleError(f"member {name!r} is too large")
                with archive.open(entry) as stream:
                    data = stream.read(MAX_MEMBER_BYTES + 1)
                if len(data) != entry.file_size:
                    raise CapsuleError(f"member {name!r} does not have its declared size")
                files[name] = data
            return files
    except CapsuleError:
        raise
    except (OSError, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError,
            UnicodeDecodeError, ValueError) as exc:  # fmt: skip
        raise CapsuleError(f"capsule is not a readable archive: {exc}") from exc


def _check_sums(files: Mapping[str, bytes]) -> dict[str, Any]:
    missing = _FIXED - set(files)
    if missing:
        raise CapsuleError(f"capsule lacks {sorted(missing)[0]!r}")
    listed: dict[str, str] = {}
    for line in files[CHECKSUMS].decode("ascii", "replace").splitlines():
        match = _SUM_LINE.fullmatch(line)
        if match is None or match[2] in listed:
            raise CapsuleError("checksum list is malformed")
        listed[match[2]] = match[1]
    if set(listed) != set(files) - {CHECKSUMS}:
        raise CapsuleError("checksum list does not cover exactly the stored members")
    for name, expected in listed.items():
        if sha256_bytes(files[name]) != f"sha256:{expected}":
            raise CapsuleError(f"checksum mismatch for {name!r}")
        if name.startswith("artifacts/") and name != f"artifacts/{expected}.npz":
            raise CapsuleError(f"artifact name {name!r} does not match its content")
    manifest = _json(files, MANIFEST)
    if not isinstance(manifest, dict) or manifest.get("schema") != "veriphys.capsule":
        raise CapsuleError("manifest does not describe a VeriPhys capsule")
    if manifest.get("schema_version") != "1.0":
        raise CapsuleError("capsule schema version is not supported")
    expected_files = {
        name: {"sha256": sha256_bytes(data), "bytes": len(data)}
        for name, data in files.items()
        if name not in (MANIFEST, CHECKSUMS)
    }
    if manifest.get("files") != expected_files:
        raise CapsuleError("manifest does not list exactly the stored members")
    return manifest


def _json(files: Mapping[str, bytes], name: str) -> Any:
    try:
        return load_json(files[name].decode("utf-8"))
    except (UnicodeDecodeError, VeriPhysError) as exc:
        raise CapsuleError(f"{name} is not valid JSON") from exc


def _request(data: Mapping[str, Any]) -> ExecutionRequest:
    return ExecutionRequest(
        adapter=data["adapter"],
        parameters=dict(data["parameters"]),
        initial_state=tuple(data["initial_state"]),
        axes=tuple((name, tuple(data["axes"][name])) for name in data["axes"]),
        config=dict(data["config"]),
        shape=(data["shape"][0], data["shape"][1]),
        replicate=data["replicate"],
    )


def _read_runs(files: Mapping[str, bytes], report: Report) -> tuple[RunRecord, ...]:
    runs: list[RunRecord] = []
    outputs: dict[str, str] = {}
    try:
        for row in _json(files, RUN_INDEX):
            request = _request(row["request"])
            if request.digest != row["request_digest"]:
                raise CapsuleError("a stored request does not match its digest")
            values = None
            if row["artifact"] is not None:
                raw = read_npz_array(files[row["artifact"]], MAX_MEMBER_BYTES)
                values, reason = check_output(raw, request.shape)
                if values is None:
                    raise CapsuleError(f"a stored output is not valid: {reason}")
                outputs[request.digest] = row["artifact"]
            if (row["status"] == "OK") != (values is not None):
                raise CapsuleError("a stored run status contradicts its output")
            outcome = ExecutionOutcome(request.digest, row["status"], values, row["message"])
            runs.append(RunRecord(request, outcome, row["execution_id"]))
    except (KeyError, TypeError, IndexError, AttributeError, ValueError, OverflowError) as exc:
        raise CapsuleError(f"run index is malformed: {type(exc).__name__}") from exc
    if len({run.request.digest for run in runs}) != len(runs):
        raise CapsuleError("run index lists a request twice")
    if dict(sorted(outputs.items())) != report.artifacts:
        raise CapsuleError("report and run index disagree about stored outputs")
    if {name for name in files if name.startswith("artifacts/")} != set(outputs.values()):
        raise CapsuleError("capsule contains an output that no run produced")
    return tuple(runs)


def _check_links(
    contract: Contract, plan: FrozenPlan, report: Report, manifest: Mapping[str, Any]
) -> None:
    """Check that contract, plan, report and manifest belong together and nothing was dropped."""
    if plan.content_digest() != plan.plan_digest:
        raise CapsuleError("plan content does not match its recorded digest")
    if contract_digest(contract) != plan.contract_digest:
        raise CapsuleError("plan was frozen for a different contract")
    if report.contract.digest != plan.contract_digest:
        raise CapsuleError("report refers to a different contract")
    if report.plan_digest != plan.plan_digest:
        raise CapsuleError("report refers to a different plan")
    if report.verifier_digest != plan.planner.source_digest:
        raise CapsuleError("report and plan come from different builds")
    for key, value in (
        ("contract_digest", plan.contract_digest),
        ("plan_digest", plan.plan_digest),
        ("candidate_digest", report.candidate.digest),
        ("overall_status", report.overall_status),
    ):
        if manifest.get(key) != value:
            raise CapsuleError(f"manifest field {key!r} does not match the report")
    planned = {(i.id, i.claim_id, i.kind, i.required, i.implicit) for i in plan.obligations}
    stated = {(i.id, i.claim_id, i.kind, i.required, i.implicit) for i in report.obligations}
    if planned != stated:
        raise CapsuleError("report does not cover exactly the frozen obligations")
    recorded = {item.check_id: item for item in report.checks}
    for check in plan.checks:
        record = recorded.pop(check.id, None)
        if record is None:
            raise CapsuleError(f"report omits the frozen check {check.id!r}")
        for name in ("obligation_id", "claim_id", "required", "mode", "validator_id",
                     "validator_version", "oracle_ids", "tolerance"):  # fmt: skip
            if getattr(record, name) != getattr(check, name):
                raise CapsuleError(f"report changes {name!r} of the frozen check {check.id!r}")
    if any(record.mode != "supplemental" for record in recorded.values()):
        raise CapsuleError("report contains a check that the plan does not")


def derived_report(
    contract: Contract, plan: FrozenPlan, report: Report, runs: Sequence[RunRecord]
) -> Report:
    """Build a report again from its check records and from what only its author can know."""
    details = dict(report.runner)
    details.pop("isolation_note", None)
    return build_report(
        contract,
        plan,
        created_at=report.created_at,
        candidate=report.candidate,
        runner=RunnerDescription(**details),  # type: ignore[arg-type]
        records=report.checks,
        runs=runs,
        artifacts=report.artifacts,
        mutation=mutation_summary(
            report.mutation.mutants, report.mutation.not_run, report.mutation.reason
        ),
        meta=meta_summary(report.meta_assurance.records, report.meta_assurance.reason),
        qualification=report.qualification,
        search=report.execution.get("search_requested") is True,
        runner_error=cast("str | None", report.execution.get("runner_error")),
    )


def _check_derived(
    contract: Contract, plan: FrozenPlan, report: Report, runs: Sequence[RunRecord]
) -> None:
    """Refuse a report that states anything its check records do not support."""
    try:
        expected = derived_report(contract, plan, report, runs).document()
    except (KeyError, TypeError) as exc:
        raise CapsuleError("the report does not describe its runner correctly") from exc
    for name, value in report.document().items():
        if value != expected[name]:
            raise CapsuleError(
                f"report field {name!r} does not follow from the contract, the plan and the checks"
            )
    batches = {run.request.digest: run.execution_id for run in runs}
    for check in report.checks:
        if not set(check.request_digests) <= set(batches):
            raise CapsuleError(f"check {check.check_id!r} refers to a run that is not stored")
        if check.validator_id == CONFORMANCE_ID and set(check.request_digests) != set(batches):
            raise CapsuleError("the capsule contains a run that no check accounts for")
        if check.execution_ids != tuple(sorted({batches[key] for key in check.request_digests})):
            raise CapsuleError(f"check {check.check_id!r} refers to the wrong batches")


def read_capsule(path: str | Path) -> Capsule:
    """Read and verify a capsule, or raise :class:`CapsuleError`.

    Verification covers archive safety, checksums, schemas, digests, agreement between contract,
    plan, report and stored outputs, and the derivation of every verdict from its check records.
    It does not re-evaluate outputs; :func:`veriphys.evidence.replay.replay_capsule` does. For a
    capsule of another build only its digests and links can be checked, and ``plan_rebuilt`` is
    false.
    """
    location = Path(path)
    files = read_members(location)
    manifest = _check_sums(files)
    try:
        contract = parse_contract_data(_json(files, CONTRACT))
        if canonical_contract(contract) != files[CONTRACT]:
            raise CapsuleError("contract is not in canonical form")
        plan = plan_from_json(files[PLAN])
        report = report_from_json(files[REPORT])
        _check_links(contract, plan, report, manifest)
        rebuilt = plan.planner.source_digest == verifier_digest()
        if rebuilt:
            verify_plan(plan, contract)
        graph = OracleGraph(contract.oracles).to_dict()
    except CapsuleError:
        raise
    except PlanIntegrityError as exc:
        raise CapsuleError(f"plan integrity: {exc}") from exc
    except VeriPhysError as exc:
        raise CapsuleError(f"capsule content is not valid: {exc}") from exc
    if rebuilt and digest(report.oracle_graph) != digest(graph):
        raise CapsuleError("oracle graph does not follow from the contract")
    if canonical_json(report.oracle_graph) != files[ORACLE_GRAPH]:
        raise CapsuleError("oracle graph file differs from the report")
    if canonical_json(evidence_graph(report)) != files[EVIDENCE_GRAPH]:
        raise CapsuleError("evidence graph does not follow from the report")
    runs = _read_runs(files, report)
    if rebuilt:
        _check_derived(contract, plan, report, runs)
    return Capsule(
        contract,
        plan,
        report,
        runs,
        files.get(SUPPLEMENTAL),
        manifest,
        files,
        rebuilt,
        sha256_bytes(location.read_bytes()),
    )


def describe(capsule: Capsule) -> dict[str, Any]:
    """Summarise a verified capsule for people and scripts."""
    report = capsule.report
    return {
        "integrity": "VERIFIED" if capsule.plan_rebuilt else "PARTLY_VERIFIED",
        "capsule_sha256": capsule.sha256,
        "overall_status": report.overall_status,
        "contract": report.contract.model_dump(mode="json"),
        "plan_digest": report.plan_digest,
        "candidate": report.candidate.model_dump(mode="json"),
        "created_at": report.created_at,
        "product_version": report.product_version,
        "plan_rebuilt_from_contract": capsule.plan_rebuilt,
        "runs": len(capsule.runs),
        "members": len(capsule.files),
        "signature": "none; checksums do not identify the author of a capsule",
        "not_checked": list(NOT_CHECKED),
    }


def load_run_index(capsule: Capsule) -> list[dict[str, Any]]:
    """Return the stored run index."""
    rows: list[dict[str, Any]] = json.loads(capsule.files[RUN_INDEX])
    return rows
