"""The only backend that may execute code VeriPhys does not ship.

Design: nothing on the host is writable from the container. Source, inputs and the frozen plan are
read-only mounts, results come back over a byte-limited stream, and scratch space is a small tmpfs.
The container runtime and the kernel are part of the trusted computing base; see docs/security.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from veriphys._version import __version__
from veriphys.canonical import sha256_bytes
from veriphys.contracts.models import RunnerPolicy
from veriphys.errors import RunnerError, RunnerUnavailableError, SandboxPolicyError
from veriphys.runners.base import RunnerBackend, RunnerDescription
from veriphys.runners.candidate import CandidateSource
from veriphys.runners.process import (
    batch_log,
    decode_outcomes,
    job_document,
    run_process,
    stream_limit,
)
from veriphys.runners.protocol import ExecutionOutcome, ExecutionRequest

HARNESS = Path(__file__).with_name("harness.py")
IMAGE_DIR = Path(__file__).with_name("image")
HARNESS_LABEL = "org.veriphys.harness-sha256"
SANDBOX_USER = "65532:65532"
PIDS_LIMIT = 64
SCRATCH_MB = 64
STARTUP_SECONDS = 30.0

_IMAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
_REPO_DIGEST = re.compile(r"^[a-z0-9][a-z0-9._/:\-]*@sha256:[0-9a-f]{64}$")
# The docker client needs these to find its daemon. None of them enters the container.
_CLIENT_VARIABLES = (
    "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "TEMP", "TMP", "APPDATA", "LOCALAPPDATA",
    "PROGRAMDATA", "PROGRAMFILES", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG",
    "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "XDG_RUNTIME_DIR",
)  # fmt: skip
CONTAINER_ENVIRONMENT = {
    "HOME": "/scratch",
    "TMPDIR": "/scratch",
    "LANG": "C.UTF-8",
    "OMP_NUM_THREADS": "1",
    "OPENBLAS_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "PYTHONHASHSEED": "0",
}
# The docker client copies proxy settings of its own configuration into every container, and such
# an address can hold a password. Setting the variables here prevents that.
_PROXIES = ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY")
CONTAINER_ENVIRONMENT |= {name: "" for proxy in _PROXIES for name in (proxy, proxy.lower())}


def harness_digest() -> str:
    """Digest of the harness with normalised line endings."""
    return sha256_bytes(HARNESS.read_bytes().replace(b"\r\n", b"\n"))


def default_image_tag() -> str:
    return f"veriphys-runner:{__version__}-{harness_digest()[7:19]}"


def docker_command() -> str:
    """Find the docker client in the absolute folders of PATH.

    ``shutil.which`` looks in the current folder first on Windows. That folder may be a checkout of
    the candidate, and a ``docker.bat`` in it would run on the host.
    """
    here = Path.cwd().resolve()
    names = ("docker.exe",) if os.name == "nt" else ("docker",)
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        folder = Path(entry.strip('"'))
        if not entry or not folder.is_absolute() or folder.resolve() == here:
            continue
        for name in names:
            path = folder / name
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
    raise RunnerUnavailableError("the docker command was not found in the folders of PATH")


def _client_environment() -> dict[str, str]:
    return {name: os.environ[name] for name in _CLIENT_VARIABLES if name in os.environ}


def _docker(*arguments: str, seconds: float = 60) -> subprocess.CompletedProcess[str]:
    executable = docker_command()
    try:
        return subprocess.run(  # noqa: S603 - argument list, no shell
            [executable, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            env=_client_environment(),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RunnerError(f"docker {arguments[0]} did not answer in {seconds:g} s") from exc


def daemon_information() -> dict[str, Any]:
    """Return facts about the Docker Engine, or raise if it cannot run the sandbox."""
    result = _docker("info", "--format", "{{json .}}")
    if result.returncode != 0:
        raise RunnerUnavailableError("the Docker Engine is not reachable")
    info = json.loads(result.stdout)
    if info.get("ServerErrors"):
        raise RunnerUnavailableError("the Docker Engine is not reachable")
    options = [str(item) for item in info.get("SecurityOptions") or []]
    facts = {
        "server_version": info.get("ServerVersion"),
        "os_type": info.get("OSType"),
        "cgroup_version": info.get("CgroupVersion"),
        "security_options": options,
        "memory_limit": bool(info.get("MemoryLimit")),
        "swap_limit": bool(info.get("SwapLimit")),
        "pids_limit": bool(info.get("PidsLimit")),
        "cpu_limit": bool(info.get("CpuCfsQuota")),
    }
    if facts["os_type"] != "linux":
        raise RunnerUnavailableError("the sandbox needs Linux containers")
    seccomp = [item for item in options if "seccomp" in item]
    if not seccomp or any("unconfined" in item for item in seccomp):
        raise SandboxPolicyError("the Docker Engine runs without a seccomp profile")
    missing = [name for name in facts if name.endswith("_limit") and not facts[name]]
    if missing:
        raise SandboxPolicyError(f"the Docker Engine cannot enforce: {', '.join(missing)}")
    return facts


def build_image() -> str:
    """Build the runner image from the packaged, pinned recipe and return its content digest."""
    with tempfile.TemporaryDirectory(prefix="veriphys-image-") as folder:
        context = Path(folder)
        for item in IMAGE_DIR.iterdir():
            if item.is_file():
                (context / item.name).write_bytes(item.read_bytes().replace(b"\r\n", b"\n"))
        (context / "harness.py").write_bytes(HARNESS.read_bytes().replace(b"\r\n", b"\n"))
        result = _docker(
            "build", "--label", f"{HARNESS_LABEL}={harness_digest()}",
            "--tag", default_image_tag(), str(context),
            seconds=1800,
        )  # fmt: skip
    if result.returncode != 0:
        raise RunnerError(f"building the runner image failed:\n{result.stderr[-2000:]}")
    return resolve_image(None)


def resolve_image(reference: str | None) -> str:
    """Resolve to an immutable image id and check that it contains this release's harness."""
    if reference is not None and not (
        _IMAGE_ID.fullmatch(reference) or _REPO_DIGEST.fullmatch(reference)
    ):
        raise SandboxPolicyError("a runner image must be given by digest, not by a mutable tag")
    result = _docker("image", "inspect", "--format", "{{json .}}", reference or default_image_tag())
    if result.returncode != 0:
        raise RunnerUnavailableError(
            "the runner image is not available; build it with 'veriphys runner build-image'"
        )
    data = json.loads(result.stdout)
    labels = (data.get("Config") or {}).get("Labels") or {}
    if labels.get(HARNESS_LABEL) != harness_digest():
        raise RunnerUnavailableError(
            "the runner image does not match this release; "
            "rebuild it with 'veriphys runner build-image'"
        )
    identifier = str(data["Id"])
    if not _IMAGE_ID.fullmatch(identifier):
        raise RunnerError("docker returned an unexpected image id")
    return identifier


@dataclass(frozen=True)
class SandboxLimits:
    """Effective limits: the contract's, capped by the system."""

    cpus: float
    memory_mb: int
    batch_seconds: float
    case_seconds: float
    max_output_bytes: int

    @classmethod
    def from_policy(cls, policy: RunnerPolicy) -> SandboxLimits:
        return cls(
            policy.cpu_limit,
            policy.memory_limit_mb,
            policy.batch_seconds,
            policy.case_seconds,
            policy.max_output_mb * 1_000_000,
        )


def container_arguments(name: str, image: str, mounts: Path, limits: SandboxLimits) -> list[str]:
    """Build the complete ``docker run`` argument list. Tests pin every security option."""
    arguments = [
        "run",
        "--name", name,
        "--pull", "never",
        "--network", "none",
        "--user", SANDBOX_USER,
        "--read-only",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges=true",
        "--ipc", "none",
        "--cpus", f"{limits.cpus:g}",
        "--memory", f"{limits.memory_mb}m",
        "--memory-swap", f"{limits.memory_mb}m",
        "--pids-limit", str(PIDS_LIMIT),
        "--ulimit", "nofile=256:256",
        "--ulimit", "core=0:0",
        "--ulimit", f"fsize={SCRATCH_MB * 1_000_000}:{SCRATCH_MB * 1_000_000}",
        "--tmpfs", f"/scratch:rw,noexec,nosuid,nodev,size={SCRATCH_MB}m,mode=1777",
        "--log-driver", "none",
        "--hostname", "sandbox",
        "--workdir", "/scratch",
    ]  # fmt: skip
    for key, value in CONTAINER_ENVIRONMENT.items():
        arguments += ["--env", f"{key}={value}"]
    for part in ("candidate", "input", "plan"):
        arguments += [
            "--mount",
            f"type=bind,source={mounts / part},target=/veriphys/{part},readonly",
        ]
    return [*arguments, image, "/veriphys/input/job.json", "/veriphys/candidate"]


class DockerRunner(RunnerBackend):
    """Runs each batch in a fresh container and removes it afterwards."""

    def __init__(
        self,
        candidate: CandidateSource,
        plan_json: bytes,
        policy: RunnerPolicy,
        image: str | None = None,
    ) -> None:
        super().__init__()
        self.candidate = candidate
        self.plan_json = plan_json
        self.limits = SandboxLimits.from_policy(policy)
        # Cases that all use their full time still fit into the time limit of one container.
        self.batch_size = max(1, int(policy.batch_seconds // policy.case_seconds))
        self.engine = daemon_information()
        self.image = resolve_image(image)

    def describe(self) -> RunnerDescription:
        return RunnerDescription(
            "docker",
            "container",
            self.image,
            {
                "engine": self.engine,
                "network": "none",
                "user": SANDBOX_USER,
                "capabilities": "none",
                "root_filesystem": "read-only",
                "cpus": self.limits.cpus,
                "memory_mb": self.limits.memory_mb,
                "pids": PIDS_LIMIT,
                "case_seconds": self.limits.case_seconds,
                "batch_seconds": self.limits.batch_seconds,
                "cases_per_container": self.batch_size,
                "max_output_bytes": self.limits.max_output_bytes,
            },
        )

    def execute(self, requests: Sequence[ExecutionRequest]) -> list[ExecutionOutcome]:
        array_bytes = max(8 * request.shape[0] * request.shape[1] for request in requests) + 4096
        name = f"veriphys-{uuid.uuid4().hex}"
        with tempfile.TemporaryDirectory(prefix="veriphys-run-") as folder:
            root = Path(folder)
            for part in ("candidate", "input", "plan"):
                (root / part).mkdir()
            self.candidate.write_to(root / "candidate")
            job = job_document(
                requests,
                module=self.candidate.module,
                callable_name=self.candidate.callable,
                isolation="fork",
                case_seconds=self.limits.case_seconds,
                max_array_bytes=array_bytes,
            )
            for target, data in (
                (root / "input" / "job.json", job),
                (root / "plan" / "frozen_plan.json", self.plan_json),
            ):
                target.write_bytes(data)
                target.chmod(0o644)
                target.parent.chmod(0o755)
            try:
                result = run_process(
                    [docker_command(), *container_arguments(name, self.image, root, self.limits)],
                    env=_client_environment(),
                    seconds=self.limits.batch_seconds + STARTUP_SECONDS,
                    max_stdout=stream_limit(
                        len(requests), array_bytes, self.limits.max_output_bytes
                    ),
                    kill=lambda: _kill(name),
                )
                memory_killed = _was_out_of_memory(name)
            finally:
                _docker("rm", "--force", name)
        if result.returncode in (125, 126, 127) and result.stopped_by is None:
            text = result.stderr.decode("utf-8", "replace").strip()[-500:]
            raise RunnerError(f"docker could not start the sandbox: {text}")
        outcomes, environment = decode_outcomes(requests, result, array_bytes, memory_killed)
        self.logs.append(batch_log(result, environment))
        return outcomes


def _kill(name: str) -> None:
    _docker("kill", name)


def _was_out_of_memory(name: str) -> bool:
    result = _docker("inspect", "--format", "{{.State.OOMKilled}}", name)
    return result.returncode == 0 and result.stdout.strip() == "true"
