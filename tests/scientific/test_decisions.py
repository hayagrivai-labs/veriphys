"""The rules that turn numbers into verdicts."""

import itertools
import math

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from support import contract_of, plan_of

from veriphys.contracts.models import Tolerance
from veriphys.oracles.registry import build_oracles
from veriphys.problems import build_problem
from veriphys.reporting.models import combine
from veriphys.validators.base import CheckContext
from veriphys.validators.decision import compare, decide, norm
from veriphys.validators.registry import all_validators, validator_for

STATUSES = ("PASS", "FAIL", "INCONCLUSIVE", "ERROR", "NOT_RUN")


def test_limit_is_inclusive_and_anything_invalid_is_undecided():
    assert decide(1.0, 1.0) == "PASS"
    assert decide(math.nextafter(1.0, 2.0), 1.0) == "FAIL"
    for error, allowed in [(math.nan, 1), (1, math.nan), (math.inf, 1), (1, math.inf), (-1, 1),
                           (0, -1)]:  # fmt: skip
        assert decide(error, allowed) == "INCONCLUSIVE"


@given(st.floats(0, 1e6), st.floats(0, 1e6), st.floats(0, 10))
def test_a_larger_error_never_improves_a_verdict(error, allowed, extra):
    if decide(error, allowed) == "FAIL":
        assert decide(error + extra, allowed) == "FAIL"


def test_components_with_different_units_are_never_mixed():
    """A large component must not hide an error in a small one."""
    tolerance = Tolerance(absolute=0.0, relative=1e-3, norm="max", rationale="test")
    reference = [np.array([1e6, 1e6]), np.array([1e-3, 1e-3])]
    error = [np.array([1.0, 0.0]), np.array([1e-5, 0.0])]
    result = compare(error, reference, ["x", "v"], ["m", "m/s"], tolerance, "error")
    assert result.status == "FAIL"
    assert "v" in result.summary
    assert result.observed == pytest.approx(1e-5) and result.allowed == pytest.approx(1e-6)


def test_norms():
    values = np.array([3.0, -4.0])
    assert norm(values, "max") == 4.0
    assert norm(values, "rms") == pytest.approx(math.sqrt(12.5))
    assert math.isnan(norm(np.array([]), "max"))


def test_combination_rules():
    """PASS needs every required PASS. A valid FAIL always counts. Optional rows never upgrade."""
    for rows in itertools.product(STATUSES, repeat=3):
        result = combine((status, True) for status in rows)
        assert (result == "PASS") == (set(rows) == {"PASS"})
        assert (result == "FAIL") == ("FAIL" in rows)
        if "FAIL" not in rows and set(rows) != {"PASS"}:
            assert result == ("ERROR" if "ERROR" in rows else "INCONCLUSIVE")
    assert combine([]) != "PASS"
    assert combine([("PASS", True), ("FAIL", False)]) == "FAIL"
    assert combine([("PASS", True), ("INCONCLUSIVE", False)]) == "PASS"
    assert combine([("PASS", False)]) == "INCONCLUSIVE"


def context(case, claim_id):
    contract, plan = contract_of(case), plan_of(case)
    claim = next(item for item in contract.claims if item.id == claim_id)
    check = next(item for item in plan.checks if item.claim_id == claim_id and item.mode == "fixed")
    problem = build_problem(contract)
    oracles = build_oracles(contract, problem)
    oracle = oracles[claim.predicate.oracle]
    return CheckContext(problem, claim, check.tolerance, oracle), validator_for(
        claim.predicate.kind, problem.domain
    )


def test_every_validator_describes_itself():
    for item in all_validators():
        assert item.id and item.version and item.summary
    identities = [(item.id, item.version) for item in all_validators()]
    assert len(set(identities)) == len(identities)


def order_of(errors, levels=(0.5, 0.25, 0.125, 0.0625)):
    """Feed outputs whose errors are known exactly."""
    ctx, validator = context("exponential-decay", "decay.order")
    plan = validator.requests(ctx, ctx.problem.nominal())
    arrays = [ctx.reference(item) + error for item, error in zip(plan, errors, strict=True)]
    return validator.evaluate(ctx, plan, arrays)


def test_observed_order_is_measured_from_errors():
    result = order_of([1e-3 * h**4 for h in (1, 0.5, 0.25, 0.125)])
    assert result.status == "PASS" and "4.0" in result.summary
    assert order_of([1e-3 * h for h in (1, 0.5, 0.25, 0.125)]).status == "FAIL"


def test_errors_at_rounding_level_give_no_order():
    result = order_of([0.0, 0.0, 0.0, 0.0])
    assert result.status == "INCONCLUSIVE"
    assert "rounding" in result.summary


def test_zero_motion_cannot_support_a_claim():
    """The starter let a zero initial state pass any sign error."""
    ctx, validator = context("damped-oscillator", "oscillator.reference")
    nominal = ctx.problem.nominal()
    still = type(nominal)(nominal.parameters, {"x": 0.0, "v": 0.0})
    plan = validator.requests(ctx, still)
    result = validator.evaluate(ctx, plan, [np.zeros(plan[0].shape)])
    assert result.status == "PASS" and not result.informative
