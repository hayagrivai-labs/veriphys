"""Backends that never execute user-supplied code."""

from __future__ import annotations

import os
import sys
import tempfile
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

import numpy as np

from veriphys.contracts.models import RunnerPolicy
from veriphys.errors import SandboxPolicyError
from veriphys.runners.base import Isolation, RunnerBackend, RunnerDescription
from veriphys.runners.candidate import CandidateSource
from veriphys.runners.process import (
    batch_log,
    decode_outcomes,
    job_document,
    run_process,
    stream_limit,
)
from veriphys.runners.protocol import (
    ExecutionOutcome,
    ExecutionRequest,
    FloatArray,
    check_output,
    clean_text,
)

HARNESS = Path(__file__).with_name("harness.py")


class TrustedPackageRunner(RunnerBackend):
    """Runs benchmark programs that ship with VeriPhys, in a child process.

    This is not a sandbox. It refuses any source whose digest is not in the packaged corpus
    manifest, so it cannot be used to run a user's candidate.
    """

    def __init__(
        self, candidate: CandidateSource, trusted_digests: frozenset[str], policy: RunnerPolicy
    ) -> None:
        super().__init__()
        if candidate.digest not in trusted_digests:
            raise SandboxPolicyError(
                "the trusted runner only executes programs shipped with VeriPhys; "
                "use the docker runner for any other candidate"
            )
        self.candidate = candidate
        self.policy = policy

    def describe(self) -> RunnerDescription:
        return RunnerDescription(
            "trusted-package", "trusted_package_code", None,
            {"batch_seconds": self.policy.batch_seconds},
        )  # fmt: skip

    def execute(self, requests: Sequence[ExecutionRequest]) -> list[ExecutionOutcome]:
        array_bytes = max(8 * request.shape[0] * request.shape[1] for request in requests) + 4096
        environment = {"PYTHONHASHSEED": "0", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
        if "SYSTEMROOT" in os.environ:  # needed to start any process on Windows
            environment["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
        with tempfile.TemporaryDirectory(prefix="veriphys-trusted-") as folder:
            root = Path(folder)
            (root / "candidate").mkdir()
            self.candidate.write_to(root / "candidate")
            job = job_document(
                requests,
                module=self.candidate.module,
                callable_name=self.candidate.callable,
                isolation="inline",
                case_seconds=self.policy.case_seconds,
                max_array_bytes=array_bytes,
            )
            (root / "job.json").write_bytes(job)
            result = run_process(
                [sys.executable, "-I", "-B", str(HARNESS), str(root / "job.json"),
                 str(root / "candidate")],
                env=environment,
                seconds=self.policy.batch_seconds,
                max_stdout=stream_limit(
                    len(requests), array_bytes, self.policy.max_output_mb * 1_000_000
                ),
            )  # fmt: skip
        outcomes, facts = decode_outcomes(requests, result, array_bytes)
        self.logs.append(batch_log(result, facts))
        return outcomes


class RecordedRunner(RunnerBackend):
    """Serves outputs that already exist, keyed by request digest."""

    def __init__(self, recorded: Mapping[str, ExecutionOutcome], isolation: Isolation) -> None:
        super().__init__()
        self.recorded = recorded
        self.isolation = isolation

    def describe(self) -> RunnerDescription:
        return RunnerDescription("recorded", self.isolation)

    def execute(self, requests: Sequence[ExecutionRequest]) -> list[ExecutionOutcome]:
        return [
            self.recorded.get(request.digest)
            or ExecutionOutcome(request.digest, "NOT_EXECUTED", None, "no recorded output")
            for request in requests
        ]


ModelFunction = Callable[[ExecutionRequest], FloatArray]


class ModelRunner(RunnerBackend):
    """Evaluates a trusted in-process model: the contract's equations or a mutant of them.

    A model answers in the units of the contract's variables. A candidate answers in
    ``candidate.output_units``, and that is what a runner must return, so each output is divided
    by the problem's ``output_scale``.
    """

    batch_size = 1  # lets a session look at its time budget between two solves

    def __init__(
        self, function: ModelFunction, output_scale: FloatArray, label: str = "contract model"
    ) -> None:
        super().__init__()
        self.function = function
        self.output_scale = output_scale
        self.label = label

    def describe(self) -> RunnerDescription:
        return RunnerDescription("model", "trusted_model", None, {"model": self.label})

    def execute(self, requests: Sequence[ExecutionRequest]) -> list[ExecutionOutcome]:
        outcomes = []
        for request in requests:
            try:
                raw = np.asarray(self.function(request)) / self.output_scale
            except ArithmeticError as exc:
                message = clean_text(str(exc))
                outcomes.append(ExecutionOutcome(request.digest, "INVALID_OUTPUT", None, message))
                continue
            values, reason = check_output(raw, request.shape)
            outcomes.append(
                ExecutionOutcome(
                    request.digest,
                    "OK" if values is not None else "INVALID_OUTPUT",
                    values,
                    reason,
                )
            )
        return outcomes
