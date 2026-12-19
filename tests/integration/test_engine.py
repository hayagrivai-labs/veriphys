import json

import pytest
from support import (
    checks,
    contract_of,
    edit,
    judge,
    plan_of,
    program,
    statuses,
    test_runner,
    variant,
)

from veriphys.assurance.engine import EXIT_CODES, assure, run_assurance
from veriphys.benchmarks.corpus import get_case
from veriphys.errors import ContractError, PlanIntegrityError, RunnerError
from veriphys.evidence.capsule import read_capsule
from veriphys.evidence.replay import replay_capsule
from veriphys.planning.planner import create_plan
from veriphys.planning.qualification import qualify, require_qualified
from veriphys.reporting.models import CandidateIdentity, check_consistency, report_from_json
from veriphys.runners.base import RunnerBackend, RunnerDescription

DECAY = "exponential-decay"


def supplemental(*checks_):
    return json.dumps(
        {"schema": "veriphys.supplemental", "schema_version": "1.0", "checks": list(checks_)}
    ).encode()


@pytest.fixture(scope="module")
def passing(tmp_path_factory):
    path = tmp_path_factory.mktemp("run") / "pass.vpe"
    source = get_case(DECAY).correct("rk4.py")
    return judge(contract_of(DECAY), source, evidence=path, search=True), path


@pytest.fixture(scope="module")
def failing():
    source = variant(DECAY, "rk4.py", ("k1 = -rate * y", "k1 = -0.9 * rate * y"))
    return judge(contract_of(DECAY), source), source


def test_correct_program_passes_every_required_obligation(passing):
    result, _ = passing
    report = result.report
    assert result.status == "PASS" and result.exit_code == 0
    assert set(statuses(report).values()) <= {"PASS"}
    searches = [item for item in report.checks if item.mode == "search"]
    assert searches and all(item.status == "PASS" for item in searches)
    assert all("not a proof" in item.summary for item in searches)


def test_report_identifies_everything_it_rests_on(passing):
    result, path = passing
    report = result.report
    for value in (report.plan_digest, report.candidate.digest, report.verifier_digest,
                  report.contract.digest):  # fmt: skip
        assert value.startswith("sha256:") and len(value) == 71
    claims = {item.id: item for item in contract_of(DECAY).claims}
    for check in report.checks:
        assert check.validator_id and check.validator_version
        assert check.claim_id in claims or check.claim_id == "candidate.interface"
        if (
            check.claim_id in claims
            and claims[check.claim_id].predicate.kind == "reference_agreement"
        ):
            assert check.oracle_ids == ("closed_form",)
            assert check.tolerance is not None and check.tolerance.rationale
            assert check.unit == "mol/m^3"
            assert check.request_digests and check.execution_ids
    assert "No experimental data was used" in " ".join(report.limitations)
    assert report.profile.physical_model_validation == "NOT_PERFORMED"
    assert report.profile.high_assurance is False
    assert (
        "the contract has no recorded subject-matter review"
        in report.profile.high_assurance_blockers
    )
    assert read_capsule(path).report == report


def test_report_survives_serialisation(passing):
    report = passing[0].report
    again = report_from_json(report.to_json())
    check_consistency(again)
    assert again.to_json() == report.to_json()


def test_replay_reproduces_the_verdict(passing):
    result = replay_capsule(passing[1])
    assert result.matches and result.differences == ()


def test_without_search_the_verdict_is_inconclusive():
    """A required check that did not run must not turn into a PASS."""
    result = judge(contract_of(DECAY), get_case(DECAY).correct("closed_form.py"), search=False)
    assert result.status == "INCONCLUSIVE" and result.exit_code == 2
    skipped = [item for item in result.report.checks if item.status == "NOT_RUN"]
    assert skipped and all(item.reason == "search was not requested" for item in skipped)


def test_counterexample_is_minimised_and_replayable(failing):
    result, source = failing
    example = checks(result.report)["decay.reference.fixed"].counterexample
    assert example is not None
    assert example.minimality == "heuristic"
    assert example.ratio > 1 and example.second_run == "REPRODUCED"
    document = json.dumps(example.reproduction["supplemental_document"]).encode()
    again = judge(contract_of(DECAY), source, supplemental=document)
    record = next(item for item in again.report.checks if item.mode == "supplemental")
    assert record.status == "FAIL"
    assert record.observed == pytest.approx(example.observed, rel=1e-12)


def test_supplemental_checks_can_add_a_failure_but_not_remove_one(failing):
    """Item 24 of the adversarial list, first half: good points do not rescue a failed check."""
    _, source = failing
    document = supplemental(
        {
            "id": "kind_point",
            "obligation_id": "decay.initial",
            "rationale": "passes",
            "points": [{}],
        }
    )
    result = judge(contract_of(DECAY), source, supplemental=document)
    record = next(item for item in result.report.checks if item.mode == "supplemental")
    assert record.status == "PASS" and result.status == "FAIL"


GOOD = {"id": "extra", "obligation_id": "decay.reference", "rationale": "x", "points": [{}]}


@pytest.mark.parametrize(
    "change",
    [
        {"obligation_id": "decay.unknown"},
        {"delete": ["decay.reference"]},
        {"tolerance": {"absolute": 1e9}},
        {"required": False},
        {"status": "PASS"},
        {"replaces": "decay.reference.fixed"},
        {"points": []},
        {"points": [{"parameters": {"rate": -1.0}}]},
        {"points": [{"parameters": {"rate": 1e6}}]},
        {"points": [{"parameters": {"speed": 1.0}}]},
    ],
)
def test_supplemental_checks_cannot_weaken_a_plan(change):
    """Item 24 of the adversarial list, second half: there is no way to express a deletion."""
    source = get_case(DECAY).correct("closed_form.py")
    with pytest.raises((PlanIntegrityError, ContractError)):
        judge(contract_of(DECAY), source, supplemental=supplemental({**GOOD, **change}))


def test_supplemental_checks_do_not_change_the_plan(passing):
    source = get_case(DECAY).correct("closed_form.py")
    result = judge(contract_of(DECAY), source, supplemental=supplemental(GOOD))
    assert result.report.plan_digest == passing[0].report.plan_digest


def test_wrong_reference_formula_is_blamed_on_the_contract():
    """Item 13 of the adversarial list: the oracle contradicts the declared equation."""
    contract = edit(
        contract_of(DECAY),
        lambda d: d["oracles"][0]["implementation"]["expressions"].update(y="y0*exp(-0.99*k*t)"),
    )
    plan = create_plan(contract)
    rows = {item.check_id: item.status for item in qualify(contract, plan)}
    assert rows["oracle.closed_form.symbolic_residual"] == "FAIL"
    assert rows["decay.reference.fixed"] == "FAIL" and rows["decay.numerical.fixed"] == "PASS"
    with pytest.raises(ContractError, match="contradicts itself"):
        require_qualified(contract, plan)
    with pytest.raises(ContractError, match="contradicts itself"):
        judge(contract, get_case(DECAY).correct("closed_form.py"))


def test_impossible_tolerance_is_blamed_on_the_contract():
    contract = edit(
        contract_of(DECAY),
        lambda d: d["verification"]["tolerances"]["decay.numerical"].update(
            absolute=1e-300, relative=1e-300
        ),
    )
    with pytest.raises(ContractError, match=r"decay\.numerical\.fixed is FAIL"):
        require_qualified(contract, create_plan(contract))


def test_false_conservation_law_is_blamed_on_the_contract():
    def change(document):
        claim = next(item for item in document["claims"] if item["id"] == "decay.monotone")
        claim["predicate"]["relation"] = "nondecreasing"

    contract = edit(contract_of(DECAY), change)
    with pytest.raises(ContractError, match=r"decay\.monotone\.fixed is FAIL"):
        require_qualified(contract, create_plan(contract))


class Broken(RunnerBackend):
    def describe(self):
        return RunnerDescription("broken", "container")

    def execute(self, items):
        raise RunnerError("the engine went away")


def test_infrastructure_errors_are_not_scientific_failures():
    contract = contract_of(DECAY)
    result = assure(
        contract, plan_of(DECAY), Broken(), CandidateIdentity(label="x", digest="sha256:0"),
        mutation=False, meta=False,
    )  # fmt: skip
    assert result.status == "ERROR" and result.exit_code == 3
    assert "FAIL" not in statuses(result.report).values()
    assert result.report.execution["runner_error"] == "RunnerError: the engine went away"


def test_an_oracle_that_fails_at_one_point_does_not_discard_the_report(monkeypatch):
    """The candidate has already run, so the failure is recorded and nothing is lost."""
    from veriphys.oracles.registry import OracleEvaluator

    compute, nominal = OracleEvaluator._compute, contract_of(DECAY).problem.parameters[0].nominal

    def failing_away_from_nominal(self, request):
        if self.oracle.id == "dop853" and request.parameters["rate"] != nominal:
            raise ZeroDivisionError("no value here")
        return compute(self, request)

    contract, plan = contract_of(DECAY), plan_of(DECAY)
    source = get_case(DECAY).correct("rk4.py")
    rows = require_qualified(contract, plan)
    monkeypatch.setattr("veriphys.assurance.engine.require_qualified", lambda *_: rows)
    monkeypatch.setattr(OracleEvaluator, "_compute", failing_away_from_nominal)
    result = assure(
        contract, plan, test_runner(source, contract),
        CandidateIdentity(label="x", digest=source.digest), mutation=False, meta=False,
    )  # fmt: skip
    record = checks(result.report)["decay.numerical.fixed"]
    assert record.status == "ERROR" and "no value here" in (record.reason or "")
    assert checks(result.report)["decay.reference.fixed"].status == "PASS"
    assert result.status == "ERROR" and result.exit_code == 3


def test_unreproducible_violation_is_undecided():
    """The first process is wrong and later ones are right, so there is no stable evidence."""
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as folder:
        marker = (Path(folder) / "seen").as_posix()
        text = get_case(DECAY).sources["closed_form.py"] + (
            "\n\nimport os\n_correct = solve\n"
            f"_first = not os.path.exists({marker!r})\n"
            f"open({marker!r}, 'w').close()\n\n\n"
            "def solve(**inputs):\n"
            "    return _correct(**inputs) * (1.5 if _first else 1.0)\n"
        )
        result = judge(contract_of(DECAY), program(text))
    record = checks(result.report)["decay.reference.fixed"]
    assert record.status == "INCONCLUSIVE"
    assert "second run did not reproduce it" in (record.reason or "")
    assert record.counterexample is not None
    assert record.counterexample.second_run == "NOT_REPRODUCED"
    assert result.status != "PASS"


def test_only_docker_may_run_user_candidates(tmp_path):
    path = tmp_path / "candidate.py"
    path.write_text("x = 1\n", encoding="utf-8")
    for runner in ("subprocess", "local", "trusted", ""):
        with pytest.raises(RunnerError, match="docker"):
            run_assurance(contract_of(DECAY), plan_of(DECAY), f"{path}:solve", runner=runner)


def test_exit_codes_are_the_documented_ones():
    assert EXIT_CODES == {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2, "NOT_RUN": 2, "ERROR": 3}
