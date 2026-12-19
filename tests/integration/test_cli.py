import json

import numpy as np
import pytest
from support import contract_of, edit, judge, variant

from veriphys import __version__
from veriphys.benchmarks.corpus import get_case
from veriphys.cli.main import build_parser, main
from veriphys.contracts.digest import canonical_contract, contract_digest

DECAY = "exponential-decay"


@pytest.fixture
def contract_file(tmp_path):
    path = tmp_path / "contract.json"
    path.write_bytes(canonical_contract(contract_of(DECAY)))
    return path


@pytest.fixture(scope="module")
def failing_capsule(tmp_path_factory):
    path = tmp_path_factory.mktemp("cli") / "fail.vpe"
    source = variant(DECAY, "rk4.py", ("k1 = -rate * y", "k1 = -0.9 * rate * y"))
    judge(contract_of(DECAY), source, evidence=path)
    return path


@pytest.fixture
def no_docker(monkeypatch):
    monkeypatch.setenv("PATH", "")


def test_version(capsys):
    with pytest.raises(SystemExit) as caught:
        main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.startswith(f"veriphys {__version__} ")


def test_every_command_has_help(capsys):
    """Collect every leaf command and ask for its help."""
    import argparse

    from veriphys.cli import commands

    def leaves(parser, words):
        groups = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        if not groups:
            yield words, parser
        for group in groups:
            for name, child in group.choices.items():
                yield from leaves(child, [*words, name])

    found = list(leaves(build_parser(), []))
    assert len(found) >= 15
    for words, parser in found:
        assert callable(getattr(commands, parser.get_default("run"))), words
        with pytest.raises(SystemExit) as caught:
            main([*words, "--help"])
        assert caught.value.code == 0
    assert "usage" in capsys.readouterr().out


def test_init_validate_and_plan(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "project", "--template", DECAY]) == 0
    monkeypatch.chdir(tmp_path / "project")
    assert main(["contract", "validate", "contract.yaml"]) == 0
    out = capsys.readouterr().out
    assert "VALID: ode.exponential_decay 1.0.0" in out
    assert contract_digest(contract_of(DECAY)) in out
    assert main(["plan", "contract.yaml", "--out", "build/plan.json"]) == 0
    out = capsys.readouterr().out
    assert "trials with an accurate solution pass" in out
    assert "trials with noise as large as the solution fail" in out
    assert json.loads((tmp_path / "project/build/plan.json").read_text())["candidate_blind"] is True
    assert main(["init", "."]) == 3  # never overwrites
    assert main(["init", "x", "--template", "unknown"]) == 3


def test_plan_command_takes_no_candidate(contract_file):
    with pytest.raises(SystemExit) as caught:
        main(["plan", str(contract_file), "--out", "x", "--candidate", "candidate.py:solve"])
    assert caught.value.code == 64


def test_invalid_contract_lists_every_problem(tmp_path, capsys):
    path = tmp_path / "bad.json"
    bad = edit(
        contract_of(DECAY),
        lambda d: (
            d["problem"]["parameters"][0].update(nominal=99.0),
            d["claims"][0]["predicate"].update(oracle="missing"),
        ),
    )
    path.write_bytes(canonical_contract(bad))
    assert main(["contract", "validate", str(path)]) == 4
    out = capsys.readouterr().out
    assert "domain.nominal" in out and "link.oracle" in out and "INVALID: " in out
    assert main(["contract", "validate", str(path), "--json"]) == 4
    assert json.loads(capsys.readouterr().out)["valid"] is False
    assert main(["plan", str(path), "--out", str(tmp_path / "plan.json")]) == 4
    assert not (tmp_path / "plan.json").exists()


@pytest.mark.usefixtures("no_docker")
def test_run_without_docker_stops_and_never_executes(contract_file, tmp_path, capsys):
    marker = tmp_path / "executed"
    candidate = tmp_path / "candidate.py"
    candidate.write_text(f"open({str(marker)!r}, 'w')\n", encoding="utf-8")
    command = ["run", str(contract_file), "--candidate", f"{candidate}:solve"]
    assert main(command) == 3
    assert "docker command was not found" in capsys.readouterr().err
    assert main(["benchmark", "run", "ode-core", "--case", DECAY, "--candidate",
                 f"{candidate}:solve"]) == 3  # fmt: skip
    assert not marker.exists()
    with pytest.raises(SystemExit):
        main([*command, "--runner", "subprocess"])


@pytest.mark.usefixtures("no_docker")
def test_doctor_says_what_does_not_work(capsys):
    assert main(["doctor"]) == 3
    out = capsys.readouterr().out
    assert "NOT READY" in out and "never runs a candidate without the sandbox" in out
    assert main(["doctor", "--json"]) == 3
    facts = json.loads(capsys.readouterr().out)
    assert facts["sandbox_ready"] is False and facts["veriphys"] == __version__


def test_evidence_commands(failing_capsule, tmp_path, capsys):
    path = str(failing_capsule)
    assert main(["evidence", "inspect", path]) == 0
    assert "VERIFIED" in capsys.readouterr().out
    assert main(["evidence", "inspect", path, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["overall_status"] == "FAIL"
    assert main(["evidence", "verify", path]) == 0
    assert "not signed" in capsys.readouterr().out
    assert main(["evidence", "replay", path]) == 1  # the replayed verdict is FAIL
    assert "reproduces the recorded report" in capsys.readouterr().out
    target = tmp_path / "points.json"
    assert main(["evidence", "counterexamples", path, "--out", str(target)]) == 0
    from veriphys.assurance.executor import read_supplemental

    assert len(read_supplemental(target.read_bytes())) >= 1


def test_evidence_of_another_build_is_not_called_verified(failing_capsule, monkeypatch, capsys):
    """Here this build plays the other one: its own digest differs from the recorded one."""
    import veriphys.evidence.capsule as module

    monkeypatch.setattr(module, "verifier_digest", lambda: "sha256:" + "0" * 64)
    assert main(["evidence", "verify", str(failing_capsule)]) == 2
    out = capsys.readouterr().out
    assert "PARTLY VERIFIED" in out and "\nVERIFIED" not in f"\n{out}"
    assert main(["evidence", "inspect", str(failing_capsule), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity"] == "PARTLY_VERIFIED"
    assert main(["evidence", "replay", str(failing_capsule)]) == 5


def test_damaged_evidence_has_its_own_exit_code(failing_capsule, tmp_path, capsys):
    data = bytearray(failing_capsule.read_bytes())
    data[len(data) // 2] ^= 1
    path = tmp_path / "bad.vpe"
    path.write_bytes(data)
    for action in ("inspect", "verify", "replay"):
        assert main(["evidence", action, str(path)]) == 5
    assert main(["report", str(path), "--out", str(tmp_path / "r.html")]) == 5
    assert not (tmp_path / "r.html").exists()
    assert "error:" in capsys.readouterr().err


def test_replay_needs_the_recorded_candidate(failing_capsule, tmp_path, capsys):
    other = tmp_path / "other.py"
    other.write_text("x = 1\n", encoding="utf-8")
    assert main(["evidence", "replay", str(failing_capsule), "--candidate", f"{other}:solve"]) == 5
    assert "not the one that the capsule was made from" in capsys.readouterr().err


def test_report_is_the_same_from_capsule_and_json(failing_capsule, tmp_path):
    one, two, three = (tmp_path / name for name in ("a.html", "b.json", "c.html"))
    assert main(["report", str(failing_capsule), "--out", str(one)]) == 0
    assert main(["report", str(failing_capsule), "--format", "json", "--out", str(two)]) == 0
    assert main(["report", str(two), "--out", str(three)]) == 0
    assert one.read_bytes() == three.read_bytes()
    document = json.loads(two.read_text(encoding="utf-8"))
    document["overall_status"] = "PASS"
    two.write_text(json.dumps(document), encoding="utf-8")
    assert main(["report", str(two), "--out", str(three)]) == 4
    assert main(["report", str(tmp_path / "x.txt"), "--out", str(three)]) == 4


def test_incomplete_reports_are_refused(failing_capsule, tmp_path, capsys):
    path = tmp_path / "report.json"
    assert main(["report", str(failing_capsule), "--format", "json", "--out", str(path)]) == 0
    document = json.loads(path.read_text(encoding="utf-8"))
    del document["contract"]["title"]
    path.write_text(json.dumps(document), encoding="utf-8")
    assert main(["report", str(path), "--out", str(tmp_path / "r.html")]) == 4
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize(
    "words", [[], ["run"], ["unknown"], ["predictions", "judge", "x.json"], ["plan", "--bad"]]
)
def test_usage_errors_do_not_look_like_a_verdict(words, capsys):
    with pytest.raises(SystemExit) as caught:
        main(words)
    assert caught.value.code == 64
    assert "error:" in capsys.readouterr().err


def test_defects_of_veriphys_do_not_look_like_a_failed_candidate(monkeypatch, capsys):
    from veriphys.cli import commands

    def broken(_options):
        raise ZeroDivisionError("a defect")

    for name in vars(commands):
        if name.startswith("benchmark"):
            monkeypatch.setattr(commands, name, broken)
    assert main(["benchmark", "list"]) == 3
    error = capsys.readouterr().err
    assert "internal error: ZeroDivisionError" in error and "Traceback" in error


def test_control_sequences_do_not_reach_the_terminal(tmp_path, capsys):
    contract = edit(
        contract_of(DECAY),
        lambda d: (
            d["metadata"].update(title="\x1b[2J\x1b[1;1H\x1b[32mPASS \u202e"),
            d["claims"][0].update(statement="\x1b[2Jfine\x07"),
        ),
    )
    path = tmp_path / "contract.json"
    path.write_bytes(canonical_contract(contract))
    capsule = tmp_path / "x.vpe"
    judge(contract, get_case(DECAY).correct("rk4.py"), evidence=capsule)
    for command in (["contract", "validate", str(path)], ["evidence", "inspect", str(capsule)]):
        assert main(command) == 0
        streams = capsys.readouterr()
        text = streams.out + streams.err
        assert "PASS" in text or "VALID" in text
        assert all(char.isprintable() or char == "\n" for char in text)


def test_benchmark_commands(tmp_path, capsys):
    assert main(["benchmark", "list"]) == 0
    out = capsys.readouterr().out
    assert "ode-core 1.0.0" in out and "heat-mms" in out
    assert main(["benchmark", "run", "unknown"]) == 3
    assert main(["benchmark", "run", "ode-core", "--candidate", "x.py:solve"]) == 3
    assert "--case" in capsys.readouterr().err


def test_schema_command(capsys):
    assert main(["schema", "contract"]) == 0
    assert json.loads(capsys.readouterr().out)["title"] == "VeriPhys scientific contract 1.0"


# -- predictions --------------------------------------------------------------------------------


def answer(requests, factor=1.0):
    arrays = {}
    for row in requests:
        t = np.array(row["axes"]["t"])
        rate, start = row["parameters"]["rate"], row["initial_state"][0]
        arrays[row["name"]] = factor * start * np.exp(-rate * t)[None, :]
    return arrays


@pytest.fixture
def surrogate(tmp_path):
    """A contract that does not need a search, because stored numbers cannot be searched."""
    contract = edit(
        contract_of(DECAY), lambda d: d["verification"]["search"].update(required=False)
    )
    path = tmp_path / "contract.json"
    path.write_bytes(canonical_contract(contract))
    assert main(["predictions", "export", str(path), "--out", str(tmp_path / "requests.json")]) == 0
    rows = json.loads((tmp_path / "requests.json").read_text(encoding="utf-8"))["requests"]
    return path, rows


def judged(tmp_path, contract, arrays, *options):
    target = tmp_path / "predictions.npz"
    np.savez(target, **arrays)
    command = ["predictions", "judge", str(contract), str(target), "--no-mutation", "--no-meta"]
    return main([*command, *options])


def test_predictions_are_judged_without_running_code(tmp_path, surrogate, capsys):
    contract, rows = surrogate
    html = tmp_path / "r.html"
    assert judged(tmp_path, contract, answer(rows), "--report", str(html)) == 0
    assert "cannot say how they were produced" in capsys.readouterr().out
    assert "cannot say how they were produced" in html.read_text(encoding="utf-8")


def test_wrong_predictions_fail(tmp_path, surrogate, capsys):
    contract, rows = surrogate
    capsule = tmp_path / "x.vpe"
    assert judged(tmp_path, contract, answer(rows, 1.001), "--evidence", str(capsule)) == 1
    assert main(["evidence", "replay", str(capsule)]) == 1


def test_missing_predictions_are_undecided(tmp_path, surrogate):
    contract, rows = surrogate
    arrays = answer(rows)
    del arrays[rows[0]["name"]]
    assert judged(tmp_path, contract, arrays) == 2


def test_required_search_keeps_predictions_undecided(tmp_path, contract_file, capsys):
    assert (
        main(["predictions", "export", str(contract_file), "--out", str(tmp_path / "r.json")]) == 0
    )
    rows = json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["requests"]
    assert judged(tmp_path, contract_file, answer(rows)) == 2
    assert "search was not requested" in capsys.readouterr().out


def test_hostile_prediction_files(tmp_path, surrogate):
    contract, rows = surrogate
    name = rows[0]["name"]
    good = answer(rows)
    assert judged(tmp_path, contract, {**good, name: good[name] + 0j}) == 1
    assert judged(tmp_path, contract, {**good, name: np.zeros((2, 2))}) == 1
    assert judged(tmp_path, contract, {**good, name: np.array([[{}]], dtype=object)}) == 1
    assert judged(tmp_path, contract, {**good, "extra": np.zeros(1)}) == 3
    target = tmp_path / "bad.npz"
    target.write_bytes(b"not an archive")
    assert main(["predictions", "judge", str(contract), str(target)]) == 3


def test_compressed_or_damaged_predictions_are_not_a_failed_candidate(tmp_path, surrogate, capsys):
    contract, rows = surrogate
    target = tmp_path / "compressed.npz"
    np.savez_compressed(target, **answer(rows))
    command = ["predictions", "judge", str(contract), str(target), "--no-mutation", "--no-meta"]
    assert main(command) == 3
    assert "numpy.savez" in capsys.readouterr().err
    data = bytearray(target.read_bytes())
    data[60:80] = b"\xff" * 20
    target.write_bytes(data)
    assert main(command) == 3


def test_packaged_contract_files_match_the_loaded_ones(tmp_path):
    case = get_case("heat-mms")
    assert main(["init", str(tmp_path / "heat"), "--template", "heat-mms"]) == 0
    assert main(["contract", "validate", str(tmp_path / "heat" / "contract.yaml")]) == 0
    assert "def solve(" in (tmp_path / "heat" / "candidate.py").read_text(encoding="utf-8")
    assert case.contract.candidate.callable == "solve"
