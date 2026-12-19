"""Judge numbers that a model produced elsewhere, without running any model code.

This suits trained surrogates that need a GPU or private weights. The weakness is inherent: nothing
shows how the numbers were made, so the report labels them as supplied predictions.
"""

from __future__ import annotations

import io
import zipfile
from typing import Any

from veriphys.assurance.executor import PlanExecutor
from veriphys.canonical import canonical_json, sha256_bytes
from veriphys.contracts.models import Contract
from veriphys.errors import RunnerError
from veriphys.planning.models import FrozenPlan
from veriphys.planning.planner import verify_plan
from veriphys.reporting.models import CandidateIdentity
from veriphys.runners.base import RunnerBackend, RunnerDescription
from veriphys.runners.local import RecordedRunner
from veriphys.runners.protocol import (
    ExecutionOutcome,
    ExecutionRequest,
    ProtocolError,
    check_output,
    read_member,
    read_npy,
)

MAX_PREDICTION_BYTES = 500_000_000


class _Collector(RunnerBackend):
    """Records which requests a plan makes, without answering them."""

    def __init__(self) -> None:
        super().__init__()
        self.requests: dict[str, ExecutionRequest] = {}

    def describe(self) -> RunnerDescription:
        return RunnerDescription("collector", "supplied_predictions")

    def execute(self, requests: Any) -> list[ExecutionOutcome]:
        self.requests.update({item.digest: item for item in requests})
        return [ExecutionOutcome(item.digest, "NOT_EXECUTED") for item in requests]


def plan_requests(contract: Contract, plan: FrozenPlan) -> list[ExecutionRequest]:
    """Every request of the fixed checks, in a stable order."""
    verify_plan(plan, contract)
    collector = _Collector()
    PlanExecutor(contract, plan, collector).run(search=False, minimise=False)
    return list(collector.requests.values())


def export_requests(contract: Contract, plan: FrozenPlan) -> bytes:
    """Describe the inputs a model must be evaluated at.

    The answer is an ``.npz`` file with one real array per request, named ``case_00000`` and so on.
    """
    rows = [
        {"name": f"case_{index:05d}", **request.to_dict()}
        for index, request in enumerate(plan_requests(contract, plan))
    ]
    return canonical_json(
        {
            "schema": "veriphys.prediction_requests",
            "schema_version": "1.0",
            "contract_digest": plan.contract_digest,
            "plan_digest": plan.plan_digest,
            "requests": rows,
        }
    )


def load_predictions(
    contract: Contract, plan: FrozenPlan, data: bytes, label: str = "predictions"
) -> tuple[RunnerBackend, CandidateIdentity]:
    """Read predictions as hostile input and return a runner that serves them.

    A missing array is treated as not executed. An array with a wrong shape, type or non-finite
    values counts as invalid output of the model.
    """
    if len(data) > MAX_PREDICTION_BYTES:
        raise RunnerError("the prediction file is too large")
    requests = {
        f"case_{index:05d}.npy": item for index, item in enumerate(plan_requests(contract, plan))
    }
    recorded: dict[str, ExecutionOutcome] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if len({item.filename for item in members}) != len(members):
                raise RunnerError("the prediction file contains a name twice")
            for member in members:
                request = requests.get(member.filename)
                if request is None:
                    raise RunnerError(f"unexpected prediction {member.filename[:80]!r}")
                limit = 8 * request.shape[0] * request.shape[1] + 4096
                raw = read_member(archive, member, limit)
                recorded[request.digest] = _outcome(request, raw, limit)
    except RunnerError:
        raise
    except ProtocolError as exc:
        raise RunnerError(f"the prediction file cannot be used: {exc}") from exc
    except Exception as exc:  # the archive is hostile and zipfile documents no closed list
        raise RunnerError("the prediction file is not a readable .npz file") from exc
    identity = CandidateIdentity(label=label, digest=sha256_bytes(data))
    return RecordedRunner(recorded, "supplied_predictions"), identity


def _outcome(request: ExecutionRequest, raw: bytes, limit: int) -> ExecutionOutcome:
    if len(raw) > limit:
        return ExecutionOutcome(request.digest, "INVALID_OUTPUT", None, "array is too large")
    try:
        values, reason = check_output(read_npy(raw), request.shape)
    except ProtocolError as exc:
        values, reason = None, str(exc)
    return ExecutionOutcome(
        request.digest, "INVALID_OUTPUT" if values is None else "OK", values, reason
    )
