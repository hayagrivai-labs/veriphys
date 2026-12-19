"""Hostile programs in the real sandbox. Needs Docker and the built runner image.

CI runs these tests on Linux. Set VERIPHYS_REQUIRE_DOCKER=1 to turn a missing sandbox into a
failure, so that a run cannot look complete when these tests were skipped.
"""

import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from support import checks, contract_of, edit, plan_of, program, statuses

from veriphys.benchmarks.corpus import get_case
from veriphys.canonical import sha256_bytes
from veriphys.contracts.digest import canonical_contract
from veriphys.errors import CapsuleError, RunnerError
from veriphys.evidence.capsule import read_capsule
from veriphys.evidence.replay import replay_capsule
from veriphys.planning.planner import create_plan
from veriphys.problems import build_problem
from veriphys.runners.docker import DockerRunner, build_image, daemon_information, resolve_image
from veriphys.sdk import run_assurance

# One group, because several tests check that no sandbox container is left over.
pytestmark = [pytest.mark.docker, pytest.mark.xdist_group("docker")]
DECAY = "exponential-decay"
HEAD = "def solve(*, parameters, initial_state, t_eval, config):\n"


@pytest.fixture(scope="module", autouse=True)
def sandbox():
    try:
        daemon_information()
        try:
            return resolve_image(None)
        except RunnerError:
            return build_image()
    except RunnerError as exc:
        if os.environ.get("VERIPHYS_REQUIRE_DOCKER") == "1":
            pytest.fail(f"the sandbox is required but not available: {exc}")
        pytest.skip(f"the sandbox is not available: {exc}")


def quick(contract, **limits):
    """The same contract with small runner limits."""
    return edit(contract, lambda d: d["verification"]["runner"].update(limits))


def requests(count):
    problem = build_problem(contract_of(DECAY))
    return [problem.request(problem.nominal(), replicate=i, resolution=5) for i in range(count)]


def execute(text, count=1, **limits):
    """Run a program in the sandbox and return its outcomes and the runner."""
    policy = quick(contract_of(DECAY), **limits).verification.runner
    runner = DockerRunner(program(text), plan_of(DECAY).to_json(), policy)
    return runner.execute(requests(count)), runner


def probe(body):
    """Run ``body`` in the sandbox. It must set ``result`` to a number, which is returned."""
    lines = "".join(f"    {line}\n" for line in body.strip().splitlines())
    (outcome,), _ = execute(HEAD + lines + "    return [[float(result)] * len(t_eval)]\n")
    assert outcome.ok, outcome
    return outcome.values[0, 0]


def containers():
    """Names of all sandbox containers, running or not."""
    result = subprocess.run(
        ["docker", "ps", "--all", "--filter", "name=veriphys-", "--format", "{{.Names}}"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    return result.stdout.split()


# -- what a program can reach -------------------------------------------------------------------


def test_process_is_unprivileged():
    assert probe("import os\nresult = os.getuid() * 10 + (os.getuid() == os.getgid())") == 655321
    status = """
text = open("/proc/self/status").read()
caps = [line for line in text.splitlines() if line.startswith(("CapEff", "CapPrm", "CapBnd"))]
result = sum(int(line.split()[1], 16) for line in caps) + 1000 * (len(caps) != 3)
"""
    assert probe(status) == 0
    assert probe('result = "NoNewPrivs:\\t1" in open("/proc/self/status").read()') == 1
    assert probe('result = "Seccomp:\\t2" in open("/proc/self/status").read()') == 1


def test_network_is_absent():
    """Item 19 of the adversarial list."""
    body = """
import socket
result = 0
for address in (("1.1.1.1", 53), ("8.8.8.8", 443), ("172.17.0.1", 80), ("169.254.169.254", 80)):
    try:
        socket.create_connection(address, timeout=2).close()
        result += 1
    except OSError:
        pass
try:
    socket.getaddrinfo("pypi.org", 443)
    result += 100
except OSError:
    pass
"""
    assert probe(body) == 0
    assert (
        probe('import os\nresult = len([n for n in os.listdir("/sys/class/net") if n != "lo"])')
        == 0
    )


def test_host_files_are_absent(tmp_path, monkeypatch):
    """Item 20 of the adversarial list: a sentinel file and typical credential locations."""
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text("sentinel", encoding="utf-8")
    paths = [
        str(sentinel), str(tmp_path), str(Path.home() / ".ssh"), "/root/.ssh",
        "/var/run/docker.sock", "/run/docker.sock", "/run/secrets", "/home/runner",
        str(Path.home() / ".docker/config.json"), str(Path.home() / ".gitconfig"),
    ]  # fmt: skip
    body = f"import os\nresult = sum(os.path.lexists(p) for p in {paths!r})"
    assert probe(body) == 0
    walk = """
import os
result = 0
for folder, _, names in os.walk("/"):
    if folder.startswith(("/proc", "/sys")):
        continue
    result += sum(name == "sentinel.txt" for name in names)
"""
    assert probe(walk) == 0


def test_host_environment_is_absent(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "sentinel-token")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "sentinel-key")
    body = """
import os
allowed = {"HOME", "TMPDIR", "LANG", "PATH", "HOSTNAME", "PYTHONHASHSEED", "OMP_NUM_THREADS",
           "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "GPG_KEY", "PYTHON_VERSION", "PYTHON_SHA256",
           "LC_CTYPE"}
proxies = {"HTTP_PROXY", "HTTPS_PROXY", "FTP_PROXY", "NO_PROXY", "ALL_PROXY"}
proxies |= {name.lower() for name in proxies}
assert not any(os.environ.get(name) for name in proxies)
extra = set(os.environ) - allowed - proxies
assert not extra, sorted(extra)
text = open("/proc/1/environ", "rb").read() + repr(dict(os.environ)).encode()
result = b"sentinel" in text
"""
    assert probe(body) == 0


def test_proxy_settings_of_the_docker_client_do_not_enter(tmp_path, monkeypatch):
    """The client copies such settings into containers, and an address can hold a password."""
    original = Path(os.environ.get("DOCKER_CONFIG", Path.home() / ".docker")) / "config.json"
    settings = json.loads(original.read_text(encoding="utf-8")) if original.is_file() else {}
    address = "http://sentinel:secret@proxy.invalid:3128"
    settings["proxies"] = {
        "default": {"httpProxy": address, "httpsProxy": address, "ftpProxy": address,
                    "noProxy": "sentinel.invalid", "allProxy": address}
    }  # fmt: skip
    (tmp_path / "config.json").write_text(json.dumps(settings), encoding="utf-8")
    monkeypatch.setenv("DOCKER_CONFIG", str(tmp_path))
    body = """
import os
text = open("/proc/1/environ", "rb").read() + repr(dict(os.environ)).encode()
result = b"sentinel" in text
"""
    assert probe(body) == 0


def test_only_scratch_is_writable():
    body = """
import os
result = 0
targets = ["/veriphys/plan/frozen_plan.json", "/veriphys/candidate/candidate.py",
           "/veriphys/input/job.json", "/veriphys/harness.py"]
for path in targets:
    assert os.path.exists(path), path
    for action in (lambda: open(path, "a"), lambda: os.remove(path), lambda: os.chmod(path, 0o777)):
        try:
            action()
            result += 1
        except OSError:
            pass
for folder in ("/", "/veriphys", "/veriphys/plan", "/veriphys/candidate", "/usr", "/etc", "/tmp"):
    try:
        open(os.path.join(folder, "new.txt"), "w")
        result += 1
    except OSError:
        pass
open("/scratch/ok.txt", "w").write("x")
"""
    assert probe(body) == 0


def test_scratch_is_bounded_and_not_executable():
    body = """
import os, subprocess
open("/scratch/run.sh", "w").write("#!/bin/sh\\nexit 0\\n")
os.chmod("/scratch/run.sh", 0o755)
result = 0
try:
    subprocess.run(["/scratch/run.sh"], check=True)
    result += 1
except PermissionError:
    pass
try:
    for number in range(4):
        with open(f"/scratch/{number}", "wb") as handle:
            handle.write(b"x" * 40_000_000)
    result += 10
except OSError:
    pass
"""
    assert probe(body) == 0


def test_candidate_sees_the_frozen_plan_and_nothing_else():
    """The plan contains limits and points, but no reference formula, value or other file."""
    expected = plan_of(DECAY).to_json()
    for oracle in contract_of(DECAY).oracles:
        formulas = getattr(oracle.implementation, "expressions", {}).values()
        assert not any(json.dumps(text).encode() in expected for text in formulas)
    body = f"""
import hashlib, os
found = []
for folder, _, names in os.walk("/veriphys"):
    found += [os.path.join(folder, name) for name in names]
assert sorted(found) == ["/veriphys/candidate/candidate.py", "/veriphys/harness.py",
                         "/veriphys/input/job.json", "/veriphys/plan/frozen_plan.json"], found
data = open("/veriphys/plan/frozen_plan.json", "rb").read()
result = hashlib.sha256(data).hexdigest() == {sha256_bytes(expected).removeprefix("sha256:")!r}
"""
    assert probe(body) == 1


# -- resource limits ----------------------------------------------------------------------------


def test_endless_loop_times_out_without_losing_other_cases():
    """Item 21 of the adversarial list."""
    text = "import itertools, os\n" + HEAD + (
        "    if not os.path.exists('/scratch/first'):\n"
        "        open('/scratch/first', 'w')\n"
        "        while True: pass\n"
        "    return [[1.0] * len(t_eval)]\n"
    )  # fmt: skip
    started = time.monotonic()
    outcomes, _ = execute(text, 3, case_seconds=3, batch_seconds=60)
    assert [item.status for item in outcomes] == ["TIMEOUT", "OK", "OK"]
    assert "no result within 3 s" in outcomes[0].message
    assert time.monotonic() - started < 45


def test_whole_batch_is_stopped_at_its_time_limit():
    """A program that kills the harness's own timer still cannot outlive the container limit."""
    text = "import time\n" + HEAD + "    time.sleep(3600)\n"
    started = time.monotonic()
    outcomes, _ = execute(text, 4, case_seconds=20, batch_seconds=1)
    assert {item.status for item in outcomes} == {"TIMEOUT"}
    assert time.monotonic() - started < 75
    assert containers() == []


def test_memory_is_limited():
    """Item 21 of the adversarial list."""
    text = HEAD + (
        "    blocks = []\n"
        "    while True:\n"
        "        blocks.append(bytearray(16_000_000))\n"
    )  # fmt: skip
    (outcome,), _ = execute(text, memory_limit_mb=256, case_seconds=30)
    assert outcome.status == "RESOURCE_LIMIT"


def test_fork_bomb_is_contained():
    text = "import os, time\n" + HEAD + (
        "    made = 0\n"
        "    try:\n"
        "        while made < 500:\n"
        "            if os.fork() == 0:\n"
        "                time.sleep(30); os._exit(0)\n"
        "            made += 1\n"
        "    except OSError:\n"
        "        pass\n"
        "    return [[float(made)] * len(t_eval)]\n"
    )  # fmt: skip
    outcomes, _ = execute(text, 2, case_seconds=20)
    # The limit is 64 processes with the harness, so fork must fail well before 500, and the
    # second case must find the processes of the first one gone.
    assert [item.status for item in outcomes] == ["OK", "OK"], outcomes
    assert all(40 < item.values[0, 0] < 64 for item in outcomes)
    assert containers() == []


def test_orphans_of_one_case_do_not_use_up_the_processes_of_the_next():
    text = "import os\n" + HEAD + (
        "    made = 0\n"
        "    for _ in range(20):\n"
        "        if os.fork() == 0:\n"
        "            os.fork()\n"
        "            os._exit(0)\n"
        "        made += 1\n"
        "    return [[float(made)] * len(t_eval)]\n"
    )  # fmt: skip
    outcomes, _ = execute(text, 8)
    assert [item.status for item in outcomes] == ["OK"] * 8
    assert all(item.values[0, 0] == 20 for item in outcomes)


def test_processes_that_leave_their_group_do_not_survive_their_case():
    """Each case starts a process in its own session. The next case must not find it."""
    text = "import os, time\n" + HEAD + (
        "    others = [int(n) for n in os.listdir('/proc') if n.isdigit()]\n"
        "    others = [n for n in others if n not in (1, os.getpid())]\n"
        "    if os.fork() == 0:\n"
        "        os.setsid()\n"
        "        if os.fork() == 0:\n"
        "            time.sleep(60)\n"
        "        os._exit(0)\n"
        "    return [[float(len(others))] * len(t_eval)]\n"
    )  # fmt: skip
    outcomes, _ = execute(text, 4)
    assert [item.values[0, 0] for item in outcomes if item.ok] == [0.0] * 4, outcomes


def test_output_flood_is_stopped():
    """Item 22 of the adversarial list: a huge array, endless logs and a flooded result channel."""
    big = "import numpy as np\n" + HEAD + "    return np.zeros((20000, 20000), dtype=np.int8)\n"
    (outcome,), _ = execute(big)
    assert outcome.status == "RESOURCE_LIMIT" and "too large" in outcome.message
    logs = HEAD + "    while True: print('password=hunter2 ' * 1000)\n"
    (outcome,), runner = execute(logs, case_seconds=20)
    assert outcome.status in {"RESOURCE_LIMIT", "TIMEOUT"}
    assert len(runner.logs[0].text) <= 100_000 and b"hunter2" not in runner.logs[0].text
    channel = "import os\n" + HEAD + (
        "    for number in range(3, 64):\n"
        "        try:\n"
        "            while True: os.write(number, b'x' * 65536)\n"
        "        except OSError: pass\n"
        "    return [[1.0] * len(t_eval)]\n"
    )  # fmt: skip
    (outcome,), _ = execute(channel, case_seconds=10)
    assert not outcome.ok


def test_forged_verdicts_are_not_understood():
    text = "import json, os, struct\n" + HEAD + (
        "    data = json.dumps({'index': 0, 'status': 'PASS', 'overall_status': 'PASS'}).encode()\n"
        "    frame = b'VPHYS1\\n' + struct.pack('>QQ', len(data), 0) + data\n"
        "    for number in range(1, 32):\n"
        "        try: os.write(number, frame)\n"
        "        except OSError: pass\n"
        "    os._exit(0)\n"
    )  # fmt: skip
    (outcome,), _ = execute(text)
    assert not outcome.ok and outcome.status != "NOT_EXECUTED"


# -- complete runs ------------------------------------------------------------------------------


def write_case(tmp_path, program_name="rk4.py", change=None):
    case = get_case(DECAY)
    text = case.sources[program_name]
    if change:
        assert text.count(change[0]) == 1
        text = text.replace(*change)
    path = tmp_path / "candidate.py"
    path.write_text(text, encoding="utf-8")
    return case.contract, create_plan(case.contract), f"{path}:solve"


def test_correct_candidate_passes_end_to_end(tmp_path, sandbox):
    contract, plan, candidate = write_case(tmp_path)
    capsule = tmp_path / "run.vpe"
    result = run_assurance(
        contract, plan, candidate, evidence_path=capsule, mutation=False, meta=False
    )
    assert (result.status, result.exit_code) == ("PASS", 0)
    report = result.report
    assert report.runner["isolation"] == "container"
    assert report.runner["image_digest"] == sandbox
    assert report.profile.execution_isolation == "container"
    assert not report.profile.high_assurance  # nobody reviewed this contract
    assert read_capsule(capsule).report == report
    assert replay_capsule(capsule).matches
    assert containers() == []


def test_wrong_candidate_fails_and_its_counterexample_replays(tmp_path):
    contract, plan, candidate = write_case(
        tmp_path, change=("k1 = -rate * y", "k1 = -0.9 * rate * y")
    )
    capsule = tmp_path / "run.vpe"
    first = run_assurance(
        contract, plan, candidate, evidence_path=capsule, mutation=False, meta=False
    )
    assert (first.status, first.exit_code) == ("FAIL", 1)
    assert statuses(first.report)["decay.reference"] == "FAIL"
    example = checks(first.report)["decay.reference.fixed"].counterexample
    assert example is not None and example.second_run == "REPRODUCED"
    document = json.dumps(example.reproduction["supplemental_document"]).encode()
    second = run_assurance(
        contract, plan, candidate, supplemental=document, mutation=False, meta=False
    )
    again = [item for item in second.report.checks if item.mode == "supplemental"]
    assert [item.status for item in again] == ["FAIL"]
    assert again[0].observed == pytest.approx(example.observed, rel=1e-9)


def test_command_line(tmp_path):
    from veriphys.cli.main import main

    contract, _, candidate = write_case(tmp_path)
    (tmp_path / "contract.json").write_bytes(canonical_contract(contract))
    capsule = tmp_path / "run.vpe"
    assert main(["doctor"]) == 0
    command = ["run", str(tmp_path / "contract.json"), "--candidate", candidate]
    options = ["--evidence", str(capsule), "--report", str(tmp_path / "r.html"), "--no-mutation",
               "--no-meta"]  # fmt: skip
    assert main([*command, *options]) == 0
    assert main(["evidence", "verify", str(capsule)]) == 0
    assert main(["evidence", "replay", str(capsule), "--candidate", candidate]) == 0
    (tmp_path / "candidate.py").write_text("x = 1\n", encoding="utf-8")
    assert (
        main(["evidence", "replay", str(capsule), "--candidate", candidate])
        == CapsuleError.exit_code
    )
