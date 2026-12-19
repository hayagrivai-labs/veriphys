"""Judge the outputs stored in a capsule again, or run the candidate again."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from veriphys.assurance.executor import PlanExecutor, read_supplemental
from veriphys.errors import CapsuleError
from veriphys.evidence.capsule import Capsule, read_capsule
from veriphys.mutation.operators import generate_mutants
from veriphys.planning.qualification import qualify
from veriphys.problems import build_problem
from veriphys.reporting.build import obligation_records
from veriphys.reporting.models import CheckRecord, Counterexample, Status, overall_status
from veriphys.runners.base import RunnerBackend
from veriphys.runners.local import RecordedRunner

# Error values near rounding level may differ between platforms, so they are compared against
# the limit they are judged by, not against each other.
SHARE_OF_LIMIT = 0.01

_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?")
# These hold measured values, or text that quotes them. Every other field must be reproduced
# exactly when the stored outputs are judged again.
_MEASURED = {"observed", "allowed", "summary", "reason", "details", "worst_point",
             "counterexample", "execution_ids"}  # fmt: skip
_MEASURED_IN_EXAMPLE = {"observed", "allowed", "ratio", "original_ratio", "summary"}


@dataclass(frozen=True)
class ReplayResult:
    """Whether a second evaluation reproduces the recorded verdicts."""

    status: Status
    recorded_status: Status
    matches: bool
    differences: tuple[str, ...]
    reran_candidate: bool


def _close(first: float, second: float, scale: float) -> bool:
    return abs(first - second) <= SHARE_OF_LIMIT * (scale + max(abs(first), abs(second)))


def _same_text(first: str, second: str, scale: float) -> bool:
    """Equal words, and numbers that agree to about the accuracy they are printed with."""
    if _NUMBER.sub("#", first) != _NUMBER.sub("#", second):
        return False
    pairs = zip(_NUMBER.findall(first), _NUMBER.findall(second), strict=True)
    return all(
        a == b or (not (a.isdigit() and b.isdigit()) and _close(float(a), float(b), scale))
        for a, b in pairs
    )


def _same(first: Any, second: Any, scale: float) -> bool:
    """Compare plain data. Numbers may differ by rounding; see ``SHARE_OF_LIMIT``."""
    if isinstance(first, Mapping) and isinstance(second, Mapping):
        return set(first) == set(second) and all(
            _same(first[key], second[key], 1.0 if str(key).endswith("ratio") else scale)
            for key in first
        )
    if isinstance(first, list | tuple) and isinstance(second, list | tuple):
        return len(first) == len(second) and all(
            _same(a, b, scale) for a, b in zip(first, second, strict=True)
        )
    if isinstance(first, str) and isinstance(second, str):
        return _same_text(first, second, scale)
    if isinstance(first, float) and isinstance(second, float):
        return _close(first, second, scale)
    return bool(first == second)


def _verdict_difference(old: CheckRecord, new: CheckRecord) -> str | None:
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


def _record_difference(old: CheckRecord, new: CheckRecord) -> str | None:
    """Compare everything else that a check record states."""
    scale = abs(new.allowed or 0.0)
    for name in CheckRecord.model_fields:
        if name not in _MEASURED and getattr(old, name) != getattr(new, name):
            return f"{old.check_id}: the recorded {name!r} differs"
    for name in ("summary", "reason", "details"):
        if not _same(getattr(old, name), getattr(new, name), scale):
            return f"{old.check_id}: the recorded {name!r} differs"
    decided = new.observed is not None and new.observed > SHARE_OF_LIMIT * scale
    if decided and old.worst_point != new.worst_point:
        return f"{old.check_id}: the recorded 'worst_point' differs"
    first, second = old.counterexample, new.counterexample
    if (first is None) != (second is None):
        return f"{old.check_id}: only one evaluation has a counterexample"
    if first is not None and second is not None:
        for name in Counterexample.model_fields:
            a, b = getattr(first, name), getattr(second, name)
            measured = name in _MEASURED_IN_EXAMPLE
            if not (_same(a, b, scale) if measured else a == b):
                return f"{old.check_id}: the recorded counterexample differs in {name!r}"
    return None


def _analysis_differences(capsule: Capsule) -> Iterable[str]:
    """Compare what the report says about the contract itself."""
    report = capsule.report
    fresh = {item.check_id: item for item in qualify(capsule.contract, capsule.plan)}
    if [item.check_id for item in report.qualification] != list(fresh):
        yield "contract qualification: other checks were recorded"
    for item in report.qualification:
        new = fresh.get(item.check_id)
        if new and not (item.status == new.status and _same_text(item.summary, new.summary, 1.0)):
            yield f"contract qualification: the recorded row {item.check_id!r} differs"
    if report.mutation.status == "COMPLETED":
        known = [item.id for item in generate_mutants(build_problem(capsule.contract))]
        listed = [item.id for item in report.mutation.mutants]
        if listed != known[: len(listed)] or len(listed) + report.mutation.not_run != len(known):
            yield "mutation analysis: the recorded mutants are not those of the contract"


def replay_capsule(path: str | Path, runner: RunnerBackend | None = None) -> ReplayResult:
    """Verify a capsule, then evaluate every check again.

    The stored outputs are always judged again. With ``runner`` the candidate is executed again as
    well; the caller must have checked that its digest matches the capsule.
    """
    capsule = read_capsule(path)
    return replay(capsule, runner)


def replay(capsule: Capsule, runner: RunnerBackend | None = None) -> ReplayResult:
    if not capsule.plan_rebuilt:
        raise CapsuleError(
            f"the capsule was made by another build ({capsule.report.product_version}); "
            "install that build to replay it"
        )
    status, differences = _evaluate(capsule, None)
    differences += _analysis_differences(capsule)
    if runner is not None:
        stored = [f"stored outputs: {text}" for text in differences]
        status, differences = _evaluate(capsule, runner)
        differences += stored
    return ReplayResult(
        status,
        capsule.report.overall_status,
        not differences,
        tuple(differences),
        runner is not None,
    )


def _evaluate(capsule: Capsule, runner: RunnerBackend | None) -> tuple[Status, list[str]]:
    """Judge stored or new outputs and compare the records with those of the report."""
    recorded = {run.request.digest: run.outcome for run in capsule.runs}
    backend = runner or RecordedRunner(recorded, "recorded_outputs")
    executor = PlanExecutor(
        capsule.contract, capsule.plan, backend, capsule.report.candidate.digest
    )
    extra = read_supplemental(capsule.supplemental) if capsule.supplemental else ()
    searched = capsule.report.execution["search_requested"] is True
    records = executor.run(search=searched, supplemental=extra)
    status = overall_status(obligation_records(capsule.plan, records))
    new = {item.check_id: item for item in records}
    differences = []
    for old in capsule.report.checks:
        again = new.pop(old.check_id, None)
        if again is None:
            differences.append(f"{old.check_id}: not reproduced")
            continue
        text = _verdict_difference(old, again)
        if text is None and runner is None:
            text = _record_difference(old, again)
        if text:
            differences.append(text)
    differences += [f"{name}: missing from the report" for name in new]
    if not searched:
        # The report alone says that no search was made. Look whether the outputs say otherwise.
        for item in executor.run(search=True, minimise=False):
            if item.mode == "search" and item.status == "FAIL":
                status = "FAIL"
                differences.append(
                    f"{item.check_id}: recorded as not requested, but a search finds a violation"
                )
    old_status = capsule.report.overall_status
    if status != old_status:
        differences.insert(0, f"overall: recorded {old_status}, replayed {status}")
    return status, differences
