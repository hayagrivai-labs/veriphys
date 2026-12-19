import itertools
import os
import sys
import time
from pathlib import Path

import pytest
from support import contract_of, plan_of, program, test_runner

from veriphys.benchmarks.corpus import get_case, trusted_digests
from veriphys.errors import RunnerError, RunnerUnavailableError, SandboxPolicyError
from veriphys.problems import build_problem
from veriphys.runners import docker
from veriphys.runners.base import ExecutionSession, RunnerBackend, RunnerDescription
from veriphys.runners.candidate import MAX_FILES, load_candidate
from veriphys.runners.local import TrustedPackageRunner
from veriphys.runners.process import LOG_KEEP_BYTES, run_process
from veriphys.runners.protocol import ExecutionOutcome

DECAY = "exponential-decay"


def requests(count=1, case=DECAY):
    problem = build_problem(contract_of(case))
    return [problem.request(problem.nominal(), replicate=i, resolution=5) for i in range(count)]


def run(text, count=1):
    contract = contract_of(DECAY)
    return test_runner(program(text), contract).execute(requests(count))


SOLVE = "def solve(*, parameters, initial_state, t_eval, config):\n    "


@pytest.mark.parametrize(
    ("body", "status", "message"),
    [
        ("return [[0.0] * len(t_eval)]", "OK", ""),
        ("return [[0j] * len(t_eval)]", "INVALID_OUTPUT", "complex"),
        ("return [0.0] * len(t_eval)", "INVALID_OUTPUT", "shape"),
        ("return [[0.0, 0.0, float('nan'), 0.0, 0.0]]", "INVALID_OUTPUT", "(0, 2)"),
        ("return 'PASS'", "INVALID_OUTPUT", "not a real number"),
        ("return {'overall_status': 'PASS'}", "INVALID_OUTPUT", "not a numeric array"),
        ("return None", "INVALID_OUTPUT", "not a numeric array"),
        ("raise ValueError('password=hunter2')", "CANDIDATE_EXCEPTION", "[REDACTED]"),
        ("raise SystemExit(0)", "CANDIDATE_EXCEPTION", "SystemExit"),
        ("import os; os._exit(0)", "CANDIDATE_EXCEPTION", "exit code 0"),
        ("print('x' * 100); return [[1.0] * len(t_eval)]", "OK", ""),
    ],
)
def test_harness_reports_what_the_candidate_did(body, status, message):
    (outcome,) = run(SOLVE + body)
    assert (outcome.status, message in outcome.message) == (status, True), outcome
    assert "hunter2" not in outcome.message


@pytest.mark.parametrize(
    "text", ["def solve(:", "import does_not_exist", "solve = 3", "x = 1", "raise SystemExit"]
)
def test_programs_that_cannot_be_loaded(text):
    (outcome,) = run(text)
    assert outcome.status == "LOAD_ERROR"


def test_candidate_receives_only_the_declared_inputs():
    text = (
        "def solve(**inputs):\n"
        "    assert sorted(inputs) == ['config', 'initial_state', 'parameters', 't_eval']\n"
        "    assert inputs['parameters'] == {'rate': 0.7}\n"
        "    assert inputs['config'] == {'max_step': 0.01}\n"
        "    return [[inputs['initial_state'][0]] * len(inputs['t_eval'])]\n"
    )
    (outcome,) = run(text)
    assert outcome.ok and outcome.values is not None and outcome.values[0, 0] == 2.0


def test_the_runner_for_packaged_programs_refuses_anything_else():
    case = get_case(DECAY)
    good = case.correct(next(iter(case.document.correct)))
    TrustedPackageRunner(good, trusted_digests(), case.contract.verification.runner)
    with pytest.raises(SandboxPolicyError, match="only executes programs shipped"):
        TrustedPackageRunner(
            program("import os"), trusted_digests(), case.contract.verification.runner
        )


# -- locating candidates ------------------------------------------------------------------------


def test_candidate_digest_depends_on_content_and_entry_point(tmp_path):
    path = tmp_path / "model.py"
    path.write_text("def solve(): ...\ndef other(): ...\n", encoding="utf-8")
    first = load_candidate(f"{path}:solve")
    assert first.module == "model" and first.callable == "solve"
    assert load_candidate(f"{path}:solve").digest == first.digest
    assert load_candidate(f"{path}:other").digest != first.digest
    path.write_text("def solve(): ...\ndef other(): ... \n", encoding="utf-8")
    assert load_candidate(f"{path}:solve").digest != first.digest


def test_loading_a_candidate_does_not_execute_it(tmp_path):
    marker = tmp_path / "executed"
    path = tmp_path / "evil.py"
    path.write_text(f"open({str(marker)!r}, 'w')\n", encoding="utf-8")
    load_candidate(f"{path}:solve")
    assert not marker.exists()


def test_packages_are_copied_without_caches(tmp_path):
    root = tmp_path / "project"
    (root / "pkg" / "__pycache__").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (root / "pkg" / "model.py").write_text("def solve(): ...", encoding="utf-8")
    (root / "pkg" / "__pycache__" / "x.pyc").write_bytes(b"")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("secret", encoding="utf-8")
    source = load_candidate(f"{root}:pkg.model:solve")
    assert sorted(source.files) == ["pkg/__init__.py", "pkg/model.py"]


@pytest.mark.parametrize(
    "spec", ["", "model.py", "missing.py:solve", "model.txt:solve", "model.py:a b", ".:os.path:x",
             "model.py:solve;import os", "bad-name.py:solve"],
)  # fmt: skip
def test_bad_candidate_references(spec, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ("model.py", "model.txt", "bad-name.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    with pytest.raises(RunnerError):
        load_candidate(spec)


def test_symbolic_links_are_refused(tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    root = tmp_path / "project"
    root.mkdir()
    (root / "model.py").write_text("", encoding="utf-8")
    try:
        (root / "data.txt").symlink_to(outside)
    except OSError:
        pytest.skip("this account may not create symbolic links")
    with pytest.raises(RunnerError, match="symbolic link"):
        load_candidate(f"{root}:model:solve")


def test_candidate_size_is_bounded(tmp_path):
    for index in range(MAX_FILES + 1):
        (tmp_path / f"m{index}.py").write_text("", encoding="utf-8")
    with pytest.raises(RunnerError, match="exceeds"):
        load_candidate(f"{tmp_path}:m0:solve")


# -- limits on a process ------------------------------------------------------------------------


def child(code, **options):
    defaults = {"env": {**os.environ}, "seconds": 60, "max_stdout": 1000}
    return run_process([sys.executable, "-c", code], **{**defaults, **options})


def test_a_process_is_stopped_at_its_time_limit():
    started = time.monotonic()
    result = child("import time; print('x', flush=True); time.sleep(60)", seconds=3)
    assert result.stopped_by == "time" and result.stdout.startswith(b"x")
    assert time.monotonic() - started < 30


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_output_is_still_read_while_a_flood_is_stopped(tmp_path, stream):
    """The Docker Engine stops a container only if its output is read. This child is the same: it
    looks for the request to stop after each write, and a full pipe would block it for ever."""
    stop, stopped = tmp_path / "stop", tmp_path / "stopped"

    def kill():
        stop.touch()
        limit = time.monotonic() + 20
        while not stopped.exists():
            assert time.monotonic() < limit, "the process is blocked, because nobody reads"
            time.sleep(0.01)

    code = (
        "import pathlib, sys\n"
        f"while not pathlib.Path({str(stop)!r}).exists():\n"
        f"    sys.{stream}.buffer.write(b'x' * 100_000); sys.{stream}.buffer.flush()\n"
        f"pathlib.Path({str(stopped)!r}).touch()\n"
    )
    result = child(code, kill=kill)
    assert result.stopped_by == "output" and stopped.exists()
    assert len(result.stdout) <= 1000 and len(result.stderr) <= LOG_KEEP_BYTES


def test_a_process_is_killed_even_if_the_container_cannot_be(tmp_path):
    def kill():
        raise RunnerError("the engine did not answer")

    with pytest.raises(RunnerError, match="did not answer"):
        child("import time; time.sleep(600)", seconds=1, kill=kill)


def test_a_finished_process_is_not_called_stopped():
    result = child("import sys; print('done'); sys.exit(3)")
    assert (result.stopped_by, result.returncode, result.stdout.strip()) == (None, 3, b"done")


# -- sessions -----------------------------------------------------------------------------------


class Counter(RunnerBackend):
    def __init__(self, batch_size=None):
        super().__init__()
        self.batch_size = batch_size
        self.batches = []

    def describe(self):
        return RunnerDescription("counter", "trusted_model")

    def execute(self, items):
        self.batches.append(len(items))
        return [ExecutionOutcome(item.digest, "CANDIDATE_EXCEPTION") for item in items]


def test_sessions_respect_the_case_budget_and_batch_size():
    runner = Counter(batch_size=3)
    session = ExecutionSession(runner, max_cases=7, max_seconds=60)
    outcomes = session.run(requests(10))
    assert runner.batches == [3, 3, 1]
    assert [item.status for item in outcomes[7:]] == ["NOT_EXECUTED"] * 3
    assert session.remaining_cases() == 0
    session.run(requests(7))  # already known, so nothing runs again
    assert runner.batches == [3, 3, 1]


def test_sessions_stop_at_the_time_budget():
    now = [0.0]
    runner = Counter()
    session = ExecutionSession(runner, max_cases=10, max_seconds=5, clock=lambda: now[0])
    now[0] = 6.0
    assert session.run(requests(1))[0].status == "NOT_EXECUTED"
    assert runner.batches == []


def test_the_time_budget_is_checked_before_every_batch():
    now = [0.0]

    class Slow(Counter):
        def execute(self, items):
            now[0] += 300.0
            return super().execute(items)

    runner = Slow(batch_size=1)
    session = ExecutionSession(runner, max_cases=800, max_seconds=900, clock=lambda: now[0])
    outcomes = session.run(requests(40))
    assert len(runner.batches) == 3
    assert [item.status for item in outcomes[3:]] == ["NOT_EXECUTED"] * 37


# -- sandbox configuration ----------------------------------------------------------------------


def arguments(tmp_path):
    limits = docker.SandboxLimits.from_policy(plan_of(DECAY).runner)
    return docker.container_arguments("name", "sha256:" + "a" * 64, tmp_path, limits)


def test_every_isolation_option_is_set(tmp_path):
    line = arguments(tmp_path)
    pairs = set(itertools.pairwise(line))
    for option in [
        ("--network", "none"), ("--user", "65532:65532"), ("--cap-drop", "ALL"),
        ("--security-opt", "no-new-privileges=true"), ("--ipc", "none"), ("--cpus", "1"),
        ("--memory", "512m"), ("--memory-swap", "512m"), ("--pids-limit", "64"),
        ("--log-driver", "none"), ("--pull", "never"),
        ("--tmpfs", "/scratch:rw,noexec,nosuid,nodev,size=64m,mode=1777"),
    ]:  # fmt: skip
        assert option in pairs
    assert "--read-only" in line


def test_nothing_weakens_the_sandbox(tmp_path):
    line = " ".join(arguments(tmp_path))
    for text in ("--privileged", "--cap-add", "docker.sock", "host", "unconfined", "--volume",
                 "--env-file", "--device", "--pid ", "--userns"):  # fmt: skip
        assert text not in line.replace("--hostname", "")


def test_all_mounts_are_read_only(tmp_path):
    line = arguments(tmp_path)
    mounts = [line[i + 1] for i, item in enumerate(line) if item == "--mount"]
    assert len(mounts) == 3
    assert all(item.endswith(",readonly") for item in mounts)
    assert {item.split("target=")[1].split(",")[0] for item in mounts} == {
        "/veriphys/candidate", "/veriphys/input", "/veriphys/plan",
    }  # fmt: skip


def test_host_environment_is_not_forwarded(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "sentinel-token")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "sentinel-key")
    line = arguments(tmp_path)
    names = {line[i + 1].split("=")[0] for i, item in enumerate(line) if item == "--env"}
    assert names == set(docker.CONTAINER_ENVIRONMENT)
    assert "sentinel" not in " ".join(line)
    assert "sentinel" not in " ".join(docker._client_environment().values())


def test_proxy_settings_of_the_docker_client_are_overridden(tmp_path):
    """The client copies them into each container unless the command sets them."""
    line = arguments(tmp_path)
    given = [line[i + 1] for i, item in enumerate(line) if item == "--env"]
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"):
        assert f"{name}=" in given and f"{name.lower()}=" in given


def test_docker_is_never_taken_from_the_current_folder(tmp_path, monkeypatch):
    """The current folder may be a checkout of the candidate."""
    here, installed = tmp_path / "checkout", tmp_path / "installed"
    for folder in (here, installed):
        folder.mkdir()
        for name in ("docker", "docker.exe", "docker.bat", "docker.cmd"):
            (folder / name).write_bytes(b"")
            (folder / name).chmod(0o755)
    monkeypatch.chdir(here)
    for unsafe in ("", ".", str(here), f'"{here}"', "relative"):
        monkeypatch.setenv("PATH", unsafe)
        with pytest.raises(RunnerUnavailableError, match="not found in the folders of PATH"):
            docker.docker_command()
    monkeypatch.setenv("PATH", os.pathsep.join([".", str(here), str(installed)]))
    assert Path(docker.docker_command()).parent == installed


@pytest.mark.parametrize("image", ["python:3.12", "latest", "sha256:abc", "x@sha256:abc", "--rm"])
def test_mutable_image_references_are_refused(image):
    with pytest.raises(SandboxPolicyError, match="digest"):
        docker.resolve_image(image)


def test_missing_docker_is_an_error_and_not_a_fallback(monkeypatch):
    monkeypatch.setenv("PATH", "")
    contract = contract_of(DECAY)
    with pytest.raises(RunnerUnavailableError, match="docker command was not found"):
        docker.DockerRunner(program("x = 1"), b"{}", contract.verification.runner)


@pytest.mark.parametrize(
    ("facts", "error"),
    [
        ({"OSType": "windows"}, "Linux containers"),
        ({"SecurityOptions": []}, "seccomp"),
        ({"SecurityOptions": ["name=seccomp,profile=unconfined"]}, "seccomp"),
        ({"PidsLimit": False}, "cannot enforce: pids_limit"),
        ({"MemoryLimit": False}, "cannot enforce: memory_limit"),
        ({"SwapLimit": False}, "cannot enforce: swap_limit"),
        ({"CpuCfsQuota": False}, "cannot enforce: cpu_limit"),
    ],
)
def test_engines_that_cannot_isolate_are_refused(monkeypatch, facts, error):
    import json
    import subprocess

    info = {"OSType": "linux", "SecurityOptions": ["name=seccomp,profile=builtin"],
            "MemoryLimit": True, "SwapLimit": True, "PidsLimit": True, "CpuCfsQuota": True,
            "ServerVersion": "28", **facts}  # fmt: skip
    monkeypatch.setattr(
        docker, "_docker", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(info), "")
    )
    with pytest.raises(RunnerError, match=error):
        docker.daemon_information()


def test_image_must_contain_this_harness(monkeypatch):
    import json
    import subprocess

    data = {"Id": "sha256:" + "b" * 64, "Config": {"Labels": {docker.HARNESS_LABEL: "sha256:old"}}}
    monkeypatch.setattr(
        docker, "_docker", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(data), "")
    )
    with pytest.raises(RunnerUnavailableError, match="does not match this release"):
        docker.resolve_image(None)
    data["Config"]["Labels"][docker.HARNESS_LABEL] = docker.harness_digest()
    assert docker.resolve_image(None) == "sha256:" + "b" * 64


def test_image_recipe_is_pinned():
    recipe = (docker.IMAGE_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "@sha256:" in recipe.split("FROM ")[1].splitlines()[0]
    assert "--require-hashes" in recipe and "USER 65532:65532" in recipe
    lock = (docker.IMAGE_DIR / "requirements.lock").read_text(encoding="utf-8")
    names = [line for line in lock.splitlines() if line and line[0].isalpha()]
    assert names and all("==" in line for line in names) and "--hash=sha256:" in lock
