"""Shared plumbing for runners that start a process and read its bounded result stream."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import IO, Any

from veriphys.runners.base import BatchLog
from veriphys.runners.protocol import (
    PROTOCOL,
    ExecutionOutcome,
    ExecutionRequest,
    OutcomeStatus,
    ProtocolError,
    check_output,
    clean_text,
    parse_frames,
    read_npz_array,
    redact,
)

LOG_KEEP_BYTES = 64_000
LOG_KILL_BYTES = 8_000_000
_REPORTED = frozenset(
    {"OK", "INVALID_OUTPUT", "CANDIDATE_EXCEPTION", "LOAD_ERROR", "TIMEOUT", "RESOURCE_LIMIT"}
)


@dataclass(frozen=True)
class ProcessResult:
    """Raw facts about a finished or killed process."""

    stdout: bytes
    stderr: bytes
    returncode: int | None
    stopped_by: str | None  # "time", "output" or None


class _Collector(threading.Thread):
    """Drains a pipe, keeps a bounded prefix and reports when too much was written."""

    def __init__(
        self, stream: IO[bytes], keep: int, kill_at: int, on_flood: Callable[[], None]
    ) -> None:
        super().__init__(daemon=True)
        self.stream, self.keep, self.kill_at, self.on_flood = stream, keep, kill_at, on_flood
        self.data = bytearray()
        self.total = 0

    def run(self) -> None:
        flooded = False
        while chunk := self.stream.read1(65536):  # type: ignore[attr-defined]
            self.total += len(chunk)
            if len(self.data) < self.keep:
                self.data += chunk[: self.keep - len(self.data)]
            if self.total > self.kill_at and not flooded:
                flooded = True
                self.on_flood()


def run_process(
    command: Sequence[str],
    *,
    env: Mapping[str, str],
    seconds: float,
    max_stdout: int,
    kill: Callable[[], None] | None = None,
) -> ProcessResult:
    """Run a command with limits on time and on bytes written to each stream."""
    process = subprocess.Popen(  # noqa: S603 - argument list, no shell
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(env),
    )
    flood = threading.Event()

    def stop() -> None:
        if kill is not None:
            kill()
        process.kill()

    def on_flood() -> None:
        flood.set()
        stop()

    assert process.stdout is not None and process.stderr is not None
    out = _Collector(process.stdout, max_stdout, max_stdout, on_flood)
    err = _Collector(process.stderr, LOG_KEEP_BYTES, LOG_KILL_BYTES, on_flood)
    out.start()
    err.start()
    stopped_by = None
    deadline = time.monotonic() + seconds
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        stopped_by = "time"
        stop()
        process.wait(timeout=30)
    finally:
        if process.poll() is None:
            stop()
    for collector in (out, err):
        collector.join(timeout=max(5.0, deadline - time.monotonic()))
    if flood.is_set():
        stopped_by = "output"
    return ProcessResult(bytes(out.data), bytes(err.data), process.returncode, stopped_by)


def job_document(
    requests: Sequence[ExecutionRequest],
    *,
    module: str,
    callable_name: str,
    isolation: str,
    case_seconds: float,
    max_array_bytes: int,
) -> bytes:
    """Describe a batch for the harness. Only declared inputs are included."""
    rows = []
    for index, request in enumerate(requests):
        row = request.to_dict()
        del row["shape"], row["replicate"]
        rows.append({"index": index, **row})
    return json.dumps(
        {
            "protocol": PROTOCOL,
            "module": module,
            "callable": callable_name,
            "isolation": isolation,
            "case_seconds": case_seconds,
            "max_array_bytes": max_array_bytes,
            "requests": rows,
        },
        allow_nan=False,
    ).encode("utf-8")


def stream_limit(count: int, max_array_bytes: int, max_output_bytes: int) -> int:
    """Largest acceptable result stream for a batch."""
    return min(max_output_bytes, count * (max_array_bytes + 2_000)) + 100_000


def decode_outcomes(
    requests: Sequence[ExecutionRequest],
    result: ProcessResult,
    max_array_bytes: int,
    memory_killed: bool = False,
) -> tuple[list[ExecutionOutcome], dict[str, Any]]:
    """Turn a result stream into validated outcomes. Missing results get an explicit status."""
    environment: dict[str, Any] = {}
    found: dict[int, ExecutionOutcome] = {}
    problem = ""
    try:
        frames = parse_frames(result.stdout, max_array_bytes + 10_000)
    except ProtocolError as exc:
        frames, problem = [], str(exc)
    # The harness writes its description before it loads the candidate, so only the first frame
    # can be one. A later one was written by the candidate.
    if frames and frames[0][0].get("kind") == "begin":
        environment = _environment(frames[0][0])
        frames = frames[1:]
    for header, payload in frames:
        index, status = header.get("index"), header.get("status")
        if type(index) is not int or not 0 <= index < len(requests) or index in found:
            continue
        if status not in _REPORTED:
            continue
        found[index] = _outcome(requests[index], status, header, payload, max_array_bytes)
    missing: OutcomeStatus
    if result.stopped_by == "time":
        missing, text = "TIMEOUT", "the batch time limit was reached"
    elif result.stopped_by == "output":
        missing, text = "RESOURCE_LIMIT", "the candidate wrote more output than allowed"
    elif memory_killed:
        missing, text = "RESOURCE_LIMIT", "the memory limit was reached"
    elif problem:
        missing, text = "INVALID_OUTPUT", problem
    else:
        missing = "CANDIDATE_EXCEPTION"
        text = f"the candidate process ended early with exit code {result.returncode}"
    outcomes = [
        found.get(index) or ExecutionOutcome(request.digest, missing, None, text)
        for index, request in enumerate(requests)
    ]
    return outcomes, environment


def _environment(header: Mapping[str, Any]) -> dict[str, Any]:
    """Facts about the interpreter, as short printable text."""
    facts: dict[str, Any] = {
        key: clean_text(value, 100)
        for key in ("python", "numpy", "scipy", "platform")
        if isinstance(value := header.get(key), str)
    }
    names = header.get("variables")
    if isinstance(names, list):
        facts["variables"] = [clean_text(str(item), 100) for item in names[:100]]
    return facts


def _outcome(
    request: ExecutionRequest,
    status: OutcomeStatus,
    header: Mapping[str, Any],
    payload: bytes,
    max_array_bytes: int,
) -> ExecutionOutcome:
    message = clean_text(str(header.get("message", "")))
    if status != "OK":
        return ExecutionOutcome(request.digest, status, None, message)
    try:
        values, reason = check_output(read_npz_array(payload, max_array_bytes), request.shape)
    except ProtocolError as exc:
        values, reason = None, str(exc)
    if values is None:
        return ExecutionOutcome(request.digest, "INVALID_OUTPUT", None, reason)
    return ExecutionOutcome(request.digest, "OK", values, "")


def batch_log(result: ProcessResult, environment: dict[str, Any]) -> BatchLog:
    """Keep the bounded, redacted candidate log. The harness sends both streams to stderr."""
    text = redact(result.stderr.decode("utf-8", "replace"))
    return BatchLog(text.encode("utf-8"), environment)
