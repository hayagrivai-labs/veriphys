import itertools
import json

import pytest
from support import EXAMPLES, contract_of, edit, plan_of

from veriphys.contracts.parser import read_contract
from veriphys.errors import ContractError, PlanError, PlanIntegrityError
from veriphys.planning.models import plan_from_json
from veriphys.planning.planner import create_plan, verify_plan
from veriphys.problems import build_problem, is_inside, require_inside
from veriphys.problems.points import CasePoint
from veriphys.sdk import load_plan
from veriphys.search.sampling import quasi_random_points, unit_values, varying

NAMES = ["exponential-decay", "harmonic-oscillator", "damped-oscillator", "heat-mms"]


@pytest.mark.parametrize("name", NAMES)
def test_plans_are_deterministic_and_round_trip(name):
    contract = contract_of(name)
    plan = create_plan(contract)
    again = create_plan(contract)
    assert again.plan_digest == plan.plan_digest
    # The creation time is metadata. Everything else must be equal byte by byte.
    assert again.model_copy(update={"created_at": plan.created_at}).to_json() == plan.to_json()
    assert plan_from_json(plan.to_json()) == plan
    verify_plan(plan, contract)


@pytest.mark.parametrize("name", NAMES)
def test_every_required_claim_has_a_required_check(name):
    contract, plan = contract_of(name), plan_of(name)
    for claim in contract.claims:
        mine = [item for item in plan.obligations if item.claim_id == claim.id]
        assert mine, claim.id
        assert any(item.required for item in mine) == claim.required
        for item in mine:
            assert any(check.obligation_id == item.id for check in plan.checks)


@pytest.mark.parametrize("name", NAMES)
def test_every_planned_point_is_inside_the_domain(name):
    contract, plan = contract_of(name), plan_of(name)
    problem = build_problem(contract)
    points = [item.to_point() for check in plan.checks for item in check.points]
    assert points
    assert all(is_inside(point, problem.axes) for point in points)


def test_points_cover_nominal_explicit_boundary_and_random_inputs():
    plan = plan_of("damped-oscillator")
    fixed = next(item for item in plan.checks if item.id == "oscillator.reference.fixed")
    assert len(fixed.points) >= 20
    masses = {item.parameters["mass"] for item in fixed.points}
    assert len(masses) > 5  # a defect that only shows for mass != 1 cannot hide


def test_edited_plan_is_refused(tmp_path):
    """Item 15 of the adversarial list: a tolerance weakened by a factor of 1e9."""
    contract, plan = contract_of("exponential-decay"), plan_of("exponential-decay")
    document = json.loads(plan.to_json())
    check = next(item for item in document["checks"] if item["tolerance"])
    check["tolerance"]["absolute"] *= 1e9
    forged = plan_from_json(json.dumps(document).encode())
    with pytest.raises(PlanIntegrityError, match="digest"):
        verify_plan(forged, contract)
    target = tmp_path / "plan.json"
    target.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(PlanIntegrityError, match="digest"):
        load_plan(target)
    document["plan_digest"] = forged.content_digest()
    consistent = plan_from_json(json.dumps(document).encode())
    with pytest.raises(PlanIntegrityError, match="differs from the one this contract compiles to"):
        verify_plan(consistent, contract)


def test_contract_changed_after_freezing():
    """Item 16 of the adversarial list."""
    plan = plan_of("exponential-decay")
    changed = edit(
        contract_of("exponential-decay"),
        lambda d: d["verification"]["tolerances"]["decay.reference"].update(absolute=10.0),
    )
    with pytest.raises(PlanIntegrityError, match="contract"):
        verify_plan(plan, changed)


def test_plans_of_another_build_are_refused():
    contract, plan = contract_of("exponential-decay"), plan_of("exponential-decay")
    document = json.loads(plan.to_json())
    document["planner"]["source_digest"] = "sha256:" + "0" * 64
    document["plan_digest"] = plan_from_json(json.dumps(document).encode()).content_digest()
    with pytest.raises(PlanIntegrityError, match="different build"):
        verify_plan(plan_from_json(json.dumps(document).encode()), contract)


@pytest.mark.parametrize("data", [b"", b"{}", b"[]", b"\xff", b'{"schema": "other"}'])
def test_unreadable_plans(data):
    with pytest.raises(PlanError):
        plan_from_json(data)


def test_invalid_contracts_cannot_be_planned():
    contract = edit(
        contract_of("exponential-decay"),
        lambda d: d["problem"]["parameters"][0].update(nominal=99.0),
    )
    with pytest.raises(ContractError):
        create_plan(contract)


def test_points_outside_the_domain_raise():
    problem = build_problem(contract_of("damped-oscillator"))
    point = problem.nominal()
    bad = CasePoint({**point.parameters, "damping": -0.1}, point.initial)
    with pytest.raises(ContractError, match="damping"):
        require_inside(bad, problem.axes)
    assert not is_inside(CasePoint({**point.parameters, "mass": float("nan")}, point.initial),
                         problem.axes)  # fmt: skip


def test_sampling_is_seeded_and_fills_the_unit_interval():
    first, second = unit_values(7, "a", 400), unit_values(7, "a", 400)
    assert first == second != unit_values(8, "a", 400)
    assert all(0 <= value < 1 for value in first)
    problem = build_problem(read_contract(EXAMPLES / "contracts" / "logistic.yaml"))
    axes = varying(problem.axes)
    points = quasi_random_points(problem.nominal(), axes, 64, 3)
    for axis in axes:
        places = sorted((point.value(axis) - axis.minimum) / axis.width for point in points)
        gaps = [b - a for a, b in itertools.pairwise(places)]
        assert places[0] < 0.1 and places[-1] > 0.9 and max(gaps) < 0.12
