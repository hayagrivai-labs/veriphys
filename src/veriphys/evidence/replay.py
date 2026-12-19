"""Judge the outputs stored in a capsule again, or run the candidate again."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from veriphys.assurance.executor import PlanExecutor, read_supplemental
from veriphys.errors import CapsuleError
from veriphys.evidence.capsule import Capsule, read_capsule
from veriphys.reporting.models import CheckRecord, Status, overall_status
from veriphys.runners.base import RunnerBackend
from veriphys.runners.local import RecordedRunner

# Error values near rounding level may differ between platforms, so they are compared against
# the limit they are judged by, not against each other.
SHARE_OF_LIMIT = 0.01


@dataclass(frozen=True)
class ReplayResult:
    """Whether a second evaluation reproduces the recorded verdicts."""

    status: Status
    recorded_status: Status
    matches: bool
    differences: tuple[str, ...]
    reran_candidate: bool


def _difference(old: CheckRecord, new: CheckRecord) -> str | None:
    if old.status != new.status:
        return f"{old.check_id}: recorded {old.status}, replayed {new.status}"
    if (old.observed is None) != (new.observed is None):
        return f"{old.check_id}: only one evaluation has a measured value"
    if old.observed is not None and new.observed is not None:
        slack = SHARE_OF_LIMIT * abs(new.allowed or 0.0) + 1e-9 * abs(new.observed)
        if abs(old.observed - new.observed) > slack:
            return f"{old.check_id}: recorded {old.observed:.6g}, replayed {new.observed:.6g}"
    before, after = old.allowed or 0.0, new.allowed or 0.0
    if abs(before - after) > 1e-6 * abs(after):
        return f"{old.check_id}: the recorded limit differs"
    return None


def replay_capsule(path: str | Path, runner: RunnerBackend | None = None) -> ReplayResult:
    """Verify a capsule, then evaluate every check again.

    Without ``runner`` the stored outputs are judged again. With one, the candidate is executed
    again; the caller must have checked that its digest matches the capsule.
    """
    capsule = read_capsule(path)
    return replay(capsule, runner)


def replay(capsule: Capsule, runner: RunnerBackend | None = None) -> ReplayResult:
    if not capsule.plan_rebuilt:
        raise CapsuleError(
            f"the capsule was made by another build ({capsule.report.product_version}); "
            "install that build to replay it"
        )
    recorded = {run.request.digest: run.outcome for run in capsule.runs}
    backend = runner or RecordedRunner(recorded, "recorded_outputs")
    executor = PlanExecutor(
        capsule.contract, capsule.plan, backend, capsule.report.candidate.digest
    )
    extra = read_supplemental(capsule.supplemental) if capsule.supplemental else ()
    searched = bool(capsule.report.execution.get("search_requested", True))
    records = executor.run(search=searched, supplemental=extra)
    status = overall_status(executor.obligations(records))
    new = {item.check_id: item for item in records}
    differences = []
    for old in capsule.report.checks:
        if old.check_id not in new:
            differences.append(f"{old.check_id}: not reproduced")
            continue
        text = _difference(old, new[old.check_id])
        if text:
            differences.append(text)
    old_status = capsule.report.overall_status
    if status != old_status:
        differences.insert(0, f"overall: recorded {old_status}, replayed {status}")
    return ReplayResult(status, old_status, not differences, tuple(differences), runner is not None)
