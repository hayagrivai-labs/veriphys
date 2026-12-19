"""The verifier is tested by breaking it."""

import pytest
from support import contract_of, plan_of

from veriphys.meta.suite import run_meta_suite
from veriphys.mutation.engine import run_model_mutants
from veriphys.mutation.operators import OPERATORS, generate_mutants
from veriphys.problems import build_problem
from veriphys.reporting.build import meta_summary
from veriphys.validators.registry import all_validators


@pytest.fixture(scope="module")
def summary():
    return run_meta_suite()


def test_every_seeded_defect_is_detected(summary):
    missed = [
        item.id for item in summary.records if item.expected == "DETECTED" and not item.detected
    ]
    assert missed == []
    assert summary.detected == summary.total == 97


def test_blind_spots_are_listed_and_not_counted(summary):
    blind = [item for item in summary.records if item.expected == "NOT_DETECTED"]
    assert len(blind) == len(summary.known_blind_spots) == 2
    assert not any(item.detected for item in blind)
    assert summary.total == len(summary.records) - len(blind)


def test_all_four_levels_are_covered(summary):
    assert {item.level for item in summary.records} == {"M1", "M2", "M3", "M4"}
    assert len({item.id for item in summary.records}) == len(summary.records)


def test_inequality_inversion_and_weakened_limits_are_seeded_for_every_kind(summary):
    """Items 14 and 15 of the adversarial list."""
    names = " ".join(item.id for item in summary.records)
    texts = " ".join(item.defect.lower() for item in summary.records)
    for validator in all_validators():
        assert f"M1.{validator.id}." in names, validator.id
    assert "invert" in texts or "reversed" in texts
    assert "1e9" in texts or "billion" in texts or "1000000000" in texts


def test_a_skipped_suite_never_looks_complete():
    summary = meta_summary([], "not requested")
    assert summary.status == "NOT_RUN" and summary.total == 0 and summary.reason == "not requested"


def test_model_mutants_are_the_same_in_one_or_two_processes():
    contract, plan = contract_of("exponential-decay"), plan_of("exponential-decay")
    one, two = run_model_mutants(contract, plan), run_model_mutants(contract, plan, jobs=2)
    assert one == two
    assert one.generated == len(one.mutants) > 5
    assert one.denominator == one.counts.get("KILLED", 0) + one.counts.get("SURVIVED", 0)
    assert one.score == one.killed / one.denominator == 1.0


def test_every_operator_applies_somewhere():
    used = set()
    for case in ("damped-oscillator", "heat-mms"):
        used |= {item.operator for item in generate_mutants(build_problem(contract_of(case)))}
    assert {operator.id for operator in OPERATORS} == used
