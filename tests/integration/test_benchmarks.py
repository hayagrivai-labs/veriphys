import json

import pytest
from support import contract_of

from veriphys.benchmarks.corpus import (
    MANIFEST,
    ROOT,
    build_manifest,
    get_case,
    load_corpus,
    trusted_digests,
)
from veriphys.benchmarks.runner import ProgramResult, evaluate_program, metrics, run_suite
from veriphys.errors import VeriPhysError

TRUSTED = "trusted"

# Counts recorded by the first evaluation after preregistration. See docs/benchmarks/results.md.
RESULTS = {
    "ode-core": (9, 48, {"KILLED": 44, "SURVIVED": 1, "EQUIVALENT_CANDIDATE": 3}),
    "pde-mms-1d": (3, 18, {"KILLED": 16, "SURVIVED": 1, "EQUIVALENT_CANDIDATE": 1}),
}


def test_manifest_is_current():
    assert json.loads((ROOT / MANIFEST).read_text(encoding="utf-8")) == build_manifest()


def test_no_review_is_claimed():
    for suite in load_corpus().values():
        for case in suite.cases:
            states = case.review.model_dump(mode="json")
            assert "REVIEWED" not in states.values() and case.review.reviewers == ()
            assert case.contract.metadata.review.status == "NOT_REVIEWED"


def test_every_mutant_changes_its_program_and_documents_its_expectation():
    for suite in load_corpus().values():
        for case in suite.cases:
            correct = {case.correct(name).digest for name in case.document.correct}
            digests = [case.mutant(item).digest for item in case.mutants]
            assert len(set(digests)) == len(digests) and correct.isdisjoint(digests)
            obligations = {claim.id for claim in case.contract.claims}
            for item in case.mutants:
                for name in item.detected_by:
                    assert name in obligations or name.startswith("candidate.interface.")
                assert (item.expected == "KILLED") == bool(item.detected_by)
                assert item.expected == "KILLED" or item.reason


def test_trusted_digests_cover_exactly_the_corpus():
    expected = set()
    for suite in load_corpus().values():
        for case in suite.cases:
            expected |= {case.correct(name).digest for name in case.document.correct}
            expected |= {case.mutant(item).digest for item in case.mutants}
    assert trusted_digests() == expected


def row(outcome, role="mutant", kinds=("reference_agreement",), expected="KILLED"):
    return ProgramResult(
        id=outcome.lower(), role=role, defect_class="c", description="d",
        candidate_digest="sha256:0", expected=expected, outcome=outcome,
        as_expected=outcome == expected, detected_by=("o",) if outcome == "KILLED" else (),
        detected_by_kinds=kinds if outcome == "KILLED" else (), stage="fixed", evidence="e",
        largest_error_to_limit=None, seconds=1.0,
    )  # fmt: skip


def test_metrics_keep_every_outcome_visible():
    names = ["KILLED", "SURVIVED", "EQUIVALENT_CANDIDATE", "INVALID", "TIMEOUT", "ERROR",
             "INCONCLUSIVE"]  # fmt: skip
    facts = metrics([row("PASS", "correct", expected="PASS"), *map(row, names)])
    assert facts["mutant_outcomes"] == dict.fromkeys(sorted(names), 1)
    assert (facts["mutants_killed"], facts["mutants_judged"]) == (1, 2)
    assert facts["mutants_excluded"] == 5 and facts["mutants"] == 7
    assert facts["ablation"]["detected_only_by_kind"] == {"reference_agreement": 1}
    assert len(facts["unexpected"]) == 6


def test_one_case_from_start_to_end():
    result = run_suite("ode-core", case="exponential-decay", jobs=4)
    assert result.all_as_expected and result.metrics["unexpected"] == []
    assert result.metrics["correct_programs"] == 3 and result.metrics["mutants"] == 11
    assert "NOT SANDBOXED" in result.runner_note
    assert result.cases[0].review["derivation"] == "NOT_REVIEWED"


@pytest.mark.slow
@pytest.mark.parametrize("suite", RESULTS)
def test_whole_suite_matches_the_preregistered_outcomes(suite):
    correct, mutants, outcomes = RESULTS[suite]
    result = run_suite(suite, jobs=4)
    facts = result.metrics
    assert facts["unexpected"] == []
    assert (facts["correct_programs"], facts["mutants"]) == (correct, mutants)
    assert facts["correct_programs_rejected"] == facts["correct_programs_undecided"] == 0
    assert facts["mutant_outcomes"] == outcomes


def test_templates_and_contracts_are_the_same_documents():
    for name in ("exponential-decay", "heat-mms"):
        assert get_case(name).contract == contract_of(name)


def test_programs_are_judged_alike_in_this_process():
    """Worker processes are invisible to coverage, so a few programs run here."""
    case = get_case("exponential-decay")
    good = evaluate_program(case.document.id, "correct", next(iter(case.document.correct)), TRUSTED)
    assert (good.outcome, good.as_expected, good.stage) == ("PASS", True, "search")
    assert 0 < good.largest_error_to_limit < 1
    killed = next(item for item in case.mutants if item.expected == "KILLED")
    bad = evaluate_program(case.document.id, "mutant", killed.id, TRUSTED)
    assert bad.outcome == "KILLED" and bad.as_expected and bad.largest_error_to_limit is None
    assert set(killed.detected_by) <= set(bad.detected_by)


def test_unknown_suites_and_cases_are_refused():
    with pytest.raises(VeriPhysError, match="unknown suite"):
        run_suite("nothing")
    with pytest.raises(VeriPhysError, match="has no case"):
        run_suite("ode-core", case="heat-mms")
